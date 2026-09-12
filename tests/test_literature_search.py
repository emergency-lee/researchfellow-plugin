"""literature_search.py — bounded auditable PubMed retrieval.

Network-free. Scripted transport + frozen fixtures only.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse
from xml.sax.saxutils import escape

import pytest

import literature_search as lit
import pubmed_search

ROOT = __import__("pathlib").Path(__file__).resolve().parent
FIXTURE_DIR = ROOT / "fixtures"

_RRN_WEIGHTS = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]


def _valid_rrn(first12: str) -> str:
    total = sum(int(first12[i]) * _RRN_WEIGHTS[i] for i in range(12))
    check = (11 - (total % 11)) % 10
    return first12 + str(check)


RRN = _valid_rrn("900101123456")
RRN_DISPLAY = f"{RRN[:6]}-{RRN[6:]}"
API_KEY = "rf-test-ncbi-key-do-not-log"


def fx(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


def esearch_xml(
    count: int,
    ids: Optional[List[str]] = None,
    *,
    retstart: int = 0,
    translation: str = "",
    warnings: Optional[List[str]] = None,
    errors: Optional[List[str]] = None,
) -> bytes:
    ids = list(ids or [])
    warn_xml = ""
    if warnings:
        warn_xml = "<WarningList>" + "".join(
            f"<PhraseIgnored>{escape(w)}</PhraseIgnored>" for w in warnings
        ) + "</WarningList>"
    err_xml = ""
    if errors:
        err_xml = "<ErrorList>" + "".join(
            f"<PhraseNotFound>{escape(e)}</PhraseNotFound>" for e in errors
        ) + "</ErrorList>"
    trans = f"<QueryTranslation>{escape(translation)}</QueryTranslation>" if translation else ""
    id_xml = "".join(f"<Id>{escape(i)}</Id>" for i in ids)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<eSearchResult>"
        f"<Count>{count}</Count>"
        f"<RetMax>{len(ids)}</RetMax>"
        f"<RetStart>{retstart}</RetStart>"
        f"{trans}{warn_xml}{err_xml}"
        "<WebEnv>history1</WebEnv>"
        "<QueryKey>1</QueryKey>"
        f"<IdList>{id_xml}</IdList>"
        "</eSearchResult>"
    ).encode("utf-8")


def esummary_xml(rows: List[Dict[str, str]]) -> bytes:
    docs = []
    for row in rows:
        pmid = row["pmid"]
        title = escape(row.get("title") or f"Title {pmid}")
        doi = escape(row.get("doi") or f"10.1000/rf-{pmid}")
        docs.append(
            "<DocSum>"
            f"<Id>{escape(pmid)}</Id>"
            f'<Item Name="Title" Type="String">{title}</Item>'
            '<Item Name="PubDate" Type="Date">2020 Jan</Item>'
            '<Item Name="FullJournalName" Type="String">Fixture Medicine</Item>'
            f'<Item Name="DOI" Type="String">{doi}</Item>'
            "</DocSum>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<eSummaryResult>{''.join(docs)}</eSummaryResult>"
    ).encode("utf-8")


def efetch_xml(pmids: List[str], *, missing: Optional[List[str]] = None) -> bytes:
    skip = set(missing or [])
    articles = []
    for pmid in pmids:
        if pmid in skip:
            continue
        articles.append(
            "<PubmedArticle><MedlineCitation>"
            f"<PMID>{escape(pmid)}</PMID>"
            "<Article><Abstract><AbstractText>"
            f"Abstract for {escape(pmid)}"
            "</AbstractText></Abstract></Article>"
            "</MedlineCitation></PubmedArticle>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<PubmedArticleSet>{''.join(articles)}</PubmedArticleSet>"
    ).encode("utf-8")


def qs(url: str) -> Dict[str, str]:
    parsed = urlparse(url)
    raw = parse_qs(parsed.query, keep_blank_values=True)
    return {k: v[0] if len(v) == 1 else ",".join(v) for k, v in raw.items()}


def form_params(data: Optional[bytes]) -> Dict[str, str]:
    if not data:
        return {}
    raw = parse_qs(
        data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data),
        keep_blank_values=True,
    )
    return {k: v[0] if len(v) == 1 else ",".join(v) for k, v in raw.items()}


def call_params(call: Dict[str, Any]) -> Dict[str, str]:
    if call.get("method") == "POST":
        return form_params(call.get("data"))
    return qs(call.get("url") or "")


def mesh_esummary_json(records: List[Dict[str, Any]]) -> bytes:
    uids = [str(row["uid"]) for row in records]
    result: Dict[str, Any] = {"uids": uids}
    for row in records:
        uid = str(row["uid"])
        result[uid] = {
            "uid": uid,
            "ds_meshterms": list(row.get("terms") or []),
            "ds_recordtype": row.get("record_type") or "",
            "ds_meshui": row.get("ui") or "",
        }
    return json.dumps({"header": {"type": "esummary", "version": "0.3"}, "result": result}).encode()


def long_pubmed_term(min_bytes: int = 1800) -> str:
    piece = '"background sepsis"[Title/Abstract] OR '
    term = piece * 40
    while len(urlencode({"term": term}).encode("utf-8")) < min_bytes:
        term += piece
    return term.rstrip(" OR ")


def path_of(url: str) -> str:
    return urlparse(url).path


def ok(body: bytes) -> pubmed_search.HttpResponse:
    return pubmed_search.HttpResponse(200, body, "2026-09-12T00:00:00Z")


def http(status: int, body: bytes = b"") -> pubmed_search.HttpResponse:
    return pubmed_search.HttpResponse(status, body, "2026-09-12T00:00:00Z")


class ScriptedTransport:
    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self._handlers: List[tuple] = []

    def add(self, pred: Callable[[str], bool], handler: Any) -> None:
        self._handlers.append((pred, handler))

    def get(self, url: str, *, headers: Optional[Dict[str, str]] = None, timeout: int = 15):
        return self._dispatch("GET", url, data=None, headers=headers, timeout=timeout)

    def post(
        self,
        url: str,
        *,
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 15,
    ):
        return self._dispatch("POST", url, data=data, headers=headers, timeout=timeout)

    def _dispatch(
        self,
        method: str,
        url: str,
        *,
        data: Optional[bytes],
        headers: Optional[Dict[str, str]],
        timeout: int,
    ):
        dispatch_url = url
        if data:
            payload = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data)
            dispatch_url = url + ("&" if "?" in url else "?") + payload
        self.calls.append(
            {
                "url": dispatch_url,
                "request_url": url,
                "method": method,
                "data": data,
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        for pred, handler in self._handlers:
            if pred(dispatch_url):
                result = handler(dispatch_url) if callable(handler) else handler
                if isinstance(result, BaseException):
                    raise result
                return result
        raise AssertionError(f"unhandled URL: {dispatch_url}")


def is_esearch(url: str) -> bool:
    return "esearch.fcgi" in path_of(url)


def is_esummary(url: str) -> bool:
    return "esummary.fcgi" in path_of(url)


def is_efetch(url: str) -> bool:
    return "efetch.fcgi" in path_of(url)


def db_of(url: str) -> str:
    return qs(url).get("db") or ""


def pubmed_ids_for(count: int, start: int, retmax: int) -> List[str]:
    end = min(count, start + retmax)
    return [str(10000000 + i) for i in range(start, end)]


def default_meta_handlers(transport: ScriptedTransport, *, skip_abstract: Optional[List[str]] = None) -> None:
    def on_summary(url: str):
        ids = [p for p in qs(url).get("id", "").split(",") if p]
        rows = [{"pmid": pmid} for pmid in ids]
        return ok(esummary_xml(rows))

    def on_fetch(url: str):
        ids = [p for p in qs(url).get("id", "").split(",") if p]
        return ok(efetch_xml(ids, missing=skip_abstract))

    transport.add(lambda u: is_esummary(u) and db_of(u) == "pubmed", on_summary)
    transport.add(lambda u: is_efetch(u) and db_of(u) == "pubmed", on_fetch)


def pubmed_count_then_pages(
    transport: ScriptedTransport,
    *,
    count: int,
    translation: str = "sepsis AND statin",
    warnings: Optional[List[str]] = None,
    fail_retstart: Optional[int] = None,
    fail_status: int = 500,
    short_retstart: Optional[int] = None,
    short_received: int = 1,
    overlap_at: Optional[int] = None,
) -> None:
    def on_search(url: str):
        params = qs(url)
        if db_of(url) != "pubmed":
            return None
        retmax = int(params.get("retmax") or "0")
        retstart = int(params.get("retstart") or "0")
        if retmax == 0:
            return ok(
                esearch_xml(count, [], retstart=0, translation=translation, warnings=warnings)
            )
        if fail_retstart is not None and retstart == fail_retstart:
            return http(fail_status, b"error")
        if short_retstart is not None and retstart == short_retstart:
            ids = pubmed_ids_for(count, retstart, short_received)
            return ok(esearch_xml(count, ids, retstart=retstart, translation=translation))
        ids = pubmed_ids_for(count, retstart, retmax)
        if overlap_at is not None and retstart == overlap_at and ids:
            ids = [ids[0]] + ids  # duplicate first id of this page
        return ok(esearch_xml(count, ids, retstart=retstart, translation=translation))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)


def make_config(tmp_path, **kwargs) -> lit.SearchConfig:
    params = dict(
        email="dev@example.com",
        output_dir=str(tmp_path),
        compiled_query='"Sepsis"[MeSH Terms] OR "sepsis"[Title/Abstract]',
        query_version="2026-09-12.1",
        max_requests=200,
        page_size=2,
        id_batch_size=10,
        citation_page_size=2,
        timeout=15,
    )
    params.update(kwargs)
    return lit.SearchConfig(**params)


@pytest.fixture(autouse=True)
def _quiet_network(monkeypatch):
    monkeypatch.setattr(lit, "_sleep", lambda *_a, **_k: None)
    monkeypatch.delenv("NCBI_API_KEY", raising=False)


# ---------------------------------------------------------------------------
# 1. Plan compilation / validation / MeSH
# ---------------------------------------------------------------------------
def test_compile_mesh_and_freetext_blocks_and():
    plan = lit.validate_plan(json.loads(fx("literature_plan_ok.json")))
    query = lit.compile_pubmed_query(plan)
    assert '"Sepsis"[MeSH Terms]' in query
    assert '"sepsis"[Title/Abstract]' in query
    assert '"septic shock"[Title/Abstract]' in query
    assert '"Hydroxymethylglutaryl-CoA Reductase Inhibitors"[MeSH Terms]' in query
    assert '"statin"[Title/Abstract]' in query
    assert " AND " in query
    left, right = query.split(" AND ", 1)
    assert "Sepsis" in left
    assert "statin" in right.lower()
    assert "[Publication Type]" not in query
    assert "randomized" not in query.lower()
    assert "placebo" not in query.lower()
    assert "mortality" not in query.lower()


def test_compile_does_not_force_comparator_outcome_design():
    plan = lit.validate_plan(
        {
            "version": 1,
            "query_version": "v1",
            "concepts": [{"name": "population", "mesh": ["Sepsis"], "synonyms": ["sepsis"]}],
        }
    )
    query = lit.compile_pubmed_query(plan)
    assert query == '("Sepsis"[MeSH Terms] OR "sepsis"[Title/Abstract])'
    assert "comparator" not in query.lower()
    assert "outcome" not in query.lower()
    assert "trial" not in query.lower()


def test_plan_rejects_field_injection_and_malformed():
    with pytest.raises(lit.PlanError):
        lit.validate_plan(
            {
                "version": 1,
                "query_version": "v1",
                "concepts": [
                    {"name": "population", "mesh": ["Sepsis[MeSH Terms]"], "synonyms": []}
                ],
            }
        )
    with pytest.raises(lit.PlanError):
        lit.validate_plan(
            {
                "version": 1,
                "query_version": "v1",
                "concepts": [
                    {"name": "population", "synonyms": ['sepsis" OR "hack']}
                ],
            }
        )
    with pytest.raises(lit.PlanError):
        lit.validate_plan({"version": 2, "query_version": "v1", "concepts": []})
    with pytest.raises(lit.PlanError):
        lit.validate_plan(
            {
                "version": 1,
                "query_version": "v1",
                "concepts": [{"name": "population", "mesh": ["Sepsis"]}],
                "extra": True,
            }
        )
    with pytest.raises(lit.PlanError):
        lit.validate_plan(
            {
                "version": 1,
                "query_version": "v1",
                "raw_query": "sepsis",
                "concepts": [{"name": "population", "synonyms": ["sepsis"]}],
            }
        )


def test_plan_preserves_query_version_and_raw_query():
    plan = lit.validate_plan(
        {"version": 1, "query_version": "kept-v3", "raw_query": "sepsis AND statin"}
    )
    assert plan["query_version"] == "kept-v3"
    assert lit.compile_pubmed_query(plan) == "sepsis AND statin"


def test_mesh_native_json_shape():
    rows = lit.parse_mesh_esummary(fx("literature_mesh_native_summary.json"))
    assert rows[0]["id"] == "68018805"
    assert rows[0]["ui"] == "D018805"
    assert rows[0]["heading"] == "Sepsis"
    assert rows[0]["record_type"] == "descriptor"
    assert "Septicemia" in rows[0]["terms"]
    assert "Sepsis" in rows[0]["terms"]


def test_mesh_supplementary_concept_not_certified_as_descriptor():
    body = json.loads(fx("literature_mesh_native_summary.json"))
    body["result"]["68018805"]["ds_recordtype"] = "supplementary concept"
    rows = lit.parse_mesh_esummary(json.dumps(body).encode())
    assert rows[0]["ui"] == ""


def test_mesh_lookup_resolved_and_unknown(tmp_path):
    transport = ScriptedTransport()

    def on_mesh_search(url: str):
        term = qs(url).get("term") or ""
        if "Sepsis" in term:
            return ok(fx("literature_mesh_sepsis_esearch.xml"))
        return ok(fx("literature_mesh_unknown_esearch.xml"))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "mesh", on_mesh_search)
    transport.add(
        lambda u: is_esummary(u) and db_of(u) == "mesh",
        ok(fx("literature_mesh_native_summary.json")),
    )
    resolved = lit.lookup_mesh_descriptor(
        "Sepsis", email="dev@example.com", transport=transport
    )
    assert resolved["status"] == "resolved"
    assert resolved["ui"] == "D018805"
    assert resolved["heading"] == "Sepsis"
    unknown = lit.lookup_mesh_descriptor(
        "NotARealMeshTermXYZ", email="dev@example.com", transport=transport
    )
    assert unknown["status"] == "unresolved"
    assert unknown["ui"] is None
    assert unknown["heading"] is None
    plan = {
        "version": 1,
        "query_version": "v1",
        "concepts": [
            {
                "name": "population",
                "mesh": ["Sepsis", "NotARealMeshTermXYZ"],
                "synonyms": ["sepsis"],
            }
        ],
        "raw_query": None,
    }
    query, unresolved = lit.compile_pubmed_query_with_qa(plan, [resolved, unknown])
    assert '"Sepsis"[MeSH Terms]' in query
    assert '"NotARealMeshTermXYZ"[MeSH Terms]' not in query
    assert '"NotARealMeshTermXYZ"[Title/Abstract]' in query
    assert unresolved == ["NotARealMeshTermXYZ"]
    assert "InventedHeading" not in query


def test_translated_query_warnings_are_recorded(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        if int(params.get("retmax") or "0") == 0:
            return ok(fx("literature_pubmed_esearch_warn.xml"))
        return ok(esearch_xml(2, ["11111111", "12121212"], retstart=int(params.get("retstart") or 0)))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=10), transport=transport)
    pubmed_audit = result["envelope"]["audit"]["pubmed"]
    translations = " ".join(t["query_translation"] for t in pubmed_audit["query_translations"])
    assert "Sepsis" in translations or "statin" in translations
    assert any(w["type"] == "PhraseIgnored" for w in pubmed_audit["warnings"])
    assert any(e["type"] == "PhraseNotFound" for e in pubmed_audit["errors"])
    assert result["envelope"]["audit"]["completion"]["scientific_relevance"] == "not_assessed"


# ---------------------------------------------------------------------------
# 2. Pagination, overlap, bounds, date split, short/fail pages
# ---------------------------------------------------------------------------
def test_multipage_search_collects_all_ids(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=5)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    starts = []
    for call in transport.calls:
        if is_esearch(call["url"]) and db_of(call["url"]) == "pubmed":
            params = qs(call["url"])
            if int(params.get("retmax") or "0") > 0:
                starts.append(int(params.get("retstart") or 0))
    assert 0 in starts and 2 in starts and 4 in starts
    ids = result["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"]
    assert ids == 5
    assert result["exit_code"] == 0
    assert result["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is True
    assert result["envelope"]["audit"]["completion"]["global_recall"] == "not_claimed"


def test_overlapping_ids_are_unique(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=4, overlap_at=2)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    audit = result["envelope"]["audit"]["pubmed"]
    assert audit["retrieved_unique_ids"] == 4
    assert audit["id_occurrences"] >= 5


def test_exact_max_records_bound_is_declared_complete(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=10)
    default_meta_handlers(transport)
    result = lit.run_literature_search(
        make_config(tmp_path, page_size=10, max_records=10), transport=transport
    )
    assert result["exit_code"] == 0
    assert result["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] == 10
    assert result["envelope"]["audit"]["pubmed"]["truncated_by_max_records"] is False

    transport2 = ScriptedTransport()
    pubmed_count_then_pages(transport2, count=10)
    default_meta_handlers(transport2)
    capped = lit.run_literature_search(
        make_config(tmp_path / "cap", page_size=10, max_records=4), transport=transport2
    )
    assert capped["exit_code"] == 2
    assert capped["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] == 4
    assert capped["envelope"]["audit"]["pubmed"]["truncated_by_max_records"] is True
    assert capped["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False


def test_date_split_when_over_9999(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        mindate = params.get("mindate") or ""
        maxdate = params.get("maxdate") or ""
        retmax = int(params.get("retmax") or "0")
        retstart = int(params.get("retstart") or "0")
        if not mindate or not maxdate:
            return ok(esearch_xml(12000, []))
        start = lit.parse_pdat(mindate)
        stop = lit.parse_pdat(maxdate, end=True)
        days = (stop - start).days + 1
        if days > 40:
            count = 12000
        else:
            count = 3
        if retmax == 0:
            return ok(esearch_xml(count, []))
        ids = [str(20000000 + retstart + i) + mindate.replace("/", "")[-2:] for i in range(min(retmax, count - retstart))]
        return ok(esearch_xml(count, ids, retstart=retstart))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            mindate="2020/01/01",
            maxdate="2020/12/31",
        ),
        transport=transport,
    )
    partitions = result["envelope"]["audit"]["pubmed"]["partitions"]
    assert len(partitions) >= 2
    assert all(int(p["count"]) <= lit.PUBMED_ID_CEILING for p in partitions)
    assert result["exit_code"] == 0
    assert result["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] >= 3


def test_unsplittable_single_day_is_incomplete(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        return ok(esearch_xml(12000, []))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    result = lit.run_literature_search(
        make_config(tmp_path, mindate="2020/06/15", maxdate="2020/06/15"),
        transport=transport,
    )
    assert result["exit_code"] == 2
    assert result["envelope"]["audit"]["pubmed"].get("coverage_reason")
    assert "single" in (result["reason"] + result["envelope"]["degraded_reason"]).lower() or (
        result["envelope"]["audit"]["pubmed"]["partitions"]
        and result["envelope"]["audit"]["pubmed"]["partitions"][0]["status"] == "unsplittable_day"
    )
    assert result["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False


def test_no_dates_over_9999_recommends_bounds(tmp_path):
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        ok(esearch_xml(12000, [])),
    )
    result = lit.run_literature_search(make_config(tmp_path), transport=transport)
    assert result["exit_code"] == 2
    reason = result["envelope"]["audit"]["pubmed"]["coverage_reason"]
    assert "9999" in reason
    assert "mindate" in reason and "maxdate" in reason
    assert result["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] == 0


def test_short_page_is_not_complete(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=6, short_retstart=2, short_received=1)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    assert result["exit_code"] == 2
    assert result["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False
    assert any(
        page.get("status") == "short_page"
        for part in result["envelope"]["audit"]["pubmed"]["partitions"]
        for page in part.get("pages") or []
    )


def test_summary_failure_distinct_from_abstract_unavailable(tmp_path):
    def failing_summary(url: str):
        ids = [p for p in qs(url).get("id", "").split(",") if p]
        if "10000002" in ids:
            rows = [{"pmid": pmid} for pmid in ids if pmid != "10000002"]
            return ok(esummary_xml(rows))
        return ok(esummary_xml([{"pmid": pmid} for pmid in ids]))

    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=3)
    transport.add(lambda u: is_esummary(u) and db_of(u) == "pubmed", failing_summary)
    transport.add(
        lambda u: is_efetch(u) and db_of(u) == "pubmed",
        lambda u: ok(efetch_xml([p for p in qs(u).get("id", "").split(",") if p], missing=["10000001"])),
    )
    result = lit.run_literature_search(make_config(tmp_path, page_size=10), transport=transport)
    audit = result["envelope"]["audit"]["pubmed"]
    assert "10000002" in audit["summary_failures"]
    assert "10000001" in audit["abstract_unavailable"]
    assert "10000002" not in audit["abstract_unavailable"]
    assert result["exit_code"] == 2


# ---------------------------------------------------------------------------
# 3. Checkpoint / resume
# ---------------------------------------------------------------------------
def test_resume_retries_failed_page_and_does_not_false_complete(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=6, fail_retstart=2, fail_status=500)
    default_meta_handlers(transport)
    first = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    assert first["exit_code"] == 2
    assert first["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False
    checkpoint = json.loads((tmp_path / lit.CHECKPOINT_NAME).read_text())
    assert checkpoint["pubmed"]["failed_page"] is True
    failed_pages = [
        page
        for part in checkpoint["pubmed"]["partitions"]
        for page in part["pages"]
        if page.get("status") == "failed"
    ]
    assert failed_pages
    assert failed_pages[0]["retstart"] == 2

    transport2 = ScriptedTransport()
    pubmed_count_then_pages(transport2, count=6)
    default_meta_handlers(transport2)
    resumed = lit.run_literature_search(
        make_config(tmp_path, page_size=2),
        transport=transport2,
        checkpoint=checkpoint,
    )
    retried = [
        qs(c["url"]).get("retstart")
        for c in transport2.calls
        if is_esearch(c["url"]) and int(qs(c["url"]).get("retmax") or 0) > 0
    ]
    assert "2" in retried
    assert resumed["exit_code"] == 0
    assert resumed["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] == 6


def test_resume_rejects_changed_config(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=2)
    default_meta_handlers(transport)
    first = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    checkpoint = first["checkpoint"]
    with pytest.raises(lit.CheckpointError):
        lit.run_literature_search(
            make_config(tmp_path, page_size=2, max_records=1, query_version="changed"),
            transport=transport,
            checkpoint=checkpoint,
        )


def test_does_not_overwrite_non_owned_user_file(tmp_path):
    notes = tmp_path / "user-notes.txt"
    notes.write_text("keep me", encoding="utf-8")
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=1)
    default_meta_handlers(transport)
    lit.run_literature_search(make_config(tmp_path, page_size=10), transport=transport)
    assert notes.read_text(encoding="utf-8") == "keep me"
    assert (tmp_path / lit.LITERATURE_NAME).is_file()
    assert (tmp_path / lit.CHECKPOINT_NAME).is_file()


# ---------------------------------------------------------------------------
# 4. Known PMIDs vs citation hit
# ---------------------------------------------------------------------------
def test_known_paper_search_miss_despite_citation_hit(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        retmax = int(params.get("retmax") or "0")
        if retmax == 0:
            return ok(esearch_xml(1, [], translation="sepsis"))
        return ok(esearch_xml(1, ["11111111"], retstart=0))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    transport.add(
        lambda u: "/MED/11111111/references/" in u and "/1/" in u,
        ok(fx("literature_epmc_references_p1.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/references/" in u and "/2/" in u,
        ok(fx("literature_epmc_references_p2.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/citations/" in u and "/1/" in u,
        ok(fx("literature_epmc_citations_p1.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/citations/" in u and "/2/" in u,
        ok(fx("literature_epmc_citations_p2.json")),
    )
    # Depth-1 nodes must not be expanded when depth=1, but if requested they
    # would 404; keep unhandled to fail the test if we loop.
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            known_pmids=["99999999"],
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=20,
        ),
        transport=transport,
    )
    known = result["envelope"]["audit"]["known_items"]
    assert "99999999" not in known["recovered_by_primary_search"]
    missing = {row["pmid"]: row for row in known["missing"]}
    assert "99999999" in missing
    assert missing["99999999"]["reason"] == "not_in_primary_search_ids"
    assert missing["99999999"]["checks"]["found_via_citation"] is True
    assert missing["99999999"]["checks"]["citation_hit_is_not_primary_recovery"] is True
    edges = result["envelope"]["audit"]["citations"]["edges"]
    assert any(e["to_pmid"] == "99999999" and e["direction"] == "forward" for e in edges)


# ---------------------------------------------------------------------------
# 5. Citations: direction, multipage, cycle, budget, failure
# ---------------------------------------------------------------------------
def test_native_europepmc_med_id_is_a_pmid():
    parsed = lit.parse_europepmc_links(fx("literature_epmc_native_citations.json"), "citations")
    assert parsed["records"][0]["pmid"] == "42335479"
    item = lit._citation_item(parsed["records"][0], direction="forward", from_pmid="26965542", depth=1)
    assert item["pmid"] == "42335479"


def test_non_med_numeric_id_is_not_a_pmid():
    body = json.loads(fx("literature_epmc_native_citations.json"))
    body["citationList"]["citation"][0]["source"] = "PPR"
    parsed = lit.parse_europepmc_links(json.dumps(body).encode(), "citations")
    assert parsed["records"][0]["pmid"] == ""
    assert parsed["records"][0]["id"] == "42335479"
    assert parsed["records"][0]["source"] == "PPR"


def test_citation_direction_and_multipage_both_ways(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        if int(params.get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    transport.add(
        lambda u: "/MED/11111111/references/" in u and "/1/" in u,
        ok(fx("literature_epmc_references_p1.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/references/" in u and "/2/" in u,
        ok(fx("literature_epmc_references_p2.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/citations/" in u and "/1/" in u,
        ok(fx("literature_epmc_citations_p1.json")),
    )
    transport.add(
        lambda u: "/MED/11111111/citations/" in u and "/2/" in u,
        ok(fx("literature_epmc_citations_p2.json")),
    )
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=20,
        ),
        transport=transport,
    )
    edges = result["envelope"]["audit"]["citations"]["edges"]
    backward = [e for e in edges if e["direction"] == "backward"]
    forward = [e for e in edges if e["direction"] == "forward"]
    assert {e["to_pmid"] for e in backward} == {"22222222", "33333333", "44444444"}
    assert {e["to_pmid"] for e in forward} == {"55555555", "66666666", "99999999"}
    ref_pages = [c["url"] for c in transport.calls if "/references/" in c["url"]]
    cite_pages = [c["url"] for c in transport.calls if "/citations/" in c["url"]]
    assert any("/1/" in u for u in ref_pages) and any("/2/" in u for u in ref_pages)
    assert any("/1/" in u for u in cite_pages) and any("/2/" in u for u in cite_pages)
    assert result["envelope"]["audit"]["citations"]["index_coverage"] == (
        "europepmc_citation_index_not_global"
    )
    assert result["envelope"]["audit"]["citations"]["global_citation_completeness"] == "not_claimed"


def test_citation_cycle_depth_and_budget(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        if int(qs(url).get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)

    def on_epmc(url: str):
        if "/MED/11111111/references/" in url:
            return ok(fx("literature_epmc_cycle_refs.json"))
        if "/MED/11111111/citations/" in url:
            return ok(b'{"hitCount":0,"citationList":{"citation":[]}}')
        if "/MED/22222222/citations/" in url:
            return ok(fx("literature_epmc_cycle_cites.json"))
        if "/MED/22222222/references/" in url:
            return ok(b'{"hitCount":0,"referenceList":{"reference":[]}}')
        raise AssertionError(url)

    transport.add(lambda u: "europepmc" in u, on_epmc)
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=2,
            citation_budget=20,
        ),
        transport=transport,
    )
    expanded = [c["url"] for c in transport.calls if "europepmc" in c["url"]]
    assert sum("/MED/11111111/" in u for u in expanded) >= 1
    assert sum("/MED/22222222/" in u for u in expanded) >= 1
    assert sum(u.count("/MED/11111111/") for u in expanded)
    # 111 expanded once despite 222 citing it (cycle).
    expand_111 = [u for u in expanded if "/MED/11111111/" in u]
    assert len(expand_111) == 2  # references + citations, not a second round

    budgeted = ScriptedTransport()
    budgeted.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(budgeted)
    budgeted.add(lambda u: "europepmc" in u, on_epmc)
    limited = lit.run_literature_search(
        make_config(
            tmp_path / "budget",
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=2,
            citation_budget=1,
        ),
        transport=budgeted,
    )
    assert limited["envelope"]["audit"]["citations"]["truncated_by_budget"] is True
    assert limited["envelope"]["audit"]["citations"]["unexpanded"]
    assert limited["exit_code"] == 2
    assert limited["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False


def test_citation_failure_is_not_zero_or_complete(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        if int(qs(url).get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    transport.add(lambda u: "/references/" in u, http(500, b"nope"))
    transport.add(lambda u: "/citations/" in u, ok(fx("literature_epmc_citations_absent.json")))
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=20,
        ),
        transport=transport,
    )
    failures = result["envelope"]["audit"]["citations"]["failures"]
    assert any(f.get("error") in {"http_5xx", "absent_list"} for f in failures)
    assert all(f.get("not_global_zero") for f in failures)
    assert result["exit_code"] == 2
    assert result["envelope"]["audit"]["completion"]["global_recall"] == "not_claimed"
    assert result["envelope"]["audit"]["citations"]["global_citation_completeness"] == "not_claimed"


# ---------------------------------------------------------------------------
# 6. Dedup, PHI, API key
# ---------------------------------------------------------------------------
def test_dedup_doi_pmid_keeps_citation_provenance(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        if int(qs(url).get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    def on_summary(url: str):
        ids = [p for p in qs(url).get("id", "").split(",") if p]
        rows = []
        for pmid in ids:
            doi = "10.1000/rf-lit-001" if pmid == "11111111" else f"10.1000/rf-{pmid}"
            rows.append({"pmid": pmid, "doi": doi, "title": f"Title {pmid}"})
        return ok(esummary_xml(rows))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    transport.add(lambda u: is_esummary(u) and db_of(u) == "pubmed", on_summary)
    transport.add(
        lambda u: is_efetch(u),
        lambda u: ok(efetch_xml([p for p in qs(u).get("id", "").split(",") if p])),
    )
    transport.add(
        lambda u: "/references/" in u,
        ok(b'{"hitCount":0,"referenceList":{"reference":[]}}'),
    )
    transport.add(lambda u: "/citations/" in u, ok(fx("literature_epmc_citations_p1.json")))
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=10,
        ),
        transport=transport,
    )
    matches = [
        it
        for it in result["envelope"]["items"]
        if pubmed_search.normalize_doi(it.get("doi") or "") == "10.1000/rf-lit-001"
    ]
    assert len(matches) == 1
    kinds = {p.get("kind") for p in matches[0]["provenance"]}
    assert "pubmed_esearch" in kinds
    assert "citation" in kinds
    assert "pubmed" in matches[0]["sources"]
    assert "europepmc" in matches[0]["sources"]


def test_phi_blocks_outbound_and_does_not_echo(tmp_path, capsys):
    transport = ScriptedTransport()
    query = f"sepsis patient {RRN_DISPLAY}"
    with pytest.raises(pubmed_search.QueryRejectedError) as caught:
        lit.run_literature_search(make_config(tmp_path, compiled_query=query), transport=transport)
    assert transport.calls == []
    message = str(caught.value)
    assert RRN not in message
    assert RRN_DISPLAY not in message
    rc = lit.main(
        [
            "--query",
            query,
            "--email",
            "dev@example.com",
            "--output",
            str(tmp_path),
        ]
    )
    assert rc == 1
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert RRN not in blob
    assert RRN_DISPLAY not in blob
    assert not (tmp_path / lit.LITERATURE_NAME).exists()


def test_api_key_absent_from_audit_and_stdout(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NCBI_API_KEY", API_KEY)
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=1)
    default_meta_handlers(transport)
    lit._DEFAULT_TRANSPORT = transport
    try:
        rc = lit.main(
            [
                "--query",
                "sepsis",
                "--email",
                "dev@example.com",
                "--output",
                str(tmp_path),
            ]
        )
    finally:
        lit._DEFAULT_TRANSPORT = None
    assert rc == 0
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert API_KEY not in blob
    literature = (tmp_path / lit.LITERATURE_NAME).read_text(encoding="utf-8")
    checkpoint = (tmp_path / lit.CHECKPOINT_NAME).read_text(encoding="utf-8")
    assert API_KEY not in literature
    assert API_KEY not in checkpoint
    envelope = json.loads(literature)
    assert envelope["audit"]["api_key_present"] is True
    dumped = json.dumps(envelope)
    assert "api_key" not in dumped.lower() or '"api_key_present"' in dumped
    assert API_KEY not in dumped
    params = json.dumps(envelope.get("source_logs") or {})
    assert API_KEY not in params


# ---------------------------------------------------------------------------
# 7. CLI
# ---------------------------------------------------------------------------
def test_cli_plan_and_query_are_mutex():
    parser = lit.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "--plan",
                "p.json",
                "--query",
                "sepsis",
                "--email",
                "dev@example.com",
                "--output",
                "/tmp/x",
            ]
        )


def test_cli_plan_run_writes_machine_summary(tmp_path, capsys):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=1)
    default_meta_handlers(transport)
    lit._DEFAULT_TRANSPORT = transport
    try:
        rc = lit.main(
            [
                "--plan",
                str(FIXTURE_DIR / "literature_plan_ok.json"),
                "--email",
                "dev@example.com",
                "--output",
                str(tmp_path),
                "--max-records",
                "5",
            ]
        )
    finally:
        lit._DEFAULT_TRANSPORT = None
    assert rc == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["status"] == "complete"
    assert summary["paths"]["literature"].endswith(lit.LITERATURE_NAME)
    assert summary["counts"]["unique_ids"] == 1
    assert summary["global_recall"] == "not_claimed"
    assert "exhaustive" not in json.dumps(summary).lower()
    envelope = json.loads((tmp_path / lit.LITERATURE_NAME).read_text())
    assert envelope["query_version"] == "2026-09-12.1"
    assert envelope["helper"] == "literature_search"
    item = envelope["items"][0]
    for key in pubmed_search.ITEM_SCHEMA_KEYS:
        assert key in item


def test_cli_invalid_plan_exit_1(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    rc = lit.main(
        ["--plan", str(bad), "--email", "dev@example.com", "--output", str(tmp_path / "out")]
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "invalid_input" in err


def test_retries_429_then_succeeds(tmp_path):
    transport = ScriptedTransport()
    hits = {"n": 0}

    def on_search(url: str):
        params = qs(url)
        if int(params.get("retmax") or "0") == 0:
            hits["n"] += 1
            if hits["n"] == 1:
                return http(429, b"slow")
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=10), transport=transport)
    assert result["exit_code"] == 0
    assert hits["n"] >= 2


def _date_split_search(url: str, *, leaf_fail: Optional[str] = None, leaf_probes: Optional[Dict[str, int]] = None):
    params = qs(url)
    mindate = params.get("mindate") or ""
    maxdate = params.get("maxdate") or ""
    retmax = int(params.get("retmax") or "0")
    retstart = int(params.get("retstart") or "0")
    if not mindate or not maxdate:
        return ok(esearch_xml(12000, []))
    start = lit.parse_pdat(mindate)
    stop = lit.parse_pdat(maxdate, end=True)
    days = (stop - start).days + 1
    if days > 40:
        return ok(esearch_xml(12000, []))
    if leaf_probes is not None and retmax == 0:
        leaf_probes["n"] = leaf_probes.get("n", 0) + 1
        if leaf_fail == "interrupt" and leaf_probes["n"] >= 2:
            raise KeyboardInterrupt("simulated crash")
        if leaf_fail == "http" and leaf_probes["n"] >= 2:
            return http(500, b"error")
    count = 3
    if retmax == 0:
        return ok(esearch_xml(count, []))
    ids = [
        str(20000000 + retstart + i) + mindate.replace("/", "")[-2:]
        for i in range(min(retmax, count - retstart))
    ]
    return ok(esearch_xml(count, ids, retstart=retstart))


def test_mesh_entry_term_maps_to_preferred_descriptor():
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "mesh",
        ok(fx("literature_mesh_sepsis_esearch.xml")),
    )
    transport.add(
        lambda u: is_esummary(u) and db_of(u) == "mesh",
        ok(fx("literature_mesh_native_summary.json")),
    )
    resolved = lit.lookup_mesh_descriptor(
        "Septicemia", email="dev@example.com", transport=transport
    )
    assert resolved["status"] == "resolved"
    assert resolved["heading"] == "Sepsis"
    assert resolved["ui"] == "D018805"
    assert resolved["matched_term"] == "Septicemia"
    query, unresolved = lit.compile_pubmed_query_with_qa(
        {
            "version": 1,
            "query_version": "v1",
            "concepts": [{"name": "population", "mesh": ["Septicemia"], "synonyms": []}],
            "raw_query": None,
        },
        [resolved],
    )
    assert '"Sepsis"[MeSH Terms]' in query
    assert '"Septicemia"[MeSH Terms]' not in query
    assert unresolved == []


def test_mesh_supplementary_record_is_not_certified_descriptor():
    body = json.loads(fx("literature_mesh_native_summary.json"))
    body["result"]["68018805"]["ds_recordtype"] = "supplementary concept"
    rows = lit.parse_mesh_esummary(json.dumps(body).encode())
    assert rows[0]["ui"] == ""
    assert rows[0]["record_type"] == "supplementary concept"
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "mesh",
        ok(fx("literature_mesh_sepsis_esearch.xml")),
    )
    transport.add(
        lambda u: is_esummary(u) and db_of(u) == "mesh",
        ok(json.dumps(body).encode()),
    )
    row = lit.lookup_mesh_descriptor("Sepsis", email="dev@example.com", transport=transport)
    assert row["status"] == "unresolved"
    assert row["ui"] is None


def test_duplicate_pages_unique_less_than_count_is_incomplete(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        retmax = int(params.get("retmax") or "0")
        retstart = int(params.get("retstart") or "0")
        if retmax == 0:
            return ok(esearch_xml(4, []))
        return ok(esearch_xml(4, ["1", "2"], retstart=retstart))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    result = lit.run_literature_search(make_config(tmp_path, page_size=2), transport=transport)
    assert result["exit_code"] == 2
    audit = result["envelope"]["audit"]["pubmed"]
    assert audit["retrieved_unique_ids"] == 2
    assert audit["count_mismatch"] is True
    assert result["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False
    assert result["envelope"]["audit"]["pubmed"]["snapshot"]["method"] == "esearch_usehistory"


def test_date_split_crash_on_disk_resumes_remaining_range(tmp_path):
    probes = {"n": 0}
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u, leaf_fail="interrupt", leaf_probes=probes),
    )
    default_meta_handlers(transport)
    with pytest.raises(KeyboardInterrupt):
        lit.run_literature_search(
            make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
            transport=transport,
        )
    checkpoint_path = tmp_path / lit.CHECKPOINT_NAME
    assert checkpoint_path.is_file()
    saved = json.loads(checkpoint_path.read_text())
    assert saved["pubmed"]["partitions"]
    assert any(
        q.get("status") in {"pending", "probing", "failed_probe"}
        for q in saved["pubmed"]["range_queue"]
    )
    first_ids = list(saved["pubmed"]["unique_ids"])
    assert first_ids

    resume_transport = ScriptedTransport()
    resume_transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u),
    )
    default_meta_handlers(resume_transport)
    resumed = lit.run_literature_search(
        make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
        transport=resume_transport,
        checkpoint=saved,
    )
    esearch_calls = [
        c for c in resume_transport.calls if is_esearch(c["url"]) and db_of(c["url"]) == "pubmed"
    ]
    assert esearch_calls, "resume must call remaining partitions"
    assert resumed["exit_code"] == 0
    assert resumed["envelope"]["audit"]["pubmed"]["retrieved_unique_ids"] > len(first_ids)
    assert set(first_ids) <= set(resumed["envelope"]["audit"]["pubmed"].get("partitions") and resumed["checkpoint"]["pubmed"]["unique_ids"])


def test_date_split_failed_probe_before_partition_is_retried(tmp_path):
    probes = {"n": 0}
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u, leaf_fail="http", leaf_probes=probes),
    )
    default_meta_handlers(transport)
    first = lit.run_literature_search(
        make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
        transport=transport,
    )
    assert first["exit_code"] == 2
    saved = json.loads((tmp_path / lit.CHECKPOINT_NAME).read_text())
    assert any(q.get("status") == "failed_probe" for q in saved["pubmed"]["range_queue"])
    assert all(p.get("status") != "failed_page" for p in saved["pubmed"]["partitions"])
    kept = list(saved["pubmed"]["unique_ids"])

    resume_transport = ScriptedTransport()
    resume_transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u),
    )
    default_meta_handlers(resume_transport)
    resumed = lit.run_literature_search(
        make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
        transport=resume_transport,
        checkpoint=saved,
    )
    assert [c for c in resume_transport.calls if is_esearch(c["url"])]
    assert resumed["exit_code"] == 0
    assert set(kept) <= set(resumed["checkpoint"]["pubmed"]["unique_ids"])


def test_inconsistent_checkpoint_missing_leaf_is_repaired(tmp_path):
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u),
    )
    default_meta_handlers(transport)
    first = lit.run_literature_search(
        make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
        transport=transport,
    )
    assert first["exit_code"] == 0
    saved = json.loads((tmp_path / lit.CHECKPOINT_NAME).read_text())
    saved["pubmed"]["partitions"] = saved["pubmed"]["partitions"][:1]
    saved["pubmed"]["range_queue"] = []
    saved["pubmed"]["unique_ids"] = list(saved["pubmed"]["partitions"][0].get("ids") or [])
    saved["status"] = "in_progress"
    saved["phase"] = "pubmed_ids"
    (tmp_path / lit.CHECKPOINT_NAME).write_text(json.dumps(saved), encoding="utf-8")

    resume_transport = ScriptedTransport()
    resume_transport.add(
        lambda u: is_esearch(u) and db_of(u) == "pubmed",
        lambda u: _date_split_search(u),
    )
    default_meta_handlers(resume_transport)
    resumed = lit.run_literature_search(
        make_config(tmp_path, page_size=10, mindate="2020/01/01", maxdate="2020/12/31"),
        transport=resume_transport,
        checkpoint=saved,
    )
    assert resume_transport.calls, "repair must fetch the missing range"
    assert resumed["exit_code"] == 0
    assert len(resumed["checkpoint"]["pubmed"]["partitions"]) >= 2


def test_max_requests_leaves_metadata_pending(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=5)
    default_meta_handlers(transport)
    result = lit.run_literature_search(
        make_config(tmp_path, page_size=10, max_requests=2, id_batch_size=10),
        transport=transport,
    )
    assert result["exit_code"] == 2
    audit = result["envelope"]["audit"]["pubmed"]
    assert audit["retrieved_unique_ids"] == 5
    assert len(result["envelope"]["items"]) == 0
    pending = audit["pending_metadata"] or audit["omitted_metadata"]
    assert len(pending) == 5
    assert result["checkpoint"]["phase"] != "export"
    assert result["envelope"]["audit"]["completion"]["retrieval_complete_for_declared_scope"] is False


def test_resume_retries_transient_metadata_error(tmp_path):
    transport = ScriptedTransport()
    pubmed_count_then_pages(transport, count=2)
    transport.add(lambda u: is_esummary(u) and db_of(u) == "pubmed", http(500, b"nope"))
    transport.add(
        lambda u: is_efetch(u),
        lambda u: ok(efetch_xml([p for p in qs(u).get("id", "").split(",") if p])),
    )
    first = lit.run_literature_search(make_config(tmp_path, page_size=10), transport=transport)
    assert first["exit_code"] == 2
    assert first["checkpoint"]["phase"] == "pubmed_meta"
    assert first["checkpoint"]["summary_failures"]

    resume_transport = ScriptedTransport()
    pubmed_count_then_pages(resume_transport, count=2)
    default_meta_handlers(resume_transport)
    resumed = lit.run_literature_search(
        make_config(tmp_path, page_size=10),
        transport=resume_transport,
        checkpoint=json.loads((tmp_path / lit.CHECKPOINT_NAME).read_text()),
    )
    assert any(is_esummary(c["url"]) for c in resume_transport.calls)
    assert resumed["exit_code"] == 0
    assert len(resumed["envelope"]["items"]) == 2


def test_citation_crash_after_references_resumes_forward(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        if int(qs(url).get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    calls = {"refs": 0}

    def on_epmc(url: str):
        if "/references/" in url:
            calls["refs"] += 1
            body = fx("literature_epmc_cycle_refs.json")
            if calls["refs"] == 1:
                class _Once(pubmed_search.HttpResponse):
                    pass

                resp = ok(body)

                def _get(*_a, **_k):
                    return resp

                return resp
            return ok(body)
        raise KeyboardInterrupt("crash after references")

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    transport.add(lambda u: "europepmc" in u, on_epmc)
    with pytest.raises(KeyboardInterrupt):
        lit.run_literature_search(
            make_config(
                tmp_path,
                page_size=10,
                seed_pmids=["11111111"],
                citation_depth=1,
                citation_budget=20,
            ),
            transport=transport,
        )
    saved = json.loads((tmp_path / lit.CHECKPOINT_NAME).read_text())
    assert "11111111" not in saved["citation"]["visited"]
    node = saved["citation"]["nodes"]["11111111"]
    assert node["directions"]["references"]["status"] in {"complete", "provider_zero"}
    assert node["directions"]["citations"]["status"] != "complete"

    resume_transport = ScriptedTransport()
    resume_transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(resume_transport)

    def on_epmc_resume(url: str):
        if "/references/" in url:
            return ok(fx("literature_epmc_cycle_refs.json"))
        if "/citations/" in url:
            return ok(fx("literature_epmc_cycle_cites.json"))
        raise AssertionError(url)

    resume_transport.add(lambda u: "europepmc" in u, on_epmc_resume)
    resumed = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=20,
        ),
        transport=resume_transport,
        checkpoint=saved,
    )
    cite_urls = [c["url"] for c in resume_transport.calls if "/citations/" in c["url"]]
    assert cite_urls, "resume must fetch the forward direction"
    assert any(e["direction"] == "forward" for e in resumed["envelope"]["audit"]["citations"]["edges"])
    keys = resumed["checkpoint"]["citation"]["edge_keys"]
    assert len(keys) == len(set(keys))


def test_citation_duplicate_pages_do_not_satisfy_hitcount(tmp_path):
    transport = ScriptedTransport()

    def on_search(url: str):
        if int(qs(url).get("retmax") or "0") == 0:
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    dup = json.dumps(
        {
            "hitCount": 3,
            "referenceList": {
                "reference": [
                    {
                        "id": "22222222",
                        "source": "MED",
                        "pmid": "22222222",
                        "doi": "10.1000/dup",
                        "title": "Dup",
                    }
                ]
            },
        }
    ).encode()

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    transport.add(lambda u: "/references/" in u, ok(dup))
    transport.add(lambda u: "/citations/" in u, ok(b'{"hitCount":0,"citationList":{"citation":[]}}'))
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            page_size=10,
            seed_pmids=["11111111"],
            citation_depth=1,
            citation_budget=20,
            citation_page_size=1,
        ),
        transport=transport,
    )
    failures = result["envelope"]["audit"]["citations"]["failures"]
    assert any(f.get("error") in {"duplicate_page", "short_page"} for f in failures)
    assert result["exit_code"] == 2


def test_retries_and_mesh_count_against_max_requests(tmp_path, monkeypatch):
    transport = ScriptedTransport()
    hits = {"n": 0}

    def on_mesh_search(url: str):
        return ok(fx("literature_mesh_sepsis_esearch.xml"))

    def on_search(url: str):
        if db_of(url) == "mesh":
            return on_mesh_search(url)
        params = qs(url)
        if int(params.get("retmax") or "0") == 0:
            hits["n"] += 1
            if hits["n"] == 1:
                return http(429, b"slow")
            return ok(esearch_xml(1, []))
        return ok(esearch_xml(1, ["11111111"]))

    transport.add(lambda u: is_esearch(u), on_search)
    transport.add(
        lambda u: is_esummary(u) and db_of(u) == "mesh",
        ok(fx("literature_mesh_native_summary.json")),
    )
    default_meta_handlers(transport)
    plan = {
        "version": 1,
        "query_version": "v1",
        "concepts": [{"name": "population", "mesh": ["Sepsis"], "synonyms": ["sepsis"]}],
    }
    config = make_config(tmp_path, page_size=10, validate_mesh=True, plan=plan, max_requests=50)
    result = lit.run_literature_search(config, transport=transport)
    assert result["exit_code"] == 0
    used = result["envelope"]["audit"]["requests"]["used"]
    assert used == len(transport.calls)
    assert used >= 4
    dumped = json.dumps(result["envelope"])
    assert "rf-test-ncbi-key" not in dumped


# ---------------------------------------------------------------------------
# Long E-utilities POST + MeSH descriptor selection
# ---------------------------------------------------------------------------
class _MemResponse:
    def __init__(self, status: int = 200, body: bytes = b""):
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _install_urlopen(monkeypatch, on_request):
    captured: List[Any] = []

    def fake_urlopen(req, timeout=15):
        captured.append(req)
        return on_request(req, timeout)

    monkeypatch.setattr(pubmed_search, "urlopen", fake_urlopen)
    return captured


def _lookup_mesh(term: str, ids: List[str], records: List[Dict[str, Any]]):
    transport = ScriptedTransport()
    transport.add(
        lambda u: is_esearch(u) and db_of(u) == "mesh",
        ok(esearch_xml(len(ids), ids)),
    )
    transport.add(
        lambda u: is_esummary(u) and db_of(u) == "mesh",
        ok(mesh_esummary_json(records)),
    )
    row = lit.lookup_mesh_descriptor(term, email="dev@example.com", transport=transport)
    return row, transport


MORTALITY_RECORDS = [
    {
        "uid": "81000401",
        "ui": "Q000401",
        "record_type": "qualifier",
        "terms": ["mortality"],
    },
    {
        "uid": "68009026",
        "ui": "D009336",
        "record_type": "descriptor",
        "terms": ["Mortality", "Death Rate", "Death Rates"],
    },
]
VASOCONSTRICTOR_RECORDS = [
    {
        "uid": "82014662",
        "ui": "",
        "record_type": "pharmacological action",
        "terms": ["Vasoconstrictor Agents"],
    },
    {
        "uid": "68014662",
        "ui": "D014662",
        "record_type": "descriptor",
        "terms": ["Vasoconstrictor Agents", "Vasoconstrictors"],
    },
]


def test_short_eutils_query_still_gets_via_urlopen(monkeypatch):
    captured = _install_urlopen(
        monkeypatch, lambda req, timeout: _MemResponse(200, esearch_xml(0, []))
    )
    transport = pubmed_search.UrlLibTransport()
    params = {
        "db": "pubmed",
        "term": "sepsis",
        "retmax": "0",
        "retstart": "0",
        "retmode": "xml",
        "tool": "researchfellow",
        "email": "dev@example.com",
    }
    resp, log = lit._safe_request(
        transport,
        f"{lit.EUTILS_BASE}/esearch.fcgi",
        params,
        source="pubmed",
        timeout=15,
    )
    assert resp.status == 200
    assert log["method"] == "GET"
    assert log["status"] == 200
    req = captured[0]
    assert req.get_method() == "GET"
    assert req.data is None
    query = qs(req.full_url)
    assert query["term"] == "sepsis"
    assert query["retmax"] == "0"


def test_long_eutils_query_posts_form_via_urlopen(monkeypatch):
    term = long_pubmed_term()
    captured = _install_urlopen(
        monkeypatch, lambda req, timeout: _MemResponse(200, esearch_xml(2519, []))
    )
    monkeypatch.setenv("NCBI_API_KEY", API_KEY)
    transport = pubmed_search.UrlLibTransport()
    params = {
        "db": "pubmed",
        "term": term,
        "retmax": "200",
        "retstart": "400",
        "mindate": "2020/01/01",
        "maxdate": "2024/12/31",
        "datetype": "pdat",
        "retmode": "xml",
        "usehistory": "y",
        "tool": "researchfellow",
        "email": "dev@example.com",
    }
    resp, log = lit._safe_request(
        transport,
        f"{lit.EUTILS_BASE}/esearch.fcgi",
        params,
        source="pubmed",
        timeout=15,
        add_ncbi_key=True,
    )
    assert resp.status == 200
    assert log["method"] == "POST"
    assert log["status"] == 200
    assert API_KEY not in json.dumps(log)
    assert log["params"]["api_key"] is True
    req = captured[0]
    assert req.get_method() == "POST"
    assert API_KEY not in req.full_url
    assert "api_key=" not in req.full_url
    assert req.data
    body = form_params(req.data)
    assert body["term"] == term
    assert body["mindate"] == "2020/01/01"
    assert body["maxdate"] == "2024/12/31"
    assert body["retstart"] == "400"
    assert body["retmax"] == "200"
    assert body["datetype"] == "pdat"
    assert body["usehistory"] == "y"
    assert body["api_key"] == API_KEY
    ctype = req.get_header("Content-type") or req.get_header("Content-Type")
    assert ctype == "application/x-www-form-urlencoded"


def test_path_url_and_non_eutils_stay_get_even_if_long(monkeypatch):
    term = long_pubmed_term()
    captured = _install_urlopen(
        monkeypatch, lambda req, timeout: _MemResponse(200, b'{"hitCount":0}')
    )
    transport = pubmed_search.UrlLibTransport()
    path_url = "https://www.ebi.ac.uk/europepmc/webservices/rest/MED/11111111/references/1/100/json"
    resp, log = lit._safe_request(
        transport,
        "https://www.ebi.ac.uk/europepmc/webservices/rest/MED/11111111/references",
        {"page": "1", "q": term},
        source="europepmc",
        timeout=15,
        path_url=path_url,
    )
    assert resp.status == 200
    assert log["method"] == "GET"
    req = captured[0]
    assert req.get_method() == "GET"
    assert req.data is None
    assert req.full_url == path_url


def test_phi_blocked_before_get_and_post(monkeypatch):
    captured = _install_urlopen(
        monkeypatch, lambda req, timeout: (_ for _ in ()).throw(AssertionError("HTTP must not fire"))
    )
    transport = pubmed_search.UrlLibTransport()
    short = {"term": f"sepsis patient {RRN_DISPLAY}"}
    long_term = long_pubmed_term() + f" {RRN_DISPLAY}"
    with pytest.raises(pubmed_search.QueryRejectedError):
        lit._safe_request(
            transport, f"{lit.EUTILS_BASE}/esearch.fcgi", short, source="pubmed", timeout=15
        )
    with pytest.raises(pubmed_search.QueryRejectedError):
        lit._safe_request(
            transport,
            f"{lit.EUTILS_BASE}/esearch.fcgi",
            {"term": long_term},
            source="pubmed",
            timeout=15,
        )
    assert captured == []


def test_post_429_retries_count_against_budget(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError

    term = long_pubmed_term()
    captured = []
    hits = {"n": 0}

    def on_request(req, timeout):
        captured.append(req)
        hits["n"] += 1
        if hits["n"] <= 2:
            raise HTTPError(req.full_url, 429, "slow", hdrs=None, fp=BytesIO(b"slow"))
        return _MemResponse(200, esearch_xml(1, []))

    _install_urlopen(monkeypatch, on_request)
    transport = pubmed_search.UrlLibTransport()
    budget = {"n": 0}

    def on_attempt() -> bool:
        budget["n"] += 1
        return True

    resp, log = lit._safe_request(
        transport,
        f"{lit.EUTILS_BASE}/esearch.fcgi",
        {"db": "pubmed", "term": term, "retmax": "0"},
        source="pubmed",
        timeout=15,
        on_attempt=on_attempt,
    )
    assert resp.status == 200
    assert log["method"] == "POST"
    assert hits["n"] == 3
    assert budget["n"] == 3
    assert all(req.get_method() == "POST" for req in captured)
    assert all("api_key=" not in req.full_url for req in captured)


def test_post_max_requests_blocks_before_further_http(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError

    term = long_pubmed_term()
    captured = []

    def on_request(req, timeout):
        captured.append(req)
        raise HTTPError(req.full_url, 429, "slow", hdrs=None, fp=BytesIO(b"slow"))

    _install_urlopen(monkeypatch, on_request)
    transport = pubmed_search.UrlLibTransport()
    budget = {"n": 0, "max": 1}

    def on_attempt() -> bool:
        if budget["n"] >= budget["max"]:
            return False
        budget["n"] += 1
        return True

    with pytest.raises(lit.ProviderError) as caught:
        lit._safe_request(
            transport,
            f"{lit.EUTILS_BASE}/esearch.fcgi",
            {"db": "pubmed", "term": term},
            source="pubmed",
            timeout=15,
            on_attempt=on_attempt,
        )
    assert caught.value.kind == "max_requests"
    assert len(captured) == 1
    assert captured[0].get_method() == "POST"


def test_legacy_get_only_transport_still_screens_and_counts():
    class GetOnly:
        def __init__(self) -> None:
            self.calls: List[str] = []

        def get(self, url: str, *, headers=None, timeout: int = 15):
            self.calls.append(url)
            raise AssertionError("PHI must not be sent")

    transport = GetOnly()
    with pytest.raises(pubmed_search.QueryRejectedError):
        lit._safe_request(
            transport,
            f"{lit.EUTILS_BASE}/esearch.fcgi",
            {"term": f"sepsis {RRN_DISPLAY}"},
            source="pubmed",
            timeout=15,
        )
    assert transport.calls == []

    class GetOnlyOk:
        def __init__(self) -> None:
            self.calls: List[str] = []

        def get(self, url: str, *, headers=None, timeout: int = 15):
            self.calls.append(url)
            return ok(esearch_xml(0, []))

    live = GetOnlyOk()
    budget = {"n": 0}

    def on_attempt() -> bool:
        budget["n"] += 1
        return True

    resp, log = lit._safe_request(
        live,
        f"{lit.EUTILS_BASE}/esearch.fcgi",
        {"db": "pubmed", "term": "sepsis", "retstart": "20"},
        source="pubmed",
        timeout=15,
        on_attempt=on_attempt,
    )
    assert resp.status == 200
    assert log["method"] == "GET"
    assert budget["n"] == 1
    assert live.calls
    assert "retstart=20" in live.calls[0]
    assert "term=sepsis" in live.calls[0]


def test_get_only_long_query_fails_before_network(monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", API_KEY)

    class GetOnly:
        def __init__(self) -> None:
            self.calls: List[Dict[str, Any]] = []

        def get(self, url: str, *, headers=None, timeout: int = 15):
            self.calls.append({"url": url, "headers": dict(headers or {})})
            raise AssertionError("GET must not be invoked when POST is required")

    transport = GetOnly()
    budget = {"n": 0}

    def on_attempt() -> bool:
        budget["n"] += 1
        return True

    with pytest.raises(lit.ProviderError) as caught:
        lit._safe_request(
            transport,
            f"{lit.EUTILS_BASE}/esearch.fcgi",
            {"db": "pubmed", "term": long_pubmed_term(), "retstart": "20"},
            source="pubmed",
            timeout=15,
            add_ncbi_key=True,
            on_attempt=on_attempt,
        )
    assert caught.value.kind == "unsupported_transport"
    assert caught.value.status is None
    assert transport.calls == []
    assert budget["n"] == 0
    message = str(caught.value)
    assert API_KEY not in message
    assert "api_key" not in message.lower()


def test_long_run_search_posts_and_keeps_pagination_params(tmp_path):
    term = long_pubmed_term()
    transport = ScriptedTransport()

    def on_search(url: str):
        params = qs(url)
        assert params["term"] == term
        assert params.get("mindate") == "2020/01/01"
        retmax = int(params.get("retmax") or "0")
        retstart = int(params.get("retstart") or "0")
        if retmax == 0:
            return ok(esearch_xml(3, [], translation=term))
        ids = pubmed_ids_for(3, retstart, retmax)
        return ok(esearch_xml(3, ids, retstart=retstart, translation=term))

    transport.add(lambda u: is_esearch(u) and db_of(u) == "pubmed", on_search)
    default_meta_handlers(transport)
    result = lit.run_literature_search(
        make_config(
            tmp_path,
            compiled_query=term,
            page_size=2,
            mindate="2020/01/01",
            maxdate="2024/12/31",
        ),
        transport=transport,
    )
    assert result["exit_code"] == 0
    esearch = [c for c in transport.calls if is_esearch(c["url"])]
    assert esearch
    assert all(c["method"] == "POST" for c in esearch)
    bodies = [call_params(c) for c in esearch]
    assert {p.get("retstart") for p in bodies} >= {"0", "2"}
    assert all(p["term"] == term for p in bodies)
    assert all(p.get("mindate") == "2020/01/01" for p in bodies)
    assert all(c["request_url"].endswith("esearch.fcgi") for c in esearch)
    assert all("api_key=" not in (c["request_url"] or "") for c in esearch)
    dumped = json.dumps(result["envelope"])
    assert API_KEY not in dumped
    assert result["envelope"]["query"] == term
    assert "method" in result["envelope"]["source_logs"]["pubmed"]
    assert result["envelope"]["source_logs"]["pubmed"]["method"] in {"GET", "POST"}


def test_mesh_prefers_descriptor_after_leading_qualifier():
    row, transport = _lookup_mesh(
        "Mortality",
        ["81000401", "68009026"],
        MORTALITY_RECORDS,
    )
    assert row["status"] == "resolved"
    assert row["ui"] == "D009336"
    assert row["heading"] == "Mortality"
    assert row["ncbi_id"] == "68009026"
    assert row["record_type"] == "descriptor"
    assert row["ncbi_id"] != "81000401"
    sum_calls = [c for c in transport.calls if is_esummary(c["url"])]
    assert len(sum_calls) == 1
    sent_ids = qs(sum_calls[0]["url"]).get("id") or ""
    assert "81000401" in sent_ids
    assert "68009026" in sent_ids
    assert [c["id"] for c in row["candidates"]] == ["81000401", "68009026"]
    query, unresolved = lit.compile_pubmed_query_with_qa(
        {
            "version": 1,
            "query_version": "v1",
            "concepts": [{"name": "outcome", "mesh": ["Mortality"], "synonyms": []}],
            "raw_query": None,
        },
        [row],
    )
    assert '"Mortality"[MeSH Terms]' in query
    assert unresolved == []


def test_mesh_prefers_descriptor_after_leading_pharmacological_action():
    row, transport = _lookup_mesh(
        "Vasoconstrictor Agents",
        ["82014662", "68014662"],
        VASOCONSTRICTOR_RECORDS,
    )
    assert row["status"] == "resolved"
    assert row["ui"] == "D014662"
    assert row["heading"] == "Vasoconstrictor Agents"
    assert row["ncbi_id"] == "68014662"
    assert row["record_type"] == "descriptor"
    assert [c["record_type"] for c in row["candidates"]] == [
        "pharmacological action",
        "descriptor",
    ]
    assert len([c for c in transport.calls if is_esummary(c["url"])]) == 1


def test_mesh_synonym_maps_to_descriptor_despite_leading_qualifier():
    row, _transport = _lookup_mesh(
        "Death Rate",
        ["81000401", "68009026"],
        MORTALITY_RECORDS,
    )
    assert row["status"] == "resolved"
    assert row["ui"] == "D009336"
    assert row["heading"] == "Mortality"
    assert row["matched_term"] == "Death Rate"


def test_mesh_only_qualifier_or_supplementary_stays_unresolved():
    qualifier_only, _ = _lookup_mesh("Mortality", ["81000401"], [MORTALITY_RECORDS[0]])
    assert qualifier_only["status"] == "unresolved"
    assert qualifier_only["ui"] is None
    assert qualifier_only["heading"] is None
    assert qualifier_only["ncbi_id"] == "81000401"
    assert qualifier_only["record_type"] == "qualifier"

    supplementary, _ = _lookup_mesh(
        "UnknownSCR",
        ["67999999"],
        [
            {
                "uid": "67999999",
                "ui": "C123456",
                "record_type": "supplementary concept",
                "terms": ["UnknownSCR"],
            }
        ],
    )
    assert supplementary["status"] == "unresolved"
    assert supplementary["ui"] is None
    assert supplementary["record_type"] == "supplementary concept"

    mismatched_descriptor, _ = _lookup_mesh(
        "Mortality",
        ["81000401", "68001234"],
        [
            MORTALITY_RECORDS[0],
            {
                "uid": "68001234",
                "ui": "D001234",
                "record_type": "descriptor",
                "terms": ["Longevity"],
            },
        ],
    )
    assert mismatched_descriptor["status"] == "unresolved"
    assert mismatched_descriptor["ui"] is None


def test_mesh_ambiguous_descriptors_are_not_fabricated():
    row, _transport = _lookup_mesh(
        "Mortality",
        ["68009026", "68001200"],
        [
            {
                "uid": "68009026",
                "ui": "D009336",
                "record_type": "descriptor",
                "terms": ["Mortality", "Death Rate"],
            },
            {
                "uid": "68001200",
                "ui": "D001200",
                "record_type": "descriptor",
                "terms": ["Mortality"],
            },
        ],
    )
    assert row["status"] == "unresolved"
    assert row["ui"] is None
    assert row["heading"] is None
    assert row["ncbi_id"] is None
    assert {c["ui"] for c in row["candidates"]} == {"D009336", "D001200"}
