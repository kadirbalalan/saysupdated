"""Find the update dates a page claims, and where it claims them."""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

from selectolax.lexbor import LexborHTMLParser

ON_PAGE = "on the page"
JSON_LD = "JSON-LD"
META = "meta tag"

_MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
_MONTHS |= {m[:3]: i for m, i in _MONTHS.items()} | {"sept": 9}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(rf"""
    (?P<iso>\b(?:19|20)\d\d[-/.]\d{{1,2}}[-/.]\d{{1,2}})
  | \b(?P<m1>{_MONTH})\b\.?\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y1>(?:19|20)\d\d)\b
  | \b(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?(?P<m2>{_MONTH})\b\.?,?\s+(?P<y2>(?:19|20)\d\d)\b
  | \b(?P<n1>\d{{1,2}})(?P<sep>[./])(?P<n2>\d{{1,2}})(?P=sep)(?P<y3>(?:19|20)\d\d)\b
  | \b(?P<m4>{_MONTH})\b\.?,?\s+(?P<y4>(?:19|20)\d\d)\b
""", re.I | re.X)
# "Reviewed" is left out on purpose: somebody read the page again, which does not claim that it changed.
_LABEL = re.compile(r"\b(?:(?:last\s+)?(?:updated|modified|revised|edited)|last\s+update)\b", re.I)
_BETWEEN = re.compile(r"[\s:,|·•–—-]*(?:on|at|in|by [^|]{0,25})?[\s:,|·•–—-]*(?:\w+day,?\s+)?", re.I)
_ARTICLE = re.compile(r"(?:Article|Posting|Report|HowTo|Recipe|Guide)$")
_PAGE = re.compile(r"(?:Page|CreativeWork|Product)$")


@dataclass(frozen=True)
class Claim:
    day: date
    where: str
    text: str = ""       # what the page says, for a date on the page
    exact: bool = True   # False for "Updated March 2026"

    def __str__(self) -> str:
        return self.day.isoformat() if self.exact else self.day.strftime("%Y-%m")


def parse(text: str) -> tuple[date, bool] | None:
    """The first date in the text, and whether it names a day. 03/04/2026 is refused: it has two meanings."""
    for m in _DATE.finditer(text):
        found = _to_date(m)
        if found:
            return found
    return None


def _to_date(m: re.Match) -> tuple[date, bool] | None:
    try:
        if m["iso"]:
            return date(*map(int, re.split(r"[-/.]", m["iso"]))), True
        if m["m1"]:
            return date(int(m["y1"]), _MONTHS[m["m1"].lower()], int(m["d1"])), True
        if m["m2"]:
            return date(int(m["y2"]), _MONTHS[m["m2"].lower()], int(m["d2"])), True
        if m["y4"]:
            return date(int(m["y4"]), _MONTHS[m["m4"].lower()], 1), False
        first, second, year = int(m["n1"]), int(m["n2"]), int(m["y3"])
        if m["sep"] == "." or first > 12:
            return date(year, second, first), True
        if second > 12 or first == second:
            return date(year, first, second), True
    except ValueError:
        pass
    return None


def claims(tree: LexborHTMLParser, lines: list[str], boxed: list[str] | None = None) -> list[Claim]:
    """Every place where the page says when it was updated, the most visible one first. `lines` holds what is in
    plain sight, `boxed` also what is hidden or in a box."""
    data = [c for c in (_json_ld(tree), _meta(tree)) if c]
    seen = _on_page(lines)
    if not seen:
        # A date in a box may belong to a teaser for another article. Believe it only if the page's own data agrees.
        found = _on_page(boxed or [])
        if found and any(abs((found.day - c.day).days) <= 1 for c in data):
            seen = found
    return ([seen] if seen else []) + data


def _on_page(lines: list[str]) -> Claim | None:
    for line in lines:
        for label in _LABEL.finditer(line):
            # "Updated: March 3, 2026", or "March 3, 2026 (updated)". In a sentence it is a story, not a claim.
            after = line[label.end():label.end() + 45]
            before = line[max(0, label.start() - 30):label.start()]
            m = _DATE.search(after)
            if m and _BETWEEN.fullmatch(after[:m.start()]):
                text = line[label.start():label.end() + m.end()]
            elif (m := _DATE.search(before)) and re.fullmatch(r"[\s(:,|·•–—-]*", before[m.end():]):
                text = before[m.start():] + label.group()
            else:
                continue
            day = _to_date(m)
            if day:
                return Claim(day[0], ON_PAGE, re.sub(r"\s+", " ", text).strip(), day[1])
    return None


def _json_ld(tree: LexborHTMLParser) -> Claim | None:
    best: tuple[int, date] | None = None
    for script in tree.css("script[type*='ld+json' i]"):
        for node in _nodes(_loads(script.text())):
            kinds = node.get("@type")
            kinds = [str(k) for k in kinds] if isinstance(kinds, list) else [str(kinds)]
            rank = 0 if any(map(_ARTICLE.search, kinds)) else 1 if any(map(_PAGE.search, kinds)) else None
            day = parse(str(node.get("dateModified") or ""))
            if rank is not None and day and (best is None or rank < best[0]):
                best = rank, day[0]
    return Claim(best[1], JSON_LD) if best else None


def _loads(text: str) -> object:
    text = re.sub(r"^\s*(?:<!--|//<!\[CDATA\[)|(?:-->|//\]\]>)\s*$", "", text)
    try:
        return json.loads(text, strict=False)
    except (ValueError, RecursionError):
        return None


def _nodes(data: object) -> Iterator[dict]:
    if isinstance(data, dict):
        yield data
        # An article's own comments and related articles carry dates of their own.
        for key in ("@graph", "mainEntity", "mainEntityOfPage", "blogPost"):
            yield from _nodes(data.get(key))
    elif isinstance(data, list):
        for item in data:
            yield from _nodes(item)


def _meta(tree: LexborHTMLParser) -> Claim | None:
    names = ("article:modified_time", "og:updated_time", "last-modified", "datemodified", "dc.date.modified")
    for el in tree.css("meta[content], [itemprop='dateModified']"):
        about = el.attributes
        name = next((about[k] for k in ("property", "name", "itemprop", "http-equiv") if about.get(k)), "").lower()
        if name in names:
            day = parse(about.get("content") or about.get("datetime") or el.text())
            if day:
                return Claim(day[0], META, exact=day[1])
    return None
