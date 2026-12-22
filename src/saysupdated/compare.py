"""Compare two readings of a page, sentence by sentence."""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from difflib import SequenceMatcher

from .dates import _DATE
from .dates import _MONTH as MONTH
from .text import UNSPACED, Text, sentences

SAME = "no text change found"
PERHAPS = "perhaps changed"
SMALL = "small edit"
CHANGED = "text changed"

# Below this share of new or removed words the edit is called small. The sentences are printed either way.
SMALL_SHARE = 0.05
# Two sentences with less in common than this are one removed and one new sentence, not a reworded one.
_REWORDED = 0.6

# Numbers keep their sign, point and unit: 3.5 is not 35, and 20% is not 20 euros. A hyphen inside "5-10" is no sign.
_NUMBER = (rf"(?:(?<![\w\u2013])|(?<=[{UNSPACED}]))(?<!\d )[-\u2013]?\d+(?:[.,:]\d+)*|(?<![\w.,])[.,]\d+|"
           r"\d+(?:[.,:]\d+)*")
# Accents and vowel signs that stand as characters of their own belong to the word: in Hindi they are the difference
# between a boy and a girl. Chinese, Japanese and Thai have no spaces, so there every character counts for itself.
_MARKS = "".join(c for c in map(chr, range(0x300, 0xFFFF)) if unicodedata.category(c) in ("Mn", "Mc")
                 and not 0xFE00 <= ord(c) <= 0xFE0F)
# Signs carry meaning (a tick, a currency, "<", "+"). Quotes, dashes, commas and the arrows on buttons do not.
_TOKEN = re.compile(rf"{_NUMBER}|[{UNSPACED}][{_MARKS}]*|(?:(?![{UNSPACED}])[^\W\d_][{_MARKS}]*)+|"
                    r"(?![|→➔➜⟶←•·▪§¶])[^\w\s!-/:;?\[\]\\_{}\u2010-\u2027\u2032-\u205e\u00a1\u00a8\u00ab\u00b4\u00b7\u00b8\u00bb"
                    r"\u00bf\u3001-\u3003\u3008-\u3011\uff01-\uff0f\u0964\u0965\ufe00-\ufe0f`]"
                    r"|[+#$%&=<>/@]|(?<=[\d\s])\*(?=[\d\s])|(?<!\w)!(?=[\w(])")
# Chinese and Japanese pages have digits and signs of double width.
_WIDE = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
# Capital letters say nothing, except in a unit: 5 mW is not 5 MW. A line under the letter keeps them apart.
_UNIT = re.compile(r"(?<=\d)\s?(?:[mMkKGT](?:Wh?|V|A|J|g|b|B|bps|Bps|b/s|B/s)|[mM])\b")
# A year close to today is most likely "the best lamps of 2025". 1998 is a fact, and so are $2000 and 2000 mg.
_YEARS = "|".join(str(date.today().year + i) for i in range(-12, 3))
_YEAR = re.compile(rf"(?<![\w$€£¥₹₺#])(?:{_YEARS})"
                   r"(?=年)|(?<=\b(?:in|by|of) )(?:" + _YEARS + r")\b(?!,\d)|(?<![\w$€£¥₹₺#])(?:" + _YEARS + r")"
                   r"(?![\w%€$£¥₹°]|[.,:]\d|\s+(?:[%€$£¥₹]|(?:[mk]?g|mcg|lbs?|oz|[mck]?m|ft|[mc]?l|k?cal|calories|k?wh?|volts?|"
                   r"v|rpm|euros?|dollars?|pounds?|eur|usd|gbp|people|users|customers|words|hours|times|points|pieces|units)\b))",
                   re.I)
_STAMP = re.compile(r"\b(?:last\s+)?(?:updated|published|posted|reviewed|modified)\b(?:\s+(?:on|at))?"
                    r"|\b\d+\s*[- ]?min(?:ute)?s?\s+(?:read|reading)\b|\breading\s+time\b\W*\d+\s*min\w*"
                    r"|\b\d+\s+(?:day|week|month)s?\s+ago\b", re.I)
# "This guide was updated on May 3, 2026 by our team": the date and its label go, the rest stays.
_LABEL = re.compile(r"\b(?:last\s+)?(?:updated?|published|posted|reviewed|modified|edited|revised)\b[\s:,]*"
                    r"(?:(?:on|at|in)\s+)?$", re.I)
