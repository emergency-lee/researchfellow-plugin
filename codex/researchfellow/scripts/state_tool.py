#!/usr/bin/env python3
"""Read-only state-machine judge for the ResearchFellow skill (state.json v1-v3).

This tool NEVER writes state. All mutation is the host LLM's job; the script only
inspects the resolved v3 `research/.system/state.json` or legacy `state.json`, judges deterministic invariants, and reports the
verdict via exit codes + JSON on stdout. Audit-replay verification is out of scope
for P0 (see p0-implementation-design_2026-07-04.md §4).

Subcommands:
    state_tool.py validate   --project-dir research/            # exit 0/1
    state_tool.py can-enter  --project-dir research/ --step N   # exit 0/2
    state_tool.py gate-check --project-dir research/ --for real-analysis  # exit 0/2
    state_tool.py cascade    --project-dir research/ --changed <artifact>  # exit 0

Handles v2/v3 state.json (semantic gate ids) and legacy v1
state.json (no schema_version + numeric gate keys) via the mapping constants below.

IMPORTANT: The DAG table, invalidation adjacency list, gate-anchor map and v1->v2
gate mapping below MUST stay identical to the tables in
`references/state-machine.md`. Any edit here requires the same edit there
(cross-checked in review).

Usage examples:
    python3 state_tool.py validate --project-dir research/
    python3 state_tool.py can-enter --project-dir research/ --step 10
    python3 state_tool.py gate-check --project-dir research/ --for real-analysis
    python3 state_tool.py cascade --project-dir research/ --changed protocol
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from rf_paths import ARTIFACT_DIRS, STEP_DIRS, resolve_state_path, resolve_system_dir, resolve_system_file


# ---------------------------------------------------------------------------
# Module constants — MUST mirror references/state-machine.md
# ---------------------------------------------------------------------------

# Human-readable step names (state.json steps.*.name).
STEP_NAMES: Dict[int, str] = {
    1: "PICO Structuring",
    2: "Literature Scoping",
    3: "Evidence Table",
    4: "Variable Definition",
    5: "Protocol",
    6: "SAP",
    7: "Table/Figure Shells",
    8: "Synthetic Dry-Run",
    9: "Data Prep & QC",
    10: "Real Analysis",
    11: "Manuscript",
    12: "Submission Package",
    13: "Revision Loop",
}

# User-facing Korean action labels.  This is the single source used by the
# resume view and progress renderer. The host assembling a Desk payload must
# take next_action.label from this constant; desk_server only renders that
# payload. It must mirror the table in references/entry-points.md (enforced by
# tests/test_drift.py).
STEP_LABELS_KO: Dict[int, str] = {
    1: "PICO 확정",
    2: "문헌 검색",
    3: "근거표 작성",
    4: "변수 정의",
    5: "프로토콜 작성",
    6: "SAP 작성",
    7: "표·그림 틀 만들기",
    8: "합성 드라이런",
    9: "데이터 QC",
    10: "실 분석 실행",
    11: "원고 작성",
    12: "제출 패키지 정리",
    13: "리뷰 대응 (round N)",
}

# Which step produces which artifact (state.json artifacts registry keys).
# Must match state-machine.md "산출" column.
ARTIFACT_PRODUCED_BY: Dict[str, int] = {
    "idea": 1,
    "literature": 2,
    "evidence_table": 3,
    "variables": 4,
    "protocol": 5,
    "sap": 6,
    "knowledge_assessment": 6,
    "shells": 7,
    "synthetic_results": 8,
    "extraction_plan": 9,
    "qc_report": 9,
    "analysis_plan": 10,
    "real_results": 10,
    "manuscript": 11,
    "checklist": 11,
    "submission_package": 12,
    "revision": 13,
}

# Artifact DAG — state-machine.md §2 table. `req` = hard requirement (absent/draft/
# invalidated blocks entry, deterministic). `rec` = recommended (warn, LLM may
# proceed after user confirmation). hard_gates block deterministically; soft_gates
# are LLM-conversational (surfaced as warnings here).
DAG: Dict[int, Dict[str, List[str]]] = {
    1:  {"req": [], "rec": [], "hard_gates": [], "soft_gates": [], "produces": ["idea"]},
    2:  {"req": ["idea"], "rec": [], "hard_gates": [], "soft_gates": ["gate.go-no-go"], "produces": ["literature"]},
    3:  {"req": ["idea"], "rec": ["literature"], "hard_gates": [], "soft_gates": [], "produces": ["evidence_table"]},
    4:  {"req": ["idea"], "rec": ["evidence_table"], "hard_gates": [], "soft_gates": ["gate.novelty"], "produces": ["variables"]},
    5:  {"req": ["idea", "variables"], "rec": ["evidence_table"], "hard_gates": [], "soft_gates": ["gate.endpoint"], "produces": ["protocol"]},
    6:  {"req": ["protocol", "variables"], "rec": [], "hard_gates": [], "soft_gates": [], "produces": ["sap", "knowledge_assessment"]},
    7:  {"req": ["sap"], "rec": [], "hard_gates": [], "soft_gates": [], "produces": ["shells"]},
    8:  {"req": ["sap", "variables"], "rec": ["shells"], "hard_gates": [], "soft_gates": [], "produces": ["synthetic_results"]},
    9:  {"req": ["protocol", "variables"], "rec": [], "hard_gates": ["gate.feasibility", "gate.protocol"], "soft_gates": [], "produces": ["extraction_plan", "qc_report"]},
    10: {"req": ["sap", "qc_report"], "rec": ["knowledge_assessment"], "hard_gates": ["gate.qc", "gate.feasibility", "gate.protocol"], "soft_gates": [], "produces": ["analysis_plan", "real_results"]},
    11: {"req": ["real_results", "protocol", "sap"], "rec": ["evidence_table", "analysis_plan"], "hard_gates": [], "soft_gates": ["gate.results"], "produces": ["manuscript", "checklist"]},
    12: {"req": ["manuscript", "checklist"], "rec": [], "hard_gates": [], "soft_gates": ["gate.manuscript"], "produces": ["submission_package"]},
    13: {"req": ["manuscript"], "rec": [], "hard_gates": [], "soft_gates": [], "produces": ["revision"]},
}

# Static invalidation adjacency — state-machine.md §2 (identical here and there).
# Maps a changed artifact to the downstream artifacts that must be invalidated.
# Only these nine artifacts act as cascade sources; others are leaves or feed
# only [rec] edges (handled by LLM conversation, not deterministic cascade).
# knowledge_assessment / analysis_plan are scientific or executable-spec sources:
# they invalidate analysis and scientific downstream, not table cosmetics.
INVALIDATION_ADJACENCY: Dict[str, List[str]] = {
    "idea": ["literature", "evidence_table", "variables", "protocol", "sap",
             "knowledge_assessment", "shells", "synthetic_results", "extraction_plan",
             "qc_report", "analysis_plan", "real_results", "manuscript", "checklist",
             "submission_package", "revision"],
    "variables": ["protocol", "sap", "knowledge_assessment", "shells",
                  "synthetic_results", "extraction_plan", "qc_report", "analysis_plan",
                  "real_results", "manuscript", "checklist", "submission_package",
                  "revision"],
    "protocol": ["sap", "knowledge_assessment", "shells", "synthetic_results",
                 "extraction_plan", "qc_report", "analysis_plan", "real_results",
                 "manuscript", "checklist", "submission_package", "revision"],
    "sap": ["knowledge_assessment", "shells", "synthetic_results", "analysis_plan",
            "real_results", "manuscript", "checklist", "submission_package", "revision"],
    "knowledge_assessment": ["analysis_plan", "real_results", "manuscript", "checklist",
                             "submission_package", "revision"],
    "analysis_plan": ["real_results", "manuscript", "checklist", "submission_package",
                      "revision"],
    "qc_report": ["real_results", "manuscript", "checklist", "submission_package", "revision"],
    "real_results": ["manuscript", "checklist", "submission_package", "revision"],
    "manuscript": ["checklist", "submission_package", "revision"],
}

# Gate metadata — state-machine.md gate table.
GATE_TYPE: Dict[str, str] = {
    "gate.go-no-go": "soft",
    "gate.novelty": "soft",
    "gate.endpoint": "soft",
    "gate.feasibility": "hard",
    "gate.protocol": "hard",
    "gate.qc": "hard",
    "gate.results": "soft",
    "gate.manuscript": "soft",
}

# Anchor artifact per gate — used by the invalidation cascade on gate reversal
# (state-machine.md §2 trigger ②).
GATE_ANCHOR: Dict[str, str] = {
    "gate.go-no-go": "idea",
    "gate.novelty": "evidence_table",
    "gate.endpoint": "variables",
    "gate.feasibility": "variables",
    "gate.protocol": "protocol",
    "gate.qc": "qc_report",
    "gate.results": "real_results",
    "gate.manuscript": "manuscript",
}

# v1 numeric gate key -> v2 semantic gate id (NFR-5 lazy-upgrade map).
V1_GATE_MAP: Dict[str, str] = {
    "1": "gate.go-no-go",
    "2": "gate.novelty",
    "3": "gate.endpoint",
    "4": "gate.feasibility",
    "5": "gate.protocol",
    "9": "gate.qc",
    "10": "gate.results",
    "11": "gate.manuscript",
}

# The three hard real-data gates (FR-G4). Legacy ids in comment for reference.
REAL_DATA_GATES: List[str] = ["gate.feasibility", "gate.protocol", "gate.qc"]  # v1: 4, 5, 9

# Candidate on-disk filenames per artifact — used for v1 reconstruction and for
# file-backed real-data artifact checks (see FILE_BACKED_REAL_DATA_ARTIFACTS).
# Paths are relative to --project-dir; both legacy and v3 layouts are listed.
ARTIFACT_FILES: Dict[str, List[str]] = {
    "idea": ["idea.json", "pico.json"],
    "literature": ["literature.json", "search-results.json", "literature"],
    "evidence_table": ["evidence-table.json", "evidence_table.json"],
    "variables": ["variables.json", "variable-definitions.json"],
    "protocol": ["protocol.md"],
    "sap": ["sap.md"],
    "knowledge_assessment": [
        os.path.join("06_sap", "knowledge-assessment.md"),
        "knowledge-assessment.md",
    ],
    "shells": ["shells.md", "table-shells.md", "tables"],
    "synthetic_results": [
        os.path.join("analysis", "synthetic", "results.json"),
        os.path.join("08_dry_run", "synthetic_results", "results.json"),
    ],
    "extraction_plan": ["extraction-plan.md", "extraction_plan.md"],
    "qc_report": [
        "qc-report.json",
        os.path.join("09_data_qc", "qc-report.json"),
    ],
    "analysis_plan": [
        os.path.join("10_analysis", "analysis-plan.json"),
        "analysis-plan.json",
        os.path.join("analysis", "analysis-plan.json"),
    ],
    "real_results": [
        os.path.join("analysis", "real", "results.json"),
        os.path.join("10_analysis", "real_results", "results.json"),
    ],
    "manuscript": ["manuscript.md"],
    "checklist": ["checklist.json", "checklist.md"],
    "submission_package": ["submission", "submission-package"],
    "revision": ["revision"],
}

# Real-data analysis outputs: registry "valid" alone is insufficient — the
# produced file must also exist on disk. Other artifacts keep v2 registry-only
# trust (narrow scope to minimise regression).
FILE_BACKED_REAL_DATA_ARTIFACTS = frozenset({"qc_report", "real_results"})
# Plan/assessment files are trusted only when present on disk. They are not
# hard [req] for historical projects; file-backing only applies if registered.
FILE_BACKED_PLAN_ARTIFACTS = frozenset({"analysis_plan", "knowledge_assessment"})

# New-contract results.json markers (shared.md A). Presence of ANY marker
# selects the strict new-contract path and never falls back to legacy.
NEW_CONTRACT_MARKER_KEYS = frozenset({
    "provenance", "analysis_spec", "execution_status", "result_cells", "results_sha256",
})
NEW_CONTRACT_TOP_KEYS = (
    "source", "execution_status", "provenance", "analysis_spec", "result_cells", "results_sha256",
)
NEW_CONTRACT_PROVENANCE_KEYS = ("run_id", "data_sha256", "plan_sha256", "code_sha256")
PRIMARY_CELL_KEYS = ("primary_estimate", "primary_ci_lower", "primary_ci_upper", "n_total")
REQUIRED_EXECUTION_STATUS = "complete"
EXPLICIT_NON_PLAN_ROUTES = frozenset({
    "legacy_count_only", "legacy_unadjusted_individual", "explicit_non_plan_bound",
})
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
HASH_ALG_FILE = "sha256_file"
HASH_ALG_RESULTS = "canonical_json_sha256"
BINDING_LEGACY_COUNT_ONLY = "legacy_count_only"
BINDING_PLAN_BOUND = "plan_bound"
BINDING_EXPLICIT_NON_PLAN = "explicit_non_plan_bound"
BINDING_FAILED = "binding_failed"
VALID_RESULT_BINDINGS = frozenset({
    BINDING_PLAN_BOUND, BINDING_LEGACY_COUNT_ONLY, BINDING_EXPLICIT_NON_PLAN,
})
LEGACY_COUNT_ONLY_WARNING = (
    "real_results follow the labeled legacy count-only path; "
    "they do not claim plan-bound or manuscript-ready analysis"
)
NON_PLAN_BOUND_WARNING = (
    "real_results are an explicit non-plan-bound run (no analysis-plan file); "
    "they do not claim plan-bound analysis"
)


# ---------------------------------------------------------------------------
# Derived helpers
# ---------------------------------------------------------------------------

def _build_dependents() -> Dict[str, set]:
    """Transitive dependents per artifact, derived from DAG req+rec edges.

    Used by the draft-downstream invariant (validate): a valid artifact must not
    structurally depend on a draft one. This is DAG-derived (structural) and is
    intentionally distinct from INVALIDATION_ADJACENCY (the pinned cascade list,
    which e.g. couples manuscript->checklist by co-production).
    """
    direct: Dict[str, set] = {a: set() for a in ARTIFACT_PRODUCED_BY}
    for step, spec in DAG.items():
        inputs = list(spec["req"]) + list(spec["rec"])
        for produced in spec["produces"]:
            for inp in inputs:
                direct[inp].add(produced)

    dependents: Dict[str, set] = {}
    for artifact in ARTIFACT_PRODUCED_BY:
        seen: set = set()
        stack = list(direct.get(artifact, set()))
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(direct.get(node, set()))
        dependents[artifact] = seen
    return dependents


DEPENDENTS = _build_dependents()

COMPLETED_STATUSES = {"completed", "imported"}


# ---------------------------------------------------------------------------
# State loading + schema detection
# ---------------------------------------------------------------------------

def load_state(project_dir: str) -> Optional[dict]:
    """Load state.json from a project dir. Returns None if absent/unreadable."""
    state_path = resolve_state_path(project_dir)
    if not os.path.exists(state_path):
        return None
    try:
        with open(state_path) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def detect_schema(state: dict) -> Tuple[str, dict]:
    """Detect schema flavor: 'v1', 'v2', 'v3', or an invalid state.

    v1  = no schema_version && all gate keys numeric.
    v2/v3 = matching schema_version && all gate keys semantic ('gate.*').
    Anything else (mixed keys, version/key mismatch) = hybrid (a violation).
    """
    gates = state.get("gates", {}) or {}
    keys = list(gates.keys())
    has_version = "schema_version" in state
    version = state.get("schema_version")

    numeric = bool(keys) and all(re.fullmatch(r"\d+", str(k)) for k in keys)
    semantic = all(str(k).startswith("gate.") for k in keys)

    if has_version and version in (2, 3) and semantic:
        return f"v{version}", {}
    if not has_version and numeric:
        return "v1", {}
    if has_version and version not in (2, 3):
        return "unsupported", {"schema_version": version, "supported": [2, 3]}
    return "hybrid", {"has_version": has_version, "numeric": numeric, "semantic": semantic}


def _gate_status(state: dict, schema: str, semantic_id: str) -> str:
    """Return a gate's status, resolving the v1 numeric key when needed."""
    gates = state.get("gates", {}) or {}
    if schema == "v1":
        # Reverse-map semantic id to its v1 numeric key.
        for num, sem in V1_GATE_MAP.items():
            if sem == semantic_id and num in gates:
                return gates[num].get("status", "pending")
        return "pending"
    return gates.get(semantic_id, {}).get("status", "pending")


