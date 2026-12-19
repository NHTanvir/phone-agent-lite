# phone-agent-lite: let an AI agent operate Android apps over adb, with any model

```
uvx phone-agent-lite devices
uvx phone-agent-lite dump                                   # numbered screen elements from `uiautomator dump`
uvx phone-agent-lite run --app com.android.settings --model llama3.2 "turn on dark mode"
uvx phone-agent-lite record --app com.android.settings --model llama3.2 "turn on dark mode" --out dark.json
uvx phone-agent-lite replay dark.json                       # no model; exit 1 if a step or an expect fails
```

Flow file (`record` writes it, you can add `expect` steps):

```json
{ "app": "com.android.settings", "steps": [
  { "launch": "com.android.settings" },
  { "tap": { "text": "Display" } },
  { "tap": { "text": "Dark theme" } },
  { "expect": { "text": "Dark theme", "checked": true } } ] }
```

- **Any model, no code.** OpenAI-compatible (Ollama, LM Studio, vLLM, OpenRouter, OpenAI) or Anthropic: `--provider`, `--base-url`, `--model`, and the key from an environment variable (`--api-key-env`, default `PAL_API_KEY`); or `~/.config/phone-agent-lite/config.toml` with `[provider]`. Models without tool calling can answer in JSON.
- **Text first, cheap.** The screen is the accessibility tree as a numbered list (text, content-desc, resource-id, flags). The screenshot is attached only with `--vision` or when the tree is empty (webviews); set-of-mark boxes need the `[vision]` extra (Pillow).
- **Robust adb.** argv lists only; screenshots stream with `exec-out screencap -p` (nothing is written on the phone); `--serial` for a device, emulator or Wi-Fi adb.
- **Guardrails.** The app you launch (and `--allow-app`) is the only app allowed in the foreground; anything else pauses the run. Labels like send/pay/delete/buy ask for a yes (declined without a terminal). It never types into password fields. `--dry-run` reads the screen but only prints the adb commands that would change the phone.
- **Replay for QA.** Selectors try resource-id, text, content-desc, then bounds. Exit code 1 on a failed step or expect, so it runs in CI.

Exit codes: 0 ok, 1 task not finished / replay failed, 2 usage or model error, 3 adb problem, 130 Ctrl+C.

## Limits

- `adb shell input text` types ASCII only (spaces become `%s`); non-ASCII text is refused. A literal `%` may be mangled by the phone's shell.
- Not run against a real phone or emulator in this build environment: adb is exercised only through fakes.
- Android only; no exploration/documentation phase, no iOS, no on-device app.

MIT licensed.
