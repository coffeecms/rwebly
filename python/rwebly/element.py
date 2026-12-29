"""DOM element handles and lazy locators driven purely through CDP."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._utils import UNSET, ensure_timeout
from .errors import (
    CDPError,
    CDPTimeoutError,
    ElementNotFoundError,
    ElementNotVisibleError,
    JavaScriptError,
    RWeblyError,
    SelectorError,
    StaleElementError,
)

if TYPE_CHECKING:  # pragma: no cover
    from .page import Page

__all__ = ["ElementHandle", "Locator", "is_function_expression"]

_STALE_MARKER = "RWEBLY_STALE_ELEMENT"


def _wrap_element_function(function_declaration: str) -> str:
    """Guard a helper with a connectivity check so detached nodes raise clearly.

    The wrapper only reads ``this.isConnected``; it does not modify the page.
    """
    return (
        "function() { if (this && this.isConnected === false) "
        f"throw new Error('{_STALE_MARKER}: element is no longer attached to the DOM'); "
        f"return ({function_declaration}).apply(this, arguments); }}"
    )


def _stale_or_js_error(message: str, details: dict[str, Any]) -> Exception:
    if _STALE_MARKER in message:
        return StaleElementError("element is no longer attached to the DOM")
    return JavaScriptError(message, details)

# ---------------------------------------------------------------------------
# Transient helper functions.  These are executed on demand via
# Runtime.callFunctionOn for explicit element actions/reads only.  RWebly never
# registers Page.addScriptToEvaluateOnNewDocument or patches page globals.
# ---------------------------------------------------------------------------

_JS_IS_VISIBLE = """function() {
  if (!this.isConnected) return false;
  const rect = this.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return false;
  const style = window.getComputedStyle(this);
  if (!style) return false;
  if (style.visibility === 'hidden' || style.visibility === 'collapse') return false;
  if (style.display === 'none') return false;
  const opacity = style.opacity === '' ? 1 : parseFloat(style.opacity);
  return !(opacity <= 0);
}"""

_JS_LAYOUT = """function() {
  const rect = this.getBoundingClientRect();
  let visible = false;
  if (this.isConnected) {
    const style = window.getComputedStyle(this);
    const opacity = style && style.opacity !== '' ? parseFloat(style.opacity) : 1;
    visible = !!(rect.width > 0 && rect.height > 0 && style && style.visibility !== 'hidden'
      && style.visibility !== 'collapse' && style.display !== 'none' && !(opacity <= 0));
  }
  return {left: rect.left, top: rect.top, width: rect.width, height: rect.height, visible: visible};
}"""

_JS_SCROLL_TO_CENTER = """function() {
  if (typeof this.scrollIntoView === 'function') {
    this.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  }
  return true;
}"""

_JS_FOCUS = """function() {
  if (typeof this.focus === 'function') this.focus();
  return true;
}"""

_JS_FILL_PREPARE = """function() {
  const tag = (this.tagName || '').toLowerCase();
  const type = tag === 'input' ? (this.type || 'text').toLowerCase() : '';
  const blocked = ['file', 'checkbox', 'radio', 'button', 'submit', 'reset', 'hidden', 'image', 'range', 'color'];
  let editable = false;
  if (tag === 'input' && !blocked.includes(type)) editable = !this.disabled && !this.readOnly;
  else if (tag === 'textarea') editable = !this.disabled && !this.readOnly;
  else if (this.isContentEditable) editable = true;
  if (!editable) return {editable: false, tag: tag, type: type};
  if (typeof this.focus === 'function') this.focus();
  if (tag === 'input' || tag === 'textarea') {
    if (typeof this.select === 'function') this.select();
  } else {
    const range = document.createRange();
    range.selectNodeContents(this);
    const selection = window.getSelection();
    if (selection) {
      selection.removeAllRanges();
      selection.addRange(range);
    }
  }
  return {editable: true, tag: tag, type: type};
}"""

_JS_IS_ENABLED = "function() { return !this.matches(':disabled'); }"
_JS_IS_CHECKED = "function() { return !!this.checked; }"
_JS_IS_EDITABLE = """function() {
  const tag = (this.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return !this.disabled && !this.readOnly;
  return !!this.isContentEditable;
}"""
_JS_VALUE = "function() { return 'value' in this ? this.value : null; }"
_JS_TEXT_CONTENT = "function() { return this.textContent; }"
_JS_INNER_TEXT = "function() { return this.innerText; }"
_JS_INNER_HTML = "function() { return this.innerHTML; }"
_JS_OUTER_HTML = "function() { return this.outerHTML; }"
_JS_BOUNDING_BOX = """function() {
  const rect = this.getBoundingClientRect();
  return {x: rect.left + window.scrollX, y: rect.top + window.scrollY, width: rect.width, height: rect.height};
}"""
_JS_SELECT_OPTION = """function(kind, value) {
  const options = Array.from(this.options || []);
  let index = -1;
  if (kind === 'value') index = options.findIndex(o => o.value === value);
  else if (kind === 'label') index = options.findIndex(o => (o.label || o.textContent || '').trim() === value);
  else index = Number(value);
  if (!Number.isInteger(index) || index < 0 || index >= options.length) {
    return {ok: false, count: options.length, values: []};
  }
  if (this.multiple) {
    options[index].selected = true;
  } else {
    for (const option of options) option.selected = false;
    options[index].selected = true;
  }
  this.dispatchEvent(new Event('input', {bubbles: true}));
  this.dispatchEvent(new Event('change', {bubbles: true}));
  return {ok: true, count: options.length, values: options.filter(o => o.selected).map(o => o.value)};
}"""

_FUNCTION_RE = re.compile(
    r"^\s*(?:async\s+)?(?:function\b|(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)"
)


def is_function_expression(expression: str) -> bool:
    """Whether a string starts with a JS function/arrow-function expression."""
    return bool(_FUNCTION_RE.match(expression))


# ---------------------------------------------------------------------------
# Keyboard definitions
# ---------------------------------------------------------------------------

_MODIFIER_BITS = {
    "alt": 1,
    "control": 2,
    "ctrl": 2,
    "meta": 4,
    "cmd": 4,
    "command": 4,
    "shift": 8,
}

_MODIFIER_KEYS = {
    "alt": ("Alt", "AltLeft", 18, 1),
    "control": ("Control", "ControlLeft", 17, 2),
    "ctrl": ("Control", "ControlLeft", 17, 2),
    "meta": ("Meta", "MetaLeft", 91, 4),
    "cmd": ("Meta", "MetaLeft", 91, 4),
    "command": ("Meta", "MetaLeft", 91, 4),
    "shift": ("Shift", "ShiftLeft", 16, 8),
}

_PUNCTUATION_CODES = {
    " ": ("Space", 32),
    "`": ("Backquote", 192),
    "-": ("Minus", 189),
    "=": ("Equal", 187),
    "[": ("BracketLeft", 219),
    "]": ("BracketRight", 221),
    "\\": ("Backslash", 220),
    ";": ("Semicolon", 186),
    "'": ("Quote", 222),
    ",": ("Comma", 188),
    ".": ("Period", 190),
    "/": ("Slash", 191),
}


def _key_definition(token: str) -> dict[str, Any]:
    if len(token) == 1:
        char = token
        uppercase = char.upper()
        if "A" <= uppercase <= "Z":
            return {
                "key": char,
                "code": f"Key{uppercase}",
                "windowsVirtualKeyCode": ord(uppercase),
                "nativeVirtualKeyCode": ord(uppercase),
                "text": char,
            }
        if "0" <= char <= "9":
            return {
                "key": char,
                "code": f"Digit{char}",
                "windowsVirtualKeyCode": ord(char),
                "nativeVirtualKeyCode": ord(char),
                "text": char,
            }
        if char in _PUNCTUATION_CODES:
            code, vk = _PUNCTUATION_CODES[char]
            return {
                "key": char,
                "code": code,
                "windowsVirtualKeyCode": vk,
                "nativeVirtualKeyCode": vk,
                "text": char,
            }
        return {"key": char, "text": char}

    named = {
        "Enter": ("Enter", "Enter", 13, "\r"),
        "Tab": ("Tab", "Tab", 9, None),
        "Escape": ("Escape", "Escape", 27, None),
        "Esc": ("Escape", "Escape", 27, None),
        "Backspace": ("Backspace", "Backspace", 8, None),
        "Delete": ("Delete", "Delete", 46, None),
        "Insert": ("Insert", "Insert", 45, None),
        "Home": ("Home", "Home", 36, None),
        "End": ("End", "End", 35, None),
        "PageUp": ("PageUp", "PageUp", 33, None),
        "PageDown": ("PageDown", "PageDown", 34, None),
        "ArrowLeft": ("ArrowLeft", "ArrowLeft", 37, None),
        "ArrowUp": ("ArrowUp", "ArrowUp", 38, None),
        "ArrowRight": ("ArrowRight", "ArrowRight", 39, None),
        "ArrowDown": ("ArrowDown", "ArrowDown", 40, None),
        "Space": (" ", "Space", 32, " "),
        " ": (" ", "Space", 32, " "),
    }
    if token in named:
        key, code, vk, text = named[token]
        definition = {
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
        if text is not None:
            definition["text"] = text
        return definition
    match = re.fullmatch(r"F([1-9]|1[0-2])", token)
    if match:
        number = int(match.group(1))
        vk = 111 + number
        return {
            "key": token,
            "code": token,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
    raise ValueError(f"unsupported key name: {token!r}")


def parse_key_combo(combo: str) -> tuple[list[str], str]:
    """Split ``"Control+Shift+A"`` into modifiers and the main key name."""
    if not isinstance(combo, str) or not combo:
        raise ValueError("key must be a non-empty string")
    if combo == "+":
        return [], "+"
    parts = combo.split("+")
    if combo.endswith("++"):
        return [part.lower() for part in combo[:-2].split("+") if part], "+"
    main = parts[-1]
    modifiers = []
    for part in parts[:-1]:
        lowered = part.lower()
        if lowered not in _MODIFIER_BITS:
            raise ValueError(f"unknown modifier {part!r} in key combo {combo!r}")
        modifiers.append(lowered)
    if not main:
        raise ValueError(f"missing key in combo {combo!r}")
    return modifiers, main


# ---------------------------------------------------------------------------
# ElementHandle
# ---------------------------------------------------------------------------


class ElementHandle:
    """A handle to a DOM node identified by its CDP backend node id."""

    __slots__ = ("page", "backend_node_id", "node_id", "_disposed")

    def __init__(self, page: "Page", backend_node_id: int, node_id: int | None = None) -> None:
        self.page = page
        self.backend_node_id = backend_node_id
        self.node_id = node_id
        self._disposed = False

    # ----- internal helpers -------------------------------------------------

    def _ensure_usable(self) -> None:
        self.page._ensure_open()
        if self._disposed:
            raise StaleElementError("element handle has been disposed")

    @staticmethod
    def _map_node_error(exc: CDPError) -> Exception:
        text = f"{exc.message} {exc.data or ''}".lower()
        if "no node" in text or "could not find node" in text or "node does not exist" in text or "detached" in text:
            return StaleElementError(f"element is no longer attached to the DOM: {exc.message}")
        return exc

    async def _send(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        try:
            return await self.page._send(method, params, timeout=timeout)
        except CDPError as exc:
            raise self._map_node_error(exc) from exc

    async def _resolve_object_id(self) -> str:
        result = await self._send("DOM.resolveNode", {"backendNodeId": self.backend_node_id})
        obj = result.get("object", {})
        object_id = obj.get("objectId")
        if not object_id:
            raise StaleElementError("could not resolve element to a remote object")
        return object_id

    async def _call(
        self,
        function_declaration: str,
        *,
        args: list[dict[str, Any]] | None = None,
        return_by_value: bool = True,
        await_promise: bool = False,
        timeout: float | None = None,
    ) -> Any:
        self._ensure_usable()
        object_id = await self._resolve_object_id()
        try:
            try:
                response = await self.page._send(
                    "Runtime.callFunctionOn",
                    {
                        "objectId": object_id,
                        "functionDeclaration": _wrap_element_function(function_declaration),
                        "arguments": args or [],
                        "returnByValue": return_by_value,
                        "awaitPromise": await_promise,
                        "userGesture": True,
                    },
                    timeout=timeout,
                )
            except CDPError as exc:
                text = f"{exc.message} {exc.data or ''}".lower()
                if "cannot find context" in text or "could not find object" in text or "no node" in text:
                    raise StaleElementError(f"element is no longer attached to the DOM: {exc.message}") from exc
                raise
            if "exceptionDetails" in response:
                details = response["exceptionDetails"]
                raise _stale_or_js_error(_exception_message(details), details)
            result = response.get("result", {})
            if not return_by_value:
                return result
            if "value" in result:
                return result["value"]
            if "unserializableValue" in result:
                return _parse_unserializable(result["unserializableValue"])
            return None
        finally:
            try:
                await self.page._send("Runtime.releaseObject", {"objectId": object_id}, timeout=5.0)
            except Exception:
                pass

    async def _layout(self) -> dict[str, Any]:
        layout = await self._call(_JS_LAYOUT)
        if not isinstance(layout, dict):
            raise StaleElementError("could not read element layout")
        return layout

    async def _click_point(self, position: tuple[float, float] | list[float] | None) -> tuple[float, float, bool]:
        await self._call(_JS_SCROLL_TO_CENTER)
        layout = await self._layout()
        left, top = float(layout["left"]), float(layout["top"])
        width, height = float(layout["width"]), float(layout["height"])
        if position is not None:
            if len(position) != 2:
                raise ValueError("position must be a (x, y) pair relative to the element's top-left corner")
            offset_x, offset_y = float(position[0]), float(position[1])
            if offset_x < 0 or offset_y < 0 or offset_x > width or offset_y > height:
                raise ValueError("position is outside the element's bounding box")
            x, y = left + offset_x, top + offset_y
        else:
            x, y = left + width / 2.0, top + height / 2.0
        return x, y, bool(layout["visible"])

    def _modifier_mask(self) -> int:
        return 0

    # ----- properties -------------------------------------------------------

    @property
    def disposed(self) -> bool:
        return self._disposed

    def __repr__(self) -> str:
        return f"<ElementHandle backend_node_id={self.backend_node_id} page={self.page.url!r}>"

    # ----- geometry & visibility -------------------------------------------

    async def bounding_box(self, *, timeout: float | None = None) -> dict[str, float] | None:
        """Return ``{x, y, width, height}`` in CSS pixels relative to the page."""
        self._ensure_usable()
        box = await self._call(_JS_BOUNDING_BOX, timeout=timeout)
        if not isinstance(box, dict):
            return None
        return {key: float(box[key]) for key in ("x", "y", "width", "height")}

    async def is_visible(self) -> bool:
        try:
            return bool(await self._call(_JS_IS_VISIBLE))
        except StaleElementError:
            return False

    async def is_enabled(self) -> bool:
        return bool(await self._call(_JS_IS_ENABLED))

    async def is_checked(self) -> bool:
        return bool(await self._call(_JS_IS_CHECKED))

    async def is_editable(self) -> bool:
        return bool(await self._call(_JS_IS_EDITABLE))

    async def scroll_into_view_if_needed(self, *, timeout: float | None = None) -> None:
        self._ensure_usable()
        await self._send("DOM.scrollIntoViewIfNeeded", {"backendNodeId": self.backend_node_id}, timeout=timeout)

    async def focus(self, *, timeout: float | None = None) -> None:
        self._ensure_usable()
        await self._call(_JS_FOCUS, timeout=timeout)

    # ----- mouse ------------------------------------------------------------

    async def hover(
        self,
        *,
        position: tuple[float, float] | list[float] | None = None,
        timeout: float | None = None,
        force: bool = False,
    ) -> None:
        self._ensure_usable()
        x, y, visible = await self._click_point(position)
        if not visible and not force:
            raise ElementNotVisibleError("element is not visible and cannot be hovered")
        await self.page._send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0},
            timeout=ensure_timeout(timeout, self.page.command_timeout),
        )

    async def click(
        self,
        *,
        button: str = "left",
        click_count: int = 1,
        timeout: float | None = None,
        force: bool = False,
        position: tuple[float, float] | list[float] | None = None,
        delay: float = 0.0,
    ) -> None:
        """Click the element with real CDP ``Input.dispatchMouseEvent`` events."""
        self._ensure_usable()
        if button not in ("left", "right", "middle"):
            raise ValueError("button must be 'left', 'right' or 'middle'")
        if click_count < 1:
            raise ValueError("click_count must be >= 1")
        effective_timeout = ensure_timeout(timeout, self.page.command_timeout)
        x, y, visible = await self._click_point(position)
        if not visible and not force:
            raise ElementNotVisibleError("element is not visible")
        buttons_mask = {"left": 1, "right": 2, "middle": 4}[button]
        await self.page._send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0},
            timeout=effective_timeout,
        )
        for count in range(1, click_count + 1):
            await self.page._send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mousePressed",
                    "x": x,
                    "y": y,
                    "button": button,
                    "buttons": buttons_mask,
                    "clickCount": count,
                },
                timeout=effective_timeout,
            )
            if delay > 0:
                await asyncio.sleep(delay)
            await self.page._send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseReleased",
                    "x": x,
                    "y": y,
                    "button": button,
                    "buttons": 0,
                    "clickCount": count,
                },
                timeout=effective_timeout,
            )

    async def dblclick(self, **kwargs: Any) -> None:
        kwargs["click_count"] = max(2, int(kwargs.get("click_count", 2)))
        await self.click(**kwargs)

    # ----- keyboard / input -------------------------------------------------

    async def _press_combo(self, combo: str, *, timeout: float | None = None) -> None:
        modifiers, main = parse_key_combo(combo)
        effective_timeout = ensure_timeout(timeout, self.page.command_timeout)
        mask = 0
        modifier_states: list[tuple[int, dict[str, Any]]] = []
        for modifier in modifiers:
            key, code, vk, bit = _MODIFIER_KEYS[modifier]
            mask |= bit
            modifier_states.append((bit, {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}))
            await self.page._send(
                "Input.dispatchKeyEvent",
                {
                    "type": "rawKeyDown",
                    "modifiers": mask,
                    "key": key,
                    "code": code,
                    "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk,
                },
                timeout=effective_timeout,
            )
        definition = _key_definition(main)
        down: dict[str, Any] = {
            "type": "keyDown" if definition.get("text") is not None else "rawKeyDown",
            "modifiers": mask,
            **definition,
        }
        # Printable keys without ctrl/alt/meta use text; shortcuts do not insert.
        if mask & (1 | 2 | 4):
            down.pop("text", None)
        await self.page._send("Input.dispatchKeyEvent", down, timeout=effective_timeout)
        up: dict[str, Any] = {
            "type": "keyUp",
            "modifiers": mask,
            "key": definition["key"],
            "code": definition.get("code", ""),
            "windowsVirtualKeyCode": definition.get("windowsVirtualKeyCode", 0),
            "nativeVirtualKeyCode": definition.get("nativeVirtualKeyCode", 0),
        }
        await self.page._send("Input.dispatchKeyEvent", up, timeout=effective_timeout)
        for bit, state in reversed(modifier_states):
            mask &= ~bit
            await self.page._send(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "modifiers": mask, **state},
                timeout=effective_timeout,
            )

    async def press(self, key: str, *, timeout: float | None = None, delay: float = 0.0) -> None:
        self._ensure_usable()
        await self._press_combo(key, timeout=timeout)
        if delay > 0:
            await asyncio.sleep(delay)

    async def type(self, text: str, *, delay: float = 0.0, timeout: float | None = None) -> None:
        self._ensure_usable()
        await self._call(_JS_FOCUS, timeout=timeout)
        await self.page._type_text(text, delay=delay)

    async def fill(self, value: str, *, timeout: float | None = None) -> None:
        self._ensure_usable()
        if not isinstance(value, str):
            raise TypeError("fill value must be a string")
        prep = await self._call(_JS_FILL_PREPARE, timeout=timeout)
        if not isinstance(prep, dict) or not prep.get("editable"):
            tag = prep.get("tag") if isinstance(prep, dict) else "node"
            if isinstance(prep, dict) and prep.get("type") == "file":
                raise RWeblyError("cannot fill a file input; use set_input_files()")
            raise RWeblyError(f"element <{tag}> is not fillable")
        await self.page._send(
            "Input.insertText",
            {"text": value},
            timeout=ensure_timeout(timeout, self.page.command_timeout),
        )

    # ----- content / attributes --------------------------------------------

    async def text_content(self, *, timeout: float | None = None) -> str | None:
        value = await self._call(_JS_TEXT_CONTENT, timeout=timeout)
        return None if value is None else str(value)

    async def inner_text(self, *, timeout: float | None = None) -> str:
        value = await self._call(_JS_INNER_TEXT, timeout=timeout)
        return "" if value is None else str(value)

    async def inner_html(self, *, timeout: float | None = None) -> str:
        value = await self._call(_JS_INNER_HTML, timeout=timeout)
        return "" if value is None else str(value)

    async def outer_html(self, *, timeout: float | None = None) -> str:
        value = await self._call(_JS_OUTER_HTML, timeout=timeout)
        return "" if value is None else str(value)

    async def input_value(self, *, timeout: float | None = None) -> str:
        value = await self._call(_JS_VALUE, timeout=timeout)
        return "" if value is None else str(value)

    async def get_attribute(self, name: str, *, timeout: float | None = None) -> str | None:
        self._ensure_usable()
        if not isinstance(name, str) or not name:
            raise ValueError("attribute name must be a non-empty string")
        # Pure CDP path, no JavaScript needed. Re-resolve the node id from the
        # backend node every time: node ids are document-scoped and become
        # ambiguous after a navigation, while backend ids are not.
        described = await self._send("DOM.describeNode", {"backendNodeId": self.backend_node_id}, timeout=timeout)
        node_id = described.get("node", {}).get("nodeId")
        if node_id is None:
            raise StaleElementError("element node id is unavailable")
        self.node_id = node_id
        attributes = await self._send("DOM.getAttributes", {"nodeId": node_id}, timeout=timeout)
        flat = attributes.get("attributes", [])
        for index in range(0, len(flat) - 1, 2):
            if flat[index] == name:
                return str(flat[index + 1])
        return None

    async def select_option(
        self,
        *,
        value: str | None = None,
        label: str | None = None,
        index: int | None = None,
        timeout: float | None = None,
    ) -> list[str]:
        provided = [item for item in (value, label, index) if item is not None]
        if len(provided) != 1:
            raise ValueError("provide exactly one of value, label or index")
        if value is not None:
            kind, raw = "value", value
        elif label is not None:
            kind, raw = "label", label
        else:
            kind, raw = "index", int(index)  # type: ignore[arg-type]
        result = await self._call(
            _JS_SELECT_OPTION,
            args=[{"value": kind}, {"value": raw}],
            timeout=timeout,
        )
        if not isinstance(result, dict) or not result.get("ok"):
            count = result.get("count", 0) if isinstance(result, dict) else 0
            raise RWeblyError(f"option not found (select has {count} option(s))")
        return [str(item) for item in result.get("values", [])]

    async def set_input_files(self, files: str | os.PathLike[str] | list[str | os.PathLike[str]], *, timeout: float | None = None) -> None:
        self._ensure_usable()
        if isinstance(files, (str, os.PathLike)):
            items: list[str | os.PathLike[str]] = [files]
        elif isinstance(files, (list, tuple)):
            items = list(files)
        else:
            raise TypeError("files must be a path or a list of paths")
        paths: list[str] = []
        for item in items:
            if not isinstance(item, (str, os.PathLike)):
                raise TypeError("each file must be a path")
            absolute = str(Path(os.fspath(item)).resolve())
            if not Path(absolute).is_file():
                raise FileNotFoundError(absolute)
            paths.append(absolute)
        await self._send(
            "DOM.setFileInputFiles",
            {"files": paths, "backendNodeId": self.backend_node_id},
            timeout=timeout,
        )

    async def evaluate(self, expression: str, arg: Any = UNSET, *, timeout: float | None = None) -> Any:
        """Evaluate a function/expression with this element as ``this`` and arg 0."""
        self._ensure_usable()
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("expression must be a non-empty string")
        if is_function_expression(expression):
            declaration = expression
            # callFunctionOn uses the element as both `this` and the first
            # argument, matching Playwright's element.evaluate((el) => ...).
            object_id = await self._resolve_object_id()
            try:
                response = await self.page._send(
                    "Runtime.callFunctionOn",
                    {
                        "objectId": object_id,
                        "functionDeclaration": _wrap_element_function(declaration),
                        "arguments": [{"objectId": object_id}],
                        "returnByValue": True,
                        "awaitPromise": True,
                        "userGesture": True,
                    },
                    timeout=timeout,
                )
            finally:
                try:
                    await self.page._send("Runtime.releaseObject", {"objectId": object_id}, timeout=5.0)
                except Exception:
                    pass
            if "exceptionDetails" in response:
                details = response["exceptionDetails"]
                raise _stale_or_js_error(_exception_message(details), details)
            result = response.get("result", {})
            if "value" in result:
                return result["value"]
            if "unserializableValue" in result:
                return _parse_unserializable(result["unserializableValue"])
            return None
        declaration = f"function() {{ return ({expression}); }}"
        return await self._call(declaration, timeout=timeout)

    async def dispose(self) -> None:
        self._disposed = True

    def __await__(self):  # pragma: no cover - Playwright-style handles are awaitable
        async def _identity() -> "ElementHandle":
            return self

        return _identity().__await__()


def _exception_message(details: dict[str, Any]) -> str:
    exception = details.get("exception")
    if isinstance(exception, dict):
        description = exception.get("description") or exception.get("value")
        if description:
            return str(description)
    text = details.get("text")
    if text:
        return str(text)
    return "JavaScript evaluation failed"


def _parse_unserializable(value: str) -> Any:
    if value == "NaN":
        return float("nan")
    if value == "Infinity":
        return float("inf")
    if value == "-Infinity":
        return float("-inf")
    if value == "-0":
        return -0.0
    if value.endswith("n") and value[:-1].lstrip("-").isdigit():
        return int(value[:-1])
    return value


# ---------------------------------------------------------------------------
# Locator
# ---------------------------------------------------------------------------


class Locator:
    """A lazy selector that re-queries the DOM on every action (Playwright-style)."""

    __slots__ = ("page", "selector", "_index")

    def __init__(self, page: "Page", selector: str, index: int | None = None) -> None:
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("selector must be a non-empty string")
        self.page = page
        self.selector = selector
        self._index = index

    @property
    def first(self) -> "Locator":
        return Locator(self.page, self.selector, 0)

    @property
    def last(self) -> "Locator":
        return Locator(self.page, self.selector, -1)

    def nth(self, index: int) -> "Locator":
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError("index must be an integer")
        return Locator(self.page, self.selector, index)

    def __repr__(self) -> str:
        suffix = f", index={self._index}" if self._index is not None else ""
        return f"<Locator selector={self.selector!r}{suffix}>"

    async def count(self) -> int:
        handles = await self.page.query_selector_all(self.selector)
        return len(handles)

    async def all(self) -> list["Locator"]:
        total = await self.count()
        return [Locator(self.page, self.selector, index) for index in range(total)]

    def _pick(self, handles: list[ElementHandle]) -> ElementHandle | None:
        if not handles:
            return None
        index = 0 if self._index is None else self._index
        if index < 0:
            index += len(handles)
        if index < 0 or index >= len(handles):
            return None
        return handles[index]

    async def _handle(
        self,
        *,
        timeout: float | None = None,
        state: str = "attached",
        require_visible: bool = False,
    ) -> ElementHandle:
        effective = ensure_timeout(timeout, self.page.default_timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        last_error: Exception | None = None
        while True:
            try:
                handles = await self.page.query_selector_all(self.selector)
                handle = self._pick(handles)
                if handle is not None:
                    if require_visible or state == "visible":
                        if await handle.is_visible():
                            return handle
                    elif state == "attached":
                        return handle
            except StaleElementError as exc:
                last_error = exc
            except SelectorError:
                raise
            if loop.time() >= deadline:
                suffix = f" ({last_error})" if last_error else ""
                raise ElementNotFoundError(
                    f"locator {self.selector!r} did not satisfy state {require_visible and 'visible' or state!r} "
                    f"within {effective}s{suffix}"
                )
            await asyncio.sleep(0.05)

    async def element_handle(self, *, timeout: float | None = None) -> ElementHandle:
        return await self._handle(timeout=timeout)

    # ----- actions ----------------------------------------------------------

    async def click(
        self,
        *,
        button: str = "left",
        click_count: int = 1,
        timeout: float | None = None,
        force: bool = False,
        position: tuple[float, float] | list[float] | None = None,
        delay: float = 0.0,
    ) -> None:
        handle = await self._handle(timeout=timeout, state="visible" if not force else "attached")
        await handle.click(
            button=button,
            click_count=click_count,
            timeout=timeout,
            force=force,
            position=position,
            delay=delay,
        )

    async def dblclick(self, **kwargs: Any) -> None:
        kwargs["click_count"] = 2
        await self.click(**kwargs)

    async def hover(
        self,
        *,
        position: tuple[float, float] | list[float] | None = None,
        timeout: float | None = None,
        force: bool = False,
    ) -> None:
        handle = await self._handle(timeout=timeout, state="visible" if not force else "attached")
        await handle.hover(position=position, timeout=timeout, force=force)

    async def fill(self, value: str, *, timeout: float | None = None) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.fill(value, timeout=timeout)

    async def type(self, text: str, *, delay: float = 0.0, timeout: float | None = None) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.type(text, delay=delay, timeout=timeout)

    async def press(self, key: str, *, timeout: float | None = None, delay: float = 0.0) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.press(key, timeout=timeout, delay=delay)

    async def focus(self, *, timeout: float | None = None) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.focus(timeout=timeout)

    async def scroll_into_view_if_needed(self, *, timeout: float | None = None) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.scroll_into_view_if_needed(timeout=timeout)

    async def text_content(self, *, timeout: float | None = None) -> str | None:
        handle = await self._handle(timeout=timeout)
        return await handle.text_content(timeout=timeout)

    async def inner_text(self, *, timeout: float | None = None) -> str:
        handle = await self._handle(timeout=timeout)
        return await handle.inner_text(timeout=timeout)

    async def inner_html(self, *, timeout: float | None = None) -> str:
        handle = await self._handle(timeout=timeout)
        return await handle.inner_html(timeout=timeout)

    async def outer_html(self, *, timeout: float | None = None) -> str:
        handle = await self._handle(timeout=timeout)
        return await handle.outer_html(timeout=timeout)

    async def get_attribute(self, name: str, *, timeout: float | None = None) -> str | None:
        handle = await self._handle(timeout=timeout)
        return await handle.get_attribute(name, timeout=timeout)

    async def input_value(self, *, timeout: float | None = None) -> str:
        handle = await self._handle(timeout=timeout)
        return await handle.input_value(timeout=timeout)

    async def select_option(self, *, timeout: float | None = None, **kwargs: Any) -> list[str]:
        handle = await self._handle(timeout=timeout)
        return await handle.select_option(timeout=timeout, **kwargs)

    async def set_input_files(self, files: Any, *, timeout: float | None = None) -> None:
        handle = await self._handle(timeout=timeout)
        await handle.set_input_files(files, timeout=timeout)

    async def evaluate(self, expression: str, arg: Any = UNSET, *, timeout: float | None = None) -> Any:
        handle = await self._handle(timeout=timeout)
        return await handle.evaluate(expression, arg, timeout=timeout)

    async def bounding_box(self, *, timeout: float | None = None) -> dict[str, float] | None:
        handle = await self._handle(timeout=timeout)
        return await handle.bounding_box(timeout=timeout)

    async def screenshot(self, path: str | os.PathLike[str] | None = None, *, timeout: float | None = None) -> bytes:
        handle = await self._handle(timeout=timeout, state="visible")
        return await self.page._screenshot_element(handle, path=path, timeout=timeout)

    async def wait_for(
        self,
        *,
        state: str = "visible",
        timeout: float | None = None,
    ) -> None:
        if state not in ("attached", "visible"):
            raise ValueError("locator.wait_for supports state 'attached' or 'visible'")
        await self.page.wait_for_selector(self.selector, state=state, timeout=timeout)

    async def is_visible(self) -> bool:
        try:
            handles = await self.page.query_selector_all(self.selector)
        except SelectorError:
            raise
        handle = self._pick(handles)
        if handle is None:
            return False
        return await handle.is_visible()

    async def is_enabled(self) -> bool:
        handles = await self.page.query_selector_all(self.selector)
        handle = self._pick(handles)
        if handle is None:
            return False
        return await handle.is_enabled()

    async def is_checked(self) -> bool:
        handles = await self.page.query_selector_all(self.selector)
        handle = self._pick(handles)
        if handle is None:
            return False
        return await handle.is_checked()

    async def is_editable(self) -> bool:
        handles = await self.page.query_selector_all(self.selector)
        handle = self._pick(handles)
        if handle is None:
            return False
        return await handle.is_editable()
