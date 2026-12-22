"""Read a page the way a visitor does: the article in sentences and table rows, and apart from it what is around it."""
from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field

from selectolax.lexbor import LexborHTMLParser, LexborNode

from .dates import _MONTH

_UNSEEN = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "select", "textarea", "dialog",
           "annotation", "annotation-xml", "audio", "video", "canvas"}
# Everything else, custom elements included, stands in the line, as it does in a browser without a stylesheet.
_BLOCK = {"address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dir", "div", "dl",
          "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
          "hgroup", "hr", "legend", "li", "main", "menu", "nav", "ol", "optgroup", "option", "p", "pre", "search",
          "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|em|rem|%)?\s*(?:;|$)",
                           re.I)
_AROUND_ROLE = {"navigation", "contentinfo", "banner", "search", "complementary"}
_HIDDEN_CLASS = {"hide", "hidden", "is-hidden", "d-none", "sr-only", "visually-hidden", "screen-reader-text"}
# "hidden lg:block" and "d-none d-md-block" are hidden on a phone and shown on a desk.
_SHOWN_ON_WIDE = re.compile(r"(?:^|\s)(?:\w+:(?!hidden)[\w-]+|d-(?:sm|md|lg|xl|xxl)-(?!none)\w+)")
# Whole words in class names and ids only: "related-posts" is a box around the article, "correlated" is not.
_BOX = re.compile(r"(?:^|[\s_-])(?:related|recommended|newsletter|subscribe|signup|sign-up|sidebar|breadcrumbs?|share|"
                  r"sharing|comments?|respond|cookies?|consent|advert|ads?|promo|author-bio|author-box|about-author|"
                  r"read-next|read-more|more-from|popular|trending|toc|table-of-contents|pagination)"
                  r"(?=$|[\s_-])", re.I)
# Scripts that are written without spaces: Thai, Lao, Burmese, Khmer, Japanese, Chinese.
UNSPACED = "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_BYLINE = re.compile(r"(?:(?:written|posted|edited|(?:medically |fact[- ]|expert )?(?:reviewed|checked))\s*by|by|"
                     r"author)\b:?\s*(?-i:[A-Z])[^.!?]{0,120}$", re.I)
_READ_TIME = re.compile(r"\b\d+\s*[- ]?min(?:ute)?s?\.?\s+(?:read|reading)\b|\bread(?:ing)?\s+time\b", re.I)
# The line at the foot of a page. What follows it is legal text and never the article.
_COPYRIGHT = re.compile(r"(?:copyright\s*)?(?:©|\(c\))\s*(?:copyright\s*)?.{0,60}?"
                        r"(?:\b(?:19|20)\d\d\b|all rights reserved)|copyright\s+(?:19|20)\d\d\b", re.I)
_BUTTON = re.compile(r"(?:^|[\s_-])(?:btn|button|cta)(?=$|[\s_-])", re.I)
_PRICE = re.compile(r"[$€£¥₹]\s?\d|\d\s?[$€£¥₹]|\d\s(?:euros?|dollars?|pounds?|EUR|USD|GBP)\b")
# These belong to an article even when they stand after its end.
_PART = re.compile(r"(?:^|[\s_-])(?:footnotes?|endnotes?|references|sources|citations|corrections?|errata|faqs?|"
                   r"disclaimer|methodology)(?=$|[\s_-])", re.I)
_SENTENCE_END = re.compile(r"(?<=[。！？।])\s*(?=\S)|(?:(?<=[.!?])|(?<=[.!?][\"'”’)\]]))\s+(?=[\"'“‘(\[]?[A-Z0-9À-Þ])")
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Z]|Dr|Mr|Mrs|Ms|Prof|St|vs|etc|e\.g|i\.e|approx|No|Fig|Inc|Ltd|Co|U\.S)"
                           r"|^\d{1,2})\.$")
# Invisible characters, and control characters that would reach the reader's terminal.
_DAY = re.compile(r"(?:^|\s)\d{1,2}\.$")  # "am 3. März"
_MONTH_NAME = re.compile(rf"(?:{_MONTH})\b", re.I)
_INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff"
                        "\x00-\x08\x0b\x0e-\x1f\x7f-\x84\x86-\x9f]")


