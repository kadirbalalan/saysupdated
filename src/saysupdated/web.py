"""Fetch the live page and its copies in the Internet Archive."""
from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import date

from . import __version__

AGENT = f"saysupdated/{__version__} (+https://github.com/kadirbalalan/saysupdated)"
ARCHIVE = "https://web.archive.org"
_MAX_BYTES = 15_000_000
_TOO_BIG = "more than 15 MB"
_TRIES = 4  # for the archive, with 5, 10 and 20 seconds in between


class FetchError(Exception):
    """The page could not be read. The message is written for the person at the keyboard."""


class Refused(FetchError):
    """The server answered, and the answer is no."""


@dataclass(frozen=True)
class Copy:
    stamp: str  # 20261014093000
    url: str

    @property
    def day(self) -> date:
        return date(int(self.stamp[:4]), int(self.stamp[4:6]), int(self.stamp[6:8]))

    @property
    def link(self) -> str:
        return f"{ARCHIVE}/web/{self.stamp}/{self.url}"


class Web:
    """One request at a time, and a pause between requests to the archive: it is a library, not a CDN."""

    def __init__(self, timeout: float = 45, pause: float = 1.5, say=lambda text: None):
        self.timeout, self.pause, self.say = timeout, pause, say
        self._last = 0.0

    def live(self, url: str) -> tuple[str, str]:
        """The page as it is now, and the address it was found at after any redirects."""
        return self._get(url, tries=2)

    def copies(self, url: str, first: date) -> list[Copy]:
        """One copy a day since `first`, oldest first."""
        query = urllib.parse.urlencode({
            "url": url, "output": "json", "fl": "timestamp", "from": first.strftime("%Y%m%d"),
            "collapse": "timestamp:8"}) + "&filter=statuscode:200&filter=mimetype:text/html"
        self.say("asking the Internet Archive for copies")
        try:
            rows = self._archive(f"{ARCHIVE}/cdx/search/cdx?{query}")[0].strip()
        except Refused:
            raise FetchError("the Internet Archive does not give out copies of this site") from None
        try:
            copies = [Copy(str(row[0]), url) for row in json.loads(rows or "[]")[1:]]
            assert all(re.fullmatch(r"\d{14}", c.stamp) and c.day for c in copies)
            return copies
        except (ValueError, TypeError, LookupError, AssertionError):
            raise FetchError("the Internet Archive sent something else instead of its list of copies, which happens "
                             "when it is down. Try again later") from None

    def copy(self, copy: Copy) -> tuple[str, Copy]:
        """The page as it was archived, without the banner and the rewritten links, and the copy it really is: the
        archive may pass on a request to the copy of another day."""
        self.say(f"reading the copy of {copy.day}")
        html, address = self._archive(f"{ARCHIVE}/web/{copy.stamp}id_/{copy.url}")
        found = re.search(r"/web/(\d{14})(?:id_)?/", address)
        return html, Copy(found[1], copy.url) if found else copy

    def _read(self, response: http.client.HTTPResponse) -> bytes:
        """The whole body or an error: half a page would look like a page that lost half of its text."""
        body, end = b"", time.monotonic() + 3 * self.timeout
        while chunk := response.read1(1 << 20):
            body += chunk
            if len(body) > _MAX_BYTES:
                raise Refused(_TOO_BIG)
            if time.monotonic() > end:
                raise OSError("the page arrives too slowly")
        announced = response.headers.get("Content-Length", "")
        if announced.isdigit() and len(body) < int(announced):
            raise OSError("only a part of the page arrived")
        return body

    def _archive(self, url: str) -> tuple[str, str]:
        time.sleep(max(0.0, self._last + self.pause - time.monotonic()))
        try:
            return self._get(url, tries=_TRIES, wait=5)
        except Refused:
            raise
        except FetchError as error:
            raise FetchError(f"the Internet Archive is busy or down ({error}, asked {_TRIES} times). That says nothing "
                             "about your page; try again in a few minutes") from None
        finally:
            self._last = time.monotonic()

    def _get(self, url: str, tries: int, wait: float = 1) -> tuple[str, str]:
        reason = ""
        try:
            request = urllib.request.Request(plain_address(url), headers={
                "User-Agent": AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5", "Accept-Encoding": "gzip"})
        except ValueError:
            raise FetchError("this is not a valid address") from None
        for attempt in range(tries):
            if attempt:
                pause = wait * 2 ** (attempt - 1)
                self.say(f"no answer ({reason}), trying again in {pause:g} seconds ({attempt + 1} of {tries})")
                time.sleep(pause)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = _unpack(self._read(response))
                    return decode(body, response.headers.get_content_charset()), response.url
            except urllib.error.HTTPError as error:
                reason = f"HTTP {error.code}"
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise Refused(reason) from None
            except http.client.InvalidURL:
                raise FetchError("this is not a valid address") from None
            except (OSError, zlib.error, http.client.HTTPException) as error:
                cause = getattr(error, "reason", error)
                reason = (getattr(cause, "strerror", None) or str(cause) or type(cause).__name__).lower()
        raise FetchError(reason)


def plain_address(url: str) -> str:
    """The address in the letters that HTTP allows: https://example.com/köln becomes https://example.com/k%C3%B6ln."""
    parts = urllib.parse.urlsplit(url.strip())
    host = parts.hostname or ""
    if not host or re.search(r"[\s/\\]", host):
        raise ValueError(url)
    if not host.isascii():
        host = host.encode("idna").decode()
    port = f":{parts.port}" if parts.port else ""
    host = f"[{host}]" if ":" in host else host
    path, query = (urllib.parse.quote(p, safe="/:;,@!$&'()*+=~%?[]|") for p in (parts.path, parts.query))
    return urllib.parse.urlunsplit((parts.scheme.lower(), host + port, path or "/", query, ""))


def _unpack(body: bytes) -> bytes:
    # The archive replays some pages packed without saying so in the headers.
    if body[:2] != b"\x1f\x8b":
        return body
    unpacker = zlib.decompressobj(31)
    out = unpacker.decompress(body, _MAX_BYTES + 1)
    if len(out) > _MAX_BYTES:
        raise Refused(_TOO_BIG)
    if not unpacker.eof:
        raise OSError("only a part of the page arrived")
    return out


def decode(body: bytes, charset: str | None = None) -> str:
    declared = re.search(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?([\w-]+)", body[:4096], re.I)
    names = [n.lower() for n in (charset, declared and declared[1].decode("ascii", "replace"), "utf-8") if n]
    # Browsers read these as their larger relatives, because that is what the pages mean.
    names = [{"iso-8859-1": "cp1252", "latin-1": "cp1252", "us-ascii": "cp1252", "gb2312": "gb18030", "gbk": "gb18030",
              "shift_jis": "cp932", "euc-kr": "cp949"}.get(n, n) for n in names]
    readings = []
    for name in dict.fromkeys(names):
        try:
            return body.decode(name)
        except UnicodeDecodeError:
            readings.append(body.decode(name, "replace"))
        except (LookupError, UnicodeError):
            continue
    # One bad byte does not make it another alphabet.
    best = min(readings, key=lambda text: text.count("\ufffd"))
    return best if best.count("\ufffd") <= len(best) / 200 else body.decode("cp1252", "replace")
