import json

import pytest

from saysupdated import cli
from saysupdated.cli import main
from tests.test_check import OTHER, URL, Archive, page


def run(capsys, *argv):
    code = main(list(argv))
    return code, capsys.readouterr().out


@pytest.fixture
def archive(monkeypatch):
    def use(live, pages):
        monkeypatch.setattr(cli, "Web", lambda say: Archive(live, pages))
    return use


def test_demo_finds_the_one_price(capsys):
    code, out = run(capsys, "--demo")
    assert code == 0 and "SMALL EDIT" in out
    assert "- Arlo 3 | 64 euros" in out and "+ Arlo 3 | 79 euros" in out
    assert "only a date or year changed (2)" in out


def test_a_page(capsys, archive):
    archive(page("2026-12-01"), {"2026-10-01": page("2026-03-01"), "2026-11-20": page("2026-03-01")})
    code, out = run(capsys, "example.com/guide")
    assert code == 0
    assert "NO TEXT CHANGE FOUND" in out and "dated 2026-03-01" in out
    assert f"https://web.archive.org/web/20261120120000/{URL}" in out


def test_an_edit_before_the_date_is_told(capsys, archive):
    archive(page("2026-11-15", OTHER), {"2026-10-01": page("2026-03-01"), "2026-11-12": page("2026-03-01", OTHER)})
    out = run(capsys, URL)[1].replace("\n", " ")
    assert "The text did change before that. Between the copies of 2026-10-01 and" in out


def test_cannot_tell(capsys, archive):
    archive(page("2026-12-01"), {})
    code, out = run(capsys, URL)
    assert code == 3 and "CAN'T TELL: the Internet Archive has no copy" in out


def test_json(capsys, archive):
    archive(page("2026-12-01"), {"2026-11-20": page("2026-03-01")})
    data = json.loads(run(capsys, "--json", URL)[1])
    assert data["verdict"] == "no text change found" and data["before"]["archived"] == "2026-11-20"


def test_long_lists_are_cut_and_all_shows_them(capsys, archive):
    archive(page("2026-12-01", OTHER), {"2026-11-20": page("2026-03-01")})
    assert "more (--all)" in run(capsys, URL)[1]
    assert "more (--all)" not in run(capsys, "--all", URL)[1]


def test_no_words_that_accuse(capsys, archive):
    archive(page("2026-12-01"), {"2026-11-20": page("2026-03-01")})
    out = run(capsys, URL)[1].lower()
    assert not any(word in out for word in ("fake", " lie", "cheat", "false", "misleading"))


@pytest.mark.parametrize("argv", [[], ["--demo", URL], ["ftp://example.com"], ["--since", "03/04/2026", URL],
                                  ["--files", "nope.html", "nope.html"]])
def test_mistakes_are_refused(argv):
    with pytest.raises(SystemExit) as stop:
        main(argv)
    assert stop.value.code == 2
