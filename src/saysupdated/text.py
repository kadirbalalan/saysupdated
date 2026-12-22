"""Read a page the way a visitor does: the article in sentences and table rows, and apart from it what is around it."""
from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field

from selectolax.lexbor import LexborHTMLParser, LexborNode

_UNSEEN = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "select", "textarea", "dialog",
           "math", "audio", "video", "canvas"}
# Everything else, custom elements included, stands in the line, as it does in a browser without a stylesheet.
_BLOCK = {"address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dir", "div", "dl",
          "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
          "hgroup", "hr", "legend", "li", "main", "menu", "nav", "ol", "optgroup", "option", "p", "pre", "search",
          "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|em|rem|%)?\s*(?:;|$)",
                           re.I)
_AROUND_ROLE = {"navigation", "contentinfo", "banner", "search", "complementary"}
# Whole words in class names and ids only: "related-posts" is a box around the article, "correlated" is not.
_BOX = re.compile(r"(?:^|[\s_-])(?:related|recommended|newsletter|subscribe|signup|sign-up|sidebar|breadcrumbs?|share|"
                  r"sharing|comments?|respond|cookies?|consent|advert|ads?|promo|author-bio|author-box|about-author|"
                  r"read-next|read-more|more-from|popular|trending|toc|table-of-contents|pagination)"
                  r"(?=$|[\s_-])", re.I)
_SENTENCE_END = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"'”’)\]]))\s+(?=[\"'“‘(\[]?[A-Z0-9À-Þ])")
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Z]|Dr|Mr|Mrs|Ms|Prof|St|vs|etc|e\.g|i\.e|approx|No|Fig|Inc|Ltd|Co|U\.S))\.$")
_INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")


@dataclass
class Text:
    title: str = ""
    article: list[str] = field(default_factory=list)  # sentences, headings and table rows, in reading order
    around: list[str] = field(default_factory=list)   # menus, boxes, lists of links, footers
    links: list[str] = field(default_factory=list)    # where the links in the article go
    lines: list[str] = field(default_factory=list)    # every block of the page as it stands

    @property
    def words(self) -> int:
        return sum(len(s.split()) for s in self.article)


def parse_html(html: str) -> LexborHTMLParser:
    """An HTML5 parser, because older ones repair broken markup differently from browsers: one unclosed button in a menu
    is enough for them to file the whole article under the menu."""
    return LexborHTMLParser(html)


def read(tree: LexborHTMLParser) -> Text:
    if tree.body is None:
        return Text()
    article = _find_article(tree.body)
    result = Text(title=_title(tree))
    for block in _blocks(tree.body, article):
        result.lines.append(block.text)
        belongs = block.inside and not block.around and not _is_link_list(block)
        if belongs:
            result.article += [block.text] if block.row else sentences(block.text)
            result.links += block.links
        else:
            result.around.append(block.text)
    return result


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    for part in _SENTENCE_END.split(text):
        if parts and _ABBREVIATION.search(parts[-1]):
            parts[-1] += " " + part
        else:
            parts.append(part)
    return [p.strip() for p in parts if p.strip()]


@dataclass
class _Block:
    text: str
    inside: bool  # the element that holds the article
    around: bool  # a menu, a box, a footer
    row: bool
    heading: bool
    linked: int
    links: list[str]


def _is_link_list(block: _Block) -> bool:
    """A teaser or a menu entry is all link and does not end like a sentence. A main heading is never one."""
    if block.heading or block.row or re.search(r"[.!?:]$", block.text):
        return False
    return block.linked >= 0.8 * len(block.text)


def _blocks(body: LexborNode, article: LexborNode) -> list[_Block]:
    out: list[_Block] = []
    buffer: list[str] = []
    links: list[str] = []
    linked = 0

    def flush(inside: bool, around: bool, row: bool = False, heading: bool = False) -> None:
        nonlocal linked
        text = re.sub(r"\s+", " ", _INVISIBLE.sub("", "".join(buffer))).strip(" |" if row else None)
        if re.search(r"\w", text) and not re.fullmatch(r"\d{1,2}\.?", text):  # a bare "3" is a step number
            text = re.sub(r"(?:\s*\|\s*)+", " | ", text) if row else text
            out.append(_Block(text, inside, around, row, heading, linked, links[:]))
        buffer.clear()
        links.clear()
        linked = 0

    def walk(el: LexborNode, inside: bool, around: bool, in_link: bool, in_row: bool) -> None:
        nonlocal linked
        tag = el.tag
        if tag == "-text":
            text = el.text_content or ""
            buffer.append(text)
            linked += len(text.strip()) if in_link else 0
            return
        if tag.startswith("-") or tag in _UNSEEN or _is_hidden(el):
            return
        if tag == "br":
            buffer.append(" ")
            return
        inline = tag not in _BLOCK or (in_row and tag != "table")
        if not inline:
            flush(inside, around)  # what came before this block belongs to its parent
        inside = inside or el.mem_id == article.mem_id
        around = around or _is_around(el)
        if in_row and tag in _BLOCK:
            buffer.append(" | " if tag in ("td", "th") else " ")
        if tag in ("a", "button"):
            address = el.attributes.get("href") or ""
            # A heading is often a link to itself, or an anchor without an address. Only a link that leads away counts.
            in_link = in_link or tag == "button" or not (address == "" or address.startswith("#"))
            if address.startswith(("http://", "https://")):
                links.append(address)
        # A heading, a table or several paragraphs inside a row mean that the table is there for the layout.
        row = tag == "tr" and not el.css_first("table, h1, h2, p + p")
        if tag == "sup":
            buffer.append(" ")
        for child in el.iter(include_text=True):
            walk(child, inside, around, in_link, in_row or row)
        if tag == "sup":
            buffer.append(" ")
        if not inline:
            flush(inside, around, row, tag in ("h1", "h2"))

    walk(body, False, False, False, False)
    return out


def _is_hidden(el: LexborNode) -> bool:
    return "hidden" in el.attributes or bool(_HIDDEN_STYLE.search(el.attributes.get("style") or ""))


def _is_around(el: LexborNode) -> bool:
    if el.tag in ("body", "article", "main"):
        return False
    if el.tag == "nav":
        return True
    if el.tag == "footer":
        return not any(a.tag == "article" for a in _parents(el))
    names = f"{el.attributes.get('class') or ''} {el.attributes.get('id') or ''}"
    role = (el.attributes.get("role") or "").lower()
    # Some sites wrap the whole page in a form or give it a class like "share", so a lot of writing overrules the name.
    return (el.tag == "form" or role in _AROUND_ROLE or bool(_BOX.search(names))) and _prose(el) < 1500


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
    # The headline often stands above the element that holds the text, with the opening lines next to it.
    headline = next((h for h in body.css("h1") if h.text().strip()), None)
    if headline:
        above = {el.mem_id for el in _parents(headline)}
        while here.mem_id not in above and here.mem_id != body.mem_id:
            here = here.parent
    return here


def _title(tree: LexborHTMLParser) -> str:
    for selector in ("h1", "title"):
        for el in tree.css(selector):
            text = re.sub(r"\s+", " ", el.text()).strip()
            if text:
                return text
    return ""


if __name__ == "__main__":  # python -m saysupdated.text < page.html: what this tool reads on a page
    print("\n".join(read(parse_html(sys.stdin.buffer.read().decode("utf-8", "replace"))).article))
