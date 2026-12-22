from datetime import date

import pytest

from saysupdated.dates import JSON_LD, META, ON_PAGE, claims, parse
from saysupdated.text import parse_html, read


def found(html):
    tree = parse_html(html)
    return [(c.where, str(c)) for c in claims(tree, read(tree).lines)]


@pytest.mark.parametrize("text, day", [
    ("2026-11-30T08:00:00+01:00", (2026, 11, 30)), ("2026/11/3", (2026, 11, 3)), ("November 30, 2026", (2026, 11, 30)),
    ("Nov. 3rd, 2026", (2026, 11, 3)), ("Sept 9, 2026", (2026, 9, 9)), ("30 November 2026", (2026, 11, 30)),
    ("3rd of March 2026", (2026, 3, 3)),
    ("3-Mar-2026", (2026, 3, 3)), ("30.11.2026", (2026, 11, 30)), ("11/30/2026", (2026, 11, 30)),
    ("30/11/2026", (2026, 11, 30)), ("4/4/2026", (2026, 4, 4)), ("3. März 2026", (2026, 3, 3)),
    ("1er mars 2026", (2026, 3, 1)), ("3 de marzo de 2026", (2026, 3, 3)), ("3 марта 2026", (2026, 3, 3)),
    ("2026年3月4日", (2026, 3, 4)),
])
def test_dates_that_name_a_day(text, day):
    assert parse(text) == (date(*day), True)


def test_a_month_is_not_a_day():
    assert parse("Updated March 2026") == (date(2026, 3, 1), False)


@pytest.mark.parametrize("text", ["03/04/2026", "February 30, 2026", "version 2.4.2026b", "in 2026", "mayor 2026", ""])
def test_no_guessing(text):
    assert parse(text) is None


@pytest.mark.parametrize("line", [
    "Updated November 30, 2026", "Last updated: 30 November 2026", "By Ada Byron | Updated on Nov 30, 2026 | 7 min",
    "Last Updated by Ada Byron on November 30, 2026", "November 30, 2026 (updated)",
    "Last modified Monday, November 30, 2026", "Zuletzt aktualisiert am 30. November 2026",
    "This article was last updated on November 30, 2026.", "Mis à jour le 30 novembre 2026", "Обновлено 30 ноября 2026",
    "Última actualización: 30 de noviembre de 2026", "Ultimo aggiornamento: 30 novembre 2026",
    "Atualizado em 30 de novembro de 2026", "Laatst bijgewerkt op 30 november 2026", "更新于2026年11月30日",
    "更新日期：2026年11月30日",
])
def test_dates_on_the_page(line):
    assert found(f"<p>{line}</p>") == [(ON_PAGE, "2026-11-30")]


@pytest.mark.parametrize("line", [
    "Published November 30, 2026", "Medically reviewed on November 30, 2026",
    "The federal dataset was last updated on November 30, 2026 by its owner.",
    "They updated the building twice, and on November 30, 2026 it finally opened.",
])
def test_dates_that_claim_no_update(line):
    assert found(f"<p>{line}</p>") == []


def test_json_ld_prefers_the_article_over_the_page_and_ignores_comments():
    html = """<script type="application/ld+json">{"@graph": [
      {"@type": "WebPage", "dateModified": "2026-12-19"},
      {"@type": ["Article", "BlogPosting"], "dateModified": "2026-11-30",
       "comment": [{"@type": "Comment", "dateModified": "2026-12-20"}]}]}</script>"""
    assert found(html) == [(JSON_LD, "2026-11-30")]


@pytest.mark.parametrize("script", ["{not json", "", "[]", "null", '"text"',
                                    '{"@type": "Article", "dateModified": null}'])
def test_broken_json_ld_is_ignored(script):
    assert found(f'<script type="application/ld+json">{script}</script>') == []


def test_all_three_places_in_the_order_a_reader_meets_them():
    html = """<head><meta property="article:modified_time" content="2026-12-02T10:00:00Z">
      <script type="application/ld+json">{"@type": "NewsArticle", "dateModified": "2026-12-01"}</script></head>
      <p>Updated November 30, 2026</p>"""
    assert found(html) == [(ON_PAGE, "2026-11-30"), (JSON_LD, "2026-12-01"), (META, "2026-12-02")]


def test_a_date_in_a_box_needs_the_page_to_agree():
    boxed = ["Updated December 20, 2026"]
    data = parse_html('<meta property="article:modified_time" content="2026-12-20">')
    other = parse_html('<meta property="article:modified_time" content="2026-03-01">')
    assert claims(parse_html(""), [], boxed) == []
    assert [c.where for c in claims(other, [], boxed)] == ["meta tag"]
    assert claims(data, [], boxed)[0].where == "on the page"
    assert claims(parse_html(""), ["Updated March 1, 2026"], boxed)[0].day.month == 3


def test_the_first_article_in_the_data_is_the_page():
    node = '{{"@type": "Article", "dateModified": "2026-0{}-01"}}'.format
    page = parse_html(f'<script type="application/ld+json">[{node(3)}, {node(5)}]</script>')
    assert claims(page, [])[0].day.month == 3


def test_data_that_is_nested_without_end():
    assert claims(parse_html(f'<script type="application/ld+json">{"[" * 200_000}</script>'), []) == []