@dataclass(frozen=True)
class Spot:
    """Where a piece stands, for telling the end of an article from what follows it."""
    at: int
    heading: bool
    linked: bool


@dataclass
class Text:
    title: str = ""
    article: list[str] = field(default_factory=list)  # sentences, headings and table rows, in reading order
    doubt: list[str] = field(default_factory=list)    # in the middle of it, but it looks like a label or a teaser
    around: list[str] = field(default_factory=list)   # menus, boxes, footers
    links: list[str] = field(default_factory=list)    # where the links in the article go
    people: set[str] = field(default_factory=set)      # who wrote or checked it, by the page's own data
    lines: list[str] = field(default_factory=list)    # every visible block of the page as it stands
    hidden: list[str] = field(default_factory=list)   # what is switched off
    spots: dict[str, Spot] = field(default_factory=dict)  # of the pieces in `article` and `doubt`
    first: list[str] = field(default_factory=list)    # the lines that are visible and not in a menu or box

    @property
    def words(self) -> int:
        return sum(map(count_words, self.article))


def count_words(text: str) -> int:
    """Two characters of Chinese or Thai carry about as much as a word."""
    return len(re.sub(f"[{UNSPACED}]", " ", text).split()) + (len(re.findall(f"[{UNSPACED}]", text)) + 1) // 2


def parse_html(html: str) -> LexborHTMLParser:
    """An HTML5 parser, because older ones repair broken markup differently from browsers: one unclosed button in a menu
    is enough for them to file the whole article under the menu."""
    return LexborHTMLParser(html)


def read(tree: LexborHTMLParser) -> Text:
    if tree.body is None:
        return Text()
    result = Text(title=_title(tree))
    # Some sites keep whole other articles in the page, switched off. Set them aside before anything is measured.
    # An answer that opens on a click is switched off as well, so what it holds is not thrown away.
    result.people = _people(tree)
    switched_off: list[tuple[set[int], bool, str]] = []
    for el in tree.body.css("[hidden], [style], [class]"):
        if _is_hidden(el):
            text = _tidy(" ".join(_seen_text(el)))
            if text:
                links = sum(len(_tidy(a.text())) for a in el.css("a, button"))
                boxed = bool(_BOX.search(_names(el)) or el.css_first("form") or links > 0.6 * len(text))
                switched_off.append(({a.mem_id for a in _parents(el)}, boxed, text))
            el.decompose()
    article = _find_article(tree.body)
    names = {el.mem_id for el in tree.body.css("[class], [id]") if _BOX.search(_names(el))}
    for parents, boxed, text in switched_off:
        result.hidden.append(text)
        belongs = article.mem_id in parents and not boxed and names.isdisjoint(parents)
        (result.doubt if belongs else result.around).extend(sentences(text))
    blocks = _blocks(tree.body, article)
    foot = _foot(blocks)
    for at, block in enumerate(blocks):
        result.lines.append(block.text)
        if not block.around:
            result.first.append(block.text)
        pieces = [block.text] if block.row else sentences(block.text)
        spot = Spot(at, block.tag in _HEADINGS, _is_link_list(block))
        for piece in pieces:
            result.spots.setdefault(piece, spot)
        if at >= foot or block.around or not (block.inside or block.part) or _is_byline(block, result.people):
            result.around.append(block.text)
        elif block.boxed:
            result.doubt += pieces
        elif not block.inside or _is_link_list(block) or _is_label(block):
            result.doubt.append(block.text)
        else:
            result.article += pieces
            result.links += block.links
    return result


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", _INVISIBLE.sub("", text)).strip()


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    for part in _SENTENCE_END.split(text):
        if parts and (_ABBREVIATION.search(parts[-1][-12:]) or _DAY.search(parts[-1][-5:]) and _MONTH_NAME.match(part)):
            parts[-1] += " " + part
        else:
            parts.append(part)
    return [p.strip() for p in parts if p.strip()]


