"""The command line."""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
from datetime import date
from importlib.resources import files
from pathlib import Path

from . import __version__
from .check import Report, Version, check_files, check_url
from .compare import CHANGED, SAME, SMALL, Difference
from .web import Web, decode

WIDTH = 100
SHOWN = 5


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="saysupdated", description="The page says it was updated. See what changed since the last archived copy "
        "that still showed the older date.", epilog="exit code: 0 compared, 3 can't tell")
    parser.add_argument("url", nargs="?", help="the address of one page")
    parser.add_argument("--since", type=_date, metavar="YYYY-MM-DD",
                        help="compare with the last copy from before this date, whatever the page says")
    parser.add_argument("--files", nargs=2, metavar=("BEFORE", "AFTER"), type=Path,
                        help="compare two saved HTML files, without any network")
    parser.add_argument("--demo", action="store_true", help="compare two pages that come with the tool")
    parser.add_argument("--all", action="store_true", help="print every change instead of the first few")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--version", action="version", version=f"saysupdated {__version__}")
    args = parser.parse_args(argv)
    if sum(map(bool, (args.url, args.files, args.demo))) != 1:
        parser.error("give one address, or --files, or --demo")

    if args.url:
        url = args.url if "://" in args.url else f"https://{args.url}"
        if not url.startswith(("http://", "https://")):
            parser.error("the address has to start with http:// or https://")
        report = check_url(url, Web(say=_progress), args.since)
        _progress("")
    else:
        folder = files("saysupdated") / "demo"
        paths = args.files or (folder / "before.html", folder / "after.html")
        try:
            report = check_files(*(decode(p.read_bytes()) for p in paths))
        except OSError as error:
            parser.error(f"cannot read {error.filename}: {error.strerror}")
    print(json.dumps(to_dict(report), indent=2, ensure_ascii=False) if args.json
          else render(report, None if args.all else SHOWN))
    return 3 if report.cannot_tell else 0


def render(report: Report, limit: int | None = SHOWN) -> str:
    out = [report.url, ""] if report.url else []
    if report.now:
        out += _claims(report.now)
    if report.before:
        out += [_row("compared", _describe(report.before)), _row("with", _describe(report.now, now=True))]
    out.append("")
    if report.cannot_tell:
        out += [f"CAN'T TELL: {report.cannot_tell}.".replace("..", ".")]
    else:
        out += _verdict(report) + _changes(report.difference, limit)
    if report.earlier:
        out += _earlier(report, limit)
    for note in report.notes:
        out += ["", *_wrap(f"Note: {note}.")]
    links = [("then", report.before), ("now", report.now)]
    if report.url and report.before:
        out += ["", "See for yourself"]
        out += [f"  {name:<6}{v.copy.link if v.copy else report.url}" for name, v in links]
    return "\n".join(out)


def _claims(now: Version) -> list[str]:
    rows = []
    for i, claim in enumerate(now.claims):
        apart = abs((claim.day - now.claims[0].day).days)
        exact = claim.exact and now.claims[0].exact
        differs = f", {apart} {'day' if apart == 1 else 'days'} from the first" if apart and exact else ""
        quote = f': "{claim.text}"' if claim.text else ""
        rows.append(_row("" if i else "says updated", f"{claim}  {claim.where}{quote}{differs}"))
    return rows or [_row("says updated", "nothing")]


def _describe(version: Version, now: bool = False) -> str:
    words = f"{version.text.words:,} words"
    if not version.copy:
        return f"the page now, {words}" if now else f"the older file, dated {version.claim or 'nowhere'}, {words}"
    shown = f"dated {version.claim}" if version.claim else "without an update date"
    return f"the archived copy of {version.copy.day}, {shown}, {words}"


