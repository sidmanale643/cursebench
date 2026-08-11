# CurseBench

profanity telemetry for agent sessions  ·  never writes  ·  never phones home

CurseBench scans local coding-agent chats and counts how many times users used abusive terms. Harnesses and models are compared by abusive-message rate. Terms are ranked by total uses. There is no attempt to decide who or what the abuse targets.

## Run it

CurseBench uses Python 3.11 or newer and has no runtime dependencies.

The fastest way to run CurseBench is with `uvx`, which pulls the published package and runs it without installing anything. Prefer `uvx` over `uv run`: `uv run` resolves the local project and rebuilds, while `uvx` runs the released tool directly.

```sh
uvx cursebench
```

If you are developing CurseBench from this checkout, use `uv run` instead:

```sh
uv run cursebench
```

Write the full machine-readable report to a file:

```sh
uvx cursebench --json cursebench-report.json
```

Print only JSON:

```sh
uvx cursebench --json
```

Scan selected harnesses or limit a quick validation run:

```sh
uvx cursebench --provider codex --provider claude
uvx cursebench --limit-sessions 25
```

Message excerpts are private and are not shown by default. Use `--examples` when you want to inspect why messages were classified:

```sh
uvx cursebench --examples 5
```

## Supported stores

| Harness | Default local store |
| --- | --- |
| Claude Code | `~/.claude/projects/**/*.jsonl` |
| Codex | `~/.codex/sessions/**/*.jsonl` |
| OpenCode | `~/.local/share/opencode/opencode.db` |
| Antigravity | `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl` |
| Cursor | `~/.cursor/projects/**/agent-transcripts/**/*.jsonl` |
| Grok Build | `~/.grok/sessions/*/*/chat_history.jsonl` |

Override a location with `--root HARNESS=PATH`. OpenCode expects a database path. The other harnesses expect a directory.

```sh
uvx cursebench --provider grok --root grok=/Volumes/archive/grok-sessions
```

Every adapter is read only. Parser health is included in both terminal and JSON reports. This makes a missing store or an incompatible format visible instead of quietly treating it as zero abuse.

## What is counted

The built-in vocabulary covers common English profanity, insults, direct abuse, and several explicit slurs that are used as abuse. Slur labels are masked in reports. Matches inside fenced code and inline code are ignored. Overlapping terms count once. Common technical phrases such as “garbage collection” and “dumb terminal” are excluded.

A private newline-delimited file can extend the vocabulary when your research requires a different list:

```sh
uvx cursebench --custom-terms ~/.config/cursebench/private-terms.txt
```

Each report uses these measures:

- `curse_energy.value` is the headline metric from 0 to 100. It is normalized for message volume.
- `abuse_uses` is the total number of abusive terms found. Terms are ranked by this raw count.
- `messages_with_abuse` is the number of user messages containing at least one abusive term.
- `affected_sessions` is the number of sessions containing at least one abusive term.
- `message_rate_percent` is the percentage of user messages containing abuse.
- `uses_per_message` is the average number of abusive terms in each matching message.

### Curse Energy

Curse Energy version 1 is based mainly on the percentage of user messages that contain abuse. Repeated terms in a matching message provide a smaller intensity adjustment.

```text
rate = messages_with_abuse / user_messages
intensity = abuse_uses / messages_with_abuse

rate_component = min(rate / 0.10, 1)
intensity_component = min(max(intensity - 1, 0) / 2, 1)

energy = round(100 * rate_component * (0.85 + 0.15 * intensity_component))
```

Intensity is zero when there are no matching messages. Curse Energy is marked provisional when fewer than 100 user messages or fewer than three sessions with user messages were scanned. Parser failures are reported separately and never change the result.

| Energy | Label |
| ---: | --- |
| 0 | Clean |
| 1–19 | Civil |
| 20–39 | Irritated |
| 40–59 | Heated |
| 60–79 | Unhinged |
| 80–94 | Cursed |
| 95–100 | Absolutely Cursed |

The terminal report includes a Curse Energy trend for the eight most recent completed UTC weeks. Codex and OpenCode use stored message times. Other file-based stores use the session file modification time when a message time is unavailable. The JSON report includes timestamp coverage under `weekly_trend.coverage_percent`.

Harness bars compare abusive-message rate on a fixed scale where 10% fills the bar. Model bars use the same scale. Models need at least 50 user messages to receive a numbered rank. Smaller samples remain visible and are marked `prov`.

Model names come from provider metadata. Cursor and Antigravity do not always store the model in their chat transcript, so those messages can appear under `unknown`.

## Limits

CurseBench matches a fixed word list. It does not claim to understand the user’s intent, mood, or target. Use private examples to check edge cases, and use a custom terms file when your definition differs from the built-in one.
