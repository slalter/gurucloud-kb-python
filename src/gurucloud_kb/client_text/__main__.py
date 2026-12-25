"""Check an email body before it is staged: ``python -m gurucloud_kb.client_text body.md``.

Exit 0 = clean, 3 = reword and run again, 2 = the file could not be read.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from .lint import LintReport, lint_text

EXIT_CLEAN, EXIT_UNREADABLE, EXIT_REWORD = 0, 2, 3


def format_report(report: LintReport) -> str:
    if report.ok:
        return f"clean: {report.words} words, nothing to reword"
    lines = [f"{len(report.hits)} to reword ({report.words} words):"]
    for hit in report.hits:
        lines += [f"  line {hit.line}: {hit.what}", f"      {hit.excerpt}", f"      Fix: {hit.fix}"]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {__package__}", description="Check an email body (markdown) against the writing standard.")
    parser.add_argument("body", help="path to the email body, or - for stdin")
    parser.add_argument("--subject", help="subject of a new thread; leave out for a reply")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--structure-only", action="store_true", help="skip the wording and filler rules")
    args = parser.parse_args(argv)
    try:
        body = sys.stdin.read() if args.body == "-" else Path(args.body).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"cannot read {args.body}: {exc}", file=sys.stderr)
        return EXIT_UNREADABLE
    checks = not args.structure_only
    report = lint_text(body, subject=args.subject, wording=checks, filler=checks)
    print(report.model_dump_json(indent=2) if args.json else format_report(report))
    return EXIT_CLEAN if report.ok else EXIT_REWORD


if __name__ == "__main__":
    raise SystemExit(main())