def _foot(blocks: list[_Block]) -> int:
    """Where the foot of the page begins: at the last copyright line, if hardly any writing comes after it."""
    for at in range(len(blocks) - 1, -1, -1):
        if _COPYRIGHT.match(blocks[at].text) and len(blocks[at].text) < 600:
            after = sum(len(b.text) for b in blocks[at + 1:] if b.tag == "p" and len(b.text) > 80)
            return at if after < 600 else len(blocks)
    return len(blocks)


def _is_byline(block: _Block, people: set[str]) -> bool:
    if len(block.text.split()) > 16 or block.tag in ("h1", "h2"):
        return False
    return bool(_BYLINE.match(block.text) or _READ_TIME.search(block.text)) or any(
        name in block.text for name in people) and not re.search(r"[.!?]$", block.text)


def _people(tree: LexborHTMLParser) -> set[str]:
    """The names of the writers and reviewers. The line with the name is a byline, and the box that starts with it comes
    after the article."""
    found = {el.attributes.get("content") or "" for el in tree.css("meta[name='author' i]")}
    found |= {el.text() for el in tree.css("[rel~='author'], [itemprop='author'] [itemprop='name']")}
    for script in tree.css("script[type*='ld+json' i]"):
        for key in ("author", "editor", "reviewedBy"):
            found |= set(re.findall(rf'"{key}"\s*:\s*\[?\s*\{{[^{{}}]*?"name"\s*:\s*"([^"]+)"', script.text()))
    return {name for name in map(_tidy, found) if re.fullmatch(r"[^\W\d_][\w'’.-]*(?: [\w'’.-]+){1,3}", name)}


def _seen_text(el: LexborNode) -> Iterator[str]:
    for child in el.iter(include_text=True):
        if child.tag == "-text":
            yield child.text_content or ""
        elif not child.tag.startswith("-") and child.tag not in _UNSEEN:
            yield from _seen_text(child)


def _is_label(block: _Block) -> bool:
    """"Sign in", "or", "Share": a word or two in a bare div is furniture. With a number it may be a price."""
    return block.tag in ("div", "section", "article") and count_words(block.text) <= 4 and not re.search(
        r"[\d.!?]", block.text)


@dataclass
class _Block:
    text: str
    inside: bool  # between the headline and the end of the element that holds the text
    around: bool  # a menu, a box, a footer
    part: bool    # notes, sources, corrections
    boxed: bool   # a card, or a few words with a button
    row: bool
    tag: str
    linked: int
    links: list[str]


def _is_link_list(block: _Block) -> bool:
    """A teaser or a menu entry is all link and does not end like a sentence. A main heading is never one."""
    if block.tag in ("h1", "h2") or block.row or re.search(r"[.!?:]$", block.text):
        return False
    return block.linked >= 0.8 * len(block.text)


