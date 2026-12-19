"""Actions on a phone: tap by element or point, type with the right escaping, swipe, keys."""

from __future__ import annotations

from .adb import Adb
from .ui import Element

KEYS = {"back": 4, "home": 3, "enter": 66, "recents": 187, "delete": 67, "tab": 61}
SHELL_UNSAFE = set("\\'\"`$&|;<>()*?~#{}[]!^")


class UnsupportedText(Exception):
    pass


class Refused(Exception):
    pass


def escape_text(text: str) -> str:
    """`adb shell input text` goes through the phone's shell: spaces become %s and every shell character is backslash-escaped. ASCII only."""
    if not text.isascii():
        raise UnsupportedText("`input text` types ASCII only; non-ASCII text is not supported")
    return "".join("%s" if c == " " else ("\\" + c if c in SHELL_UNSAFE else c) for c in text)


def tap(adb: Adb, e: Element) -> tuple[int, int]:
    x, y = e.center
    adb.tap(x, y)
    return x, y


def type_into(adb: Adb, e: Element, text: str, clear: bool = True) -> None:
    if e.password:
        raise Refused("this is a password field: type it yourself")
    escaped = escape_text(text)
    tap(adb, e)
    if clear and e.text:
        adb.keyevent(123)  # move to end
        for _ in range(min(len(e.text) + 2, 120)):
            adb.keyevent(KEYS["delete"])
    adb.text(escaped)


def swipe(adb: Adb, direction: str, size: tuple[int, int]) -> None:
    w, h = size
    cx, cy = w // 2, h // 2
    spans = {
        "up": (cx, int(h * 0.75), cx, int(h * 0.25)),
        "down": (cx, int(h * 0.25), cx, int(h * 0.75)),
        "left": (int(w * 0.8), cy, int(w * 0.2), cy),
        "right": (int(w * 0.2), cy, int(w * 0.8), cy),
    }
    if direction not in spans:
        raise ValueError(
            "direction must be up, down, left or right (up scrolls the content up, revealing what is below)"
        )
    adb.swipe(*spans[direction])


def key(adb: Adb, name: str) -> None:
    if name not in KEYS:
        raise ValueError(f"unknown key '{name}'; known: {', '.join(KEYS)}")
    adb.keyevent(KEYS[name])
