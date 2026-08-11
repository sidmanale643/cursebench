"""Command-line entry point for CurseBench."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .benchmark import run_benchmark
from .lexicon import load_custom_rules
from .providers import ADAPTERS, build_adapters
from .report import render_text


def _root(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("root must use HARNESS=PATH")
    harness, raw_path = value.split("=", 1)
    if harness not in ADAPTERS:
        raise argparse.ArgumentTypeError(f"unknown harness {harness!r}")
    if not raw_path.strip():
        raise argparse.ArgumentTypeError("root path cannot be empty")
    return harness, Path(raw_path).expanduser()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cursebench",
        description="Rank coding-agent harnesses and models by abuse found in local user chats.",
    )
    parser.add_argument(
        "--provider",
        action="append",
        choices=["all", *ADAPTERS],
        help="scan one provider; repeat for several (default: all)",
    )
    parser.add_argument(
        "--root",
        action="append",
        type=_root,
        default=[],
        metavar="HARNESS=PATH",
        help="override a provider's default chat root or OpenCode database",
    )
    parser.add_argument(
        "--custom-terms",
        type=Path,
        metavar="FILE",
        help="add private newline-delimited terms; # starts a comment",
    )
    parser.add_argument(
        "--limit-sessions",
        type=int,
        metavar="N",
        help="scan at most N sessions per provider",
    )
    parser.add_argument(
        "--examples",
        type=int,
        default=0,
        metavar="N",
        help="include up to N private message excerpts in the output",
    )
    parser.add_argument(
        "--json",
        nargs="?",
        const="-",
        metavar="FILE",
        help="write JSON to FILE, or to stdout when FILE is omitted",
    )
    parser.add_argument(
        "--no-color", action="store_true", help="disable terminal colors"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.limit_sessions is not None and args.limit_sessions < 1:
        parser.error("--limit-sessions must be at least 1")
    if args.examples < 0:
        parser.error("--examples cannot be negative")

    selected = args.provider or ["all"]
    if "all" in selected:
        if len(selected) > 1:
            parser.error("--provider all cannot be combined with another provider")
        names = list(ADAPTERS)
    else:
        names = list(dict.fromkeys(selected))

    roots = dict(args.root)
    unused_roots = sorted(set(roots) - set(names))
    if unused_roots:
        parser.error(
            "root override supplied for an unselected provider: "
            + ", ".join(unused_roots)
        )

    try:
        custom_rules = load_custom_rules(args.custom_terms)
        adapter_results = [
            adapter.scan(args.limit_sessions)
            for adapter in build_adapters(names, roots)
        ]
        report = run_benchmark(adapter_results, custom_rules, args.examples)
    except (OSError, ValueError) as exc:
        print(f"cursebench: {exc}", file=sys.stderr)
        return 2

    encoded = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json == "-":
        print(encoded)
    else:
        if args.json:
            output_path = Path(args.json).expanduser()
            output_path.write_text(encoded + "\n", encoding="utf-8")
        print(render_text(report, color=False if args.no_color else None))
        if args.json:
            print(f"\nJSON report: {output_path}", file=sys.stderr)

    failures = sum(item["failed_sessions"] for item in report["parser_diagnostics"])
    parsed = sum(item["parsed_sessions"] for item in report["parser_diagnostics"])
    missing_selected_store = not parsed and any(
        item["warnings"] for item in report["parser_diagnostics"]
    )
    return 1 if (failures and not parsed) or missing_selected_store else 0


if __name__ == "__main__":
    raise SystemExit(main())
