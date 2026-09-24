#!/usr/bin/env python3
"""Claim → evidence / result-cell binder (FREE integrity guardrail).

Deterministically maps manuscript numeric claims and citations onto
`evidence.json` (literature table) and, when supplied, onto analysis
`--results` cells via `--bindings`. No network lookups. No remote writes.

Anchor grammar (from templates/manuscript-template.md), plus optional claim_id:
    <!-- claim: <kind>:<id> -->                 kind ∈ {table, figure, text}
    <!-- claim: <kind>:<id> #<claim_id> -->     claim_id binds to result cells

`status` is never granted from a table/figure name mention. Citation
`sources[].verified` is identifier identity in the local evidence table, not
scientific support. Numerical consistency requires matching named result_cells
and rendered tokens; it is not a causal or scientific verification.

Canonical `results_sha256` (JSON sha256 of the payload excluding that field;
algorithm `sha256-canonical-json`) is accidental-tamper detection, reported as
integrity_consistent — not an authenticity signature against a malicious rehash.

`provenance.plan_sha256` is the raw plan **file** SHA-256 (`sha256-file`), the
same algorithm A writes and E compares. CLI `--plan` hashes file bytes; it does
not canonicalize JSON. An in-memory plan dict is hashed only when
`plan_hash_alg='sha256-canonical-json'` is explicit (unit fixtures).

Usage:
    python3 claim_map.py --manuscript manuscript.md --evidence evidence.json \
        [--results results.json] [--bindings bindings.json] [--plan plan.json]

Stdout JSON includes claims[], unmapped[], diagnostics, integrity fields.

Exit codes:
    0  report emitted
    1  input error / schema_version mismatch / malformed claim grammar
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any, Dict, List, Optional, Tuple

# evidence-table-template.json declares schema_version as the string "1".
EXPECTED_SCHEMA_VERSION = "1"
BINDINGS_SCHEMA_VERSION = "1"
PLAN_HASH_ALG_FILE = "sha256-file"
PLAN_HASH_ALG_CANONICAL_JSON = "sha256-canonical-json"
RESULTS_HASH_ALG = "sha256-canonical-json"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

ANCHOR_KINDS = ("table", "figure", "text")
NUMERICAL_RENDER_KIND = "numerical_render"

# Valid anchors. Kind is case-insensitive; id is the rest of the token.
# Optional "#claim_id" connects the comment to a bindings[].claim_id. The
# emphasis attributes are deliberately strict so malformed labels fail closed.
CLAIM_RE = re.compile(
    r"<!--\s*claim:\s*(table|figure|text)\s*:\s*(\S+?)"
    r"(?:\s+#([A-Za-z][A-Za-z0-9_.:-]*))?"
    r"(?:\s+emphasis=(headline|supporting|exploratory))?"
    r"(?:\s+prespecified=(yes|no))?\s*-->",
    re.IGNORECASE,
)
# Any claim-shaped comment, used to fail-closed on unknown kinds / missing ids.
CLAIM_COMMENT_RE = re.compile(r"<!--\s*claim:\s*([^>]*?)\s*-->", re.IGNORECASE)

SPIN_FLAG_CODES = (
    "headline_not_prespecified",
    "primary_not_headlined",
    "causal_language",
    "emphasis_unset",
)
EMPHASIS_SECTION_TITLES = frozenset(
    {"abstract", "초록", "conclusion", "conclusions", "결론"}
)
CAUSAL_LANGUAGE_EN_RE = re.compile(
    r"\b(?:reduce|reduced|reduces|prevent|prevented|prevents|"
    r"cause|caused|causes|improve|improved|improves|led\s+to|"
    r"lower|lowers|lowered|effect\s+of|protective)\b",
    re.IGNORECASE,
)
CAUSAL_LANGUAGE_KO_RE = re.compile(
    r"감소시|예방했|예방하였|예방한다|예방\s+효과|예방효과|"
    r"유발했|유발하였|유발한다|유발하는|개선시|효과가\s+있|낮추"
)

PMID_IN_TEXT_RE = re.compile(r"PMID[:\s]*?(\d{6,9})", re.IGNORECASE)
# Shape: 10.<4-9 digits>/<nonempty suffix>. In-text and validator share this.
DOI_BODY = r"10\.\d{4,9}/[^\s\"<>]+"
DOI_IN_TEXT_RE = re.compile(DOI_BODY)
DOI_SHAPE_RE = re.compile(rf"^{DOI_BODY}$", re.IGNORECASE)
PMID_SHAPE_RE = re.compile(r"\d+")

# Unmapped heuristic: effect-estimate abbreviations / full names with a number,
# or a CI span. Connectors: = | : | was | of. CI is not required.
_EFFECT_ABBREV = r"aOR|aHR|aRR|IRR|SMD|RD|RR|OR|HR"
_EFFECT_FULL = (
    r"(?:adjusted\s+)?(?:odds|hazard|risk)\s+ratios?"
    r"|incidence\s+rate\s+ratios?"
    r"|standardized\s+mean\s+differences?"
    r"|risk\s+differences?"
)
_EFFECT_CONN = r"(?:=|:|\bwas\b|\bof\b)?"
# ASCII +/- , Unicode minus; leading decimals; scientific endpoints.
_MINUS = "\u2212"
_EFFECT_NUM = (
    rf"[+\-{_MINUS}]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-{_MINUS}]?\d+)?"
)
EFFECT_RE = re.compile(
    r"(?:"
    r"\b(?:%s)\b\s*%s\s*%s"
    r"|\b(?:%s)\s*%s\s*%s"
    r"|(?:95\s*%%\s*CI|\bCI)\s*%s\s*[\(\[]?\s*%s\s*[-–—,to]+\s*%s"
    r")"
    % (_EFFECT_ABBREV, _EFFECT_CONN, _EFFECT_NUM,
       _EFFECT_FULL, _EFFECT_CONN, _EFFECT_NUM,
       _EFFECT_CONN, _EFFECT_NUM, _EFFECT_NUM),
    re.IGNORECASE,
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# Causal / scientific assertion language. Matching numbers do not verify these.
CAUSAL_ASSERTION_RE = re.compile(
    r"\b(?:"
    r"caus(?:e|es|ed|al)|prevent(?:s|ed|ion)?|"
    r"prov(?:e|es|ed|en)|demonstrat(?:e|es|ed|ing)\s+that|"
    r"therefore|thereby|leads\s+to|responsible\s+for|"
    r"treatment\s+effect|efficacy|"
    r"reduc(?:e|es|ed|ing)\s+(?:mortality|death|deaths)|"
    r"increas(?:e|es|ed|ing)\s+(?:survival|mortality)|"
    r"effective\s+(?:in|at|for)"
    r")\b",
    re.IGNORECASE,
)

DIAGNOSTICS = {
    "unverified_means": (
        "Unverified is the conservative default: no numerical binding to named "
        "result_cells, or citation identity was not found locally. It is not "
        "proof that the sentence is false, fabricated, or scientifically wrong."
    ),
    "numerically_consistent_means": (
        "The claim text contains the bound rendered tokens/units, and those "
        "tokens are a format of the named result_cells values. This is not "
        "scientific, causal, or clinical verification."
    ),
    "citation_identity_ok_means": (
        "PMID/DOI syntax is well-formed and the identifier exists in the local "
        "evidence table. Citation identity is not scientific support."
    ),
    "integrity_consistent_means": (
        "results_sha256 used sha256-canonical-json (payload minus that field). "
        "provenance.plan_sha256 used sha256-file (raw plan bytes) when --plan "
        "or plan_file_sha256 was supplied. Direct hash check only; not an "
        "authenticity signature against a malicious rehash."
    ),
    "scientific_support": "not_assessed",
}


class ClaimMapError(Exception):
    """Fail-closed input / grammar error (CLI exit 1)."""


def _schema_version_ok(raw: Any) -> bool:
    """Template declares schema_version as the JSON string "1", not the integer 1."""
    return raw == EXPECTED_SCHEMA_VERSION


def require_schema_version(evidence: Dict[str, Any]) -> None:
    if not isinstance(evidence, dict):
        raise ClaimMapError("evidence must be a JSON object")
    if "schema_version" not in evidence or not _schema_version_ok(evidence.get("schema_version")):
        raise ClaimMapError("schema_version mismatch")


def canonical_dumps(obj: Any) -> str:
    """Canonical JSON for results_sha256. UTF-8, sorted keys, compact separators.

    Algorithm name: sha256-canonical-json. Shared with analysis results (worker A)
    for the results payload, after dropping `results_sha256`. Not used for
    provenance.plan_sha256. Not an authenticity signature.
    """
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    """Raw file SHA-256 (binary). Same algorithm A writes to provenance.plan_sha256."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _walk_reject_nonfinite(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for key, val in obj.items():
            _walk_reject_nonfinite(val, f"{path}.{key}")
        return
    if isinstance(obj, list):
        for i, val in enumerate(obj):
            _walk_reject_nonfinite(val, f"{path}[{i}]")
        return
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int) and not isinstance(obj, bool):
        return
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise ClaimMapError(f"non-finite number at {path}")


