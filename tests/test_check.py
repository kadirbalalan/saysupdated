"""The whole way from an address to an answer, with an archive made of a few strings."""
from datetime import date

import pytest

from saysupdated.check import check_files, check_url
from saysupdated.compare import CHANGED, SAME, SMALL
from saysupdated.web import Copy, FetchError, Refused

URL = "https://example.com/guide"
TODAY = date(2026, 12, 22)
BODY = " ".join(f"This is sentence {w} of a guide that nobody has touched for a very long time." for w in
                "one two three four five six seven eight nine ten eleven twelve".split())
OTHER = " ".join(f"Entirely new writing on point {w}, with fresh facts and other words." for w in
                 "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu".split())
WALL = "<title>Before you continue</title><p>We value your privacy. Accept all cookies?</p>"


def page(updated, body=BODY, title="A guide to lamps", head=""):
    return f"<head>{head}</head><h1>{title}</h1><p>Updated {updated}</p><p>{body}</p>"


class Archive:
    """Stands in for Web. `pages` maps a day to the HTML that was archived on it."""

    def __init__(self, live, pages, address=URL, filed_under=URL):
        self.page, self.pages, self.address, self.filed_under = live, pages, address, filed_under
        self.opened = []

    def live(self, url):
        if isinstance(self.page, Exception):
            raise self.page
        return self.page, self.address

    def copies(self, url, first):
        days = sorted(d for d in self.pages if d >= first.isoformat()) if url == self.filed_under else []
        return [Copy(d.replace("-", "") + "120000", url) for d in days]

    def copy(self, copy):
        self.opened.append(copy.day.isoformat())
        found = self.pages[copy.day.isoformat()]
        if isinstance(found, Exception):
            raise found
        return found if isinstance(found, tuple) else (found, copy)


def check(live, pages, since=None, **more):
    return check_url(URL, Archive(live, pages, **more), since, TODAY)


def test_only_the_date_moved():
    r = check(page("2026-12-01"), {"2026-05-01": page("2026-03-01"), "2026-11-20": page("2026-03-01"),
                                   "2026-12-10": page("2026-12-01")})
    assert r.verdict == SAME and r.before.copy.day == date(2026, 11, 20)
    assert r.earlier.copy.day == date(2026, 5, 1) and r.earlier_difference.verdict == SAME


def test_a_rewrite():
    r = check(page("2026-12-01", OTHER), {"2026-11-20": page("2026-03-01")})
    assert r.verdict == CHANGED


def test_an_honest_writer_whose_date_moved_days_after_the_edit():
    """Rewritten on 10 November, archived on the 12th, dated the 15th: "no change" alone would be an accusation."""
    pages = {"2026-10-01": page("2026-03-01"), "2026-11-12": page("2026-03-01", OTHER)}
    r = check(page("2026-11-15", OTHER), pages)
    assert r.verdict == SAME and r.before.copy.day == date(2026, 11, 12)
    assert r.earlier.copy.day == date(2026, 10, 1) and r.earlier_difference.verdict == CHANGED


def test_the_date_is_set_late_or_in_another_time_zone():
    """The copy of 3 December still shows the older date, so it is closer to the change than the one of November."""
    r = check(page("2026-12-01", OTHER), {"2026-11-01": page("2026-03-01"), "2026-12-03": page("2026-03-01")})
    assert r.before.copy.day == date(2026, 12, 3)


def test_a_cookie_wall_in_the_archive_is_not_a_rewrite():
    r = check(page("2026-12-01"), {"2026-11-20": WALL})
    assert r.verdict == "can't tell" and "cookie wall" in r.cannot_tell


def test_the_copy_before_the_cookie_wall_is_used():
    r = check(page("2026-12-01"), {"2026-10-20": page("2026-03-01"), "2026-11-20": WALL})
    assert r.verdict == SAME and r.before.copy.day == date(2026, 10, 20)


def test_another_page_at_the_same_address():
    r = check(page("2026-12-01"), {"2026-11-20": page("2026-03-01", OTHER, title="Parking near the arena")})
    assert "different page" in r.cannot_tell


def test_one_price_in_a_table():
    row = "<table><tr><td>Arlo 3</td><td>{} euros</td></tr></table>".format
    r = check(page("2026-12-01") + row(79), {"2026-11-20": page("2026-03-01") + row(64)})
    assert r.verdict == SMALL and r.difference.reworded[0].new == "Arlo 3 | 79 euros"


