import re
import time

import pytest

from saysupdated.compare import CHANGED, PERHAPS, SAME, SMALL, Pair, compare
from saysupdated.text import Text, sentences

FILLER = [f"Sentence number {word} of the article stays exactly as it was." for word in
          "one two three four five six seven eight nine ten eleven twelve".split()]


def diff(old, new, **more):
    return compare(Text(article=FILLER + sentences(old)), Text(article=FILLER + sentences(new), **more))


def test_the_same_text_in_other_clothes_is_no_change():
    d = compare(Text(article=["It costs “five” euros – today.", "Second."]),
                Text(article=["Second.", 'It  costs "five" euros - TODAY.']))
    assert (d.verdict, d.kept) == (SAME, 2)


@pytest.mark.parametrize("old, new", [
    ("The best lamps of 2025.", "The best lamps of 2026."),
    ("Updated November 3, 2025", "Updated 1 December 2026"),
    ("Published May 2, 2024 | 7 min read", "Updated May 2, 2026 | 8 min read"),
    ("By Ada Kane on May 2, 2024", "By Ada Kane on June 3, 2026"),
    ("This guide was last updated on May 2, 2024 by our team.",
     "This guide was last updated on June 3, 2026 by our team."),
    ("As of May 2024 it is in stock.", "As of June 2026 it is in stock."),
])
def test_dates_and_years_are_listed_and_not_counted(old, new):
    d = diff(old, new)
    assert d.verdict == SAME and d.dates_only == [Pair(old, new)]


def test_a_date_line_that_appears_is_not_a_change():
    assert diff("", "Updated March 3, 2026").verdict == SAME


@pytest.mark.parametrize("old, new", [
    ("Arlo 3 | 64 euros | can be replaced", "Arlo 3 | 79 euros | can be replaced"),
    ("It weighs 3.5 kilos in total.", "It weighs 35 kilos in total."),
    ("It freezes at -5 °C on most days.", "It freezes at 5 °C on most days."),
    ("You save 20% on every order here.", "You save 20€ on every order here."),
    ("The deposit is refundable after May.", "The deposit is not refundable after May."),
    ("Use it only below < 5 bar of pressure.", "Use it only below > 5 bar of pressure."),
    ("if user.is_admin == True: allow()", "if user.is_admin != True: allow()"),
    ("Safe for children | ✅", "Safe for children | ❌"),
    ("The lamp costs ₹500 with shipping.", "The lamp costs ₺500 with shipping."),
    ("The firmware is written in C and open.", "The firmware is written in C++ and open."),
    ("दुकान में एक लड़का काम करता है।", "दुकान में एक लड़की काम करती है।"),
    ("The Arlo 3 costs $1999 in our shop.", "The Arlo 3 costs $2099 in our shop."),
    ("It costs 2024.50 euros in our shop.", "It costs 2025.50 euros in our shop."),
    ("Never take more than 2020 mg per day.", "Never take more than 2025 mg per day."),
    ("The company was founded in 1989.", "The company was founded in 1998."),
    ("The battery was recalled 2 years ago.", "The battery was recalled 9 years ago."),
    ("This model was reviewed by an engineer.", "This model was modified by an engineer."),
    ("Applications close: 31 March 2027", "Applications close: 31 January 2027"),
    ("The spare part is now here.", "The spare part is nowhere."),
    ("Keep it between 5–10 °C at night.", "Keep it between 5 and -10 °C at night."),
    ("Take .5 grams with a glass of water.", "Take 5 grams with a glass of water."),
])
def test_one_changed_fact_is_never_missed(old, new):
    d = diff(old, new)
    assert d.verdict == SMALL and d.reworded == [Pair(old, new)]


def test_a_price_that_is_changed_together_with_the_year():
    old, new = "In 2025 the lamp costs 64 euros.", "In 2026 the lamp costs 79 euros."
    assert diff(old, new).reworded == [Pair(old, new)]


def test_a_repeated_sentence_that_is_removed_once():
    assert diff("Call us. Call us.", "Call us.").gone == ["Call us."]


def test_a_deleted_sentence_that_is_also_part_of_a_longer_one():
    longer = "If you are abroad, contact us to request the form."
    assert diff(f"{longer} Contact us to request the form.", longer).gone == ["Contact us to request the form."]


def test_the_same_price_under_another_product():
    old = ["Lamp one", "Price | $79", "Lamp two", "Price | $64"]
    new = ["Lamp one", "Price | $64", "Lamp two", "Price | $64"]
    d = compare(Text(article=FILLER + old), Text(article=FILLER + new))
    assert d.reworded == [Pair("Price | $79", "Price | $64")]


def test_text_that_only_moved_into_or_out_of_a_box():
    d = compare(Text(article=FILLER, around=["Never mix it with bleach."]),
                Text(article=[*FILLER, "Never mix it with bleach."]))
    assert d.verdict == SAME