def compute_results_sha256(results: Dict[str, Any]) -> str:
    """sha256-canonical-json of results excluding the `results_sha256` field."""
    if not isinstance(results, dict):
        raise ClaimMapError("results must be a JSON object")
    payload = {k: v for k, v in results.items() if k != "results_sha256"}
    _walk_reject_nonfinite(payload)
    try:
        return sha256_hex(canonical_dumps(payload))
    except (TypeError, ValueError) as exc:
        raise ClaimMapError("results payload is not canonical-json serializable") from exc


def compute_plan_canonical_sha256(plan: Dict[str, Any]) -> str:
    """Explicit sha256-canonical-json for in-memory unit fixtures only.

    This is not the algorithm stored in provenance.plan_sha256 (that is sha256-file).
    """
    if not isinstance(plan, dict):
        raise ClaimMapError("plan must be a JSON object")
    _walk_reject_nonfinite(plan)
    try:
        return sha256_hex(canonical_dumps(plan))
    except (TypeError, ValueError) as exc:
        raise ClaimMapError("plan payload is not canonical-json serializable") from exc


def compute_plan_sha256(
    plan: Optional[Dict[str, Any]] = None,
    *,
    alg: Optional[str] = None,
    file_path: Optional[str] = None,
) -> str:
    """Require an explicit algorithm. provenance.plan_sha256 is sha256-file."""
    if alg is None:
        raise ClaimMapError(
            "compute_plan_sha256 requires alg="
            f"{PLAN_HASH_ALG_FILE!r} or {PLAN_HASH_ALG_CANONICAL_JSON!r}; "
            "refusing to guess"
        )
    if alg == PLAN_HASH_ALG_FILE:
        if not file_path:
            raise ClaimMapError("sha256-file requires file_path")
        return sha256_file(file_path)
    if alg == PLAN_HASH_ALG_CANONICAL_JSON:
        if plan is None:
            raise ClaimMapError("sha256-canonical-json requires a plan object")
        return compute_plan_canonical_sha256(plan)
    raise ClaimMapError("unknown plan hash algorithm")


