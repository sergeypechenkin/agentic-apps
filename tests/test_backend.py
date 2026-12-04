"""Offline tests: citation contract, refusal and failure paths of the backend parser."""

import importlib.util
import pathlib
import sys

import pytest

SPEC = importlib.util.spec_from_file_location("backend_main", pathlib.Path(__file__).parents[1] / "src" / "backend" / "main.py")
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src" / "backend"))
backend = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backend)
parse = backend.parse_agent_output

GOOD = (
    "Full-time staff get 25 days.\n\n```citations\n"
    '[{"file_path":"/Policies/HR/Leave-Policy.pdf","quote":"accrue 25 days of annual leave"}]\n```'
)


def test_valid_answer_has_name_path_quote():
    out = parse(GOOD)
    assert not out["refused"]
    c = out["citations"][0]
    assert (c["file_name"], c["file_path"], c["quote"]) == ("Leave-Policy.pdf", "/Policies/HR/Leave-Policy.pdf", "accrue 25 days of annual leave")
    assert "```" not in out["answer"]


@pytest.mark.parametrize("entry", [
    '{"file":"Policies/HR/Remote-Work-Policy.pdf","quote":"q"}',
    '{"ref_id":0,"uri":"https://acct.blob.core.windows.net/policies/Policies/HR/Remote-Work-Policy.pdf","quote":"q"}',
    '{"blobUrl":"https://acct.blob.core.windows.net/policies/Policies/HR/Remote-Work-Policy.pdf","quote":"q"}',
])
def test_path_key_variants_are_accepted(entry):
    c = parse(f"Ok.\n```citations\n[{entry}]\n```")["citations"][0]
    assert c["file_path"] == "/Policies/HR/Remote-Work-Policy.pdf"


def test_file_name_is_derived_from_path():
    text = 'Ok.\n\n```citations\n[{"file_name":"Remote Work Policy.pdf","file_path":"Policies/HR/Remote-Work-Policy.pdf"}]\n```'
    c = parse(text)["citations"][0]
    assert c["file_name"] == "Remote-Work-Policy.pdf" and c["file_path"] == "/Policies/HR/Remote-Work-Policy.pdf"


@pytest.mark.parametrize("text", [
    "I can't find that in the approved policy documents.",
    "Executives get 40 percent bonus.",
    "x\n```citations\nnot json\n```",
    '```citations\n[{"quote":"x"}]\n```',
    '```citations\n[]\n```',
    "",
])
def test_no_valid_citation_is_refusal(text):
    out = parse(text)
    assert out["refused"] and out["citations"] == []
    assert out["answer"] == backend.REFUSAL


def test_index_page_is_kept_corrected_or_rejected(monkeypatch):
    import citations

    pages = (
        citations._norm("Leave Policy Annual leave Full-time staff accrue 25 days of annual leave per year."),
        citations._norm("Leave Policy Sick leave Staff receive up to 10 paid sick days per year."),
    )
    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: pages)

    def pages_for(entry):
        out = backend.resolve_pages(parse(f"Ok.\n```citations\n[{entry}]\n```"))
        return [c["page"] for c in out["citations"]]

    path = '"file_path":"/Policies/HR/Leave-Policy.pdf"'
    assert pages_for(f'{{{path},"page":2,"quote":"Staff receive up to 10 paid sick days per year."}}') == [2]
    assert pages_for(f'{{{path},"page":1,"quote":"Staff receive up to 10 paid sick days per year."}}') == [2]  # corrected
    assert pages_for(f'{{{path},"page":2,"quote":"something paraphrased that is not in the file at all"}}') == []  # quote must be in the PDF
    assert pages_for(f'{{{path},"page":2,"quote":""}}') == []  # no quote, no citation (e.g. a refusal that still lists a source)
    assert pages_for(f'{{{path},"quote":"something paraphrased that is not in the file at all"}}') == []


def test_page_is_resolved_from_quote_and_unverifiable_citations_are_dropped(monkeypatch):
    import citations

    pages = (
        citations._norm("Leave Policy\n# Annual leave\nFull-time staff accrue 25 days of annual leave per year."),
        citations._norm("Leave Policy\n## Sick leave\nStaff receive up to 10 paid sick days per year."),
    )
    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: pages)
    out = backend.resolve_pages(parse(
        'Ok.\n```citations\n[{"file_path":"/Policies/HR/Leave-Policy.pdf","quote":"Staff receive up to 10 PAID sick days per year."},'
        '{"file_path":"/Policies/HR/Leave-Policy.pdf","quote":"Executives receive a 40 percent bonus every single quarter."}]\n```'
    ))
    assert [c["page"] for c in out["citations"]] == [2]
    refused = backend.resolve_pages(parse(
        'Ok.\n```citations\n[{"file_path":"/Policies/HR/Leave-Policy.pdf","quote":"Executives receive a 40 percent bonus every single quarter."}]\n```'
    ))
    assert refused["refused"]