# A line with a date and no other word in lower case is a byline: "Ada Kane, 3 May 2026, 7 min read".
_WHEN = re.compile(rf"\b\d{{1,2}}[:.]\d\d(?::\d\d)?\s*(?:[ap]\.?m\.?|uhr|h)?"
                   r"(?:\s*(?:GMT|UTC|[ECMP][SD]?T|CES?T))?(?!\w)|"
                   rf"\b\d{{1,2}}/\d{{1,2}}/\d\d\b|\b(?:{MONTH})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!\s*[%€$£])|"
                   rf"\b\d{{1,2}}\.?\s+(?:{MONTH})\b|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b,?|"
                   r"\b(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)\b,?", re.I)
# "This article was updated on October 27, 2022", "This post was first published in May 2021 and updated for accuracy."
_ABOUT_THE_DATE = set(
    "this the article page post guide story blog piece content was is has been were it originally first most recently "
    "updated published posted modified revised since then for accuracy freshness clarity relevance comprehensiveness "
    "completeness with new information".split())
_BYLINE_WORDS = set(
    "by on at in and of the last ago am um von vom le par el por il di de em op door г года в от aktualisiert zuletzt "
    "mis mise à jour publié actualizado publicado aggiornato pubblicato atualizado bijgewerkt обновлено "
    "опубликовано 更新 发布 於 于"
    .split())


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
    marks: list[Pair] = field(default_factory=list)   # the same words with other punctuation or capital letters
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
    text = unicodedata.normalize("NFC", sentence)
    text = _UNIT.sub(lambda m: re.sub("[A-Z]", lambda c: c[0] + "\u0332", m[0]), text)
    text = text.lower().replace("−", "-").translate(_WIDE)
    if "|" not in text:
        return [t.replace("\u2013", "-") for t in _TOKEN.findall(text)]
    # In a table an empty cell counts, and so does one that holds nothing but a dash or a dot.
    cells = [_TOKEN.findall(cell) or [cell.strip() or "∅"] for cell in text.split("|")]
    return [t.replace("\u2013", "-") for cell in cells for t in cell]


def _is_byline(rest: str, sentence: str) -> bool:
    words = re.findall(r"[^\W\d_]+", rest)
    if "|" in sentence and not re.search(r"\b(?:by|updated|published|posted|reviewed|modified|read)\b", sentence, re.I):
        return not words  # a row of a table: "Arlo OS | March 3, 2027"
    return all(w[0].isupper() or w in _BYLINE_WORDS for w in words)


def _undated(sentence: str) -> tuple[str, ...]:
    """The sentence without its dates and years, so that "in 2025" and "in 2026" are the same. A full date in the middle
    of prose stays: "support ends on March 3, 2028" is a fact."""
    if _DATE.search(sentence) and _STAMP.search(sentence):
        words = re.findall(r"[^\W\d_]+", _DATE.sub(" ", sentence).lower())
        if _ABOUT_THE_DATE | _BYLINE_WORDS >= set(words):
            return ()  # a sentence that says when the page was updated, and nothing else
    bare = _STAMP.sub(" ", _DATE.sub(" ", sentence))
    if bare != sentence or len(sentence) < 80:
        bare = _WHEN.sub(" ", bare)
    if bare == sentence or not _is_byline(bare, sentence):
        bare, end = "", 0
        for m in _DATE.finditer(sentence):
            before = sentence[end:m.start()]
            label = _LABEL.search(before)
            # Joined up, so that the year in "March 3, 2027" is not taken for one that only moves on.
            bare += before[:label.start()] if label else before if m["y4"] else before + re.sub(r"\W+", "_", m[0])
            bare += " "
            end = m.end()
        bare += sentence[end:]
    return tuple(tokens(_YEAR.sub(" ", bare)))


