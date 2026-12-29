"""Small internal helpers shared across RWebly modules."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

UNSET = object()


def ensure_timeout(timeout: float | None, default: float = 30.0) -> float:
    """Return a positive timeout in seconds."""
    value = default if timeout is None else float(timeout)
    if value <= 0:
        raise ValueError("timeout must be greater than zero")
    return value


def compact_json(value: Any) -> str:
    """Serialize a CDP payload without needless whitespace."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def normalize_viewport(viewport: Any, default: tuple[int, int] = (1280, 720)) -> dict[str, Any] | None:
    """Normalize ``None``, ``(w, h)`` or a mapping into a viewport dict.

    Returns ``None`` when no viewport override should be applied.
    """
    if viewport is None:
        return None
    if viewport is UNSET:
        viewport = default
    if isinstance(viewport, Mapping):
        if "width" not in viewport or "height" not in viewport:
            raise ValueError("viewport mapping requires 'width' and 'height'")
        width = viewport["width"]
        height = viewport["height"]
        dsf = viewport.get("device_scale_factor", viewport.get("dsf", 1.0))
        mobile = viewport.get("mobile", viewport.get("is_mobile", False))
        touch = viewport.get("has_touch", False)
    elif isinstance(viewport, (tuple, list)) and len(viewport) == 2:
        width, height = viewport
        dsf = 1.0
        mobile = False
        touch = False
    else:
        raise TypeError("viewport must be None, a (width, height) tuple or a mapping")
    if isinstance(width, bool) or isinstance(height, bool):
        raise ValueError("viewport width and height must be integers")
    width_i, height_i = int(width), int(height)
    if width_i <= 0 or height_i <= 0:
        raise ValueError("viewport width and height must be positive")
    dsf_f = float(dsf)
    if not dsf_f > 0:
        raise ValueError("device_scale_factor must be positive")
    return {
        "width": width_i,
        "height": height_i,
        "device_scale_factor": dsf_f,
        "mobile": bool(mobile),
        "has_touch": bool(touch),
    }


def require_nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


def headers_to_dict(headers: Mapping[str, Any] | None, name: str = "headers") -> dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, Mapping):
        raise TypeError(f"{name} must be a mapping")
    result: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{name} keys must be non-empty strings")
        result[key] = str(value)
    return result
