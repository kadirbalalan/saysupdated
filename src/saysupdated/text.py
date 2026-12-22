"""Read a page the way a visitor does: the article in sentences and table rows, and apart from it what is around it."""
from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field

from selectolax.lexbor import LexborHTMLParser, LexborNode

_UNSEEN = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "select", "textarea", "dialog",
           "annotation", "annotation-xml", "audio", "video", "canvas"}
# Everything else, custom elements included, stands in the line, as it does in a browser without a stylesheet.
_BLOCK = {"address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dir", "div", "dl",
          "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
          "hgroup", "hr", "legend", "li", "main", "menu", "nav", "ol", "optgroup", "option", "p", "pre", "search",
          "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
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
# These belong to an article even when they stand after its end.
_PART = re.compile(r"(?:^|[\s_-])(?:footnotes?|endnotes?|references|sources|citations|corrections?|errata|faqs?|"
                   r"disclaimer|methodology)(?=$|[\s_-])", re.I)
_SENTENCE_END = re.compile(r"(?<=[。！？।])\s*(?=\S)|(?:(?<=[.!?])|(?<=[.!?][\"'”’)\]]))\s+(?=[\"'“‘(\[]?[A-Z0-9À-Þ])")
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Z]|Dr|Mr|Mrs|Ms|Prof|St|vs|etc|e\.g|i\.e|approx|No|Fig|Inc|Ltd|Co|U\.S)"
                           r"|^\d{1,2})\.$")
# Invisible characters, and control characters that would reach the reader's terminal.
_INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff"
                        "\x00-\x08\x0b\x0e-\x1f\x7f-\x84\x86-\x9f]")


@dataclass
class Text:
    title: str = ""
    article: list[str] = field(default_factory=list)  # sentences, headings and table rows, in reading order
    doubt: list[str] = field(default_factory=list)    # in the middle of it, but it looks like a label or a teaser
    around: list[str] = field(default_factory=list)   # menus, boxes, footers
    links: list[str] = field(default_factory=list)    # where the links in the article go
    lines: list[str] = field(default_factory=list)    # every block of the page as it stands
    first: list[str] = field(default_factory=list)    # the lines that are visible and not in a menu or box

    @property
    def words(self) -> int:
        # Two characters of Chinese or Thai carry about as much as a word.
        return sum(len(re.sub(f"[{UNSPACED}]", " ", s).split()) + len(re.findall(f"[{UNSPACED}]", s)) // 2
                   for s in self.article)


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
    switched_off: list[tuple[set[int], str]] = []
    for el in tree.body.css("[hidden], [style], [class]"):
        if _is_hidden(el):
            text = _tidy(el.text(separator=" ")) if el.tag not in _UNSEEN else ""
            if text:
                switched_off.append(({a.mem_id for a in _parents(el)}, text))
            el.decompose()
    article = _find_article(tree.body)
    for parents, text in switched_off:
        result.lines.append(text)
        (result.doubt if article.mem_id in parents else result.around).extend(sentences(text))
    for block in _blocks(tree.body, article):
        result.lines.append(block.text)
        if not block.around:
            result.first.append(block.text)
        if block.around or not (block.inside or block.part):
            result.around.append(block.text)
        elif not block.inside or _is_link_list(block) or _is_label(block):
            result.doubt.append(block.text)
        else:
            result.article += [block.text] if block.row else sentences(block.text)
            result.links += block.links
    return result


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", _INVISIBLE.sub("", text)).strip()


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    for part in _SENTENCE_END.split(text):
        if parts and _ABBREVIATION.search(parts[-1]):
            parts[-1] += " " + part
        else:
            parts.append(part)
    return [p.strip() for p in parts if p.strip()]


def _is_label(block: _Block) -> bool:
    """"Sign in", "or", "Share": a word or two in a bare div is furniture. With a number it may be a price."""
    return block.tag in ("div", "section", "article") and len(block.text.split()) <= 4 and not re.search(
        r"[\d.!?:]", block.text)


