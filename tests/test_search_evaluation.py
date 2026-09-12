"""evaluate_search.py — offline known-set evaluation of literature_search artifacts.

Uses helper-shaped checkpoint/envelope/citation-edge fixtures (not evaluator mocks).
The contract reference is tests/fixtures/search-evaluation-v1.json (SYNTHETIC IDs).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "evaluate_search.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
REFERENCE = FIXTURES / "search-evaluation-v1.json"

CHECKPOINT_KIND = "researchfellow.literature_search.checkpoint"
HELPER = "literature_search"
HELPER_VERSION = "0.6.0"
ACCESSED = "2026-09-12T00:00:00Z"

CASE_A_QUERY = '("synthetic condition"[Title/Abstract]) AND ("synthetic intervention"[Title/Abstract])'
CASE_B_QUERY = '("synthetic case b"[Title/Abstract]) AND ("synthetic control"[Title/Abstract])'
CASE_A_VERSION = "synthetic-2026-09-12.a"
CASE_B_VERSION = "synthetic-2026-09-12.b"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def sha256_utf8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def run_eval(reference: Path, runs: Path, output: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--reference",
            str(reference),
            "--runs",
            str(runs),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
    )


def empty_citation() -> Dict[str, Any]:
    return {
        "visited": [],
        "frontier": [],
        "nodes": {},
        "edges": [],
        "edge_keys": [],
        "failures": [],
        "items": [],
        "unexpanded": [],
        "truncated_by_budget": False,
        "truncated_by_depth": False,
        "index_coverage": "europepmc_citation_index_not_global",
        "global_citation_completeness": "not_claimed",
    }


def make_edge(
    from_pmid: str,
    *,
    to_pmid: str = "",
    to_doi: str = "",
    direction: str = "forward",
    depth: int = 1,
) -> Dict[str, Any]:
    rec_id = to_pmid or to_doi
    return {
        "from_pmid": from_pmid,
        "to_pmid": to_pmid,
        "to_doi": to_doi,
        "direction": direction,
        "provider": "europepmc",
        "provider_id": rec_id,
        "id": rec_id,
        "accessed": ACCESSED,
        "depth": depth,
        "source": "MED" if to_pmid else "unknown",
        "index_coverage": "europepmc_citation_index_not_global",
    }


def seed_node(pmid: str, *, complete: bool = True, truncated: bool = False) -> Dict[str, Any]:
    status = "complete" if complete else "pending"
    return {
        "depth": 0,
        "directions": {
            "references": {
                "page": 1,
                "seen_ids": [],
                "hit_count": 1,
                "status": status,
                "kind": "references",
                "direction": "backward",
            },
            "citations": {
                "page": 1,
                "seen_ids": [],
                "hit_count": 1,
                "status": "pending" if truncated else status,
                "kind": "citations",
                "direction": "forward",
            },
        },
    }


def make_checkpoint(
    *,
    compiled_query: str,
    query_version: str,
    unique_ids: List[str],
    mindate: str,
    maxdate: str,
    status: str = "complete",
    citation: Optional[Dict[str, Any]] = None,
    request_count: int = 8,
    citation_request_count: int = 0,
    truncated_by_max_requests: bool = False,
    fingerprint: str = "a" * 64,
    input_fingerprint: str = "b" * 64,
    items: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    cit = empty_citation() if citation is None else citation
    return {
        "kind": CHECKPOINT_KIND,
        "schema_version": 1,
        "helper": HELPER,
        "helper_version": HELPER_VERSION,
        "fingerprint": fingerprint,
        "input_fingerprint": input_fingerprint,
        "query_version": query_version,
        "compiled_query": compiled_query,
        "phase": "export" if status == "complete" else "citations",
        "status": status,
        "request_count": request_count,
        "citation_request_count": citation_request_count,
        "unresolved_mesh": [],
        "pubmed": {
            "partitions": [],
            "unique_ids": list(unique_ids),
            "query_translations": [compiled_query],
            "warnings": [],
            "errors": [],
            "coverage_reason": None if status == "complete" else "citation_budget",
            "truncated_by_max_records": False,
            "truncated_by_max_requests": truncated_by_max_requests,
            "short_page": False,
            "failed_page": False,
            "count_mismatch": False,
            "single_day_overload": False,
            "over_ceiling_no_dates": False,
            "root_range": {"mindate": mindate, "maxdate": maxdate},
            "root_count": len(unique_ids),
            "range_queue": [],
            "snapshot": None,
        },
        "items": list(items or []),
        "summary_failures": [],
        "pending_metadata": [],
        "omitted_metadata": [],
        "abstract_unavailable": [],
        "known_items": {
            "recovered_by_primary_search": list(unique_ids),
            "missing": [],
            "independent_set_size": 0,
            "independent_set_unavailable": True,
        },
        "citation": cit,
        "mesh_resolutions": [],
        "plan_notes": [],
        "updated_at": ACCESSED,
    }


def pubmed_item(pmid: str, doi: str = "") -> Dict[str, Any]:
    return {
        "pmid": pmid,
        "doi": doi,
        "title": f"SYNTHETIC title {pmid}",
        "sources": ["pubmed"],
        "provenance": [{"kind": "pubmed_esearch", "accessed": ACCESSED}],
        "abstract_status": "unavailable",
    }


def seed_item(pmid: str, doi: str = "") -> Dict[str, Any]:
    return {
        "pmid": pmid,
        "doi": doi,
        "title": f"SYNTHETIC seed {pmid}",
        "sources": ["seed"],
        "provenance": [{"kind": "manual_seed", "accessed": ACCESSED}],
        "abstract_status": "unavailable",
    }


def citation_item(pmid: str, doi: str, *, from_pmid: str, direction: str) -> Dict[str, Any]:
    return {
        "pmid": pmid,
        "doi": doi,
        "title": f"SYNTHETIC citation {pmid or doi}",
        "sources": ["europepmc"],
        "provenance": [
            {
                "kind": "citation",
                "direction": direction,
                "from_pmid": from_pmid,
                "provider": "europepmc",
                "depth": 1,
                "accessed": ACCESSED,
                "index_coverage": "europepmc_citation_index_not_global",
            }
        ],
        "abstract_status": "unavailable",
    }


def make_envelope(
    checkpoint: Dict[str, Any],
    *,
    items: Optional[List[Dict[str, Any]]] = None,
    retrieved_unique_ids: Optional[int] = None,
    extra_unique_ids_count: Optional[int] = None,
) -> Dict[str, Any]:
    pubmed = checkpoint["pubmed"]
    cit = checkpoint.get("citation") or empty_citation()
    unique_n = (
        extra_unique_ids_count
        if extra_unique_ids_count is not None
        else (retrieved_unique_ids if retrieved_unique_ids is not None else len(pubmed["unique_ids"]))
    )
    status = checkpoint["status"]
    reason = pubmed.get("coverage_reason") or (
        "complete_for_declared_scope" if status == "complete" else "citation_budget"
    )
    declared_complete = status == "complete"
    env_items = items if items is not None else [pubmed_item(pmid) for pmid in pubmed["unique_ids"]]
    return {
        "schema_version": "1",
        "helper": HELPER,
        "helper_version": HELPER_VERSION,
        "query": checkpoint["compiled_query"],
        "query_version": checkpoint["query_version"],
        "items": env_items,
        "failed_sources": [],
        "source_logs": {},
        "successful_sources": sorted({src for it in env_items for src in (it.get("sources") or [])}),
        "degraded": not declared_complete,
        "degraded_reason": "" if declared_complete else reason,
        "audit": {
            "helper": HELPER,
            "helper_version": HELPER_VERSION,
            "query_version": checkpoint["query_version"],
            "mesh_resolutions": [],
            "plan_notes": [],
            "pubmed": {
                "count": pubmed.get("root_count"),
                "retrieved_unique_ids": unique_n,
                "id_occurrences": unique_n,
                "query_translations": pubmed.get("query_translations") or [],
                "warnings": [],
                "errors": [],
                "partitions": [],
                "limit": 9999,
                "summary_failures": [],
                "pending_metadata": [],
                "omitted_metadata": [],
                "abstract_unavailable": [],
                "truncated_by_max_records": bool(pubmed.get("truncated_by_max_records")),
                "truncated_by_max_requests": bool(pubmed.get("truncated_by_max_requests")),
                "coverage_reason": pubmed.get("coverage_reason"),
                "snapshot": None,
                "range_queue": [],
                "root_range": pubmed.get("root_range"),
                "count_mismatch": bool(pubmed.get("count_mismatch")),
            },
            "query_qa": {"unresolved_mesh": []},
            "known_items": checkpoint.get("known_items")
            or {
                "recovered_by_primary_search": [],
                "missing": [],
                "independent_set_unavailable": True,
            },
            "citations": {
                "edges": cit.get("edges") or [],
                "visited": cit.get("visited") or [],
                "unexpanded": cit.get("unexpanded") or [],
                "failures": cit.get("failures") or [],
                "provider_zero": cit.get("provider_zero") or [],
                "truncated_by_budget": bool(cit.get("truncated_by_budget")),
                "truncated_by_depth": bool(cit.get("truncated_by_depth")),
                "nodes": cit.get("nodes") or {},
                "index_coverage": "europepmc_citation_index_not_global",
                "global_citation_completeness": "not_claimed",
            },
            "requests": {
                "used": int(checkpoint.get("request_count") or 0),
                "max": 1000,
                "citation_used": int(checkpoint.get("citation_request_count") or 0),
                "citation_max": 50,
            },
            "limits": {
                "max_records": None,
                "max_requests": 1000,
                "page_size": 200,
                "pubmed_id_ceiling": 9999,
                "citation_depth": 1 if (cit.get("edges") or cit.get("nodes")) else 0,
                "citation_budget": 50,
                "mindate": pubmed["root_range"]["mindate"],
                "maxdate": pubmed["root_range"]["maxdate"],
            },
            "failures": [],
            "api_key_present": False,
            "completion": {
                "retrieval_complete_for_declared_scope": declared_complete,
                "reason": reason,
                "scientific_relevance": "not_assessed",
                "global_recall": "not_claimed",
                "status": status,
            },
        },
    }


def write_run_dir(
    root: Path,
    name: str,
    checkpoint: Dict[str, Any],
    envelope: Dict[str, Any],
) -> Dict[str, str]:
    folder = root / name
    lit_path = write_json(folder / "literature.json", envelope)
    ck_path = write_json(folder / "literature-search.checkpoint.json", checkpoint)
    return {
        "literature_path": str(lit_path.relative_to(root)),
        "checkpoint_path": str(ck_path.relative_to(root)),
        "literature_sha256": sha256_file(lit_path),
        "checkpoint_sha256": sha256_file(ck_path),
    }


def make_probe(
    *,
    as_of: str = ACCESSED,
    requests: List[Dict[str, Any]],
) -> Dict[str, Any]:
    return {"schema_version": 1, "as_of": as_of, "requests": requests}


def probe_request(
    request_id: str,
    outcome: str,
    *,
    pmid: Optional[str] = None,
    doi: Optional[str] = None,
    evidence: Optional[Dict[str, Any]] = None,
    provider: str = "pubmed",
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "request_id": request_id,
        "provider": provider,
        "checked_at": ACCESSED,
        "outcome": outcome,
        "evidence": evidence if evidence is not None else {"method": "esearch_count", "count": 1},
        "response_sha256": "c" * 64,
    }
    if pmid is not None:
        row["pmid"] = pmid
    if doi is not None:
        row["doi"] = doi
    return row


def case_a_citation() -> Dict[str, Any]:
    seed = "89100004"
    edges = [
        make_edge(seed, to_pmid="89100002", to_doi="10.1000/synthetic.a2", direction="forward"),
        make_edge(seed, to_pmid="89100001", to_doi="10.1000/synthetic.a1", direction="backward"),
        make_edge(seed, to_pmid="", to_doi="10.1000/synthetic.a5", direction="backward"),
        make_edge(seed, to_pmid="89100004", to_doi="10.1000/synthetic.a4", direction="forward"),
    ]
    cit = empty_citation()
    cit["edges"] = edges
    cit["edge_keys"] = [
        f"{e['from_pmid']}|{e['to_pmid']}|{e['to_doi']}|{e['direction']}|{e['id']}|{e['provider']}"
        for e in edges
    ]
    cit["visited"] = [seed]
    cit["nodes"] = {seed: seed_node(seed)}
    cit["items"] = [
        citation_item("89100002", "10.1000/synthetic.a2", from_pmid=seed, direction="forward"),
        citation_item("89100001", "10.1000/synthetic.a1", from_pmid=seed, direction="backward"),
        citation_item("", "10.1000/synthetic.a5", from_pmid=seed, direction="backward"),
        citation_item("89100004", "10.1000/synthetic.a4", from_pmid=seed, direction="forward"),
    ]
    return cit


def write_standard_case_a(root: Path, *, citation_unique: Optional[List[str]] = None) -> Dict[str, Any]:
    primary_ids = ["89100001", "89100004"]
    primary_ck = make_checkpoint(
        compiled_query=CASE_A_QUERY,
        query_version=CASE_A_VERSION,
        unique_ids=primary_ids,
        mindate="2020-01-01",
        maxdate="2024-12-31",
        fingerprint="1" * 64,
        input_fingerprint="2" * 64,
        items=[pubmed_item("89100001", "10.1000/synthetic.a1"), pubmed_item("89100004", "10.1000/synthetic.a4")],
    )
    primary_env = make_envelope(
        primary_ck,
        items=[pubmed_item("89100001", "10.1000/synthetic.a1"), pubmed_item("89100004", "10.1000/synthetic.a4")],
    )
    cit = case_a_citation()
    cit_ids = list(citation_unique) if citation_unique is not None else list(primary_ids)
    citation_items = [
        pubmed_item("89100001", "10.1000/synthetic.a1"),
        pubmed_item("89100004", "10.1000/synthetic.a4"),
        seed_item("89100004", "10.1000/synthetic.a4"),
        *cit["items"],
    ]
    if "89100003" in cit_ids:
        citation_items.append(pubmed_item("89100003", "10.1000/synthetic.a3"))
    citation_ck = make_checkpoint(
        compiled_query=CASE_A_QUERY,
        query_version=CASE_A_VERSION,
        unique_ids=cit_ids,
        mindate="2020-01-01",
        maxdate="2024-12-31",
        citation=cit,
        citation_request_count=4,
        fingerprint="3" * 64,
        input_fingerprint="4" * 64,
        items=citation_items,
    )
    citation_env = make_envelope(citation_ck, items=citation_items)
    primary_run = write_run_dir(root, "case-a-primary", primary_ck, primary_env)
    citation_run = write_run_dir(root, "case-a-citation", citation_ck, citation_env)
    probe = make_probe(
        requests=[
            probe_request("req-a1", "indexed", pmid="89100001", doi="10.1000/synthetic.a1"),
            probe_request("req-a2", "indexed", pmid="89100002", doi="10.1000/synthetic.a2"),
            probe_request("req-a3", "indexed", pmid="89100003", doi="10.1000/synthetic.a3"),
            probe_request("req-a4", "indexed", pmid="89100004", doi="10.1000/synthetic.a4"),
            probe_request("req-a5", "indexed", doi="https://doi.org/10.1000/SYNTHETIC.A5"),
            probe_request(
                "req-a6",
                "unknown",
                pmid="89100006",
                evidence={"http_status": 503, "error": "http_5xx"},
            ),
            probe_request("req-a7", "indexed", pmid="89100007"),
            probe_request("req-unrelated", "indexed", pmid="77777777"),
        ]
    )
    probe_path = write_json(root / "case-a-probe.json", probe)
    return {
        "case_id": "synthetic-case-a",
        "query_version": CASE_A_VERSION,
        "helper_sha": "d" * 64,
        "query_sha256": sha256_utf8(CASE_A_QUERY),
        "seed_pmids": ["89100004"],
        "primary_run": primary_run,
        "citation_run": citation_run,
        "index_probe": {
            "path": str(probe_path.relative_to(root)),
            "sha256": sha256_file(probe_path),
            "as_of": ACCESSED,
        },
    }


def write_standard_case_b(root: Path) -> Dict[str, Any]:
    primary_ids = ["89100011"]
    ck = make_checkpoint(
        compiled_query=CASE_B_QUERY,
        query_version=CASE_B_VERSION,
        unique_ids=primary_ids,
        mindate="2018-01-01",
        maxdate="2023-12-31",
        fingerprint="5" * 64,
        input_fingerprint="6" * 64,
    )
    env = make_envelope(ck)
    primary_run = write_run_dir(root, "case-b-primary", ck, env)
    return {
        "case_id": "synthetic-case-b",
        "query_version": CASE_B_VERSION,
        "helper_sha": "d" * 64,
        "query_sha256": sha256_utf8(CASE_B_QUERY),
        "seed_pmids": [],
        "primary_run": primary_run,
        "citation_run": None,
        "index_probe": None,
    }


def write_runs(root: Path, cases: List[Dict[str, Any]]) -> Path:
    return write_json(root / "runs.json", {"schema_version": 1, "cases": cases})


# ---------------------------------------------------------------------------
# Contract / hand-calculated multi-case
# ---------------------------------------------------------------------------
def test_hand_calculated_multi_case_primary_and_citations(tmp_path: Path):
    """Case A: primary {a1,a4}, citation-new {a2,a5}, missing a3.
    Seed a4 is primary, not citation-new. a6 unresolved. a7 out of scope.
    Eligible-known = reviewed + eligible + indexed = {a1..a5} → 5.
    Combined eligible hits = {a1,a2,a4,a5} → 4/5.
    All-reference combined = 4/7.
    Case B: primary {b1}, no citation, no probe → eligible_n=0, eligible fraction null.
    All-reference = 1/2.
    """
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    runs = write_runs(tmp_path, [case_a, case_b])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    assert output.is_file()
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["never_claimed"]["global_recall"] == "not_claimed"
    assert payload["evaluation_status"] == "valid"
    assert payload["hash_semantics"] == "file_consistency_not_authenticity"

    by_id = {row["case_id"]: row for row in payload["cases"]}
    a = by_id["synthetic-case-a"]
    assert a["reference_n"] == 7
    assert a["scope_eligible_n"] == 5
    assert a["index_known_n"] == 6  # a1-a5 + a7; a6 unknown (HTTP 503)
    assert a["eligible_n"] == 5
    assert a["primary_hits"]["ids"] == ["synthetic-paper-a1", "synthetic-paper-a4"]
    assert a["primary_hits"]["n"] == 2
    assert a["citation_new_hits"]["ids"] == ["synthetic-paper-a2", "synthetic-paper-a5"]
    assert a["citation_new_hits"]["n"] == 2
    assert a["combined_hits"]["ids"] == [
        "synthetic-paper-a1",
        "synthetic-paper-a2",
        "synthetic-paper-a4",
        "synthetic-paper-a5",
    ]
    assert a["combined_hits"]["n"] == 4
    assert a["recovery"]["all_reference"]["fraction"] == pytest.approx(4 / 7)
    assert a["recovery"]["eligible_known"]["fraction"] == pytest.approx(4 / 5)
    assert a["unresolved_ids"] == ["synthetic-paper-a6"]
    missing = {row["id"]: row for row in a["missing"]}
    assert "synthetic-paper-a3" in missing
    assert missing["synthetic-paper-a3"]["reason"] == "not_recovered"
    assert missing["synthetic-paper-a3"]["evidence"]["index"]["request_id"] == "req-a3"
    assert "synthetic-paper-a2" not in missing
    assert a["status"] == "complete"
    assert a["never_claimed"]["global_recall"] == "not_claimed"
    assert a["provenance"]["helper_sha"] == "d" * 64
    assert a["provenance"]["helper_sha_verification"] == "caller_declared_not_verified"
    assert any("caller-recorded assertion" in row for row in a["provenance_limitations"])
    assert a["provenance"]["hash_semantics"] == "file_consistency_not_authenticity"

    b = by_id["synthetic-case-b"]
    assert b["reference_n"] == 2
    assert b["eligible_n"] == 0
    assert b["scope_eligible_n"] == 2
    assert b["index_known_n"] == 0
    assert b["primary_hits"]["ids"] == ["synthetic-paper-b1"]
    assert b["citation_new_hits"]["ids"] == []
    assert b["combined_hits"]["n"] == 1
    assert b["recovery"]["all_reference"]["fraction"] == pytest.approx(0.5)
    assert b["recovery"]["eligible_known"]["fraction"] is None
    assert b["recovery"]["eligible_known"]["denominator"] == 0


def test_seed_only_non_recovery(tmp_path: Path):
    """A self-edge and seed item do not create citation_new hits."""
    case_a = write_standard_case_a(tmp_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a4" in a["primary_hits"]["ids"]
    assert "synthetic-paper-a4" not in a["citation_new_hits"]["ids"]


def test_second_primary_only_exclusion(tmp_path: Path):
    """Paper present only in the citation run's unique_ids, with no edge, is not a hit."""
    case_a = write_standard_case_a(
        tmp_path, citation_unique=["89100001", "89100004", "89100003"]
    )
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a3" not in a["primary_hits"]["ids"]
    assert "synthetic-paper-a3" not in a["citation_new_hits"]["ids"]
    assert "synthetic-paper-a3" not in a["combined_hits"]["ids"]
    missing = {row["id"]: row for row in a["missing"]}
    assert missing["synthetic-paper-a3"]["reason"] == "second_primary_only"
    assert missing["synthetic-paper-a3"]["evidence"]["in_second_primary_only"] is True


