"""Guardrails: app allowlist, confirmation for risky labels, no typing into password fields."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ui import Element

DEFAULT_CONFIRM = re.compile(
    r"\b(send|pay|delete|buy|purchase|order|remove|transfer|confirm|submit|post|uninstall)\b", re.I
)


@dataclass
class Policy:
    allow_apps: list[str] = field(default_factory=list)
    confirm: re.Pattern[str] = DEFAULT_CONFIRM

    def foreground_ok(self, package: str) -> bool:
        """An empty allowlist allows everything; the system UI and the launcher are always fine."""
        if not self.allow_apps or not package:
            return True
        return package in self.allow_apps or package.startswith(
            ("com.android.systemui", "com.android.launcher", "com.google.android.apps.nexuslauncher")
        )

    def needs_confirm(self, action: str, e: Element | None) -> str | None:
        if e is not None and action == "tap" and self.confirm.search(e.label):
            return f'"{e.label}" may send, pay, delete or buy something'
        return None

    def password_refused(self, action: str, e: Element | None) -> bool:
        return action == "type" and e is not None and e.password
