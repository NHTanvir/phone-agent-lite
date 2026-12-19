"""Record a run as a flow of selectors and replay it without a model. `expect` steps make it a UI test."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import actions, ui
from .adb import Adb

SELECTOR_KEYS = ("resource-id", "text", "content-desc", "bounds")


def selector_of(e: ui.Element, all_els: list[ui.Element]) -> dict[str, Any]:
    """The most stable identifying attribute that is unique on this screen: resource-id, text, content-desc, bounds."""
    counts = (
        ("resource-id", e.rid, sum(1 for o in all_els if o.rid == e.rid)),
        ("text", e.text, sum(1 for o in all_els if o.text == e.text)),
        ("content-desc", e.desc, sum(1 for o in all_els if o.desc == e.desc)),
    )
    for key, val, count in counts:
        if val and count == 1:
            return {key: val}
    sel: dict[str, Any] = {}
    if e.rid:
        sel["resource-id"] = e.rid
    if e.text:
        sel["text"] = e.text
    if e.desc:
        sel["content-desc"] = e.desc
    if not sel:
        sel["bounds"] = list(e.bounds)
    return sel


def _matches(e: ui.Element, key: str, val: Any) -> bool:
    return (
        (key == "resource-id" and e.rid == val)
        or (key == "text" and e.text == val)
        or (key == "content-desc" and e.desc == val)
        or (key == "bounds" and list(e.bounds) == val)
    )


def resolve(sel: dict[str, Any], els: list[ui.Element]) -> ui.Element | None:
    """All given attributes must match; if nothing does, try them one at a time: resource-id, text, content-desc, bounds."""
    hit = [e for e in els if all(_matches(e, k, v) for k, v in sel.items())]
    if hit:
        return hit[0]
    for key in SELECTOR_KEYS:
        if key in sel:
            hit = [e for e in els if _matches(e, key, sel[key])]
            if hit:
                return hit[0]
    return None


@dataclass
class Flow:
    app: str
    steps: list[dict[str, Any]]

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"app": self.app, "steps": self.steps}, indent=2), encoding="utf-8")

    @staticmethod
    def load(path: Path) -> Flow:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
            raise ValueError("a flow file needs an `app` and a `steps` list")
        known = {"launch", "tap", "type", "swipe", "back", "home", "wait", "expect"}
        for i, s in enumerate(data["steps"], 1):
            if not isinstance(s, dict) or len(set(s) & known) != 1:
                raise ValueError(f"step {i}: exactly one of {sorted(known)} is required")
        return Flow(str(data.get("app", "")), data["steps"])


@dataclass
class ReplayResult:
    ok: bool
    steps_run: int
    error: str = ""


def replay(adb: Adb, flow: Flow, sleep: Callable[[float], None] = time.sleep, settle: float = 1.0) -> ReplayResult:
    n = 0
    for i, s in enumerate(flow.steps, 1):
        if "launch" in s:
            adb.launch(s["launch"])
        elif "back" in s or "home" in s:
            actions.key(adb, "back" if "back" in s else "home")
        elif "swipe" in s:
            actions.swipe(adb, s["swipe"], adb.window_size())
        elif "wait" in s:
            sleep(float(s["wait"]))
        elif "tap" in s or "type" in s:
            sel = s["tap"] if "tap" in s else s["type"].get("into", {})
            els = ui.parse(adb.dump_ui())
            e = resolve(sel, els)
            if e is None:
                return ReplayResult(False, n, f"step {i}: no element matches {sel}")
            if "tap" in s:
                actions.tap(adb, e)
            else:
                try:
                    actions.type_into(adb, e, str(s["type"]["text"]))
                except actions.Refused as error:
                    return ReplayResult(False, n, f"step {i}: {error}")
        elif "expect" in s:
            exp = s["expect"]
            sel = {k: exp[k] for k in ("resource-id", "text", "content-desc") if k in exp}
            ok, why = False, ""
            for _attempt in range(4):
                els = ui.parse(adb.dump_ui())
                e = resolve(sel, els) if sel else None
                present = exp.get("present", True)
                ok = (e is not None) == present and (e is None or "checked" not in exp or e.checked == exp["checked"])
                why = (
                    ""
                    if ok
                    else f"expected {exp} but found {('element ' + e.label + ' checked=' + str(e.checked)) if e else 'nothing'}"
                )
                if ok:
                    break
                sleep(1.0)
            if not ok:
                return ReplayResult(False, n, f"step {i}: {why}")
        n += 1
        sleep(settle)
    return ReplayResult(True, n)
