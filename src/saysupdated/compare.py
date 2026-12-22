"""Compare two readings of a page, sentence by sentence."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .dates import _DATE
from .text import Text

SAME = "no text change found"
SMALL = "small edit"
CHANGED = "text changed"

# Below this share of new or removed words the edit is called small. The sentences are printed either way.
SMALL_SHARE = 0.05
# Two sentences with less in common than this are one removed and one new sentence, not a reworded one.
_REWORDED = 0.6

# Numbers keep their sign, point and unit: 3.5 is not 35, and 20% is not 20 euros.
_TOKEN = re.compile(r"[-−]?\d+(?:[.,:]\d+)*|[^\W\d_]+|[%€$£¥°]")
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_STAMP = re.compile(r"\b(?:last\s+)?(?:updated|published|posted|reviewed|modified)\b(?:\s+(?:on|at))?"
                    r"|\b\d+\s*[- ]?min(?:ute)?s?\s+(?:read|reading)\b|\b\d+\s+(?:day|week|month|year)s?\s+ago\b", re.I)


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
    around: int = 0          # pieces that differ outside the article
    kept: int = 0            # sentences that are the same
    new_share: float = 0.0   # words that were not there before, as a share of the text now
    gone_share: float = 0.0  # words that are no longer there, as a share of the text then

    @property
    def verdict(self) -> str:
        if not (self.new or self.gone or self.reworded):
            return SAME
        return SMALL if max(self.new_share, self.gone_share) < SMALL_SHARE else CHANGED


def tokens(sentence: str) -> list[str]:
    return _TOKEN.findall(sentence.casefold().replace("−", "-"))


def _undated(sentence: str) -> tuple[str, ...]:
    """The sentence without its dates and years, so that "in 2025" and "in 2026" are the same."""
    bare = _STAMP.sub(" ", _DATE.sub(" ", sentence))
    return tuple(tokens(_YEAR.sub(" ", bare)))


def compare(old: Text, new: Text) -> Difference:
    result = Difference()
    gone, added = _left_over(old.article, new.article)
    result.kept = len(new.article) - len(added)
    result.dates_only, gone, added = _pair_dates(gone, added)
    pairs, gone, added = _pair_similar(gone, added)
    # Look for the words on the whole page before calling them new or gone: they may have stood in a box, or been cut up
    # differently because of a link in the middle. Count them, because a sentence that was deleted may still be part of
    # a longer one, and the same price may stand under another product.
    before, after = _letters(old), _letters(new)
    result.gone = [s for s in gone if _is_rarer(s, after, before)]
    result.new = [s for s in added if _is_rarer(s, before, after)]
    result.reworded = [p for p in pairs if _is_rarer(p.old, after, before) or _is_rarer(p.new, before, after)]

    words_in = sum(len(tokens(s)) for s in result.new)
    words_out = sum(len(tokens(s)) for s in result.gone)
    for pair in result.reworded:
        a, b = Counter(tokens(pair.old)), Counter(tokens(pair.new))
        words_in += (b - a).total()
        words_out += (a - b).total()
    result.new_share = words_in / max(1, sum(len(tokens(s)) for s in new.article))
    result.gone_share = words_out / max(1, sum(len(tokens(s)) for s in old.article))

    before, after = ({_address(link): link for link in links} for links in (old.links, new.links))
    result.links_new = [link for address, link in after.items() if address not in before]
    result.links_gone = [link for address, link in before.items() if address not in after]
    out, into = _left_over(old.around, new.around)
    _, out, into = _pair_dates(out, into)
    result.around = max(len(out), len(into))
    return result


def _address(link: str) -> str:
    return re.sub(r"[?#].*$", "", re.sub(r"^https?://(?:www\.)?", "", link)).rstrip("/")


def _key(sentence: str) -> str:
    return " ".join(tokens(sentence))


def _run_together(text: str) -> str:
    return "".join(tokens(text))


def _letters(page: Text) -> str:
    return _run_together(" ".join(page.lines or page.article + page.around))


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
            elif k:
                out.append(item)
        return out
    return rest(old, new), rest(new, old)


def _pair_dates(gone: list[str], added: list[str]) -> tuple[list[Pair], list[str], list[str]]:
    pairs, gone_left, waiting = [], list(gone), []
    for sentence in added:
        bare = _undated(sentence)
        match = next((g for g in gone_left if _undated(g) == bare), None)
        if match is not None:
            gone_left.remove(match)
            pairs.append(Pair(match, sentence))
        elif bare:
            waiting.append(sentence)
        # A line that is nothing but a date, with no partner, says nothing about the text.
    return pairs, [g for g in gone_left if _undated(g)], waiting


def _pair_similar(gone: list[str], added: list[str]) -> tuple[list[Pair], list[str], list[str]]:
    old, new = [tokens(s) for s in gone], [tokens(s) for s in added]
    scored = []
    for j, b in enumerate(new):
        matcher = SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(b)
        for i, a in enumerate(old):
            matcher.set_seq1(a)
            if matcher.real_quick_ratio() >= _REWORDED and matcher.quick_ratio() >= _REWORDED:
                score = matcher.ratio()
                if score >= _REWORDED:
                    scored.append((score, -abs(i - j), i, j))
    pairs: dict[int, int] = {}
    for _, _, i, j in sorted(scored, reverse=True):
        if j not in pairs and i not in pairs.values():
            pairs[j] = i
    return ([Pair(gone[i], added[j]) for j, i in sorted(pairs.items())],
            [g for i, g in enumerate(gone) if i not in pairs.values()],
            [a for j, a in enumerate(added) if j not in pairs])