@dataclass
class _Block:
    text: str
    inside: bool  # between the headline and the end of the element that holds the text
    around: bool  # a menu, a box, a footer
    part: bool    # notes, sources, corrections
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
    starts = {article.mem_id, headline.mem_id if headline and _comes_before(headline, article, body) else 0}
    inside = False

    def flush(inside: bool, around: bool, part: bool, tag: str, row: bool = False) -> None:
        nonlocal linked
        text = _tidy("".join(buffer)).strip(" |" if row else None)
        if re.search(r"\w|[^\s\x21-\x7e\u2010-\u2027→←|·•]", text):
            text = re.sub(r"(?:\s*\|\s*)+", " | ", text) if row else text
            out.append(_Block(text, inside, around, part, row, tag, linked, links[:]))
        buffer.clear()
        links.clear()
        linked = 0

    def walk(el: LexborNode, around: bool, part: bool, in_link: bool, in_row: bool, in_heading: bool) -> None:
        nonlocal linked, inside
        tag = el.tag
        if tag == "-text":
            text = el.text_content or ""
            if buffer and text[:1].isdigit() and buffer[-1][-1:].isdigit():
                buffer.append(" ")  # "2026" and "13 min read" in two spans, which the stylesheet keeps apart
            buffer.append(text)
            linked += len(text.strip()) if in_link else 0
            return
        if tag.startswith("-") or tag in _UNSEEN:
            return
        if tag == "br":
            buffer.append(" ")
            return
        inline = tag not in _BLOCK or (in_row and tag != "table")
        if not inline:
            flush(inside, around, part, el.parent.tag)  # what came before this block belongs to its parent
        around = around or _is_around(el)
        if el.mem_id in starts:
            inside, around = True, False
        part = part or bool(_PART.search(_names(el)))
        if in_row and tag in _BLOCK:
            buffer.append(" | " if tag in ("td", "th") else " ")
        if tag in ("a", "button"):
            address = el.attributes.get("href") or ""
            # A heading is often a link to itself. In a list, such links are the table of contents.
            in_link = in_link or not (in_heading and (address == "" or address.startswith("#")))
            if address.startswith(("http://", "https://")):
                links.append(address)
        # A heading, a table or several paragraphs inside a row mean that the table is there for the layout.
        row = tag == "tr" and not el.css_first("table, h1, h2, p + p")
        if tag == "sup":
            buffer.append(" ")
        in_heading = in_heading or tag in ("h1", "h2", "h3", "h4", "h5", "h6")
        for child in el.iter(include_text=True):
            walk(child, around, part, in_link, in_row or row, in_heading)
        if tag == "sup":
            buffer.append(" ")
        if not inline:
            flush(inside, around, part, tag, row)
        if el.mem_id == article.mem_id:
            inside = False

    walk(body, False, False, False, False, False)
    return out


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
    role = (el.attributes.get("role") or "").lower()
    # Some sites wrap the whole page in a form or give it a class like "share", so a lot of writing overrules the name.
    return (el.tag == "form" or role in _AROUND_ROLE or bool(_BOX.search(names))) and _prose(el) < 1500


def _names(el: LexborNode) -> str:
    return f"{el.attributes.get('class') or ''} {el.attributes.get('id') or ''}"


def _parents(el: LexborNode) -> Iterator[LexborNode]:
    while (el := el.parent) is not None:
        yield el


def _prose(el: LexborNode) -> int:
    """Characters in paragraphs that are long enough to be somebody's writing."""
    found = [el] if el.tag == "p" else el.css("p")
    return sum(len(t) for p in found if len(t := p.text().strip()) > 80)


def _find_article(body: LexborNode) -> LexborNode:
    """Go down the tree for as long as one child holds nearly all of the writing. When in doubt, stay outside: extra
    text shows up as extra changes, which a person can see, but text that was cut off would hide a change."""
    here, total = body, _prose(body)
    while total:
        child = max(here.iter(), key=_prose, default=None)
        if child is None or child.tag in ("p", "table", "ul", "ol") or _prose(child) < 0.95 * total:
            break
        here = child
    return here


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