# ---------------------------------------------------------------------------
# Artifact validity resolution (v2 registry vs v1 reconstruction)
# ---------------------------------------------------------------------------

def _artifact_validity_v2(state: dict, artifact: str) -> str:
    """Return 'valid' | 'draft' | 'invalidated' | 'absent' from the registry.

    Registry-only by design for v2; callers that need file-backed real-data
    checks compose this with `_artifact_file_exists` via `artifact_validity`.
    """
    entry = (state.get("artifacts", {}) or {}).get(artifact)
    if not entry:
        return "absent"
    validity = entry.get("validity", "absent")
    if validity not in ("valid", "draft", "invalidated"):
        return "absent"
    return validity


def _artifact_file_exists(project_dir: str, artifact: str) -> bool:
    for candidate in ARTIFACT_FILES.get(artifact, []):
        if os.path.exists(os.path.join(project_dir, candidate)):
            return True
    return False


def _first_existing_file(project_dir: str, artifact: str) -> Optional[str]:
    for candidate in ARTIFACT_FILES.get(artifact, []):
        path = os.path.join(project_dir, candidate)
        if os.path.isfile(path):
            return path
    return None


def _load_json_object(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def _sha256_file(path: str) -> Optional[str]:
    try:
        hasher = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return None


def _is_within_project(project_dir: str, path: str) -> bool:
    root = os.path.abspath(project_dir)
    full = os.path.abspath(path if os.path.isabs(path) else os.path.join(project_dir, path))
    try:
        return os.path.commonpath([root, full]) == root
    except ValueError:
        return False


def _contains_nonfinite(obj: Any) -> bool:
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return True
    if isinstance(obj, dict):
        return any(_contains_nonfinite(value) for value in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_nonfinite(value) for value in obj)
    return False


def _try_analysis_contract() -> Optional[Any]:
    """Defer to worker A's analysis_contract when present; never fail-open."""
    try:
        import analysis_contract as contract  # type: ignore
    except Exception:
        return None
    return contract


def _canonical_results_sha256(payload: dict) -> Optional[str]:
    """Results integrity hash: canonical JSON excluding results_sha256.

    Plan/data hashes stay raw file bytes (`sha256_file`). Do not reuse this
    algorithm for plan_sha256 — A writes plan hashes from file bytes.
    """
    body = {key: value for key, value in payload.items() if key != "results_sha256"}
    contract = _try_analysis_contract()
    if contract is not None:
        dumps = getattr(contract, "canonical_dumps", None)
        text_hash = getattr(contract, "sha256_text", None)
        if callable(dumps) and callable(text_hash):
            try:
                return text_hash(dumps(body))
            except Exception:
                return None
    try:
        encoded = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def _canonical_json_sha256(value: Any) -> Optional[str]:
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def _external_evidence_path(project_dir: str, declared: Any) -> Optional[str]:
    if not isinstance(declared, str) or not declared.strip():
        return None
    if os.path.isabs(declared):
        return os.path.abspath(declared)
    # Runner project dirs are usually named "research"; the contract defines
    # external paths relative to its parent. Keep direct project dirs useful
    # for older layouts and focused tests.
    root = os.path.dirname(os.path.abspath(project_dir)) if os.path.basename(os.path.normpath(project_dir)).lower() == "research" else os.path.abspath(project_dir)
    return os.path.abspath(os.path.join(root, declared))


def _external_evidence_problem(project_dir: str, payload: dict) -> Optional[dict]:
    """Return a failed/stale report for an external engine envelope, if needed."""
    external = payload.get("external")
    if not isinstance(external, dict):
        return _binding_report("stale", "external_hash_mismatch")

    review = external.get("review")
    if not isinstance(review, dict):
        return _binding_report("stale", "external_hash_mismatch")

    code_files = external.get("code_files")
    if not isinstance(code_files, list) or not code_files:
        return _binding_report("stale", "external_hash_mismatch")
    actual_pairs: List[List[str]] = []
    for entry in code_files:
        if not isinstance(entry, dict):
            return _binding_report("stale", "external_hash_mismatch")
        declared = entry.get("path")
        path = _external_evidence_path(project_dir, declared)
        expected = entry.get("sha256")
        actual = _sha256_file(path) if path else None
        if actual is None or not _is_sha256_hex(expected) or actual.lower() != expected.lower():
            return _binding_report("stale", "external_hash_mismatch")
        actual_pairs.append([declared, actual])
    actual_pairs.sort(key=lambda pair: pair[0])

    review_path = _external_evidence_path(project_dir, review.get("record_path"))
    review_digest = _sha256_file(review_path) if review_path else None
    expected_review_digest = review.get("record_sha256")
    if (
        review_digest is None
        or not _is_sha256_hex(expected_review_digest)
        or review_digest.lower() != expected_review_digest.lower()
    ):
        return _binding_report("stale", "external_hash_mismatch")

    source_results = external.get("source_results")
    if not isinstance(source_results, dict):
        return _binding_report("stale", "external_hash_mismatch")
    source_path = _external_evidence_path(project_dir, source_results.get("path"))
    source_digest = _sha256_file(source_path) if source_path else None
    expected_source_digest = source_results.get("sha256")
    if (
        source_digest is None
        or not _is_sha256_hex(expected_source_digest)
        or source_digest.lower() != expected_source_digest.lower()
    ):
        return _binding_report("stale", "external_hash_mismatch")

    provenance = payload.get("provenance")
    code_digest = _canonical_json_sha256(actual_pairs)
    if (
        code_digest is None
        or not isinstance(provenance, dict)
        or not _is_sha256_hex(provenance.get("code_sha256"))
        or code_digest.lower() != provenance["code_sha256"].lower()
    ):
        return _binding_report("stale", "external_hash_mismatch")

    test = external.get("test")
    if not isinstance(test, dict) or test.get("passed") is not True:
        return _binding_report(BINDING_FAILED, "external_test_failed")
    if review.get("verdict") not in {"pass", "pass_with_notes"}:
        return _binding_report(BINDING_FAILED, "external_review_not_approved")
    return None


def _declared_source_paths(provenance: dict) -> List[str]:
    candidates: List[str] = []
    for key in ("data_path", "source_path"):
        value = provenance.get(key)
        if isinstance(value, str) and value:
            candidates.append(value)
    paths = provenance.get("source_paths")
    if isinstance(paths, list):
        candidates.extend(item for item in paths if isinstance(item, str) and item)
    return candidates


def _resolve_local_source(project_dir: str, declared: str) -> Optional[str]:
    """Resolve a provenance path only when it actually exists inside the project.

    A stores `os.path.basename(data_path)`. A basename that does not exist
    under the project is not_checked — never treated as a verified hash.
    """
    if not declared:
        return None
    names = [declared, os.path.basename(declared)]
    search_dirs = [
        project_dir,
        os.path.join(project_dir, "09_data_qc"),
        os.path.join(project_dir, "10_analysis"),
        os.path.join(project_dir, "10_analysis", "real_results"),
    ]
    tried: List[str] = []
    for name in names:
        if os.path.isabs(name):
            tried.append(name)
            continue
        for folder in search_dirs:
            tried.append(os.path.join(folder, name))
    for full in tried:
        if not _is_within_project(project_dir, full):
            continue
        if os.path.isfile(full):
            return full
    return None


def _local_data_path(project_dir: str, provenance: dict, engine: Any = None) -> Optional[str]:
    if engine == "external":
        declared = provenance.get("data_path")
        if not isinstance(declared, str) or not declared.strip():
            return None
        if os.path.isabs(declared):
            path = os.path.abspath(os.path.normpath(declared))
        else:
            path = os.path.abspath(os.path.normpath(os.path.join(project_dir, declared)))
        return path if os.path.isfile(path) else None

    for declared in _declared_source_paths(provenance):
        resolved = _resolve_local_source(project_dir, declared)
        if resolved is not None:
            return resolved
    return None


def _is_sha256_hex(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_HEX_RE.fullmatch(value))


def _finite_cell(cell: Any) -> bool:
    if not isinstance(cell, dict):
        return False
    value = cell.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _looks_new_contract(payload: dict) -> bool:
    return any(key in payload for key in NEW_CONTRACT_MARKER_KEYS)


def _is_historical_aggregate(payload: dict) -> bool:
    """Pre-contract count-only real output: source=real + 2x2 + aggregate_only."""
    if payload.get("source") != "real":
        return False
    table1 = payload.get("table1")
    fits = payload.get("model_fits")
    if not isinstance(table1, dict) or not isinstance(fits, dict):
        return False
    glm = fits.get("glm_binomial")
    if not isinstance(glm, dict) or glm.get("status") != "aggregate_only":
        return False
    for key in ("exposed", "unexposed"):
        value = table1.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if not math.isfinite(float(value)) or float(value) < 0:
            return False
    return True


def _is_explicit_import_shape(payload: dict) -> bool:
    if payload.get("source") != "real":
        return False
    table1 = payload.get("table1")
    fits = payload.get("model_fits")
    return isinstance(table1, dict) and table1 and isinstance(fits, dict) and fits


def _missing_new_contract_fields(payload: dict) -> List[str]:
    missing: List[str] = []
    for key in NEW_CONTRACT_TOP_KEYS:
        if key not in payload:
            missing.append(key)
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        if "provenance" not in missing:
            missing.append("provenance")
        return missing
    for key in NEW_CONTRACT_PROVENANCE_KEYS:
        if key not in provenance:
            missing.append(f"provenance.{key}")
    spec = payload.get("analysis_spec")
    if not isinstance(spec, dict) or not spec.get("primary_method"):
        missing.append("analysis_spec.primary_method")
    cells = payload.get("result_cells")
    if not isinstance(cells, dict):
        missing.append("result_cells")
    else:
        for key in PRIMARY_CELL_KEYS:
            if key not in cells:
                missing.append(f"result_cells.{key}")
    return missing


def _binding_report(
    status: str,
    reason: Optional[str] = None,
    *,
    data_check: str = "not_checked",
    plan_check: str = "not_checked",
    extra: Optional[dict] = None,
) -> dict:
    report = {
        "status": status,
        "reason": reason,
        "data_check": data_check,
        "plan_check": plan_check,
        "plan_bound": status == BINDING_PLAN_BOUND,
        "manuscript_ready": status == BINDING_PLAN_BOUND and data_check == "checked" and plan_check == "checked",
        "hash_algorithms": {
            "plan": HASH_ALG_FILE,
            "data": HASH_ALG_FILE,
            "results": HASH_ALG_RESULTS,
        },
    }
    if extra:
        report.update(extra)
    return report


def _qc_report_is_strictly_clean(project_dir: str) -> bool:
    """Explicit boolean has_critical:false is the only passing QC value."""
    path = _first_existing_file(project_dir, "qc_report")
    if path is None:
        return False
    payload = _load_json_object(path)
    if payload is None or "has_critical" not in payload:
        return False
    return payload.get("has_critical") is False


def _plan_support_status(project_dir: str) -> Optional[str]:
    path = _first_existing_file(project_dir, "analysis_plan")
    if path is None:
        return None
    payload = _load_json_object(path)
    if payload is None:
        return None
    for key in ("support_status", "executable_support"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value.lower()
    return None


def judge_real_results_report(
    project_dir: str, origin: Optional[str] = None, state: Optional[dict] = None,
) -> dict:
    """Read-only classification of on-disk real_results.

    Any new-contract marker requires the complete contract. Partial payloads
    never downgrade to legacy. Empty / synthetic / rehearsal files are not
    historical aggregate compatibility.
    """
    path = _first_existing_file(project_dir, "real_results")
    if path is None:
        return _binding_report(BINDING_FAILED, "missing_results_file")
    payload = _load_json_object(path)
    if payload is None:
        return _binding_report(BINDING_FAILED, "unreadable_or_malformed_results")

    if state is None:
        state = load_state(project_dir)
    state_data_class = state.get("data_class") if isinstance(state, dict) else None
    if (
        state_data_class is not None
        and "data_class" in payload
        and payload.get("data_class") != state_data_class
    ):
        return _binding_report(BINDING_FAILED, "data_class_mismatch")

    if _looks_new_contract(payload) or payload.get("engine") == "external":
        return _judge_new_contract(project_dir, payload)

    source = payload.get("source")
    if source in {"synthetic", "rehearsal"}:
        return _binding_report(BINDING_FAILED, "source_not_real")
    if not payload:
        return _binding_report(BINDING_FAILED, "empty_results")
    if _is_historical_aggregate(payload):
        return _binding_report(
            BINDING_LEGACY_COUNT_ONLY, None, extra={"legacy_shape": "historical_aggregate"},
        )
    if origin in {"imported", "reverse_filled"} and _is_explicit_import_shape(payload):
        return _binding_report(
            BINDING_LEGACY_COUNT_ONLY, None, extra={"legacy_shape": "imported_unverified"},
        )
    return _binding_report(BINDING_FAILED, "empty_or_unknown_shape")


def _judge_new_contract(project_dir: str, payload: dict) -> dict:
    missing = _missing_new_contract_fields(payload)
    if missing:
        return _binding_report(
            BINDING_FAILED, "incomplete_new_contract", extra={"missing_fields": missing},
        )
    if payload.get("source") != "real":
        return _binding_report(BINDING_FAILED, "source_not_real")

    status = payload.get("execution_status")
    if not isinstance(status, str):
        return _binding_report(BINDING_FAILED, "missing_execution_status")
    if status != REQUIRED_EXECUTION_STATUS:
        reason = "failed_execution_status" if status in {"failed", "error", "unavailable", "unsupported"} else "execution_status_not_complete"
        return _binding_report(BINDING_FAILED, reason)

    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        return _binding_report(BINDING_FAILED, "malformed_provenance")
    if not isinstance(payload.get("analysis_spec"), dict):
        return _binding_report(BINDING_FAILED, "incomplete_new_contract")

    if _contains_nonfinite(payload):
        return _binding_report(BINDING_FAILED, "nonfinite_values")
    cells = payload.get("result_cells")
    if not isinstance(cells, dict) or any(not _finite_cell(cells.get(key)) for key in PRIMARY_CELL_KEYS):
        return _binding_report(BINDING_FAILED, "nonfinite_primary_cells")

    run_id = provenance.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        return _binding_report(BINDING_FAILED, "missing_run_id")
    for key in ("data_sha256", "plan_sha256", "code_sha256"):
        if not _is_sha256_hex(provenance.get(key)):
            return _binding_report(BINDING_FAILED, f"malformed_{key}")
    if not _is_sha256_hex(payload.get("results_sha256")):
        return _binding_report(BINDING_FAILED, "malformed_results_sha256")

    computed = _canonical_results_sha256(payload)
    if computed is None:
        return _binding_report(BINDING_FAILED, "malformed_results")
    if computed.lower() != str(payload["results_sha256"]).lower():
        return _binding_report(BINDING_FAILED, "tampered_results")

    if payload.get("engine") == "external":
        external_problem = _external_evidence_problem(project_dir, payload)
        if external_problem is not None:
            return external_problem

    plan_check = "not_checked"
    declared_plan = provenance.get("plan_path")
    plan_path = None
    if isinstance(declared_plan, str) and declared_plan:
        plan_path = _resolve_local_source(project_dir, declared_plan)
    if plan_path is None:
        plan_path = _first_existing_file(project_dir, "analysis_plan")

    route = provenance.get("route")
    spec = payload.get("analysis_spec") if isinstance(payload.get("analysis_spec"), dict) else {}
    if not isinstance(route, str) or not route:
        route = spec.get("route") if isinstance(spec, dict) else None
    explicit_non_plan = isinstance(route, str) and route in EXPLICIT_NON_PLAN_ROUTES

    if plan_path is not None:
        digest = _sha256_file(plan_path)
        if digest is None or digest.lower() != str(provenance["plan_sha256"]).lower():
            return _binding_report(BINDING_FAILED, "stale_plan_hash", plan_check="checked")
        plan_check = "checked"
        if _plan_support_status(project_dir) == "unsupported":
            return _binding_report(BINDING_FAILED, "unsupported_plan", plan_check=plan_check)
    elif explicit_non_plan:
        plan_check = "explicit_non_plan_bound"
    else:
        return _binding_report(BINDING_FAILED, "missing_analysis_plan")

    data_path = _local_data_path(project_dir, provenance, engine=payload.get("engine"))
    if data_path is None:
        return _binding_report(
            BINDING_FAILED, "data_not_checked",
            data_check="not_checked", plan_check=plan_check,
        )
    data_digest = _sha256_file(data_path)
    if data_digest is None or data_digest.lower() != str(provenance["data_sha256"]).lower():
        return _binding_report(
            BINDING_FAILED, "stale_data_hash",
            data_check="checked", plan_check=plan_check,
        )

    if plan_check == "explicit_non_plan_bound":
        return _binding_report(
            BINDING_EXPLICIT_NON_PLAN, None,
            data_check="checked", plan_check=plan_check,
        )
    return _binding_report(
        BINDING_PLAN_BOUND, None,
        data_check="checked", plan_check=plan_check,
    )


def judge_real_results_binding(project_dir: str, origin: Optional[str] = None) -> Tuple[str, Optional[str]]:
    report = judge_real_results_report(project_dir, origin=origin)
    return report["status"], report.get("reason")


def _artifact_validity_v1(state: dict, project_dir: str, artifact: str) -> str:
    """Reconstruct validity for a v1 project (no registry).

    Rule (state-machine.md §v1): producing step is completed AND a produced
    artifact file exists on disk => 'valid'; otherwise 'absent'. v1 has no notion
    of 'draft'.
    """
    step = ARTIFACT_PRODUCED_BY.get(artifact)
    if step is None:
        return "absent"
    status = (state.get("steps", {}) or {}).get(str(step), {}).get("status", "pending")
    if status in COMPLETED_STATUSES and _artifact_file_exists(project_dir, artifact):
        return "valid"
    return "absent"


def artifact_validity(state: dict, project_dir: str, schema: str, artifact: str) -> str:
    if schema == "v1":
        validity = _artifact_validity_v1(state, project_dir, artifact)
    else:
        validity = _artifact_validity_v2(state, artifact)
        if validity == "valid" and (
            artifact in FILE_BACKED_REAL_DATA_ARTIFACTS or artifact in FILE_BACKED_PLAN_ARTIFACTS
        ):
            if not _artifact_file_exists(project_dir, artifact):
                validity = "absent"
    if validity == "valid" and artifact == "real_results":
        origin = None
        if schema != "v1":
            entry = (state.get("artifacts") or {}).get("real_results")
            if isinstance(entry, dict):
                origin = entry.get("origin")
        report = judge_real_results_report(
            project_dir,
            origin=origin if isinstance(origin, str) else None,
            state=state,
        )
        if report["status"] not in VALID_RESULT_BINDINGS:
            return "invalidated"
    return validity


def _data_provenance_is_complete(state: dict) -> bool:
    provenance = state.get("data_provenance")
    return (
        isinstance(provenance, dict)
        and isinstance(provenance.get("source_description"), str)
        and bool(provenance["source_description"].strip())
        and isinstance(provenance.get("attested_at"), str)
        and bool(provenance["attested_at"].strip())
    )


def _gate_data_class_problems(state: dict, schema: str, gates: List[str]) -> List[dict]:
    """Explain why an approved hard gate cannot be trusted for this data class."""
    data_class = state.get("data_class")
    if data_class is None:
        return []
    problems: List[dict] = []
    gate_registry = state.get("gates", {}) or {}
    provenance_required = data_class in {"real", "supplied_synthetic"}
    provenance_complete = _data_provenance_is_complete(state)
    for gate in gates:
        # _gate_status handles the legacy numeric ids; inspect the underlying
        # record separately to retain its data_class field.
        key = next((num for num, semantic in V1_GATE_MAP.items() if semantic == gate), None)
        record = gate_registry.get(key, {}) if key is not None and key in gate_registry else gate_registry.get(gate, {})
        if _gate_status(state, schema, gate) != "approved":
            continue
        if not isinstance(record, dict) or record.get("data_class") != data_class:
            problems.append({"gate": gate, "reason": "gate_data_class_mismatch"})
        if provenance_required and not provenance_complete:
            problems.append({"gate": gate, "reason": "provenance_missing"})
    return problems


def _gate_approved_for_data_class(state: dict, schema: str, gate: str, problems: List[dict]) -> bool:
    if _gate_status(state, schema, gate) != "approved":
        return False
    return not any(problem.get("gate") == gate for problem in problems)


# ---------------------------------------------------------------------------
# check_real_data_gates — shared with analysis_runner.py (FR-G4 last line)
# ---------------------------------------------------------------------------

def check_real_data_gates(state: dict, project_dir: str = "") -> Tuple[bool, List[str]]:
    """Return (ok, missing) for the three hard real-data gates.

    Works on both v2 (semantic ids) and v1 (numeric keys 4/5/9). `missing` is a
    list of semantic gate ids not in 'approved' status (or the synthetic marker
    ``state_integrity`` when do_validate finds violations). analysis_runner.py
    imports and calls this so an LLM cannot bypass the gate by editing prose.

    Pure addition on the real-data path: do_validate runs first and fail-closes
    on any state-integrity violation even when all three gates are approved.
    """
    # Fail-closed on state integrity before trusting gate approvals.
    _report, vcode = do_validate(state, project_dir or "")
    if vcode != 0:
        return False, ["state_integrity"]

    schema, _ = detect_schema(state)
    if schema not in ("v1", "v2", "v3"):
        return False, list(REAL_DATA_GATES)
    missing: List[str] = []
    gate_problems = _gate_data_class_problems(state, schema, REAL_DATA_GATES)
    for gate in REAL_DATA_GATES:
        if not _gate_approved_for_data_class(state, schema, gate, gate_problems):
            missing.append(gate)

    # Real-analysis also requires an on-disk QC report when project_dir is known
    # (registry-valid alone is insufficient — see FILE_BACKED_REAL_DATA_ARTIFACTS).
    if project_dir and artifact_validity(state, project_dir, schema, "qc_report") != "valid":
        if "qc_report" not in missing:
            missing.append("qc_report")

    return (len(missing) == 0, missing)


# ---------------------------------------------------------------------------
# Non-blocking validation warnings (0.8.0)
# ---------------------------------------------------------------------------

def _warning(code: str, detail: str, **context: Any) -> dict:
    result = {"code": code, "detail": detail}
    result.update(context)
    return result


def _read_jsonl_records(path: str) -> List[dict]:
    records: List[dict] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    records.append(value)
    except (OSError, UnicodeError):
        return []
    return records


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _record_step(record: dict) -> Optional[int]:
    value = record.get("step")
    if value is None and isinstance(record.get("details"), dict):
        details = record["details"]
        value = details.get("step", details.get("to_step", details.get("produced_by_step")))
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _through_step(value: Any) -> Optional[int]:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"through_step:(1[0-3]|[1-9])", value.strip())
    return int(match.group(1)) if match else None


def _entered_by_import_or_reverse_fill(
    step: int,
    state: dict,
    events: List[Tuple[datetime, int, dict]],
    start_order: Tuple[datetime, int],
) -> bool:
    step_info = (state.get("steps") or {}).get(str(step), {})
    if isinstance(step_info, dict) and step_info.get("status") == "imported":
        return True
    for timestamp, index, record in events:
        if record.get("event") not in {"ARTIFACT_IMPORTED", "ARTIFACT_REVERSE_FILLED"}:
            continue
        if _record_step(record) == step and (timestamp, index) < start_order:
            return True
    return False


def _transition_warnings(state: dict, project_dir: str) -> List[dict]:
    audit_path = resolve_system_file(project_dir, "audit")
    decisions_path = os.path.join(resolve_system_dir(project_dir), "decisions.jsonl")
    audit_records = _read_jsonl_records(audit_path)
    decisions = _read_jsonl_records(decisions_path)

    events: List[Tuple[datetime, int, dict]] = []
    for index, record in enumerate(audit_records):
        timestamp = _parse_timestamp(record.get("timestamp"))
        if timestamp is not None:
            events.append((timestamp, index, record))

    decision_records: List[Tuple[datetime, int, dict]] = []
    for index, record in enumerate(decisions):
        if record.get("field") != "continuous_run":
            continue
        timestamp = _parse_timestamp(record.get("at"))
        if timestamp is not None:
            decision_records.append((timestamp, index, record))

    completed = [
        (timestamp, index, record)
        for timestamp, index, record in events
        if record.get("event") == "STEP_COMPLETED" and _record_step(record) is not None
    ]
    starts = [
        (timestamp, index, record)
        for timestamp, index, record in events
        if record.get("event") == "STEP_STARTED" and _record_step(record) is not None
    ]
    first_start = min(((timestamp, index) for timestamp, index, _record in starts), default=None)
    confirmations = [
        (timestamp, index, record)
        for timestamp, index, record in events
        if record.get("event") == "STEP_TRANSITION_CONFIRMED"
    ]

    warnings: List[dict] = []
    for started_at, start_index, start_record in starts:
        to_step = _record_step(start_record)
        start_order = (started_at, start_index)
        if (
            to_step is None
            or to_step <= 1
            or start_order == first_start
            or _entered_by_import_or_reverse_fill(to_step, state, events, start_order)
        ):
            continue
        earlier = [
            item for item in completed
            if _record_step(item[2]) is not None
            and _record_step(item[2]) < to_step
            and (item[0], item[1]) < start_order
        ]
        if not earlier:
            continue
        latest_completion = max(earlier, key=lambda item: (item[0], item[1]))
        completion_order = (latest_completion[0], latest_completion[1])
        confirmed = any(
            isinstance(record.get("details"), dict)
            and record["details"].get("to_step") == to_step
            and completion_order < (timestamp, index) < start_order
            for timestamp, index, record in confirmations
        )

        earlier_decisions = [item for item in decision_records if item[0] < started_at]
        latest_decision = max(earlier_decisions, key=lambda item: (item[0], item[1])) if earlier_decisions else None
        through = _through_step(latest_decision[2].get("chosen")) if latest_decision else None
        if confirmed or (through is not None and through >= to_step):
            continue

        from_step = _record_step(latest_completion[2])
        warnings.append(_warning(
            "transition_unconfirmed",
            "step transition has no confirmation or covering continuous-run decision",
            from_step=from_step,
            to_step=to_step,
            started_at=start_record.get("timestamp"),
        ))
    return warnings


_DIRECTORY_ARTIFACTS = frozenset({
    "literature", "shells", "synthetic_results", "real_results", "submission_package", "revision",
})


def _directory_has_entry(path: str) -> bool:
    try:
        with os.scandir(path) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def _artifact_output_exists(state: dict, project_dir: str, artifact: str) -> bool:
    registry = state.get("artifacts", {}) or {}
    entry = registry.get(artifact)
    if isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"]:
        registered = entry["path"] if os.path.isabs(entry["path"]) else os.path.join(project_dir, entry["path"])
        if os.path.isfile(registered) or (os.path.isdir(registered) and _directory_has_entry(registered)):
            return True

    candidates = [os.path.join(project_dir, value) for value in ARTIFACT_FILES.get(artifact, [])]
    canonical_dir = ARTIFACT_DIRS.get(artifact)
    if canonical_dir:
        for value in ARTIFACT_FILES.get(artifact, []):
            basename = os.path.basename(value.rstrip(os.sep))
            if "." in basename:
                candidates.append(os.path.join(project_dir, canonical_dir, basename))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return True
        if os.path.isdir(candidate) and _directory_has_entry(candidate):
            return True

    if artifact in _DIRECTORY_ARTIFACTS and canonical_dir:
        directory = os.path.join(project_dir, canonical_dir)
        if artifact != "revision" and os.path.isdir(directory):
            return True
        if artifact == "revision" and _directory_has_entry(directory):
            return True
    return False


def _validate_warnings(state: dict, project_dir: str) -> List[dict]:
    warnings = _transition_warnings(state, project_dir)
    steps = state.get("steps", {}) or {}
    rehearsal = state.get("rehearsal", {}) or {}

    if state.get("data_class") is not None:
        provenance = state.get("data_provenance")
        if (
            not isinstance(provenance, dict)
            or provenance.get("attested_by") != "user"
            or not isinstance(provenance.get("attested_at"), str)
            or not provenance.get("attested_at", "").strip()
        ):
            warnings.append(_warning(
                "data_class_unattested",
                "non-null data_class lacks user-attested provenance",
            ))

    for raw_step, info in steps.items():
        if not isinstance(info, dict) or info.get("status") != "completed":
            continue
        try:
            step = int(raw_step)
        except (TypeError, ValueError):
            continue
        if step not in DAG:
            continue
        produced = DAG[step]["produces"]
        if produced and not any(_artifact_output_exists(state, project_dir, artifact) for artifact in produced):
            warnings.append(_warning(
                "completed_step_missing_artifact",
                "completed step has no produced artifact path on disk",
                step=step,
                artifacts=produced,
            ))

        if 1 <= step <= 12 and rehearsal.get("active") is not True:
            summary_path = os.path.join(project_dir, STEP_DIRS[step], "SUMMARY.md")
            if not os.path.isfile(summary_path):
                warnings.append(_warning(
                    "completed_step_missing_summary",
                    "completed step has no SUMMARY.md",
                    step=step,
                    path=os.path.relpath(summary_path, project_dir),
                ))

    if rehearsal.get("active") is True:
        analysis_dir = os.path.join(project_dir, "rehearsal", "analysis")
        has_file = False
        for _root, _dirs, files in os.walk(analysis_dir) if os.path.isdir(analysis_dir) else []:
            if files:
                has_file = True
                break
        checkpoint = os.path.join(project_dir, "rehearsal", ".system", "checkpoint.json")
        if has_file and not os.path.isfile(checkpoint):
            warnings.append(_warning(
                "rehearsal_checkpoint_missing",
                "rehearsal analysis files have no checkpoint",
            ))

    if state.get("data_class") == "supplied_synthetic":
        manuscript = os.path.join(project_dir, "11_manuscript", "manuscript.md")
        if os.path.isfile(manuscript):
            try:
                with open(manuscript, encoding="utf-8", errors="replace") as handle:
                    first_lines = handle.readlines()[:20]
            except OSError:
                first_lines = []
            if not any("SYNTHETIC/PUBLIC DATA" in line for line in first_lines):
                warnings.append(_warning(
                    "synthetic_watermark_missing",
                    "supplied-synthetic manuscript lacks its watermark in the first 20 lines",
                ))
    return warnings


# ---------------------------------------------------------------------------
# Subcommand: validate
# ---------------------------------------------------------------------------

def do_validate(state: dict, project_dir: str) -> Tuple[dict, int]:
    schema, schema_detail = detect_schema(state)
    violations: List[dict] = []

    # Invariant: only legacy v1 and explicitly supported v2/v3 schemas are valid.
    if schema == "hybrid":
        violations.append({
            "invariant": "schema_consistency",
            "detail": "state.json mixes v1 and v2 conventions (gate keys vs schema_version)",
            "context": schema_detail,
        })
    elif schema == "unsupported":
        violations.append({
            "invariant": "supported_schema_version",
            "detail": "schema_version must be 2 or 3",
            "context": schema_detail,
        })

    gates = state.get("gates", {}) or {}
    steps = state.get("steps", {}) or {}

    if state.get("data_class") == "generated_fake":
        violations.append({
            "invariant": "generated_fake_in_main_state",
            "detail": "generated_fake data belongs in the rehearsal tree, not the main state",
        })

    # Invariant: hard gates may never be retroactive.
    # Prefer canonical GATE_TYPE over the stored type so a forged type:"soft"
    # cannot bypass the ban on retroactive hard gates.
    for key, info in gates.items():
        semantic = V1_GATE_MAP.get(key, key) if schema == "v1" else key
        gtype = GATE_TYPE.get(semantic) or info.get("type")
        if gtype == "hard" and info.get("retroactive") is True:
            violations.append({
                "invariant": "hard_gate_not_retroactive",
                "detail": f"hard gate '{semantic}' has retroactive:true",
                "gate": semantic,
            })

    # Invariant: at most one step in_progress.
    in_progress = [s for s, info in steps.items() if info.get("status") == "in_progress"]
    if len(in_progress) > 1:
        violations.append({
            "invariant": "single_in_progress",
            "detail": f"{len(in_progress)} steps in_progress: {sorted(in_progress, key=lambda x: int(x))}",
            "steps": sorted(in_progress, key=lambda x: int(x)),
        })

    # Invariant: a draft artifact must not have a valid downstream (v2/v3 registry).
    if schema in ("v2", "v3"):
        registry = state.get("artifacts", {}) or {}
        for artifact, entry in registry.items():
            if entry.get("validity") != "draft":
                continue
            for dependent in DEPENDENTS.get(artifact, set()):
                dep_entry = registry.get(dependent)
                if dep_entry and dep_entry.get("validity") == "valid":
                    violations.append({
                        "invariant": "draft_has_no_valid_downstream",
                        "detail": f"draft artifact '{artifact}' has valid downstream '{dependent}'",
                        "artifact": artifact,
                        "downstream": dependent,
                    })

    report = {"schema": schema, "violations": violations, "warnings": _validate_warnings(state, project_dir)}
    return report, (0 if not violations else 1)


# ---------------------------------------------------------------------------
# Subcommand: can-enter
# ---------------------------------------------------------------------------

def do_can_enter(state: dict, project_dir: str, step: int) -> Tuple[dict, int]:
    schema, _ = detect_schema(state)

    if schema not in ("v1", "v2", "v3"):
        return {
            "step": step, "schema": schema, "allowed": False,
            "error": "state schema is invalid or unsupported; run validate and repair it",
            "missing_artifacts": [], "draft_artifacts": [], "missing_hard_gates": [], "warnings": [],
        }, 2

    # Fail-closed on state integrity before trusting gates/artifacts.
    vreport, vcode = do_validate(state, project_dir)
    if vcode != 0:
        return {
            "step": step,
            "step_name": STEP_NAMES.get(step),
            "schema": schema,
            "allowed": False,
            "error": "state integrity violations; run validate and repair them",
            "violations": vreport.get("violations", []),
            "missing_artifacts": [],
            "draft_artifacts": [],
            "missing_hard_gates": [],
            "warnings": [],
        }, 2

    if step not in DAG:
        report = {
            "step": step,
            "allowed": False,
            "error": f"unknown step {step} (valid: 1-13)",
        }
        return report, 2

    spec = DAG[step]
    missing_artifacts: List[str] = []
    draft_artifacts: List[str] = []
    warnings: List[str] = []

    # Required artifacts must resolve to 'valid'.
    for artifact in spec["req"]:
        validity = artifact_validity(state, project_dir, schema, artifact)
        if artifact == "qc_report" and validity == "valid" and not _qc_report_is_strictly_clean(project_dir):
            missing_artifacts.append(artifact)
            continue
        if validity == "draft":
            draft_artifacts.append(artifact)
        elif validity != "valid":
            missing_artifacts.append(artifact)

    # Recommended artifacts -> warning only.
    for artifact in spec["rec"]:
        validity = artifact_validity(state, project_dir, schema, artifact)
        if validity != "valid":
            warnings.append(f"recommended artifact '{artifact}' is {validity}")

    result_binding = None
    if "real_results" in spec["req"]:
        origin = None
        entry = (state.get("artifacts") or {}).get("real_results")
        if isinstance(entry, dict):
            origin = entry.get("origin") if isinstance(entry.get("origin"), str) else None
        result_binding = judge_real_results_report(project_dir, origin=origin, state=state)
        if (
            "real_results" not in missing_artifacts
            and "real_results" not in draft_artifacts
            and _first_existing_file(project_dir, "real_results")
        ):
            if result_binding["status"] == BINDING_LEGACY_COUNT_ONLY:
                warnings.append(LEGACY_COUNT_ONLY_WARNING)
            elif result_binding["status"] == BINDING_EXPLICIT_NON_PLAN:
                warnings.append(NON_PLAN_BOUND_WARNING)

    # Hard gates block deterministically.
    missing_hard_gates: List[str] = []
    hard_gates = spec["hard_gates"]
    # Real analysis also depends on the feasibility and protocol approvals
    # carried forward from step 9. Keep historical behavior for undeclared
    # projects, while enforcing all three on the data-class path.
    if step == 10 and state.get("data_class") is not None:
        hard_gates = REAL_DATA_GATES
    gate_problems = _gate_data_class_problems(state, schema, hard_gates)
    for gate in hard_gates:
        if not _gate_approved_for_data_class(state, schema, gate, gate_problems):
            missing_hard_gates.append(gate)

    # Soft gates -> warning only.
    for gate in spec["soft_gates"]:
        if _gate_status(state, schema, gate) != "approved":
            warnings.append(f"soft gate '{gate}' not approved")

    allowed = not (missing_artifacts or draft_artifacts or missing_hard_gates)
    report = {
        "step": step,
        "step_name": STEP_NAMES.get(step),
        "schema": schema,
        "allowed": allowed,
        "missing_artifacts": missing_artifacts,
        "draft_artifacts": draft_artifacts,
        "missing_hard_gates": missing_hard_gates,
        "warnings": warnings,
    }
    if state.get("data_class") is not None:
        report["gate_problems"] = gate_problems
    if result_binding is not None:
        report["result_binding"] = result_binding
    return report, (0 if allowed else 2)


# ---------------------------------------------------------------------------
# Subcommand: gate-check
# ---------------------------------------------------------------------------

def do_gate_check(state: dict, for_what: str, project_dir: str = "") -> Tuple[dict, int]:
    schema, _ = detect_schema(state)
    if schema not in ("v1", "v2", "v3"):
        return {"for": for_what, "schema": schema, "ok": False,
                "error": "state schema is invalid or unsupported; run validate and repair it"}, 2

    # Fail-closed on state integrity before trusting gate approvals.
    vreport, vcode = do_validate(state, project_dir)
    if vcode != 0:
        return {
            "for": for_what,
            "schema": schema,
            "ok": False,
            "error": "state integrity violations; run validate and repair them",
            "violations": vreport.get("violations", []),
            "missing": ["state_integrity"],
        }, 2

    if for_what == "real-analysis":
        ok, missing = check_real_data_gates(state, project_dir)
        report = {"for": for_what, "schema": schema, "ok": ok, "missing": missing}
        if state.get("data_class") is not None:
            report["gate_problems"] = _gate_data_class_problems(state, schema, REAL_DATA_GATES)
        return report, (0 if ok else 2)

    report = {"for": for_what, "schema": schema, "ok": False,
              "error": f"unknown gate-check target '{for_what}'"}
    return report, 2


# ---------------------------------------------------------------------------
# Subcommand: cascade
# ---------------------------------------------------------------------------

def do_cascade(state: dict, changed: str, project_dir: str = "") -> Tuple[dict, int]:
    """Compute the invalidation fan-out for a changed artifact (trigger ①).

    Descendants become 'invalidated', their producing steps reset to 'pending',
    and soft gates whose anchor artifact falls in the invalidated set reset to
    'pending'. Read-only: emits the plan, applies nothing.
    """
    invalidate = list(INVALIDATION_ADJACENCY.get(changed, []))
    note = None
    if changed not in INVALIDATION_ADJACENCY:
        if changed in ARTIFACT_PRODUCED_BY:
            note = f"'{changed}' is a leaf/rec-only artifact — no deterministic cascade"
        else:
            note = f"unknown artifact '{changed}'"
    elif changed in {"analysis_plan", "knowledge_assessment", "sap"}:
        note = (
            "scientific/executable change invalidates analysis and downstream "
            "scientific artifacts; host applies this action, the judge does not write"
        )

    reset_steps = sorted({ARTIFACT_PRODUCED_BY[a] for a in invalidate if a in ARTIFACT_PRODUCED_BY})

    invalidate_set = set(invalidate)
    reset_gates = sorted(
        gate for gate, anchor in GATE_ANCHOR.items()
        if GATE_TYPE.get(gate) == "soft" and anchor in invalidate_set
    )

    report = {
        "changed": changed,
        "action": "invalidate",
        "invalidate_artifacts": invalidate,
        "reset_steps": reset_steps,
        "reset_gates": reset_gates,
        "writes": False,
    }
    if note:
        report["note"] = note
    if project_dir and "real_results" in invalidate_set:
        report["result_binding"] = judge_real_results_report(project_dir)
    return report, 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _emit(report: dict, exit_code: int) -> None:
    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit(exit_code)


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only state-machine judge (state.json v2)")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("validate", "can-enter", "gate-check", "cascade"):
        sp = sub.add_parser(name)
        sp.add_argument("--project-dir", required=True, help="Path to the active project directory")
        if name == "can-enter":
            sp.add_argument("--step", required=True, type=int, help="Target step number (1-13)")
        if name == "gate-check":
            sp.add_argument("--for", dest="for_what", required=True, help="Gate-check target, e.g. real-analysis")
        if name == "cascade":
            sp.add_argument("--changed", required=True, help="Artifact whose version changed")

    args = parser.parse_args()

    state = load_state(args.project_dir)
    if state is None:
        report = {
            "error": f"state.json not found or unreadable in {args.project_dir}",
            "schema": None,
        }
        if args.command == "validate":
            report["warnings"] = []
        _emit(report, 1)

    if args.command == "validate":
        report, code = do_validate(state, args.project_dir)
    elif args.command == "can-enter":
        report, code = do_can_enter(state, args.project_dir, args.step)
    elif args.command == "gate-check":
        report, code = do_gate_check(state, args.for_what, args.project_dir)
    elif args.command == "cascade":
        report, code = do_cascade(state, args.changed, args.project_dir)
    else:  # pragma: no cover - argparse enforces choices
        parser.error(f"unknown command {args.command}")
        return

    _emit(report, code)


if __name__ == "__main__":
    main()
