"""OpenAI-compatible and Anthropic over urllib. Vision is optional; a JSON reply is accepted when a model cannot call tools."""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

TOOLS: list[dict[str, Any]] = [
    {
        "name": "tap",
        "description": "Tap the element with this number from the screen list.",
        "parameters": {"type": "object", "properties": {"index": {"type": "integer"}}, "required": ["index"]},
    },
    {
        "name": "type",
        "description": "Type ASCII text into the text field with this number.",
        "parameters": {
            "type": "object",
            "properties": {"index": {"type": "integer"}, "text": {"type": "string"}},
            "required": ["index", "text"],
        },
    },
    {
        "name": "swipe",
        "description": "Swipe the screen. `up` scrolls down the content.",
        "parameters": {
            "type": "object",
            "properties": {"direction": {"enum": ["up", "down", "left", "right"]}},
            "required": ["direction"],
        },
    },
    {"name": "back", "description": "Press the Back key.", "parameters": {"type": "object", "properties": {}}},
    {"name": "home", "description": "Press the Home key.", "parameters": {"type": "object", "properties": {}}},
    {
        "name": "launch",
        "description": "Open an app by package name.",
        "parameters": {"type": "object", "properties": {"package": {"type": "string"}}, "required": ["package"]},
    },
    {
        "name": "wait",
        "description": "Wait for the screen to settle.",
        "parameters": {"type": "object", "properties": {"seconds": {"type": "number"}}},
    },
    {
        "name": "done",
        "description": "Finish: the task is complete or cannot be done.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]},
    },
]

SYSTEM = "You operate an Android phone for the user. Each turn you get the task, what you have done so far, and the current screen as numbered elements. Act with one tool per turn, using only numbers from the current screen. Never type passwords or payment details. Call done when the task is complete or impossible."
JSON_HINT = ' Reply with one JSON object only: {"tool": "tap|type|swipe|back|home|launch|wait|done", "args": {...}}.'


@dataclass
class Provider:
    kind: str  # openai | anthropic
    base_url: str
    model: str
    api_key: str = ""


@dataclass
class Reply:
    text: str
    name: str | None
    args: dict[str, Any]


class LLMError(Exception):
    pass


def build_request(
    p: Provider, task_text: str, png: bytes | None, tools: bool = True
) -> tuple[str, dict[str, str], dict[str, Any]]:
    system = SYSTEM + ("" if tools else JSON_HINT)
    if p.kind == "anthropic":
        content: list[dict[str, Any]] = []
        if png:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode()},
                }
            )
        content.append({"type": "text", "text": task_text})
        body: dict[str, Any] = {
            "model": p.model,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        if tools:
            body["tools"] = [
                {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in TOOLS
            ]
        return (
            f"{(p.base_url or 'https://api.anthropic.com').rstrip('/')}/v1/messages",
            {"content-type": "application/json", "x-api-key": p.api_key, "anthropic-version": "2023-06-01"},
            body,
        )
    parts: list[dict[str, Any]] = [{"type": "text", "text": task_text}]
    if png:
        parts.append(
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}
        )
    body = {
        "model": p.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": parts if png else task_text}],
    }
    if tools:
        body["tools"] = [{"type": "function", "function": t} for t in TOOLS]
        body["tool_choice"] = "auto"
    return (
        f"{(p.base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions",
        {"content-type": "application/json", **({"authorization": f"Bearer {p.api_key}"} if p.api_key else {})},
        body,
    )


def parse_reply(kind: str, data: dict[str, Any]) -> Reply:
    text, name = "", None
    args: dict[str, Any] = {}
    if kind == "anthropic":
        for b in data.get("content", []):
            if b.get("type") == "text":
                text += b.get("text", "")
            elif b.get("type") == "tool_use" and name is None:
                name, args = b.get("name"), b.get("input") or {}
    else:
        msg = (data.get("choices") or [{}])[0].get("message", {})
        text = msg.get("content") or ""
        calls = msg.get("tool_calls") or []
        if calls:
            fn = calls[0].get("function", {})
            name = fn.get("name")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
    if name is None and (m := re.search(r"\{.*\}", text, re.S)):
        try:
            j = json.loads(m.group(0))
            cand = j.get("tool") or j.get("action")
            if cand in {t["name"] for t in TOOLS}:
                name, args = cand, j.get("args") or {k: v for k, v in j.items() if k not in ("tool", "action")}
        except json.JSONDecodeError:
            pass
    return Reply(text, name, args)


def ask(p: Provider, task_text: str, png: bytes | None = None, timeout: float = 120) -> Reply:
    for tools in (True, False):
        url, headers, body = build_request(p, task_text, png, tools)
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return parse_reply(p.kind, json.load(resp))
        except urllib.error.HTTPError as error:
            if tools and error.code == 400:
                continue  # this server rejects `tools`: ask for a JSON reply instead
            raise LLMError(
                f"model server returned {error.code}: {error.read().decode('utf-8', 'replace')[:300]}"
            ) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise LLMError(f"cannot reach the model server: {error}") from error
    raise LLMError("the model server rejected the request")