def test_null_denominator(tmp_path: Path):
    reference = {
        "schema_version": 1,
        "frozen_at": ACCESSED,
        "source_refs": [{"id": "synthetic-source-1", "kind": "synthetic"}],
        "cases": [
            {
                "case_id": "synthetic-null-denom",
                "question": "SYNTHETIC unresolved-only case",
                "date_scope": {"mindate": "2020-01-01", "maxdate": "2024-12-31"},
                "reference_items": [
                    {
                        "id": "synthetic-paper-u1",
                        "pmid": "89100901",
                        "doi": "10.1000/synthetic.u1",
                        "source_ref": "synthetic-source-1",
                        "inclusion_reason": "SYNTHETIC unresolved",
                        "eligibility": "unknown",
                        "review_status": "unresolved",
                    }
                ],
            }
        ],
    }
    ref_path = write_json(tmp_path / "reference.json", reference)
    ck = make_checkpoint(
        compiled_query=CASE_A_QUERY,
        query_version="synthetic-null",
        unique_ids=["89100999"],
        mindate="2020-01-01",
        maxdate="2024-12-31",
    )
    env = make_envelope(ck)
    primary = write_run_dir(tmp_path, "primary", ck, env)
    runs = write_runs(
        tmp_path,
        [
            {
                "case_id": "synthetic-null-denom",
                "query_version": "synthetic-null",
                "helper_sha": "d" * 64,
                "query_sha256": sha256_utf8(CASE_A_QUERY),
                "seed_pmids": [],
                "primary_run": primary,
                "citation_run": None,
                "index_probe": None,
            }
        ],
    )
    output = tmp_path / "eval.json"
    proc = run_eval(ref_path, runs, output)
    assert proc.returncode == 0, proc.stderr
    case = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert case["eligible_n"] == 0
    assert case["recovery"]["eligible_known"]["fraction"] is None
    assert case["recovery"]["all_reference"]["fraction"] == 0.0
    assert case["unresolved_ids"] == ["synthetic-paper-u1"]


