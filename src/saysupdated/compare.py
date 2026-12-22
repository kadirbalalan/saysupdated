"""Compare two readings of a page, sentence by sentence."""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher

from .dates import _DATE
from .text import UNSPACED, Text

SAME = "no text change found"
PERHAPS = "perhaps changed"
SMALL = "small edit"
CHANGED = "text changed"

# Below this share of new or removed words the edit is called small. The sentences are printed either way.
SMALL_SHARE = 0.05
# Two sentences with less in common than this are one removed and one new sentence, not a reworded one.
_REWORDED = 0.6

# Numbers keep their sign, point and unit: 3.5 is not 35, and 20% is not 20 euros. A hyphen inside "5-10" is no sign.
_NUMBER = r"(?<!\w)[-−]?\d+(?:[.,:]\d+)*|(?<![\w.,])[.,]\d+|\d+(?:[.,:]\d+)*"
# Accents and vowel signs that stand as characters of their own belong to the word: in Hindi they are the difference
# between a boy and a girl. Chinese, Japanese and Thai have no spaces, so there every character counts for itself.
_MARKS = "".join(c for c in map(chr, range(0x300, 0xFFFF)) if unicodedata.category(c) in ("Mn", "Mc")
                 and not 0xFE00 <= ord(c) <= 0xFE0F)
# Signs carry meaning (a tick, a currency, "<", "+"). Quotes, dashes, commas and the arrows on buttons do not.
_TOKEN = re.compile(rf"{_NUMBER}|[{UNSPACED}][{_MARKS}]*|(?:(?![{UNSPACED}])[^\W\d_][{_MARKS}]*)+|"
                    r"(?![|→➔➜⟶←•·▪■●○◦§¶])[^\w\s!-/:;?\[\]\\_{}\u2010-\u2027\u2030-\u205e\u00a1\u00a8\u00ab\u00b4\u00b7\u00b8\u00bb"
                    r"\u00bf\u3001-\u3003\u3008-\u3011\uff01-\uff0f\u0964\u0965\ufe00-\ufe0f`]|[+*#$%&=<>/@]")
# A year close to today is most likely "the best lamps of 2025". 1998 is a fact, and so are $2000 and 2000 mg.
_THIS_YEAR = date.today().year
_YEAR = re.compile(rf"(?<![\w$€£¥₹₺#])(?:{'|'.join(str(y) for y in range(_THIS_YEAR - 12, _THIS_YEAR + 3))})"
                   r"(?![\w%€$£¥₹°]|[.,:]\d|\s+(?:[%€$£¥₹]|(?:[mk]?g|mcg|lbs?|oz|[mck]?m|ft|[mc]?l|k?cal|calories|k?wh?|volts?|v|rpm|"
                   r"euros?|dollars?|pounds?|eur|usd|gbp|people|users|customers|words|hours|times|points|pieces|units)\b))",
                   re.I)
_STAMP = re.compile(r"\b(?:last\s+)?(?:updated|published|posted|reviewed|modified)\b(?:\s+(?:on|at))?"
                    r"|\b\d+\s*[- ]?min(?:ute)?s?\s+(?:read|reading)\b|\b\d+\s+(?:day|week|month)s?\s+ago\b", re.I)
# "This guide was updated on May 3, 2026 by our team": the date and its label go, the rest stays.
_LABEL = re.compile(r"\b(?:last\s+)?(?:updated?|published|posted|reviewed|modified|edited|revised)\b[\s:,]*"
                    r"(?:(?:on|at|in)\s+)?$", re.I)
# A line with a date and no other word in lower case is a byline: "Ada Kane, 3 May 2026, 7 min read".
_BYLINE_WORDS = {"by", "on", "at", "in", "and", "of", "the", "last", "ago"}


@dataclass(frozen=True)
class Pair:
    old: str
    new: str


@dataclass
class Difference:
    new: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    reworded: list[Pair] = field(default_factory=list)
    dates_only: list[Pair] = field(default_factory=list)
    links_new: list[str] = field(default_factory=list)
    links_gone: list[str] = field(default_factory=list)
    # What differs, but is not counted. One side is empty if the piece is only in the other version.
    doubt: list[Pair] = field(default_factory=list)   # between headline and end, but it looks like a label or a teaser
    around: list[Pair] = field(default_factory=list)  # menus, boxes, footers, text that is switched off
    kept: int = 0            # sentences that are the same
    moved: int = 0           # those of them that stand in another place
    new_share: float = 0.0   # words that were not there before, as a share of the text now
    gone_share: float = 0.0  # words that are no longer there, as a share of the text then

    @property
    def verdict(self) -> str:
        if not (self.new or self.gone or self.reworded):
            return PERHAPS if self.doubt else SAME
        return SMALL if max(self.new_share, self.gone_share) < SMALL_SHARE else CHANGED