def _blocks(body: LexborNode, article: LexborNode) -> list[_Block]:
    out: list[_Block] = []
    buffer: list[str] = []
    links: list[str] = []
    linked = 0
    # The headline often stands above the element that holds the text, with the opening lines next to it.
    headline = next((h for h in body.css("h1") if h.text().strip()), None)
    # What stands above it inside that element is a banner, unless it is a lot of writing.
    starts = {article.mem_id}
    if headline:
        if _comes_before(headline, article, body):
            starts.add(headline.mem_id)
        elif article.mem_id in {a.mem_id for a in _parents(headline)} and _prose_before(headline, article) < 600:
            starts = {headline.mem_id}
    inside = False
    trunk = {article.mem_id} | {a.mem_id for a in _parents(article)}
    boxes = _boxes(body)

    def flush(inside: bool, around: bool, part: bool, boxed: bool, tag: str, row: bool = False) -> None:
        nonlocal linked
        text = _tidy("".join(buffer))
        text = re.sub(r"^\|\s*", "", text) if row else text
        if re.search(r"\w|[^\s\x21-\x7e\u2010-\u2027→←|·•]", text):
            # An empty cell stays, or a tick could change its column unseen. Empty ones at the end say nothing.
            text = re.sub(r"(?:\s*\|)+\s*$", "", re.sub(r"\s*\|", " |", re.sub(r"\|\s*", "| ", text))) if row else text
            out.append(_Block(text, inside, around, part, boxed, row, tag, linked, links[:]))
        buffer.clear()
        links.clear()
        linked = 0

    def walk(el: LexborNode, around: bool, part: bool, boxed: bool, in_link: bool, in_row: bool,
             in_heading: bool) -> None:
        nonlocal linked, inside
        tag = el.tag
        if tag == "-text":
            text = el.text_content or ""
            last = buffer[-1][-1:] if buffer else ""
            if last.isdigit() and text[:1].isdigit() or last.islower() and text[:1].isupper():
                buffer.append(" ")  # "2026" and "13 min read" in two spans, which the stylesheet keeps apart
            buffer.append(text)
            linked += len(text.strip()) if in_link else 0
            return
        if tag.startswith("-") or tag in _UNSEEN:
            return
        if tag == "pre":
            flush(inside, around, part, boxed, el.parent.tag)
            for line in "".join(_seen_text(el)).splitlines():
                buffer.append(line)
                flush(inside, around, part, boxed, tag)
            return
        if in_row and (name := el.attributes.get("alt") or el.attributes.get("aria-label")) and not el.text().strip():
            buffer.append(f" {name} ")  # a tick that is a picture
            return
        if tag == "br":
            buffer.append(" ")
            return
        inline = tag not in _BLOCK or (in_row and tag != "table")
        if not inline:
            flush(inside, around, part, boxed, el.parent.tag)  # what came before this block belongs to its parent
        around = around or _is_around(el)
        if el.mem_id in starts:
            inside, around = True, False
        part = part or bool(_PART.search(_names(el)))
        boxed = boxed or el.mem_id in boxes or (
            tag == "article" and el.mem_id not in trunk and not el.css_first("h1") and _prose(el) < 600)
        if in_row and tag in _BLOCK:
            buffer.append(" | " if tag in ("td", "th") else " ")
        if tag in ("a", "button"):
            address = el.attributes.get("href") or ""
            # A heading is often a link to itself. In a list, such links are the table of contents.
            in_link = in_link or not (in_heading and (address == "" or address.startswith("#")))
            if address.startswith(("http://", "https://", "/")):
                links.append(address)
        # A heading, a table or several paragraphs inside a row mean that the table is there for the layout.
        row = tag == "tr" and not el.css_first("table, h1, h2, p + p")
        if tag == "sup":
            mark = _tidy(el.text())
            before = "".join(buffer[-3:]).rstrip()
            if re.fullmatch(r"\[?\d{1,3}\]?|[*†‡]", mark) and (
                    el.css_first("a") or el.parent.tag == "a" or before[-1:] in (".", ",", ";", "!", "?", ")")):
                return  # the mark of a footnote: its number moves when another note is added
            if re.fullmatch(r"\d\d", mark) and re.search(r"[$€£]\s?\d+$", before):
                buffer.append(f".{mark}")  # $19 and a small 99
                return
            buffer.append(" ")
        if tag in ("s", "strike", "del"):
            buffer.append(" ~")
        in_heading = in_heading or tag in _HEADINGS
        for child in el.iter(include_text=True):
            walk(child, around, part, boxed, in_link, in_row or row, in_heading)
        if tag == "sup":
            buffer.append(" ")
        if tag in ("s", "strike", "del"):
            buffer.append("~ ")
        if not inline:
            flush(inside, around, part, boxed, tag, row)
        if el.mem_id == article.mem_id:
            inside = False

    walk(body, False, False, False, False, False, False)
    return out


def _boxes(body: LexborNode) -> set[int]:
    """Small boxes with a button: "Try it for free", a form, a demo. Not if there is a price, that may be a product."""
    found = set()
    for button in body.css("button, input[type='submit' i], input[type='email' i], [role='button' i], a[class]"):
        if button.tag == "a" and not _BUTTON.search(button.attributes.get("class") or ""):
            continue
        box = None
        for el in _parents(button):
            if el.tag not in _BLOCK or el.tag in ("body", "td", "th", "tr", "table", "li", "details", "summary"):
                break
            words: list[str] = []
            for text in _seen_text(el):
                words += text.split()
                if len(words) > 60:
                    break
            if len(words) > 60 or _PRICE.search(" ".join(words)) or el.css_first("h1, table, details, pre"):
                break
            box = el
        if box is not None:
            found.add(box.mem_id)
    return found


