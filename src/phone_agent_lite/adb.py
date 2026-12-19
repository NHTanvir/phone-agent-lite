"""adb through argv lists only. Reads always run; with dry_run the commands that change the phone are only recorded."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field

Runner = Callable[[list[str], float], "subprocess.CompletedProcess[bytes]"]

MUTATING = {"input", "monkey", "am", "pm", "settings"}


class AdbError(Exception):
    pass


def default_runner(argv: list[str], timeout: float) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as error:
        raise AdbError("adb was not found on PATH; install Android platform-tools") from error
    except subprocess.TimeoutExpired as error:
        raise AdbError(f"adb timed out after {timeout:.0f}s: {' '.join(argv[:4])}") from error


@dataclass
class Adb:
    serial: str | None = None
    dry_run: bool = False
    runner: Runner = default_runner
    log: list[list[str]] = field(default_factory=list)

    def argv(self, *args: str) -> list[str]:
        return ["adb", *(["-s", self.serial] if self.serial else []), *args]

    def run(self, *args: str, timeout: float = 30, mutating: bool = False) -> bytes:
        argv = self.argv(*args)
        self.log.append(argv)
        if mutating and self.dry_run:
            return b""
        r = self.runner(argv, timeout)
        if r.returncode != 0:
            raise AdbError(
                f"adb {' '.join(args[:3])} failed: {(r.stderr or r.stdout).decode('utf-8', 'replace').strip()[:300]}"
            )
        return r.stdout

    def devices(self) -> list[tuple[str, str]]:
        out = self.run("devices", "-l").decode("utf-8", "replace")
        return [(parts[0], parts[1]) for ln in out.splitlines()[1:] if (parts := ln.split()) and len(parts) >= 2]

    def screencap(self) -> bytes:
        """PNG bytes streamed to the host: nothing is written on the phone, so no storage paths can go wrong."""
        return self.run("exec-out", "screencap", "-p", timeout=30)

    def dump_ui(self) -> str:
        try:
            raw = self.run("exec-out", "uiautomator", "dump", "/dev/tty", timeout=30).decode("utf-8", "replace")
            m = re.search(r"<\?xml.*</hierarchy>", raw, re.S)
            if m:
                return m.group(0)
        except AdbError:
            pass
        self.run("shell", "uiautomator", "dump", "/sdcard/window_dump.xml")
        return self.run("exec-out", "cat", "/sdcard/window_dump.xml").decode("utf-8", "replace")

    def tap(self, x: int, y: int) -> None:
        self.run("shell", "input", "tap", str(x), str(y), mutating=True)

    def long_press(self, x: int, y: int, ms: int = 800) -> None:
        self.run("shell", "input", "swipe", str(x), str(y), str(x), str(y), str(ms), mutating=True)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.run("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms), mutating=True)

    def text(self, escaped: str) -> None:
        self.run("shell", "input", "text", escaped, mutating=True)

    def keyevent(self, code: int) -> None:
        self.run("shell", "input", "keyevent", str(code), mutating=True)

    def launch(self, package: str) -> None:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+", package):
            raise AdbError(f"'{package}' is not a valid Android package name")
        self.run("shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1", mutating=True)

    def window_size(self) -> tuple[int, int]:
        out = self.run("shell", "wm", "size").decode("utf-8", "replace")
        m = re.search(r"(\d+)x(\d+)", out)
        return (int(m.group(1)), int(m.group(2))) if m else (1080, 1920)
