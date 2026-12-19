"""phone-agent-lite: devices | dump | tap | type | swipe | back | run | record | replay"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path

from . import __version__, actions, ui
from .adb import Adb, AdbError
from .flow import Flow, replay
from .llm import LLMError, Provider, ask
from .loop import Hooks, run_task
from .policy import DEFAULT_CONFIRM, Policy

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_ADB = 0, 1, 2, 3
STATE = Path(".phone-agent")


def adb_from(args: argparse.Namespace) -> Adb:
    return Adb(args.serial, getattr(args, "dry_run", False))


def provider(args: argparse.Namespace) -> Provider:
    cfg: dict[str, str] = {}
    f = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "phone-agent-lite" / "config.toml"
    if f.exists():
        cfg = tomllib.loads(f.read_text(encoding="utf-8")).get("provider", {})
    key_env = args.api_key_env or cfg.get("api_key_env", "PAL_API_KEY")
    model = args.model or os.environ.get("PAL_MODEL") or cfg.get("model", "")
    if not model:
        raise ValueError(
            "no model: pass --model, set PAL_MODEL or add [provider] model to ~/.config/phone-agent-lite/config.toml"
        )
    return Provider(
        args.provider or os.environ.get("PAL_PROVIDER") or cfg.get("kind", "openai"),
        args.base_url or os.environ.get("PAL_BASE_URL") or cfg.get("base_url", "http://localhost:11434/v1"),
        model,
        os.environ.get(key_env, ""),
    )


def policy_from(args: argparse.Namespace) -> Policy:
    allow = list(args.allow_app or [])
    if args.app and args.app not in allow:
        allow.append(args.app)
    return Policy(allow, re.compile(args.confirm, re.I) if args.confirm else DEFAULT_CONFIRM)


def tty_confirm(msg: str) -> bool:
    if not sys.stdin.isatty():
        print(f"[phone] {msg} (no terminal: declined)")
        return False
    return input(f"[phone] {msg} [y/N] ").strip().lower() in ("y", "yes")


def cmd_devices(args: argparse.Namespace) -> int:
    for serial, state in adb_from(args).devices():
        print(f"{serial}\t{state}")
    return EXIT_OK


def save_last(els: list[ui.Element]) -> None:
    STATE.mkdir(exist_ok=True)
    (STATE / "last.json").write_text(
        json.dumps([[e.index, e.cls, e.text, e.rid, list(e.bounds)] for e in els]), encoding="utf-8"
    )


def fresh_element(adb: Adb, index: int) -> ui.Element:
    """The element for a number from the last `dump`, refused if the screen has changed since."""
    last = STATE / "last.json"
    if not last.exists():
        raise ValueError("run `dump` first: element numbers come from a dump")
    saved = {r[0]: r for r in json.loads(last.read_text(encoding="utf-8"))}
    els = ui.parse(adb.dump_ui())
    now = next((e for e in els if e.index == index), None)
    if now is None or index not in saved or [now.cls, now.text, now.rid, list(now.bounds)] != saved[index][1:]:
        raise ValueError(f"element {index} changed since your last dump; run `dump` again")
    return now


def cmd_dump(args: argparse.Namespace) -> int:
    adb = adb_from(args)
    xml = adb.dump_ui()
    els = ui.parse(xml)
    save_last(els)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "index": e.index,
                        "class": e.cls,
                        "text": e.text,
                        "desc": e.desc,
                        "resource-id": e.rid,
                        "bounds": list(e.bounds),
                        "clickable": e.clickable,
                        "checked": e.checked,
                        "password": e.password,
                    }
                    for e in els
                ],
                indent=2,
            )
        )
    else:
        print(f"foreground: {ui.foreground_package(xml) or '?'}\n{ui.compact(els)}")
    return EXIT_OK


def cmd_tap(args: argparse.Namespace) -> int:
    adb = adb_from(args)
    if args.x is not None and args.y is not None:
        adb.tap(args.x, args.y)
    else:
        x, y = actions.tap(adb, fresh_element(adb, args.index))
        print(f"tapped ({x}, {y})")
    return EXIT_OK


def cmd_type(args: argparse.Namespace) -> int:
    adb = adb_from(args)
    actions.type_into(adb, fresh_element(adb, args.index), args.text, not args.append)
    return EXIT_OK


def cmd_swipe(args: argparse.Namespace) -> int:
    adb = adb_from(args)
    actions.swipe(adb, args.direction, adb.window_size())
    return EXIT_OK


def cmd_key(args: argparse.Namespace) -> int:
    actions.key(adb_from(args), args.name)
    return EXIT_OK


def cmd_run(args: argparse.Namespace, record: bool = False) -> int:
    adb = adb_from(args)
    p = provider(args)
    res = run_task(
        adb,
        lambda text, png: ask(p, text, png),
        args.task,
        args.app,
        policy_from(args),
        args.max_steps,
        args.vision,
        Hooks(confirm=tty_confirm, pause=tty_confirm),
    )
    print(("done: " if res.ok else "stopped: ") + res.summary)
    if args.dry_run:
        print("dry run: these adb commands would have changed the phone:")
        print(
            "\n".join(
                " ".join(c) for c in adb.log if c[-3:-2] != ["devices"] and any(w in c for w in ("input", "monkey"))
            )
        )
    if record and res.ok:
        out = Path(args.out)
        Flow(args.app or "", res.flow).save(out)
        print(
            f"recorded {len(res.flow)} steps to {out}. Add `expect` steps by hand, then: phone-agent-lite replay {out}"
        )
    return EXIT_OK if res.ok else EXIT_FAIL


def cmd_replay(args: argparse.Namespace) -> int:
    flow = Flow.load(Path(args.flow))
    res = replay(adb_from(args), flow)
    print(f"replayed {res.steps_run}/{len(flow.steps)} steps: {'PASS' if res.ok else 'FAIL ' + res.error}")
    return EXIT_OK if res.ok else EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="phone-agent-lite", description="Operate Android apps over adb with any model.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s: argparse.ArgumentParser) -> None:
        s.add_argument("--serial", "-s", help="adb device serial (or ip:port)")
        s.add_argument(
            "--dry-run",
            action="store_true",
            help="read the screen, but only print the adb commands that would change the phone",
        )

    def model(s: argparse.ArgumentParser) -> None:
        s.add_argument("task")
        s.add_argument(
            "--app", help="package to launch first, e.g. com.android.settings (also allowed in the foreground)"
        )
        s.add_argument(
            "--allow-app", action="append", help="another package that may be in the foreground (repeatable)"
        )
        s.add_argument(
            "--vision", action="store_true", help="attach the screenshot (set-of-mark with the [vision] extra)"
        )
        s.add_argument("--max-steps", type=int, default=20)
        s.add_argument("--confirm", help="regex of labels that need a yes (default: send|pay|delete|buy|...)")
        s.add_argument("--provider", choices=["openai", "anthropic"])
        s.add_argument("--base-url")
        s.add_argument("--model")
        s.add_argument(
            "--api-key-env", help="name of the environment variable that holds the key (default PAL_API_KEY)"
        )

    for name, fn in (("devices", cmd_devices),):
        s = sub.add_parser(name)
        common(s)
        s.set_defaults(fn=fn)
    d = sub.add_parser("dump", help="numbered screen elements")
    common(d)
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_dump)
    t = sub.add_parser("tap")
    common(t)
    t.add_argument("index", type=int, nargs="?")
    t.add_argument("--x", type=int)
    t.add_argument("--y", type=int)
    t.set_defaults(fn=cmd_tap)
    ty = sub.add_parser("type")
    common(ty)
    ty.add_argument("index", type=int)
    ty.add_argument("text")
    ty.add_argument("--append", action="store_true")
    ty.set_defaults(fn=cmd_type)
    sw = sub.add_parser("swipe")
    common(sw)
    sw.add_argument("direction", choices=["up", "down", "left", "right"])
    sw.set_defaults(fn=cmd_swipe)
    for k in ("back", "home"):
        s = sub.add_parser(k)
        common(s)
        s.set_defaults(fn=cmd_key, name=k)
    r = sub.add_parser("run", help="let the model do a task")
    common(r)
    model(r)
    r.set_defaults(fn=cmd_run)
    rec = sub.add_parser("record", help="run a task and save the steps as a flow file")
    common(rec)
    model(rec)
    rec.add_argument("--out", default="flow.json")
    rec.set_defaults(fn=lambda a: cmd_run(a, record=True))
    rp = sub.add_parser("replay", help="run a flow without a model; exit 1 if a step or expect fails")
    common(rp)
    rp.add_argument("flow")
    rp.set_defaults(fn=cmd_replay)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except AdbError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ADB
    except (ValueError, actions.Refused, actions.UnsupportedText, LLMError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
