"""Offline tests for the document API: access boundary, upload validation and indexing flow."""

import io
import pathlib
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src" / "backend"))
import documents  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def pdf(text="Gifts over 50 USD are not allowed.") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, text)
    c.save()
    return buf.getvalue()


class FakeBlobs:
    def __init__(self):
        self.uploaded = {}

    def list_blobs(self, include=None):
        return [
            SimpleNamespace(name="Policies/HR/Leave-Policy.pdf", metadata={"audience": "staff"}, size=10, last_modified=None),
            SimpleNamespace(name="Restricted/HR/Exec.pdf", metadata={"audience": "executive"}, size=10, last_modified=None),
            SimpleNamespace(name="Policies/untagged.pdf", metadata=None, size=10, last_modified=None),
        ]

    def upload_blob(self, name, data, overwrite, metadata):
        self.uploaded[name] = metadata

    def get_blob_client(self, name):
        raise AssertionError("not used")


@pytest.fixture()
def fake(monkeypatch):
    blobs = FakeBlobs()
    calls = []
    monkeypatch.setattr(documents, "_blobs", lambda: blobs)

    def search(method, path, body=None):
        calls.append((method, path))
        return {}

    monkeypatch.setattr(documents, "_search", search)
    return blobs, calls


def test_list_only_staff_documents(fake):
    docs = client.get("/api/documents").json()["documents"]
    assert [d["file_path"] for d in docs] == ["/Policies/HR/Leave-Policy.pdf"]


def test_list_includes_sharepoint_documents_once(fake, monkeypatch):
    url = "https://x.sharepoint.com/Shared%20Documents/PolicyQA-Test/Visitor.pdf"

    def search(method, path, body=None):
        assert path == "indexes/policies-sp/docs/search"
        return {"value": [{"file_name": "Visitor.pdf", "file_url": url}, {"file_name": "Visitor.pdf", "file_url": url}]}

    monkeypatch.setattr(documents, "_search", search)
    docs = client.get("/api/documents").json()["documents"]
    sp = [d for d in docs if d["source"] == "sharepoint"]
    assert len(sp) == 1 and sp[0]["file_url"] == url and sp[0]["file_path"] == "/Shared Documents/PolicyQA-Test/Visitor.pdf"
    assert [d["source"] for d in docs] == ["blob", "sharepoint"]


def test_list_survives_missing_sharepoint_index(fake, monkeypatch):
    def boom(method, path, body=None):
        raise RuntimeError("404")

    monkeypatch.setattr(documents, "_search", boom)
    docs = client.get("/api/documents").json()["documents"]
    assert [d["file_path"] for d in docs] == ["/Policies/HR/Leave-Policy.pdf"]


@pytest.mark.parametrize("path", ["../secret.pdf", "Policies/../../x.pdf", "a\\b.pdf"])
def test_download_rejects_traversal(fake, path):
    assert client.get("/api/documents/file", params={"path": path}).status_code == 404


def test_upload_stores_blob_and_starts_indexer(fake):
    blobs, calls = fake
    r = client.post("/api/documents", files={"file": ("New Policy.pdf", pdf(), "application/pdf")})
    assert r.status_code == 200
    body = r.json()
    assert body["file_path"] == "/Policies/Uploads/New Policy.pdf" and body["pages"] == 1
    assert body["status"] == "indexing_started"
    assert blobs.uploaded["Policies/Uploads/New Policy.pdf"]["audience"] == "staff"
    assert calls == [("POST", "indexers/policies-indexer/run")]


def test_upload_survives_indexer_trigger_failure(fake, monkeypatch):
    def boom(method, path, body=None):
        raise RuntimeError("403")

    monkeypatch.setattr(documents, "_search", boom)
    r = client.post("/api/documents", files={"file": ("A.pdf", pdf(), "application/pdf")})
    assert r.status_code == 200 and r.json()["status"] == "scheduled"


@pytest.mark.parametrize("name,data,code", [
    ("notes.txt", b"hello", 400),
    ("../evil.pdf", None, 200),
    ("fake.pdf", b"not a pdf", 400),
    ("big.pdf", "BIG", 413),
])
def test_upload_validation(fake, name, data, code):
    if data is None:
        data = pdf()
    elif data == "BIG":
        data = b"%PDF-" + b"0" * (documents.MAX_BYTES + 10)
    r = client.post("/api/documents", files={"file": (name, data, "application/pdf")})
    assert r.status_code == code
    if name == "../evil.pdf":  # path components are stripped, never traversed
        assert r.json()["file_path"] == "/Policies/Uploads/evil.pdf"
