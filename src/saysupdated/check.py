"""Find the right archived copy, compare, and say what can be said."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urljoin, urlsplit

from .compare import CHANGED, SAME, Difference, compare, tokens
from .dates import Claim, claims
from .text import Text, parse_html, read
from .web import Copy, FetchError, Refused, Web

# Fewer words than this are a cookie wall, a bot check or a page that JavaScript would fill, not an article.
MIN_WORDS = 120
# How many copies to open at most while looking for the last one with the older date.
MAX_COPIES = 12
# An edit is often online a while before the date moves, so if little has changed an older copy is compared too.
FURTHER_BACK = timedelta(days=30)


class CannotTell(Exception):
    """There is no honest answer. The message says why."""


@dataclass
class Version:
    text: Text
    claims: list[Claim]
    copy: Copy | None = None  # None for the live page or a local file
    canonical: str = ""       # the address the page gives as its own

    @property
    def claim(self) -> Claim | None:
        return self.claims[0] if self.claims else None

    @property
    def readable(self) -> bool:
        return self.text.words >= MIN_WORDS


@dataclass
class Report:
    url: str
    now: Version | None = None
    before: Version | None = None
    difference: Difference | None = None
    earlier: Version | None = None              # an older copy, when `before` nearly has today's text
    earlier_difference: Difference | None = None
    since: date | None = None                   # a date given by the user in place of the page's own
    cannot_tell: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        return self.difference.verdict if self.difference and not self.cannot_tell else "can't tell"


def version(html: str, copy: Copy | None = None) -> Version:
    tree = parse_html(html)
    try:
        text = read(tree)
        found = claims(tree, text.first, text.lines)
    except RecursionError:
        raise CannotTell("the page is nested too deeply to be read") from None
    link = tree.css_first("link[rel='canonical' i]")
    return Version(text, found, copy, (link.attributes.get("href") or "") if link else "")


def check_files(before: str, after: str) -> Report:
    report = Report("")
    try:
        report.now, report.before = version(after), version(before)
        _compare(report)
    except CannotTell as reason:
        report.cannot_tell = str(reason)
    return report


def check_url(url: str, web: Web, since: date | None = None, today: date | None = None) -> Report:
    report = Report(url, since=since)
    try:
        _check_url(report, web, today or date.today())
    except (CannotTell, FetchError) as reason:
        report.cannot_tell = str(reason)
    return report


def _check_url(report: Report, web: Web, today: date) -> None:
    live_error = ""
    addresses = [report.url]
    try:
        html, address = web.live(report.url)
        report.now = version(html)
        addresses = _addresses(report.url, address, report.now.canonical)
    except Refused as error:
        live_error = f"the site refused the request ({error})"
    except FetchError as error:
        live_error = f"the site could not be reached ({error})"
    if report.now and not report.now.readable:
        live_error = f"the live page has only {report.now.text.words} words of text without JavaScript"

    if live_error:
        copies = _copies(addresses, report.since or today, web)
        report.now = _newest_readable(copies, web)
        if not report.now:
            raise CannotTell(f"{live_error}, and there is no recent archived copy to use in its place")
        report.notes.append(f"{live_error}, so the newest archived copy, from {report.now.copy.day}, stands for the "
                            "page as it is now")
        copies = [c for c in copies if c.stamp < report.now.copy.stamp]
    else:
        copies = None

    claim = report.now.claim
    if not claim and not report.since:
        raise CannotTell("the page does not say when it was updated. If somebody told you a date, use --since")
    turn = report.since or claim.day
    if turn > today + timedelta(days=1):
        whose = "the date you gave" if report.since else "the date on the page"
        report.notes.append(f"{whose}, {turn}, is in the future")
    if copies is None:
        copies = _copies(addresses, min(turn, today), web)
    if not copies:
        raise CannotTell("the Internet Archive has no copy of this page from the two years before the date")

    report.before = _last_with_older_date(report, copies, turn, web)
    _compare(report)

    before = report.before
    if before.claim and claim and not report.since and before.copy and (
            abs((before.claim.day - before.copy.day).days) <= 1
            and abs((claim.day - (report.now.copy.day if report.now.copy else today)).days) <= 1):
        report.notes.append("the date on this page seems to move by itself: the archived copy also carried the date of "
                            "the day it was made")
    if report.difference.verdict != CHANGED:
        _look_further_back(report, copies, web)


def _addresses(given: str, found: str, canonical: str) -> list[str]:
    """The archive files a page under each address it has had: ask for the current one first, then for the others."""
    def site(url: str) -> str:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    current = urljoin(found, canonical) if canonical else found
    options = [current if site(current) == site(found) else found, found, given]
    return list(dict.fromkeys(options))


def _copies(addresses: list[str], turn: date, web: Web) -> list[Copy]:
    copies: list[Copy] = []
    for address in addresses:
        copies = web.copies(address, turn - timedelta(days=730)) or copies
        if copies and copies[0].day < turn:
            break
    return copies


def _newest_readable(copies: list[Copy], web: Web) -> Version | None:
    for copy in reversed(copies[-3:]):
        found = _open(copy, web)
        if found and found.readable:
            return found
    return None


def _open(copy: Copy, web: Web) -> Version | None:
    """None if the archive lists this copy and then does not have it, which happens. Another one may do."""
    try:
        return version(*web.copy(copy))
    except Refused:
        return None


def _last_with_older_date(report: Report, copies: list[Copy], turn: date, web: Web) -> Version:
    """The last copy that still shows an older date. Not simply the last copy before the date: sites set dates late, and
    in another time zone, and the copy closest to the change leaves the smallest gap."""
    opened: dict[int, Version | None] = {}

    def is_older(i: int) -> bool:
        if i not in opened:
            opened[i] = _open(copies[i], web)
        if not opened[i]:
            return copies[i].day < turn
        shown = _same_kind(opened[i], report.now)
        if report.since or not shown:
            return opened[i].copy.day < turn
        return shown.day < turn

    at = max((i for i, c in enumerate(copies) if c.day < turn), default=-1)
    if at < 0:
        raise CannotTell(f"the oldest archived copy in reach is from {copies[0].day}, which is not before {turn}")
    if not report.since:
        # Usually the next copy has the new date. If not, take longer and longer steps, then close in.
        step, end = 1, len(copies)
        while at + 1 < end and len(opened) < MAX_COPIES:
            probe = min(at + step, end - 1) if end == len(copies) else (at + end) // 2
            if is_older(probe):
                at, step = probe, step * 2
            else:
                end = probe
        if at + 1 < end:
            report.notes.append(f"a copy later than {copies[at].day} may still show the older date; there are many")
    unreadable = different = 0
    tries = len(opened) + 4
    while at >= 0 and len(opened) < tries:
        if is_older(at):
            found = opened[at]
            if found and found.readable and _is_same_page(found.text, report.now.text):
                return found
            different += bool(found and found.readable)
            unreadable += not (found and found.readable)
        at -= 1
    if different:
        raise CannotTell(f"the archived copies from before {turn} have hardly a sentence and no title in common with "
                         "the page now, so they are probably a different page or a consent form")
    if unreadable:
        raise CannotTell(f"the archived copies from before {turn} cannot be opened or hold almost no text (a cookie "
                         "wall, a bot check, or a page built by JavaScript)")
    raise CannotTell(f"no archived copy that was opened still shows a date before {turn}")


def _same_kind(version: Version, now: Version) -> Claim | None:
    """The date in the same place as the one the page shows now, or failing that any date it shows."""
    where = now.claim.where if now.claim else None
    return next((c for c in version.claims if c.where == where), version.claim)


def _look_further_back(report: Report, copies: list[Copy], web: Web) -> None:
    """An edit that was online before the date moved is in both versions, and then "no change" would be unfair."""
    before = report.before
    older = [c for c in copies if c.day < before.copy.day]
    far = [c for c in older if c.day <= before.copy.day - FURTHER_BACK]
    # The newest copies that are far enough back. Without one, the oldest there is, which may still show the edit.
    for copy in [*reversed(far[-3:]), *older[len(far):][:2]]:
        try:
            earlier = _open(copy, web)
        except FetchError:
            break
        if earlier and earlier.readable and _is_same_page(earlier.text, before.text):
            report.earlier, report.earlier_difference = earlier, compare(earlier.text, before.text)
            break
    apart = (before.copy.day - report.earlier.copy.day).days if report.earlier else 0
    if apart < FURTHER_BACK.days and not (report.earlier and report.earlier_difference.verdict != SAME):
        reach = (f"the oldest copy that could be compared is only {apart} days older" if apart
                 else "no older copy could be read")
        report.notes.append(f"an edit is often online before the date moves, and that could not be ruled out here: "
                            f"{reach}. So this result does not show that the page was left as it was")


def _compare(report: Report) -> None:
    old, new = report.before.text, report.now.text
    for which, text in (("older", old), ("newer", new)):
        if text.words < MIN_WORDS:
            raise CannotTell(f"the {which} version has only {text.words} words of text")
    if not _is_same_page(old, new):
        raise CannotTell("the two versions have hardly a sentence and no title in common, so one of them is probably a "
                         "different page")
    report.difference = compare(old, new)


def _is_same_page(old: Text, new: Text) -> bool:
    """Two sentences in common, or most of the title. One word is not enough: a consent form has a title too."""
    a, b = ({" ".join(tokens(s)) for s in t.article if len(tokens(s)) > 4} for t in (old, new))
    if len(a & b) >= 2:
        return True
    a, b = (set(w for w in tokens(t.title) if len(w) > 3) for t in (old, new))
    return len(a & b) > 0.5 * min(len(a), len(b)) > 0 and (len(a & b) > 1 or a == b)