def compare(old: Text, new: Text, year: int | None = None) -> Difference:
    """`year` is the one the newer version is from. It decides if "2025" that is now "2026" only moved on."""
    result = Difference()
    old, new = _read_once(old), _read_once(new)
    result.marks = _other_marks(old.article, new.article)
    gone, added = _left_over(old.article, new.article)
    result.kept = len(new.article) - len(added)
    result.moved = _moved(old.article, new.article)
    result.dates_only, gone, added = _pair_dates(gone, added, year or date.today().year)
    pairs, gone, added = _pair_similar(gone, added)
    # Look for the words on the whole page before calling them new or gone: they may have stood in a box, or been cut up
    # differently because of a link in the middle. Count them, because a sentence that was deleted may still be part of
    # a longer one, and the same price may stand under another product.
    before, after = _whole_page(old), _whole_page(new)
    result.gone = [s for s in gone if _is_rarer(s, after, before) and not _has_copy(s, new)]
    result.new = [s for s in added if _is_rarer(s, before, after) and not _has_copy(s, old)]
    result.reworded = [p for p in pairs if _is_rarer(p.old, after, before) or _is_rarer(p.new, before, after)]
    if old.title in result.gone and new.title in result.new:  # a new headline replaces the old one, however different
        result.reworded.insert(0, Pair(old.title, new.title))
        result.gone.remove(old.title)
        result.new.remove(new.title)
    known = {(p.old, p.new) for p in result.reworded}
    for label, was, now in _in_place(old, new):
        if (was, now) not in known:
            short = max(map(len, map(tokens, (label, was, now)))) < 8 and "|" not in was + now
            result.reworded.append(Pair(f"{label} | {was}", f"{label} | {now}") if short else Pair(was, now))
            result.gone = [s for s in result.gone if s != was]
            result.new = [s for s in result.new if s != now]

    result.doubt = _aside(old.doubt, new.doubt, before, after)
    result.around = _aside(old.around, new.around, before, after)
    # Still in the page, but only where nobody sees it without a click.
    unseen = _run_together(" ".join(new.hidden))
    kept = {_key(s) for s in new.article}
    gone_from_sight = [s for s in old.article if len(tokens(s)) >= 6 and _key(s) not in kept
                       and _run_together(s) in unseen and _run_together(s) not in after]
    result.gone = [s for s in result.gone if s not in gone_from_sight]
    result.doubt += [Pair(s, "") for s in gone_from_sight]
    _set_the_edges_aside(old, new, result)

    words_in = sum(len(tokens(s)) for s in result.new)
    words_out = sum(len(tokens(s)) for s in result.gone)
    for pair in result.reworded:
        a, b = Counter(tokens(pair.old)), Counter(tokens(pair.new))
        words_in += (b - a).total()
        words_out += (a - b).total()
    result.new_share = words_in / max(1, sum(len(tokens(s)) for s in new.article))
    result.gone_share = words_out / max(1, sum(len(tokens(s)) for s in old.article))

    result.links_new = _links_only_in(new.links, old.links)
    result.links_gone = _links_only_in(old.links, new.links)
    return result


# So many words under headings of their own after the last common sentence are a new part of the article, not a box.
_NEW_PART = 120


def _set_the_edges_aside(old: Text, new: Text, result: Difference) -> None:
    """Most of what is no article stands before the first or after the last sentence that both versions share: the box
    about the author, the teasers, the form. An edit nearly always has shared sentences on both sides of it. So what is
    left over at the edges is no proof of a change. Writing goes to the doubtful pieces there, labels to the rest."""
    def is_writing(piece: str, page: Text) -> bool:
        return len(tokens(piece)) >= 8 and not page.spots[piece].linked

    both = set(map(_key, old.article)) & set(map(_key, new.article))
    both -= _about_the_writer(old) | _about_the_writer(new)
    for page, left in ((old, result.gone), (new, result.new)):
        ends = _about_the_writer(page)
        paired = [s for p in result.reworded if _key(s := p.old if page is old else p.new) not in ends]
        anchors = [page.spots[s].at for s in [*(s for s in page.article if _key(s) in both), *paired]
                   if s in page.spots and is_writing(s, page)]
        if len(anchors) < 3:
            continue
        # The headline alone is no beginning: between it and the text stand the date, the writer and the reading time.
        title = {page.spots[s].at for s in sentences(page.title) if s in page.spots}
        first, last = min((a for a in anchors if a not in title), default=min(anchors)), max(anchors)
        after = [s for s in left if page.spots[s].at > last]
        words, counts = 0, True
        for piece in after:
            spot = page.spots[piece]
            counts = not spot.linked if spot.heading else counts
            words += len(tokens(piece)) if counts and is_writing(piece, page) else 0
        aside = [s for s in left if page.spots[s].at < first and not is_writing(s, page) and s != page.title]
        aside += after if words < _NEW_PART else []
        for pair in [p for p in result.reworded if _key(p.old if page is old else p.new) in ends]:
            result.reworded.remove(pair)
            result.doubt.append(pair)

        # "Not for children." right under the headline is short, but it is a sentence.
        opening = {s for s, spot in page.spots.items() if title and max(title) < spot.at < first
                   and re.search(r"[.!?]$", s)}
        for piece in aside:
            left.remove(piece)
            pair = Pair(piece, "") if page is old else Pair("", piece)
            (result.doubt if is_writing(piece, page) or piece in opening else result.around).append(pair)
        edge = [p for p in result.doubt if (s := p.old if page is old else p.new) in page.spots and s not in aside
                and not first < page.spots[s].at < last and not is_writing(s, page) and s not in opening
                and not (p.old and p.new)]
        for pair in edge:
            result.doubt.remove(pair)
            result.around.append(pair)