def test_bare_file_name_is_resolved_and_unusable_citations_are_retried_once(monkeypatch):
    import citations

    pages = (citations._norm("Phishing must be reported to the security team within 1 hour."),)
    monkeypatch.setattr(backend.documents, "find_staff_path", lambda n: "/Policies/Security/Information-Security-Policy.pdf")
    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: pages)
    outputs = iter([
        'Report it.\n```citations\n[{"file":"Information-Security-Policy.pdf","page":1}]\n```',  # no quote: unusable
        'Report it.\n```citations\n[{"file":"Information-Security-Policy.pdf","page":1,"quote":"reported to the security team within 1 hour"}]\n```',
    ])
    calls = []
    monkeypatch.setattr(backend, "_ask_agent", lambda m: calls.append(m) or type("R", (), {"output_text": next(outputs)})())
    from fastapi.testclient import TestClient

    body = TestClient(backend.app).post("/api/chat", json={"message": "phishing?"}).json()
    assert len(calls) == 2 and not body["refused"]
    assert body["citations"][0]["file_path"] == "/Policies/Security/Information-Security-Policy.pdf" and body["citations"][0]["page"] == 1


def test_deliberate_refusal_is_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(backend, "_ask_agent", lambda m: calls.append(m) or type("R", (), {"output_text": backend.REFUSAL})())
    from fastapi.testclient import TestClient

    body = TestClient(backend.app).post("/api/chat", json={"message": "capital of France?"}).json()
    assert len(calls) == 1 and body["refused"]


def test_missing_quote_is_accepted_only_when_the_answer_is_supported_by_the_page(monkeypatch):
    import citations

    pages = (
        citations._norm("Information Security Policy Incident reporting Suspected security incidents, including phishing, must be reported to the security team within 1 hour via the security hotline."),
    )
    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: pages)
    cite = '```citations\n[{"file_path":"/policies/Policies/Security/Information-Security-Policy.pdf","page":1}]\n```'
    good = backend.resolve_pages(parse("Report phishing to the security team within 1 hour using the security hotline.\n" + cite))
    assert not good["refused"] and good["citations"][0]["page"] == 1
    assert good["citations"][0]["file_path"] == "/Policies/Security/Information-Security-Policy.pdf"  # container prefix removed
    bad = backend.resolve_pages(parse("I'm sorry, but I can't determine that from the retrieved content.\n" + cite))
    assert bad["refused"]


RU_ANSWER = "Посетитель должен **немедленно сообщить** о потере бейджа в течение 2 часов в службу безопасности."
BADGE_URL = "https://caldova.sharepoint.com/Shared%20Documents/PolicyQA-Test/Badge%20Policy.pdf"


def _badge_pages():
    import citations

    return (
        citations._norm("Visitors sign in at reception."),
        citations._norm("Lost badges must be reported to Security within 2 hours. Replacement after identity is confirmed."),
    )


def test_russian_answer_with_json_fence_is_parsed():
    text = RU_ANSWER + '\n\n```json\n{"citations": [{"file_name": "Badge Policy.pdf", "page": 2}]}\n```'
    parsed = parse(text)
    assert not parsed["refused"] and parsed["citations"][0]["source"] == "name" and "```" not in parsed["answer"]
    assert parse(RU_ANSWER + '\n```json\n[{"file": "Badge Policy.pdf", "page": 2}]\n```')["citations"][0]["page"] == 2


def test_bare_file_name_is_resolved_to_the_sharepoint_file_and_page_is_accepted_without_quote(monkeypatch):
    monkeypatch.setattr(backend.documents, "find_staff_path", lambda n: None)
    monkeypatch.setattr(backend.documents, "find_sharepoint_urls", lambda n: [BADGE_URL])
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: _badge_pages() if u == BADGE_URL else ())
    out = backend.resolve_pages(parse(RU_ANSWER + '\n```citations\n[{"file_name": "Badge Policy.pdf", "page": 2}]\n```'))
    c = out["citations"][0]
    assert not out["refused"] and c["source"] == "sharepoint" and c["file_url"] == BADGE_URL and c["page"] == 2


