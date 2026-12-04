"""Document management API: list, view/download and upload approved policy PDFs.

Keyless (managed identity). Only blobs tagged audience=staff are ever listed or served,
so restricted documents stay unreachable through this API. Uploads land in Blob Storage and the
Blob knowledge source's indexer (Azure AI Search) ingests them; nothing is indexed by this code.
"""

import io
import logging
import os
import re
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlparse

import requests
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pypdf import PdfReader

from citations import _norm as citations_norm

logger = logging.getLogger("policy-backend.documents")

router = APIRouter(prefix="/api/documents")

CONTAINER = "policies"
INDEXER = "policies-indexer"
SP_INDEX = "policies-sp"
UPLOAD_PREFIX = "Policies/Uploads/"
SEARCH_API = "2026-05-01-preview"
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,100}\.pdf$", re.I)

_cred = None
_container = None


def _credential():
    global _cred
    if _cred is None:
        _cred = DefaultAzureCredential()
    return _cred


def _blobs():
    global _container
    if _container is None:
        account = os.environ["AZURE_STORAGE_ACCOUNT_NAME"]
        _container = BlobServiceClient(f"https://{account}.blob.core.windows.net", credential=_credential()).get_container_client(CONTAINER)
    return _container


def _search(method: str, path: str, body: dict | None = None) -> dict:
    ep = f"https://{os.environ['AZURE_AI_SEARCH_SERVICE_NAME']}.search.windows.net"
    tok = _credential().get_token("https://search.azure.com/.default").token
    r = requests.request(
        method, f"{ep}/{path}{'&' if '?' in path else '?'}api-version={SEARCH_API}",
        headers={"Authorization": "Bearer " + tok}, json=body, timeout=60,
    )
    if r.status_code not in (200, 201, 202, 204):
        raise RuntimeError(f"search {method} {path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.content else {}


def _staff_blob(path: str):
    """Return the blob client for a staff-visible document or raise 404."""
    name = path.lstrip("/")
    if ".." in name.split("/") or "\\" in name:
        raise HTTPException(404, "Document not found")
    blob = _blobs().get_blob_client(name)
    try:
        props = blob.get_blob_properties()
    except Exception:
        raise HTTPException(404, "Document not found") from None
    if (props.metadata or {}).get("audience") != "staff":
        raise HTTPException(404, "Document not found")
    return blob, props


def find_staff_path(name: str) -> str | None:
    """Return the unique staff document path whose file name matches `name` (case-insensitive)."""
    hits = [
        "/" + b.name
        for b in _blobs().list_blobs(name_starts_with="Policies/", include=["metadata"])
        if PurePosixPath(b.name).name.lower() == name.lower() and (b.metadata or {}).get("audience") == "staff"
    ]
    return hits[0] if len(hits) == 1 else None


def find_sharepoint_urls(name: str) -> list[str]:
    """URLs of indexed SharePoint documents with this file name (empty when SharePoint is not configured)."""
    safe = name.replace("'", "''")
    try:
        rows = _search("POST", f"indexes/{SP_INDEX}/docs/search", {
            "search": "*", "filter": f"file_name eq '{safe}'", "select": "file_url", "top": 50,
        }).get("value", [])
    except Exception:
        return []
    return sorted({r["file_url"] for r in rows if r.get("file_url")})


def sharepoint_pages(file_url: str) -> tuple[str, ...]:
    """Normalized text per page of an indexed SharePoint document, read from the SharePoint search index.

    The index (filled by the SharePoint indexer + Document Layout skill) holds one record per page chunk.
    A URL that is not in the index yields an empty tuple, so the citation cannot be verified.
    """
    safe = file_url.replace("'", "''")
    rows = _search("POST", f"indexes/{SP_INDEX}/docs/search", {
        "search": "*", "filter": f"file_url eq '{safe}'", "select": "page,content", "top": 1000,
    }).get("value", [])
    by_page: dict[int, str] = {}
    for r in rows:
        if r.get("page"):
            by_page[int(r["page"])] = by_page.get(int(r["page"]), "") + " " + (r.get("content") or "")
    if not by_page:
        return ()
    return tuple(citations_norm(by_page.get(i, "")) for i in range(1, max(by_page) + 1))


def sharepoint_documents() -> list[dict]:
    """Distinct documents of the SharePoint index (empty when the SharePoint source is not configured)."""
    seen: dict[str, dict] = {}
    try:
        skip = 0
        while skip < 5000:
            rows = _search("POST", f"indexes/{SP_INDEX}/docs/search", {
                "search": "*", "select": "file_name,file_url", "top": 1000, "skip": skip, "orderby": "chunk_id",
            }).get("value", [])
            for r in rows:
                url = r.get("file_url")
                if url and url not in seen:
                    seen[url] = {
                        "file_name": r.get("file_name") or unquote(urlparse(url).path).rsplit("/", 1)[-1],
                        "file_path": unquote(urlparse(url).path),
                        "file_url": url,
                        "source": "sharepoint",
                    }
            if len(rows) < 1000:
                break
            skip += 1000
    except Exception:
        logger.info("SharePoint document list unavailable", exc_info=True)
    return list(seen.values())


@router.get("")
def list_documents() -> dict:
    docs = []
    for b in _blobs().list_blobs(include=["metadata"]):
        if (b.metadata or {}).get("audience") != "staff" or not b.name.lower().endswith(".pdf"):
            continue
        docs.append({
            "file_name": PurePosixPath(b.name).name,
            "file_path": "/" + b.name,
            "size": b.size,
            "last_modified": b.last_modified.isoformat() if b.last_modified else None,
            "source": "blob",
        })
    docs += sharepoint_documents()
    docs.sort(key=lambda d: (d["source"], d["file_path"].lower()))
    return {"documents": docs}


@router.get("/file")
def get_file(path: str = Query(min_length=1, max_length=300), download: bool = False) -> StreamingResponse:
    blob, props = _staff_blob(path)
    name = PurePosixPath(props.name).name
    disposition = "attachment" if download else "inline"
    return StreamingResponse(
        blob.download_blob().chunks(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Length": str(props.size),
        },
    )


@router.post("")
async def upload_document(file: UploadFile = File(...)) -> dict:
    name = PurePosixPath((file.filename or "").replace("\\", "/")).name
    if not _NAME.match(name):
        raise HTTPException(400, "Use a .pdf file name with letters, digits, spaces, dots, dashes or underscores.")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "The file is not a valid PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise HTTPException(400, "Encrypted PDFs are not supported.")
        pages = [(i, (p.extract_text() or "").strip()) for i, p in enumerate(reader.pages, start=1)]
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "The PDF could not be read.") from None
    if len(pages) > MAX_PAGES:
        raise HTTPException(400, f"PDF has more than {MAX_PAGES} pages.")
    pages = [(i, t) for i, t in pages if t]
    if not pages:
        raise HTTPException(400, "No extractable text found (scanned PDFs are not supported).")

    blob_name = UPLOAD_PREFIX + name
    file_path = "/" + blob_name

    try:
        _blobs().upload_blob(blob_name, data, overwrite=True, metadata={"audience": "staff", "source": "ui-upload"})
    except Exception:
        logger.exception("upload failed for %s", name)
        raise HTTPException(502, "Upload failed. Please try again.") from None

    # The knowledge source's generated indexer picks up the new/changed blob; start it now instead of waiting for the schedule
    try:
        _search("POST", f"indexers/{INDEXER}/run")
        status = "indexing_started"
    except Exception:
        logger.warning("could not start indexer; the scheduled sync will pick the file up", exc_info=True)
        status = "scheduled"

    logger.info("uploaded %s (%d pages), %s", file_path, len(pages), status)
    return {"file_name": name, "file_path": file_path, "pages": len(pages), "indexed": False, "status": status}
