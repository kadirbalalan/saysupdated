import gzip
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from saysupdated import web
from saysupdated.web import FetchError, Refused, Web, decode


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
    server.answers += [(503, b"", {})] * 9
    with pytest.raises(FetchError, match="did not answer"):
        Web().copies("https://example.com/", date(2026, 1, 1))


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
])
def test_decoding(body, charset):
    assert decode(body, charset).endswith("Straße")