def test_russian_answer_is_checked_by_numbers_not_by_words(monkeypatch):
    monkeypatch.setattr(backend.documents, "find_staff_path", lambda n: None)
    monkeypatch.setattr(backend.documents, "find_sharepoint_urls", lambda n: [BADGE_URL])
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: _badge_pages())
    cite = '\n```citations\n[{"file_name": "Badge Policy.pdf", "page": 2, "quote": "Потерянные бейджи сообщают в службу безопасности"}]\n```'
    assert not backend.resolve_pages(parse(RU_ANSWER + cite))["refused"]  # translated quote, number 2 is on the page
    wrong = RU_ANSWER.replace("2 часов", "48 часов")
    assert backend.resolve_pages(parse(wrong + cite))["refused"]  # a number that is not on the page is rejected
    page1 = cite.replace('"page": 2', '"page": 1')
    assert backend.resolve_pages(parse(RU_ANSWER + page1))["refused"]  # wrong page


def test_russian_refusal_with_a_stray_citation_is_not_accepted(monkeypatch):
    monkeypatch.setattr(backend.documents, "find_staff_path", lambda n: None)
    monkeypatch.setattr(backend.documents, "find_sharepoint_urls", lambda n: [BADGE_URL])
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: _badge_pages())
    cite = '\n```citations\n[{"file_name": "Badge Policy.pdf", "page": 2}]\n```'
    for text in [
        "К сожалению, я не нашёл эту информацию в политиках на 2 страницах.",
        "В найденных документах нет информации о годовом бонусе руководителей.",
        "В доступных материалах нет информации о бонусе; есть только сведения об отпусках на 2 недели.",
        "The documents do not contain any information about this. See page 2.",
    ]:
        assert backend.resolve_pages(parse(text + cite))["refused"], text
    assert backend._deliberate_refusal("Извините, не могу найти ответ в документах.")
    assert not backend._deliberate_refusal(RU_ANSWER)


def test_same_name_in_blob_and_sharepoint_picks_the_one_that_contains_the_quote(monkeypatch):
    import citations

    blob_pages = (citations._norm("Some other text entirely."),)
    sp_pages = (citations._norm("Phishing must be reported within 1 hour."),)
    monkeypatch.setattr(backend.documents, "find_staff_path", lambda n: "/Policies/Security/Info.pdf")
    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: blob_pages)
    url = "https://x.sharepoint.com/Shared%20Documents/Info.pdf"
    monkeypatch.setattr(backend.documents, "find_sharepoint_urls", lambda n: [url])
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: sp_pages)
    out = backend.resolve_pages(parse('Report within 1 hour.\n```citations\n[{"file_name": "Info.pdf", "page": 1, "quote": "Phishing must be reported within 1 hour."}]\n```'))
    assert out["citations"][0]["source"] == "sharepoint"


def test_same_page_cited_twice_is_shown_once(monkeypatch):
    import citations

    url = "https://caldova.sharepoint.com/Shared%20Documents/PolicyQA-Test/Badge.pdf"
    pages = ("a", "b", "c", citations._norm("Report a lost badge immediately. After hours call the Security Operations Line."))
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: pages)
    entry = '{{"file_url":"{u}","page":4,"quote":"{q}"}}'
    cite = "```citations\n[" + entry.format(u=url, q="Report a lost badge immediately") + "," + entry.format(u=url, q="After hours call the Security Operations Line") + "]\n```"
    out = backend.resolve_pages(parse("Report it.\n" + cite))
    assert len(out["citations"]) == 1 and out["citations"][0]["page"] == 4


def test_sharepoint_citation_is_verified_against_the_sharepoint_index(monkeypatch):
    import citations

    url = "https://caldova.sharepoint.com/Shared%20Documents/PolicyQA-Test/Visitor-Policy.pdf"
    pages = (
        citations._norm("Page one rule: visitors must sign in at reception."),
        citations._norm("Page two rule: visitors may not enter the server room unless escorted."),
        citations._norm("Page three rule: visitor badges are returned to reception, and lost badges are reported within 2 hours."),
    )
    monkeypatch.setattr(backend.documents, "sharepoint_pages", lambda u: pages if u == url else ())
    cite = f'```citations\n[{{"file_url":"{url}","page":3,"quote":"lost badges are reported within 2 hours"}}]\n```'
    parsed = parse("Report it within 2 hours.\n" + cite)
    c = parsed["citations"][0]
    assert c["source"] == "sharepoint" and c["file_name"] == "Visitor-Policy.pdf" and c["file_path"] == "/Shared Documents/PolicyQA-Test/Visitor-Policy.pdf"
    out = backend.resolve_pages(parsed)
    assert not out["refused"] and out["citations"][0]["page"] == 3 and out["citations"][0]["file_url"] == url
    # wrong page from the agent is corrected from the quote
    wrong = backend.resolve_pages(parse(cite.replace('"page":3', '"page":1')))
    assert wrong["citations"][0]["page"] == 3
    # a URL that is not in the SharePoint index is never accepted
    other = backend.resolve_pages(parse(cite.replace("Visitor-Policy.pdf", "Other.pdf")))
    assert other["refused"]


