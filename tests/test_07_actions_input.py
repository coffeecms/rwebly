"""Mouse, keyboard, form filling, select and file-upload actions on real elements."""

from __future__ import annotations

from pathlib import Path

import pytest

from rwebly import ElementNotVisibleError, RWeblyError, StaleElementError
from rwebly.errors import ElementNotFoundError, WaitTimeoutError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# Mouse actions
# ---------------------------------------------------------------------------


def test_click_dispatches_real_mouse_events(runner, dom_page) -> None:
    run(runner, dom_page.click("#button"))
    assert run(runner, dom_page.evaluate("window.__clicks")) == 1
    assert run(runner, dom_page.text_content("#results")) == "clicked 1"
    run(runner, dom_page.click("#button"))
    run(runner, dom_page.click("#button"))
    assert run(runner, dom_page.evaluate("window.__clicks")) == 3


def test_click_with_click_count_and_delay(runner, dom_page) -> None:
    run(runner, dom_page.locator("#button").click(click_count=2, delay=0.01))
    assert run(runner, dom_page.evaluate("window.__clicks")) == 2


def test_click_dblclick_and_right_click(runner, dom_page) -> None:
    run(runner, dom_page.dblclick("#dbl-button"))
    assert run(runner, dom_page.evaluate("window.__dblclicks")) == 1
    assert run(runner, dom_page.text_content("#results")) == "dblclick 1"
    run(runner, dom_page.click("#button", button="right"))
    assert run(runner, dom_page.evaluate("window.__contextmenu")) == 1
    run(runner, dom_page.click("#button", button="middle"))
    events = run(runner, dom_page.evaluate("window.__events"))
    assert "contextmenu" in events


def test_click_at_position_within_and_outside(runner, dom_page) -> None:
    box = run(runner, dom_page.locator("#button").bounding_box())
    assert box is not None
    run(runner, dom_page.locator("#button").click(position=(2.0, 2.0)))
    assert run(runner, dom_page.evaluate("window.__clicks")) == 1
    with pytest.raises(ValueError):
        run(runner, dom_page.locator("#button").click(position=(box["width"] + 50, 1)))
    with pytest.raises(ValueError):
        run(runner, dom_page.locator("#button").click(position=(1, 2, 3)))  # type: ignore[arg-type]


def test_click_argument_validation(runner, dom_page) -> None:
    with pytest.raises(ValueError):
        run(runner, dom_page.click("#button", button="thumb"))
    with pytest.raises(ValueError):
        run(runner, dom_page.click("#button", click_count=0))


def test_click_hidden_element_raises_and_force_can_bypass(runner, dom_page) -> None:
    # Locator-based clicks wait for visibility and time out for hidden nodes.
    with pytest.raises(ElementNotFoundError):
        run(runner, dom_page.click("#hidden-box", timeout=0.3))
    # A direct handle reports the visibility problem immediately.
    hidden = run(runner, dom_page.query_selector("#hidden-box"))
    with pytest.raises(ElementNotVisibleError):
        run(runner, hidden.click())
    # force dispatches at the element's (zero-sized) box without a visibility guard.
    run(runner, dom_page.click("#hidden-box", force=True))
    # visibility:hidden / opacity:0 are also considered not visible.
    for selector in ("#invisible", "#opacity0", "#zero"):
        handle = run(runner, dom_page.query_selector(selector))
        with pytest.raises(ElementNotVisibleError):
            run(runner, handle.click())


def test_click_scrolls_element_into_view(runner, dom_page) -> None:
    before = run(runner, dom_page.evaluate("document.getElementById('scroll-box').scrollTop"))
    run(runner, dom_page.click("#deep"))
    after = run(runner, dom_page.evaluate("document.getElementById('scroll-box').scrollTop"))
    events = run(runner, dom_page.evaluate("window.__events"))
    assert "deep-click" in events
    assert before == 0 and after > 0
    assert run(runner, dom_page.text_content("#results")) == "deep clicked"


