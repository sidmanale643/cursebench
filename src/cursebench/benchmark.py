"""Aggregate parsed user messages into reproducible CurseBench rankings."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .lexicon import TermRule, find_matches
from .models import AdapterResult, Finding, UserMessage

MODEL_COMPARISON_MIN_MESSAGES = 50
TREND_WEEKS = 8


@dataclass(slots=True)
class Bucket:
    name: str
    user_messages: int = 0
    abuse_uses: int = 0
    messages_with_abuse: int = 0
    sessions: set[str] = field(default_factory=set)
    affected_sessions: set[str] = field(default_factory=set)
    harnesses: set[str] = field(default_factory=set)

    def add(self, message: UserMessage, uses: int) -> None:
        session_key = f"{message.harness}:{message.session_id}"
        self.user_messages += 1
        self.abuse_uses += uses
        self.sessions.add(session_key)
        self.harnesses.add(message.harness)
        if uses:
            self.messages_with_abuse += 1
            self.affected_sessions.add(session_key)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "abuse_uses": self.abuse_uses,
            "messages_with_abuse": self.messages_with_abuse,
            "user_messages": self.user_messages,
            "affected_sessions": len(self.affected_sessions),
            "scanned_sessions": len(self.sessions),
            "message_rate_percent": _percent(
                self.messages_with_abuse, self.user_messages
            ),
            "uses_per_message": round(self.abuse_uses / self.messages_with_abuse, 2)
            if self.messages_with_abuse
            else 0.0,
            "harnesses": sorted(self.harnesses),
        }


def _percent(numerator: int, denominator: int) -> float:
    return round((numerator / denominator) * 100, 3) if denominator else 0.0


def _curse_energy(
    abuse_uses: int,
    messages_with_abuse: int,
    user_messages: int,
    sessions_with_user_messages: int,
) -> dict[str, Any]:
    """Return the versioned, volume-normalized headline metric."""
    abuse_rate = messages_with_abuse / user_messages if user_messages else 0.0
    intensity = abuse_uses / messages_with_abuse if messages_with_abuse else 0.0
    rate_component = min(abuse_rate / 0.10, 1.0)
    intensity_component = min(max(intensity - 1.0, 0.0) / 2.0, 1.0)
    raw_value = 100 * rate_component * (0.85 + 0.15 * intensity_component)
    value = int(raw_value + 0.5)

    if value == 0:
        label = "Clean"
    elif value < 20:
        label = "Civil"
    elif value < 40:
        label = "Irritated"
    elif value < 60:
        label = "Heated"
    elif value < 80:
        label = "Unhinged"
    elif value < 95:
        label = "Cursed"
    else:
        label = "Absolutely Cursed"

    provisional_reasons: list[str] = []
    if user_messages < 100:
        provisional_reasons.append("fewer than 100 user messages")
    if sessions_with_user_messages < 3:
        provisional_reasons.append("fewer than 3 sessions with user messages")

    return {
        "version": 1,
        "value": value,
        "label": label,
        "provisional": bool(provisional_reasons),
        "provisional_reasons": provisional_reasons,
        "inputs": {
            "message_rate_percent": _percent(messages_with_abuse, user_messages),
            "uses_per_matching_message": round(intensity, 3),
        },
    }


def _excerpt(text: str, start: int, end: int, width: int = 180) -> str:
    normalized = re.sub(r"\s+", " ", text).strip()
    if len(normalized) <= width:
        return normalized
    # Offsets are from the original text. Searching for the matched token after
    # whitespace normalization gives a better center for the private preview.
    token = re.sub(r"\s+", " ", text[start:end]).strip()
    position = normalized.lower().find(token.lower())
    if position < 0:
        position = min(start, len(normalized) - 1)
    left = max(0, position - width // 2)
    right = min(len(normalized), left + width)
    return (
        ("…" if left else "")
        + normalized[left:right].strip()
        + ("…" if right < len(normalized) else "")
    )


def run_benchmark(
    adapter_results: Iterable[AdapterResult],
    custom_rules: Iterable[TermRule] = (),
    example_limit: int = 0,
) -> dict[str, Any]:
    results = list(adapter_results)
    harness_buckets: dict[str, Bucket] = {}
    model_buckets: dict[str, Bucket] = {}
    abuse_terms: Counter[str] = Counter()
    findings: list[Finding] = []
    weekly_buckets: dict[str, Bucket] = {}
    messages_with_time = 0

    all_sessions: set[str] = set()
    affected_sessions: set[str] = set()
    abuse_uses = 0
    messages_with_abuse = 0
    user_messages = 0

    for result in results:
        harness_buckets.setdefault(result.harness, Bucket(result.harness))
        for message in result.messages:
            user_messages += 1
            session_key = f"{message.harness}:{message.session_id}"
            all_sessions.add(session_key)
            matches = find_matches(message.text, custom_rules)
            uses = len(matches)

            if message.occurred_at is not None:
                try:
                    occurred = datetime.fromtimestamp(message.occurred_at, UTC)
                    week_start = (occurred - timedelta(days=occurred.weekday())).date()
                    weekly_buckets.setdefault(
                        week_start.isoformat(), Bucket(week_start.isoformat())
                    ).add(message, uses)
                    messages_with_time += 1
                except (OSError, OverflowError, ValueError):
                    pass

            harness_buckets.setdefault(message.harness, Bucket(message.harness)).add(
                message, uses
            )
            model_buckets.setdefault(message.model, Bucket(message.model)).add(
                message, uses
            )

            if not matches:
                continue
            abuse_uses += uses
            messages_with_abuse += 1
            affected_sessions.add(session_key)
            for match in matches:
                abuse_terms[match.term] += 1
            first = matches[0]
            findings.append(
                Finding(
                    message, matches, _excerpt(message.text, first.start, first.end)
                )
            )

    def ranked(
        buckets: dict[str, Bucket], minimum_messages: int = 0
    ) -> list[dict[str, Any]]:
        rows = [bucket.as_dict() for bucket in buckets.values()]
        for row in rows:
            row["curse_energy"] = _curse_energy(
                row["abuse_uses"],
                row["messages_with_abuse"],
                row["user_messages"],
                row["scanned_sessions"],
            )
            row["comparison_eligible"] = row["user_messages"] >= minimum_messages
        rows.sort(
            key=lambda row: (
                -int(row["comparison_eligible"]),
                -row["message_rate_percent"],
                -row["user_messages"],
                row["name"],
            )
        )
        return rows

    generated_at = datetime.now(UTC)
    current_week = (generated_at - timedelta(days=generated_at.weekday())).date()
    last_complete_week = current_week - timedelta(weeks=1)
    weekly_trend: list[dict[str, Any]] = []
    for offset in range(TREND_WEEKS - 1, -1, -1):
        week_start = last_complete_week - timedelta(weeks=offset)
        bucket = weekly_buckets.get(week_start.isoformat(), Bucket(""))
        weekly_trend.append(
            {
                "week_start": week_start.isoformat(),
                "user_messages": bucket.user_messages,
                "abuse_uses": bucket.abuse_uses,
                "messages_with_abuse": bucket.messages_with_abuse,
                "message_rate_percent": _percent(
                    bucket.messages_with_abuse, bucket.user_messages
                ),
                "curse_energy": _curse_energy(
                    bucket.abuse_uses,
                    bucket.messages_with_abuse,
                    bucket.user_messages,
                    len(bucket.sessions),
                ),
            }
        )

    terms = [
        {
            "term": term,
            "uses": uses,
            "share_percent": _percent(uses, abuse_uses),
        }
        for term, uses in abuse_terms.items()
    ]
    terms.sort(key=lambda row: (-row["uses"], row["term"]))

    examples: list[dict[str, Any]] = []
    if example_limit:
        findings.sort(
            key=lambda finding: (
                -len(finding.matches),
                finding.message.harness,
                finding.message.session_id,
            )
        )
        for finding in findings[:example_limit]:
            examples.append(
                {
                    "harness": finding.message.harness,
                    "model": finding.message.model,
                    "session_id": finding.message.session_id,
                    "message_id": finding.message.message_id,
                    "terms": [match.term for match in finding.matches],
                    "excerpt": finding.excerpt,
                    "source_path": finding.message.source_path,
                }
            )

    diagnostics = [
        {
            "harness": result.harness,
            "roots": result.roots,
            "discovered_sessions": result.discovered_sessions,
            "parsed_sessions": result.parsed_sessions,
            "failed_sessions": result.failed_sessions,
            "user_messages": len(result.messages),
            "warnings": result.warnings,
        }
        for result in results
    ]

    curse_energy = _curse_energy(
        abuse_uses,
        messages_with_abuse,
        user_messages,
        len(all_sessions),
    )

    return {
        "schema_version": 4,
        "generated_at": generated_at.isoformat(),
        "rank_basis": {
            "harnesses": "message_rate_percent",
            "models": "message_rate_percent_with_50_message_minimum",
            "terms": "abuse_uses",
        },
        "curse_energy": curse_energy,
        "weekly_trend": {
            "weeks": weekly_trend,
            "messages_with_time": messages_with_time,
            "coverage_percent": _percent(messages_with_time, user_messages),
        },
        "summary": {
            "harnesses_scanned": len(results),
            "sessions_discovered": sum(
                result.discovered_sessions for result in results
            ),
            "sessions_parsed": sum(result.parsed_sessions for result in results),
            "sessions_failed": sum(result.failed_sessions for result in results),
            "sessions_with_user_messages": len(all_sessions),
            "user_messages": user_messages,
            "abuse_uses": abuse_uses,
            "messages_with_abuse": messages_with_abuse,
            "affected_sessions": len(affected_sessions),
            "message_rate_percent": _percent(messages_with_abuse, user_messages),
            "uses_per_message": round(abuse_uses / messages_with_abuse, 2)
            if messages_with_abuse
            else 0.0,
        },
        "by_harness": ranked(harness_buckets),
        "by_model": ranked(model_buckets, MODEL_COMPARISON_MIN_MESSAGES),
        "top_terms": terms,
        "parser_diagnostics": diagnostics,
        "examples": examples,
        "methodology": {
            "counting": "Counts each non-overlapping built-in or custom abusive term in user prose. Fenced and inline code are excluded.",
            "ranking": "Harnesses are ranked by abusive-message rate. Models with at least 50 messages rank first by abusive-message rate; smaller samples are provisional. Terms are ranked by total uses.",
            "curse_energy": "Version 1: round(100 * min(message_rate / 0.10, 1) * (0.85 + 0.15 * min(max(uses_per_matching_message - 1, 0) / 2, 1))). Results based on fewer than 100 user messages or 3 sessions are provisional.",
            "trend": "Eight completed UTC calendar weeks. Codex and OpenCode use stored message times; other file-based stores use session file modification time when a message time is unavailable.",
            "limitations": "This matches a fixed word list. It does not infer intent or sentiment. Unknown model metadata remains unknown.",
        },
    }