def _strip_doi_trailing_punct(s: str) -> str:
    """Strip prose punctuation; keep balanced parentheses that belong to the DOI."""
    while s:
        last = s[-1]
        if last in ".,;":
            s = s[:-1]
            continue
        if last == ")" and s.count(")") > s.count("("):
            s = s[:-1]
            continue
        if last == "]" and s.count("]") > s.count("["):
            s = s[:-1]
            continue
        break
    return s


def _normalize_doi(value: str) -> str:
    s = value.strip()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    return _strip_doi_trailing_punct(s)


def _identifier_format_ok(kind: str, ident: str) -> bool:
    """Local PMID/DOI syntax only. Presence here is not scientific validity."""
    if kind == "pmid":
        return bool(PMID_SHAPE_RE.fullmatch(ident))
    if kind == "doi":
        return bool(DOI_SHAPE_RE.fullmatch(ident))
    return False


def parse_identifier(raw: str) -> Optional[Tuple[str, str]]:
    """Return (type, id) for a well-formed PMID or DOI token, else None."""
    s = raw.strip()
    s = re.sub(r"^(PMID|doi)\s*:\s*", "", s, flags=re.IGNORECASE)
    if _identifier_format_ok("pmid", s):
        return ("pmid", s)
    doi = _normalize_doi(s)
    if _identifier_format_ok("doi", doi):
        return ("doi", doi)
    return None