@pytest.mark.parametrize("live, pages, says", [
    (page("2026-12-01"), {}, "no copy of this page"),
    (page("2026-12-01"), {"2026-12-05": page("2026-12-01")}, "not before 2026-12-01"),
    (f"<h1>A guide</h1><p>{BODY}</p>", {"2026-11-20": page("2026-03-01")}, "does not say when it was updated"),
    (Refused("HTTP 403"), {}, "refused the request (HTTP 403)"),
    (FetchError("timed out"), {}, "could not be reached (timed out)"),
])
def test_no_answer_without_a_reason(live, pages, says):
    r = check(live, pages)
    assert r.verdict == "can't tell" and says in r.cannot_tell


def test_since_replaces_the_date_on_the_page():
    pages = {"2026-05-01": page("2026-03-01", OTHER), "2026-11-20": page("2026-03-01")}
    r = check(f"<h1>A guide to lamps</h1><p>{BODY}</p>", pages, since=date(2026, 6, 1))
    assert r.before.copy.day == date(2026, 5, 1) and r.verdict == CHANGED


def test_a_site_that_refuses_is_read_from_its_newest_copy():
    r = check(Refused("HTTP 403"), {"2026-10-20": page("2026-03-01"), "2026-12-10": page("2026-12-01")})
    assert r.verdict == SAME and r.now.copy.day == date(2026, 12, 10) and "stands for the page" in r.notes[0]


def test_the_page_has_moved():
    new = "https://example.com/guides/lamps"
    pages = {"2026-11-20": page("2026-03-01")}
    assert check(page("2026-12-01"), pages, address=new, filed_under=new).verdict == SAME
    assert check(page("2026-12-01"), pages, address=new, filed_under=URL).verdict == SAME
    canonical = f'<link rel="canonical" href="{new}">'
    assert check(page("2026-12-01", head=canonical), pages, filed_under=new).verdict == SAME


def test_a_canonical_address_on_another_site_is_not_followed():
    other = "https://elsewhere.example/guide"
    live = page("2026-12-01", head=f'<link rel="canonical" href="{other}">')
    r = check(live, {"2026-11-20": page("2026-03-01")}, filed_under=other)
    assert "no copy" in r.cannot_tell


def test_a_date_that_moves_by_itself():
    r = check(page("2026-12-22"), {"2026-12-15": page("2026-12-15"), "2026-12-18": page("2026-12-18")})
    assert r.verdict == SAME and any("move by itself" in n for n in r.notes)


def test_few_copies_are_opened():
    pages = {f"2026-{m:02}-{d:02}": page("2026-03-01") for m in range(4, 12) for d in range(1, 28)}
    archive = Archive(page("2026-12-01"), pages | {"2026-12-05": page("2026-12-01")})
    assert check_url(URL, archive, None, TODAY).verdict == SAME
    assert len(archive.opened) == 3


@pytest.mark.parametrize("pages", [
    {"2026-11-12": page("2026-03-01", OTHER)},
    {"2026-11-12": page("2026-03-01", OTHER), "2026-10-01": WALL},
    {"2026-11-12": page("2026-03-01", OTHER), "2026-10-20": page("2026-03-01", OTHER)},
])
def test_no_bare_verdict_if_an_earlier_edit_cannot_be_ruled_out(pages):
    r = check(page("2026-11-15", OTHER), pages)
    assert r.verdict == SAME and "could not be ruled out" in r.notes[-1]


@pytest.mark.parametrize("pages", [
    {"2026-10-20": page("2026-03-01")},
    {"2026-10-01": WALL, "2026-09-01": page("2026-03-01")},
    {"2026-10-01": Refused("HTTP 404"), "2026-09-01": page("2026-03-01")},
])
def test_the_earlier_edit_is_found_in_another_copy(pages):
    r = check(page("2026-11-15", OTHER), {"2026-11-12": page("2026-03-01", OTHER), **pages})
    assert r.earlier_difference.verdict == CHANGED and not r.notes


def test_an_older_copy_that_is_thirty_days_apart_is_preferred():
    days = ("2026-10-11", "2026-10-12", "2026-10-13", "2026-11-11")
    assert check(page("2026-11-15"), {d: page("2026-03-01") for d in days}).earlier.copy.day == date(2026, 10, 12)


def test_after_a_small_edit_an_older_copy_is_opened_too():
    pages = {"2026-10-01": page("2026-03-01", OTHER), "2026-11-12": page("2026-03-01")}
    r = check(page("2026-11-15", BODY + " One sentence more."), pages)
    assert r.verdict == SMALL and r.earlier_difference.verdict == CHANGED


