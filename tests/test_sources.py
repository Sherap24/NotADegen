"""Download retries (no network: the opener is replaced)."""

import io
import urllib.error
import urllib.request

import pytest

from notadegen.ingest import sources

REQ = urllib.request.Request("https://example.com/file.txt")


def _serve(monkeypatch, *replies):
    queue, waits = list(replies), []

    def urlopen(_req, timeout):
        reply = queue.pop(0)
        if isinstance(reply, bytes):
            return io.BytesIO(reply)
        code, headers = reply
        raise urllib.error.HTTPError(REQ.full_url, code, "error", headers, None)

    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(sources.time, "sleep", waits.append)
    return queue, waits


def test_rate_limit_and_server_errors_are_retried(monkeypatch):
    _, waits = _serve(monkeypatch, (429, {"Retry-After": "30"}), (503, {}), b"data")
    assert sources._fetch(REQ) == b"data"
    assert waits == [30, 10]


def test_persistent_rate_limit_is_raised(monkeypatch):
    queue, waits = _serve(monkeypatch, *[(429, {})] * 6)
    with pytest.raises(urllib.error.HTTPError, match="429"):
        sources._fetch(REQ)
    assert len(queue) == 1 and waits == [5, 10, 20, 40]


def test_missing_file_is_not_retried(monkeypatch):
    _, waits = _serve(monkeypatch, (404, {}), b"data")
    with pytest.raises(urllib.error.HTTPError, match="404"):
        sources._fetch(REQ)
    assert not waits