def tokens(sentence: str) -> list[str]:
    return _TOKEN.findall(unicodedata.normalize("NFC", sentence).casefold().replace("−", "-"))


def _undated(sentence: str) -> tuple[str, ...]:
    """The sentence without its dates and years, so that "in 2025" and "in 2026" are the same. A full date in the middle
    of prose stays: "support ends on March 3, 2028" is a fact."""
    bare = _STAMP.sub(" ", _DATE.sub(" ", sentence))
    if not all(w[0].isupper() or w in _BYLINE_WORDS for w in re.findall(r"[^\W\d_]+", bare)):
        bare, end = "", 0
        for m in _DATE.finditer(sentence):
            before = sentence[end:m.start()]
            label = _LABEL.search(before)
            bare += before[:label.start()] if label else before if m["y4"] else before + m[0]
            bare += " "
            end = m.end()
        bare += sentence[end:]
    return tuple(tokens(_YEAR.sub(" ", bare)))


def compare(old: Text, new: Text) -> Difference:
    result = Difference()
    gone, added = _left_over(old.article, new.article)
    result.kept = len(new.article) - len(added)
    result.moved = _moved(old.article, new.article)
    result.dates_only, gone, added = _pair_dates(gone, added)
    pairs, gone, added = _pair_similar(gone, added)
    # Look for the words on the whole page before calling them new or gone: they may have stood in a box, or been cut up
    # differently because of a link in the middle. Count them, because a sentence that was deleted may still be part of
    # a longer one, and the same price may stand under another product.
    before, after = _whole_page(old), _whole_page(new)
    result.gone = [s for s in gone if _is_rarer(s, after, before)]
    result.new = [s for s in added if _is_rarer(s, before, after)]
    result.reworded = [p for p in pairs if _is_rarer(p.old, after, before) or _is_rarer(p.new, before, after)]
    result.reworded += _new_figures(old.article, new.article)

    words_in = sum(len(tokens(s)) for s in result.new)
    words_out = sum(len(tokens(s)) for s in result.gone)
    for pair in result.reworded:
        a, b = Counter(tokens(pair.old)), Counter(tokens(pair.new))
        words_in += (b - a).total()
        words_out += (a - b).total()
    result.new_share = words_in / max(1, sum(len(tokens(s)) for s in new.article))
    result.gone_share = words_out / max(1, sum(len(tokens(s)) for s in old.article))

    links_before, links_after = ({_address(link): link for link in links} for links in (old.links, new.links))
    result.links_new = [link for address, link in links_after.items() if address not in links_before]
    result.links_gone = [link for address, link in links_before.items() if address not in links_after]
    result.doubt = _aside(old.doubt, new.doubt, before, after)
    result.around = _aside(old.around, new.around, before, after)
    return result


def _moved(old: list[str], new: list[str]) -> int:
    """How many sentences would have to be picked up to get from one order to the other."""
    a, b = [_key(s) for s in old], [_key(s) for s in new]
    once = {k for k, n in Counter(a).items() if n == 1 and k} & {k for k, n in Counter(b).items() if n == 1}
    at = {k: i for i, k in enumerate(a)}
    places = [at[k] for k in b if k in once]
    rising: list[int] = []
    for place in places:
        i = bisect_left(rising, place)
        rising[i:i + 1] = [place]
    return len(places) - len(rising)


def _aside(old: list[str], new: list[str], before: str, after: str) -> list[Pair]:
    _, gone, added = _pair_dates(*_left_over(old, new))
    pairs, gone, added = _pair_similar(gone, added)
    return ([p for p in pairs if _is_rarer(p.old, after, before) or _is_rarer(p.new, before, after)]
            + [Pair("", s) for s in added if _is_rarer(s, before, after)]
            + [Pair(s, "") for s in gone if _is_rarer(s, after, before)])


