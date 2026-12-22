import pytest

from saysupdated.compare import CHANGED, SAME, SMALL, Pair, compare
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
    assert (d.verdict, d.around) == (SAME, 1)
