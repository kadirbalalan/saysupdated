"""Fetch the live page and its copies in the Internet Archive."""
from __future__ import annotations

import gzip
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
            rows = self._archive(f"{ARCHIVE}/cdx/search/cdx?{query}").strip()
        except Refused:
            raise FetchError("the Internet Archive does not give out copies of this site") from None
        try:
            return [Copy(row[0], url) for row in json.loads(rows or "[]")[1:]]
        except ValueError:
            raise FetchError("the Internet Archive sent something that is not a list of copies") from None

    def copy(self, copy: Copy) -> str:
        """The page as it was archived, without the banner and the rewritten links."""
        self.say(f"reading the copy of {copy.day}")
        return self._archive(f"{ARCHIVE}/web/{copy.stamp}id_/{copy.url}")

    def _archive(self, url: str) -> str:
        time.sleep(max(0.0, self._last + self.pause - time.monotonic()))
        try:
            return self._get(url, tries=4, wait=5)[0]
        except Refused:
            raise
        except FetchError as error:
            raise FetchError(f"the Internet Archive did not answer ({error}). It is often busy; try again in a few "
                             "minutes") from None
        finally:
            self._last = time.monotonic()

    def _get(self, url: str, tries: int, wait: float = 1) -> tuple[str, str]:
        reason = ""
        for attempt in range(tries):
            if attempt:
                time.sleep(wait * 2 ** (attempt - 1))
            request = urllib.request.Request(url, headers={
                "User-Agent": AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5", "Accept-Encoding": "gzip"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = _unpack(response.read(_MAX_BYTES))
                    return decode(body, response.headers.get_content_charset()), response.url
            except urllib.error.HTTPError as error:
                reason = f"HTTP {error.code}"
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise Refused(reason) from None
            except (OSError, EOFError, zlib.error) as error:
                reason = str(getattr(error, "reason", error)) or type(error).__name__
        raise FetchError(reason)


def _unpack(body: bytes) -> bytes:
    # The archive replays some pages packed without saying so in the headers.
    return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body


def decode(body: bytes, charset: str | None = None) -> str:
    declared = re.search(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?([\w-]+)", body[:4096], re.I)
    for name in (charset, declared and declared[1].decode("ascii", "replace"), "utf-8"):
        try:
            if name:
                return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("cp1252", "replace")
