#!/usr/bin/env python3
"""Offline auditable known-set search evaluation (stdlib).

Compares a frozen reference set of papers against literature_search.py
primary and citation-chase artifacts. No network. No LLM.

Exit 0: a valid evaluation document was written (search may still be incomplete).
Callers must require exit 0 before consuming --output.

Exit 1: schema, hash, provenance, or IO is invalid. Invalid input is not written.
Failed invocations leave existing files unchanged, including a prior output at
--output, inputs, aliases, and hardlinks. Failure does not delete or replace
output as a marker.

Hash checks are file-consistency checks, not authenticity.
helper_sha is a caller-recorded assertion and is not verified against a helper
source file. Recovery fractions are diagnostic known-set values, never global
recall.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

EVALUATOR_NAME = "evaluate_search"
SCHEMA_VERSION = 1
CHECKPOINT_KIND = "researchfellow.literature_search.checkpoint"
CHECKPOINT_SCHEMA = 1
HELPER_NAME = "literature_search"
ELIGIBILITY_VALUES = frozenset({"eligible", "out_of_scope", "unknown"})
REVIEW_STATUS_VALUES = frozenset({"reviewed", "unresolved"})
PROBE_OUTCOMES = frozenset({"indexed", "not_indexed", "unknown"})
CITATION_DIRECTIONS = frozenset({"backward", "forward"})
PMID_RE = re.compile(r"^\d{1,12}$")
DOI_PREFIX_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.I)
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
HTTP_FAILURE_ERRORS = frozenset(
    {
        "http_4xx",
        "http_5xx",
        "timeout",
        "network",
        "connection",
        "dns",
        "ssl",
        "transport",
        "provider_error",
    }
)
HELPER_CITATION_PROVIDER = "europepmc"
HELPER_SHA_VERIFICATION = "caller_declared_not_verified"
HELPER_SHA_LIMITATION = (
    "helper_sha is a caller-recorded assertion and is not verified against a "
    "helper source file; unlike literature/checkpoint/probe file SHA-256 values "
    "which are recomputed for consistency"
)


class EvalError(Exception):
    """Invalid inputs. Message must stay PHI-safe (no payload dumps)."""


# ---------------------------------------------------------------------------
# Hash / IO
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_utf8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json_file(path: Path, label: str) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise EvalError(f"{label} not found") from exc
    except json.JSONDecodeError as exc:
        raise EvalError(f"{label} is not valid JSON") from exc
    except OSError as exc:
        raise EvalError(f"{label} could not be read") from exc


def atomic_write_json(path: Path, payload: Any) -> None:
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-eval-search-", suffix=".json", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def require_object(value: Any, label: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise EvalError(f"{label} must be an object")
    return value


def require_list(value: Any, label: str) -> List[Any]:
    if not isinstance(value, list):
        raise EvalError(f"{label} must be a list")
    return value


def require_schema_version(payload: Dict[str, Any], label: str) -> None:
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise EvalError(f"{label} schema_version must be {SCHEMA_VERSION}")


def require_sha256_hex(value: Any, label: str) -> str:
    text = str(value or "").strip().lower()
    if not SHA256_HEX_RE.match(text):
        raise EvalError(f"{label} is not a sha256 hex digest")
    return text


def parse_iso8601(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvalError(f"{label} must be an ISO-8601 timestamp")
    text = value.strip()
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvalError(f"{label} must be an ISO-8601 timestamp") from exc
    return text


def resolve_path(raw: Any, base: Path, label: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise EvalError(f"{label} path is missing")
    path = Path(raw)
    if not path.is_absolute():
        path = base / path
    try:
        return path.resolve()
    except OSError as exc:
        raise EvalError(f"{label} path could not be resolved") from exc


def same_path(left: Path, right: Path) -> bool:
    try:
        if left.exists() and right.exists():
            return os.path.samefile(left, right)
    except OSError:
        pass
    try:
        return left.resolve() == right.resolve()
    except OSError:
        return str(left) == str(right)


def load_hashed_json(path: Path, expected_sha: str, label: str) -> Tuple[Any, str]:
    if not path.is_file():
        raise EvalError(f"{label} is not a file")
    actual = sha256_file(path)
    if actual.lower() != expected_sha.lower():
        raise EvalError(f"{label} hash does not match declared digest")
    return load_json_file(path, label), actual


# ---------------------------------------------------------------------------
# Identifier normalization / crosswalk
# ---------------------------------------------------------------------------
def normalize_pmid(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        if value < 0:
            return None
        text = str(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            text = str(int(text))
        else:
            return None
    if not PMID_RE.match(text):
        return None
    return text


def normalize_doi(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = DOI_PREFIX_RE.sub("", text)
    text = text.lower().rstrip("/")
    return text or None


def _merge_optional_text(existing: Optional[str], incoming: Optional[str], label: str) -> Optional[str]:
    if existing is None:
        return incoming
    if incoming is None or incoming == existing:
        return existing
    raise EvalError(f"conflicting {label} for the same canonical identity")


def build_crosswalk(reference: Dict[str, Any]) -> Dict[str, Any]:
    source_refs = require_list(reference.get("source_refs"), "source_refs")
    source_ids: Set[str] = set()
    for index, row in enumerate(source_refs):
        obj = require_object(row, f"source_refs[{index}]")
        sid = obj.get("id")
        if not isinstance(sid, str) or not sid.strip():
            raise EvalError(f"source_refs[{index}].id is required")
        if sid in source_ids:
            raise EvalError("duplicate source_ref id")
        source_ids.add(sid)

    cases_out: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for index, raw_case in enumerate(require_list(reference.get("cases"), "cases")):
        case = require_object(raw_case, f"cases[{index}]")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise EvalError(f"cases[{index}].case_id is required")
        if case_id in cases_out:
            raise EvalError("duplicate case_id in reference")
        date_scope = require_object(case.get("date_scope"), f"{case_id}.date_scope")
        mindate = date_scope.get("mindate")
        maxdate = date_scope.get("maxdate")
        if not isinstance(mindate, str) or not mindate.strip():
            raise EvalError(f"{case_id}.date_scope.mindate is required")
        if not isinstance(maxdate, str) or not maxdate.strip():
            raise EvalError(f"{case_id}.date_scope.maxdate is required")
        question = case.get("question")
        if not isinstance(question, str):
            raise EvalError(f"{case_id}.question is required")

        items_by_id: Dict[str, Dict[str, Any]] = {}
        pmid_to_id: Dict[str, str] = {}
        doi_to_id: Dict[str, str] = {}
        item_order: List[str] = []
        for item_index, raw_item in enumerate(
            require_list(case.get("reference_items"), f"{case_id}.reference_items")
        ):
            item = require_object(raw_item, f"{case_id}.reference_items[{item_index}]")
            canonical = item.get("id")
            if not isinstance(canonical, str) or not canonical.strip():
                raise EvalError(f"{case_id} reference item id is required")
            eligibility = item.get("eligibility")
            review_status = item.get("review_status")
            if eligibility not in ELIGIBILITY_VALUES:
                raise EvalError(f"{case_id} eligibility is not an allowed value")
            if review_status not in REVIEW_STATUS_VALUES:
                raise EvalError(f"{case_id} review_status is not an allowed value")
            source_ref = item.get("source_ref")
            if not isinstance(source_ref, str) or not source_ref.strip():
                raise EvalError(f"{case_id} source_ref is required")
            if source_ids and source_ref not in source_ids:
                raise EvalError(f"{case_id} source_ref is not in source_refs")
            pmid = normalize_pmid(item.get("pmid")) if item.get("pmid") is not None else None
            if item.get("pmid") is not None and pmid is None:
                raise EvalError(f"{case_id} pmid is not a numeric identifier")
            doi = normalize_doi(item.get("doi")) if item.get("doi") is not None else None
            if item.get("doi") not in (None, "") and doi is None:
                raise EvalError(f"{case_id} doi is empty after normalization")
            inclusion_reason = item.get("inclusion_reason")
            if not isinstance(inclusion_reason, str):
                raise EvalError(f"{case_id} inclusion_reason is required")

            incoming = {
                "id": canonical,
                "pmid": pmid,
                "doi": doi,
                "source_ref": source_ref,
                "inclusion_reason": inclusion_reason,
                "eligibility": eligibility,
                "review_status": review_status,
            }
            existing = items_by_id.get(canonical)
            if existing is not None:
                if (
                    existing["eligibility"] != eligibility
                    or existing["review_status"] != review_status
                    or existing["source_ref"] != source_ref
                ):
                    raise EvalError("duplicate canonical id with inconsistent metadata")
                existing["pmid"] = _merge_optional_text(existing["pmid"], pmid, "pmid")
                existing["doi"] = _merge_optional_text(existing["doi"], doi, "doi")
                if existing["inclusion_reason"] != inclusion_reason and inclusion_reason:
                    # Same identity; keep the first reason. Metadata identity already matched.
                    pass
            else:
                items_by_id[canonical] = incoming
                item_order.append(canonical)

            if pmid is not None:
                mapped = pmid_to_id.get(pmid)
                if mapped is not None and mapped != canonical:
                    raise EvalError("conflicting pmid crosswalk")
                pmid_to_id[pmid] = canonical
            if doi is not None:
                mapped = doi_to_id.get(doi)
                if mapped is not None and mapped != canonical:
                    raise EvalError("conflicting doi crosswalk")
                doi_to_id[doi] = canonical

        # Re-check pmid/doi uniqueness after merges (same row gaining both IDs).
        pmid_to_id = {}
        doi_to_id = {}
        for canonical in item_order:
            row = items_by_id[canonical]
            if row["pmid"] is not None:
                if row["pmid"] in pmid_to_id and pmid_to_id[row["pmid"]] != canonical:
                    raise EvalError("conflicting pmid crosswalk")
                pmid_to_id[row["pmid"]] = canonical
            if row["doi"] is not None:
                if row["doi"] in doi_to_id and doi_to_id[row["doi"]] != canonical:
                    raise EvalError("conflicting doi crosswalk")
                doi_to_id[row["doi"]] = canonical

        cases_out[case_id] = {
            "case_id": case_id,
            "question": question,
            "date_scope": {"mindate": mindate.strip(), "maxdate": maxdate.strip()},
            "items": items_by_id,
            "order": item_order,
            "pmid_to_id": pmid_to_id,
            "doi_to_id": doi_to_id,
        }
        order.append(case_id)
    return {"cases": cases_out, "order": order}


def match_canonical(
    *,
    pmid: Optional[str],
    doi: Optional[str],
    pmid_to_id: Dict[str, str],
    doi_to_id: Dict[str, str],
) -> Tuple[Optional[str], str]:
    """Return (canonical_id or None, match_kind). Never invent a crosswalk."""
    id_from_pmid = pmid_to_id.get(pmid) if pmid else None
    id_from_doi = doi_to_id.get(doi) if doi else None
    if id_from_pmid and id_from_doi and id_from_pmid != id_from_doi:
        return None, "conflicting_identifiers"
    if id_from_pmid:
        return id_from_pmid, "pmid"
    if id_from_doi:
        return id_from_doi, "doi"
    if pmid or doi:
        return None, "unmapped"
    return None, "identity_indeterminate"


# ---------------------------------------------------------------------------
# literature_search artifact readers
# ---------------------------------------------------------------------------
def require_checkpoint(payload: Any, label: str) -> Dict[str, Any]:
    data = require_object(payload, label)
    if data.get("kind") != CHECKPOINT_KIND:
        raise EvalError(f"{label} is not a literature_search checkpoint")
    if data.get("schema_version") != CHECKPOINT_SCHEMA:
        raise EvalError(f"{label} checkpoint schema is incompatible")
    if data.get("helper") not in (None, HELPER_NAME):
        raise EvalError(f"{label} helper is not literature_search")
    pubmed = require_object(data.get("pubmed"), f"{label}.pubmed")
    if not isinstance(pubmed.get("unique_ids"), list):
        raise EvalError(f"{label}.pubmed.unique_ids must be a list")
    return data


def require_envelope(payload: Any, label: str) -> Dict[str, Any]:
    data = require_object(payload, label)
    if data.get("helper") not in (None, HELPER_NAME):
        raise EvalError(f"{label} helper is not literature_search")
    if "query" not in data or not isinstance(data.get("query"), str):
        raise EvalError(f"{label}.query is required")
    audit = require_object(data.get("audit"), f"{label}.audit")
    pubmed = require_object(audit.get("pubmed"), f"{label}.audit.pubmed")
    require_object(audit.get("completion"), f"{label}.audit.completion")
    require_object(audit.get("citations"), f"{label}.audit.citations")
    if "retrieved_unique_ids" not in pubmed:
        raise EvalError(f"{label}.audit.pubmed.retrieved_unique_ids is required")
    return data


def unique_pmids(raw_ids: Sequence[Any], label: str) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for item in raw_ids:
        pmid = normalize_pmid(item)
        if pmid is None:
            raise EvalError(f"{label} contains a non-PMID unique id")
        if pmid not in seen:
            seen.add(pmid)
            out.append(pmid)
    return out


def citation_block(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
    cit = checkpoint.get("citation")
    if cit is None:
        cit = (envelope.get("audit") or {}).get("citations") or {}
    if not isinstance(cit, dict):
        raise EvalError("citation state is not an object")
    return cit


def has_citation_activity(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> bool:
    cit = citation_block(checkpoint, envelope)
    if cit.get("edges") or cit.get("nodes") or cit.get("visited") or cit.get("items"):
        return True
    if cit.get("frontier") or cit.get("failures") or cit.get("unexpanded"):
        return True
    if int(checkpoint.get("citation_request_count") or 0) > 0:
        return True
    env_cit = (envelope.get("audit") or {}).get("citations") or {}
    if isinstance(env_cit, dict) and (
        env_cit.get("edges") or env_cit.get("nodes") or env_cit.get("visited")
    ):
        return True
    for item in envelope.get("items") or []:
        if not isinstance(item, dict):
            continue
        sources = item.get("sources") or []
        if "seed" in sources:
            return True
        for prov in item.get("provenance") or []:
            if isinstance(prov, dict) and prov.get("kind") in {"manual_seed", "citation"}:
                return True
    return False


def extract_seed_items(envelope: Dict[str, Any]) -> List[str]:
    found: List[str] = []
    seen: Set[str] = set()
    for item in envelope.get("items") or []:
        if not isinstance(item, dict):
            continue
        is_seed = "seed" in (item.get("sources") or [])
        if not is_seed:
            for prov in item.get("provenance") or []:
                if isinstance(prov, dict) and prov.get("kind") == "manual_seed":
                    is_seed = True
                    break
        if not is_seed:
            continue
        pmid = normalize_pmid(item.get("pmid"))
        if pmid and pmid not in seen:
            seen.add(pmid)
            found.append(pmid)
    return found


def infer_persisted_seeds(
    checkpoint: Dict[str, Any], envelope: Dict[str, Any]
) -> Tuple[str, List[str]]:
    # Unconnected citation.nodes / envelope seed items are not path proof.
    # Only a seed array the helper actually persisted is checked here.
    _ = envelope
    for key in ("seed_pmids", "seeds"):
        if key in checkpoint:
            raw = checkpoint.get(key)
            if not isinstance(raw, list):
                raise EvalError("persisted seed list is not a list")
            return "checkpoint_field", unique_pmids(raw, "checkpoint seed_pmids")
    return "not_persisted", []


def _optional_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _citation_depth_limit(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> Optional[int]:
    limits = ((envelope.get("audit") or {}).get("limits") or {})
    if "citation_depth" in limits:
        return _optional_int(limits.get("citation_depth"))
    return None


def parse_citation_edges(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> List[Dict[str, Any]]:
    cit = citation_block(checkpoint, envelope)
    env_cit = (envelope.get("audit") or {}).get("citations") or {}
    edges = cit.get("edges")
    if not edges and isinstance(env_cit, dict):
        edges = env_cit.get("edges")
    if edges is None:
        edges = []
    if not isinstance(edges, list):
        raise EvalError("citation edges must be a list")
    parsed: List[Dict[str, Any]] = []
    for index, raw in enumerate(edges):
        edge = require_object(raw, f"citation.edges[{index}]")
        parsed.append(
            {
                "from_pmid": normalize_pmid(edge.get("from_pmid")) if edge.get("from_pmid") else None,
                "to_pmid": normalize_pmid(edge.get("to_pmid")) if edge.get("to_pmid") else None,
                "to_doi": normalize_doi(edge.get("to_doi")) if edge.get("to_doi") else None,
                "direction": edge.get("direction"),
                "provider": str(edge.get("provider") or ""),
                "depth": _optional_int(edge.get("depth")),
                "accessed": edge.get("accessed"),
                "index_coverage": edge.get("index_coverage"),
                "id": edge.get("id") or edge.get("provider_id"),
                "error": edge.get("error"),
                "status": edge.get("status"),
            }
        )
    return parsed


def validated_citation_targets(
    checkpoint: Dict[str, Any],
    envelope: Dict[str, Any],
    declared_seeds: Sequence[str],
    label: str,
) -> List[Dict[str, Any]]:
    """Return successful edge targets reachable from declared seeds.

    Helper semantics: seeds are depth 0; an expansion at node depth D writes
    edges at D+1 with direction backward (references) or forward (citations)
    and provider europepmc. DOI-only targets are valid hits but not expansion
    sources. Failure/unsupported edges do not count. Disconnected or
    depth-inconsistent edges reject the artifact.
    """
    edges = parse_citation_edges(checkpoint, envelope)
    if not edges:
        return []
    if not declared_seeds:
        raise EvalError(f"{label} citation edges require declared seeds")
    depth_limit = _citation_depth_limit(checkpoint, envelope)
    if depth_limit is not None and depth_limit < 1:
        raise EvalError(f"{label} citation edges require positive citation_depth")

    seed_set = set(declared_seeds)
    reachable: Dict[str, int] = {pmid: 0 for pmid in declared_seeds}
    remaining = list(edges)
    accepted: List[Dict[str, Any]] = []

    while remaining:
        progress = False
        still: List[Dict[str, Any]] = []
        for edge in remaining:
            has_target = bool(edge["to_pmid"] or edge["to_doi"])
            if edge.get("error") or edge.get("status") in {"failed", "failure"}:
                # Helper stores these under citation.failures, not as hits.
                continue
            if not edge["from_pmid"] and not has_target:
                continue
            if edge["from_pmid"] not in reachable:
                still.append(edge)
                continue
            source_depth = reachable[edge["from_pmid"]]
            if source_depth == 0 and edge["from_pmid"] not in seed_set:
                raise EvalError(f"{label} depth-1 citation source is not a declared seed")
            expected_depth = source_depth + 1
            if edge["direction"] not in CITATION_DIRECTIONS:
                raise EvalError(f"{label} citation edge direction is not helper-valid")
            if edge["provider"] != HELPER_CITATION_PROVIDER:
                raise EvalError(f"{label} citation edge provider is not helper-valid")
            if edge["depth"] != expected_depth:
                raise EvalError(f"{label} citation edge depth does not match the seed path")
            if depth_limit is not None and expected_depth > depth_limit:
                raise EvalError(f"{label} citation edge depth exceeds declared citation_depth")
            if edge["to_pmid"] and edge["to_pmid"] not in reachable:
                reachable[edge["to_pmid"]] = expected_depth
            if has_target:
                accepted.append(edge)
            progress = True
        if not progress:
            if still:
                raise EvalError(f"{label} citation edge is not reachable from declared seeds")
            break
        remaining = still
    return accepted


def _sanitize_failure_rows(value: Any, label: str) -> List[Dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise EvalError(f"{label} must be a list")
    rows: List[Dict[str, Any]] = []
    for index, raw in enumerate(value):
        row = require_object(raw, f"{label}[{index}]")
        rows.append(
            {
                "source": row.get("source"),
                "error": row.get("error"),
                "not_global_zero": True,
            }
        )
    return rows


def retrieval_status(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    audit = envelope.get("audit") or {}
    completion = audit.get("completion") or {}
    pubmed = checkpoint.get("pubmed") or {}
    cit = citation_block(checkpoint, envelope)
    failed_sources = _sanitize_failure_rows(envelope.get("failed_sources"), "failed_sources")
    audit_failures = _sanitize_failure_rows(audit.get("failures"), "audit.failures")
    unique_n = len(pubmed.get("unique_ids") or [])
    flags = {
        "checkpoint_status": checkpoint.get("status"),
        "completion_status": completion.get("status"),
        "completion_reason": completion.get("reason"),
        "retrieval_complete_for_declared_scope": completion.get(
            "retrieval_complete_for_declared_scope"
        ),
        "degraded": envelope.get("degraded"),
        "degraded_reason": envelope.get("degraded_reason") or None,
        "truncated_by_max_requests": bool(pubmed.get("truncated_by_max_requests")),
        "truncated_by_max_records": bool(pubmed.get("truncated_by_max_records")),
        "truncated_by_budget": bool(cit.get("truncated_by_budget")),
        "truncated_by_depth": bool(cit.get("truncated_by_depth")),
        "short_page": bool(pubmed.get("short_page")),
        "failed_page": bool(pubmed.get("failed_page")),
        "count_mismatch": bool(pubmed.get("count_mismatch")),
        "unexpanded": list(cit.get("unexpanded") or []),
        "citation_failures": [
            {
                "error": row.get("error"),
                "kind": row.get("kind"),
                "direction": row.get("direction"),
                "not_global_zero": row.get("not_global_zero"),
            }
            for row in (cit.get("failures") or [])
            if isinstance(row, dict)
        ],
        "failed_sources": failed_sources,
        "audit_failures": audit_failures,
        "global_recall": completion.get("global_recall") or "not_claimed",
        "scientific_relevance": completion.get("scientific_relevance") or "not_assessed",
        "service_failure_is_not_global_zero": True,
    }
    incomplete_flags = any(
        [
            flags["truncated_by_max_requests"],
            flags["truncated_by_max_records"],
            flags["truncated_by_budget"],
            flags["short_page"],
            flags["failed_page"],
            flags["count_mismatch"],
            bool(flags["unexpanded"]),
            bool(flags["citation_failures"]),
            completion.get("retrieval_complete_for_declared_scope") is False,
            envelope.get("degraded") is True,
        ]
    )
    has_service_failure = bool(failed_sources or audit_failures)
    declared = completion.get("status") or checkpoint.get("status")
    if has_service_failure:
        # Nonempty helper failures cannot be complete. Progress keeps retrieved
        # IDs; a service error is not evidence of zero/global-recall absence.
        status = "incomplete" if unique_n or incomplete_flags else "unknown"
    elif incomplete_flags:
        status = "incomplete"
    elif declared == "complete":
        status = "complete"
    elif declared == "incomplete":
        status = "incomplete"
    else:
        status = "unknown"
    flags["status"] = status
    return status, flags


def crosscheck_primary(checkpoint: Dict[str, Any], envelope: Dict[str, Any], label: str) -> List[str]:
    compiled = checkpoint.get("compiled_query")
    if not isinstance(compiled, str):
        raise EvalError(f"{label} compiled_query is required")
    if envelope.get("query") != compiled:
        raise EvalError(f"{label} envelope query does not match checkpoint compiled_query")
    unique = unique_pmids(checkpoint["pubmed"]["unique_ids"], f"{label}.pubmed.unique_ids")
    retrieved = (envelope.get("audit") or {}).get("pubmed") or {}
    count_raw = retrieved.get("retrieved_unique_ids")
    try:
        retrieved_n = int(count_raw)
    except (TypeError, ValueError) as exc:
        raise EvalError(f"{label} retrieved_unique_ids is not an integer") from exc
    if retrieved_n != len(unique):
        raise EvalError(f"{label} unique_ids count does not match envelope audit")
    env_version = envelope.get("query_version")
    ck_version = checkpoint.get("query_version")
    if env_version is not None and ck_version is not None and env_version != ck_version:
        raise EvalError(f"{label} query_version mismatch between envelope and checkpoint")
    completion = (envelope.get("audit") or {}).get("completion") or {}
    env_status = completion.get("status")
    ck_status = checkpoint.get("status")
    if env_status and ck_status and env_status != ck_status and ck_status != "in_progress":
        # in_progress on disk then export is possible; other disagreements are invalid.
        if {env_status, ck_status} != {"complete", "export"}:
            if env_status != ck_status:
                raise EvalError(f"{label} completion status does not match checkpoint")
    root = checkpoint.get("pubmed", {}).get("root_range") or {}
    limits = (envelope.get("audit") or {}).get("limits") or {}
    for key in ("mindate", "maxdate"):
        left = root.get(key)
        right = limits.get(key)
        if left and right and str(left) != str(right):
            raise EvalError(f"{label} date scope does not match envelope limits")
    return unique


def date_scope_of(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Optional[str]]:
    root = (checkpoint.get("pubmed") or {}).get("root_range") or {}
    limits = ((envelope.get("audit") or {}).get("limits") or {})
    mindate = root.get("mindate") or limits.get("mindate")
    maxdate = root.get("maxdate") or limits.get("maxdate")
    return {
        "mindate": str(mindate).strip() if mindate else None,
        "maxdate": str(maxdate).strip() if maxdate else None,
    }


def requests_and_limits(checkpoint: Dict[str, Any], envelope: Dict[str, Any]) -> Dict[str, Any]:
    audit = envelope.get("audit") or {}
    return {
        "requests": dict(audit.get("requests") or {}),
        "limits": dict(audit.get("limits") or {}),
        "checkpoint_request_count": checkpoint.get("request_count"),
        "checkpoint_citation_request_count": checkpoint.get("citation_request_count"),
    }


# ---------------------------------------------------------------------------
# Index probe
# ---------------------------------------------------------------------------
def probe_http_failure(evidence: Any) -> bool:
    if not isinstance(evidence, dict):
        return False
    for key in ("http_status", "status"):
        value = evidence.get(key)
        if isinstance(value, int) and value >= 400:
            return True
        if isinstance(value, str) and value.isdigit() and int(value) >= 400:
            return True
    for key in ("error", "kind", "reason"):
        value = str(evidence.get(key) or "").strip().lower()
        if value in HTTP_FAILURE_ERRORS or value.startswith("http_"):
            return True
    if evidence.get("http_failure") is True:
        return True
    return False


def load_index_probe(
    spec: Optional[Dict[str, Any]],
    runs_dir: Path,
    case_id: str,
    pmid_to_id: Dict[str, str],
    doi_to_id: Dict[str, str],
    owned_paths: List[Path],
) -> Tuple[Dict[str, Dict[str, Any]], Optional[Dict[str, Any]]]:
    if spec is None:
        return {}, None
    spec_obj = require_object(spec, f"{case_id}.index_probe")
    path = resolve_path(spec_obj.get("path"), runs_dir, f"{case_id}.index_probe")
    owned_paths.append(path)
    expected = require_sha256_hex(spec_obj.get("sha256"), f"{case_id}.index_probe.sha256")
    payload, actual = load_hashed_json(path, expected, f"{case_id} index probe")
    data = require_object(payload, f"{case_id} index probe")
    require_schema_version(data, f"{case_id} index probe")
    as_of = parse_iso8601(data.get("as_of"), f"{case_id} index probe as_of")
    declared_as_of = spec_obj.get("as_of")
    if declared_as_of is not None and parse_iso8601(declared_as_of, f"{case_id}.index_probe.as_of") != as_of:
        raise EvalError(f"{case_id} index probe as_of does not match the probe file")
    requests = require_list(data.get("requests"), f"{case_id} index probe requests")
    by_id: Dict[str, List[Dict[str, Any]]] = {}
    ignored = 0
    for index, raw in enumerate(requests):
        row = require_object(raw, f"{case_id} probe request[{index}]")
        request_id = row.get("request_id")
        if not isinstance(request_id, str) or not request_id.strip():
            raise EvalError(f"{case_id} probe request_id is required")
        outcome = row.get("outcome")
        if outcome not in PROBE_OUTCOMES:
            raise EvalError(f"{case_id} probe outcome is not an allowed value")
        evidence = row.get("evidence") if isinstance(row.get("evidence"), dict) else {}
        http_failed = probe_http_failure(evidence)
        classified = outcome
        if http_failed:
            classified = "unknown"
        pmid = normalize_pmid(row.get("pmid")) if row.get("pmid") is not None else None
        doi = normalize_doi(row.get("doi")) if row.get("doi") is not None else None
        canonical, how = match_canonical(
            pmid=pmid, doi=doi, pmid_to_id=pmid_to_id, doi_to_id=doi_to_id
        )
        if canonical is None:
            ignored += 1
            continue
        by_id.setdefault(canonical, []).append(
            {
                "request_id": request_id,
                "provider": row.get("provider"),
                "checked_at": row.get("checked_at"),
                "declared_outcome": outcome,
                "outcome": classified,
                "http_failure": http_failed,
                "match": how,
                "evidence": evidence,
                "response_sha256": row.get("response_sha256"),
            }
        )
    index_state: Dict[str, Dict[str, Any]] = {}
    for canonical, rows in by_id.items():
        indexed = [row for row in rows if row["outcome"] == "indexed" and not row["http_failure"]]
        unknown = [row for row in rows if row["outcome"] == "unknown" or row["http_failure"]]
        not_indexed = [row for row in rows if row["outcome"] == "not_indexed" and not row["http_failure"]]
        if indexed:
            chosen = indexed[0]
            outcome = "indexed"
        elif unknown:
            chosen = unknown[0]
            outcome = "unknown"
        elif not_indexed:
            chosen = not_indexed[0]
            outcome = "not_indexed"
        else:
            chosen = rows[0]
            outcome = "unknown"
        index_state[canonical] = {
            "outcome": outcome,
            "request_id": chosen["request_id"],
            "provider": chosen.get("provider"),
            "evidence": chosen.get("evidence") or {},
            "http_failure": chosen["http_failure"],
            "declared_outcome": chosen["declared_outcome"],
            "requests_n": len(rows),
        }
    meta = {
        "path": str(path),
        "sha256": actual,
        "as_of": as_of,
        "ignored_unrelated_requests": ignored,
        "hash_semantics": "file_consistency_not_authenticity",
    }
    return index_state, meta


# ---------------------------------------------------------------------------
# Case evaluation
# ---------------------------------------------------------------------------
def ordered_ids(ids: Iterable[str], order: Sequence[str]) -> List[str]:
    rank = {item: index for index, item in enumerate(order)}
    unique: List[str] = []
    seen: Set[str] = set()
    for item in ids:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return sorted(unique, key=lambda item: (rank.get(item, len(order)), item))


def fraction(hits: int, denominator: int) -> Optional[float]:
    if denominator == 0:
        return None
    return hits / denominator


def recovery_block(hit_ids: Sequence[str], universe: Sequence[str]) -> Dict[str, Any]:
    universe_set = set(universe)
    recovered = [item for item in hit_ids if item in universe_set]
    denom = len(universe)
    return {
        "ids": list(recovered),
        "n": len(recovered),
        "denominator": denom,
        "fraction": fraction(len(recovered), denom),
    }


def load_run_pair(
    spec: Dict[str, Any],
    runs_dir: Path,
    label: str,
    owned_paths: List[Path],
) -> Dict[str, Any]:
    spec_obj = require_object(spec, label)
    literature_path = resolve_path(spec_obj.get("literature_path"), runs_dir, f"{label}.literature_path")
    checkpoint_path = resolve_path(spec_obj.get("checkpoint_path"), runs_dir, f"{label}.checkpoint_path")
    owned_paths.extend([literature_path, checkpoint_path])
    lit_sha = require_sha256_hex(spec_obj.get("literature_sha256"), f"{label}.literature_sha256")
    ck_sha = require_sha256_hex(spec_obj.get("checkpoint_sha256"), f"{label}.checkpoint_sha256")
    envelope, lit_actual = load_hashed_json(literature_path, lit_sha, f"{label} literature")
    checkpoint, ck_actual = load_hashed_json(checkpoint_path, ck_sha, f"{label} checkpoint")
    envelope = require_envelope(envelope, f"{label} literature")
    checkpoint = require_checkpoint(checkpoint, f"{label} checkpoint")
    unique = crosscheck_primary(checkpoint, envelope, label)
    status, flags = retrieval_status(checkpoint, envelope)
    return {
        "literature_path": literature_path,
        "checkpoint_path": checkpoint_path,
        "literature_sha256": lit_actual,
        "checkpoint_sha256": ck_actual,
        "envelope": envelope,
        "checkpoint": checkpoint,
        "unique_ids": unique,
        "compiled_query": checkpoint.get("compiled_query"),
        "query_version": checkpoint.get("query_version") or envelope.get("query_version"),
        "date_scope": date_scope_of(checkpoint, envelope),
        "status": status,
        "flags": flags,
        "requests_limits": requests_and_limits(checkpoint, envelope),
        "fingerprint": checkpoint.get("fingerprint"),
        "input_fingerprint": checkpoint.get("input_fingerprint"),
    }


def evaluate_case(
    ref_case: Dict[str, Any],
    run_case: Dict[str, Any],
    runs_dir: Path,
    owned_paths: List[Path],
) -> Dict[str, Any]:
    case_id = ref_case["case_id"]
    if run_case.get("case_id") != case_id:
        raise EvalError("case_id mismatch")
    query_version = run_case.get("query_version")
    if not isinstance(query_version, str) or not query_version.strip():
        raise EvalError(f"{case_id}.query_version is required")
    helper_sha = run_case.get("helper_sha")
    if helper_sha is not None:
        helper_sha = require_sha256_hex(helper_sha, f"{case_id}.helper_sha")
    limitations: List[str] = [HELPER_SHA_LIMITATION]
    declared_query_sha = require_sha256_hex(run_case.get("query_sha256"), f"{case_id}.query_sha256")
    declared_seeds_raw = run_case.get("seed_pmids")
    if declared_seeds_raw is None:
        declared_seeds_raw = []
    declared_seeds = unique_pmids(require_list(declared_seeds_raw, f"{case_id}.seed_pmids"), f"{case_id}.seed_pmids")

    if "primary_ids" in run_case:
        # Caller-supplied primary IDs are not a source of truth; extra field is ignored
        # only when it is not required. Presence is allowed but never used.
        pass

    primary_spec = run_case.get("primary_run")
    if not isinstance(primary_spec, dict):
        raise EvalError(f"{case_id}.primary_run is required")
    primary = load_run_pair(primary_spec, runs_dir, f"{case_id}.primary_run", owned_paths)
    if has_citation_activity(primary["checkpoint"], primary["envelope"]):
        raise EvalError(f"{case_id} primary run must not contain citation edges or seeds")

    compiled = primary["compiled_query"]
    actual_query_sha = sha256_utf8(compiled)
    if actual_query_sha != declared_query_sha:
        raise EvalError(f"{case_id} query_sha256 does not match UTF-8 compiled query")
    if primary["query_version"] not in (None, query_version):
        raise EvalError(f"{case_id} query_version does not match the primary checkpoint")

    ref_dates = ref_case["date_scope"]
    primary_dates = primary["date_scope"]
    if primary_dates["mindate"] != ref_dates["mindate"] or primary_dates["maxdate"] != ref_dates["maxdate"]:
        raise EvalError(f"{case_id} primary date scope does not match the reference")

    primary_set = set(primary["unique_ids"])
    for seed in declared_seeds:
        if seed not in primary_set:
            raise EvalError(f"{case_id} seed_pmids must be selected from primary unique_ids")

    primary_hit_ids: List[str] = []
    seen_primary: Set[str] = set()
    for pmid in primary["unique_ids"]:
        canonical, _how = match_canonical(
            pmid=pmid,
            doi=None,
            pmid_to_id=ref_case["pmid_to_id"],
            doi_to_id=ref_case["doi_to_id"],
        )
        if canonical and canonical not in seen_primary:
            seen_primary.add(canonical)
            primary_hit_ids.append(canonical)
    primary_hit_set = set(primary_hit_ids)

    seed_canonicals: Set[str] = set()
    for seed in declared_seeds:
        canonical, _how = match_canonical(
            pmid=seed,
            doi=None,
            pmid_to_id=ref_case["pmid_to_id"],
            doi_to_id=ref_case["doi_to_id"],
        )
        if canonical:
            seed_canonicals.add(canonical)

    citation_new: List[str] = []
    citation_meta: Optional[Dict[str, Any]] = None
    citation_status = None
    citation_flags: Optional[Dict[str, Any]] = None
    second_primary_only: Set[str] = set()
    seed_item_decoys: Set[str] = set()

    citation_spec = run_case.get("citation_run")
    if citation_spec is not None:
        citation = load_run_pair(citation_spec, runs_dir, f"{case_id}.citation_run", owned_paths)
        if same_path(citation["literature_path"], primary["literature_path"]) or same_path(
            citation["checkpoint_path"], primary["checkpoint_path"]
        ):
            raise EvalError(f"{case_id} citation run must be a new run, not the primary files")
        if citation["compiled_query"] != compiled:
            raise EvalError(f"{case_id} citation query does not match the primary compiled query")
        if citation["date_scope"]["mindate"] != ref_dates["mindate"] or citation["date_scope"][
            "maxdate"
        ] != ref_dates["maxdate"]:
            raise EvalError(f"{case_id} citation date scope does not match the primary/reference")
        if citation["query_version"] not in (None, query_version):
            raise EvalError(f"{case_id} citation query_version does not match")
        if declared_seeds and citation.get("input_fingerprint") and primary.get("input_fingerprint"):
            if citation["input_fingerprint"] == primary["input_fingerprint"]:
                raise EvalError(
                    f"{case_id} citation checkpoint fingerprint matches primary; "
                    "seed-changed resume is not a new citation run"
                )
        inferred_kind, inferred_seeds = infer_persisted_seeds(
            citation["checkpoint"], citation["envelope"]
        )
        if inferred_kind == "not_persisted":
            limitations.append(
                "seed_pmids_not_persisted_in_checkpoint; "
                "validated against declared run seeds and primary unique_ids only"
            )
        else:
            if set(inferred_seeds) != set(declared_seeds):
                raise EvalError(
                    f"{case_id} persisted citation seeds do not match declared seed_pmids"
                )
        seed_item_decoys = set(extract_seed_items(citation["envelope"])) - set(declared_seeds)

        citation_unique = set(citation["unique_ids"])
        second_primary_only = citation_unique - primary_set
        targets = validated_citation_targets(
            citation["checkpoint"],
            citation["envelope"],
            declared_seeds,
            f"{case_id}.citation_run",
        )
        seen_new: Set[str] = set()
        for edge in targets:
            canonical, _how = match_canonical(
                pmid=edge["to_pmid"],
                doi=edge["to_doi"],
                pmid_to_id=ref_case["pmid_to_id"],
                doi_to_id=ref_case["doi_to_id"],
            )
            if canonical is None:
                continue
            if canonical in seed_canonicals or canonical in primary_hit_set:
                continue
            target_pmid = edge["to_pmid"]
            if target_pmid and target_pmid in declared_seeds:
                continue
            if target_pmid and target_pmid in primary_set:
                continue
            if canonical in seen_new:
                continue
            seen_new.add(canonical)
            citation_new.append(canonical)
        citation_status = citation["status"]
        citation_flags = citation["flags"]
        citation_meta = {
            "literature_sha256": citation["literature_sha256"],
            "checkpoint_sha256": citation["checkpoint_sha256"],
            "unique_ids_n": len(citation["unique_ids"]),
            "seed_inference": inferred_kind,
            "requests": citation["requests_limits"]["requests"],
            "limits": citation["requests_limits"]["limits"],
        }
    elif declared_seeds:
        raise EvalError(f"{case_id} seed_pmids require a citation_run")

    index_state, probe_meta = load_index_probe(
        run_case.get("index_probe"),
        runs_dir,
        case_id,
        ref_case["pmid_to_id"],
        ref_case["doi_to_id"],
        owned_paths,
    )

    # DOI-only reference rows cannot match unique_ids without a reviewed PMID
    # crosswalk. That is intentional: we never guess.

    combined_set = set(primary_hit_ids) | set(citation_new)
    combined_ids = ordered_ids(combined_set, ref_case["order"])
    primary_hit_ids = ordered_ids(primary_hit_ids, ref_case["order"])
    citation_new = ordered_ids(citation_new, ref_case["order"])

    unresolved_ids: List[str] = []
    scope_eligible: List[str] = []
    index_known: List[str] = []
    eligible: List[str] = []
    missing: List[Dict[str, Any]] = []

    for canonical in ref_case["order"]:
        item = ref_case["items"][canonical]
        probe = index_state.get(canonical)
        index_outcome = probe["outcome"] if probe else "unknown"
        if item["review_status"] == "unresolved" or item["eligibility"] == "unknown":
            unresolved_ids.append(canonical)
        is_scope_eligible = (
            item["review_status"] == "reviewed" and item["eligibility"] == "eligible"
        )
        is_index_known = index_outcome == "indexed"
        if is_scope_eligible:
            scope_eligible.append(canonical)
        if is_index_known:
            index_known.append(canonical)
        if is_scope_eligible and is_index_known:
            eligible.append(canonical)

        if canonical in combined_set:
            continue
        reason = "not_recovered"
        if item["pmid"] is None and item["doi"] is None:
            reason = "identity_indeterminate"
        elif item["pmid"] and item["pmid"] in second_primary_only:
            reason = "second_primary_only"
        elif item["pmid"] and item["pmid"] in seed_item_decoys and item["pmid"] not in primary_set:
            reason = "seed_only"
        elif item["pmid"] and item["pmid"] in declared_seeds and item["pmid"] not in primary_set:
            reason = "seed_only"
        evidence: Dict[str, Any] = {
            "in_primary_unique_ids": bool(item["pmid"] and item["pmid"] in primary_set),
            "in_citation_new": False,
            "in_declared_seeds": bool(item["pmid"] and item["pmid"] in declared_seeds),
            "in_second_primary_only": bool(item["pmid"] and item["pmid"] in second_primary_only),
            "eligibility": item["eligibility"],
            "review_status": item["review_status"],
        }
        if probe is None:
            evidence["index"] = {
                "outcome": "unknown",
                "request_id": None,
                "reason": "probe_absent_or_unmatched",
            }
        else:
            evidence["index"] = {
                "outcome": probe["outcome"],
                "request_id": probe["request_id"],
                "provider": probe.get("provider"),
                "http_failure": probe["http_failure"],
                "declared_outcome": probe["declared_outcome"],
                "evidence": probe.get("evidence") or {},
            }
        missing.append({"id": canonical, "reason": reason, "evidence": evidence})

    statuses = [primary["status"]]
    if citation_status is not None:
        statuses.append(citation_status)
    if "incomplete" in statuses:
        case_status = "incomplete"
    elif all(status == "complete" for status in statuses):
        case_status = "complete"
    else:
        case_status = "unknown"

    all_ids = list(ref_case["order"])
    recovery = {
        "all_reference": recovery_block(combined_ids, all_ids),
        "eligible_known": recovery_block(combined_ids, eligible),
        "primary_all_reference": recovery_block(primary_hit_ids, all_ids),
        "primary_eligible_known": recovery_block(primary_hit_ids, eligible),
        "citation_new_all_reference": recovery_block(citation_new, all_ids),
        "citation_new_eligible_known": recovery_block(citation_new, eligible),
        "note": (
            "diagnostic known-set values for independently supplied reference papers; "
            "never global recall, precision, or study-level recall"
        ),
    }

    return {
        "case_id": case_id,
        "reference_n": len(all_ids),
        "eligible_n": len(eligible),
        "scope_eligible_n": len(scope_eligible),
        "index_known_n": len(index_known),
        "scope_eligible_ids": scope_eligible,
        "index_known_ids": index_known,
        "eligible_ids": eligible,
        "primary_hits": {"ids": primary_hit_ids, "n": len(primary_hit_ids)},
        "citation_new_hits": {"ids": citation_new, "n": len(citation_new)},
        "combined_hits": {"ids": combined_ids, "n": len(combined_ids)},
        "recovery": recovery,
        "missing": missing,
        "unresolved_ids": unresolved_ids,
        "status": case_status,
        "never_claimed": {
            "global_recall": "not_claimed",
            "precision": "not_claimed",
            "study_level_recall": "not_claimed",
        },
        "query": {
            "query_version": query_version,
            "compiled_query": compiled,
            "query_sha256": actual_query_sha,
            "date_scope": dict(ref_dates),
        },
        "limits": primary["requests_limits"]["limits"],
        "requests": primary["requests_limits"]["requests"],
        "primary_flags": primary["flags"],
        "citation_flags": citation_flags,
        "provenance": {
            "helper_sha": helper_sha,
            "helper_sha_verification": HELPER_SHA_VERIFICATION,
            "hash_semantics": "file_consistency_not_authenticity",
            "primary": {
                "literature_sha256": primary["literature_sha256"],
                "checkpoint_sha256": primary["checkpoint_sha256"],
                "unique_ids_n": len(primary["unique_ids"]),
            },
            "citation": citation_meta,
            "index_probe": probe_meta,
            "declared_seed_pmids": declared_seeds,
            "seed_inference_limitations": limitations,
        },
        "provenance_limitations": limitations,
    }


def evaluate(reference_path: Path, runs_path: Path, output_path: Path) -> Dict[str, Any]:
    if not reference_path.is_file():
        raise EvalError("reference is not a file")
    if not runs_path.is_file():
        raise EvalError("runs is not a file")
    owned: List[Path] = [reference_path.resolve(), runs_path.resolve()]
    if any(same_path(output_path, path) for path in owned):
        raise EvalError("output collides with an input path")

    reference_sha = sha256_file(reference_path)
    runs_sha = sha256_file(runs_path)
    reference = require_object(load_json_file(reference_path, "reference"), "reference")
    runs = require_object(load_json_file(runs_path, "runs"), "runs")
    require_schema_version(reference, "reference")
    require_schema_version(runs, "runs")
    parse_iso8601(reference.get("frozen_at"), "reference.frozen_at")
    ref_index = build_crosswalk(reference)
    run_cases_raw = require_list(runs.get("cases"), "runs.cases")
    run_cases: Dict[str, Dict[str, Any]] = {}
    for index, raw in enumerate(run_cases_raw):
        case = require_object(raw, f"runs.cases[{index}]")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise EvalError(f"runs.cases[{index}].case_id is required")
        if case_id in run_cases:
            raise EvalError("duplicate case_id in runs")
        run_cases[case_id] = case
    ref_ids = set(ref_index["order"])
    run_ids = set(run_cases)
    if ref_ids != run_ids:
        raise EvalError("reference and runs case_id sets do not match")

    runs_dir = runs_path.parent
    case_results: List[Dict[str, Any]] = []
    for case_id in ref_index["order"]:
        case_results.append(
            evaluate_case(ref_index["cases"][case_id], run_cases[case_id], runs_dir, owned)
        )

    resolved_output = output_path.resolve()
    for path in owned:
        if same_path(resolved_output, path):
            raise EvalError("output collides with an input path")

    return {
        "schema_version": SCHEMA_VERSION,
        "evaluator": EVALUATOR_NAME,
        "evaluation_status": "valid",
        "never_claimed": {
            "global_recall": "not_claimed",
            "precision": "not_claimed",
            "study_level_recall": "not_claimed",
        },
        "hash_semantics": "file_consistency_not_authenticity",
        "provenance": {
            "reference_sha256": reference_sha,
            "runs_sha256": runs_sha,
            "frozen_at": reference.get("frozen_at"),
        },
        "cases": case_results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline known-set evaluation of literature_search artifacts. "
            "Exit 0 is required before consuming --output. "
            "Failed invocations (exit 1) do not write and leave existing files unchanged."
        )
    )
    parser.add_argument("--reference", required=True, help="Frozen reference JSON")
    parser.add_argument("--runs", required=True, help="Runs manifest JSON")
    parser.add_argument(
        "--output",
        required=True,
        help=(
            "Evaluation JSON output path. Written only after a valid evaluation. "
            "On failure the path is left unchanged; do not treat an existing file "
            "as this run's result unless the process exited 0."
        ),
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        reference_path = Path(args.reference)
        runs_path = Path(args.runs)
        output_path = Path(args.output)
        result = evaluate(reference_path, runs_path, output_path)
        atomic_write_json(output_path, result)
    except EvalError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("ERROR: output could not be written", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
