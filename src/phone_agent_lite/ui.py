"""uiautomator dump XML -> numbered elements and a compact text list for the model."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


@dataclass
class Element:
    index: int
    cls: str
    text: str
    desc: str
    rid: str
    package: str
    bounds: tuple[int, int, int, int]
    clickable: bool
    long_clickable: bool
    scrollable: bool
    checkable: bool
    checked: bool
    enabled: bool
    password: bool
    focused: bool

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def label(self) -> str:
        return self.text or self.desc or self.rid.split("/")[-1]

    @property
    def interactive(self) -> bool:
        return (
            self.clickable or self.long_clickable or self.scrollable or self.checkable or self.cls.endswith("EditText")
        )


def _b(v: str | None) -> bool:
    return v == "true"


def parse(xml: str) -> list[Element]:
    """Elements that can be acted on or that carry text. Empty containers are skipped; the numbers are stable for one dump."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as error:
        raise ValueError(f"the UI dump is not valid XML: {error}") from error
    out: list[Element] = []
    for n in root.iter("node"):
        m = BOUNDS.fullmatch(n.get("bounds", ""))
        if not m:
            continue
        e = Element(
            0,
            n.get("class", ""),
            n.get("text", ""),
            n.get("content-desc", ""),
            n.get("resource-id", ""),
            n.get("package", ""),
            (int(m[1]), int(m[2]), int(m[3]), int(m[4])),
            _b(n.get("clickable")),
            _b(n.get("long-clickable")),
            _b(n.get("scrollable")),
            _b(n.get("checkable")),
            _b(n.get("checked")),
            _b(n.get("enabled")),
            _b(n.get("password")),
            _b(n.get("focused")),
        )
        if e.interactive or e.text or e.desc:
            e.index = len(out) + 1
            out.append(e)
    return out


def foreground_package(xml: str) -> str:
    """The package of the first node: whichever app owns the screen."""
    try:
        for n in ET.fromstring(xml).iter("node"):
            if n.get("package"):
                return n.get("package", "")
    except ET.ParseError:
        pass
    return ""


def compact(els: list[Element], limit: int = 120) -> str:
    lines = []
    for e in els[:limit]:
        flags = [
            f
            for f, on in (
                ("clickable", e.clickable),
                ("scrollable", e.scrollable),
                ("checked", e.checked),
                ("unchecked", e.checkable and not e.checked),
                ("password", e.password),
                ("disabled", not e.enabled),
                ("focused", e.focused),
            )
            if on
        ]
        extra = f' desc="{e.desc}"' if e.desc and e.text else ""
        rid = " id=" + e.rid.split("/")[-1] if e.rid else ""
        tags = " (" + ", ".join(flags) + ")" if flags else ""
        lines.append(f'[{e.index}] {e.cls.split(".")[-1]} "{e.label}"{extra}{rid}{tags}')
    if len(els) > limit:
        lines.append(f"... {len(els) - limit} more elements not shown")
    return "\n".join(lines) or "(the screen has no readable elements; use --vision)"
