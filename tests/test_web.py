import gzip
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from saysupdated import web
from saysupdated.web import Copy, FetchError, Refused, Web, decode, plain_address


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            status, body, headers = answers.pop(0) if answers else (200, b"ok", {})
            self.send_response(status)
            for name, value in {"Content-Length": str(len(body)), **headers}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    answers, seen = [], []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.answers, httpd.seen, httpd.address = answers, seen, f"http://127.0.0.1:{httpd.server_port}"
    monkeypatch.setattr(web, "ARCHIVE", httpd.address)
    monkeypatch.setattr(web.time, "sleep", lambda s: None)
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def test_a_busy_archive_is_asked_again(server):
    server.answers += [(503, b"", {}), (429, b"", {}), (200, b'[["timestamp"],["20261120120000"]]', {})]
    copies = Web().copies("https://example.com/a?b=c&d", date(2026, 1, 1))
    assert [c.day for c in copies] == [date(2026, 11, 20)] and len(server.seen) == 3
    assert "url=https%3A%2F%2Fexample.com%2Fa%3Fb%3Dc%26d&" in server.seen[0]


def test_a_no_is_not_asked_again(server):
    server.answers += [(403, b"", {})]
    with pytest.raises(FetchError, match="does not give out copies"):
        Web().copies("https://example.com/", date(2026, 1, 1))
    assert len(server.seen) == 1


def test_an_archive_that_stays_down(server):
    """The person waits for half a minute, so say why, and say that it is not the page's fault."""
    server.answers += [(503, b"", {})] * 9
    said = []
    message = r"busy or down \(HTTP 503, asked 4 times\)\. That says nothing about your page"
    with pytest.raises(FetchError, match=message):
        Web(say=said.append).copies("https://example.com/", date(2026, 1, 1))
    assert len(server.seen) == 4 and len(said) == 4
    assert said[1].startswith("no answer (HTTP 503), trying again in ") and said[1].endswith("(2 of 4)")


def test_the_address_after_a_redirect(server):
    server.answers += [(301, b"", {"Location": "/new"}), (200, b"moved", {})]
    assert Web().live(server.address + "/old") == ("moved", server.address + "/new")


def test_refused(server):
    server.answers += [(403, b"", {})]
    with pytest.raises(Refused, match="HTTP 403"):
        Web().live(server.address)


def test_packed_without_a_header(server):
    server.answers += [(200, gzip.compress("café".encode()), {})]
    assert Web().live(server.address)[0] == "café"


@pytest.mark.parametrize("body, charset", [
    ("Straße".encode("latin-1"), "iso-8859-1"), ('<meta charset="iso-8859-1">Straße'.encode("latin-1"), None),
    ("Straße".encode(), None), ("Straße".encode("latin-1"), None), ("Straße".encode(), "no-such-charset"),
    ("Straße".encode(), "undefined"),
])
def test_decoding(body, charset):
    assert decode(body, charset).endswith("Straße")


def test_copies_are_asked_for_as_they_were_and_named_for_what_they_are(server):
    copy = Copy("20261120120000", "https://example.com/a")
    server.answers += [(302, b"", {"Location": "/web/20250105080000id_/https://example.com/a"}), (200, b"old", {})]
    assert Web().copy(copy) == ("old", Copy("20250105080000", copy.url))
    assert server.seen[0] == "/web/20261120120000id_/https://example.com/a"


def test_only_good_copies_and_one_a_day_are_asked_for(server):
    server.answers += [(200, b"[]", {})]
    assert Web().copies("https://example.com/", date(2026, 1, 1)) == []
    assert all(x in server.seen[0] for x in ("collapse=timestamp%3A8&", "filter=statuscode:200", "from=20260101"))


@pytest.mark.parametrize("answer", [b'{"error": "x"}', b"5", b'[["timestamp"], []]', b'[["timestamp"], ["2026"]]',
                                    b'[["timestamp"], ["20261340000000"]]', b"<html>"])
def test_a_list_of_copies_that_is_none(server, answer):
    server.answers += [(200, answer, {})]
    with pytest.raises(FetchError, match="instead of its list of copies"):
        Web().copies("https://example.com/", date(2026, 1, 1))


def test_half_a_page_is_no_page(server):
    server.answers += [(200, b"half", {"Content-Length": "8"})] * 2
    with pytest.raises(FetchError, match="only a part"):
        Web().live(server.address)


def test_a_long_page_is_read_whole_and_a_huge_one_is_refused(server, monkeypatch):
    server.answers += [(200, b"x" * 900_000, {}), (200, b"x" * 900_000, {}), (200, gzip.compress(b"x" * 900_000), {})]
    assert len(Web().live(server.address)[0]) == 900_000
    monkeypatch.setattr(web, "_MAX_BYTES", 800_000)
    for _ in range(2):
        with pytest.raises(Refused, match="more than 15 MB"):
            Web().live(server.address)


@pytest.mark.parametrize("given, plain", [
    ("https://example.com/köln?q=ä b", "https://example.com/k%C3%B6ln?q=%C3%A4%20b"),
    ("HTTPS://bücher.example/a%20b", "https://xn--bcher-kva.example/a%20b"),
    ("http://[::1]:8000", "http://[::1]:8000/"),
])
def test_addresses_in_other_letters(given, plain):
    assert plain_address(given) == plain


@pytest.mark.parametrize("address", ["https://", "http://example.com:port/", "http://[::1/", "https://a b.com/"])
def test_addresses_that_are_none(address):
    with pytest.raises(FetchError, match="not a valid address"):
        Web().live(address)


def test_a_pause_between_two_questions_to_the_archive(server, monkeypatch):
    slept = []
    monkeypatch.setattr(web.time, "sleep", slept.append)
    asker = Web()
    for _ in range(2):
        asker.copy(Copy("20261120120000", "https://example.com/a"))
    assert 1 < slept[-1] <= 1.5


@pytest.mark.parametrize("body, charset, text", [
    ("<p>für Büros</p>".encode() + b"\xff", "utf-8", "<p>für Büros</p>\ufffd"),
    (b"\x93a\x94 \x80", "iso-8859-1", "“a” €"),
    ("朱镕基".encode("gbk"), "gb2312", "朱镕基"),
])
def test_what_browsers_forgive(body, charset, text):
    assert decode(body.ljust(300), charset).strip() == text
