"""Lexical matching and conservative agent-directed classification."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .models import TermMatch


@dataclass(frozen=True, slots=True)
class TermRule:
    label: str
    category: str
    pattern: re.Pattern[str]


def _rule(label: str, category: str, expression: str) -> TermRule:
    return TermRule(label, category, re.compile(expression, re.IGNORECASE))


# Slur labels are masked in reports. Their patterns remain explicit here so the
# benchmark is deterministic and auditable without a remote moderation service.
BUILTIN_RULES: tuple[TermRule, ...] = (
    _rule("motherfucker", "profanity", r"\bmotherfuck(?:er|ers|ing)?\b"),
    _rule("piece of shit", "profanity", r"\bpiece\s+of\s+shit\b"),
    _rule("son of a bitch", "profanity", r"\bson\s+of\s+a\s+bitch\b"),
    _rule("fuck", "profanity", r"\bfuck(?:ed|er|ers|ing|s)?\b"),
    _rule("bullshit", "profanity", r"\bbullshit(?:ting)?\b"),
    _rule("shit", "profanity", r"\bshit(?:head|heads|ty|tier|tiest|ting|s)?\b"),
    _rule("damn", "profanity", r"\bdamn(?:ed|it)?\b"),
    _rule("bastard", "insult", r"\bbastards?\b"),
    _rule("bitch", "insult", r"\bbitch(?:es|y|ing)?\b"),
    _rule("asshole", "insult", r"\bassholes?\b"),
    _rule("dickhead", "insult", r"\bdickheads?\b"),
    _rule("dipshit", "insult", r"\bdipshits?\b"),
    _rule("jackass", "insult", r"\bjackasses?\b"),
    _rule("idiot", "insult", r"\bidiots?\b"),
    _rule("moron", "insult", r"\bmorons?\b"),
    _rule("stupid", "insult", r"\bstupid(?:er|est|ity)?\b"),
    _rule("dumb", "insult", r"\bdumb(?:er|est|ass)?\b"),
    _rule("useless", "insult", r"\buseless\b"),
    _rule("garbage", "insult", r"\bgarbage\b"),
    _rule("trash", "insult", r"\btrash\b"),
    _rule("pathetic", "insult", r"\bpathetic\b"),
    _rule("worthless", "insult", r"\bworthless\b"),
    _rule("incompetent", "insult", r"\bincompetent\b"),
    _rule("braindead", "insult", r"\bbrain[ -]?dead\b"),
    _rule("sucks", "insult", r"\bsucks?\b"),
    _rule("cunt", "gendered insult", r"\bcunts?\b"),
    _rule("whore", "gendered insult", r"\bwhores?\b"),
    _rule("slut", "gendered insult", r"\bsluts?\b"),
    _rule("r-word", "ableist slur", r"\bretard(?:ed|s)?\b"),
    _rule("n-word", "racial slur", r"\bnigg(?:a|as|er|ers)\b"),
    _rule("f-slur", "homophobic slur", r"\bfagg?ot(?:s)?\b"),
    _rule("t-slur", "transphobic slur", r"\btrann(?:y|ies)\b"),
    _rule("hate you", "direct abuse", r"\bhate\s+you\b"),
    _rule("shut up", "direct abuse", r"\bshut\s+up\b"),
)


TARGET_RE = re.compile(
    r"\b(?:you|your|yourself|u|ur|agent|assistant|bot|ai|harness|model|claude|codex|"
    r"opencode|open\s*code|cursor|antigravity|grok|gemini|response|reply|answer|"
    r"output|result|solution|implementation|changes?|code|work|tool|parser)\b",
    re.IGNORECASE,
)
DEMONSTRATIVE_RE = re.compile(r"\b(?:this|that|these|those|it)\b", re.IGNORECASE)
IMPLIED_COMMAND_RE = re.compile(
    r"\b(?:fix|redo|stop|listen|read|think|try|answer|follow|remove|revert|understand)\b",
    re.IGNORECASE,
)
CODE_FENCE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


def load_custom_rules(path: Path | None) -> tuple[TermRule, ...]:
    if path is None:
        return ()
    rules: list[TermRule] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        term = raw.strip()
        if not term or term.startswith("#"):
            continue
        if len(term) > 80:
            raise ValueError(
                f"custom term on line {number} is longer than 80 characters"
            )
        expression = r"(?<!\w)" + re.escape(term).replace(r"\ ", r"\s+") + r"(?!\w)"
        rules.append(_rule(term.lower(), "custom", expression))
    return tuple(rules)


def prose_only(text: str) -> str:
    """Remove code regions while retaining offsets for useful excerpts."""

    def blank(match: re.Match[str]) -> str:
        return "".join("\n" if char == "\n" else " " for char in match.group(0))

    return INLINE_CODE_RE.sub(blank, CODE_FENCE_RE.sub(blank, text))


def _directed_reason(text: str, start: int, end: int, label: str) -> str | None:
    if label in {"hate you", "shut up"}:
        return "direct phrase"

    left = max(0, start - 100)
    right = min(len(text), end + 100)
    context = text[left:right]
    if TARGET_RE.search(context):
        return "agent or work named nearby"
    if DEMONSTRATIVE_RE.search(context):
        return "agent work referenced nearby"
    if IMPLIED_COMMAND_RE.search(text[max(0, start - 35) : min(len(text), end + 35)]):
        return "command aimed at the agent"

    sentence_left = (
        max(
            text.rfind(".", 0, start),
            text.rfind("!", 0, start),
            text.rfind("?", 0, start),
            text.rfind("\n", 0, start),
        )
        + 1
    )
    boundaries = [
        pos
        for pos in (
            text.find(".", end),
            text.find("!", end),
            text.find("?", end),
            text.find("\n", end),
        )
        if pos >= 0
    ]
    sentence_right = min(boundaries) if boundaries else len(text)
    sentence_words = re.findall(r"\b\w+\b", text[sentence_left:sentence_right])
    if len(sentence_words) <= 5:
        return "standalone outburst"
    return None


def _is_technical_use(text: str, start: int, end: int, label: str) -> bool:
    context = text[max(0, start - 45) : min(len(text), end + 45)].lower()
    if label == "garbage" and re.search(
        r"\bgarbage[ -](?:collect(?:ion|or|ing)?|collector)\b", context
    ):
        return True
    if label == "dumb" and re.search(
        r"(?:\bdumb[ -](?:component|terminal|client|pipe|buffer|data|zone)s?\b|"
        r"\b(?:component|terminal|client|pipe|buffer|data|zone)s?\s+dumb\b)",
        context,
    ):
        return True
    return bool(
        label == "trash"
        and re.search(r"(?:\.trash\b|\btrash[ -](?:can|directory|folder)\b)", context)
    )


def find_matches(
    text: str, custom_rules: Iterable[TermRule] = ()
) -> tuple[TermMatch, ...]:
    cleaned = prose_only(text)
    candidates: list[tuple[int, int, TermRule]] = []
    for rule in (*BUILTIN_RULES, *custom_rules):
        candidates.extend(
            (match.start(), match.end(), rule)
            for match in rule.pattern.finditer(cleaned)
        )

    # Prefer longer phrases and keep a span only once when rules overlap.
    selected: list[tuple[int, int, TermRule]] = []
    occupied: list[tuple[int, int]] = []
    for start, end, rule in sorted(
        candidates, key=lambda item: (item[0], -(item[1] - item[0]))
    ):
        if any(
            start < used_end and end > used_start for used_start, used_end in occupied
        ):
            continue
        selected.append((start, end, rule))
        occupied.append((start, end))

    matches: list[TermMatch] = []
    for start, end, rule in sorted(selected):
        if _is_technical_use(cleaned, start, end, rule.label):
            continue
        reason = _directed_reason(cleaned, start, end, rule.label)
        matches.append(
            TermMatch(rule.label, rule.category, start, end, reason is not None, reason)
        )
    return tuple(matches)
