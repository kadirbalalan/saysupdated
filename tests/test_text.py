import time

from saysupdated.text import parse_html, read, sentences

LONG = "This paragraph is long enough to count as writing, because it goes on for more than eighty characters. "


def article(html):
    return read(parse_html(html)).article


def test_a_table_row_stays_together():
    html = "<table><tr><th>Lamp</th><th>Price</th></tr><tr><td>Arlo</td><td><p>79 euros</p></td></tr></table>"
    assert article(html) == ["Lamp | Price", "Arlo | 79 euros"]


def test_a_layout_table_is_read_as_text():
    text = article(f"<table><tr><td><h1>Title</h1><p>{LONG}</p><p>Second one.</p></td><td>Side</td></tr></table>")
    assert text == ["Title", LONG.strip(), "Second one.", "Side"]


def test_what_a_reader_cannot_see_is_not_read():
    assert article("""<p>Seen.</p><p hidden>No.</p><p style="color: red; display:none">No.</p><script>No.</script>
      <template><p>No.</p></template><noscript>No.</noscript><!-- No. --><style>p { color: No }</style>""") == ["Seen."]


def test_words_split_by_tags_and_soft_hyphens_are_whole():
    assert article("<p><span>N</span>ever non&shy;refund&shy;able<br>again, 199<sup>1</sup> euros</p>") == [
        "Never nonrefundable again, 199 1 euros"]


def test_what_stands_around_the_article_is_kept_apart():
    page = read(parse_html(f"""<nav><a href="/">Home</a></nav>
      <main><h1>Title</h1><p>{LONG}</p>
      <div class="related-posts"><p>You may also like this one.</p></div>
      <ul><li><a href="/x">Another article</a></li></ul>
      <p><a href="https://example.com/recall?utm_source=x">This stove was recalled in June.</a></p></main>
      <footer>Copyright</footer>"""))
    assert page.article == ["Title", LONG.strip(), "This stove was recalled in June."]
    assert page.around == ["Home", "You may also like this one.", "Copyright"] and page.doubt == ["Another article"]
    assert page.links == ["https://example.com/recall?utm_source=x"]


def test_a_box_name_does_not_hide_the_article_itself():
    assert article(f'<form class="share comments"><p>{LONG * 15}</p></form>')
    assert article(f'<div class="correlated-adsorption"><p>{LONG}</p></div>') == [LONG.strip()]


def test_the_headline_and_the_opening_lines_above_the_article():
    text = article(f"""<main><header><h1>Title</h1><p>Opening line.</p></header>
      <div><div><p>{LONG * 20}</p></div></div></main>""")
    assert text[:2] == ["Title", "Opening line."]


def test_what_follows_the_text_is_not_part_of_it():
    page = read(parse_html(f"""<main><h1>Title</h1><p>Opening line.</p><div><p>{LONG * 20}</p></div>
      <section><h2>Recommended</h2><p>A teaser that changes every day.</p></section></main>"""))
    assert "Recommended" in page.around and "Recommended" not in page.article and page.article[1] == "Opening line."


def test_other_articles_that_are_switched_off_are_not_read():
    text = article(f"""<h1>Title</h1><div><p>{LONG * 3}</p></div><div class="card"><div class="hide"><p>{LONG * 90}</p>
      </div></div><p class="sr-only">Skip.</p>""")
    assert text == ["Title"] + [LONG.strip()] * 3


def test_text_that_is_hidden_on_a_phone_only_is_read():
    for names in ("hidden lg:block", "d-none d-md-block", "hide-on-print"):
        text = article(f'<h1>Title</h1><div><p>{LONG}</p><p class="{names}">Seen on a desk.</p></div>')
        assert text[-1] == "Seen on a desk."


def test_switched_off_text_is_set_aside_and_not_lost():
    page = read(parse_html('<p>Q</p><p class="hidden">An answer behind a click.</p>'))
    assert (page.article, page.doubt) == (["Q"], ["An answer behind a click."])


def test_labels_are_furniture_but_prices_are_not():
    boxes = "<div>Sign in</div><div>or</div><div>79 euros</div><div>Sold out.</div>"
    page = read(parse_html(f"<div><p>{LONG}</p>{boxes}</div>"))
    assert page.article == [LONG.strip(), "79 euros", "Sold out."] and page.doubt == ["Sign in", "or"]


def test_the_table_of_contents_is_not_part_of_the_article():
    assert article(f'<h1>Title</h1><div><ul><li><a href="#a">First part</a></li></ul><p>{LONG}</p></div>') == [
        "Title", LONG.strip()]


