"""doc_import → Docling parse-svc routing with in-process fallback (atlas #648).

Pure unit tests: markdown passes through untouched; PDF/Word route to parse-svc when configured, and fall
back to the local pypdf/python-docx parser when the service is unset, unreachable, or declines the file."""

from app.services import doc_import
from app.core.config import settings


class _Resp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class _FakeClient:
    """Stand-in for httpx.Client(...) as a context manager, returning a scripted response."""
    scripted = None  # set per-test

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, **kwargs):
        _FakeClient.last = {"url": url, **kwargs}
        return _FakeClient.scripted


def test_markdown_passes_through_without_service(monkeypatch):
    monkeypatch.setattr(settings, "PARSE_SVC_URL", "http://parse.invalid")
    called = {"n": 0}
    monkeypatch.setattr(doc_import, "_parse_via_service", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    title, md = doc_import.parse_to_markdown("Ideas.md", b"# Returns Flow\n\nCustomers return items.")
    assert title == "Returns Flow" and "Customers return items." in md
    assert called["n"] == 0                       # .md never routes to the service


def test_pdf_uses_service_markdown_when_configured(monkeypatch):
    monkeypatch.setattr(doc_import, "_parse_via_service",
                        lambda fn, content, ct: "# Fulfilment Spec\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    title, md = doc_import.parse_to_markdown("spec.pdf", b"%PDF-1.7 ...")
    assert title == "Fulfilment Spec"
    assert "| a | b |" in md                      # Docling table fidelity flowed through


def test_pdf_falls_back_to_local_when_service_returns_none(monkeypatch):
    monkeypatch.setattr(doc_import, "_parse_via_service", lambda *a, **k: None)
    monkeypatch.setattr(doc_import, "_parse_pdf", lambda content: "local pypdf text")
    title, md = doc_import.parse_to_markdown("spec.pdf", b"%PDF-1.7 ...")
    assert md == "local pypdf text"               # graceful fallback, never a hard failure


def test_parse_via_service_unset_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "PARSE_SVC_URL", None)
    assert doc_import._parse_via_service("x.pdf", b"..", None) is None


def test_parse_via_service_success(monkeypatch):
    monkeypatch.setattr(settings, "PARSE_SVC_URL", "http://parse.internal")
    monkeypatch.setattr(settings, "PARSE_SVC_TOKEN", "tok")
    _FakeClient.scripted = _Resp(200, {"title": "Doc", "markdown": "# Doc\n\nbody", "chars": 11})
    import httpx
    monkeypatch.setattr(httpx, "Client", _FakeClient)
    out = doc_import._parse_via_service("d.pdf", b"..", "application/pdf")
    assert out == "# Doc\n\nbody"
    assert _FakeClient.last["url"].endswith("/parse")
    assert _FakeClient.last["headers"]["X-Internal-Token"] == "tok"


def test_parse_via_service_declined_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "PARSE_SVC_URL", "http://parse.internal")
    _FakeClient.scripted = _Resp(415, {"detail": "no extractable text"})
    import httpx
    monkeypatch.setattr(httpx, "Client", _FakeClient)
    assert doc_import._parse_via_service("scan.pdf", b"..", None) is None   # 415 → caller falls back
