"""Policy Q&A backend: thin API in front of the hosted Foundry agent.

POST /api/chat -> {answer, citations[{file_name,file_path,page,quote}], refused, error?}
Fails closed: an answer without a valid citations block is treated as a refusal.
"""

import collections
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import unquote, urlparse

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openai import RateLimitError
from pydantic import BaseModel, Field

import documents
import citations
logger = logging.getLogger("policy-backend")
logging.basicConfig(level=logging.INFO)
logging.getLogger("azure").setLevel(logging.WARNING)

REFUSAL = "I can't find that in the approved policy documents."
MAX_MESSAGE = 2000

if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(credential=DefaultAzureCredential())
    except Exception:
        logger.warning("Azure Monitor not configured", exc_info=True)

@asynccontextmanager
async def _lifespan(_app):
    # Start one agent session at boot so the first question does not pay the cold start.
    if os.environ.get("PREWARM_AGENT", "1") == "1" and os.environ.get("FOUNDRY_PROJECT_ENDPOINT"):
        threading.Thread(target=_prewarm, daemon=True).start()
    yield


app = FastAPI(title="Policy Q&A API", lifespan=_lifespan)
app.include_router(documents.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

_client = None


def _openai():
    global _client
    if _client is None:
        project = AIProjectClient(
            endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential(), allow_preview=True
        )
        _client = project.get_openai_client(agent_name=os.environ.get("AGENT_NAME", "policy-agent"))
    return _client


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    conversation_id: str | None = None


def _as_page(v) -> int | None:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def _cited_ref(c: dict) -> tuple[str, str, str]:
    """Return (source, path, url) from the citation entry.

    source is "sharepoint" (a SharePoint URL), "blob" (a '/Policies/...' path) or "name" (only a bare file
    name, resolved later against both sources).
    """
    keys = ("file_url", "file_path", "file", "file_name", "path", "blob_url", "blobUrl", "url", "uri")
    candidates = [c.get(k) for k in keys] + [v for k, v in c.items() if k not in keys and k != "quote"]
    for v in candidates:
        v = str(v or "").strip()
        if not v.lower().endswith(".pdf"):
            continue
        host = urlparse(v).netloc.lower()
        if host.endswith(".sharepoint.com"):
            return "sharepoint", unquote(urlparse(v).path), v
        m = re.match(r"https?://[^/]+/[^/]+/(.+)$", v)
        v = m.group(1) if m else re.sub(r"^/?policies/(?=Policies/)", "", v.lstrip("/"), flags=re.I)
        path = "/" + v.lstrip("/")
        return ("name" if path.count("/") == 1 else "blob"), path, ""
    return "", "", ""


_FENCE = re.compile(r"```[ \t]*(\w*)[ \t]*\r?\n?(.*?)```", re.S)


def _extract_citations(text: str) -> tuple[list | None, str]:
    """Find the citation list and return (entries, answer text without the block).

    Accepts the requested ```citations fence, and also a ```json (or unlabeled) fence holding either a list
    or an object with a "citations"/"sources" list, which the model sometimes writes in other languages.
    """
    for m in _FENCE.finditer(text):
        label, body = m.group(1).lower(), m.group(2).strip()
        if label not in ("citations", "json", ""):
            continue
        try:
            raw = json.loads(body)
        except ValueError:
            continue
        if isinstance(raw, dict):
            raw = raw.get("citations") or raw.get("sources")
        if isinstance(raw, list):
            return raw, (text[: m.start()] + text[m.end():]).strip()
    return None, text


def parse_agent_output(text: str) -> dict:
    """Split agent text into answer + validated citations; no valid citations => refusal."""
    text = (text or "").strip()
    if text.startswith("ERROR:"):
        return {"answer": "The policy service is temporarily unavailable. Please try again.", "citations": [], "refused": False, "error": True}
    raw, answer = _extract_citations(text)
    citations: list[dict] = []
    for c in raw or []:
        source, path, url = _cited_ref(c) if isinstance(c, dict) else ("", "", "")
        if path:
            citations.append({
                "file_name": path.rstrip("/").rsplit("/", 1)[-1],
                "file_path": path,
                "file_url": url,
                "source": source,
                "page": _as_page(c.get("page")),
                "quote": str(c.get("quote", ""))[:300],
            })
    if not citations:
        return {"answer": REFUSAL, "citations": [], "refused": True}
    return {"answer": answer, "citations": citations, "refused": False}


def _candidates(c: dict) -> list[tuple[tuple[str, ...], dict]]:
    """Page texts of the cited document(s), each with the citation fields it implies.

    A bare file name can exist in both Blob and SharePoint (the sample files do): every match is a candidate.
    """
    if c["source"] == "sharepoint":
        return [(documents.sharepoint_pages(c["file_url"]), {})]
    found = []
    path = c["file_path"]
    if c["source"] == "name":
        name = path.lstrip("/")
        blob_path = documents.find_staff_path(name)
        if blob_path:
            found.append(("blob", blob_path, ""))
        for url in documents.find_sharepoint_urls(name):
            found.append(("sharepoint", unquote(urlparse(url).path), url))
    else:
        found.append(("blob", path, ""))
    out = []
    for source, p, url in found:
        if source == "sharepoint":
            pages = documents.sharepoint_pages(url)
        else:
            blob, props = documents._staff_blob(p)
            pages = citations.page_texts(p, str(props.etag), lambda b=blob: b.download_blob().readall())
        out.append((pages, {"source": source, "file_path": p, "file_url": url, "file_name": p.rsplit("/", 1)[-1]}))
    return out


def _lenient_page(pages: tuple[str, ...], c: dict, answer: str) -> int | None:
    """Fallback when the quote is missing or was translated: trust the retrieved record's page if it exists,
    the answer is not a refusal, and the numbers in the answer appear on that page."""
    page = c["page"]
    if not page or not 1 <= page <= len(pages) or _deliberate_refusal(answer):
        return None
    if citations.non_latin(answer):  # a Russian answer cannot be compared word by word with English pages
        return page if citations.numbers_supported(pages, page, answer) else None
    return page if not c["quote"].strip() and citations.answer_supported(pages, page, answer) else None


def resolve_pages(out: dict) -> dict:
    """Check each citation against the cited document; drop citations that cannot be verified (fail closed)."""
    if out.get("refused") or out.get("error"):
        return out
    verified = []
    for c in out["citations"]:
        page = None
        try:
            for pages, fixes in _candidates(c):
                cand = {**c, **fixes}
                page = citations.find_page(pages, cand["quote"], prefer=cand["page"]) or _lenient_page(pages, cand, out["answer"])
                if page:
                    c = cand
                    break
        except Exception:
            logger.warning("could not verify citation %s", c["file_path"], exc_info=True)
            page = None
        if page:
            verified.append({**c, "page": page})
        else:
            logger.warning("dropped unverifiable citation %s page=%s quote=%r", c["file_path"], c["page"], c["quote"][:200])
    if not verified:
        return {"answer": REFUSAL, "citations": [], "refused": True}
    unique, seen = [], set()
    for c in verified:  # the agent may cite the same page twice (different quotes): show it once
        key = (c["source"], c.get("file_url") or c["file_path"], c["page"])
        if key not in seen:
            seen.add(key)
            unique.append(c)
    out["citations"] = unique
    return out


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


UNAVAILABLE = {"answer": "The policy service is temporarily unavailable. Please try again.", "citations": [], "refused": False, "error": True}


_REFUSAL_START = re.compile(
    r"\s*(i\W?m sorry|sorry|i can\W?t|i cannot|unfortunately|i am unable|i\W?m unable"
    r"|извин|сожалению|к сожалению|не могу|не удалось|не наш[ёе]л|не нашла|нет информации|в политик\w+ нет)",
    re.I,
)
_NEGATIVE = re.compile(
    r"(нет информации|нет сведений|нет данных|не найден|не нашл[аи]|не нашёл|не нашел|не содержит|не упоминается|не указан|"
    r"информация отсутствует|отсутствует информация|не могу (найти|ответить)|не удалось найти|"
    r"no information|not mentioned|does not (contain|mention|specify)|doesn\W?t (contain|mention|specify)|nothing (in|on|about)|"
    r"cannot find|can\W?t find|could not find|couldn\W?t find|not (found|available) in)",
    re.I,
)
_EMPTY_CITATIONS = re.compile(r"```citations\s*\[\s*\]\s*```", re.I)


def _deliberate_refusal(text: str) -> bool:
    """The agent chose to refuse: the fixed sentence, an apology, a statement that the documents contain no
    such information (Russian or English), or an explicitly empty citations block."""
    return bool(
        REFUSAL.lower() in text.lower() or "cannot assist" in text.lower()
        or _REFUSAL_START.match(text) or _NEGATIVE.search(text) or _EMPTY_CITATIONS.search(text)
    )


def _evaluate(text: str) -> tuple[dict, bool]:
    """Parse + verify the agent text. Returns (result, retryable): retry only when the agent answered
    but its citations were unusable (not a deliberate refusal)."""
    parsed = parse_agent_output(text)
    if parsed.get("refused"):
        logger.warning("agent output without valid citations: %s", text[:600].replace("\n", " "))
    out = resolve_pages(parsed)
    if out.get("error"):
        logger.error("agent returned error output: %s", text[:300])
    return out, bool(out.get("refused") and not _deliberate_refusal(text))


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict:
    cid = req.conversation_id or str(uuid.uuid4())
    try:
        out = {}
        for attempt in (1, 2):
            resp = _ask_agent(req.message)
            out, retry = _evaluate(resp.output_text or "")
            if not retry or attempt == 2:
                break
            logger.warning("retrying after unusable citations")
    except Exception:
        logger.exception("agent call failed")
        out = dict(UNAVAILABLE)
    out["conversation_id"] = cid
    return out


def _ask_agent(message: str, stream: bool = False, session: str | None = None):
    # Passing agent_session_id reuses a warm hosted-agent sandbox (about 0.5 s instead of ~10-14 s to start).
    extra = {"extra_body": {"agent_session_id": session}} if session else {}
    for delay in (0, 3, 8):
        time.sleep(delay)
        try:
            return _openai().responses.create(input=message, stream=stream, **extra)
        except RateLimitError:
            logger.warning("hosted-agent capacity (429); retrying after %ss", delay)
    raise RuntimeError("hosted agent capacity exhausted")


class SessionPool:
    """Hands out hosted-agent session ids, one per in-flight request, and keeps finished ones for reuse.

    A new id starts a new (cold) sandbox; a returned id is warm. Only healthy sessions go back to the pool,
    and the pool is capped, so a burst of parallel requests simply uses extra cold sessions.
    """

    def __init__(self, size: int) -> None:
        self.size = size
        self._free: collections.deque[str] = collections.deque()
        self._lock = threading.Lock()

    def acquire(self) -> tuple[str, bool]:
        with self._lock:
            if self._free:
                return self._free.popleft(), True
        return secrets.token_hex(32), False

    def release(self, sid: str, healthy: bool = True) -> None:
        with self._lock:
            if healthy and len(self._free) < self.size and sid not in self._free:
                self._free.append(sid)


sessions = SessionPool(int(os.environ.get("AGENT_SESSION_POOL", "3")))


def _prewarm() -> None:
    """Start one agent session at boot so the first question does not pay the cold start."""
    sid, _ = sessions.acquire()
    ok = False
    try:
        for ev in _ask_agent("Reply with the single word: ok", stream=True, session=sid):
            if ev.type in ("response.completed", "response.failed"):
                ok = ev.type == "response.completed"
                break
    except Exception:
        logger.info("agent prewarm skipped", exc_info=True)
    finally:
        sessions.release(sid, ok)




# ── Streaming with timed stages ──
STAGES = [
    ("start", "Starting the agent"),
    ("tools", "Connecting to the knowledge tools"),
    ("plan", "Planning the search"),
    ("search", "Searching the approved documents"),
    ("answer", "Writing the answer"),
    ("verify", "Checking the citations"),
]
_ORDER = {sid: i for i, (sid, _) in enumerate(STAGES)}
_LABEL = dict(STAGES)


class Timeline:
    """Tracks which stage is running and for how long; `go()` returns the stage events to send."""

    def __init__(self) -> None:
        self.t0 = time.monotonic()
        self.reset()

    def reset(self) -> None:
        self.current: str | None = None
        self.started: dict[str, float] = {}
        self.durations: dict[str, float] = {}

    def now(self) -> float:
        return round(time.monotonic() - self.t0, 2)

    def _evt(self, sid: str, state: str) -> dict:
        return {"type": "stage", "id": sid, "label": _LABEL[sid], "state": state, "at": self.now()}

    def _end_current(self) -> list[dict]:
        if not self.current:
            return []
        self.durations[self.current] = round(self.now() - self.started[self.current], 2)
        evt = self._evt(self.current, "done") | {"seconds": self.durations[self.current]}
        self.current = None
        return [evt]

    def go(self, sid: str) -> list[dict]:
        """Finish the running stage and start `sid`; stages that never ran in between are marked skipped."""
        if self.current == sid or (sid in self.durations):
            return []
        events = self._end_current()
        last = max((_ORDER[s] for s in self.started), default=-1)
        for skipped, _ in STAGES[last + 1 : _ORDER[sid]]:
            events.append(self._evt(skipped, "skipped"))
            self.started[skipped] = self.now()
            self.durations[skipped] = 0.0
        self.started[sid] = self.now()
        self.current = sid
        return events + [self._evt(sid, "active")]

    def finish(self) -> list[dict]:
        return self._end_current()

    def summary(self) -> dict:
        return {"total": self.now(), "stages": [{"id": s, "label": _LABEL[s], "seconds": d} for s, d in self.durations.items() if d > 0 or s == "start"]}


def _is_search(item) -> bool:
    """The knowledge-base retrieval call (the agent also reports an instant built-in 'skill' call)."""
    return "knowledge_base" in (getattr(item, "name", "") or "")


def _agent_events(message: str, tl: Timeline):
    """Yield ("evt", stage event) as the agent reports progress, then ("text", final answer text)."""
    sid, warm = sessions.acquire()
    hint = "reusing a warm agent session" if warm else "new agent session, the first question takes longer"
    for ev in tl.go("start"):
        yield "evt", ev | {"hint": hint}
    healthy = False
    deltas: list[str] = []
    final: str | None = None
    try:
        for ev in _ask_agent(message, stream=True, session=sid):
            kind = ev.type
            item = getattr(ev, "item", None)
            item_type = getattr(item, "type", None)
            if kind == "response.created":
                moves = tl.go("tools")
            elif kind == "response.output_item.done" and item_type == "mcp_list_tools":
                moves = tl.go("plan")
            elif kind == "response.output_item.added" and item_type == "mcp_call" and _is_search(item):
                moves = tl.go("search")
            elif kind == "response.output_item.done" and item_type == "mcp_call" and _is_search(item):
                moves = tl.go("answer")
            elif kind == "response.output_item.added" and item_type == "message":
                moves = tl.go("answer")
            elif kind == "response.output_text.delta":
                deltas.append(ev.delta)
                moves = []
            elif kind == "response.output_text.done":
                final = ev.text
                moves = []
            elif kind in ("response.failed", "error"):
                raise RuntimeError("agent stream failed")
            else:
                moves = []
            for m in moves:
                yield "evt", m
        healthy = True
    finally:
        sessions.release(sid, healthy)
    yield "text", (final if final is not None else "".join(deltas))


def chat_events(message: str, cid: str):
    tl = Timeline()
    yield {"type": "stages", "stages": [{"id": s, "label": label} for s, label in STAGES]}
    try:
        out: dict = {}
        for attempt in (1, 2):
            text = ""
            for kind, payload in _agent_events(message, tl):
                if kind == "evt":
                    yield payload
                else:
                    text = payload
            yield from tl.go("verify")
            out, retry = _evaluate(text)
            if not retry or attempt == 2:
                break
            logger.warning("retrying after unusable citations")
            yield {"type": "retry", "at": tl.now()}
            tl.reset()
        yield from tl.finish()
    except Exception:
        logger.exception("agent call failed")
        out = dict(UNAVAILABLE)
        yield from tl.finish()
    out["conversation_id"] = cid
    out["timings"] = tl.summary()
    yield {"type": "final", "result": out, "at": tl.now()}


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    cid = req.conversation_id or str(uuid.uuid4())

    def gen():
        for ev in chat_events(req.message, cid):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