def test_restricted_path_is_never_verified(monkeypatch):
    from fastapi import HTTPException

    def deny(path):
        raise HTTPException(404, "Document not found")

    monkeypatch.setattr(backend.documents, "_staff_blob", deny)
    out = backend.resolve_pages(parse('Ok.\n```citations\n[{"file_path":"/Restricted/HR/Executive-Compensation-Policy.pdf","quote":"bonus"}]\n```'))
    assert out["refused"]


def test_agent_error_is_failure_not_answer():
    out = parse("ERROR: the policy service is temporarily unavailable.")
    assert out["error"] and not out["citations"]


def _ev(kind, item=None, **kw):
    from types import SimpleNamespace

    name = kw.pop('name', 'policy_kb___knowledge_base_retrieve' if item == 'mcp_call' else '')
    return SimpleNamespace(type=kind, item=SimpleNamespace(type=item, name=name) if item else None, **kw)


FULL_STREAM = [
    _ev("response.created"),
    _ev("response.output_item.added", "mcp_list_tools"),
    _ev("response.output_item.done", "mcp_list_tools"),
    _ev("response.output_item.added", "mcp_call"),
    _ev("response.output_item.done", "mcp_call"),
    _ev("response.output_item.added", "message"),
    _ev("response.output_text.delta", delta="Hello"),
    _ev("response.output_text.done", text=GOOD),
    _ev("response.completed"),
]


def _run_stream(monkeypatch, streams, pages=None):
    import citations

    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: pages or (citations._norm("Full-time staff accrue 25 days of annual leave per year."),))
    it = iter(streams)
    monkeypatch.setattr(backend, "_ask_agent", lambda m, stream=False, session=None: iter(next(it)))
    return list(backend.chat_events("q", "cid"))


def test_session_pool_reuses_healthy_sessions_and_drops_failed_ones():
    pool = backend.SessionPool(2)
    a, warm = pool.acquire()
    assert not warm and len(a) == 64
    pool.release(a)
    b, warm = pool.acquire()
    assert warm and b == a  # reused
    pool.release(b, healthy=False)  # a failed request must not poison the pool
    assert pool.acquire()[1] is False
    ids = [pool.acquire()[0] for _ in range(3)]
    for i in ids:
        pool.release(i)
    assert len(pool._free) == 2  # capped


def test_stream_passes_the_pooled_session_and_reports_warm_or_cold(monkeypatch):
    used = []
    monkeypatch.setattr(backend, "sessions", backend.SessionPool(2))
    import citations

    monkeypatch.setattr(backend.documents, "_staff_blob", lambda p: (None, type("P", (), {"etag": "e"})()))
    monkeypatch.setattr(backend.citations, "page_texts", lambda *a: (citations._norm("Full-time staff accrue 25 days of annual leave per year."),))
    monkeypatch.setattr(backend, "_ask_agent", lambda m, stream=False, session=None: used.append(session) or iter(FULL_STREAM))
    first = list(backend.chat_events("q", "c"))
    second = list(backend.chat_events("q", "c"))
    hints = [[e["hint"] for e in ev if e.get("id") == "start" and e.get("state") == "active"][0] for ev in (first, second)]
    assert "new agent session" in hints[0] and "warm" in hints[1]
    assert used[0] == used[1]


def test_stream_reports_every_stage_in_order_with_times(monkeypatch):
    events = _run_stream(monkeypatch, [FULL_STREAM])
    assert events[0]["type"] == "stages" and [s["id"] for s in events[0]["stages"]] == ["start", "tools", "plan", "search", "answer", "verify"]
    stage = [(e["id"], e["state"]) for e in events if e["type"] == "stage"]
    assert stage == [
        ("start", "active"), ("start", "done"), ("tools", "active"), ("tools", "done"), ("plan", "active"), ("plan", "done"),
        ("search", "active"), ("search", "done"), ("answer", "active"), ("answer", "done"), ("verify", "active"), ("verify", "done"),
    ]
    assert all("seconds" in e for e in events if e["type"] == "stage" and e["state"] == "done")
    final = events[-1]
    assert final["type"] == "final" and not final["result"]["refused"] and final["result"]["citations"][0]["page"] == 1
    assert final["result"]["timings"]["total"] >= 0 and final["result"]["conversation_id"] == "cid"


