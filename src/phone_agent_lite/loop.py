"""observe -> decide -> act -> observe again. One model call per step, with a short text history instead of a chat transcript."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import actions, ui
from .adb import Adb
from .annotate import annotate
from .flow import selector_of
from .llm import Reply
from .policy import Policy

Decide = Callable[[str, bytes | None], Reply]


@dataclass
class Hooks:
    say: Callable[[str], None] = print
    confirm: Callable[[str], bool] = lambda _msg: False
    pause: Callable[[str], bool] = lambda _msg: False
    sleep: Callable[[float], None] = time.sleep


@dataclass
class Result:
    ok: bool
    summary: str
    steps: int
    flow: list[dict[str, Any]] = field(default_factory=list)


def screen_text(task: str, history: list[str], els: list[ui.Element], pkg: str) -> str:
    done = "\n".join(f"{i}. {h}" for i, h in enumerate(history[-8:], max(1, len(history) - 7))) or "(nothing yet)"
    return (
        f"Task: {task}\n\nSo far:\n{done}\n\nForeground app: {pkg or '(unknown)'}\nScreen elements:\n{ui.compact(els)}"
    )


def run_task(
    adb: Adb,
    decide: Decide,
    task: str,
    app: str | None,
    policy: Policy,
    max_steps: int = 20,
    vision: bool = False,
    hooks: Hooks | None = None,
    settle: float = 1.0,
) -> Result:
    h = hooks or Hooks()
    flow: list[dict[str, Any]] = []
    history: list[str] = []
    if app:
        adb.launch(app)
        flow.append({"launch": app})
        h.sleep(settle * 2)
    size = adb.window_size()
    for step in range(1, max_steps + 1):
        xml = adb.dump_ui()
        els = ui.parse(xml)
        pkg = ui.foreground_package(xml)
        if not policy.foreground_ok(pkg):
            if not h.pause(
                f"'{pkg}' is in the foreground, not an allowed app. Switch back and press Enter to continue, or answer no to stop."
            ):
                return Result(False, f"stopped: {pkg} came to the foreground", step - 1, flow)
            continue
        png = None
        if vision or not els:
            png = adb.screencap()
            if vision and els:
                try:
                    png = annotate(png, els)
                except ImportError:
                    pass
        reply = decide(screen_text(task, history, els, pkg), png)
        name, a = reply.name, reply.args
        if name is None:
            history.append("the model gave no action; choose a tool")
            continue
        if name == "done":
            return Result(True, str(a.get("summary", reply.text)), step, flow)
        e = next((x for x in els if x.index == int(a.get("index", 0) or 0)), None) if name in ("tap", "type") else None
        if name in ("tap", "type") and e is None:
            history.append(f"{name}: there is no element {a.get('index')} on this screen")
            continue
        if policy.password_refused(name, e):
            history.append(f"type [{a.get('index')}]: refused, password fields are for the user")
            h.say("[phone] refused to type into a password field: please type it yourself")
            continue
        why = policy.needs_confirm(name, e)
        if why and not h.confirm(f"{why}. Allow?"):
            history.append(f"tap [{e.index if e else '?'}]: the user declined")
            continue
        try:
            if name == "tap" and e:
                actions.tap(adb, e)
                flow.append({"tap": selector_of(e, els)})
                history.append(f'tap [{e.index}] "{e.label}"')
            elif name == "type" and e:
                actions.type_into(adb, e, str(a.get("text", "")))
                flow.append({"type": {"into": selector_of(e, els), "text": str(a.get("text", ""))}})
                history.append(f'type "{a.get("text", "")}" into [{e.index}] "{e.label}"')
            elif name == "swipe":
                actions.swipe(adb, str(a.get("direction", "up")), size)
                flow.append({"swipe": str(a.get("direction", "up"))})
                history.append(f"swipe {a.get('direction', 'up')}")
            elif name in ("back", "home"):
                actions.key(adb, name)
                flow.append({name: True})
                history.append(name)
            elif name == "launch":
                adb.launch(str(a.get("package", "")))
                flow.append({"launch": str(a.get("package", ""))})
                history.append(f"launch {a.get('package')}")
            elif name == "wait":
                h.sleep(min(float(a.get("seconds", 1) or 1), 10))
                history.append("wait")
            else:
                history.append(f"unknown tool {name}")
        except (actions.UnsupportedText, ValueError) as error:
            history.append(f"{name}: {error}")
        h.say(f"[phone] step {step}: {history[-1]}")
        h.sleep(settle)
    return Result(False, f"stopped after {max_steps} steps without finishing", max_steps, flow)