def test_a_copy_that_is_listed_and_missing():
    r = check(page("2026-12-01"), {"2026-10-20": page("2026-03-01"), "2026-11-20": Refused("HTTP 404")})
    assert r.verdict == SAME and r.before.copy.day == date(2026, 10, 20)


def test_a_long_consent_form_is_not_a_rewrite():
    wall = page("2026-03-01", OTHER, title="Before you read our guide")
    assert check(page("2026-12-01"), {"2026-10-20": page("2026-03-01"), "2026-11-20": wall}).verdict == SAME
    assert "consent form" in check(page("2026-12-01"), {"2026-11-20": wall}).cannot_tell


def test_a_page_that_is_mostly_a_cookie_wall_has_too_few_words():
    assert "words" in check_files_words(100) and not check_files_words(130)


def check_files_words(n):
    html = f"<h1>A guide</h1><p>{' '.join(['word'] * (n - 2))}</p>"
    return check_files(html, html).cannot_tell


def test_the_last_copy_with_the_older_date_among_many():
    late = {f"2026-12-{d:02}": page("2026-03-01") for d in range(2, 20)}
    r = check(page("2026-12-01"), {"2026-10-01": page("2026-03-01"), **late, "2026-12-20": page("2026-12-01")})
    assert r.before.copy.day == date(2026, 12, 19)


def test_a_date_that_moves_by_itself_on_a_site_that_refuses():
    r = check(Refused("HTTP 403"), {"2026-12-15": page("2026-12-15"), "2026-12-18": page("2026-12-18")})
    assert any("move by itself" in n for n in r.notes)


def test_a_date_in_the_future_and_whose_it_is():
    pages = {"2026-11-20": page("2026-03-01")}
    assert "the date you gave, 2030-01-01," in check(page("2026-12-01"), pages, since=date(2030, 1, 1)).notes[0]
    assert "the date on the page, 2030-01-01," in check(page("2030-01-01"), pages).notes[0]


def test_a_page_without_a_bottom():
    assert "nested" in check_files("<div>" * 5000 + BODY, BODY).cannot_tell


def test_an_edit_that_had_its_own_date_is_no_excuse():
    """Rewritten and dated 1 November. On 1 December only the date moved."""
    pages = {"2026-10-01": page("2026-03-01"), "2026-11-20": page("2026-11-01", OTHER)}
    r = check(page("2026-12-01", OTHER), pages)
    assert r.verdict == SAME and r.earlier is None and "could not be ruled out" in r.notes[-1]


def test_a_rewrite_of_today_is_not_a_date_that_moves_by_itself():
    r = check(page("2026-12-22", OTHER), {"2026-03-01": page("2026-03-01")})
    assert r.verdict == CHANGED and not r.notes


def test_two_weeks_are_not_a_date_that_moves_by_itself():
    r = check(page("2026-12-01"), {"2026-11-20": page("2026-11-20")})
    assert not any("by itself" in n for n in r.notes)


def test_the_front_page_is_not_the_article():
    pages = {"2026-11-20": page("2026-03-01")}
    assert "front page" in check(page("2026-12-01"), pages, address="https://example.com/").cannot_tell
    head = '<link rel="canonical" href="https://example.com/">'
    assert check(page("2026-12-01", head=head), pages).verdict == SAME


def test_one_copy_that_does_not_arrive_and_two():
    good, bad = page("2026-03-01"), FetchError("only a part of the page arrived")
    assert check(page("2026-12-01"), {"2026-10-20": good, "2026-11-20": bad}).verdict == SAME
    assert "only a part" in check(page("2026-12-01"), {"2026-10-20": bad, "2026-11-20": bad}).cannot_tell


def test_since_looks_at_the_copy_that_really_came():
    sent = (page("2026-03-01"), Copy("20261210000000", URL))
    r = check(page("2026-12-01"), {"2026-05-01": page("2026-03-01"), "2026-05-20": sent}, since=date(2026, 6, 1))
    assert r.before.copy.day == date(2026, 5, 1)


def test_a_date_in_the_future_does_not_open_the_future():
    asked = []

    class Asked(Archive):
        def copies(self, url, first):
            asked.append(first)
            return super().copies(url, first)
    check_url(URL, Asked(page("2040-01-01"), {"2026-11-20": page("2026-03-01")}), None, TODAY)
    assert asked[0].year == 2024
