#!/usr/bin/python3
"""Bounded, auditable PubMed retrieval for ResearchFellow 0.6.0.

Additive helper. The capped multi-source scoping CLI in pubmed_search.py is
unchanged. This tool compiles a concept-block plan, paginates PubMed with a
9999-ID ceiling, checkpoints progress, tests independently known PMIDs, and
chases citations via Europe PMC.

    python3 literature_search.py --plan plan.json --email user@example.com \\
        --output .research/literature/ --mindate 2020-01-01 --maxdate 2024-12-31

Stdlib only. NCBI API key is read from NCBI_API_KEY and never logged.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlencode, urlparse

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import pubmed_search as pubmed  # noqa: E402

HELPER_NAME = "literature_search"
HELPER_VERSION = "0.6.0"
CHECKPOINT_NAME = "literature-search.checkpoint.json"
CHECKPOINT_KIND = "researchfellow.literature_search.checkpoint"
CHECKPOINT_SCHEMA = 1
LITERATURE_NAME = "literature.json"
OWNED_OUTPUT_FILES = frozenset({LITERATURE_NAME, CHECKPOINT_NAME})

EUTILS_BASE = pubmed.EUTILS_BASE
EUROPEPMC_REST = "https://www.ebi.ac.uk/europepmc/webservices/rest"
TOOL_NAME = pubmed.TOOL_NAME
PUBMED_ID_CEILING = 9999
DEFAULT_PAGE_SIZE = 200
DEFAULT_ID_BATCH = 200
DEFAULT_CITATION_PAGE = 100
DEFAULT_MAX_REQUESTS = 1000
DEFAULT_CITATION_BUDGET = 50
BACKOFF_GAPS = [1, 3, 5]
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
API_KEY_ENV = "NCBI_API_KEY"
EUTILS_POST_THRESHOLD_BYTES = 1800
EUTILS_NETLOC = "eutils.ncbi.nlm.nih.gov"
MESH_DESCRIPTOR_UI_RE = re.compile(r"^D\d+$")

PLAN_KEYS = frozenset({"version", "query_version", "concepts", "raw_query"})
CONCEPT_KEYS = frozenset({"name", "mesh", "synonyms"})
RESTRICTIVE_CONCEPT_NAMES = frozenset(
    {"comparator", "outcome", "design", "study design", "study_design"}
)
TERM_ILLEGAL_RE = re.compile(r'[\[\]()"\n\r\t]')
PMID_RE = re.compile(r"^\d{1,12}$")
SECRET_KEYS = frozenset({"api_key", "apikey", "ncbi_api_key"})

_DEFAULT_TRANSPORT = None


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _now() -> str:
    return pubmed._now()


def _api_key() -> Optional[str]:
    value = os.environ.get(API_KEY_ENV)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# ---------------------------------------------------------------------------
# Errors — messages never include credentials or query fragments
# ---------------------------------------------------------------------------
class PlanError(ValueError):
    """Invalid search plan or CLI input."""


class CheckpointError(ValueError):
    """Missing or incompatible checkpoint."""


class ProviderError(Exception):
    def __init__(self, source: str, kind: str, status: Optional[int] = None):
        self.source = source
        self.kind = kind
        self.status = status
        extra = f" HTTP {status}" if status is not None else ""
        super().__init__(f"{source} {kind}{extra}")


# ---------------------------------------------------------------------------
# Transport / retry
# ---------------------------------------------------------------------------
def _active_transport(override: Optional[Any]) -> Any:
    if override is not None:
        return override
    if _DEFAULT_TRANSPORT is not None:
        return _DEFAULT_TRANSPORT
    return pubmed._active_transport(None)


def _is_live_transport(transport: Any) -> bool:
    return isinstance(transport, pubmed.UrlLibTransport)


def _ncbi_pause(transport: Any) -> None:
    if not _is_live_transport(transport):
        return
    _sleep(0.11 if _api_key() else 0.34)


def _redact_params(params: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in (params or {}).items():
        lowered = str(key).lower()
        if lowered in SECRET_KEYS:
            out[key] = True
        else:
            out[key] = value
    return out


def _scrub_secrets(obj: Any, secrets: Sequence[str]) -> Any:
    tokens = [s for s in secrets if s]
    if not tokens:
        return obj
    if isinstance(obj, str):
        text = obj
        for token in tokens:
            if token and token in text:
                text = text.replace(token, "[redacted]")
        return text
    if isinstance(obj, list):
        return [_scrub_secrets(item, tokens) for item in obj]
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for key, value in obj.items():
            if str(key).lower() in SECRET_KEYS:
                cleaned[key] = True
            else:
                cleaned[key] = _scrub_secrets(value, tokens)
        return cleaned
    return obj


def _is_ncbi_eutils_endpoint(endpoint: str) -> bool:
    parsed = urlparse(endpoint)
    if parsed.scheme not in {"https", "http"}:
        return False
    host = (parsed.hostname or "").lower()
    if host != EUTILS_NETLOC:
        return False
    path = parsed.path or ""
    return path.startswith("/entrez/eutils/") and path.endswith(".fcgi")


def _choose_http_method(
    endpoint: str,
    encoded: str,
    path_url: Optional[str],
) -> str:
    if path_url is not None:
        return "GET"
    if (
        _is_ncbi_eutils_endpoint(endpoint)
        and len(encoded.encode("utf-8")) >= EUTILS_POST_THRESHOLD_BYTES
    ):
        return "POST"
    return "GET"


def _transport_can_post(transport: Any) -> bool:
    return callable(getattr(transport, "post", None))


def _invoke_transport(
    transport: Any,
    method: str,
    url: str,
    *,
    data: Optional[bytes],
    headers: Optional[Dict[str, str]],
    timeout: int,
    source: str,
) -> pubmed.HttpResponse:
    hdrs = headers or {}
    if method == "POST":
        if not _transport_can_post(transport):
            raise ProviderError(source, "unsupported_transport")
        return transport.post(url, data=data, headers=hdrs, timeout=timeout)
    return transport.get(url, headers=hdrs, timeout=timeout)


def _safe_request(
    transport: Any,
    endpoint: str,
    params: Dict[str, Any],
    *,
    source: str,
    timeout: int,
    path_url: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
    add_ncbi_key: bool = False,
    on_attempt: Optional[Any] = None,
) -> Tuple[pubmed.HttpResponse, Dict[str, Any]]:
    outbound = dict(params)
    key = _api_key() if add_ncbi_key else None
    if key:
        outbound["api_key"] = key
    pubmed._screen_search_params(outbound)
    encoded = urlencode(outbound)
    method = _choose_http_method(endpoint, encoded, path_url)
    if path_url is not None:
        url = path_url
        body: Optional[bytes] = None
    elif method == "POST":
        url = endpoint
        body = encoded.encode("utf-8")
    else:
        url = f"{endpoint}?{encoded}"
        body = None
    log = {
        "endpoint": endpoint,
        "params": _redact_params(outbound),
        "accessed": _now(),
        "source": source,
        "method": method,
    }
    if method == "POST" and not _transport_can_post(transport):
        raise ProviderError(source, "unsupported_transport")
    last_kind = "network"
    last_status: Optional[int] = None
    attempts = len(BACKOFF_GAPS) + 1
    for attempt in range(attempts):
        if on_attempt is not None:
            allowed = on_attempt()
            if allowed is False:
                raise ProviderError(source, "max_requests")
        try:
            response = _invoke_transport(
                transport,
                method,
                url,
                data=body,
                headers=headers,
                timeout=timeout,
                source=source,
            )
        except pubmed.QueryRejectedError:
            raise
        except ProviderError:
            raise
        except TimeoutError:
            last_kind = "timeout"
            last_status = None
            if attempt < len(BACKOFF_GAPS):
                _sleep(BACKOFF_GAPS[attempt])
                continue
            raise ProviderError(source, "timeout") from None
        except Exception:
            last_kind = "network"
            last_status = None
            if attempt < len(BACKOFF_GAPS):
                _sleep(BACKOFF_GAPS[attempt])
                continue
            raise ProviderError(source, "network") from None
        log["accessed"] = response.accessed or log["accessed"]
        log["status"] = int(response.status)
        if response.status in RETRYABLE_STATUS:
            last_kind = "http_429" if response.status == 429 else "http_5xx"
            last_status = int(response.status)
            if attempt < len(BACKOFF_GAPS):
                _sleep(BACKOFF_GAPS[attempt])
                continue
            raise ProviderError(source, last_kind, last_status)
        if response.status >= 400:
            kind = "http_4xx" if response.status < 500 else "http_5xx"
            raise ProviderError(source, kind, int(response.status))
        return response, log
    raise ProviderError(source, last_kind, last_status)


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
def parse_pdat(value: str, *, end: bool = False) -> date:
    text = (value or "").strip().replace("-", "/")
    if not text:
        raise PlanError("empty date")
    parts = text.split("/")
    if not all(p.isdigit() for p in parts) or len(parts) not in (1, 2, 3):
        raise PlanError("invalid date")
    year = int(parts[0])
    if year < 1800 or year > 3000:
        raise PlanError("invalid date")
    if len(parts) == 1:
        return date(year, 12, 31) if end else date(year, 1, 1)
    month = int(parts[1])
    if month < 1 or month > 12:
        raise PlanError("invalid date")
    if len(parts) == 2:
        last = calendar.monthrange(year, month)[1]
        return date(year, month, last) if end else date(year, month, 1)
    day = int(parts[2])
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise PlanError("invalid date") from exc


def format_pdat(value: date) -> str:
    return value.strftime("%Y/%m/%d")


def normalize_bound(value: Optional[str], *, end: bool) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    return format_pdat(parse_pdat(str(value), end=end))


# ---------------------------------------------------------------------------
# Plan validation / query compilation
# ---------------------------------------------------------------------------
def _require_dict(value: Any, label: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise PlanError(f"{label} must be an object")
    return value


def _reject_unknown_keys(value: Dict[str, Any], allowed: Iterable[str], label: str) -> None:
    extra = sorted(k for k in value.keys() if k not in allowed)
    if extra:
        raise PlanError(f"{label} has unknown fields")


def _validate_term(term: Any, label: str) -> str:
    if not isinstance(term, str):
        raise PlanError(f"{label} must be a string")
    if term.strip() != term or not term:
        raise PlanError(f"{label} is malformed")
    if len(term) > 200:
        raise PlanError(f"{label} is too long")
    if TERM_ILLEGAL_RE.search(term):
        raise PlanError("illegal field syntax in plan term")
    pubmed.screen_query(term)
    return term


def _string_list(value: Any, label: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PlanError(f"{label} must be a list")
    return [_validate_term(item, label) for item in value]


def validate_plan(data: Any) -> Dict[str, Any]:
    payload = _require_dict(data, "plan")
    _reject_unknown_keys(payload, PLAN_KEYS, "plan")
    version = payload.get("version")
    if version not in (1, "1"):
        raise PlanError("plan.version must be 1")
    query_version = payload.get("query_version")
    if not isinstance(query_version, str) or not query_version.strip():
        raise PlanError("plan.query_version is required")
    raw_query = payload.get("raw_query")
    concepts = payload.get("concepts")
    if raw_query is not None and concepts is not None:
        raise PlanError("plan.raw_query and plan.concepts are mutually exclusive")
    if raw_query is not None:
        if not isinstance(raw_query, str) or not raw_query.strip():
            raise PlanError("plan.raw_query is malformed")
        pubmed.screen_query(raw_query)
        return {
            "version": 1,
            "query_version": query_version.strip(),
            "raw_query": raw_query,
            "concepts": [],
        }
    if not isinstance(concepts, list) or not concepts:
        raise PlanError("plan.concepts must be a non-empty list")
    parsed: List[Dict[str, Any]] = []
    notes: List[str] = []
    for index, row in enumerate(concepts):
        concept = _require_dict(row, "concept")
        _reject_unknown_keys(concept, CONCEPT_KEYS, "concept")
        name = concept.get("name")
        if not isinstance(name, str) or not name.strip() or name.strip() != name:
            raise PlanError("concept name is malformed")
        mesh = _string_list(concept.get("mesh"), "mesh")
        synonyms = _string_list(concept.get("synonyms"), "synonyms")
        if not mesh and not synonyms:
            raise PlanError("concept needs mesh or synonyms")
        if name.strip().lower() in RESTRICTIVE_CONCEPT_NAMES:
            notes.append(
                f"concept {index} is a user-supplied restriction named {name!s}; "
                "comparator/outcome/design filters are not auto-added"
            )
        parsed.append({"name": name, "mesh": mesh, "synonyms": synonyms})
    return {
        "version": 1,
        "query_version": query_version.strip(),
        "raw_query": None,
        "concepts": parsed,
        "notes": notes,
    }


def load_plan(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise PlanError("plan file not found") from exc
    except json.JSONDecodeError as exc:
        raise PlanError("plan is not valid JSON") from exc
    except OSError as exc:
        raise PlanError("plan file could not be read") from exc
    return validate_plan(data)


def _quote_term(term: str) -> str:
    return f'"{term}"'


def compile_pubmed_query(
    plan: Dict[str, Any],
    mesh_resolutions: Optional[Sequence[Dict[str, Any]]] = None,
) -> str:
    compiled, _unresolved = compile_pubmed_query_with_qa(plan, mesh_resolutions)
    return compiled


def compile_pubmed_query_with_qa(
    plan: Dict[str, Any],
    mesh_resolutions: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[str, List[str]]:
    """Compile a plan. Unresolved looked-up MeSH terms become free-text, not [MeSH Terms]."""
    if plan.get("raw_query"):
        pubmed.screen_query(plan["raw_query"])
        return plan["raw_query"], []
    by_input: Dict[str, Dict[str, Any]] = {}
    for row in mesh_resolutions or []:
        if row.get("input"):
            by_input[str(row["input"])] = row
    unresolved: List[str] = []
    blocks: List[str] = []
    for concept in plan.get("concepts") or []:
        parts: List[str] = []
        for mesh in concept.get("mesh") or []:
            row = by_input.get(mesh)
            if row is None:
                parts.append(f"{_quote_term(mesh)}[MeSH Terms]")
                continue
            if row.get("status") == "resolved" and row.get("heading"):
                parts.append(f"{_quote_term(str(row['heading']))}[MeSH Terms]")
                continue
            parts.append(f"{_quote_term(mesh)}[Title/Abstract]")
            unresolved.append(mesh)
        for synonym in concept.get("synonyms") or []:
            parts.append(f"{_quote_term(synonym)}[Title/Abstract]")
        if not parts:
            raise PlanError("concept compiled empty")
        if len(parts) == 1:
            blocks.append(parts[0])
        else:
            blocks.append("(" + " OR ".join(parts) + ")")
    if not blocks:
        raise PlanError("plan compiled empty")
    query = blocks[0] if len(blocks) == 1 else " AND ".join(blocks)
    pubmed.screen_query(query)
    return query, unresolved


# ---------------------------------------------------------------------------
# MeSH lookup (NCBI eutils db=mesh) — never invent a heading
# ---------------------------------------------------------------------------
def parse_mesh_esummary(body: bytes) -> List[Dict[str, Any]]:
    # Current db=mesh JSON exposes ds_meshterms / ds_meshui / ds_recordtype.
    # Supplementary concepts are not certified as descriptors (empty UI) but
    # are still parsed — they are not treated as lookup schema failures.
    if body.lstrip().startswith(b"{"):
        data = pubmed._load_json(body)
        result = data.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("uids"), list):
            raise pubmed.SchemaError("invalid MeSH summary")
        rows = []
        for uid in result["uids"]:
            record = result.get(str(uid))
            if not isinstance(record, dict):
                raise pubmed.SchemaError("missing MeSH descriptor summary")
            raw_terms = record.get("ds_meshterms") or []
            terms = [str(t) for t in raw_terms if isinstance(t, str) and t]
            heading = terms[0] if terms else ""
            record_type = str(record.get("ds_recordtype") or "")
            is_descriptor = record_type == "descriptor"
            ui = record.get("ds_meshui") if is_descriptor else ""
            rows.append({
                "id": str(uid),
                "ui": ui if isinstance(ui, str) else "",
                "heading": heading if isinstance(heading, str) else "",
                "terms": terms,
                "record_type": record_type,
            })
        return rows
    root = pubmed._parse_xml(body)
    rows: List[Dict[str, Any]] = []
    for doc in root.findall("./DocSum"):
        raw = pubmed._flatten_docsum(doc)
        heading = (
            raw.get("DS_MeshTerm")
            or raw.get("DS_DescriptorName")
            or raw.get("DescriptorName")
            or raw.get("Title")
            or ""
        )
        terms = [heading] if heading else []
        rows.append(
            {
                "id": raw.get("id") or "",
                "ui": raw.get("DS_MeshUI") or raw.get("MeshUI") or raw.get("UniqueID") or "",
                "heading": heading,
                "terms": terms,
                "record_type": "descriptor" if (raw.get("DS_MeshUI") or raw.get("MeshUI")) else "",
            }
        )
    return rows


def _certified_descriptor(row: Dict[str, Any]) -> bool:
    ui = str(row.get("ui") or "")
    return row.get("record_type") == "descriptor" and bool(MESH_DESCRIPTOR_UI_RE.fullmatch(ui))


def _mesh_term_hit(row: Dict[str, Any], needle: str) -> Optional[str]:
    for candidate in [row.get("heading") or ""] + list(row.get("terms") or []):
        if str(candidate).casefold() == needle:
            return str(candidate)
    return None


def _mesh_candidates(summaries: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for row in summaries:
        ui = row.get("ui") or ""
        rows.append(
            {
                "id": row.get("id") or None,
                "record_type": row.get("record_type") or None,
                "ui": ui or None,
                "heading": row.get("heading") or None,
            }
        )
    return rows


def lookup_mesh_descriptor(
    term: str,
    *,
    email: str,
    transport: Any,
    timeout: int = 15,
    on_attempt: Optional[Any] = None,
) -> Dict[str, Any]:
    _validate_term(term, "mesh")
    params = {
        "db": "mesh",
        "term": f"{_quote_term(term)}[MeSH Terms]",
        "retmax": "5",
        "retmode": "xml",
        "tool": TOOL_NAME,
        "email": email,
    }
    response, _log = _safe_request(
        transport,
        f"{EUTILS_BASE}/esearch.fcgi",
        params,
        source="mesh",
        timeout=timeout,
        add_ncbi_key=True,
        on_attempt=on_attempt,
    )
    try:
        parsed = parse_esearch_result(response.body)
    except pubmed.SchemaError as exc:
        raise ProviderError("mesh", "schema") from exc
    ids = parsed["ids"]
    if not ids:
        return {
            "input": term,
            "status": "unresolved",
            "ui": None,
            "heading": None,
            "ncbi_id": None,
            "matched_term": None,
            "record_type": None,
            "candidates": [],
        }
    _ncbi_pause(transport)
    sum_params = {
        "db": "mesh",
        "id": ",".join(ids[:5]),
        "retmode": "json",
        "tool": TOOL_NAME,
        "email": email,
    }
    sum_resp, _ = _safe_request(
        transport,
        f"{EUTILS_BASE}/esummary.fcgi",
        sum_params,
        source="mesh",
        timeout=timeout,
        add_ncbi_key=True,
        on_attempt=on_attempt,
    )
    try:
        summaries = parse_mesh_esummary(sum_resp.body)
    except pubmed.SchemaError as exc:
        raise ProviderError("mesh", "schema") from exc
    needle = term.casefold()
    candidates = _mesh_candidates(summaries)
    descriptor_hits: List[Tuple[Dict[str, Any], str]] = []
    seen_ui = set()
    for row in summaries:
        hit = _mesh_term_hit(row, needle)
        if hit is None or not _certified_descriptor(row):
            continue
        ui = str(row.get("ui") or "")
        if ui in seen_ui:
            continue
        seen_ui.add(ui)
        descriptor_hits.append((row, hit))
    if len(descriptor_hits) == 1:
        chosen_row, matched_term = descriptor_hits[0]
        return {
            "input": term,
            "status": "resolved",
            "ui": chosen_row["ui"],
            "heading": chosen_row["heading"],
            "ncbi_id": chosen_row.get("id") or ids[0],
            "matched_term": matched_term,
            "record_type": "descriptor",
            "candidates": candidates,
        }
    first = summaries[0] if summaries else {}
    ambiguous = len(descriptor_hits) > 1
    return {
        "input": term,
        "status": "unresolved",
        "ui": None,
        "heading": None,
        "ncbi_id": None if ambiguous else (ids[0] if ids else None),
        "matched_term": descriptor_hits[0][1] if descriptor_hits else None,
        "record_type": None if ambiguous else (first.get("record_type") or None),
        "candidates": candidates,
    }


def resolve_plan_mesh(
    plan: Dict[str, Any],
    *,
    email: str,
    transport: Any,
    timeout: int,
    request_counter: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    seen: List[str] = []
    for concept in plan.get("concepts") or []:
        for term in concept.get("mesh") or []:
            if term not in seen:
                seen.append(term)
    resolutions: List[Dict[str, Any]] = []
    for term in seen:
        if request_counter is not None:
            request_counter["n"] = request_counter.get("n", 0)
        def _count_attempt() -> bool:
            if request_counter is None:
                return True
            max_n = request_counter.get("max")
            used = int(request_counter.get("n") or 0)
            if max_n is not None and used >= max_n:
                return False
            request_counter["n"] = used + 1
            return True

        row = lookup_mesh_descriptor(
            term,
            email=email,
            transport=transport,
            timeout=timeout,
            on_attempt=_count_attempt if request_counter is not None else None,
        )
        resolutions.append(row)
        _ncbi_pause(transport)
    return resolutions


# ---------------------------------------------------------------------------
# PubMed esearch parsing / pagination / date split
# ---------------------------------------------------------------------------
def parse_esearch_result(body: bytes) -> Dict[str, Any]:
    root = pubmed._parse_xml(body)
    def _text(path: str) -> str:
        node = root.find(path)
        return (node.text or "").strip() if node is not None and node.text else ""

    count_text = _text("./Count")
    try:
        count = int(count_text) if count_text else 0
    except ValueError as exc:
        raise pubmed.SchemaError("invalid count") from exc
    try:
        retmax = int(_text("./RetMax") or "0")
    except ValueError:
        retmax = 0
    try:
        retstart = int(_text("./RetStart") or "0")
    except ValueError:
        retstart = 0
    ids = [node.text.strip() for node in root.findall("./IdList/Id") if node.text]
    webenv = _text("./WebEnv")
    query_key = _text("./QueryKey")
    warnings: List[Dict[str, str]] = []
    errors: List[Dict[str, str]] = []
    for tag in ("PhraseIgnored", "QuotedPhraseNotFound", "OutputMessage"):
        for node in root.findall(f"./WarningList/{tag}"):
            if node.text and node.text.strip():
                warnings.append({"type": tag, "message": node.text.strip()})
    for tag in ("PhraseNotFound", "FieldNotFound"):
        for node in root.findall(f"./ErrorList/{tag}"):
            if node.text and node.text.strip():
                errors.append({"type": tag, "message": node.text.strip()})
    return {
        "count": count,
        "retmax": retmax,
        "retstart": retstart,
        "ids": ids,
        "query_translation": _text("./QueryTranslation"),
        "webenv": webenv,
        "query_key": query_key,
        "warnings": warnings,
        "errors": errors,
    }


def _eutils_base_params(email: str, query: str) -> Dict[str, str]:
    pubmed.screen_query(query)
    return {
        "db": "pubmed",
        "term": query,
        "retmode": "xml",
        "tool": TOOL_NAME,
        "email": email,
        "usehistory": "y",
    }


def _with_dates(params: Dict[str, str], mindate: Optional[str], maxdate: Optional[str]) -> Dict[str, str]:
    out = dict(params)
    if mindate:
        out["mindate"] = mindate
        out["datetype"] = "pdat"
    if maxdate:
        out["maxdate"] = maxdate
        out["datetype"] = "pdat"
    return out


@dataclass
class SearchConfig:
    email: str
    output_dir: str
    compiled_query: str
    query_version: str
    plan: Optional[Dict[str, Any]] = None
    mindate: Optional[str] = None
    maxdate: Optional[str] = None
    max_records: Optional[int] = None
    max_requests: int = DEFAULT_MAX_REQUESTS
    known_pmids: List[str] = field(default_factory=list)
    seed_pmids: List[str] = field(default_factory=list)
    citation_depth: int = 0
    citation_budget: int = DEFAULT_CITATION_BUDGET
    validate_mesh: bool = False
    mesh_resolutions: List[Dict[str, Any]] = field(default_factory=list)
    page_size: int = DEFAULT_PAGE_SIZE
    id_batch_size: int = DEFAULT_ID_BATCH
    citation_page_size: int = DEFAULT_CITATION_PAGE
    timeout: int = 15
    plan_notes: List[str] = field(default_factory=list)


def input_fingerprint_payload(config: SearchConfig) -> Dict[str, Any]:
    plan = config.plan or {}
    return {
        "query_version": config.query_version,
        "mindate": config.mindate,
        "maxdate": config.maxdate,
        "max_records": config.max_records,
        "max_requests": config.max_requests,
        "citation_depth": config.citation_depth,
        "citation_budget": config.citation_budget,
        "known_pmids": list(config.known_pmids),
        "seed_pmids": list(config.seed_pmids),
        "validate_mesh": config.validate_mesh,
        "page_size": config.page_size,
        "raw_query": plan.get("raw_query"),
        "concepts": plan.get("concepts") or [],
    }


def fingerprint_payload(config: SearchConfig) -> Dict[str, Any]:
    payload = input_fingerprint_payload(config)
    payload["compiled_query"] = config.compiled_query
    return payload


def input_fingerprint(config: SearchConfig) -> str:
    blob = json.dumps(input_fingerprint_payload(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def plan_fingerprint(config: SearchConfig) -> str:
    blob = json.dumps(fingerprint_payload(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def parse_pmid_list(raw: Optional[str]) -> List[str]:
    if raw is None or str(raw).strip() == "":
        return []
    seen: List[str] = []
    for part in str(raw).split(","):
        token = part.strip()
        if not token:
            continue
        if not PMID_RE.match(token):
            raise PlanError("invalid pmid list")
        if token not in seen:
            seen.append(token)
    return seen


# ---------------------------------------------------------------------------
# Checkpoint / atomic IO
# ---------------------------------------------------------------------------
def atomic_write_json(path: str, payload: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-litsearch-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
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


def checkpoint_path(output_dir: str) -> str:
    return os.path.join(output_dir, CHECKPOINT_NAME)


def literature_path(output_dir: str) -> str:
    return os.path.join(output_dir, LITERATURE_NAME)


def load_checkpoint(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise CheckpointError("checkpoint not found") from exc
    except json.JSONDecodeError as exc:
        raise CheckpointError("checkpoint is not valid JSON") from exc
    except OSError as exc:
        raise CheckpointError("checkpoint could not be read") from exc
    if not isinstance(data, dict) or data.get("kind") != CHECKPOINT_KIND:
        raise CheckpointError("checkpoint is not a literature_search checkpoint")
    if data.get("schema_version") != CHECKPOINT_SCHEMA:
        raise CheckpointError("checkpoint schema is incompatible")
    return data


def assert_checkpoint_compatible(checkpoint: Dict[str, Any], config: SearchConfig) -> None:
    incoming = input_fingerprint(config)
    stored_input = checkpoint.get("input_fingerprint")
    if stored_input:
        if stored_input != incoming:
            raise CheckpointError("checkpoint fingerprint does not match current plan, dates, or budgets")
        return
    expected = plan_fingerprint(config)
    found = checkpoint.get("fingerprint")
    if found != expected:
        raise CheckpointError("checkpoint fingerprint does not match current plan, dates, or budgets")


def new_checkpoint(config: SearchConfig) -> Dict[str, Any]:
    return {
        "kind": CHECKPOINT_KIND,
        "schema_version": CHECKPOINT_SCHEMA,
        "helper": HELPER_NAME,
        "helper_version": HELPER_VERSION,
        "fingerprint": plan_fingerprint(config),
        "input_fingerprint": input_fingerprint(config),
        "query_version": config.query_version,
        "compiled_query": config.compiled_query,
        "phase": "pubmed_ids",
        "status": "in_progress",
        "request_count": 0,
        "citation_request_count": 0,
        "unresolved_mesh": [],
        "pubmed": {
            "partitions": [],
            "unique_ids": [],
            "query_translations": [],
            "warnings": [],
            "errors": [],
            "coverage_reason": None,
            "truncated_by_max_records": False,
            "truncated_by_max_requests": False,
            "short_page": False,
            "failed_page": False,
            "count_mismatch": False,
            "single_day_overload": False,
            "over_ceiling_no_dates": False,
            "root_range": {"mindate": config.mindate, "maxdate": config.maxdate},
            "root_count": None,
            "range_queue": [],
            "snapshot": None,
        },
        "items": [],
        "summary_failures": [],
        "pending_metadata": [],
        "omitted_metadata": [],
        "abstract_unavailable": [],
        "known_items": None,
        "citation": {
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
        },
        "mesh_resolutions": list(config.mesh_resolutions),
        "plan_notes": list(config.plan_notes),
        "updated_at": _now(),
    }


# ---------------------------------------------------------------------------
# Run context
# ---------------------------------------------------------------------------
class RunContext:
    def __init__(self, config: SearchConfig, transport: Any, state: Dict[str, Any]):
        self.config = config
        self.transport = transport
        self.state = state
        self.source_logs: Dict[str, Dict[str, Any]] = {}
        self.failed_sources: List[Dict[str, str]] = []
        self.provider_failed = False
        self.invalid = False

    def requests_left(self) -> int:
        return max(0, self.config.max_requests - int(self.state.get("request_count") or 0))

    def citation_requests_left(self) -> int:
        used = int(self.state.get("citation_request_count") or 0)
        return max(0, self.config.citation_budget - used)

    def unique_ids(self) -> List[str]:
        return list(self.state["pubmed"]["unique_ids"])

    def add_unique_ids(self, ids: Sequence[str]) -> List[str]:
        existing = self.state["pubmed"]["unique_ids"]
        seen = set(existing)
        added: List[str] = []
        cap = self.config.max_records
        for pmid in ids:
            if not pmid or pmid in seen:
                continue
            if cap is not None and len(existing) >= cap:
                self.state["pubmed"]["truncated_by_max_records"] = True
                break
            existing.append(pmid)
            seen.add(pmid)
            added.append(pmid)
        return added

    def save(self) -> None:
        self.state["updated_at"] = _now()
        atomic_write_json(checkpoint_path(self.config.output_dir), _scrub_secrets(self.state, [_api_key() or ""]))

    def record_log(self, source: str, log: Dict[str, Any]) -> None:
        self.source_logs[source] = log

    def bump(self, *, citation: bool = False) -> None:
        self.state["request_count"] = int(self.state.get("request_count") or 0) + 1
        if citation:
            self.state["citation_request_count"] = int(self.state.get("citation_request_count") or 0) + 1

    def attempt_budget(self, *, citation: bool = False) -> bool:
        if self.requests_left() <= 0:
            self.state["pubmed"]["truncated_by_max_requests"] = True
            return False
        if citation and self.citation_requests_left() <= 0:
            self.state["citation"]["truncated_by_budget"] = True
            return False
        self.bump(citation=citation)
        return True


def _eutils(
    ctx: RunContext,
    path: str,
    params: Dict[str, Any],
    *,
    source: str,
) -> Tuple[pubmed.HttpResponse, Dict[str, Any]]:
    response, log = _safe_request(
        ctx.transport,
        f"{EUTILS_BASE}/{path}",
        params,
        source=source,
        timeout=ctx.config.timeout,
        add_ncbi_key=True,
        on_attempt=lambda: ctx.attempt_budget(),
    )
    ctx.record_log(source, log)
    _ncbi_pause(ctx.transport)
    return response, log


def probe_pubmed_count(ctx: RunContext, mindate: Optional[str], maxdate: Optional[str]) -> Dict[str, Any]:
    params = _with_dates(
        {
            **_eutils_base_params(ctx.config.email, ctx.config.compiled_query),
            "retmax": "0",
            "retstart": "0",
        },
        mindate,
        maxdate,
    )
    response, log = _eutils(ctx, "esearch.fcgi", params, source="pubmed")
    try:
        parsed = parse_esearch_result(response.body)
    except pubmed.SchemaError as exc:
        raise ProviderError("pubmed", "schema") from exc
    parsed["log"] = log
    return parsed


def fetch_pubmed_id_page(
    ctx: RunContext,
    *,
    retstart: int,
    retmax: int,
    mindate: Optional[str],
    maxdate: Optional[str],
    webenv: Optional[str] = None,
    query_key: Optional[str] = None,
) -> Dict[str, Any]:
    params = _with_dates(
        {
            **_eutils_base_params(ctx.config.email, ctx.config.compiled_query),
            "retmax": str(retmax),
            "retstart": str(retstart),
        },
        mindate,
        maxdate,
    )
    if webenv and query_key:
        params["WebEnv"] = webenv
        params["query_key"] = query_key
    response, log = _eutils(ctx, "esearch.fcgi", params, source="pubmed")
    try:
        parsed = parse_esearch_result(response.body)
    except pubmed.SchemaError as exc:
        raise ProviderError("pubmed", "schema") from exc
    parsed["log"] = log
    return parsed


def _append_translation(ctx: RunContext, parsed: Dict[str, Any], mindate: Optional[str], maxdate: Optional[str]) -> None:
    pub = ctx.state["pubmed"]
    translation = parsed.get("query_translation") or ""
    if translation:
        entry = {
            "mindate": mindate,
            "maxdate": maxdate,
            "query_translation": translation,
        }
        if entry not in pub["query_translations"]:
            pub["query_translations"].append(entry)
    for row in parsed.get("warnings") or []:
        if row not in pub["warnings"]:
            pub["warnings"].append(row)
    for row in parsed.get("errors") or []:
        if row not in pub["errors"]:
            pub["errors"].append(row)


def _records_room(ctx: RunContext) -> Optional[int]:
    cap = ctx.config.max_records
    if cap is None:
        return None
    return max(0, cap - len(ctx.unique_ids()))


def _range_eq(left: Optional[str], right: Optional[str]) -> bool:
    return (left or "") == (right or "")


def _ensure_root_queue(ctx: RunContext) -> None:
    pub = ctx.state["pubmed"]
    pub.setdefault("range_queue", [])
    if not pub.get("root_range"):
        pub["root_range"] = {"mindate": ctx.config.mindate, "maxdate": ctx.config.maxdate}
    if pub["range_queue"] or pub.get("partitions"):
        return
    pub["range_queue"] = [
        {
            "mindate": ctx.config.mindate,
            "maxdate": ctx.config.maxdate,
            "status": "pending",
        }
    ]
    ctx.save()


def _interval_list(pub: Dict[str, Any]) -> List[Tuple[date, date]]:
    intervals: List[Tuple[date, date]] = []
    for part in pub.get("partitions") or []:
        if not part.get("mindate") or not part.get("maxdate"):
            continue
        intervals.append((parse_pdat(part["mindate"]), parse_pdat(part["maxdate"], end=True)))
    for item in pub.get("range_queue") or []:
        if item.get("status") in {"complete"}:
            continue
        if not item.get("mindate") or not item.get("maxdate"):
            continue
        intervals.append((parse_pdat(item["mindate"]), parse_pdat(item["maxdate"], end=True)))
    return intervals


def _covers_root(root_start: date, root_end: date, intervals: Sequence[Tuple[date, date]]) -> bool:
    if not intervals:
        return False
    segs = sorted(intervals)
    cursor = root_start
    for start, stop in segs:
        if start > cursor:
            return False
        if stop >= cursor:
            cursor = max(cursor, stop + timedelta(days=1))
    return cursor > root_end


def _gap_ranges(root_start: date, root_end: date, intervals: Sequence[Tuple[date, date]]) -> List[Tuple[date, date]]:
    segs = sorted(intervals)
    gaps: List[Tuple[date, date]] = []
    cursor = root_start
    for start, stop in segs:
        if start > cursor:
            gaps.append((cursor, start - timedelta(days=1)))
        if stop >= cursor:
            cursor = max(cursor, stop + timedelta(days=1))
    if cursor <= root_end:
        gaps.append((cursor, root_end))
    return gaps


def _repair_range_coverage(ctx: RunContext) -> None:
    pub = ctx.state["pubmed"]
    root = pub.get("root_range") or {}
    if not root.get("mindate") or not root.get("maxdate"):
        if pub.get("failed_page") and not any(
            p.get("status") == "failed_page" for p in pub.get("partitions") or []
        ):
            if not any(q.get("status") == "failed_probe" for q in pub.get("range_queue") or []):
                pub.setdefault("range_queue", []).append(
                    {
                        "mindate": ctx.config.mindate,
                        "maxdate": ctx.config.maxdate,
                        "status": "failed_probe",
                    }
                )
                ctx.save()
        return
    start = parse_pdat(root["mindate"])
    stop = parse_pdat(root["maxdate"], end=True)
    intervals = _interval_list(pub)
    if _covers_root(start, stop, intervals):
        return
    for gap_start, gap_stop in _gap_ranges(start, stop, intervals):
        pub.setdefault("range_queue", []).append(
            {
                "mindate": format_pdat(gap_start),
                "maxdate": format_pdat(gap_stop),
                "status": "pending",
            }
        )
    if pub.get("failed_page") and not any(
        p.get("status") == "failed_page" for p in pub.get("partitions") or []
    ):
        if not any(q.get("status") == "failed_probe" for q in pub.get("range_queue") or []):
            if pub["range_queue"]:
                pub["range_queue"][-1]["status"] = "failed_probe"
    ctx.save()


def _finish_leaf_accounting(ctx: RunContext, partition: Dict[str, Any]) -> None:
    pub = ctx.state["pubmed"]
    unique = len(dict.fromkeys(partition.get("ids") or []))
    partition["unique_count"] = unique
    count = int(partition.get("count") or 0)
    if partition.get("status") in {"complete", "complete_declared_bound"} and unique < count:
        if pub.get("truncated_by_max_records"):
            return
        partition["status"] = "count_mismatch"
        pub["count_mismatch"] = True
        pub["coverage_reason"] = (
            "distinct PubMed IDs for a date partition are fewer than Count; "
            "duplicate or unstable pages are treated as incomplete"
        )


def _paginate_partition(ctx: RunContext, partition: Dict[str, Any]) -> None:
    pub = ctx.state["pubmed"]
    mindate = partition.get("mindate")
    maxdate = partition.get("maxdate")
    count = int(partition.get("count") or 0)
    webenv = partition.get("webenv")
    query_key = partition.get("query_key")
    if count == 0:
        partition["status"] = "complete"
        ctx.save()
        return
    while True:
        if partition["next_retstart"] >= count:
            partition["status"] = "complete"
            break
        room = _records_room(ctx)
        if room == 0:
            partition["status"] = "complete_declared_bound"
            pub["truncated_by_max_records"] = True
            break
        if ctx.requests_left() <= 0:
            partition["status"] = "truncated_max_requests"
            pub["truncated_by_max_requests"] = True
            break
        remaining = count - partition["next_retstart"]
        want = min(ctx.config.page_size, remaining)
        if room is not None:
            want = min(want, room)
        if want <= 0:
            partition["status"] = "complete_declared_bound"
            pub["truncated_by_max_records"] = True
            break
        retstart = partition["next_retstart"]
        try:
            page = fetch_pubmed_id_page(
                ctx,
                retstart=retstart,
                retmax=want,
                mindate=mindate,
                maxdate=maxdate,
                webenv=webenv,
                query_key=query_key,
            )
        except ProviderError as exc:
            if exc.kind == "max_requests":
                partition["status"] = "truncated_max_requests"
                pub["truncated_by_max_requests"] = True
                break
            partition["pages"].append(
                {
                    "retstart": retstart,
                    "requested": want,
                    "received": 0,
                    "status": "failed",
                    "error": exc.kind,
                }
            )
            partition["status"] = "failed_page"
            pub["failed_page"] = True
            ctx.failed_sources.append({"source": "pubmed", "error": exc.kind})
            ctx.save()
            return
        _append_translation(ctx, page, mindate, maxdate)
        if page.get("webenv") and not webenv:
            partition["webenv"] = page.get("webenv")
            partition["query_key"] = page.get("query_key")
            webenv = partition["webenv"]
            query_key = partition["query_key"]
        ids = [pmid for pmid in page["ids"] if PMID_RE.match(pmid)]
        received = len(ids)
        expected = min(want, remaining)
        page_row = {
            "retstart": retstart,
            "requested": want,
            "received": received,
            "status": "ok",
        }
        if received < expected:
            page_row["status"] = "short_page"
            partition["pages"].append(page_row)
            partition["status"] = "short_page"
            pub["short_page"] = True
            pub["coverage_reason"] = (
                "a PubMed page returned fewer IDs than the remaining Count; "
                "retrieval is incomplete and must not be treated as finished"
            )
            ctx.save()
            _finish_leaf_accounting(ctx, partition)
            return
        partition["pages"].append(page_row)
        partition["ids"].extend(ids)
        ctx.add_unique_ids(ids)
        partition["next_retstart"] = retstart + received
        ctx.save()
        if received == 0:
            partition["status"] = "short_page"
            pub["short_page"] = True
            _finish_leaf_accounting(ctx, partition)
            return
    if partition["status"] == "in_progress":
        partition["status"] = "complete"
    _finish_leaf_accounting(ctx, partition)
    ctx.save()


def _process_range_item(ctx: RunContext, item: Dict[str, Any]) -> None:
    pub = ctx.state["pubmed"]
    mindate = item.get("mindate")
    maxdate = item.get("maxdate")
    item["status"] = "probing"
    ctx.save()
    try:
        probe = probe_pubmed_count(ctx, mindate, maxdate)
    except ProviderError as exc:
        if exc.kind == "max_requests":
            pub["truncated_by_max_requests"] = True
            item["status"] = "pending"
            return
        item["status"] = "failed_probe"
        item["error"] = exc.kind
        pub["failed_page"] = True
        ctx.provider_failed = True
        ctx.failed_sources.append({"source": "pubmed", "error": exc.kind})
        ctx.save()
        return
    pub["failed_page"] = False
    _append_translation(ctx, probe, mindate, maxdate)
    count = int(probe["count"])
    if pub.get("root_count") is None and _range_eq(mindate, (pub.get("root_range") or {}).get("mindate")) and _range_eq(
        maxdate, (pub.get("root_range") or {}).get("maxdate")
    ):
        pub["root_count"] = count
    snapshot = {
        "method": "esearch_usehistory" if probe.get("webenv") else "term_retstart",
        "webenv_present": bool(probe.get("webenv")),
        "query_key_present": bool(probe.get("query_key")),
        "limitations": (
            "WebEnv/QueryKey is a server-side ESearch history handle for this session, "
            "not a durable freeze of the PubMed corpus; a sort key alone is not a snapshot"
        ),
    }
    pub["snapshot"] = snapshot
    if count > PUBMED_ID_CEILING:
        if not mindate or not maxdate:
            pub["over_ceiling_no_dates"] = True
            pub["coverage_reason"] = (
                "pubmed count exceeds the 9999 retrieval ceiling and no publication-date "
                "bounds were supplied; set --mindate and --maxdate rather than dropping IDs"
            )
            item["status"] = "over_ceiling"
            ctx.save()
            return
        start = parse_pdat(mindate, end=False)
        stop = parse_pdat(maxdate, end=True)
        if start == stop:
            pub["single_day_overload"] = True
            pub["coverage_reason"] = (
                "pubmed count exceeds the 9999 retrieval ceiling on a single publication day; "
                "the set cannot be split further and retrieval is incomplete"
            )
            pub["partitions"].append(
                {
                    "mindate": mindate,
                    "maxdate": maxdate,
                    "count": count,
                    "ids": [],
                    "pages": [],
                    "status": "unsplittable_day",
                    "next_retstart": 0,
                    "unique_count": 0,
                    "snapshot": snapshot,
                }
            )
            item["status"] = "unsplittable_day"
            ctx.save()
            return
        mid = start + (stop - start) // 2
        left = {
            "mindate": format_pdat(start),
            "maxdate": format_pdat(mid),
            "status": "pending",
        }
        right = {
            "mindate": format_pdat(mid + timedelta(days=1)),
            "maxdate": format_pdat(stop),
            "status": "pending",
        }
        queue = pub["range_queue"]
        try:
            index = queue.index(item)
        except ValueError:
            index = 0
        queue[index : index + 1] = [left, right]
        ctx.save()
        return

    partition = {
        "mindate": mindate,
        "maxdate": maxdate,
        "count": count,
        "ids": [],
        "pages": [],
        "status": "in_progress",
        "next_retstart": 0,
        "webenv": probe.get("webenv") or "",
        "query_key": probe.get("query_key") or "",
        "snapshot": snapshot,
        "unique_count": 0,
    }
    pub["partitions"].append(partition)
    item["status"] = "leaf"
    ctx.save()
    _paginate_partition(ctx, partition)


def retrieve_partition(ctx: RunContext, mindate: Optional[str], maxdate: Optional[str]) -> None:
    pub = ctx.state["pubmed"]
    pub.setdefault("range_queue", []).append(
        {"mindate": mindate, "maxdate": maxdate, "status": "pending"}
    )
    ctx.save()
    retrieve_pubmed_ids(ctx)


def resume_pubmed_ids(ctx: RunContext) -> None:
    retrieve_pubmed_ids(ctx)


def retrieve_pubmed_ids(ctx: RunContext) -> None:
    pub = ctx.state["pubmed"]
    _ensure_root_queue(ctx)
    _repair_range_coverage(ctx)
    unfinished = [
        p
        for p in pub.get("partitions") or []
        if p.get("status") in {"in_progress", "failed_page", "short_page"}
    ]
    for partition in unfinished:
        if partition.get("status") == "short_page":
            continue_from = partition.get("next_retstart") or 0
        elif partition.get("status") == "failed_page":
            pages = partition.get("pages") or []
            failed = [p for p in pages if p.get("status") == "failed"]
            continue_from = failed[-1]["retstart"] if failed else partition.get("next_retstart") or 0
            partition["pages"] = [p for p in pages if p.get("status") != "failed"]
        else:
            continue_from = partition.get("next_retstart") or 0
        pub["failed_page"] = False
        pub["short_page"] = False
        partition["status"] = "in_progress"
        partition["next_retstart"] = continue_from
        _paginate_partition(ctx, partition)
        if pub.get("failed_page") or pub.get("short_page"):
            return
    while True:
        pending = [
            q
            for q in pub.get("range_queue") or []
            if q.get("status") in {"pending", "failed_probe", "probing"}
        ]
        if not pending:
            break
        if pub.get("over_ceiling_no_dates") or pub.get("single_day_overload"):
            break
        room = _records_room(ctx)
        if room == 0:
            pub["truncated_by_max_records"] = True
            break
        if ctx.requests_left() <= 0:
            pub["truncated_by_max_requests"] = True
            break
        _process_range_item(ctx, pending[0])
        if pub.get("failed_page") or pub.get("short_page") or pub.get("over_ceiling_no_dates"):
            break


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------
def _item_from_summary(row: Dict[str, Any], defaults: Dict[str, Any]) -> Dict[str, Any]:
    item = pubmed.blank_item("pubmed", defaults)
    for key in pubmed.ITEM_SCHEMA_KEYS:
        if key in ("sources", "direction"):
            continue
        if row.get(key):
            item[key] = row[key]
    item["sources"] = ["pubmed"]
    item["provenance"] = [{"kind": "pubmed_esearch", "accessed": _now()}]
    item["abstract_status"] = "pending"
    return pubmed.finalize_item(item)


def _ids_with_summaries(ctx: RunContext) -> set:
    have = set()
    for item in ctx.state.get("items") or []:
        pmid = str(item.get("pmid") or "")
        if not pmid:
            continue
        if item.get("title") or item.get("journal") or item.get("pubdate"):
            have.add(pmid)
    return have


def metadata_pending(ctx: RunContext) -> List[str]:
    have = _ids_with_summaries(ctx)
    return [pmid for pmid in ctx.unique_ids() if pmid not in have]


def fetch_pubmed_metadata(ctx: RunContext) -> None:
    defaults = pubmed.load_evidence_defaults()
    ctx.state.setdefault("pending_metadata", [])
    ctx.state.setdefault("omitted_metadata", [])
    ctx.state.setdefault("summary_failures", [])
    retryable = list(ctx.state.get("summary_failures") or [])
    ctx.state["summary_failures"] = []
    pending = []
    seen = set()
    for pmid in metadata_pending(ctx) + retryable + list(ctx.state.get("omitted_metadata") or []):
        if pmid not in seen:
            pending.append(pmid)
            seen.add(pmid)
    ctx.state["omitted_metadata"] = []
    ctx.state["pending_metadata"] = list(pending)
    batch = max(1, ctx.config.id_batch_size)
    offset = 0
    while offset < len(pending):
        chunk = pending[offset : offset + batch]
        if ctx.requests_left() <= 0:
            ctx.state["pubmed"]["truncated_by_max_requests"] = True
            leftover = pending[offset:]
            for pmid in leftover:
                if pmid not in ctx.state["omitted_metadata"]:
                    ctx.state["omitted_metadata"].append(pmid)
            ctx.state["pending_metadata"] = list(leftover)
            ctx.save()
            return
        params = {
            "db": "pubmed",
            "id": ",".join(chunk),
            "retmode": "xml",
            "tool": TOOL_NAME,
            "email": ctx.config.email,
        }
        try:
            response, _log = _eutils(ctx, "esummary.fcgi", params, source="pubmed")
            summaries = pubmed.parse_pubmed_esummary(response.body, defaults)
        except (ProviderError, pubmed.SchemaError) as exc:
            kind = getattr(exc, "kind", "schema")
            if kind == "max_requests":
                ctx.state["pubmed"]["truncated_by_max_requests"] = True
                leftover = pending[offset:]
                for pmid in leftover:
                    if pmid not in ctx.state["omitted_metadata"]:
                        ctx.state["omitted_metadata"].append(pmid)
                ctx.state["pending_metadata"] = list(leftover)
                ctx.save()
                return
            for pmid in chunk:
                if pmid not in ctx.state["summary_failures"]:
                    ctx.state["summary_failures"].append(pmid)
            ctx.failed_sources.append({"source": "pubmed_esummary", "error": str(kind)})
            offset += len(chunk)
            ctx.save()
            continue
        by_pmid = {str(item.get("pmid") or ""): item for item in summaries}
        for pmid in chunk:
            row = by_pmid.get(pmid)
            if row is None:
                if pmid not in ctx.state["summary_failures"]:
                    ctx.state["summary_failures"].append(pmid)
                continue
            ctx.state["items"].append(_item_from_summary(row, defaults))
        try:
            fetch_resp, _ = _eutils(ctx, "efetch.fcgi", params, source="pubmed")
            abstracts = pubmed.parse_pubmed_efetch_abstracts(fetch_resp.body)
        except (ProviderError, pubmed.SchemaError):
            for pmid in chunk:
                item = next((it for it in ctx.state["items"] if it.get("pmid") == pmid), None)
                if item is not None:
                    item["abstract_status"] = "unavailable"
                if pmid not in ctx.state["abstract_unavailable"]:
                    ctx.state["abstract_unavailable"].append(pmid)
            offset += len(chunk)
            ctx.state["pending_metadata"] = [p for p in pending[offset:] if p not in _ids_with_summaries(ctx)]
            ctx.save()
            continue
        items_by_pmid = {str(it.get("pmid") or ""): it for it in ctx.state["items"]}
        for pmid in chunk:
            item = items_by_pmid.get(pmid)
            if item is None:
                continue
            text = abstracts.get(pmid)
            if text:
                item["abstract"] = text
                item["abstract_status"] = "available"
            else:
                item["abstract_status"] = "unavailable"
                if pmid not in ctx.state["abstract_unavailable"]:
                    ctx.state["abstract_unavailable"].append(pmid)
        offset += len(chunk)
        ctx.state["pending_metadata"] = [p for p in pending[offset:] if p not in _ids_with_summaries(ctx)]
        ctx.save()
    ctx.state["pending_metadata"] = metadata_pending(ctx)
    ctx.save()


def _ensure_seed_metadata(ctx: RunContext) -> None:
    have = {str(it.get("pmid") or "") for it in ctx.state.get("items") or []}
    missing = [pmid for pmid in ctx.config.seed_pmids if pmid not in have]
    if not missing:
        return
    defaults = pubmed.load_evidence_defaults()
    batch = max(1, ctx.config.id_batch_size)
    for offset in range(0, len(missing), batch):
        chunk = missing[offset : offset + batch]
        if ctx.requests_left() <= 0:
            ctx.state["pubmed"]["truncated_by_max_requests"] = True
            break
        params = {
            "db": "pubmed",
            "id": ",".join(chunk),
            "retmode": "xml",
            "tool": TOOL_NAME,
            "email": ctx.config.email,
        }
        try:
            response, _ = _eutils(ctx, "esummary.fcgi", params, source="pubmed")
            summaries = pubmed.parse_pubmed_esummary(response.body, defaults)
        except (ProviderError, pubmed.SchemaError):
            for pmid in chunk:
                item = pubmed.blank_item("seed", defaults)
                item["pmid"] = pmid
                item["sources"] = ["seed"]
                item["provenance"] = [{"kind": "manual_seed", "accessed": _now()}]
                item["abstract_status"] = "unavailable"
                ctx.state["items"].append(pubmed.finalize_item(item))
            continue
        by_pmid = {str(item.get("pmid") or ""): item for item in summaries}
        for pmid in chunk:
            row = by_pmid.get(pmid)
            if row is None:
                item = pubmed.blank_item("seed", defaults)
                item["pmid"] = pmid
            else:
                item = _item_from_summary(row, defaults)
            item["sources"] = ["seed"] if "pubmed" not in (item.get("sources") or []) else list(item["sources"])
            if "seed" not in item["sources"]:
                item["sources"].append("seed")
            item.setdefault("provenance", [])
            if not any(p.get("kind") == "manual_seed" for p in item["provenance"]):
                item["provenance"].append({"kind": "manual_seed", "accessed": _now()})
            ctx.state["items"].append(item)
        ctx.save()


# ---------------------------------------------------------------------------
# Known PMIDs — primary-search recovery only
# ---------------------------------------------------------------------------
def account_known_items(ctx: RunContext) -> None:
    primary = set(ctx.unique_ids())
    recovered: List[str] = []
    missing: List[Dict[str, Any]] = []
    for pmid in ctx.config.known_pmids:
        if pmid in primary:
            recovered.append(pmid)
        else:
            missing.append(
                {
                    "pmid": pmid,
                    "reason": "not_in_primary_search_ids",
                    "checks": {
                        "in_primary_ids": False,
                        "in_seed_list": pmid in ctx.config.seed_pmids,
                        "found_via_citation": False,
                    },
                }
            )
    ctx.state["known_items"] = {
        "recovered_by_primary_search": recovered,
        "missing": missing,
        "independent_set_size": len(ctx.config.known_pmids),
        "independent_set_unavailable": not ctx.config.known_pmids,
    }


def _update_known_citation_flags(ctx: RunContext) -> None:
    known = ctx.state.get("known_items")
    if not known:
        return
    cited = set()
    for edge in ctx.state.get("citation", {}).get("edges") or []:
        if edge.get("to_pmid"):
            cited.add(str(edge["to_pmid"]))
        if edge.get("from_pmid"):
            cited.add(str(edge["from_pmid"]))
    for row in known.get("missing") or []:
        row["checks"]["found_via_citation"] = row["pmid"] in cited
        if row["checks"]["found_via_citation"] and row["pmid"] not in set(ctx.unique_ids()):
            row["reason"] = "not_in_primary_search_ids"
            row["checks"]["citation_hit_is_not_primary_recovery"] = True


# ---------------------------------------------------------------------------
# Europe PMC citation chasing
# ---------------------------------------------------------------------------
def parse_europepmc_links(body: bytes, kind: str) -> Dict[str, Any]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise pubmed.SchemaError("invalid json") from exc
    if not isinstance(data, dict):
        raise pubmed.SchemaError("json root must be an object")
    hit = data.get("hitCount")
    if kind == "references":
        container = data.get("referenceList")
        rows = container.get("reference") if isinstance(container, dict) else None
    else:
        container = data.get("citationList")
        rows = container.get("citation") if isinstance(container, dict) else None
    absent = container is None
    if rows is None:
        parsed_rows: List[Any] = []
    elif not isinstance(rows, list):
        raise pubmed.SchemaError("citation rows are not a list")
    else:
        parsed_rows = rows
    records: List[Dict[str, Any]] = []
    for row in parsed_rows:
        if not isinstance(row, dict):
            continue
        # Europe PMC's native MED citation records use id, not a pmid field.
        # Numeric identifiers from other providers are not necessarily PMIDs.
        provider_source = str(row.get("source") or "")
        pmid = str(row.get("pmid") or "")
        if not pmid and provider_source.upper() == "MED":
            pmid = str(row.get("id") or "")
        if pmid and not PMID_RE.match(pmid):
            pmid = ""
        doi = pubmed.normalize_doi(str(row.get("doi") or row.get("DOI") or ""))
        records.append(
            {
                "pmid": pmid,
                "doi": doi,
                "id": str(row.get("id") or pmid or doi),
                "title": str(row.get("title") or ""),
                "authors": str(row.get("authorString") or ""),
                "year": str(row.get("pubYear") or ""),
                "journal": str(row.get("journalTitle") or row.get("journalAbbreviation") or ""),
                "source": provider_source or ("MED" if pmid else "unknown"),
            }
        )
    return {
        "hit_count": hit if isinstance(hit, int) else None,
        "absent_list": absent,
        "records": records,
        "next_page_available": (
            isinstance(hit, int) and hit > 0 and not absent and len(records) > 0
        ),
    }


def _citation_item(row: Dict[str, Any], *, direction: str, from_pmid: str, depth: int) -> Dict[str, Any]:
    defaults = pubmed.load_evidence_defaults()
    item = pubmed.blank_item("europepmc", defaults)
    item["pmid"] = row.get("pmid") or ""
    item["doi"] = row.get("doi") or ""
    item["title"] = row.get("title") or ""
    item["authors"] = row.get("authors") or ""
    item["year"] = row.get("year") or ""
    item["journal"] = row.get("journal") or ""
    item["sources"] = ["europepmc"]
    item["provenance"] = [
        {
            "kind": "citation",
            "direction": direction,
            "from_pmid": from_pmid,
            "provider": "europepmc",
            "depth": depth,
            "accessed": _now(),
            "index_coverage": "europepmc_citation_index_not_global",
        }
    ]
    item["abstract_status"] = "unavailable"
    return pubmed.finalize_item(item)


def _fetch_epmc_page(
    ctx: RunContext,
    pmid: str,
    kind: str,
    page: int,
) -> Dict[str, Any]:
    path_url = (
        f"{EUROPEPMC_REST}/MED/{pmid}/{kind}/{page}/{ctx.config.citation_page_size}/json"
    )
    params = {
        "page": str(page),
        "pageSize": str(ctx.config.citation_page_size),
        "format": "json",
    }
    response, log = _safe_request(
        ctx.transport,
        f"{EUROPEPMC_REST}/MED/{pmid}/{kind}",
        params,
        source="europepmc",
        timeout=ctx.config.timeout,
        path_url=path_url,
        on_attempt=lambda: ctx.attempt_budget(citation=True),
    )
    ctx.record_log(f"europepmc_{kind}", log)
    try:
        parsed = parse_europepmc_links(response.body, kind)
    except pubmed.SchemaError as exc:
        raise ProviderError("europepmc", "schema") from exc
    parsed["accessed"] = log.get("accessed") or _now()
    parsed["log"] = log
    return parsed


def _edge_key(edge: Dict[str, Any]) -> str:
    return "|".join(
        [
            str(edge.get("from_pmid") or ""),
            str(edge.get("to_pmid") or ""),
            str(edge.get("to_doi") or ""),
            str(edge.get("direction") or ""),
            str(edge.get("provider_id") or edge.get("id") or ""),
            str(edge.get("provider") or ""),
        ]
    )


def _add_citation_edge(cit: Dict[str, Any], edge: Dict[str, Any]) -> bool:
    keys = cit.setdefault("edge_keys", [])
    key = _edge_key(edge)
    if key in keys:
        return False
    keys.append(key)
    cit.setdefault("edges", []).append(edge)
    return True


def _node_state(cit: Dict[str, Any], pmid: str, depth: int) -> Dict[str, Any]:
    nodes = cit.setdefault("nodes", {})
    node = nodes.get(pmid)
    if node is None:
        node = {
            "depth": depth,
            "directions": {
                "references": {
                    "page": 1,
                    "seen_ids": [],
                    "hit_count": None,
                    "status": "pending",
                },
                "citations": {
                    "page": 1,
                    "seen_ids": [],
                    "hit_count": None,
                    "status": "pending",
                },
            },
        }
        nodes[pmid] = node
    node["depth"] = depth
    return node


def _expand_direction(ctx: RunContext, pmid: str, depth: int, kind: str, direction: str) -> None:
    cit = ctx.state["citation"]
    node = _node_state(cit, pmid, depth)
    dstate = node["directions"][kind]
    if dstate.get("status") in {"complete", "provider_zero"}:
        return
    visited = set(cit.get("visited") or [])
    page = int(dstate.get("page") or 1)
    seen_ids = list(dstate.get("seen_ids") or [])
    hit_count = dstate.get("hit_count")
    while True:
        dstate["status"] = "in_progress"
        dstate["page"] = page
        dstate["kind"] = kind
        dstate["direction"] = direction
        ctx.save()
        try:
            parsed = _fetch_epmc_page(ctx, pmid, kind, page)
        except ProviderError as exc:
            if exc.kind in {"budget", "max_requests"}:
                cit["truncated_by_budget"] = True
                dstate["status"] = "pending"
                cit.setdefault("unexpanded", []).append(
                    {"pmid": pmid, "depth": depth, "reason": "budget", "kind": kind, "page": page}
                )
                ctx.save()
                return
            dstate["status"] = "failed"
            dstate["error"] = exc.kind
            cit.setdefault("failures", []).append(
                {
                    "pmid": pmid,
                    "kind": kind,
                    "direction": direction,
                    "page": page,
                    "error": exc.kind,
                    "index_coverage": "europepmc_citation_index_not_global",
                    "not_global_zero": True,
                }
            )
            ctx.failed_sources.append({"source": f"europepmc_{kind}", "error": exc.kind})
            ctx.save()
            return
        if parsed["absent_list"]:
            dstate["status"] = "failed"
            cit.setdefault("failures", []).append(
                {
                    "pmid": pmid,
                    "kind": kind,
                    "direction": direction,
                    "page": page,
                    "error": "absent_list",
                    "hit_count": parsed["hit_count"],
                    "index_coverage": "europepmc_citation_index_not_global",
                    "not_global_zero": True,
                }
            )
            ctx.save()
            return
        if hit_count is None:
            hit_count = parsed["hit_count"]
            dstate["hit_count"] = hit_count
        if hit_count is None:
            dstate["status"] = "failed"
            cit.setdefault("failures", []).append(
                {
                    "pmid": pmid,
                    "kind": kind,
                    "direction": direction,
                    "page": page,
                    "error": "missing_hit_count",
                    "index_coverage": "europepmc_citation_index_not_global",
                    "not_global_zero": True,
                }
            )
            ctx.save()
            return
        if hit_count == 0:
            dstate["status"] = "provider_zero"
            cit.setdefault("provider_zero", []).append(
                {
                    "pmid": pmid,
                    "kind": kind,
                    "direction": direction,
                    "provider_reports_zero": True,
                    "global_zero": False,
                    "index_coverage": "europepmc_citation_index_not_global",
                }
            )
            ctx.save()
            return
        new = 0
        for row in parsed["records"]:
            rec_id = str(row.get("id") or row.get("pmid") or row.get("doi") or "")
            if rec_id and rec_id in seen_ids:
                continue
            if rec_id:
                seen_ids.append(rec_id)
            new += 1
            to_pmid = row.get("pmid") or ""
            edge = {
                "from_pmid": pmid,
                "to_pmid": to_pmid,
                "to_doi": row.get("doi") or "",
                "direction": direction,
                "provider": "europepmc",
                "provider_id": rec_id,
                "id": rec_id,
                "accessed": parsed.get("accessed") or _now(),
                "depth": depth + 1,
                "source": row.get("source") or "MED",
                "index_coverage": "europepmc_citation_index_not_global",
            }
            if _add_citation_edge(cit, edge):
                cit.setdefault("items", []).append(
                    _citation_item(row, direction=direction, from_pmid=pmid, depth=depth + 1)
                )
            if to_pmid and to_pmid not in visited and depth + 1 < ctx.config.citation_depth:
                cit.setdefault("frontier", []).append({"pmid": to_pmid, "depth": depth + 1})
            elif to_pmid and depth + 1 >= ctx.config.citation_depth:
                cit["truncated_by_depth"] = True
        dstate["seen_ids"] = seen_ids
        unique_seen = len(seen_ids)
        if unique_seen >= hit_count:
            dstate["status"] = "complete"
            ctx.save()
            return
        if not parsed["records"] or new == 0:
            dstate["status"] = "failed"
            cit.setdefault("failures", []).append(
                {
                    "pmid": pmid,
                    "kind": kind,
                    "direction": direction,
                    "page": page,
                    "error": "short_page" if not parsed["records"] else "duplicate_page",
                    "received": unique_seen,
                    "hit_count": hit_count,
                    "not_global_zero": True,
                }
            )
            ctx.save()
            return
        page += 1
        dstate["page"] = page
        ctx.save()


def chase_citations(ctx: RunContext) -> None:
    cit = ctx.state["citation"]
    depth_limit = ctx.config.citation_depth
    if depth_limit <= 0 or not ctx.config.seed_pmids:
        if depth_limit > 0 and not ctx.config.seed_pmids:
            cit["unexpanded"] = []
            cit.setdefault("notes", []).append("citation depth requested but no seed_pmids")
        return
    cit.setdefault("nodes", {})
    cit.setdefault("visited", [])
    cit.setdefault("frontier", [])
    cit.setdefault("edge_keys", [])
    visited = set(cit.get("visited") or [])
    work: deque = deque()
    queued = set()

    def _enqueue(pmid: str, depth: int) -> None:
        if pmid in queued:
            return
        queued.add(pmid)
        work.append((pmid, depth))

    for pmid, node in list(cit["nodes"].items()):
        if pmid not in visited:
            _enqueue(pmid, int(node.get("depth") or 0))
    for row in cit.get("frontier") or []:
        _enqueue(str(row["pmid"]), int(row.get("depth") or 0))
    if not cit["nodes"] and not cit.get("frontier"):
        for pmid in ctx.config.seed_pmids:
            _enqueue(pmid, 0)
    for pmid in ctx.config.seed_pmids:
        if pmid not in visited and pmid not in queued:
            _enqueue(pmid, 0)

    while work:
        pmid, depth = work.popleft()
        queued.discard(pmid)
        if pmid in visited:
            continue
        if depth >= depth_limit:
            cit["truncated_by_depth"] = True
            cit.setdefault("unexpanded", []).append(
                {"pmid": pmid, "depth": depth, "reason": "depth_limit"}
            )
            continue
        node = _node_state(cit, pmid, depth)
        ctx.save()
        for kind, direction in (("references", "backward"), ("citations", "forward")):
            status = node["directions"][kind].get("status")
            if status in {"complete", "provider_zero"}:
                continue
            if status == "failed":
                node["directions"][kind]["status"] = "pending"
            _expand_direction(ctx, pmid, depth, kind, direction)
            if cit.get("truncated_by_budget"):
                cit.setdefault("unexpanded", []).append(
                    {"pmid": pmid, "depth": depth, "reason": "budget", "kind": kind}
                )
                for rest_pmid, rest_depth in work:
                    cit["unexpanded"].append(
                        {"pmid": rest_pmid, "depth": rest_depth, "reason": "budget"}
                    )
                cit["frontier"] = [{"pmid": p, "depth": d} for p, d in work]
                ctx.save()
                return
        dirs_ok = all(
            node["directions"][kind].get("status") in {"complete", "provider_zero"}
            for kind in ("references", "citations")
        )
        if dirs_ok:
            if pmid not in cit["visited"]:
                cit["visited"].append(pmid)
            visited.add(pmid)
        for row in cit.get("frontier") or []:
            child = str(row.get("pmid") or "")
            if child and child not in visited and child not in queued:
                _enqueue(child, int(row.get("depth") or 0))
        cit["frontier"] = [
            {"pmid": p, "depth": d}
            for p, d in work
            if p not in visited
        ]
        ctx.save()
    cit["index_coverage"] = "europepmc_citation_index_not_global"
    cit["global_citation_completeness"] = "not_claimed"
    ctx.save()


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------
def merge_literature_items(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []
    by_doi: Dict[str, Dict[str, Any]] = {}
    by_pmid: Dict[str, Dict[str, Any]] = {}

    def _index(rec: Dict[str, Any]) -> None:
        doi = pubmed.normalize_doi(rec.get("doi") or "")
        pmid = (rec.get("pmid") or "").strip()
        if doi:
            by_doi[doi] = rec
        if pmid:
            by_pmid[pmid] = rec

    for original in items:
        rec = dict(original)
        rec["sources"] = list(rec.get("sources") or [])
        rec["provenance"] = list(rec.get("provenance") or [])
        doi = pubmed.normalize_doi(rec.get("doi") or "")
        pmid = (rec.get("pmid") or "").strip()
        existing = None
        if doi and doi in by_doi:
            existing = by_doi[doi]
        elif pmid and pmid in by_pmid:
            existing = by_pmid[pmid]
        if existing is None:
            merged.append(rec)
            _index(rec)
            continue
        for source in rec["sources"]:
            if source not in existing["sources"]:
                existing["sources"].append(source)
        existing["provenance"].extend(rec["provenance"])
        for key, value in rec.items():
            if key in ("sources", "provenance", "direction"):
                continue
            if not existing.get(key) and value:
                existing[key] = value
        _index(existing)
    for rec in merged:
        pubmed.finalize_item(rec)
    return merged


# ---------------------------------------------------------------------------
# Completeness / export
# ---------------------------------------------------------------------------
def retrieval_status(ctx: RunContext) -> Tuple[str, int, str]:
    pub = ctx.state["pubmed"]
    cit = ctx.state.get("citation") or {}
    if ctx.invalid:
        return "error", 1, "invalid_input"
    progress = bool(ctx.unique_ids()) or any(
        (p.get("ids") or p.get("pages")) for p in pub.get("partitions") or []
    )
    if ctx.provider_failed and not progress:
        return "error", 3, "provider_failure"
    if ctx.state.get("unresolved_mesh"):
        return "incomplete", 2, "unresolved_mesh"
    if pub.get("over_ceiling_no_dates") or pub.get("single_day_overload"):
        return "incomplete", 2, pub.get("coverage_reason") or "pubmed_ceiling"
    if pub.get("failed_page") or pub.get("short_page") or pub.get("count_mismatch"):
        return "incomplete", 2, pub.get("coverage_reason") or "page_incomplete"
    pending_ranges = [
        q
        for q in pub.get("range_queue") or []
        if q.get("status") in {"pending", "failed_probe", "probing"}
    ]
    if pending_ranges:
        return "incomplete", 2, "unprocessed_date_ranges"
    unfinished = [
        p
        for p in pub.get("partitions") or []
        if p.get("status") in {"in_progress", "failed_page", "short_page", "count_mismatch"}
    ]
    if unfinished:
        return "incomplete", 2, "unprocessed_pages"
    root = pub.get("root_range") or {}
    if root.get("mindate") and root.get("maxdate"):
        covered = []
        for part in pub.get("partitions") or []:
            if part.get("mindate") and part.get("maxdate"):
                covered.append(
                    (parse_pdat(part["mindate"]), parse_pdat(part["maxdate"], end=True))
                )
        if not _covers_root(
            parse_pdat(root["mindate"]), parse_pdat(root["maxdate"], end=True), covered
        ):
            return "incomplete", 2, "date_range_gap"
    if pub.get("truncated_by_max_requests"):
        return "incomplete", 2, "max_requests"
    unique = len(ctx.unique_ids())
    root_count = pub.get("root_count")
    if pub.get("truncated_by_max_records"):
        exact = (
            ctx.config.max_records is not None
            and root_count is not None
            and unique == root_count == ctx.config.max_records
        )
        if not exact:
            return "incomplete", 2, "truncated_before_count"
    pending_meta = (
        metadata_pending(ctx)
        or list(ctx.state.get("pending_metadata") or [])
        or list(ctx.state.get("omitted_metadata") or [])
        or list(ctx.state.get("summary_failures") or [])
    )
    if pending_meta:
        return "incomplete", 2, "pending_metadata"
    if ctx.config.citation_depth > 0 and ctx.config.seed_pmids:
        if cit.get("truncated_by_budget"):
            return "incomplete", 2, "citation_budget"
        visited = set(cit.get("visited") or [])
        nodes = cit.get("nodes") or {}
        for seed in ctx.config.seed_pmids:
            node = nodes.get(seed)
            if seed not in visited:
                return "incomplete", 2, "citation_frontier"
            if node:
                for dstate in (node.get("directions") or {}).values():
                    if dstate.get("status") not in {"complete", "provider_zero"}:
                        return "incomplete", 2, "citation_frontier"
        for pmid, node in nodes.items():
            depth = int(node.get("depth") or 0)
            if depth >= ctx.config.citation_depth:
                continue
            for dstate in (node.get("directions") or {}).values():
                if dstate.get("status") not in {"complete", "provider_zero"}:
                    return "incomplete", 2, "citation_frontier"
        open_frontier = [
            row
            for row in cit.get("frontier") or []
            if int(row.get("depth") or 0) < ctx.config.citation_depth
            and row.get("pmid") not in visited
        ]
        if open_frontier:
            return "incomplete", 2, "citation_frontier"
        if any(u.get("reason") == "budget" for u in cit.get("unexpanded") or []):
            return "incomplete", 2, "citation_budget"
    return "complete", 0, "complete_for_declared_scope"


def _pubmed_count_total(ctx: RunContext) -> Optional[int]:
    pub = ctx.state["pubmed"]
    if pub.get("over_ceiling_no_dates"):
        return pub.get("root_count")
    if pub.get("root_count") is not None:
        return pub.get("root_count")
    return None


def build_envelope(ctx: RunContext, status: str, reason: str) -> Dict[str, Any]:
    pub = ctx.state["pubmed"]
    cit = ctx.state.get("citation") or {}
    primary_items = list(ctx.state.get("items") or [])
    citation_items = list(cit.get("items") or [])
    items = merge_literature_items(primary_items + citation_items)
    unique_ids = list(pub.get("unique_ids") or [])
    declared_complete = status == "complete"
    audit = {
        "helper": HELPER_NAME,
        "helper_version": HELPER_VERSION,
        "query_version": ctx.config.query_version,
        "mesh_resolutions": list(ctx.state.get("mesh_resolutions") or ctx.config.mesh_resolutions),
        "plan_notes": list(ctx.state.get("plan_notes") or ctx.config.plan_notes),
        "pubmed": {
            "count": _pubmed_count_total(ctx),
            "retrieved_unique_ids": len(unique_ids),
            "id_occurrences": sum(len(p.get("ids") or []) for p in pub.get("partitions") or []),
            "query_translations": pub.get("query_translations") or [],
            "warnings": pub.get("warnings") or [],
            "errors": pub.get("errors") or [],
            "partitions": pub.get("partitions") or [],
            "limit": PUBMED_ID_CEILING,
            "summary_failures": list(ctx.state.get("summary_failures") or []),
            "pending_metadata": list(ctx.state.get("pending_metadata") or []) or metadata_pending(ctx),
            "omitted_metadata": list(ctx.state.get("omitted_metadata") or []),
            "abstract_unavailable": list(ctx.state.get("abstract_unavailable") or []),
            "truncated_by_max_records": bool(pub.get("truncated_by_max_records")),
            "truncated_by_max_requests": bool(pub.get("truncated_by_max_requests")),
            "coverage_reason": pub.get("coverage_reason"),
            "snapshot": pub.get("snapshot"),
            "range_queue": pub.get("range_queue") or [],
            "root_range": pub.get("root_range"),
            "count_mismatch": bool(pub.get("count_mismatch")),
        },
        "query_qa": {
            "unresolved_mesh": list(ctx.state.get("unresolved_mesh") or []),
        },
        "known_items": ctx.state.get("known_items")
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
            "used": int(ctx.state.get("request_count") or 0),
            "max": ctx.config.max_requests,
            "citation_used": int(ctx.state.get("citation_request_count") or 0),
            "citation_max": ctx.config.citation_budget,
        },
        "limits": {
            "max_records": ctx.config.max_records,
            "max_requests": ctx.config.max_requests,
            "page_size": ctx.config.page_size,
            "pubmed_id_ceiling": PUBMED_ID_CEILING,
            "citation_depth": ctx.config.citation_depth,
            "citation_budget": ctx.config.citation_budget,
            "mindate": ctx.config.mindate,
            "maxdate": ctx.config.maxdate,
        },
        "failures": list(ctx.failed_sources),
        "api_key_present": bool(_api_key()),
        "completion": {
            "retrieval_complete_for_declared_scope": declared_complete,
            "reason": reason,
            "scientific_relevance": "not_assessed",
            "global_recall": "not_claimed",
            "status": status,
        },
    }
    defaults = pubmed.load_evidence_defaults()
    envelope = {
        "schema_version": defaults.get("schema_version") or "1",
        "helper": HELPER_NAME,
        "helper_version": HELPER_VERSION,
        "query": ctx.config.compiled_query,
        "query_version": ctx.config.query_version,
        "items": items,
        "failed_sources": list(ctx.failed_sources),
        "source_logs": ctx.source_logs,
        "successful_sources": sorted(
            {src for it in items for src in (it.get("sources") or [])}
        ),
        "degraded": status != "complete",
        "degraded_reason": "" if status == "complete" else reason,
        "audit": audit,
    }
    return _scrub_secrets(envelope, [_api_key() or ""])


def write_outputs(ctx: RunContext, envelope: Dict[str, Any]) -> None:
    output_dir = ctx.config.output_dir
    os.makedirs(output_dir, exist_ok=True)
    atomic_write_json(literature_path(output_dir), envelope)
    ctx.state["status"] = envelope["audit"]["completion"]["status"]
    ctx.save()


def machine_summary(ctx: RunContext, envelope: Dict[str, Any], status: str, exit_code: int) -> Dict[str, Any]:
    audit = envelope.get("audit") or {}
    known = audit.get("known_items") or {}
    return {
        "status": status,
        "exit_code": exit_code,
        "retrieval_complete_for_declared_scope": audit.get("completion", {}).get(
            "retrieval_complete_for_declared_scope"
        ),
        "scientific_relevance": "not_assessed",
        "global_recall": "not_claimed",
        "paths": {
            "literature": literature_path(ctx.config.output_dir),
            "checkpoint": checkpoint_path(ctx.config.output_dir),
        },
        "counts": {
            "pubmed_count": (audit.get("pubmed") or {}).get("count"),
            "unique_ids": (audit.get("pubmed") or {}).get("retrieved_unique_ids"),
            "items": len(envelope.get("items") or []),
            "known_recovered": len(known.get("recovered_by_primary_search") or []),
            "known_missing": len(known.get("missing") or []),
            "citation_edges": len((audit.get("citations") or {}).get("edges") or []),
            "requests": (audit.get("requests") or {}).get("used"),
        },
    }


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
def run_literature_search(
    config: SearchConfig,
    *,
    transport: Optional[Any] = None,
    checkpoint: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    pubmed.screen_query(config.compiled_query)
    client = _active_transport(transport)
    if checkpoint is None:
        state = new_checkpoint(config)
    else:
        assert_checkpoint_compatible(checkpoint, config)
        state = checkpoint
        state["status"] = "in_progress"
        if state.get("compiled_query"):
            config.compiled_query = state["compiled_query"]
        if state.get("mesh_resolutions"):
            config.mesh_resolutions = list(state["mesh_resolutions"])
    os.makedirs(config.output_dir, exist_ok=True)
    ctx = RunContext(config, client, state)
    ctx.save()

    if (
        config.validate_mesh
        and config.plan
        and not config.plan.get("raw_query")
        and not (checkpoint and checkpoint.get("mesh_resolutions"))
    ):
        counter = {"n": int(ctx.state.get("request_count") or 0), "max": config.max_requests}
        resolutions = resolve_plan_mesh(
            config.plan,
            email=config.email,
            transport=client,
            timeout=config.timeout,
            request_counter=counter,
        )
        ctx.state["request_count"] = counter["n"]
        compiled, unresolved = compile_pubmed_query_with_qa(config.plan, resolutions)
        config.compiled_query = compiled
        config.mesh_resolutions = resolutions
        ctx.state["compiled_query"] = compiled
        ctx.state["mesh_resolutions"] = resolutions
        ctx.state["unresolved_mesh"] = unresolved
        ctx.state["fingerprint"] = plan_fingerprint(config)
        ctx.state["input_fingerprint"] = input_fingerprint(config)
        ctx.save()
        pubmed.screen_query(config.compiled_query)
    elif checkpoint and checkpoint.get("unresolved_mesh") is not None:
        ctx.state["unresolved_mesh"] = list(checkpoint.get("unresolved_mesh") or [])

    if ctx.state.get("phase") in {"pubmed_ids", "start", None}:
        retrieve_pubmed_ids(ctx)
        if not (
            ctx.state["pubmed"].get("failed_page")
            or ctx.state["pubmed"].get("short_page")
            or ctx.state["pubmed"].get("over_ceiling_no_dates")
            or ctx.state["pubmed"].get("single_day_overload")
            or ctx.state["pubmed"].get("count_mismatch")
        ):
            pending_q = [
                q
                for q in ctx.state["pubmed"].get("range_queue") or []
                if q.get("status") in {"pending", "failed_probe", "probing"}
            ]
            if not pending_q:
                ctx.state["phase"] = "pubmed_meta"
        ctx.save()

    if ctx.state.get("phase") == "pubmed_meta":
        fetch_pubmed_metadata(ctx)
        if not (
            metadata_pending(ctx)
            or ctx.state.get("pending_metadata")
            or ctx.state.get("omitted_metadata")
            or ctx.state.get("summary_failures")
        ):
            ctx.state["phase"] = "known_items"
        ctx.save()

    if ctx.state.get("phase") == "known_items":
        account_known_items(ctx)
        _ensure_seed_metadata(ctx)
        ctx.state["phase"] = "citations"
        ctx.save()

    if ctx.state.get("phase") == "citations":
        chase_citations(ctx)
        _update_known_citation_flags(ctx)
        ctx.save()

    if ctx.state.get("known_items") is None:
        account_known_items(ctx)
        _update_known_citation_flags(ctx)

    status, exit_code, reason = retrieval_status(ctx)
    if status == "complete":
        ctx.state["phase"] = "export"
    envelope = build_envelope(ctx, status, reason)
    write_outputs(ctx, envelope)
    summary = machine_summary(ctx, envelope, status, exit_code)
    return {
        "status": status,
        "exit_code": exit_code,
        "reason": reason,
        "envelope": envelope,
        "summary": summary,
        "checkpoint": ctx.state,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bounded auditable PubMed literature retrieval (ResearchFellow)"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--plan", help="JSON search plan path")
    source.add_argument("--query", help="Explicit raw PubMed query (alternative to --plan)")
    parser.add_argument("--email", required=True, help="Email for NCBI E-utilities")
    parser.add_argument("--output", required=True, help="Output directory")
    parser.add_argument("--resume", help="Checkpoint path to resume")
    parser.add_argument("--known-pmids", default="", help="Comma-separated independently known PMIDs")
    parser.add_argument("--seed-pmids", default="", help="Comma-separated citation-chase seed PMIDs")
    parser.add_argument("--mindate", help="Minimum publication date")
    parser.add_argument("--maxdate", help="Maximum publication date")
    parser.add_argument("--max-records", type=int, default=None, help="Declared unique-ID bound")
    parser.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_MAX_REQUESTS,
        help=f"Declared HTTP request bound (default {DEFAULT_MAX_REQUESTS})",
    )
    parser.add_argument("--citation-depth", type=int, default=0, help="Citation walk depth (0 disables)")
    parser.add_argument(
        "--citation-budget",
        type=int,
        default=DEFAULT_CITATION_BUDGET,
        help=f"Max Europe PMC citation/reference requests (default {DEFAULT_CITATION_BUDGET})",
    )
    parser.add_argument(
        "--validate-mesh",
        action="store_true",
        help="Look up MeSH descriptors via NCBI db=mesh before compiling",
    )
    parser.add_argument("--timeout", type=int, default=15, help="Per-request timeout seconds")
    return parser


def build_config_from_args(
    args: argparse.Namespace,
    *,
    transport: Optional[Any] = None,
    skip_mesh: bool = False,
) -> SearchConfig:
    if args.max_records is not None and args.max_records <= 0:
        raise PlanError("max-records must be positive")
    if args.max_requests <= 0:
        raise PlanError("max-requests must be positive")
    if args.citation_depth < 0:
        raise PlanError("citation-depth must be >= 0")
    if args.citation_budget < 0:
        raise PlanError("citation-budget must be >= 0")
    mindate = normalize_bound(args.mindate, end=False) if args.mindate else None
    maxdate = normalize_bound(args.maxdate, end=True) if args.maxdate else None
    if mindate and maxdate and parse_pdat(mindate) > parse_pdat(maxdate, end=True):
        raise PlanError("mindate is after maxdate")
    known = parse_pmid_list(args.known_pmids)
    seeds = parse_pmid_list(args.seed_pmids)
    client = _active_transport(transport)
    plan: Optional[Dict[str, Any]] = None
    notes: List[str] = []
    resolutions: List[Dict[str, Any]] = []
    if args.plan:
        plan = load_plan(args.plan)
        notes = list(plan.get("notes") or [])
        query_version = plan["query_version"]
        if args.validate_mesh and not skip_mesh and not plan.get("raw_query"):
            resolutions = resolve_plan_mesh(
                plan, email=args.email, transport=client, timeout=args.timeout
            )
        compiled, _unresolved = compile_pubmed_query_with_qa(plan, resolutions)
    else:
        if not args.query or not str(args.query).strip():
            raise PlanError("query is empty")
        pubmed.screen_query(args.query)
        compiled = args.query
        query_version = "cli"
        plan = {
            "version": 1,
            "query_version": query_version,
            "raw_query": compiled,
            "concepts": [],
        }
    return SearchConfig(
        email=args.email,
        output_dir=args.output,
        compiled_query=compiled,
        query_version=query_version,
        plan=plan,
        mindate=mindate,
        maxdate=maxdate,
        max_records=args.max_records,
        max_requests=args.max_requests,
        known_pmids=known,
        seed_pmids=seeds,
        citation_depth=args.citation_depth,
        citation_budget=args.citation_budget,
        validate_mesh=bool(args.validate_mesh),
        mesh_resolutions=resolutions,
        timeout=args.timeout,
        plan_notes=notes,
    )


def _print_json(payload: Dict[str, Any], *, stream: Any = None) -> None:
    handle = stream or sys.stdout
    print(json.dumps(_scrub_secrets(payload, [_api_key() or ""]), ensure_ascii=False), file=handle)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code in (0, None):
            return 0
        return 1

    try:
        checkpoint_data = None
        if args.resume:
            checkpoint_data = load_checkpoint(args.resume)
        config = build_config_from_args(args, skip_mesh=True)
        if checkpoint_data is not None:
            assert_checkpoint_compatible(checkpoint_data, config)
            if checkpoint_data.get("compiled_query"):
                config.compiled_query = checkpoint_data["compiled_query"]
            if checkpoint_data.get("mesh_resolutions"):
                config.mesh_resolutions = list(checkpoint_data["mesh_resolutions"])
        result = run_literature_search(config, checkpoint=checkpoint_data)
        _print_json(result["summary"])
        return int(result["exit_code"])
    except pubmed.QueryRejectedError as exc:
        _print_json({"error": "phi_query_rejected", "rule_ids": exc.rule_ids}, stream=sys.stderr)
        return 1
    except PlanError as exc:
        _print_json({"error": "invalid_input", "message": str(exc)}, stream=sys.stderr)
        return 1
    except CheckpointError as exc:
        _print_json({"error": "incompatible_checkpoint", "message": str(exc)}, stream=sys.stderr)
        return 1
    except ProviderError as exc:
        payload = {"error": "provider_failure", "source": exc.source, "kind": exc.kind}
        if exc.status is not None:
            payload["status"] = int(exc.status)
        _print_json(payload, stream=sys.stderr)
        return 3
    except Exception:
        _print_json({"error": "internal_error"}, stream=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main() or 0)