def _read_once(page: Text) -> Text:
    """Some pages hold the whole article twice, for a phone and for a desk. If the other version holds it once, every
    short heading would look removed."""
    counts = Counter(map(_key, page.article))
    long = [n for k, n in counts.items() if k.count(" ") >= 7]
    if len(long) < 5 or sum(n % 2 == 0 for n in long) < 0.9 * len(long):
        return page
    left = {k: (n + 1) // 2 for k, n in counts.items()}
    article = []
    for piece in page.article:
        k = _key(piece)
        if left[k]:
            left[k] -= 1
            article.append(piece)
    return replace(page, article=article)


def _about_the_writer(page: Text) -> set[str]:
    """What stands from the box about the writer on, if there is one: the name again, in the last third."""
    from_here = len(page.article) * 2 // 3
    for i, piece in enumerate(page.article[from_here:], from_here):
        if any(piece.startswith(name) for name in page.people):
            return set(map(_key, page.article[i:]))
    return set()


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


def _moves_on(then: str, now: str, year: int) -> bool:
    """"The best lamps of 2025" becomes 2026 by itself. "Founded in 2015" does not become 2019, and support that ends in
    2028 and not in 2026 is news."""
    if not year or _is_byline(_WHEN.sub(" ", _STAMP.sub(" ", _DATE.sub(" ", now))), now):
        return True
    a, b = (re.findall(r"(?<!\w)(?:19|20)\d\d(?!\w)", s) for s in (then, now))
    moved = [(int(x), int(y)) for x, y in zip(a, b, strict=False) if x != y]
    return len(a) == len(b) and (not moved or len({y - x for x, y in moved}) == 1 and moved[0][0] < moved[0][1]
                                 and max(y for _, y in moved) in (year, year + 1))


def _other_marks(old: list[str], new: list[str]) -> list[Pair]:
    def plain(sentence: str) -> str:
        text = sentence.translate({ord(c): "'" for c in "’‘`´"} | {ord(c): '"' for c in "“”„«»"} | {0x2026: "..."})
        return re.sub(r"\s*[-\u2010-\u2015]\s*", "-", text)
    then = defaultdict(list)
    for sentence in old:
        then[_key(sentence)].append(sentence)
    out = []
    for sentence in new:
        same = then.get(_key(sentence))
        if same and _key(sentence) and plain(sentence) not in map(plain, same):
            out.append(Pair(same[0], sentence))
    return out


def _aside(old: list[str], new: list[str], before: str, after: str) -> list[Pair]:
    _, gone, added = _pair_dates(*_left_over(old, new))
    pairs, gone, added = _pair_similar(gone, added)
    return ([p for p in pairs if _is_rarer(p.old, after, before) or _is_rarer(p.new, before, after)]
            + [Pair("", s) for s in added if _is_rarer(s, before, after)]
            + [Pair(s, "") for s in gone if _is_rarer(s, after, before)])


def _in_place(old: Text, new: Text) -> list[tuple[str, str, str]]:
    """Edits between two neighbours that stayed the same: a score of 9 that is now 4, a "Yes" that is now "No", two
    plans that traded their prices. The words alone may stand all over the page, but not between these neighbours."""
    def numbered(pieces: list[str]) -> list[tuple[str, int]]:
        seen: Counter[str] = Counter()
        out = []
        for key in map(_key, pieces):
            seen[key] += 1
            out.append((key, seen[key]))
        return out
    a, b = old.article, new.article
    ids_a, ids_b = numbered(a), numbered(b)
    total_a, total_b = Counter(k for k, _ in ids_a), Counter(k for k, _ in ids_b)
    at = {k: i for i, k in enumerate(ids_b)}
    found = []
    all_a, all_b = set(total_a), set(total_b)
    for i in range(1, len(a)):
        label = ids_a[i - 1]
        j = at.get(label, len(b)) + 1
        if j >= len(b) or total_a[label[0]] != total_b[label[0]] or ids_a[i][0] == ids_b[j][0]:
            continue
        if total_a[label[0]] > 1 and not (_is_number(a[i]) and _is_number(b[j])):
            continue
        after_a, after_b = (k[n + 1][0] if n + 1 < len(k) else "" for k, n in ((ids_a, i), (ids_b, j)))
        asked = a[i - 1].rstrip().endswith(("?", ":")) or a[i - 1] in old.spots and old.spots[a[i - 1]].heading
        only_there = ids_a[i][0] not in all_b and ids_b[j][0] not in all_a and i > 1
        if after_a != after_b and not (asked and only_there) or _is_step(a, i) and _is_step(b, j):
            continue
        if _is_number(a[i - 1]) and not only_there:
            continue  # the number of a step is no neighbour: the text next to it moves on when a step is added
        if _undated(a[i]) == _undated(b[j]) or not _undated(a[i]) or not _undated(b[j]):
            continue
        if b[j].count(" ") >= 2 and i + 1 < len(a) and ids_a[i + 1][0] == ids_b[j][0] or (
                a[i].count(" ") >= 2 and j + 1 < len(b) and ids_b[j + 1][0] == ids_a[i][0]):
            continue  # a line was put in or taken out, and the next one is the old neighbour
        if any(s in page.spots and page.spots[s].linked for s, page in ((a[i], old), (b[j], new))):
            continue
        found.append((a[i - 1], a[i], b[j]))
    return found


def _is_step(pieces: list[str], i: int) -> bool:
    """The 3 in front of the third step moves when a step is added."""
    others = [p for p in pieces[max(0, i - 12):i + 13] if _is_number(p)]
    return _is_number(pieces[i]) and len(others) > 2 and all(
        int(y.rstrip(".")) - int(x.rstrip(".")) == 1 for x, y in zip(others, others[1:], strict=False))


def _is_number(piece: str) -> bool:
    return bool(re.fullmatch(r"\d{1,2}\.?", piece))


def _links_only_in(links: list[str], others: list[str]) -> list[str]:
    known = set(map(_address, others))
    here = {_address(link): link for link in links if not link.startswith("/")}
    # The same link may be written as example.com/a in one version and as /a in the other.
    return [link for address, link in here.items()
            if address not in known and f"/{address.partition('/')[2]}" not in known]


def _address(link: str) -> str:
    """The address without what only counts visitors. "watch?v=" and "?id=" say which page it is."""
    address, _, query = re.sub(r"^(?:https?:)?//(?:www\.)?", "", link).partition("#")[0].partition("?")
    kept = [p for p in query.split("&") if p and not re.match(r"utm_|[a-z]*clid=|ref=|source=|_ga|mc_", p, re.I)]
    return "?".join([address.rstrip("/"), *(["&".join(sorted(kept))] if kept else [])])


def _key(sentence: str) -> str:
    return " ".join(tokens(sentence))


def _run_together(text: str) -> str:
    return "".join(f"<{t}>" for t in tokens(text))


def _whole_page(page: Text) -> str:
    return _run_together(" ".join(page.lines or page.article + page.doubt + page.around))


def _has_copy(sentence: str, page: Text) -> bool:
    """A long sentence that the other version has as well, as a piece of its own. Many pages hold the same text twice,
    for a phone and for a desk, or once in the open and once in a box that unfolds."""
    return len(tokens(sentence)) >= 6 and _key(sentence) in {_key(s) for s in page.article + page.doubt + page.around}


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


def _pair_dates(gone: list[str], added: list[str], year: int = 0) -> tuple[list[Pair], list[str], list[str]]:
    waiting = defaultdict(list)
    for i, sentence in enumerate(gone):
        waiting[_undated(sentence)].append(i)
    pairs, gone_left, added_left = [], set(range(len(gone))), []
    for sentence in added:
        bare = _undated(sentence)
        i = next((i for i in waiting[bare] if _moves_on(gone[i], sentence, year)), None)
        if i is not None:
            waiting[bare].remove(i)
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