def load_json_object(path: str, what: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as exc:
            raise ClaimMapError(f"{what} is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ClaimMapError(f"{what} must be a JSON object")
    return data


def _is_sha256_hex(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256_HEX_RE.fullmatch(value.strip().lower()))


def _provenance_digest(prov: Dict[str, Any], key: str) -> Optional[str]:
    raw = prov.get(key)
    if not _is_sha256_hex(raw):
        return None
    return str(raw).strip().lower()


def load_evidence(path: str) -> Dict[str, Any]:
    data = load_json_object(path, "evidence")
    require_schema_version(data)
    papers = data.get("papers", [])
    if papers is None:
        papers = []
    if not isinstance(papers, list):
        raise ClaimMapError("evidence.papers must be a list")
    data["papers"] = papers
    return data


def index_evidence(evidence: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """PMID/DOI → paper. Duplicate ids are last-wins; existence is boolean."""
    pmids: Dict[str, Any] = {}
    dois: Dict[str, Any] = {}
    for paper in evidence.get("papers") or []:
        if not isinstance(paper, dict):
            continue
        pmid = str(paper.get("pmid") or "").strip()
        if pmid and _identifier_format_ok("pmid", pmid):
            pmids[pmid] = paper
        doi_raw = str(paper.get("doi") or "").strip()
        if doi_raw:
            doi = _normalize_doi(doi_raw)
            if _identifier_format_ok("doi", doi):
                dois[doi.lower()] = paper
    return {"pmids": pmids, "dois": dois}


def _source_verified(type_: str, ident: str, index: Dict[str, Dict[str, Any]]) -> bool:
    if not _identifier_format_ok(type_, ident):
        return False
    if type_ == "pmid":
        return ident in index["pmids"]
    return ident.lower() in index["dois"]


def _line_bounds(text: str, pos: int) -> Tuple[int, int]:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end < 0:
        end = len(text)
    return start, end


def _previous_nonempty_line(text: str, pos: int) -> Tuple[int, int, str]:
    """Return (start, end, stripped text) of the nearest preceding non-empty line."""
    cursor = pos
    while cursor > 0:
        prev_nl = text.rfind("\n", 0, cursor)
        line_start = prev_nl + 1
        line = text[line_start:cursor]
        stripped = line.strip()
        if stripped:
            return line_start, cursor, stripped
        if prev_nl < 0:
            break
        cursor = prev_nl
    return pos, pos, ""


def _prose_of_line(line: str) -> str:
    """Strip HTML comments from a single line and collapse whitespace."""
    return re.sub(r"\s+", " ", HTML_COMMENT_RE.sub(" ", line)).strip()


def claim_text_at(manuscript: str, match_start: int) -> str:
    """Nearest authored prose bound to a claim comment (same line, else previous)."""
    line_start, line_end = _line_bounds(manuscript, match_start)
    same = _prose_of_line(manuscript[line_start:match_start])
    if same:
        return same
    _, _, prev = _previous_nonempty_line(manuscript, line_start)
    return _prose_of_line(prev)


def covered_span(manuscript: str, match_start: int, match_end: int) -> Tuple[int, int]:
    """Byte span owned by a claim comment: same-line prose or previous non-empty line."""
    line_start, _ = _line_bounds(manuscript, match_start)
    same = _prose_of_line(manuscript[line_start:match_start])
    if same:
        return line_start, match_end
    prev_start, _, prev = _previous_nonempty_line(manuscript, line_start)
    if prev:
        return prev_start, match_end
    return match_start, match_end


def _markdown_headings(manuscript: str) -> List[Tuple[int, int, int, str]]:
    """Return Markdown heading spans as (start, body_start, level, title)."""
    headings: List[Tuple[int, int, int, str]] = []
    lines = manuscript.splitlines(keepends=True)
    offset = 0
    fence: Optional[Tuple[str, int]] = None
    previous_text: Optional[Tuple[int, str]] = None

    for raw_line in lines:
        line_start = offset
        line_end = offset + len(raw_line)
        line = raw_line.rstrip("\r\n")

        if fence is not None:
            marker, minimum = fence
            closing = re.match(rf"^[ ]{{0,3}}{re.escape(marker)}{{{minimum},}}[ \t]*$", line)
            if closing:
                fence = None
            previous_text = None
            offset = line_end
            continue

        opener = re.match(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$", line)
        if opener:
            fence = (opener.group(1)[0], len(opener.group(1)))
            previous_text = None
            offset = line_end
            continue

        atx = re.match(r"^[ ]{0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$", line)
        if atx:
            title = (atx.group(2) or "").strip()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", title).strip()
            headings.append((line_start, line_end, len(atx.group(1)), title.casefold()))
            previous_text = None
            offset = line_end
            continue

        setext = re.match(r"^[ ]{0,3}(=+|-+)[ \t]*$", line)
        if setext and previous_text is not None:
            title_start, title = previous_text
            headings.append((title_start, line_end, 1 if setext.group(1)[0] == "=" else 2,
                             title.casefold()))
            previous_text = None
        elif line.strip():
            previous_text = (line_start, line.strip())
        else:
            previous_text = None
        offset = line_end

    headings.sort(key=lambda item: item[0])
    return headings


def _inside_emphasis_section(manuscript: str, position: int) -> bool:
    """Whether a position belongs to an Abstract/Conclusion Markdown section."""
    headings = _markdown_headings(manuscript)
    for index, (start, body_start, level, title) in enumerate(headings):
        if title not in EMPHASIS_SECTION_TITLES:
            continue
        section_end = len(manuscript)
        for next_heading in headings[index + 1:]:
            if next_heading[0] > start and next_heading[2] <= level:
                section_end = next_heading[0]
                break
        if body_start <= position < section_end:
            return True
    return False


def _parse_primary_anchor(value: Optional[str]) -> Optional[Tuple[str, str]]:
    if value is None:
        return None
    match = re.fullmatch(r"(table|figure|text):(\S+)", value, flags=re.IGNORECASE)
    if not match:
        raise ClaimMapError("--primary-anchor must be <table|figure|text>:<id>")
    return match.group(1).lower(), match.group(2)


def output_present(manuscript: str, kind: str, ident: str) -> bool:
    """True when authored prose names this table/figure (caption, xref, or header).

    Looks for ``Table 2`` / ``Tbl. 2`` or ``Figure 1`` / ``Fig. 1`` (and
    unsuffixed Fig/Tbl) in comment-stripped markdown. Local, no network.
    A hit is NOT numerical verification.
    """
    if kind not in ("table", "figure"):
        return False
    authored = _mask_comments(manuscript)
    ident_esc = re.escape(ident)
    if kind == "table":
        pattern = rf"\b(?:Tables?|Tbl\.?)\s*{ident_esc}\b"
    else:
        pattern = rf"\b(?:Figures?|Fig\.?)\s*{ident_esc}\b"
    return bool(re.search(pattern, authored, flags=re.IGNORECASE))


def extract_sources(kind: str, anchor_id: str, text: str,
                    index: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    sources: List[Dict[str, Any]] = []
    seen = set()

    def add(type_: str, ident: str) -> None:
        ident = ident.strip()
        if not ident or not _identifier_format_ok(type_, ident):
            return
        key = (type_, ident.lower() if type_ == "doi" else ident)
        if key in seen:
            return
        seen.add(key)
        sources.append({
            "type": type_,
            "id": ident,
            "verified": _source_verified(type_, ident, index),
        })

    if kind == "text":
        parsed = parse_identifier(anchor_id)
        if parsed:
            add(parsed[0], parsed[1])
    for pmid in PMID_IN_TEXT_RE.findall(text):
        add("pmid", pmid)
    for match in DOI_IN_TEXT_RE.finditer(text):
        add("doi", _normalize_doi(match.group(0)))
    return sources


def citation_identity_status(kind: str, anchor_id: str, sources: List[Dict[str, Any]]) -> str:
    """ok | missing | mismatch | not_applicable — identity only, not science."""
    if kind == "text" and parse_identifier(anchor_id) is None and not sources:
        return "missing"
    if not sources:
        return "not_applicable"
    flags = [bool(s["verified"]) for s in sources]
    if all(flags):
        return "ok"
    if any(flags):
        return "mismatch"
    return "missing"


def _validate_claim_grammar(manuscript: str) -> None:
    """Fail-closed on claim comments that are not the declared grammar.

    Template placeholders (`<!-- claim: <kind>:<id> -->`) are ignored — they
    document the grammar and are not live anchors.
    """
    for match in CLAIM_COMMENT_RE.finditer(manuscript):
        body = match.group(1).strip()
        if "<" in body:
            continue
        if CLAIM_RE.fullmatch(match.group(0)):
            continue
        raise ClaimMapError(
            f"malformed claim anchor {match.group(0)!r}: "
            "expected <!-- claim: table|figure|text:<id> --> "
            "with optional #<claim_id>, emphasis=<headline|supporting|exploratory>, "
            "and prespecified=<yes|no> attributes"
        )


def parse_claim_matches(manuscript: str) -> List[re.Match[str]]:
    _validate_claim_grammar(manuscript)
    return list(CLAIM_RE.finditer(manuscript))


def load_bindings(raw: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """claim_id → binding object. Duplicate claim_id is fail-closed."""
    if raw.get("schema_version") != BINDINGS_SCHEMA_VERSION:
        raise ClaimMapError(
            "bindings schema_version mismatch: expected "
            f"{BINDINGS_SCHEMA_VERSION!r}, got {raw.get('schema_version')!r}"
        )
    items = raw.get("bindings")
    if not isinstance(items, list):
        raise ClaimMapError("bindings.bindings must be a list")
    out: Dict[str, Dict[str, Any]] = {}
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise ClaimMapError(f"bindings[{i}] must be an object")
        claim_id = item.get("claim_id")
        if not isinstance(claim_id, str) or not claim_id.strip():
            raise ClaimMapError(f"bindings[{i}].claim_id is required")
        claim_id = claim_id.strip()
        if claim_id in out:
            raise ClaimMapError(f"duplicate bindings claim_id {claim_id!r}")
        cells = item.get("cells")
        if not isinstance(cells, list) or not cells:
            raise ClaimMapError(f"bindings[{i}].cells must be a non-empty list")
        for j, cell in enumerate(cells):
            if not isinstance(cell, dict):
                raise ClaimMapError(f"bindings[{i}].cells[{j}] must be an object")
            if not isinstance(cell.get("name"), str) or not cell["name"].strip():
                raise ClaimMapError(f"bindings[{i}].cells[{j}].name is required")
            if not isinstance(cell.get("rendered"), str) or cell["rendered"] == "":
                raise ClaimMapError(
                    f"bindings[{i}].cells[{j}].rendered must be a non-empty string"
                )
            unit = cell.get("unit", "")
            if unit is None:
                cell["unit"] = ""
            elif not isinstance(unit, str):
                raise ClaimMapError(f"bindings[{i}].cells[{j}].unit must be a string")
        kind = item.get("kind", NUMERICAL_RENDER_KIND)
        if not isinstance(kind, str):
            raise ClaimMapError(f"bindings[{i}].kind must be a string")
        item = dict(item)
        item["kind"] = kind
        item["claim_id"] = claim_id
        out[claim_id] = item
    return out


def _results_source(results: Dict[str, Any]) -> Optional[str]:
    prov = results.get("provenance")
    if isinstance(prov, dict) and isinstance(prov.get("source"), str):
        return prov["source"]
    if isinstance(results.get("source"), str):
        return results["source"]
    return None


def inspect_results(results: Dict[str, Any]) -> Dict[str, Any]:
    """Validate result contract. Returns a context dict; does not raise on scientific issues."""
    ctx: Dict[str, Any] = {
        "ok": False,
        "integrity": "ineligible",
        "reason": "",
        "run_id": None,
        "plan_sha256": None,
        "cells": {},
        "computed_sha256": None,
    }
    if not isinstance(results, dict):
        ctx["reason"] = "results must be an object"
        return ctx
    try:
        computed = compute_results_sha256(results)
    except ClaimMapError as exc:
        ctx["reason"] = str(exc)
        ctx["integrity"] = "mismatch"
        return ctx
    ctx["computed_sha256"] = computed
    stored = results.get("results_sha256")
    if not isinstance(stored, str) or not stored:
        ctx["reason"] = "results_sha256 missing"
        ctx["integrity"] = "mismatch"
        return ctx
    if stored != computed:
        ctx["reason"] = "results_sha256 does not match canonical payload hash"
        ctx["integrity"] = "mismatch"
        return ctx
    ctx["integrity"] = "integrity_consistent"

    source = _results_source(results)
    status = results.get("execution_status")
    prov = results.get("provenance") if isinstance(results.get("provenance"), dict) else {}
    run_id = prov.get("run_id")
    plan_sha256 = _provenance_digest(prov, "plan_sha256")
    data_sha256 = _provenance_digest(prov, "data_sha256")
    code_sha256 = _provenance_digest(prov, "code_sha256")
    cells = results.get("result_cells")
    if source != "real":
        ctx["reason"] = "source is not real"
        return ctx
    if status != "complete":
        ctx["reason"] = "execution_status is not complete"
        return ctx
    if not isinstance(run_id, str) or not run_id.strip():
        ctx["reason"] = "provenance.run_id missing"
        return ctx
    if plan_sha256 is None:
        ctx["reason"] = "provenance.plan_sha256 missing"
        return ctx
    if data_sha256 is None:
        ctx["reason"] = "provenance.data_sha256 missing"
        return ctx
    if code_sha256 is None:
        ctx["reason"] = "provenance.code_sha256 missing"
        return ctx
    if not isinstance(cells, dict) or not cells:
        ctx["reason"] = "result_cells missing"
        return ctx
    normalized: Dict[str, Dict[str, Any]] = {}
    for name, cell in cells.items():
        if not isinstance(cell, dict):
            ctx["reason"] = f"result_cells.{name} must be an object"
            return ctx
        value = cell.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            ctx["reason"] = f"result_cells.{name}.value must be a finite number"
            return ctx
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            ctx["reason"] = f"result_cells.{name}.value is non-finite"
            return ctx
        unit = cell.get("unit", "")
        if unit is None:
            unit = ""
        if not isinstance(unit, str):
            ctx["reason"] = f"result_cells.{name}.unit must be a string"
            return ctx
        label = cell.get("label", "")
        if label is None:
            label = ""
        if not isinstance(label, str):
            ctx["reason"] = f"result_cells.{name}.label must be a string"
            return ctx
        normalized[name] = {"value": value, "unit": unit, "label": label}
    ctx["ok"] = True
    ctx["run_id"] = run_id
    ctx["plan_sha256"] = plan_sha256
    ctx["data_sha256"] = data_sha256
    ctx["code_sha256"] = code_sha256
    ctx["cells"] = normalized
    ctx["reason"] = ""
    return ctx


def rendered_matches_value(rendered: str, value: Any) -> bool:
    """True when `rendered` is the value printed at that precision (half-even)."""
    token = rendered.strip().replace(_MINUS, "-").replace(",", "")
    if not token:
        return False
    try:
        shown = Decimal(token)
        actual = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return False
    exponent = shown.as_tuple().exponent
    if isinstance(exponent, int):
        quant = Decimal("1").scaleb(exponent)
        rounded = actual.quantize(quant, rounding=ROUND_HALF_EVEN)
        return rounded == shown
    return actual == shown


def _token_in_text(token: str, text: str) -> bool:
    token = token.strip()
    if not token:
        return False
    escaped = re.escape(token.replace(_MINUS, "-"))
    escaped = escaped.replace(r"\-", r"[-−–]")
    return bool(re.search(rf"(?<![\d.]){escaped}(?![\d.])", text.replace(_MINUS, "-")))


def _unit_in_text(unit: str, text: str) -> bool:
    unit = unit.strip()
    if not unit:
        return True
    if re.search(rf"\b{re.escape(unit)}\b", text, flags=re.IGNORECASE):
        return True
    expansions = {
        "HR": r"\bhazard\s+ratios?\b",
        "OR": r"\bodds\s+ratios?\b",
        "RR": r"\brisk\s+ratios?\b",
        "aHR": r"\badjusted\s+hazard\s+ratios?\b",
        "aOR": r"\badjusted\s+odds\s+ratios?\b",
        "RD": r"\brisk\s+differences?\b",
    }
    pat = expansions.get(unit)
    if pat and re.search(pat, text, flags=re.IGNORECASE):
        return True
    return False


def _strip_tokens(text: str, tokens: List[str]) -> str:
    out = text
    for token in sorted(tokens, key=len, reverse=True):
        t = re.escape(token.strip().replace(_MINUS, "-"))
        t = t.replace(r"\-", r"[-−–]")
        out = re.sub(rf"(?<![\d.]){t}(?![\d.])", " ", out)
    return out


def evaluate_numerical(
    text: str,
    claim_id: Optional[str],
    bindings: Dict[str, Dict[str, Any]],
    results_ctx: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    """Return {status, reason} for the numerical layer."""
    has_effect = bool(EFFECT_RE.search(text))
    if results_ctx is None:
        if has_effect:
            return {
                "status": "unbound",
                "reason": "numeric statement without --results/--bindings; literals are not trusted",
            }
        return {"status": "not_applicable", "reason": ""}
    if not results_ctx.get("ok"):
        if has_effect:
            return {
                "status": "ineligible",
                "reason": results_ctx.get("reason") or "results ineligible",
            }
        return {"status": "not_applicable", "reason": results_ctx.get("reason") or ""}
    if not claim_id or claim_id not in bindings:
        if has_effect:
            return {
                "status": "unbound",
                "reason": "numeric statement is not bound to named result_cells",
            }
        return {"status": "not_applicable", "reason": ""}

    binding = bindings[claim_id]
    if binding.get("kind") != NUMERICAL_RENDER_KIND:
        return {
            "status": "ineligible",
            "reason": "only kind=numerical_render may be numerically consistent",
        }
    if CAUSAL_ASSERTION_RE.search(text):
        return {
            "status": "ineligible",
            "reason": "causal/scientific assertion is not verified by matching numbers",
        }

    run_id = binding.get("run_id")
    plan_sha = binding.get("plan_sha256")
    if run_id != results_ctx["run_id"]:
        return {
            "status": "ineligible",
            "reason": "binding.run_id does not match provenance.run_id",
        }
    if plan_sha != results_ctx["plan_sha256"]:
        return {
            "status": "ineligible",
            "reason": "binding.plan_sha256 does not match provenance.plan_sha256",
        }

    cells_spec = binding["cells"]
    result_cells: Dict[str, Dict[str, Any]] = results_ctx["cells"]
    tokens: List[str] = []
    for spec in cells_spec:
        name = spec["name"]
        rendered = spec["rendered"]
        unit = spec.get("unit") or ""
        if name not in result_cells:
            return {
                "status": "mismatch",
                "reason": f"result_cells has no cell named {name!r}",
            }
        cell = result_cells[name]
        if unit and cell["unit"] and unit != cell["unit"]:
            return {
                "status": "mismatch",
                "reason": f"unit {unit!r} does not match result_cells.{name}.unit",
            }
        check_unit = unit or cell["unit"]
        if not rendered_matches_value(rendered, cell["value"]):
            return {
                "status": "mismatch",
                "reason": f"rendered {rendered!r} is not a format of result_cells.{name}.value",
            }
        if not _token_in_text(rendered, text):
            return {
                "status": "mismatch",
                "reason": f"rendered token {rendered!r} not found in claim text",
            }
        if check_unit and not _unit_in_text(check_unit, text):
            return {
                "status": "mismatch",
                "reason": f"unit {check_unit!r} not found in claim text",
            }
        tokens.append(rendered)

    leftover = _strip_tokens(text, tokens)
    if EFFECT_RE.search(leftover):
        return {
            "status": "mismatch",
            "reason": "claim text has additional unbound numeric effect statements",
        }
    return {"status": "consistent", "reason": ""}


def claim_overall_status(
    kind: str,
    ident: str,
    sources: List[Dict[str, Any]],
    citation: str,
    numerical: Dict[str, str],
    manuscript: str,
) -> str:
    """Conservative claim-level status. Table mention is never verified."""
    if numerical["status"] == "consistent":
        return "numerically_consistent"
    if citation == "mismatch":
        return "mismatch"
    if kind in ("table", "figure"):
        # Naming the output is not numerical verification.
        _ = output_present(manuscript, kind, ident)
        return "unverified"
    if numerical["status"] in ("unbound", "mismatch", "ineligible"):
        return "unverified"
    if citation == "ok":
        return "citation_identity_ok"
    return "unverified"


def parse_claims(
    manuscript: str,
    index: Dict[str, Dict[str, Any]],
    bindings: Optional[Dict[str, Dict[str, Any]]] = None,
    results_ctx: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    bindings = bindings or {}
    claims: List[Dict[str, Any]] = []
    for match in parse_claim_matches(manuscript):
        kind = match.group(1).lower()
        ident = match.group(2)
        claim_id = match.group(3)
        text = claim_text_at(manuscript, match.start())
        sources = extract_sources(kind, ident, text, index)
        citation = citation_identity_status(kind, ident, sources)
        numerical = evaluate_numerical(text, claim_id, bindings, results_ctx)
        claims.append({
            "text": text,
            "anchor": {"kind": kind, "id": ident},
            "claim_id": claim_id,
            "sources": sources,
            "status": claim_overall_status(
                kind, ident, sources, citation, numerical, manuscript
            ),
            "citation_identity": citation,
            "scientific_support": "not_assessed",
            "numerical": numerical,
            "emphasis": match.group(4).lower() if match.group(4) else None,
            "prespecified": match.group(5).lower() if match.group(5) else None,
            "spin_flags": [],
        })
    return claims


def apply_spin_checks(
    claims: List[Dict[str, Any]],
    manuscript: str,
    design: str,
    primary_anchor: Optional[Tuple[str, str]],
) -> Dict[str, int]:
    """Add claim-level K21 flags and return their document-level counts."""
    if design not in ("association", "causal"):
        raise ClaimMapError("--design must be association or causal")

    matches = parse_claim_matches(manuscript)
    in_emphasis_section = [
        _inside_emphasis_section(manuscript, match.start()) for match in matches
    ]
    primary_indices = [
        index for index, claim in enumerate(claims)
        if primary_anchor is not None
        and (claim["anchor"]["kind"], claim["anchor"]["id"]) == primary_anchor
    ]
    primary_headlined = any(
        claims[index]["emphasis"] == "headline" for index in primary_indices
    )

    for index, claim in enumerate(claims):
        in_section = in_emphasis_section[index]
        flags: List[str] = []
        if claim["emphasis"] == "headline" and claim["prespecified"] == "no":
            flags.append("headline_not_prespecified")
        if (
            in_section
            and primary_anchor is not None
            and index in primary_indices
            and not primary_headlined
        ):
            flags.append("primary_not_headlined")
        if design == "association" and _contains_causal_language(claim["text"]):
            flags.append("causal_language")
        if in_section and claim["emphasis"] is None:
            flags.append("emphasis_unset")
        claim["spin_flags"] = flags

    return {
        code: sum(code in claim["spin_flags"] for claim in claims)
        for code in SPIN_FLAG_CODES
    }


def _contains_causal_language(text: str) -> bool:
    """Match the declared causal lexicon without substring or phrase false positives."""
    for match in CAUSAL_LANGUAGE_EN_RE.finditer(text):
        token = match.group(0).casefold()
        tail = text[match.end():]
        if token.startswith("lower") and re.match(
            r"\s+(?:bound|limit|quartile|confidence)\b", tail, re.IGNORECASE,
        ):
            continue
        if token.startswith("prevent"):
            if re.match(r"\s+confounding\b", tail, re.IGNORECASE):
                continue
            prefix = text[:match.start()]
            if re.search(r"\bto\s+$", prefix, re.IGNORECASE) and re.match(
                r"\s+bias\b", tail, re.IGNORECASE,
            ):
                continue
        return True

    for match in CAUSAL_LANGUAGE_KO_RE.finditer(text):
        if match.start() == 0:
            return True
        previous = text[match.start() - 1]
        if previous.isspace() or unicodedata.category(previous).startswith("P"):
            return True
    return False


def _mask_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub(lambda m: " " * (m.end() - m.start()), text)


def unmapped_estimates(manuscript: str, claim_matches: List[re.Match[str]]) -> List[Dict[str, str]]:
    """Effect-estimate spans (RR/OR/HR/CI numbers) not owned by a claim comment."""
    spans = [covered_span(manuscript, m.start(), m.end()) for m in claim_matches]
    masked = _mask_comments(manuscript)
    seen_lines = set()
    out: List[Dict[str, str]] = []
    for match in EFFECT_RE.finditer(masked):
        start, end = match.start(), match.end()
        if any(s <= start < e or s < end <= e for s, e in spans):
            continue
        line_start, line_end = _line_bounds(manuscript, start)
        if line_start in seen_lines:
            continue
        seen_lines.add(line_start)
        line = _prose_of_line(manuscript[line_start:line_end])
        if not line:
            continue
        out.append({
            "text": line,
            "reason": "literal numeric statement is not bound to named result_cells",
        })
    return out


def map_claims(
    manuscript: str,
    evidence: Dict[str, Any],
    results: Optional[Dict[str, Any]] = None,
    bindings: Optional[Dict[str, Any]] = None,
    plan: Optional[Dict[str, Any]] = None,
    plan_file_sha256: Optional[str] = None,
    plan_hash_alg: Optional[str] = None,
    design: str = "association",
    primary_anchor: Optional[str] = None,
) -> Dict[str, Any]:
    if design not in ("association", "causal"):
        raise ClaimMapError("--design must be association or causal")
    primary_anchor_key = _parse_primary_anchor(primary_anchor)
    require_schema_version(evidence)
    index = index_evidence(evidence)
    bindings_index: Dict[str, Dict[str, Any]] = {}
    if bindings is not None:
        bindings_index = load_bindings(bindings)
    results_ctx: Optional[Dict[str, Any]] = None
    results_integrity = "not_checked"
    plan_integrity = "not_checked"
    if results is not None:
        results_ctx = inspect_results(results)
        results_integrity = results_ctx["integrity"]

    if plan is not None and plan_file_sha256 is not None:
        raise ClaimMapError("pass plan_file_sha256 or an in-memory plan, not both")
    if plan is not None:
        if plan_hash_alg is None:
            raise ClaimMapError(
                "in-memory plan requires plan_hash_alg="
                f"{PLAN_HASH_ALG_CANONICAL_JSON!r}; provenance.plan_sha256 is {PLAN_HASH_ALG_FILE}"
            )
        if plan_hash_alg != PLAN_HASH_ALG_CANONICAL_JSON:
            raise ClaimMapError("in-memory plan hash algorithm is not sha256-canonical-json")
        plan_hash = compute_plan_canonical_sha256(plan)
    elif plan_file_sha256 is not None:
        if plan_hash_alg is None:
            plan_hash_alg = PLAN_HASH_ALG_FILE
        if plan_hash_alg != PLAN_HASH_ALG_FILE:
            raise ClaimMapError("plan_file_sha256 requires plan_hash_alg=sha256-file")
        if not _is_sha256_hex(plan_file_sha256):
            raise ClaimMapError("plan_file_sha256 is not a sha256 hex digest")
        plan_hash = plan_file_sha256.strip().lower()
    else:
        plan_hash = None
        plan_hash_alg = None

    if plan_hash is not None:
        if results_ctx and results_ctx.get("plan_sha256"):
            plan_integrity = (
                "integrity_consistent"
                if plan_hash == results_ctx["plan_sha256"]
                else "mismatch"
            )
        else:
            plan_integrity = "not_checked"
        if plan_integrity == "mismatch" and results_ctx is not None:
            results_ctx = dict(results_ctx)
            results_ctx["ok"] = False
            results_ctx["reason"] = "local plan hash does not match provenance.plan_sha256"

    if bindings is not None and results is None:
        raise ClaimMapError("--bindings requires --results")

    claims = parse_claims(manuscript, index, bindings_index, results_ctx)
    spin_summary = apply_spin_checks(claims, manuscript, design, primary_anchor_key)
    document_flags: List[str] = []
    if primary_anchor_key is not None and not any(
        (claim["anchor"]["kind"], claim["anchor"]["id"]) == primary_anchor_key
        for claim in claims
    ):
        document_flags.append("primary_anchor_missing")
        spin_summary["primary_anchor_missing"] = 1
    claim_matches = parse_claim_matches(manuscript)
    report = {
        "claims": claims,
        "unmapped": unmapped_estimates(manuscript, claim_matches),
        "diagnostics": dict(DIAGNOSTICS),
        "results_integrity": results_integrity,
        "plan_integrity": plan_integrity,
        "bindings_applied": bool(bindings_index),
        "hash_algorithms": {
            "results_sha256": RESULTS_HASH_ALG,
            "plan_sha256": PLAN_HASH_ALG_FILE,
            "plan_check": plan_hash_alg or "not_checked",
        },
        "spin_summary": spin_summary,
    }
    if document_flags:
        report["document_flags"] = document_flags
    return report


def claim_status(kind: str, anchor_id: str, sources: List[Dict[str, Any]],
                 manuscript: str = "") -> str:
    """Backward-compatible helper. Table/figure mention is never verified.

    verified was previously granted when a table/figure id was named in prose.
    That is unsafe: keep this function for callers, but only citation identity
    of a text anchor with all-local sources can return citation_identity_ok.
    """
    citation = citation_identity_status(kind, anchor_id, sources)
    numerical = {"status": "not_applicable", "reason": ""}
    text = ""
    return claim_overall_status(kind, anchor_id, sources, citation, numerical, manuscript)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bind manuscript claims to evidence.json and optional result_cells"
    )
    parser.add_argument("--manuscript", required=True, help="Path to manuscript markdown")
    parser.add_argument("--evidence", required=True, help="Path to evidence-table JSON")
    parser.add_argument("--results", help="Path to analysis results JSON (result contract)")
    parser.add_argument("--bindings", help="Path to claim_id → result_cells bindings JSON")
    parser.add_argument(
        "--plan",
        help=(
            "Optional local plan file; raw sha256-file compared to provenance.plan_sha256"
        ),
    )
    parser.add_argument(
        "--design",
        choices=("association", "causal"),
        default="association",
        help="Study design used for the causal-language spin check",
    )
    parser.add_argument(
        "--primary-anchor",
        help="Primary claim anchor, e.g. table:2",
    )
    args = parser.parse_args()

    if not os.path.exists(args.manuscript):
        print("ERROR: manuscript not found", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(args.evidence):
        print("ERROR: evidence not found", file=sys.stderr)
        sys.exit(1)
    if args.bindings and not args.results:
        print("ERROR: --bindings requires --results", file=sys.stderr)
        sys.exit(1)
    for label, path in (
        ("results", args.results),
        ("bindings", args.bindings),
        ("plan", args.plan),
    ):
        if path and not os.path.exists(path):
            print(f"ERROR: {label} not found", file=sys.stderr)
            sys.exit(1)

    try:
        evidence = load_evidence(args.evidence)
        with open(args.manuscript, encoding="utf-8") as f:
            manuscript = f.read()
        results = load_json_object(args.results, "results") if args.results else None
        bindings = load_json_object(args.bindings, "bindings") if args.bindings else None
        plan_file_sha256 = sha256_file(args.plan) if args.plan else None
        report = map_claims(
            manuscript,
            evidence,
            results,
            bindings,
            plan_file_sha256=plan_file_sha256,
            plan_hash_alg=PLAN_HASH_ALG_FILE if plan_file_sha256 else None,
            design=args.design,
            primary_anchor=args.primary_anchor,
        )
    except OSError:
        print("ERROR: input could not be read", file=sys.stderr)
        sys.exit(1)
    except ClaimMapError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
