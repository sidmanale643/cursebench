"""Terminal rendering for CurseBench reports."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

# ── palette ──────────────────────────────────────────────────────────────
RED = "\033[31m"
BRIGHT_RED = "\033[91m"
ORANGE = "\033[38;5;208m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
CYAN = "\033[36m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"

LOGO = (
    " ██████╗██╗   ██╗██████╗ ███████╗███████╗    ██████╗ ███████╗███╗   ██╗ ██████╗██╗  ██╗",
    "██╔════╝██║   ██║██╔══██╗██╔════╝██╔════╝    ██╔══██╗██╔════╝████╗  ██║██╔════╝██║  ██║",
    "██║     ██║   ██║██████╔╝███████╗█████╗      ██████╔╝█████╗  ██╔██╗ ██║██║     ███████║",
    "██║     ██║   ██║██╔══██╗╚════██║██╔══╝      ██╔══██╗██╔══╝  ██║╚██╗██║██║     ██╔══██║",
    "╚██████╗╚██████╔╝██║  ██║███████║███████╗    ██████╔╝███████╗██║ ╚████║╚██████╗██║  ██║",
    " ╚═════╝ ╚═════╝ ╚═╝  ╚═╝╚══════╝╚══════╝    ╚═════╝ ╚══════╝╚═╝  ╚═══╝ ╚═════╝╚═╝  ╚═╝",
)

LOGO_COMPACT = (
    "╔═╗╦ ╦╦═╗╔═╗╔═╗  ╔╗ ╔═╗╔╗╔╔═╗╦ ╦",
    "║  ║ ║╠╦╝╚═╗║╣   ╠╩╗║╣ ║║║║  ╠═╣",
    "╚═╝╚═╝╩╚═╚═╝╚═╝  ╚═╝╚═╝╝╚╝╚═╝╩ ╩",
)

_BAR_FULL = "█"
_BAR_EMPTY = "░"
_BAR_PARTIAL = ("", "▏", "▎", "▍", "▌", "▋", "▊", "▉")
_SPARK_LEVELS = "▁▂▃▄▅▆▇█"


def _use_color(color: bool | None) -> bool:
    if color is not None:
        return color
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _term_width() -> int:
    try:
        width = shutil.get_terminal_size(fallback=(100, 24)).columns
    except OSError:
        width = 100
    # Use almost the full terminal; keep a tiny right margin for scrollbars.
    return max(72, width - 1)


def _paint(enabled: bool, code: str, text: str) -> str:
    return f"{code}{text}{RESET}" if enabled else text


def _compact(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return str(value)


def _counted(value: int, singular: str, plural: str | None = None) -> str:
    return f"{_compact(value)} {singular if value == 1 else plural or singular + 's'}"


def _clip(value: Any, width: int) -> str:
    text = str(value)
    if width <= 0:
        return ""
    return text if len(text) <= width else text[: max(1, width - 1)] + "…"


def _visible_len(text: str) -> int:
    """Length of text ignoring ANSI escape sequences."""
    length = 0
    i = 0
    while i < len(text):
        if text[i] == "\033":
            end = text.find("m", i)
            i = end + 1 if end != -1 else len(text)
            continue
        length += 1
        i += 1
    return length


def _pad(text: str, width: int, align: str = "left") -> str:
    visible = _visible_len(text)
    if visible >= width:
        return text
    pad = width - visible
    if align == "right":
        return " " * pad + text
    if align == "center":
        left = pad // 2
        return " " * left + text + " " * (pad - left)
    return text + " " * pad


def _bar(ratio: float, width: int, color: bool, fill_code: str = RED) -> str:
    """Horizontal bar in [0, 1] of `width` cells."""
    if width <= 0:
        return ""
    ratio = max(0.0, min(1.0, ratio))
    filled = ratio * width
    full = int(filled)
    frac = filled - full
    partial = _BAR_PARTIAL[min(7, int(frac * 8))] if full < width else ""
    body = _BAR_FULL * full + partial
    empty = width - _visible_len(body)
    if empty < 0:
        body = _BAR_FULL * width
        empty = 0
    if not color:
        return body + _BAR_EMPTY * empty
    if not body:
        return f"{DIM}{_BAR_EMPTY * empty}{RESET}"
    return f"{fill_code}{body}{RESET}{DIM}{_BAR_EMPTY * empty}{RESET}"


def _heat(ratio: float) -> str:
    if ratio <= 0:
        return GREEN
    if ratio < 0.15:
        return YELLOW
    if ratio < 0.4:
        return ORANGE
    if ratio < 0.7:
        return RED
    return BRIGHT_RED


def _rate_color(rate: float) -> str:
    if rate <= 0:
        return GREEN
    if rate < 1.0:
        return CYAN
    if rate < 2.5:
        return YELLOW
    if rate < 5.0:
        return ORANGE
    return BRIGHT_RED


def _rule(width: int, color: bool, char: str = "─") -> str:
    return _paint(color, DIM, char * width)


def _section(title: str, width: int, color: bool, accent: str = RED) -> str:
    label = f" {title} "
    fill = max(0, width - len(label))
    left = fill // 2
    right = fill - left
    return (
        _paint(color, DIM, "─" * left)
        + _paint(color, BOLD + accent, label)
        + _paint(color, DIM, "─" * right)
    )


def _kpi_inline(
    value: str,
    label: str,
    color: bool,
    value_code: str = BOLD + BRIGHT_RED,
) -> str:
    return f"{_paint(color, value_code, value)} {_paint(color, DIM, label)}"


def _render_trend(trend: dict[str, Any], color: bool) -> str:
    weeks = trend.get("weeks", [])
    if not weeks or not trend.get("messages_with_time"):
        return _paint(color, DIM, "8-week  unavailable")

    values = [week["curse_energy"]["value"] for week in weeks]
    sparkline = "".join(
        _SPARK_LEVELS[min(len(_SPARK_LEVELS) - 1, value * len(_SPARK_LEVELS) // 101)]
        for value in values
    )
    peak_index = max(range(len(values)), key=values.__getitem__)

    def short_date(value: str) -> str:
        return date.fromisoformat(value).strftime("%b %d")

    first = short_date(weeks[0]["week_start"])
    last = short_date(weeks[-1]["week_start"])
    peak = short_date(weeks[peak_index]["week_start"])
    coverage = trend["coverage_percent"]
    suffix = f"{first}–{last}  ·  peak {values[peak_index]} on {peak}"
    if coverage < 100:
        suffix += f"  ·  {coverage:.1f}% coverage"
    return (
        f"{_paint(color, BOLD + CYAN, sparkline)}  "
        f"{_paint(color, DIM, suffix)}"
    )


def _render_summary(
    summary: dict[str, Any],
    curse_energy: dict[str, Any],
    weekly_trend: dict[str, Any],
    width: int,
    color: bool,
) -> list[str]:
    uses = summary["abuse_uses"]
    msgs = summary["messages_with_abuse"]
    sessions = summary["affected_sessions"]
    rate = summary["message_rate_percent"]
    intensity = summary["uses_per_message"]
    total_msgs = summary["user_messages"]
    parsed = summary["sessions_parsed"]

    energy = curse_energy["value"]
    energy_label = curse_energy["label"].upper()
    energy_color = _rate_color(energy / 10)
    energy_line = (
        f"{_paint(color, DIM, 'CURSE ENERGY')}  "
        f"{_paint(color, BOLD + energy_color, f'{energy}/100')}  "
        f"{_paint(color, BOLD, energy_label)}"
    )
    if curse_energy["provisional"]:
        energy_line += f"  {_paint(color, DIM + YELLOW, 'PROVISIONAL')}"
    if summary["sessions_failed"]:
        energy_line += "  " + _paint(
            color,
            DIM + BRIGHT_RED,
            f"PARSER GAPS: {_compact(summary['sessions_failed'])}",
        )

    trend_line = _render_trend(weekly_trend, color)
    # Wide terminals: energy left, trend right on one hero line.
    # Narrow: stack so neither side clips.
    gap = 4
    if _visible_len(energy_line) + gap + _visible_len(trend_line) <= width:
        pad = width - _visible_len(energy_line) - _visible_len(trend_line)
        hero_lines = [energy_line + " " * pad + trend_line]
    else:
        hero_lines = [energy_line, trend_line]

    kpis = [
        _kpi_inline(_compact(uses), "uses", color, BOLD + BRIGHT_RED),
        _kpi_inline(_compact(msgs), "msgs w/ abuse", color, BOLD + ORANGE),
        _kpi_inline(_compact(sessions), "sessions", color, BOLD + YELLOW),
        _kpi_inline(f"{rate:.2f}%", "msg rate", color, BOLD + _rate_color(rate)),
        _kpi_inline(f"{intensity:.2f}", "uses / hit", color, BOLD + CYAN),
    ]
    context = (
        f"scanned {_counted(total_msgs, 'user message')} across "
        f"{_counted(parsed, 'session')}  ·  "
        f"{_counted(summary['harnesses_scanned'], 'harness provider')}"
    )

    lines = [
        *hero_lines,
        "",  # breathing room between hero and supporting stats
        "  ·  ".join(kpis),
        _paint(color, DIM, context),
    ]
    if curse_energy["provisional"]:
        reasons = "; ".join(curse_energy["provisional_reasons"])
        lines.append(_paint(color, DIM, f"energy provisional: {reasons}"))
    return lines


def _harness_fixed_width(name_w: int) -> int:
    # name + uses + rate + msgs + sess + volume + gaps (2 spaces × 6)
    return name_w + 5 + 6 + 5 + 5 + 7 + 12


def _render_harness_block(
    rows: Sequence[dict[str, Any]],
    width: int,
    color: bool,
    bar_width: int | None = None,
) -> list[str]:
    if not rows:
        return [_paint(color, DIM, "(no harness data)")]

    name_w = max(8, min(16, max(len(r["name"]) for r in rows)))
    fixed = _harness_fixed_width(name_w)
    if bar_width is None:
        bar_width = max(10, width - fixed)
    bar_width = max(8, bar_width)

    header = (
        f"{'harness':<{name_w}}  "
        f"{'uses':>5}  "
        f"{'':<{bar_width}}  "
        f"{'rate':>6}  "
        f"{'msgs':>5}  "
        f"{'sess':>5}  "
        f"{'volume':>7}"
    )
    rule_w = min(width, _visible_len(header))
    lines = [
        _paint(color, DIM, header),
        _paint(color, DIM, "─" * rule_w),
    ]

    for row in rows:
        uses = row["abuse_uses"]
        rate = row["message_rate_percent"]
        ratio = min(rate / 10.0, 1.0)
        heat = _heat(ratio)
        name = _clip(row["name"], name_w)
        name_s = _paint(color, BOLD if uses else DIM, f"{name:<{name_w}}")
        uses_s = _paint(color, heat + BOLD if uses else DIM, f"{uses:>5}")
        bar = _bar(ratio, bar_width, color, heat)
        rate_s = _paint(color, _rate_color(rate) if uses else DIM, f"{rate:>5.2f}%")
        msgs_s = _paint(
            color, DIM if not uses else "", f"{row['messages_with_abuse']:>5}"
        )
        sess_s = _paint(
            color, DIM if not uses else "", f"{row['affected_sessions']:>5}"
        )
        vol_s = _paint(color, DIM, f"{_compact(row['user_messages']):>7}")
        lines.append(
            f"{name_s}  {uses_s}  {bar}  {rate_s}  {msgs_s}  {sess_s}  {vol_s}"
        )
    return lines


def _terms_fixed_width(term_w: int) -> int:
    # term + uses + share + gaps (2 spaces × 3)
    return term_w + 5 + 6 + 6


def _render_terms_block(
    rows: Sequence[dict[str, Any]],
    width: int,
    color: bool,
    bar_width: int | None = None,
    limit: int = 12,
) -> list[str]:
    if not rows:
        return [_paint(color, DIM, "(no terms matched)")]

    rows = list(rows[:limit])
    max_uses = max((r["uses"] for r in rows), default=1) or 1
    term_w = max(8, min(16, max(len(r["term"]) for r in rows)))
    fixed = _terms_fixed_width(term_w)
    if bar_width is None:
        bar_width = max(10, width - fixed)
    bar_width = max(8, bar_width)

    header = f"{'term':<{term_w}}  {'uses':>5}  {'share':>6}  {'':<{bar_width}}"
    rule_w = min(width, _visible_len(header))
    lines = [
        _paint(color, DIM, header),
        _paint(color, DIM, "─" * rule_w),
    ]

    for row in rows:
        uses = row["uses"]
        share = row["share_percent"]
        ratio = uses / max_uses
        heat = _heat(ratio)
        term = _clip(row["term"], term_w)
        term_s = _paint(color, BOLD, f"{term:<{term_w}}")
        uses_s = _paint(color, heat + BOLD, f"{uses:>5}")
        share_s = _paint(color, DIM, f"{share:>5.1f}%")
        bar = _bar(ratio, bar_width, color, heat)
        lines.append(f"{term_s}  {uses_s}  {share_s}  {bar}")
    return lines


def _render_models_block(
    rows: Sequence[dict[str, Any]],
    width: int,
    color: bool,
    limit: int = 12,
) -> list[str]:
    if not rows:
        return [_paint(color, DIM, "(no model data)")]

    eligible_rows = [row for row in rows if row["comparison_eligible"]]
    provisional_rows = [row for row in rows if not row["comparison_eligible"]]
    reserved = min(2, len(provisional_rows), limit)
    rows = eligible_rows[: limit - reserved] + provisional_rows[:reserved]

    # Fixed columns: rank + model + uses + rate + volume + sample + harness + gaps
    model_w = 24 if width >= 110 else 18
    harness_w = 18 if width >= 110 else 14
    fixed = 2 + 2 + model_w + 2 + 5 + 2 + 2 + 6 + 2 + 7 + 2 + 6 + 2 + harness_w
    bar_w = max(10, width - fixed)

    header = (
        f"{'#':>2}  "
        f"{'model':<{model_w}}  "
        f"{'uses':>5}  "
        f"{'':<{bar_w}}  "
        f"{'rate':>6}  "
        f"{'volume':>7}  "
        f"{'sample':>6}  "
        f"{'harness':<{harness_w}}"
    )
    lines = [
        _paint(color, DIM, header),
        _paint(color, DIM, "─" * min(width, _visible_len(header))),
    ]

    for idx, row in enumerate(rows, start=1):
        uses = row["abuse_uses"]
        rate = row["message_rate_percent"]
        ratio = min(rate / 10.0, 1.0)
        heat = _heat(ratio)
        eligible = row["comparison_eligible"]
        rank = _paint(color, DIM, f"{idx:>2}" if eligible else " ~")
        model = _paint(
            color,
            BOLD if eligible and idx <= 3 else DIM if not eligible else "",
            f"{_clip(row['name'], model_w):<{model_w}}",
        )
        uses_s = _paint(color, heat + BOLD if eligible else DIM, f"{uses:>5}")
        bar = _bar(ratio, bar_w, color, heat)
        rate_s = _paint(color, _rate_color(rate) if eligible else DIM, f"{rate:>5.2f}%")
        volume_s = _paint(color, DIM, f"{_compact(row['user_messages']):>7}")
        sample_s = _paint(
            color, GREEN if eligible else YELLOW, f"{'ok' if eligible else 'prov':>6}"
        )
        harness = _paint(
            color, DIM, f"{_clip(','.join(row['harnesses']), harness_w):<{harness_w}}"
        )
        lines.append(
            f"{rank}  {model}  {uses_s}  {bar}  {rate_s}  {volume_s}  {sample_s}  {harness}"
        )
    return lines


def _render_parser_block(
    rows: Sequence[dict[str, Any]],
    width: int,
    color: bool,
) -> list[str]:
    if not rows:
        return []

    name_w = max(8, min(14, max(len(r["harness"]) for r in rows)))
    # fixed prefix before root
    fixed = name_w + 6 + 6 + 5 + 6 + 8 + 12  # cols + gaps
    root_w = max(16, width - fixed)

    header = (
        f"{'harness':<{name_w}}  "
        f"{'found':>6}  "
        f"{'parsed':>6}  "
        f"{'fail':>5}  "
        f"{'msgs':>6}  "
        f"{'status':<8}  "
        f"{'root':<{root_w}}"
    )
    lines = [
        _paint(color, DIM, header),
        _paint(color, DIM, "─" * min(width, _visible_len(header))),
    ]

    for row in rows:
        failed = row["failed_sessions"]
        warnings = row["warnings"]
        ok = not failed and not warnings
        if ok:
            status = _paint(color, GREEN, "ok")
        elif failed:
            status = _paint(color, BRIGHT_RED, "fail")
        else:
            status = _paint(color, YELLOW, "warn")
        name = f"{row['harness']:<{name_w}}"
        roots = ", ".join(row.get("roots") or [])
        root_s = _paint(color, DIM, _clip(roots, root_w))
        lines.append(
            f"{name}  "
            f"{row['discovered_sessions']:>6}  "
            f"{row['parsed_sessions']:>6}  "
            f"{_paint(color, BRIGHT_RED if failed else DIM, f'{failed:>5}')}  "
            f"{row['user_messages']:>6}  "
            f"{_pad(status, 8)}  "
            f"{root_s}"
        )
    return lines


def _render_examples(
    examples: Sequence[dict[str, Any]],
    width: int,
    color: bool,
) -> list[str]:
    if not examples:
        return []
    lines = [
        _section("PRIVATE EXAMPLES  (only with --examples)", width, color, ORANGE),
        "",
    ]
    for i, example in enumerate(examples, start=1):
        meta = (
            f"{_paint(color, BOLD + CYAN, f'#{i}')}  "
            f"{_paint(color, BOLD, example['harness'])} · "
            f"{_paint(color, DIM, example['model'])} · "
            f"{_paint(color, DIM, _clip(example['session_id'], 24))}"
        )
        terms = _paint(
            color,
            BRIGHT_RED,
            "  [" + ", ".join(example["terms"]) + "]",
        )
        lines.append(meta + terms)
        excerpt = _clip(example["excerpt"], width - 4)
        lines.append(f"  {_paint(color, DIM, excerpt)}")
        lines.append("")
    return lines


def _side_by_side(
    left: list[str],
    right: list[str],
    left_width: int,
    gap: int = 4,
) -> list[str]:
    height = max(len(left), len(right))
    left = left + [""] * (height - len(left))
    right = right + [""] * (height - len(right))
    spacer = " " * gap
    out: list[str] = []
    for left_line, right_line in zip(left, right):
        out.append(_pad(left_line, left_width) + spacer + right_line)
    return out


def render_text(report: dict[str, Any], color: bool | None = None) -> str:
    color_on = _use_color(color)
    width = _term_width()
    summary = report["summary"]

    logo = LOGO if width >= 90 else LOGO_COMPACT
    lines: list[str] = [
        *(_paint(color_on, BOLD + RED, row) for row in logo),
        _paint(
            color_on,
            DIM,
            "abusive language in local coding-agent chats  ·  read-only  ·  nothing leaves this machine",
        ),
        "",
        _section("OVERVIEW", width, color_on),
        "",
        *_render_summary(
            summary,
            report["curse_energy"],
            report["weekly_trend"],
            width,
            color_on,
        ),
        "",
    ]

    harness_rows = report["by_harness"]
    term_rows = report["top_terms"]

    if width >= 100:
        # Fill the full width: ~55% harnesses / ~45% terms
        gap = 4
        left_w = int(width * 0.55)
        right_w = width - left_w - gap

        # Give leftover column space to the bars
        name_w = max(
            8,
            min(16, max((len(r["name"]) for r in harness_rows), default=10)),
        )
        term_w = max(
            8,
            min(16, max((len(r["term"]) for r in term_rows[:12]), default=10)),
        )
        left_bar = max(12, left_w - _harness_fixed_width(name_w))
        right_bar = max(12, right_w - _terms_fixed_width(term_w))

        left_block = [
            _paint(color_on, BOLD + RED, "HARNESSES"),
            _paint(color_on, DIM, "bars show abusive-message rate · 10% fills bar"),
            "",
            *_render_harness_block(harness_rows, left_w, color_on, bar_width=left_bar),
        ]
        right_block = [
            _paint(color_on, BOLD + ORANGE, "TOP TERMS"),
            _paint(color_on, DIM, "share of all abusive uses"),
            "",
            *_render_terms_block(term_rows, right_w, color_on, bar_width=right_bar),
        ]
        lines.extend(_side_by_side(left_block, right_block, left_w, gap=gap))
    else:
        lines.extend(
            [
                _section(
                    "HARNESSES  abusive-message rate · 10% fills bar",
                    width,
                    color_on,
                ),
                "",
                *_render_harness_block(harness_rows, width, color_on),
                "",
                _section(
                    "TOP TERMS  share of all abusive uses", width, color_on, ORANGE
                ),
                "",
                *_render_terms_block(term_rows, width, color_on),
            ]
        )

    lines.extend(
        [
            "",
            _section(
                "MODELS  abusive-message rate · minimum 50 messages",
                width,
                color_on,
                CYAN,
            ),
            "",
            *_render_models_block(report["by_model"], width, color_on),
            "",
            _section("PARSER HEALTH", width, color_on, GREEN),
            "",
            *_render_parser_block(report["parser_diagnostics"], width, color_on),
        ]
    )

    if report.get("examples"):
        lines.append("")
        lines.extend(_render_examples(report["examples"], width, color_on))

    lines.extend(
        [
            "",
            _rule(width, color_on),
            _paint(
                color_on,
                DIM,
                "Each use is one abusive term in user prose. Code fences & inline code are ignored.",
            ),
            _paint(
                color_on,
                DIM,
                "Harness and model bars show message rate. Terms rank by uses. Intent and target are not inferred.",
            ),
        ]
    )
    return "\n".join(lines)