def test_unknown_relevance_and_index(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a6" not in a["eligible_ids"]
    assert "synthetic-paper-a6" in a["unresolved_ids"]
    missing = {row["id"]: row for row in a["missing"]}
    assert missing["synthetic-paper-a6"]["evidence"]["index"]["outcome"] == "unknown"
    assert missing["synthetic-paper-a6"]["evidence"]["index"]["request_id"] == "req-a6"
    assert missing["synthetic-paper-a6"]["evidence"]["index"]["http_failure"] is True
    assert missing["synthetic-paper-a6"]["evidence"]["index"]["declared_outcome"] == "unknown"
    assert "synthetic-paper-a7" not in a["eligible_ids"]
    b = json.loads(output.read_text(encoding="utf-8"))["cases"][1]
    assert b["index_known_n"] == 0
    assert b["eligible_n"] == 0


def test_inconsistent_case_id(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    case_b["case_id"] = "synthetic-case-zzz"
    runs = write_runs(tmp_path, [case_a, case_b])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert not (tmp_path / "eval.json").exists()
    assert "case_id" in proc.stderr.lower()


def test_hash_mismatch(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    case_a["primary_run"]["literature_sha256"] = "e" * 64
    runs = write_runs(tmp_path, [case_a, case_b])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert not (tmp_path / "eval.json").exists()
    assert "hash" in proc.stderr.lower()


def test_query_mismatch_between_runs(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    cit_ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    cit_env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(cit_ck_path.read_text(encoding="utf-8"))
    env = json.loads(cit_env_path.read_text(encoding="utf-8"))
    ck["compiled_query"] = CASE_B_QUERY
    env["query"] = CASE_B_QUERY
    write_json(cit_ck_path, ck)
    write_json(cit_env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(cit_ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(cit_env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "query" in proc.stderr.lower()


def test_date_scope_mismatch(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["primary_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["primary_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["pubmed"]["root_range"]["mindate"] = "1999-01-01"
    env["audit"]["limits"]["mindate"] = "1999-01-01"
    env["audit"]["pubmed"]["root_range"]["mindate"] = "1999-01-01"
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["primary_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["primary_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "date" in proc.stderr.lower()


def test_checkpoint_unique_id_mismatch(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    env_path = tmp_path / case_a["primary_run"]["literature_path"]
    env = json.loads(env_path.read_text(encoding="utf-8"))
    env["audit"]["pubmed"]["retrieved_unique_ids"] = 99
    write_json(env_path, env)
    case_a["primary_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "unique_ids" in proc.stderr.lower() or "count" in proc.stderr.lower()


def test_tamper_changes_bytes_after_digest(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    runs = write_runs(tmp_path, [case_a, case_b])
    lit = tmp_path / case_a["primary_run"]["literature_path"]
    payload = json.loads(lit.read_text(encoding="utf-8"))
    payload["audit"]["pubmed"]["warnings"] = ["tampered"]
    write_json(lit, payload)
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert not (tmp_path / "eval.json").exists()
    assert "hash" in proc.stderr.lower()


def test_budget_incomplete_is_valid_evaluation(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["status"] = "incomplete"
    ck["citation"]["truncated_by_budget"] = True
    ck["citation"]["unexpanded"] = [{"pmid": "89100004", "depth": 0, "reason": "budget"}]
    ck["pubmed"]["coverage_reason"] = "citation_budget"
    env["degraded"] = True
    env["degraded_reason"] = "citation_budget"
    env["audit"]["completion"]["status"] = "incomplete"
    env["audit"]["completion"]["retrieval_complete_for_declared_scope"] = False
    env["audit"]["completion"]["reason"] = "citation_budget"
    env["audit"]["citations"]["truncated_by_budget"] = True
    env["audit"]["citations"]["unexpanded"] = ck["citation"]["unexpanded"]
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert a["status"] == "incomplete"
    assert a["citation_flags"]["truncated_by_budget"] is True
    assert a["combined_hits"]["n"] == 4


def test_duplicate_rows_merge_and_crosswalk_conflict(tmp_path: Path):
    base = json.loads(REFERENCE.read_text(encoding="utf-8"))
    merged = json.loads(json.dumps(base))
    merged["cases"][0]["reference_items"].append(
        dict(merged["cases"][0]["reference_items"][0])
    )
    ref_ok = write_json(tmp_path / "ref-dup-ok.json", merged)
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    runs = write_runs(tmp_path, [case_a, case_b])
    proc = run_eval(ref_ok, runs, tmp_path / "eval-ok.json")
    assert proc.returncode == 0, proc.stderr
    a = json.loads((tmp_path / "eval-ok.json").read_text(encoding="utf-8"))["cases"][0]
    assert a["reference_n"] == 7

    conflict = json.loads(json.dumps(base))
    clone = dict(conflict["cases"][0]["reference_items"][1])
    clone["id"] = "synthetic-paper-a1"
    clone["pmid"] = "89100002"
    conflict["cases"][0]["reference_items"].append(clone)
    ref_bad = write_json(tmp_path / "ref-conflict.json", conflict)
    proc_bad = run_eval(ref_bad, runs, tmp_path / "eval-bad.json")
    assert proc_bad.returncode == 1
    assert not (tmp_path / "eval-bad.json").exists()
    assert "conflict" in proc_bad.stderr.lower() or "inconsistent" in proc_bad.stderr.lower()

    pmid_clash = json.loads(json.dumps(base))
    pmid_clash["cases"][0]["reference_items"][2]["pmid"] = "89100001"
    ref_pmid = write_json(tmp_path / "ref-pmid-clash.json", pmid_clash)
    proc_pmid = run_eval(ref_pmid, runs, tmp_path / "eval-pmid.json")
    assert proc_pmid.returncode == 1
    assert "crosswalk" in proc_pmid.stderr.lower() or "conflict" in proc_pmid.stderr.lower()


def test_normalized_doi_matches_crosswalk(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 0, proc.stderr
    a = json.loads((tmp_path / "eval.json").read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a5" in a["citation_new_hits"]["ids"]


def test_mixed_identifiers_doi_only_and_pmid(tmp_path: Path):
    """DOI-only citation target matches via reviewed crosswalk; unmatched PMID is not guessed."""
    case_a = write_standard_case_a(tmp_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 0, proc.stderr
    a = json.loads((tmp_path / "eval.json").read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a5" in a["combined_hits"]["ids"]
    assert "synthetic-paper-a5" not in a["primary_hits"]["ids"]
    assert a["primary_hits"]["ids"] == ["synthetic-paper-a1", "synthetic-paper-a4"]


def test_output_collides_with_input(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    runs = write_runs(tmp_path, [case_a, case_b])
    proc = run_eval(REFERENCE, runs, REFERENCE)
    assert proc.returncode == 1
    original = REFERENCE.read_text(encoding="utf-8")
    assert '"synthetic-case-a"' in original
    assert "collides" in proc.stderr.lower() or "output" in proc.stderr.lower()

    proc2 = run_eval(REFERENCE, runs, runs)
    assert proc2.returncode == 1
    assert json.loads(runs.read_text(encoding="utf-8"))["schema_version"] == 1


def test_primary_with_citation_edges_is_invalid(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["primary_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["primary_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["citation"] = case_a_citation()
    env["audit"]["citations"]["edges"] = ck["citation"]["edges"]
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["primary_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["primary_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "primary" in proc.stderr.lower()


def test_query_sha256_must_match_utf8_compiled_query(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_a["query_sha256"] = sha256_utf8("not the compiled query")
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "query_sha256" in proc.stderr.lower() or "compiled" in proc.stderr.lower()


def test_seed_not_in_primary_is_invalid(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_a["seed_pmids"] = ["89100003"]
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "seed" in proc.stderr.lower()


def test_invalid_schema_version(tmp_path: Path):
    bad = json.loads(REFERENCE.read_text(encoding="utf-8"))
    bad["schema_version"] = 2
    ref = write_json(tmp_path / "bad-ref.json", bad)
    case_a = write_standard_case_a(tmp_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(ref, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "schema_version" in proc.stderr.lower()


def test_stderr_does_not_echo_payload(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    case_a["primary_run"]["literature_sha256"] = "e" * 64
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert CASE_A_QUERY not in proc.stderr
    assert "89100001" not in proc.stderr
    assert "ERROR:" in proc.stderr


def test_disconnected_citation_edge_is_rejected(tmp_path: Path):
    """An edge whose from_pmid is not on a seed path must not count as citation_new."""
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["citation"]["edges"][0]["from_pmid"] = "99999999"
    env["audit"]["citations"]["edges"][0]["from_pmid"] = "99999999"
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 1
    assert not output.exists()
    assert "reachable" in proc.stderr.lower() or "citation" in proc.stderr.lower()
    assert "99999999" not in proc.stderr


def test_unconnected_citation_node_is_not_seed_evidence(tmp_path: Path):
    """A planted depth-0 node without a path from declared seeds is ignored, not a seed."""
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["citation"]["nodes"]["99999999"] = seed_node("99999999")
    env["audit"]["citations"]["nodes"] = ck["citation"]["nodes"]
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert a["citation_new_hits"]["ids"] == ["synthetic-paper-a2", "synthetic-paper-a5"]
    assert a["combined_hits"]["n"] == 4


def test_failure_tagged_citation_edge_does_not_count(tmp_path: Path):
    """Helper failure rows/edges are not citation hits and do not invent zero-recall."""
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    failed = make_edge("89100004", to_pmid="89100003", to_doi="10.1000/synthetic.a3", direction="forward")
    failed["error"] = "http_5xx"
    failed["status"] = "failed"
    ck["citation"]["edges"].append(failed)
    ck["citation"]["failures"].append(
        {
            "pmid": "89100004",
            "kind": "citations",
            "direction": "forward",
            "error": "http_5xx",
            "index_coverage": "europepmc_citation_index_not_global",
            "not_global_zero": True,
        }
    )
    env["audit"]["citations"]["edges"] = ck["citation"]["edges"]
    env["audit"]["citations"]["failures"] = ck["citation"]["failures"]
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert "synthetic-paper-a3" not in a["citation_new_hits"]["ids"]
    assert "synthetic-paper-a3" not in a["combined_hits"]["ids"]
    assert a["never_claimed"]["global_recall"] == "not_claimed"
    assert a["status"] == "incomplete"


def test_wrong_depth_citation_edge_is_rejected(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    ck_path = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_path = tmp_path / case_a["citation_run"]["literature_path"]
    ck = json.loads(ck_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))
    ck["citation"]["edges"][0]["depth"] = 2
    env["audit"]["citations"]["edges"][0]["depth"] = 2
    write_json(ck_path, ck)
    write_json(env_path, env)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_path)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert not (tmp_path / "eval.json").exists()
    assert "depth" in proc.stderr.lower()


def test_service_failure_cannot_yield_complete(tmp_path: Path):
    """Nonempty failed_sources/audit.failures on an otherwise complete envelope."""
    case_a = write_standard_case_a(tmp_path)
    env_path = tmp_path / case_a["primary_run"]["literature_path"]
    env = json.loads(env_path.read_text(encoding="utf-8"))
    failure = {"source": "pubmed", "error": "http_503"}
    env["failed_sources"] = [failure]
    env["audit"]["failures"] = [failure]
    env["degraded"] = False
    env["audit"]["completion"]["status"] = "complete"
    env["audit"]["completion"]["retrieval_complete_for_declared_scope"] = True
    write_json(env_path, env)
    case_a["primary_run"]["literature_sha256"] = sha256_file(env_path)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    output = tmp_path / "eval.json"
    proc = run_eval(REFERENCE, runs, output)
    assert proc.returncode == 0, proc.stderr
    a = json.loads(output.read_text(encoding="utf-8"))["cases"][0]
    assert a["status"] == "incomplete"
    assert a["primary_flags"]["status"] == "incomplete"
    assert a["primary_flags"]["failed_sources"][0]["error"] == "http_503"
    assert a["primary_flags"]["audit_failures"][0]["source"] == "pubmed"
    assert a["primary_flags"]["service_failure_is_not_global_zero"] is True
    assert a["never_claimed"]["global_recall"] == "not_claimed"
    assert a["combined_hits"]["n"] == 4
    assert a["primary_hits"]["ids"] == ["synthetic-paper-a1", "synthetic-paper-a4"]


def test_failed_invocation_leaves_existing_output_unchanged(tmp_path: Path):
    """Exit 1 must not replace a prior file at --output (caller honors exit status)."""
    case_a = write_standard_case_a(tmp_path)
    case_b = write_standard_case_b(tmp_path)
    runs = write_runs(tmp_path, [case_a, case_b])
    output = tmp_path / "eval.json"
    sentinel = '{"evaluation_status": "valid", "sentinel": "prior-success"}\n'
    output.write_text(sentinel, encoding="utf-8")
    bad_ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    bad_ref["schema_version"] = 2
    ref_path = write_json(tmp_path / "bad-reference.json", bad_ref)
    proc = run_eval(ref_path, runs, output)
    assert proc.returncode == 1
    assert output.read_text(encoding="utf-8") == sentinel
    assert json.loads(output.read_text(encoding="utf-8"))["sentinel"] == "prior-success"


def test_fingerprint_match_rejects_seed_changed_resume(tmp_path: Path):
    case_a = write_standard_case_a(tmp_path)
    ck_p = tmp_path / case_a["primary_run"]["checkpoint_path"]
    ck_c = tmp_path / case_a["citation_run"]["checkpoint_path"]
    env_c = tmp_path / case_a["citation_run"]["literature_path"]
    primary = json.loads(ck_p.read_text(encoding="utf-8"))
    citation = json.loads(ck_c.read_text(encoding="utf-8"))
    citation["input_fingerprint"] = primary["input_fingerprint"]
    citation["fingerprint"] = primary["fingerprint"]
    write_json(ck_c, citation)
    case_a["citation_run"]["checkpoint_sha256"] = sha256_file(ck_c)
    case_a["citation_run"]["literature_sha256"] = sha256_file(env_c)
    runs = write_runs(tmp_path, [case_a, write_standard_case_b(tmp_path)])
    proc = run_eval(REFERENCE, runs, tmp_path / "eval.json")
    assert proc.returncode == 1
    assert "resume" in proc.stderr.lower() or "fingerprint" in proc.stderr.lower()