def test_a_sentence_that_is_cut_up_differently():
    whole = "Heart disease is the leading cause of death in many countries."
    pieces = ["Heart disease is the", "leading cause", "of death in many countries."]
    assert compare(Text(article=[*FILLER, whole]), Text(article=FILLER + pieces)).verdict == SAME
    assert compare(Text(article=FILLER + pieces), Text(article=[*FILLER, whole])).verdict == SAME


def test_a_sentence_that_got_shorter_is_a_change():
    old, new = "It brings in more traffic to my site.", "It brings in more traffic."
    assert diff(old, new).reworded == [Pair(old, new)]


def test_a_rewrite():
    d = compare(Text(article=FILLER), Text(article=[f"Completely fresh writing on topic {i} here." for i in "abcdefg"]))
    assert d.verdict == CHANGED and d.new_share > 0.8 and d.kept == 0


def test_links_ignore_tracking_and_www():
    d = compare(Text(links=["https://www.example.com/a?utm_source=x", "http://example.org/old"]),
                Text(links=["http://example.com/a/", "https://example.org/new"]))
    assert (d.links_new, d.links_gone) == (["https://example.org/new"], ["http://example.org/old"])
    assert d.verdict == SAME


def test_changes_around_the_article_are_counted_apart():
    d = diff("", "", around=["Teaser one about lamps", "Posted 3 days ago"])
    assert (d.verdict, d.around) == (SAME, [Pair("", "Teaser one about lamps")])


@pytest.mark.parametrize("old, new", [
    (["Arlo | ✓"], ["Arlo | ✗"]),
    (["Model 1 | 20 euros"], ["Model | 120 euros"]),
    (["Support ends on March 3, 2028."], ["Support ends on June 30, 2026."]),
])
def test_a_changed_fact_with_little_around_it(old, new):
    d = compare(Text(article=FILLER + old), Text(article=FILLER + new))
    assert d.verdict == SMALL and d.new == new and d.gone == old


def test_a_score_and_a_step_number():
    d = compare(Text(article=[*FILLER, "Our score", "9"]), Text(article=[*FILLER, "Our score", "4"]))
    assert d.reworded == [Pair("Our score | 9", "Our score | 4")]


def test_two_plans_that_trade_their_prices():
    old = ["Basic plan", "$10 per month", "Pro plan", "$20 per month"]
    new = ["Basic plan", "$20 per month", "Pro plan", "$10 per month"]
    d = compare(Text(article=FILLER + old), Text(article=FILLER + new))
    assert d.reworded[0] == Pair("Basic plan | $10 per month", "Basic plan | $20 per month") and d.verdict == SMALL


def test_a_card_that_moved_with_its_price_is_no_change():
    old = ["Our prices", "Basic plan", "$10 per month", "Pro plan", "$20 per month"]
    d = compare(Text(article=FILLER + old), Text(article=FILLER + [old[0], *old[3:], *old[1:3]]))
    assert d.verdict == SAME and d.moved == 2


def test_a_lone_date_that_goes_is_listed():
    d = compare(Text(article=[*FILLER, "March 3, 2027"]), Text(article=FILLER))
    assert (d.verdict, d.dates_only) == (SAME, [Pair("March 3, 2027", "")])


def test_what_may_belong_to_the_article_is_not_called_the_same():
    d = compare(Text(article=FILLER, doubt=["Recommended"]), Text(article=FILLER, doubt=["Not recommended"]))
    assert (d.verdict, d.doubt) == (PERHAPS, [Pair("Recommended", "Not recommended")])


@pytest.mark.parametrize("words, verdict", [(4, SMALL), (6, CHANGED)])
def test_the_line_between_small_and_changed_is_five_percent(words, verdict):
    base = [f"word{i:03}" for i in range(100)]
    base = [re.sub(r"\d", lambda m: "abcdefghij"[int(m[0])], w) for w in base]
    extra = " ".join("mnopqr"[:words])
    more = compare(Text(article=base), Text(article=[*base, extra]))
    less = compare(Text(article=[*base, extra]), Text(article=base))
    assert (more.verdict, less.verdict) == (verdict, verdict)
    assert less.gone_share == pytest.approx(words / (100 + words))


def test_the_address_of_a_link_is_more_than_its_path():
    d = compare(Text(links=["https://video.example/watch?v=aaa"]), Text(links=["https://video.example/watch?v=bbb"]))
    assert d.links_new == ["https://video.example/watch?v=bbb"]


def test_a_long_table_does_not_take_minutes():
    old, new = ([f"Lamp {i} | {i * k} euros | in stock" for i in range(100, 1300)] for k in (3, 7))
    start = time.monotonic()
    assert len(compare(Text(article=old), Text(article=new)).reworded) > 1000
    assert time.monotonic() - start < 10