def _new_figures(old: list[str], new: list[str]) -> list[Pair]:
    """Figures that stand in a piece of their own: a score of 9 that is now 4, or two plans that traded their prices.
    Alone they say nothing, so they are read together with the piece before them."""
    def by_label(pieces: list[str]) -> dict[str, tuple[str, str]]:
        found: dict[str, tuple[str, str]] = {}
        seen = Counter(map(_key, pieces))
        for label, figure in zip(pieces, pieces[1:], strict=False):
            if (re.search(r"\d", figure) and len(tokens(figure)) <= 6 and seen[_key(label)] == 1
                    and not _is_number(label)):
                found[_key(label)] = label, figure
        return found
    then, now = by_label(old), by_label(new)
    changed = [k for k in then if k in now and _undated(then[k][1]) != _undated(now[k][1])]
    alone = [k for k in changed if _is_number(then[k][1]) and _is_number(now[k][1])]
    # Under a new heading a price may be the first of another list. Only a clean exchange is an exchange.
    rest = [k for k in changed if k not in alone]
    if Counter(_key(then[k][1]) for k in rest) != Counter(_key(now[k][1]) for k in rest):
        rest = []
    return [Pair(" | ".join(then[k]), " | ".join(now[k])) for k in alone + rest]


def _is_number(piece: str) -> bool:
    return bool(re.fullmatch(r"\d{1,2}\.?", piece))


def _address(link: str) -> str:
    """The address without what only counts visitors. "watch?v=" and "?id=" say which page it is."""
    address, _, query = re.sub(r"^https?://(?:www\.)?", "", link).partition("#")[0].partition("?")
    kept = [p for p in query.split("&") if p and not re.match(r"utm_|[a-z]*clid=|ref=|source=|_ga|mc_", p, re.I)]
    return "?".join([address.rstrip("/"), *(["&".join(sorted(kept))] if kept else [])])


def _key(sentence: str) -> str:
    return " ".join(tokens(sentence))


def _run_together(text: str) -> str:
    return "".join(f"<{t}>" for t in tokens(text))


def _whole_page(page: Text) -> str:
    return _run_together(" ".join(page.lines or page.article + page.doubt + page.around))


def _is_rarer(sentence: str, here: str, there: str) -> bool:
    bare = _run_together(sentence)
    return here.count(bare) < there.count(bare)


def _left_over(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    """What is in one list and not in the other, wherever it stands. A moved paragraph is not a change of text."""
    def rest(items: list[str], others: list[str]) -> list[str]:
        there = Counter(map(_key, others))
        out = []
        for item in items:
            k = _key(item)
            if there[k] > 0:
                there[k] -= 1
            elif k and not _is_number(item):
                out.append(item)
        return out
    return rest(old, new), rest(new, old)


def _pair_dates(gone: list[str], added: list[str]) -> tuple[list[Pair], list[str], list[str]]:
    waiting = defaultdict(list)
    for i, sentence in enumerate(gone):
        waiting[_undated(sentence)].append(i)
    pairs, gone_left, added_left = [], set(range(len(gone))), []
    for sentence in added:
        bare = _undated(sentence)
        if waiting[bare]:
            i = waiting[bare].pop(0)
            gone_left.remove(i)
            pairs.append(Pair(gone[i], sentence))
        elif bare:
            added_left.append(sentence)
        else:  # a line that is nothing but a date and has no partner
            pairs.append(Pair("", sentence))
    lone = set(waiting[()])
    pairs += [Pair(gone[i], "") for i in sorted(lone)]
    return pairs, [gone[i] for i in sorted(gone_left - lone)], added_left


def _pair_similar(gone: list[str], added: list[str]) -> tuple[list[Pair], list[str], list[str]]:
    if len(gone) * len(added) > 4_000_000:
        return [], gone, added
    old, new = [tokens(s) for s in gone], [tokens(s) for s in added]
    where = defaultdict(list)
    for i, a in enumerate(old):
        for token in set(a):
            where[token].append(i)
    scored = []
    for j, b in enumerate(new):
        # Comparing every pair takes minutes on a long table. Only the few with the most words in
        # common get a close look.
        shared = Counter(i for token in set(b) for i in where[token])
        close = [i for i, n in shared.items() if n >= 0.5 * _REWORDED * min(len(set(old[i])), len(set(b)))]
        close = sorted(close, key=lambda i: (-shared[i] / (len(old[i]) + len(b)), abs(i - j)))[:12]
        matcher = SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(b)
        for i in close:
            matcher.set_seq1(old[i])
            if matcher.real_quick_ratio() >= _REWORDED and matcher.quick_ratio() >= _REWORDED:
                score = matcher.ratio()
                if score >= _REWORDED:
                    scored.append((score, -abs(i - j), i, j))
    pairs: dict[int, int] = {}
    taken: set[int] = set()
    for _, _, i, j in sorted(scored, reverse=True):
        if j not in pairs and i not in taken:
            pairs[j] = i
            taken.add(i)
    return ([Pair(gone[i], added[j]) for j, i in sorted(pairs.items())],
            [g for i, g in enumerate(gone) if i not in taken],
            [a for j, a in enumerate(added) if j not in pairs])