def test_a_heading_that_links_to_itself_belongs_to_the_article():
    for link in ("<h2><a href=/a>Step 2</a></h2>", "<h3><a href=#x>Step 2</a></h3>", "<h2><i><a>Step 2</a></i></h2>",
                 "<h2><div><a>Step 2</a></div></h2>"):
        assert article(f"<p>{LONG}</p>{link}")[-1] == "Step 2"
    assert article(f'<p>{LONG}</p><h3><a href="/a">Another article</a></h3>') == [LONG.strip()]


def test_an_unclosed_button_in_the_menu_does_not_swallow_the_article():
    """An HTML5 parser closes it where a browser does. libxml2 files everything after it under the header."""
    html = f"""<header role="banner"><div><button class="menu"><svg><path/></svg></header>
      <main><article><h1>Title</h1><p>{LONG * 20}</p></article></main>"""
    assert len(article(html)) > 10


def test_text_in_the_second_column_is_not_cut_off():
    """The main column holds 90% of the writing. The rest has to stay in, or a change there would be missed."""
    html = f"<body><div><p>{LONG * 9}</p></div><div><p>{LONG}</p></div></body>"
    assert len(article(html)) == 10


def test_a_numbered_heading_stays_whole():
    assert sentences("5. Which trial is right for you?") == ["5. Which trial is right for you?"]


def test_sentences():
    assert sentences('Dr. Byron paid 3.5 euros. "Was it worth it?" No! See e.g. The Times.') == [
        "Dr. Byron paid 3.5 euros.", '"Was it worth it?"', "No!", "See e.g. The Times."]


def test_empty_pages():
    for html in ("", "   ", "<html></html>", "plain words"):
        read(parse_html(html))


def test_the_headline_counts_even_in_a_banner():
    page = f'<header role="banner"><h1>It is safe</h1></header><main><p>{LONG * 3}</p></main>'
    assert article(page)[0] == "It is safe"


def test_notes_after_the_end_may_belong_to_the_article():
    page = read(parse_html(f"""<main><h1>Title</h1><div><p>{LONG * 20}</p></div>
      <section class="footnotes"><ol><li>Based on 12 lamps.</li></ol></section></main>"""))
    assert page.doubt == ["Based on 12 lamps."]


def test_code_formulas_and_numbers_are_read():
    text = article(f"""<p>{LONG}</p><pre>if a == b: stop()</pre><p>At most <math><mn>50</mn></math> volts.</p>
      <div>9</div><div>1200</div>""")
    assert text[1:] == ["if a == b: stop()", "At most 50 volts.", "9", "1200"]


def test_nothing_that_steers_a_terminal_gets_through():
    text = article(f"<p>{LONG}</p><p>\x1b[31mred\x1b[0m &#27;]0;title&#7; \u202eback</p>")
    assert text[1] == "[31mred[0m ]0;title back"


def test_words_in_japanese_are_counted():
    text = read(parse_html("<p>この机のランプはとても明るくて使いやすいです。価格は64ユーロです。</p>"))
    assert text.words > 10 and len(text.article) == 2


def test_two_numbers_in_two_spans():
    text = article(f"<p>{LONG}</p><p><span>Updated: May 3, 2026</span><span>13 min</span></p>")
    assert text[1] == "Updated: May 3, 2026 13 min"


def test_code_is_read_line_by_line():
    assert article(f"<p>{LONG}</p><pre>a = 1\n\n<b>b</b> = 2; c = 3\n</pre>")[1:] == ["a = 1", "b = 2; c = 3"]


def test_the_columns_of_a_table():
    rows = "<tr><td>Arlo</td><td></td><td>✓</td></tr><tr><td>Bela</td><td>✓</td><td></td></tr>"
    icons = '<tr><td>Cora</td><td><i aria-label="yes"></i></td><td><img alt="no" src="x"></td></tr>'
    assert article(f"<p>{LONG}</p><table>{rows}{icons}</table>")[1:] == ["Arlo | | ✓", "Bela | ✓", "Cora | yes | no"]


def test_marks_above_the_line():
    html = ("<p>Bulbs last.<sup>2</sup> It is 10<sup>2</sup> watts<sup><a href='#n'>[3]</a></sup> "
            "for $19<sup>99</sup></p>")
    assert article(f"<p>{LONG}</p>{html}")[1:] == ["Bulbs last.", "It is 10 2 watts for $19.99"]