def _is_hidden(el: LexborNode) -> bool:
    if el.tag in ("html", "body"):
        return False
    names = el.attributes.get("class") or ""
    return ("hidden" in el.attributes or bool(_HIDDEN_STYLE.search(el.attributes.get("style") or ""))
            or not _HIDDEN_CLASS.isdisjoint(names.split()) and not _SHOWN_ON_WIDE.search(names))


def _is_around(el: LexborNode) -> bool:
    if el.tag in ("body", "article", "main"):
        return False
    if el.tag == "nav":
        return True
    if el.tag == "footer":
        return not any(a.tag == "article" for a in _parents(el))
    names = _names(el)
    box = _BOX.search(names)
    if box and box[0].strip(" _-").lower() in ("toc", "table-of-contents") and _prose(el):
        box = None  # an editor called "toc-richtext" is no table of contents
    role = (el.attributes.get("role") or "").lower()
    # Some sites wrap the whole page in a form or give it a class like "share", so a lot of writing overrules the name.
    return (el.tag == "form" or role in _AROUND_ROLE or box) and _prose(el) < 1500


def _names(el: LexborNode) -> str:
    return f"{el.attributes.get('class') or ''} {el.attributes.get('id') or ''}"


def _parents(el: LexborNode) -> Iterator[LexborNode]:
    while (el := el.parent) is not None:
        yield el


def _prose(el: LexborNode, without: set[int] | frozenset[int] = frozenset()) -> int:
    """Characters in paragraphs that are long enough to be somebody's writing."""
    found = [el] if el.tag == "p" else el.css("p")
    return sum(len(t) for p in found if p.mem_id not in without and len(t := p.text().strip()) > 80)


def _find_article(body: LexborNode) -> LexborNode:
    """Go down the tree for as long as one child holds nearly all of the writing. When in doubt, stay outside: extra
    text shows up as extra changes, which a person can see, but text that was cut off would hide a change."""
    headline = next((h for h in body.css("h1") if h.text().strip()), None)
    above = _paragraphs_above(headline, body) if headline else set()

    def prose(el: LexborNode) -> int:
        return _prose(el, above)
    here, total = body, prose(body)
    while total:
        child = max(here.iter(), key=prose, default=None)
        if child is None or child.tag in ("p", "table", "ul", "ol") or prose(child) < 0.95 * total:
            break
        here = child
    return here


def _paragraphs_above(headline: LexborNode, body: LexborNode) -> set[int]:
    """The paragraphs before the headline. They describe the entries of a menu, unless they are a lot of writing."""
    if _prose_before(headline, body) >= 600:
        return set()
    found = set()
    for el in body.css("h1, p"):
        if el.mem_id == headline.mem_id:
            break
        found.add(el.mem_id)
    return found


def _prose_before(headline: LexborNode, article: LexborNode) -> int:
    total = 0
    for el in article.css("h1, p"):
        if el.mem_id == headline.mem_id:
            break
        total += len(t) if el.tag == "p" and len(t := el.text().strip()) > 80 else 0
    return total


def _comes_before(first: LexborNode, second: LexborNode, body: LexborNode) -> bool:
    for el in body.css("*"):
        if el.mem_id in (first.mem_id, second.mem_id):
            return el.mem_id == first.mem_id
    return False


def _title(tree: LexborHTMLParser) -> str:
    for selector in ("h1", "title"):
        for el in tree.css(selector):
            text = _tidy(el.text())
            if text:
                return text
    return ""


if __name__ == "__main__":  # python -m saysupdated.text < page.html: what this tool reads on a page
    print("\n".join(read(parse_html(sys.stdin.buffer.read().decode("utf-8", "replace"))).article))
