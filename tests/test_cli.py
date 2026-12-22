import json
import os
import re
import subprocess
import sys

import pytest

from saysupdated import cli
from saysupdated.cli import main
from saysupdated.web import FetchError
from tests.test_check import BODY, OTHER, URL, Archive, page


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


def test_a_small_edit_is_printed_in_full(capsys, tmp_path):
    for name, price in (("a", 30), ("b", 60)):
        lamps = "alpha beta gamma delta eta mu nu".split()
        rows = "".join(f"<p>Lamp {w} costs {price} euros at the moment.</p>" for w in lamps)
        (tmp_path / name).write_text(page("2026-03-01", (BODY + " ") * 9) + rows)
    out = run(capsys, "--files", str(tmp_path / "a"), str(tmp_path / "b"))[1]
    assert "SMALL EDIT" in out and "reworded (7)" in out and "--all" not in out


def test_what_differs_outside_the_article_is_printed(capsys, tmp_path):
    for name, n in (("a", 12), ("b", 3)):
        (tmp_path / name).write_text(page("2026-03-01") + f"<footer>Based on {n} lamps.</footer>")
    out = run(capsys, "--files", str(tmp_path / "a"), str(tmp_path / "b"))[1]
    assert "NO TEXT CHANGE FOUND" in out and "- Based on 12 lamps." in out and "+ Based on 3 lamps." in out


def test_ctrl_c(monkeypatch, capsys):
    def stop(*_):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "check_url", stop)
    assert main([URL]) == 130 and capsys.readouterr().err == "stopped\n"


def test_an_address_in_capitals(capsys, archive):
    archive(page("2026-12-01"), {"2026-11-20": page("2026-03-01")})
    assert run(capsys, "HTTPS://EXAMPLE.COM/guide")[0] in (0, 3)


def test_a_terminal_without_unicode():
    done = subprocess.run([sys.executable, "-m", "saysupdated", "--demo"], capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "ascii"})
    assert done.returncode == 0 and b"SMALL EDIT" in done.stdout


def test_the_terminal_is_not_steered_by_a_link_or_a_reason(capsys, archive):
    archive(FetchError("\x1b[2Jgone\x9b"), {})
    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", run(capsys, URL)[1])


def test_a_reader_that_stops_reading():
    done = subprocess.run(f"{sys.executable} -m saysupdated --demo | true", shell=True, capture_output=True)
    assert done.stderr == b""


def test_an_edit_before_the_date_is_told_with_its_link(capsys, archive):
    longer = page("2026-03-01", BODY + " This is one more.")
    archive(page("2026-11-15"), {"2026-10-01": longer, "2026-11-12": page("2026-03-01")})
    out = run(capsys, URL)[1]
    assert "of the old ones went" in out.replace("\n", " ") and "web/20261001120000/" in out


def test_an_address_with_another_address_in_it(capsys, archive):
    archive(page("2026-12-01"), {})
    assert run(capsys, "example.com/?u=http://x.org")[0] == 3