def test_struck_out_text_is_not_plain_text():
    assert article(f"<p>{LONG}</p><p>It is <s>safe</s> cheap.</p>")[1] == "It is ~safe~ cheap."


def test_chinese_sentences_are_no_labels():
    assert len(article("<h1>台灯指南</h1>" + "<div>这盏台灯的亮度很高，适合在书房里长时间阅读使用。</div>" * 3)) == 4


def test_a_box_with_a_button_unless_it_has_a_price():
    page = """<h1>Title</h1><p>{0}</p>
      <div><h3>{1}</h3><p>Join more than 500 teams today.</p><a class="btn" href="/x">Go</a></div><p>{0}</p>"""
    assert "Try it now for free" in read(parse_html(page.format(LONG, "Try it now for free"))).doubt
    assert "Arlo 3 for 79 euros" in read(parse_html(page.format(LONG, "Arlo 3 for 79 euros"))).article


def test_cards_for_other_articles():
    card = "<article><h3>Another lamp story</h3><p>It has a short teaser under it.</p></article>"
    page = read(parse_html(f"<main><h1>Title</h1><p>{LONG * 3}</p>{card}</main>"))
    assert page.article == ["Title"] + [LONG.strip()] * 3 and "Another lamp story" in page.doubt


def test_bylines_and_the_names_of_the_writers():
    head = '<script type="application/ld+json">{"author": {"@type": "Person", "name": "Ada Kane"}}</script>'
    lines = "<p>Written by: Bo Lee</p><p>Ada Kane | Editor</p><p>Travel · 11 min read</p><p>Ada Kane tested it.</p>"
    page = read(parse_html(f"{head}<h1>Title</h1>{lines}<p>{LONG}</p>"))
    assert page.people == {"Ada Kane"} and page.article == ["Title", "Ada Kane tested it.", LONG.strip()]


def test_what_stands_above_the_headline_is_a_banner():
    page = read(parse_html(f"<body><p>Save 20% on our yearly plan today.</p><h1>Title</h1><p>{LONG}</p></body>"))
    assert page.article == ["Title", LONG.strip()]


def test_a_box_name_on_a_short_and_on_a_long_text():
    html = "<main><h1>Title</h1><p>{0}</p><div class='popular'>{1}</div></main>"
    assert len(article(html.format(LONG * 40, f"<p>{LONG}</p>"))) == 41
    assert len(article(html.format(LONG * 40, f"<p>{LONG}</p>" * 20))) == 61


def test_the_title_is_the_headline():
    assert read(parse_html("<title>Lamps | Shop</title><h1>A guide to lamps</h1>")).title == "A guide to lamps"


def test_a_page_full_of_initials():
    start = time.monotonic()
    sentences("A. " * 50_000)
    assert time.monotonic() - start < 5


def test_an_article_in_parts_that_are_articles_themselves():
    parts = "".join(f"<article><h2>Update {i}</h2><p>{LONG * 9}</p></article>" for i in range(3))
    assert "Update 2" in article(f"<main><h1>Title</h1><p>{LONG * 9}</p>{parts}</main>")


def test_descriptions_in_a_menu_are_not_the_article():
    """A menu made of divs, each entry with a paragraph of its own, above an article that has only short ones."""
    entries = "".join(f"<div><a href='/{i}'>Entry {i}</a><p>{LONG if i == 3 else 'What this entry is for.'}</p></div>"
                      for i in range(8))
    guide = "<h1>The guide</h1><p>In this chapter you will find out what to look for.</p><p>It is free.</p>"
    text = read(parse_html(f"<div><div class=top>{entries}</div></div><section><div>{guide}</div></section>"))
    assert text.article == ["The guide", "In this chapter you will find out what to look for.", "It is free."]


def test_the_foot_of_the_page_begins_at_the_copyright_line():
    foot = "<div>© 2026 Example Ltd. All rights reserved.</div><p>All product names belong to somebody.</p>"
    text = read(parse_html(f"<h1>Title</h1><p>{LONG}</p><p>The photo is © 2024 by Ada.</p>{foot}"))
    assert text.article == ["Title", LONG.strip(), "The photo is © 2024 by Ada."]
    assert "All product names belong to somebody." in text.around


def test_a_copyright_line_in_the_middle_ends_nothing():
    text = article(f"<h1>Title</h1><p>{LONG}</p><p>© 2024 Ada Kane</p>{f'<p>{LONG}</p>' * 8}<p>The end.</p>")
    assert text[-1] == "The end." and text.count(LONG.strip()) == 9
