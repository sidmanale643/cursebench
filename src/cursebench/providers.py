"""Read-only parsers for local coding-agent chat stores."""

from __future__ import annotations

import json
import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import UNKNOWN_MODEL, AdapterResult, UserMessage, display_path


def _json(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
        return value if isinstance(value, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") in {
                "text",
                "input_text",
                "output_text",
            } and isinstance(block.get("text"), str):
                parts.append(block["text"].strip())
        return "\n".join(part for part in parts if part)
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"].strip()
    return ""


def _model(value: Any) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{"):
            try:
                return _model(json.loads(stripped))
            except json.JSONDecodeError:
                pass
        return stripped or UNKNOWN_MODEL
    if isinstance(value, dict):
        candidate = (
            value.get("id")
            or value.get("modelID")
            or value.get("model_id")
            or value.get("name")
        )
        return str(candidate).strip() if candidate else UNKNOWN_MODEL
    return UNKNOWN_MODEL


def _user_query(text: str) -> str:
    open_tag, close_tag = "<user_query>", "</user_query>"
    start, end = text.find(open_tag), text.find(close_tag)
    return (
        text[start + len(open_tag) : end].strip()
        if start >= 0 and end > start
        else text.strip()
    )


def _timestamp(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        timestamp = float(value)
        return timestamp / 1000 if timestamp > 10_000_000_000 else timestamp
    if not isinstance(value, str) or not value.strip():
        return None
    stripped = value.strip()
    try:
        return _timestamp(float(stripped))
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(stripped)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp()
    except ValueError:
        return None


def _path_timestamp(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _append_pending(
    pending: list[tuple[str, str]],
    messages: list[UserMessage],
    harness: str,
    model: str,
    session_id: str,
    path: Path,
) -> None:
    occurred_at = _path_timestamp(path)
    for message_id, text in pending:
        messages.append(
            UserMessage(
                harness,
                model,
                session_id,
                message_id,
                text,
                str(path),
                occurred_at,
            )
        )
    pending.clear()


def _is_codex_subagent_session(path: Path) -> bool:
    """Return whether Codex metadata identifies this as a spawned subagent."""

    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                value = _json(line)
                if value is None or value.get("type") != "session_meta":
                    continue
                payload = (
                    value.get("payload")
                    if isinstance(value.get("payload"), dict)
                    else {}
                )
                source = payload.get("source")
                return isinstance(source, dict) and "subagent" in source
    except (OSError, UnicodeError):
        pass
    return False


class ProviderAdapter(ABC):
    harness: str

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or self.default_root()).expanduser()

    @abstractmethod
    def default_root(self) -> Path: ...

    @abstractmethod
    def scan(self, limit: int | None = None) -> AdapterResult: ...

    def result(self) -> AdapterResult:
        return AdapterResult(self.harness, roots=[display_path(self.root)])


class ClaudeAdapter(ProviderAdapter):
    harness = "claude"

    def default_root(self) -> Path:
        return Path.home() / ".claude" / "projects"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("chat root does not exist")
            return result
        files = [
            path for path in self.root.rglob("*.jsonl") if "subagents" not in path.parts
        ]
        files.sort()
        result.discovered_sessions = len(files)
        for path in files[:limit]:
            try:
                session_id = path.stem
                model = UNKNOWN_MODEL
                pending: list[tuple[str, str]] = []
                messages: list[UserMessage] = []
                malformed_lines = 0
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        value = _json(line)
                        if value is None:
                            malformed_lines += 1
                            continue
                        session_id = str(value.get("sessionId") or session_id)
                        message = (
                            value.get("message")
                            if isinstance(value.get("message"), dict)
                            else {}
                        )
                        role = message.get("role") or value.get("type")
                        if role == "assistant":
                            candidate = _model(message.get("model"))
                            if candidate != UNKNOWN_MODEL:
                                model = candidate
                            _append_pending(
                                pending,
                                messages,
                                self.harness,
                                model,
                                session_id,
                                path,
                            )
                        if role == "user":
                            if (
                                value.get("isMeta")
                                or "sourceToolAssistantUUID" in value
                                or "toolUseResult" in value
                                or "sourceToolAssistantUUID" in message
                                or "toolUseResult" in message
                            ):
                                continue
                            text = _text(message.get("content", value.get("content")))
                            if "<command-name>" in text:
                                open_tag, close_tag = (
                                    "<command-args>",
                                    "</command-args>",
                                )
                                start, end = text.find(open_tag), text.find(close_tag)
                                text = (
                                    text[start + len(open_tag) : end].strip()
                                    if start >= 0 and end > start
                                    else ""
                                )
                            if text:
                                pending.append(
                                    (str(value.get("uuid") or len(pending)), text)
                                )
                _append_pending(
                    pending, messages, self.harness, model, session_id, path
                )
                result.messages.extend(messages)
                if malformed_lines:
                    result.warn(
                        f"{path.name}: skipped {malformed_lines} malformed JSON lines"
                    )
                result.parsed_sessions += 1
            except (OSError, UnicodeError) as exc:
                result.failed_sessions += 1
                result.warn(f"{path.name}: {exc}")
        return result


class CodexAdapter(ProviderAdapter):
    harness = "codex"

    def default_root(self) -> Path:
        return Path.home() / ".codex" / "sessions"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("chat root does not exist")
            return result
        files = [
            path
            for path in sorted(self.root.rglob("*.jsonl"))
            if not _is_codex_subagent_session(path)
        ]
        result.discovered_sessions = len(files)
        for path in files[:limit]:
            try:
                session_id = path.stem
                current_model = UNKNOWN_MODEL
                event_messages: list[tuple[str, str, str, float | None]] = []
                fallback_messages: list[tuple[str, str, str, float | None]] = []
                malformed_lines = 0
                file_timestamp = _path_timestamp(path)

                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line_number, line in enumerate(handle, 1):
                        value = _json(line)
                        if value is None:
                            malformed_lines += 1
                            continue
                        payload = (
                            value.get("payload")
                            if isinstance(value.get("payload"), dict)
                            else {}
                        )
                        if value.get("type") == "session_meta":
                            session_id = str(payload.get("id") or session_id)
                        elif value.get("type") == "turn_context":
                            candidate = _model(payload.get("model"))
                            if candidate != UNKNOWN_MODEL:
                                current_model = candidate
                        elif (
                            value.get("type") == "event_msg"
                            and payload.get("type") == "user_message"
                        ):
                            text = _text(payload.get("message"))
                            if text:
                                event_messages.append(
                                    (
                                        str(payload.get("client_id") or line_number),
                                        text,
                                        current_model,
                                        _timestamp(value.get("timestamp"))
                                        or file_timestamp,
                                    )
                                )
                        elif (
                            value.get("type") == "response_item"
                            and payload.get("type") == "message"
                            and payload.get("role") == "user"
                        ):
                            text = _text(payload.get("content"))
                            if text:
                                fallback_messages.append(
                                    (
                                        str(payload.get("id") or line_number),
                                        text,
                                        current_model,
                                        _timestamp(value.get("timestamp"))
                                        or file_timestamp,
                                    )
                                )
                messages = event_messages or fallback_messages
                result.messages.extend(
                    UserMessage(
                        self.harness,
                        model,
                        session_id,
                        message_id,
                        text,
                        str(path),
                        occurred_at,
                    )
                    for message_id, text, model, occurred_at in messages
                )
                if malformed_lines:
                    result.warn(
                        f"{path.name}: skipped {malformed_lines} malformed JSON lines"
                    )
                result.parsed_sessions += 1
            except (OSError, UnicodeError) as exc:
                result.failed_sessions += 1
                result.warn(f"{path.name}: {exc}")
        return result


class CursorAdapter(ProviderAdapter):
    harness = "cursor"

    def default_root(self) -> Path:
        return Path.home() / ".cursor" / "projects"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("chat root does not exist")
            return result
        files = [
            path
            for path in self.root.rglob("*.jsonl")
            if "agent-transcripts" in path.parts and "subagents" not in path.parts
        ]
        files.sort()
        result.discovered_sessions = len(files)
        for path in files[:limit]:
            try:
                session_id = path.stem
                model = UNKNOWN_MODEL
                pending: list[tuple[str, str]] = []
                malformed_lines = 0
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line_number, line in enumerate(handle, 1):
                        value = _json(line)
                        if value is None:
                            malformed_lines += 1
                            continue
                        message = (
                            value.get("message")
                            if isinstance(value.get("message"), dict)
                            else {}
                        )
                        candidate = _model(value.get("model") or message.get("model"))
                        if candidate != UNKNOWN_MODEL:
                            model = candidate
                        if value.get("role") != "user":
                            continue
                        text = _text(message.get("content"))
                        text = _user_query(text)
                        if text:
                            pending.append((str(line_number), text))
                for message_id, text in pending:
                    result.messages.append(
                        UserMessage(
                            self.harness,
                            model,
                            session_id,
                            message_id,
                            text,
                            str(path),
                            _path_timestamp(path),
                        )
                    )
                if malformed_lines:
                    result.warn(
                        f"{path.name}: skipped {malformed_lines} malformed JSON lines"
                    )
                result.parsed_sessions += 1
            except (OSError, UnicodeError) as exc:
                result.failed_sessions += 1
                result.warn(f"{path.name}: {exc}")
        return result


class AntigravityAdapter(ProviderAdapter):
    harness = "antigravity"

    def default_root(self) -> Path:
        return Path.home() / ".gemini" / "antigravity" / "brain"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("chat root does not exist")
            return result
        files = sorted(self.root.glob("*/.system_generated/logs/transcript.jsonl"))
        result.discovered_sessions = len(files)
        for path in files[:limit]:
            try:
                session_id = path.parents[2].name
                model = UNKNOWN_MODEL
                pending: list[tuple[str, str]] = []
                malformed_lines = 0
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line_number, line in enumerate(handle, 1):
                        value = _json(line)
                        if value is None:
                            malformed_lines += 1
                            continue
                        candidate = _model(value.get("model") or value.get("model_id"))
                        if candidate != UNKNOWN_MODEL:
                            model = candidate
                        if value.get("type") != "USER_INPUT" or not isinstance(
                            value.get("content"), str
                        ):
                            continue
                        content = value["content"]
                        open_tag, close_tag = "<USER_REQUEST>", "</USER_REQUEST>"
                        start, end = content.find(open_tag), content.find(close_tag)
                        text = (
                            content[start + len(open_tag) : end].strip()
                            if start >= 0 and end > start
                            else content.strip()
                        )
                        if text:
                            pending.append(
                                (str(value.get("step_index") or line_number), text)
                            )
                for message_id, text in pending:
                    result.messages.append(
                        UserMessage(
                            self.harness,
                            model,
                            session_id,
                            message_id,
                            text,
                            str(path),
                            _path_timestamp(path),
                        )
                    )
                if malformed_lines:
                    result.warn(
                        f"{path.name}: skipped {malformed_lines} malformed JSON lines"
                    )
                result.parsed_sessions += 1
            except (OSError, UnicodeError) as exc:
                result.failed_sessions += 1
                result.warn(f"{session_id}: {exc}")
        return result


class GrokAdapter(ProviderAdapter):
    harness = "grok"

    def default_root(self) -> Path:
        return Path.home() / ".grok" / "sessions"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("chat root does not exist")
            return result
        files = sorted(self.root.glob("*/*/chat_history.jsonl"))
        result.discovered_sessions = len(files)
        for path in files[:limit]:
            try:
                session_id = path.parent.name
                model = UNKNOWN_MODEL
                pending: list[tuple[str, str]] = []
                messages: list[UserMessage] = []
                malformed_lines = 0
                summary_path = path.parent / "summary.json"
                if summary_path.exists():
                    summary = json.loads(summary_path.read_text(encoding="utf-8"))
                    model = _model(summary.get("current_model_id"))
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line_number, line in enumerate(handle, 1):
                        value = _json(line)
                        if value is None:
                            malformed_lines += 1
                            continue
                        synthetic_reason = value.get("synthetic_reason")
                        if (
                            "synthetic_reason" in value
                            and synthetic_reason != "interjection"
                        ):
                            continue
                        if (
                            value.get("type") == "assistant"
                            and synthetic_reason != "interjection"
                        ):
                            candidate = _model(
                                value.get("model_id") or value.get("model")
                            )
                            _append_pending(
                                pending,
                                messages,
                                self.harness,
                                candidate if candidate != UNKNOWN_MODEL else model,
                                session_id,
                                path,
                            )
                            continue
                        if (
                            value.get("type") != "user"
                            and synthetic_reason != "interjection"
                        ):
                            continue
                        text = _text(value.get("content"))
                        if text:
                            pending.append((str(line_number), _user_query(text)))
                _append_pending(
                    pending, messages, self.harness, model, session_id, path
                )
                result.messages.extend(messages)
                if malformed_lines:
                    result.warn(
                        f"{path.name}: skipped {malformed_lines} malformed JSON lines"
                    )
                result.parsed_sessions += 1
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                result.failed_sessions += 1
                result.warn(f"{session_id}: {exc}")
        return result


class OpenCodeAdapter(ProviderAdapter):
    harness = "opencode"

    def default_root(self) -> Path:
        return Path.home() / ".local" / "share" / "opencode" / "opencode.db"

    def scan(self, limit: int | None = None) -> AdapterResult:
        result = self.result()
        if not self.root.exists():
            result.warn("database does not exist")
            return result
        try:
            connection = sqlite3.connect(f"file:{self.root}?mode=ro", uri=True)
            connection.execute("PRAGMA query_only = ON")
        except sqlite3.Error as exc:
            result.failed_sessions = 1
            result.warn(f"could not open database: {exc}")
            return result

        try:
            where = "WHERE time_archived IS NULL"
            session_rows = connection.execute(
                f"SELECT id, model FROM session {where} ORDER BY time_created"
            )
            sessions = list(session_rows)
            result.discovered_sessions = len(sessions)
            if limit is not None:
                sessions = sessions[:limit]
            session_ids = {str(row[0]) for row in sessions}
            models = {str(row[0]): _model(row[1]) for row in sessions}

            # Older OpenCode rows can lack session.model. Recover the last model
            # recorded by an assistant message without reading any tool output.
            for session_id, data in connection.execute(
                "SELECT session_id, data FROM message "
                "WHERE json_extract(data, '$.role') = 'assistant' ORDER BY time_created"
            ):
                sid = str(session_id)
                if sid not in session_ids:
                    continue
                value = _json(data)
                candidate = _model(
                    (value or {}).get("modelID") or (value or {}).get("model")
                )
                if candidate != UNKNOWN_MODEL:
                    models[sid] = candidate

            placeholders = ",".join("?" for _ in session_ids)
            if session_ids:
                query = (
                    "SELECT m.session_id, m.id, m.data, p.data, m.time_created FROM message m "
                    "JOIN part p ON p.message_id = m.id "
                    f"WHERE m.session_id IN ({placeholders}) "
                    "AND json_extract(m.data, '$.role') = 'user' "
                    "AND json_extract(p.data, '$.type') = 'text' "
                    "ORDER BY m.session_id, m.time_created, p.time_created"
                )
                current_key: tuple[str, str] | None = None
                text_parts: list[str] = []
                message_model = UNKNOWN_MODEL
                message_timestamp: float | None = None

                def flush() -> None:
                    if current_key is None:
                        return
                    sid, message_id = current_key
                    text = "\n".join(text_parts).strip()
                    if text:
                        result.messages.append(
                            UserMessage(
                                self.harness,
                                message_model
                                if message_model != UNKNOWN_MODEL
                                else models.get(sid, UNKNOWN_MODEL),
                                sid,
                                message_id,
                                text,
                                str(self.root),
                                message_timestamp,
                            )
                        )

                for (
                    session_id,
                    message_id,
                    message_data,
                    data,
                    time_created,
                ) in connection.execute(query, tuple(session_ids)):
                    key = (str(session_id), str(message_id))
                    if current_key != key:
                        flush()
                        current_key = key
                        text_parts = []
                        value = _json(message_data)
                        message_model = _model((value or {}).get("model"))
                        message_timestamp = _timestamp(time_created)
                    value = _json(data)
                    if (value or {}).get("synthetic") is True:
                        continue
                    text = (value or {}).get("text")
                    if isinstance(text, str) and text.strip():
                        text_parts.append(text.strip())
                flush()
            result.parsed_sessions = len(sessions)
        except sqlite3.Error as exc:
            result.failed_sessions = max(
                1, result.discovered_sessions - result.parsed_sessions
            )
            result.warn(f"database schema or query failed: {exc}")
        finally:
            connection.close()
        return result


ADAPTERS: dict[str, type[ProviderAdapter]] = {
    "claude": ClaudeAdapter,
    "codex": CodexAdapter,
    "opencode": OpenCodeAdapter,
    "antigravity": AntigravityAdapter,
    "cursor": CursorAdapter,
    "grok": GrokAdapter,
}


def build_adapters(
    names: Iterable[str], roots: dict[str, Path]
) -> list[ProviderAdapter]:
    return [ADAPTERS[name](roots.get(name)) for name in names]