def test_builtin_skill_call_is_not_mistaken_for_the_search(monkeypatch):
    stream = [
        _ev("response.created"),
        _ev("response.output_item.added", "mcp_list_tools"),
        _ev("response.output_item.done", "mcp_list_tools"),
        _ev("response.output_item.added", "mcp_call", name="skill"),
        _ev("response.output_item.done", "mcp_call", name="skill"),
        _ev("response.output_item.added", "mcp_call"),
        _ev("response.output_item.done", "mcp_call"),
        _ev("response.output_item.added", "message"),
        _ev("response.output_text.done", text=GOOD),
    ]
    events = _run_stream(monkeypatch, [stream])
    stage = [(e["id"], e["state"]) for e in events if e["type"] == "stage"]
    assert stage.index(("plan", "done")) < stage.index(("search", "active")) < stage.index(("search", "done")) < stage.index(("answer", "active"))
    assert stage.count(("search", "active")) == 1


def test_stream_marks_stages_the_agent_never_reported_as_skipped(monkeypatch):
    only_message = [_ev("response.created"), _ev("response.output_item.added", "message"), _ev("response.output_text.done", text=GOOD)]
    events = _run_stream(monkeypatch, [only_message])
    states = {e["id"]: e["state"] for e in events if e["type"] == "stage" and e["state"] in ("skipped", "done")}
    assert states["plan"] == "skipped" and states["search"] == "skipped" and states["answer"] == "done" and states["verify"] == "done"


def test_stream_retries_once_when_citations_are_unusable(monkeypatch):
    bad = [_ev("response.created"), _ev("response.output_item.added", "message"), _ev("response.output_text.done", text="Answer without citations")]
    events = _run_stream(monkeypatch, [bad, FULL_STREAM])
    assert [e["type"] for e in events].count("retry") == 1
    assert events[-1]["type"] == "final" and not events[-1]["result"]["refused"]


@pytest.mark.parametrize("text,deliberate", [
    ("I can't find that in the approved policy documents.", True),
    ("I’m sorry, but I can’t answer that from the available policy knowledge base.\n\n```citations\n[]\n```", True),
    ("I'm sorry, but I cannot assist with that request.", True),
    ("Unfortunately the knowledge base has nothing on this.", True),
    ("You must report it within 1 hour.\n```citations\n[{\"file\":\"x.pdf\"}]\n```", False),
    ("Report phishing within 1 hour.", False),
])
def test_deliberate_refusals_are_not_retried(text, deliberate):
    assert backend._deliberate_refusal(text) is deliberate


def test_stream_deliberate_refusal_is_not_retried_and_failures_are_reported(monkeypatch):
    refusal = [_ev("response.created"), _ev("response.output_item.added", "message"), _ev("response.output_text.done", text=backend.REFUSAL)]
    events = _run_stream(monkeypatch, [refusal])
    assert "retry" not in [e["type"] for e in events] and events[-1]["result"]["refused"]

    def boom(m, stream=False, session=None):
        raise RuntimeError("down")

    monkeypatch.setattr(backend, "_ask_agent", boom)
    failed = list(backend.chat_events("q", "cid"))
    assert failed[-1]["type"] == "final" and failed[-1]["result"]["error"]


def test_stream_endpoint_returns_server_sent_events(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(backend, "chat_events", lambda m, c: iter([{"type": "stages", "stages": []}, {"type": "final", "result": {"answer": "x"}}]))
    r = TestClient(backend.app).post("/api/chat/stream", json={"message": "hi"})
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.text.count("data: ") == 2


def test_chat_fails_closed_when_agent_unreachable(monkeypatch):
    from fastapi.testclient import TestClient

    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(backend, "_openai", boom)
    r = TestClient(backend.app).post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200 and r.json()["error"] and r.json()["citations"] == []


def test_input_validation():
    from fastapi.testclient import TestClient

    c = TestClient(backend.app)
    assert c.post("/api/chat", json={"message": ""}).status_code == 422
    assert c.post("/api/chat", json={"message": "x" * 2001}).status_code == 422