def test_hover_triggers_mouseenter_and_mouseover(runner, dom_page) -> None:
    run(runner, dom_page.hover("#hover-target"))
    events = run(runner, dom_page.evaluate("window.__events"))
    assert "mouseenter" in events and "mouseover" in events
    run(runner, dom_page.locator("#hover-target").hover(position=(5, 5)))
    with pytest.raises(ElementNotFoundError):
        run(runner, dom_page.hover("#hidden-box", timeout=0.3))
    hidden = run(runner, dom_page.query_selector("#hidden-box"))
    with pytest.raises(ElementNotVisibleError):
        run(runner, hidden.hover())


def test_handle_click_and_focus(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#button"))
    run(runner, handle.click())
    assert run(runner, dom_page.evaluate("window.__clicks")) == 1
    text = run(runner, dom_page.query_selector("#text"))
    run(runner, text.focus())
    assert run(runner, dom_page.evaluate("document.activeElement.id")) == "text"


def test_disabled_button_click_does_not_fire(runner, dom_page) -> None:
    run(runner, dom_page.click("#disabled-btn", force=True))
    assert run(runner, dom_page.evaluate("window.__clicks")) == 0


# ---------------------------------------------------------------------------
# fill
# ---------------------------------------------------------------------------


def test_fill_text_input_empty_and_unicode(runner, dom_page) -> None:
    run(runner, dom_page.fill("#text", "new value"))
    assert run(runner, dom_page.input_value("#text")) == "new value"
    assert run(runner, dom_page.evaluate("window.__inputs")) == 1
    run(runner, dom_page.fill("#text", ""))
    assert run(runner, dom_page.input_value("#text")) == ""
    run(runner, dom_page.fill("#text", "Xin chào Việt Nam 🇻🇳"))
    assert run(runner, dom_page.input_value("#text")) == "Xin chào Việt Nam 🇻🇳"
    run(runner, dom_page.fill("#empty-input", "filled"))
    assert run(runner, dom_page.input_value("#empty-input")) == "filled"


def test_fill_textarea_and_contenteditable(runner, dom_page) -> None:
    run(runner, dom_page.fill("#textarea", "line one\nline two"))
    assert run(runner, dom_page.input_value("#textarea")) == "line one\nline two"
    run(runner, dom_page.fill("#editable", "edited content"))
    assert run(runner, dom_page.text_content("#editable")) == "edited content"
    run(runner, dom_page.fill("#number", "42"))
    assert run(runner, dom_page.input_value("#number")) == "42"


def test_fill_validation_and_unsupported_targets(runner, dom_page) -> None:
    with pytest.raises(TypeError):
        run(runner, dom_page.fill("#text", 123))  # type: ignore[arg-type]
    with pytest.raises(RWeblyError, match="not fillable"):
        run(runner, dom_page.fill("#heading", "x"))
    with pytest.raises(RWeblyError, match="not fillable"):
        run(runner, dom_page.fill("#checkbox", "x"))
    with pytest.raises(RWeblyError, match="not fillable"):
        run(runner, dom_page.fill("#readonly", "x"))
    with pytest.raises(RWeblyError, match="not fillable"):
        run(runner, dom_page.fill("#disabled", "x"))
    with pytest.raises(RWeblyError, match="set_input_files"):
        run(runner, dom_page.fill("#file", "C:/tmp/x.txt"))
    with pytest.raises(ElementNotFoundError):
        run(runner, dom_page.fill("#not-there", "x", timeout=0.25))


def test_fill_replaces_existing_value(runner, dom_page) -> None:
    assert run(runner, dom_page.input_value("#text")) == "hello"
    run(runner, dom_page.fill("#text", "a"))
    run(runner, dom_page.fill("#text", "replacement"))
    assert run(runner, dom_page.input_value("#text")) == "replacement"


# ---------------------------------------------------------------------------
# type & press
# ---------------------------------------------------------------------------


def test_type_appends_character_by_character(runner, dom_page) -> None:
    run(runner, dom_page.fill("#text", ""))
    run(runner, dom_page.type("#text", "Typed 123!"))
    assert run(runner, dom_page.input_value("#text")) == "Typed 123!"
    assert run(runner, dom_page.evaluate("window.__inputs")) >= 10


def test_type_empty_delay_and_unicode(runner, dom_page) -> None:
    run(runner, dom_page.fill("#text", ""))
    run(runner, dom_page.type("#text", "", delay=0.01))
    assert run(runner, dom_page.input_value("#text")) == ""
    run(runner, dom_page.type("#text", "ab", delay=0.02))
    assert run(runner, dom_page.input_value("#text")) == "ab"
    run(runner, dom_page.fill("#text", ""))
    run(runner, dom_page.type("#text", "Tiếng Việt"))
    assert run(runner, dom_page.input_value("#text")) == "Tiếng Việt"


def test_type_newline_and_punctuation(runner, dom_page) -> None:
    run(runner, dom_page.fill("#textarea", ""))
    run(runner, dom_page.type("#textarea", "a\nb;c/d-e"))
    assert run(runner, dom_page.input_value("#textarea")) == "a\nb;c/d-e"


def test_press_enter_and_shortcuts(runner, dom_page) -> None:
    import sys

    run(runner, dom_page.fill("#text", "old"))
    select_all = "Meta+A" if sys.platform == "darwin" else "Control+A"
    run(runner, dom_page.press("#text", select_all))
    run(runner, dom_page.type("#text", "new"))
    assert run(runner, dom_page.input_value("#text")) == "new"
    run(runner, dom_page.fill("#text", "abc"))
    run(runner, dom_page.press("#text", "Backspace"))
    assert run(runner, dom_page.input_value("#text")) == "ab"
    run(runner, dom_page.press("#text", "ArrowLeft"))
    run(runner, dom_page.press("#text", "Delete"))
    assert run(runner, dom_page.input_value("#text")) == "a"
    run(runner, dom_page.fill("#textarea", ""))
    run(runner, dom_page.press("#textarea", "Shift+A"))
    assert run(runner, dom_page.input_value("#textarea")) == "A"
    keys = run(runner, dom_page.evaluate("window.__keydowns.slice(-1)[0]"))
    assert keys == "A+shift"


def test_press_modifier_combos_and_plus(runner, dom_page) -> None:
    run(runner, dom_page.focus("#text"))
    run(runner, dom_page.press("#text", "Control+Shift+Z"))
    run(runner, dom_page.press("#text", "+"))
    keys = run(runner, dom_page.evaluate("window.__keydowns.slice(-2)"))
    assert keys[0] == "Z+ctrl+shift"
    assert keys[1] == "+"


def test_press_invalid_key_names(runner, dom_page) -> None:
    with pytest.raises(ValueError):
        run(runner, dom_page.press("#text", "NotAKey"))
    with pytest.raises(ValueError):
        run(runner, dom_page.press("#text", "Hyper+A"))
    with pytest.raises(ValueError):
        run(runner, dom_page.press("#text", ""))


def test_press_tab_moves_focus(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.focus("#link"))
    run(runner, page.press("#link", "Tab"))
    assert run(runner, page.evaluate("document.activeElement.id")) == "name"


# ---------------------------------------------------------------------------
# select_option
# ---------------------------------------------------------------------------


def test_select_option_by_label_value_and_index(runner, dom_page) -> None:
    assert run(runner, dom_page.input_value("#select")) == "g"
    assert run(runner, dom_page.select_option("#select", label="Blue")) == ["b"]
    assert run(runner, dom_page.input_value("#select")) == "b"
    assert run(runner, dom_page.select_option("#select", value="r")) == ["r"]
    assert run(runner, dom_page.input_value("#select")) == "r"
    assert run(runner, dom_page.select_option("#select", index=1)) == ["g"]
    assert run(runner, dom_page.input_value("#select")) == "g"


def test_select_option_fires_events(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/form.html")))
    run(
        runner,
        page.evaluate(
            "window.__selEvents = []; const el = document.getElementById('color');"
            "el.addEventListener('input', () => window.__selEvents.push('input'));"
            "el.addEventListener('change', () => window.__selEvents.push('change'));"
        ),
    )
    assert run(runner, page.select_option("#color", value="blue")) == ["blue"]
    assert run(runner, page.evaluate("window.__selEvents")) == ["input", "change"]
    assert run(runner, page.input_value("#color")) == "blue"


def test_select_option_invalid_arguments_and_missing_option(runner, dom_page) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        run(runner, dom_page.select_option("#select"))
    with pytest.raises(ValueError, match="exactly one"):
        run(runner, dom_page.select_option("#select", value="r", label="Red"))
    with pytest.raises(RWeblyError, match="option not found"):
        run(runner, dom_page.select_option("#select", value="purple"))
    with pytest.raises(RWeblyError, match="option not found"):
        run(runner, dom_page.select_option("#select", label="Purple"))
    with pytest.raises(RWeblyError, match="option not found"):
        run(runner, dom_page.select_option("#select", index=99))
    with pytest.raises(RWeblyError, match="option not found"):
        run(runner, dom_page.select_option("#select", index=-1))


def test_select_option_multiple_accumulates(runner, dom_page) -> None:
    assert run(runner, dom_page.select_option("#multi", value="a")) == ["a"]
    assert run(runner, dom_page.select_option("#multi", value="c")) == ["a", "c"]
    assert run(runner, dom_page.select_option("#multi", label="Beta")) == ["a", "b", "c"]


def test_select_option_on_handle(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#select"))
    assert run(runner, handle.select_option(value="b")) == ["b"]
    assert run(runner, dom_page.input_value("#select")) == "b"


# ---------------------------------------------------------------------------
# set_input_files
# ---------------------------------------------------------------------------


def test_set_input_files_single_and_multiple(runner, dom_page, test_assets_dir: Path) -> None:
    first = test_assets_dir / "upload.txt"
    second = test_assets_dir / "upload2.txt"
    run(runner, dom_page.set_input_files("#file", str(first)))
    assert run(runner, dom_page.evaluate("document.getElementById('file').files[0].name")) == "upload.txt"
    assert run(runner, dom_page.evaluate("document.getElementById('file').files.length")) == 1
    run(runner, dom_page.set_input_files("#file", [first, second]))
    names = run(runner, dom_page.evaluate("Array.from(document.getElementById('file').files).map(f => f.name)"))
    assert names == ["upload.txt", "upload2.txt"]
    # An empty list is accepted without raising.
    run(runner, dom_page.set_input_files("#file", []))


def test_set_input_files_errors(runner, dom_page, test_assets_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        run(runner, dom_page.set_input_files("#file", test_assets_dir / "missing.txt"))
    with pytest.raises(TypeError):
        run(runner, dom_page.set_input_files("#file", 123))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        run(runner, dom_page.set_input_files("#file", [123]))  # type: ignore[list-item]
    with pytest.raises(TypeError):
        run(runner, dom_page.set_input_files("#file", {"a": 1}))  # type: ignore[arg-type]


def test_set_input_files_on_locator(runner, dom_page, test_assets_dir: Path) -> None:
    run(runner, dom_page.locator("#file").set_input_files(test_assets_dir / "upload.txt"))
    assert run(runner, dom_page.evaluate("document.getElementById('file').files[0].name")) == "upload.txt"


# ---------------------------------------------------------------------------
# Waiting on elements
# ---------------------------------------------------------------------------


def test_wait_for_selector_late_element_and_locator_wait_for(runner, dom_page) -> None:
    run(runner, dom_page.click("#add-button"))
    handle = run(runner, dom_page.wait_for_selector(".added", timeout=3))
    assert run(runner, handle.text_content()) == "Added later"
    # Locator.wait_for resolves once the element is attached/visible.
    handle = run(runner, dom_page.wait_for_selector("#add-button"))
    run(runner, handle.click())
    run(runner, dom_page.wait_for_function("document.querySelectorAll('.added').length === 2", timeout=2))
    run(runner, dom_page.locator(".added").last.wait_for(state="visible", timeout=2))
    assert run(runner, dom_page.locator(".added").count()) == 2


def test_handle_methods_on_removed_element(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#button"))
    run(runner, dom_page.evaluate("document.getElementById('button').remove()"))
    with pytest.raises(StaleElementError):
        run(runner, handle.click())
    with pytest.raises(StaleElementError):
        run(runner, handle.focus())
    with pytest.raises(StaleElementError):
        run(runner, handle.fill("x"))
    with pytest.raises(StaleElementError):
        run(runner, handle.text_content())


def test_force_click_on_detached_handle_still_stale(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#button"))
    run(runner, handle.dispose())
    with pytest.raises(StaleElementError):
        run(runner, handle.click(force=True))