def _verdict(report: Report) -> list[str]:
    d = report.difference
    if d.verdict == SAME:
        head = "NO TEXT CHANGE FOUND"
        detail = "The article says the same as in the older version."
        if d.dates_only:
            detail = "The article says the same as in the older version, apart from dates and years."
    else:
        head = {SMALL: "SMALL EDIT", CHANGED: "TEXT CHANGED"}[d.verdict]
        detail = f"{_percent(d.new_share)} of the words are new, {_percent(d.gone_share)} of the old ones are gone."
    return [head, *_wrap(detail)]


def _changes(d: Difference, limit: int | None) -> list[str]:
    out: list[str] = []
    out += _section("reworded", [("-", p.old, "+", p.new) for p in d.reworded], limit)
    out += _section("new", [("+", s) for s in d.new], limit)
    out += _section("gone", [("-", s) for s in d.gone], limit)
    out += _section("only a date or year changed", [("-", p.old, "+", p.new) for p in d.dates_only], limit)
    out += _section("links added", [("+", s) for s in d.links_new], limit)
    out += _section("links removed", [("-", s) for s in d.links_gone], limit)
    if d.around:
        out += ["", *_wrap(f"Outside the article (menus, boxes, teasers) {d.around} "
                           f"{'piece' if d.around == 1 else 'pieces'} of text differ. They are not counted.")]
    return out


def _section(title: str, items: list[tuple[str, ...]], limit: int | None) -> list[str]:
    if not items:
        return []
    out = ["", f"{title} ({len(items)})"]
    for item in items[:limit]:
        for sign, text in zip(item[::2], item[1::2], strict=True):
            out += textwrap.wrap(text, WIDTH, initial_indent=f"  {sign} ", subsequent_indent="    ",
                                 break_long_words=False, break_on_hyphens=False)
    if limit is not None and len(items) > limit:
        out.append(f"  ... and {len(items) - limit} more (--all)")
    return out


def _earlier(report: Report, limit: int | None) -> list[str]:
    d, copy = report.earlier_difference, report.earlier.copy
    if d.verdict == SAME:
        return ["", *_wrap(f"The copy of {copy.day} already had the text of {report.before.copy.day}.")]
    return ["", *_wrap(f"The text did change before that. Between the copies of {copy.day} and "
                       f"{report.before.copy.day}, {_percent(d.new_share)} of the words were new. The edit may have "
                       "come first and the date later."), *_changes(d, limit)]


def to_dict(report: Report) -> dict:
    def side(v: Version | None) -> dict | None:
        return v and {
            "archived": v.copy.day.isoformat() if v.copy else None,
            "link": v.copy.link if v.copy else report.url or None,
            "words": v.text.words, "title": v.text.title,
            "claims": [{"date": str(c), "where": c.where, "text": c.text} for c in v.claims]}

    def changes(d: Difference | None) -> dict | None:
        return d and {
            "verdict": d.verdict, "new_share": round(d.new_share, 4), "gone_share": round(d.gone_share, 4),
            "reworded": [[p.old, p.new] for p in d.reworded], "new": d.new, "gone": d.gone,
            "dates_only": [[p.old, p.new] for p in d.dates_only],
            "links_new": d.links_new, "links_gone": d.links_gone,
            "outside_the_article": d.around}

    return {"saysupdated": __version__, "url": report.url or None, "verdict": report.verdict,
            "reason": report.cannot_tell or None, "now": side(report.now), "before": side(report.before),
            "changes": changes(report.difference), "earlier": side(report.earlier),
            "earlier_changes": changes(report.earlier_difference), "notes": report.notes}


def _row(name: str, text: str) -> str:
    return f"{name:<14}{text}"


def _percent(share: float) -> str:
    return "less than 1%" if 0 < share < 0.01 else f"{share:.0%}"


def _wrap(text: str) -> list[str]:
    return textwrap.wrap(text, WIDTH, break_long_words=False, break_on_hyphens=False)


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text} is not a date like 2026-03-31") from None


def _progress(text: str) -> None:
    if sys.stderr.isatty():
        print(f"\r\033[K{text}", end="", file=sys.stderr, flush=True)
