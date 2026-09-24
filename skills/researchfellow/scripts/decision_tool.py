#!/usr/bin/env python3
"""Record, list, and check research decisions (decisions.jsonl).

Stdlib only. JSON on stdout; exit codes are the contract.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import phi_detect
from rf_paths import resolve_state_path, resolve_system_dir, resolve_system_file

# Scientific fields: a post-outcome change here is a primary scientific change.
# Cosmetic fields (caption, rounding, formatting) are omitted on purpose.
POST_HOC_FIELDS = frozenset({
    "primary_outcome", "primary_analysis",
    "question", "estimand", "comparator", "time_zero",
    "eligibility", "covariates", "missingness", "missing_data",
    "sensitivity", "sensitivity_strategy",
})
COSMETIC_FIELDS = frozenset({
    "caption", "rounding", "formatting", "table_caption", "decimal_places",
})
SOURCES = ("user", "recommended_accepted", "autonomous")
LEVELS = ("A", "B", "C")
KINDS = (
    "decision", "knowledge_check", "exploratory",
    "falsification_review", "objection_response",
)
SLUG_RE = re.compile(r"^[a-z0-9_]{1,40}$")
CONTINUOUS_RUN_RE = re.compile(r"^through_step:(1[0-3]|[1-9])$")
DECISION_ID_RE = re.compile(r"^d-\d+$")
EVIDENCE_RE = re.compile(r"^(?:pmid|doi|profile|artifact|cell|url|file):[A-Za-z0-9_./:#?=&%-]{1,160}$")
ENGAGEMENT_MODES = frozenset({"peer", "guided", "fast"})
GUIDED_PRIOR_FIELDS = frozenset({
    "primary_analysis", "estimand", "missing_data", "sensitivity_strategy", "covariates",
})
T0_UNKNOWN_NOTE = (
    "실제 분석 결과는 등록되어 있으나 산출 시점을 확인할 수 없습니다. "
    "verified_at, 감사 기록의 ARTIFACT_CREATED, 결과 파일 시각이 모두 없습니다."
)
DECISION_TIME_UNKNOWN_NOTE = (
    "과학적 결정 기록에 산출 시점을 읽을 수 없는 항목이 있어 "
    "결과 확인 이후 변경인지 판정할 수 없습니다."
)


def _emit(payload: Any, exit_code: int) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def _require_project_dir(project_dir: str) -> None:
    if not os.path.isdir(project_dir):
        _emit({"error": f"project directory not found: {project_dir}"}, 1)


def _decisions_path(project_dir: str) -> str:
    return os.path.join(resolve_system_dir(project_dir), "decisions.jsonl")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    records: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def _needs_leading_newline(path: str) -> bool:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False
    with open(path, "rb") as file:
        file.seek(-1, os.SEEK_END)
        return file.read(1) != b"\n"


def _append_jsonl(path: str, record: Dict[str, Any]) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    prefix = "\n" if _needs_leading_newline(path) else ""
    with open(path, "a", encoding="utf-8") as file:
        file.write(prefix + json.dumps(record, ensure_ascii=False) + "\n")


def _require_slug(value: Optional[str]) -> None:
    if not isinstance(value, str) or not SLUG_RE.fullmatch(value):
        _emit({"error": "field must be a slug"}, 1)


def _next_decision_id(path: str) -> str:
    count = 0
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    count += 1
    return f"d-{count + 1:04d}"


def _redact(text: str) -> Tuple[str, List[str]]:
    if not text:
        return text, []
    try:
        masked, findings = phi_detect.redact_text(text)
    except Exception:
        return "", []
    rules: List[str] = []
    for finding in findings:
        rule_id = finding.get("rule_id")
        if isinstance(rule_id, str) and rule_id not in rules:
            rules.append(rule_id)
    return masked, rules


def _merge_rules(*groups: Iterable[str]) -> List[str]:
    merged: List[str] = []
    for group in groups:
        for rule_id in group:
            if rule_id not in merged:
                merged.append(rule_id)
    return merged


def _at_second(value: Any) -> Optional[datetime]:
    parsed = _parse_iso(value)
    if parsed is None:
        return None
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def _bundle_peers(records: List[Dict[str, Any]], record: Dict[str, Any]) -> List[str]:
    if record.get("kind") != "decision" or record.get("level") != "C":
        return []
    question_ref = record.get("question_ref")
    peers: List[str] = []
    for existing in records:
        if existing.get("kind") != "decision" or existing.get("level") != "C":
            continue
        existing_ref = existing.get("question_ref")
        matches = (
            existing_ref == question_ref
            if question_ref is not None
            else existing_ref is None
            and existing.get("source") == record.get("source")
            and _at_second(existing.get("at")) == _at_second(record.get("at"))
        )
        if not matches:
            continue
        decision_id = existing.get("id")
        if isinstance(decision_id, str) and DECISION_ID_RE.fullmatch(decision_id):
            peers.append(decision_id)
    return peers


def _latest_continuous_run(records: List[Dict[str, Any]], now: datetime) -> Tuple[Optional[str], Optional[int]]:
    latest: Optional[Dict[str, Any]] = None
    for record in records:
        if record.get("field") == "continuous_run" and record.get("kind", "decision") == "decision":
            latest = record
    if latest is None or latest.get("level") != "B" or latest.get("source") != "user":
        return None, None
    match = CONTINUOUS_RUN_RE.fullmatch(str(latest.get("chosen", "")))
    recorded_at = _parse_iso(latest.get("at"))
    if match is None or recorded_at is None or recorded_at >= now:
        return None, None
    decision_id = latest.get("id")
    return (decision_id if isinstance(decision_id, str) else None, int(match.group(1)))


def _markdown_cell(value: Any) -> str:
    text = value if isinstance(value, str) else "" if value is None else str(value)
    masked, _ = _redact(text)
    return masked.replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def _normalized_choice(value: str) -> str:
    return " ".join(value.casefold().split())


def _ordered_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    indexed = list(enumerate(records))
    indexed.sort(key=lambda pair: (
        _parse_iso(pair[1].get("at")) is not None,
        _parse_iso(pair[1].get("at")) or datetime.min.replace(tzinfo=timezone.utc),
        pair[0],
    ))
    return [record for _index, record in indexed]


def _because_ids(record: Dict[str, Any]) -> List[str]:
    values = record.get("because")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str)]


def _effective_falsification(
    records: List[Dict[str, Any]], decision: Dict[str, Any],
) -> Tuple[Any, Dict[str, Any]]:
    """Return the target's latest falsification, including appended updates."""
    decision_id = decision.get("id")
    updates = [
        record for record in records
        if record.get("kind") == "falsification_set"
        and decision_id in _because_ids(record)
    ]
    if updates:
        return updates[-1].get("falsification"), updates[-1]
    return decision.get("falsification"), decision


def _latest_pre_t0_decision(
    records: List[Dict[str, Any]], field: Any, t0: datetime,
) -> Optional[Dict[str, Any]]:
    latest: Optional[Dict[str, Any]] = None
    latest_at: Optional[datetime] = None
    for record in records:
        if record.get("kind") != "decision" or record.get("field") != field:
            continue
        at = _parse_iso(record.get("at"))
        if at is None or at >= t0:
            continue
        if latest_at is None or at >= latest_at:
            latest = record
            latest_at = at
    return latest


def read_decisions(project_dir: str) -> List[Dict[str, Any]]:
    """Read the project's tolerant decisions.jsonl projection."""
    return _read_jsonl(_decisions_path(project_dir))


def effective_engagement(records: List[Dict[str, Any]]) -> Tuple[str, Optional[str]]:
    latest: Optional[Dict[str, Any]] = None
    for record in _ordered_records(records):
        if (
            record.get("kind") == "decision"
            and record.get("field") == "engagement_mode"
            and record.get("level") == "B"
            and record.get("source") == "user"
            and record.get("chosen") in ENGAGEMENT_MODES
        ):
            latest = record
    if latest is None:
        return "peer", None
    decision_id = latest.get("id")
    return str(latest["chosen"]), decision_id if isinstance(decision_id, str) else None


def find_stale_decisions(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find decisions whose cited ancestor was superseded without a later reconfirmation."""
    ordered = _ordered_records(records)
    by_id = {
        record["id"]: index
        for index, record in enumerate(ordered)
        if isinstance(record.get("id"), str)
    }
    decision_indices = [
        index for index, record in enumerate(ordered)
        if record.get("kind") == "decision"
    ]
    stale: List[Dict[str, Any]] = []
    emitted: set[Tuple[str, str, str]] = set()
    for decision_index in decision_indices:
        decision = ordered[decision_index]
        decision_id = decision.get("id")
        decision_field = decision.get("field")
        if not isinstance(decision_id, str) or not isinstance(decision_field, str):
            continue
        for ancestor_id in _because_ids(decision):
            ancestor_index = by_id.get(ancestor_id)
            if ancestor_index is None:
                continue
            ancestor = ordered[ancestor_index]
            ancestor_field = ancestor.get("field")
            if not isinstance(ancestor_field, str):
                continue
            # A decision that cites an earlier decision for its own field is
            # itself the replacement for that field, rather than a downstream
            # decision that needs reconfirmation.
            if decision_field == ancestor_field and decision_index > ancestor_index:
                continue
            superseders = [
                index for index in decision_indices
                if index > ancestor_index
                and index != decision_index
                and ordered[index].get("field") == ancestor_field
            ]
            if not superseders:
                continue
            newer_index = superseders[-1]
            newer = ordered[newer_index]
            if any(
                index > newer_index and ordered[index].get("field") == decision_field
                for index in decision_indices
            ):
                continue
            newer_id = newer.get("id")
            if not isinstance(newer_id, str):
                continue
            key = (decision_id, ancestor_id, newer_id)
            if key in emitted:
                continue
            emitted.add(key)
            stale.append({
                "decision_id": decision_id,
                "field": decision_field,
                "superseded_ancestor": ancestor_id,
                "newer_decision": newer_id,
            })
    return stale


def _eligible_triggered_review_fields(
    records: List[Dict[str, Any]], t0: datetime,
) -> Dict[str, str]:
    """Map reviews to their pre-T0 Level C decision still in force at T0."""
    decisions_by_id = {
        record.get("id"): record
        for record in records
        if record.get("kind") == "decision" and isinstance(record.get("id"), str)
    }
    fields: Dict[str, str] = {}
    for review in records:
        review_id = review.get("id")
        targets = _because_ids(review)
        if (
            review.get("kind") != "falsification_review"
            or review.get("chosen") != "triggered"
            or not isinstance(review_id, str)
            or len(targets) != 1
        ):
            continue
        target = decisions_by_id.get(targets[0])
        if not isinstance(target, dict) or target.get("level") != "C":
            continue
        field = target.get("field")
        target_at = _parse_iso(target.get("at"))
        falsification, falsification_source = _effective_falsification(records, target)
        falsification_at = _parse_iso(falsification_source.get("at"))
        if (
            target.get("kind") != "decision"
            or not isinstance(field, str)
            or not isinstance(falsification, dict)
            or target_at is None
            or target_at >= t0
            or falsification_at is None
            or falsification_at >= t0
            or _latest_pre_t0_decision(records, field, t0) is not target
        ):
            continue
        fields[review_id] = field
    return fields


def _has_eligible_triggered_review(record: Dict[str, Any], review_fields: Dict[str, str]) -> bool:
    field = record.get("field")
    return isinstance(field, str) and any(
        review_fields.get(reference) == field for reference in _because_ids(record)
    )


def _falsification_due(records: List[Dict[str, Any]], state: Dict[str, Any]) -> List[Dict[str, Any]]:
    steps = state.get("steps") if isinstance(state.get("steps"), dict) else {}
    highest = 0
    for raw_step, entry in steps.items():
        if not isinstance(entry, dict) or entry.get("status") not in {"in_progress", "completed"}:
            continue
        try:
            step = int(raw_step)
        except (TypeError, ValueError):
            continue
        if 1 <= step <= 13:
            highest = max(highest, step)
    review_positions: Dict[str, List[int]] = {}
    for index, record in enumerate(records):
        if record.get("kind") == "falsification_review":
            for target in _because_ids(record):
                review_positions.setdefault(target, []).append(index)
    due: List[Dict[str, Any]] = []
    positions = {id(record): index for index, record in enumerate(records)}
    for record in _ordered_records(records):
        if record.get("kind") != "decision":
            continue
        falsification, source_record = _effective_falsification(records, record)
        if not isinstance(falsification, dict):
            continue
        decision_id = record.get("id")
        field = record.get("field")
        condition = falsification.get("condition")
        check_at_step = falsification.get("check_at_step")
        source_position = positions.get(id(source_record), -1)
        has_current_review = any(
            review_position > source_position
            for review_position in review_positions.get(decision_id, [])
        )
        if (
            not isinstance(decision_id, str)
            or not isinstance(condition, str)
            or isinstance(check_at_step, bool)
            or not isinstance(check_at_step, int)
            or check_at_step > highest
            or has_current_review
        ):
            continue
        condition, _rules = _redact(condition)
        due.append({
            "decision_id": decision_id,
            "field": field,
            "condition": condition,
            "check_at_step": check_at_step,
        })
    return due


def _load_state(project_dir: str) -> Dict[str, Any]:
    path = resolve_state_path(project_dir)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as file:
            value = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _real_result_ids_from_registry() -> Optional[set]:
    try:
        from state_tool import ARTIFACT_PRODUCED_BY
    except Exception:
        return None
    if not isinstance(ARTIFACT_PRODUCED_BY, dict):
        return None
    return {
        key for key in ARTIFACT_PRODUCED_BY
        if isinstance(key, str) and (key == "real_results" or "real_results" in key)
    }


def _is_real_result_key(key: str, known: Optional[set]) -> bool:
    if known is not None:
        return key in known
    return "real_results" in key or "analysis_output" in key


def _real_result_artifacts(state: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    artifacts = state.get("artifacts") if isinstance(state.get("artifacts"), dict) else {}
    known = _real_result_ids_from_registry()
    found: List[Tuple[str, Dict[str, Any]]] = []
    for key, entry in artifacts.items():
        if not isinstance(key, str) or not _is_real_result_key(key, known):
            continue
        found.append((key, entry if isinstance(entry, dict) else {}))
    return found


def _artifact_created_times(events: List[Dict[str, Any]], artifact_id: str) -> List[datetime]:
    times: List[datetime] = []
    for event in events:
        if event.get("event") != "ARTIFACT_CREATED":
            continue
        details = event.get("details") if isinstance(event.get("details"), dict) else {}
        if details.get("artifact") != artifact_id and details.get("artifact_key") != artifact_id:
            continue
        parsed = _parse_iso(event.get("timestamp"))
        if parsed is not None:
            times.append(parsed)
    return times


def _mtime_utc(project_dir: str, rel_path: Any) -> Optional[datetime]:
    if not isinstance(rel_path, str) or not rel_path:
        return None
    full = rel_path if os.path.isabs(rel_path) else os.path.join(project_dir, rel_path)
    if not os.path.isfile(full):
        return None
    return datetime.fromtimestamp(os.path.getmtime(full), tz=timezone.utc)


def _valid_real_results(state: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    return [
        (artifact_id, entry)
        for artifact_id, entry in _real_result_artifacts(state)
        if entry.get("validity") == "valid"
    ]


def _resolve_t0(state: Dict[str, Any], project_dir: str) -> Tuple[Optional[datetime], Optional[str]]:
    real_results = _valid_real_results(state)
    if not real_results:
        return None, None
    events = _read_jsonl(resolve_system_file(project_dir, "audit"))
    candidates: List[datetime] = []
    for artifact_id, entry in real_results:
        verified = _parse_iso(entry.get("verified_at"))
        if verified is not None:
            candidates.append(verified)
            continue
        created = _artifact_created_times(events, artifact_id)
        if created:
            candidates.extend(created)
            continue
        mtime = _mtime_utc(project_dir, entry.get("path"))
        if mtime is not None:
            candidates.append(mtime)
    if not candidates:
        return None, "t0_unknown"
    return min(candidates), None


def cmd_record(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    kind = args.kind
    level = args.level
    field = args.field
    if kind == "knowledge_check":
        if not level:
            level = "A"
        if not field:
            field = "knowledge_check"
    elif kind == "decision" and (not level or not field):
        _emit({"error": "--level and --field are required when --kind is decision"}, 1)
    elif kind == "exploratory" and (not level or not field):
        _emit({"error": "--level and --field are required when --kind is decision"}, 1)
    elif kind == "falsification_review":
        field = None
        level = None
    elif kind == "objection_response" and field != "reviewer_objection":
        _emit({"error": "objection_response field must be reviewer_objection"}, 1)
    if args.step is None and kind != "falsification_review":
        _emit({"error": "--step is required"}, 2)
    if field is not None:
        _require_slug(field)
    if args.artifact_ref is not None:
        _require_slug(args.artifact_ref)
    if args.question_ref is not None:
        _require_slug(args.question_ref)
    if field == "continuous_run":
        if args.source != "user":
            _emit({"error": "continuous_run rule: --source must be user"}, 1)
        if not CONTINUOUS_RUN_RE.fullmatch(args.chosen):
            _emit({
                "error": "continuous_run rule: --chosen must match ^through_step:(1[0-3]|[1-9])$"
            }, 1)
    if field == "engagement_mode":
        if kind != "decision" or level != "B" or args.source != "user":
            _emit({"error": "engagement_mode rule: requires kind=decision, level B, source=user"}, 1)
        if args.chosen not in ENGAGEMENT_MODES:
            _emit({"error": "engagement_mode rule: --chosen must be peer, guided, or fast"}, 1)
    if kind == "objection_response":
        if args.chosen not in {"rebut", "accept_limitation", "change"}:
            _emit({"error": "objection_response chosen must be rebut, accept_limitation, or change"}, 1)
        if args.step not in {6, 11}:
            _emit({"error": "objection_response step must be 6 or 11"}, 1)
        if not args.because:
            _emit({"error": "objection_response requires at least one --because decision id"}, 1)
        has_objection = any(part.strip() for part in (args.alternatives or "").split("|"))
        if not has_objection or not (args.rationale or "").strip():
            _emit({"error": "objection_response requires --alternatives and --rationale"}, 1)
    if kind == "falsification_review":
        if len(args.because) != 1:
            _emit({"error": "falsification_review requires exactly one --because decision id"}, 1)
        if args.chosen not in {"held", "triggered", "unclear"}:
            _emit({"error": "falsification_review chosen must be held, triggered, or unclear"}, 1)
        if not (args.rationale or "").strip():
            _emit({"error": "falsification_review requires --rationale"}, 1)
    if args.falsify is not None and kind != "decision":
        _emit({"error": "--falsify is only valid for kind=decision"}, 1)
    if args.falsify is not None and not args.falsify.strip():
        _emit({"error": "--falsify must not be empty"}, 1)
    if args.falsify_step is not None and args.falsify is None:
        _emit({"error": "--falsify-step requires --falsify"}, 1)
    if args.prior is not None and args.prior_skipped:
        _emit({"error": "--prior and --prior-skipped cannot be used together"}, 1)
    if args.prior_reason is not None and args.prior is None:
        _emit({"error": "--prior-reason requires --prior"}, 1)

    path = _decisions_path(args.project_dir)
    previous_records = _read_jsonl(path)
    existing_by_id = {
        record["id"]: record for record in previous_records
        if isinstance(record.get("id"), str)
    }
    for reference in args.because:
        if reference not in existing_by_id:
            _emit({"error": "unknown_because", "decision_id": reference}, 1)
    if kind == "falsification_review":
        target = existing_by_id[args.because[0]]
        falsification, _source_record = _effective_falsification(previous_records, target)
        valid_falsification = (
            isinstance(falsification, dict)
            and isinstance(falsification.get("condition"), str)
            and bool(falsification["condition"].strip())
            and isinstance(falsification.get("check_at_step"), int)
            and not isinstance(falsification.get("check_at_step"), bool)
            and falsification.get("check_at_step") in {9, 10, 11}
        )
        if target.get("kind") != "decision" or not valid_falsification:
            _emit({"error": "falsification_review because must name a decision with falsification"}, 1)
    if kind == "objection_response":
        if any(existing_by_id[reference].get("kind") != "decision" for reference in args.because):
            _emit({"error": "objection_response because ids must name decisions"}, 1)
    for reference in args.evidence:
        if not EVIDENCE_RE.fullmatch(reference):
            _emit({"error": "invalid_evidence"}, 1)

    decision_id = _next_decision_id(path)

    chosen, chosen_rules = _redact(args.chosen)
    alternatives: List[str] = []
    alternative_rules: List[str] = []
    for part in (args.alternatives or "").split("|"):
        item = part.strip()
        if not item:
            continue
        masked, rules = _redact(item)
        alternatives.append(masked)
        alternative_rules.extend(rules)
    rationale, rationale_rules = _redact(args.rationale or "")
    impact, impact_rules = _redact(args.impact or "")
    prior_value: Any = None
    prior_choice: Optional[str] = None
    prior_rules: List[str] = []
    if args.prior is not None:
        prior_choice, prior_choice_rules = _redact(args.prior)
        prior_reason, prior_reason_rules = _redact(args.prior_reason or "")
        prior_value = {"choice": prior_choice, "reason": prior_reason}
        prior_rules = _merge_rules(prior_choice_rules, prior_reason_rules)
    elif args.prior_skipped:
        prior_value = "skipped"
    ai_recommendation: Optional[str] = None
    ai_rules: List[str] = []
    if args.ai_recommendation is not None:
        ai_recommendation, ai_rules = _redact(args.ai_recommendation)
    changed_after_reveal: Optional[bool] = None
    if isinstance(prior_value, dict) and ai_recommendation is not None and prior_choice is not None:
        changed_after_reveal = _normalized_choice(chosen) != _normalized_choice(prior_choice)

    evidence: List[str] = []
    evidence_rules: List[str] = []
    for reference in args.evidence:
        masked, rules_for_ref = _redact(reference)
        evidence.append(masked)
        evidence_rules.extend(rules_for_ref)
    falsification: Optional[Dict[str, Any]] = None
    falsify_rules: List[str] = []
    if args.falsify is not None:
        condition, falsify_rules = _redact(args.falsify)
        falsification = {
            "condition": condition,
            "check_at_step": args.falsify_step if args.falsify_step is not None else 10,
        }
    rules = _merge_rules(
        chosen_rules, alternative_rules, rationale_rules, impact_rules,
        prior_rules, ai_rules, evidence_rules, falsify_rules,
    )

    record: Dict[str, Any] = {
        "id": decision_id,
        "at": _utc_now(),
        "step": args.step,
        "level": level,
        "field": field,
        "chosen": chosen,
        "alternatives": alternatives,
        "rationale": rationale,
        "impact": impact,
        "source": args.source,
        "artifact_ref": args.artifact_ref,
        "question_ref": args.question_ref,
        "because": list(args.because),
        "evidence": evidence,
        "prior": prior_value,
        "ai_recommendation": ai_recommendation,
        "changed_after_reveal": changed_after_reveal,
        "falsification": falsification,
        "kind": kind,
    }
    if rules:
        record["_phi"] = {"masked": True, "rules": rules}

    _append_jsonl(path, record)
    _append_jsonl(resolve_system_file(args.project_dir, "audit"), {
        "timestamp": record["at"],
        "event": "DECISION_RECORDED",
        "details": {
            "decision_id": decision_id,
            "step": args.step,
            "level": level,
            "field": field,
            "kind": kind,
        },
    })
    peers = _bundle_peers(previous_records, record)
    warnings: List[Dict[str, Any]] = []
    mode, _mode_id = effective_engagement(previous_records)
    prior_missing = (
        kind == "decision"
        and prior_value is None
        and (
            (level == "C" and mode in {"peer", "guided"})
            or (level == "B" and mode == "guided" and field in GUIDED_PRIOR_FIELDS)
        )
    )
    if prior_missing:
        warnings.append({"code": "prior_missing"})
    if peers:
        warnings.append({"code": "level_c_bundled", "with": peers})
        all_ids = peers + [decision_id]
        _append_jsonl(resolve_system_file(args.project_dir, "audit"), {
            "timestamp": record["at"],
            "event": "DECISION_BUNDLE_WARNED",
            "details": {"decision_ids": all_ids, "step": args.step},
        })
    _emit({**record, "warnings": warnings}, 0)


def cmd_falsify(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    condition = args.condition.strip()
    if not condition:
        _emit({"error": "--condition must not be empty"}, 1)

    path = _decisions_path(args.project_dir)
    records = _read_jsonl(path)
    target = next((record for record in records if record.get("id") == args.decision), None)
    if not isinstance(target, dict):
        _emit({"error": "unknown_decision", "decision_id": args.decision}, 1)
    if target.get("kind") != "decision" or target.get("level") != "C":
        _emit({"error": "falsification target must be a level C decision"}, 1)

    masked_condition, rules = _redact(condition)
    at = _utc_now()
    record: Dict[str, Any] = {
        "id": _next_decision_id(path),
        "at": at,
        "step": target.get("step"),
        "level": None,
        "field": target.get("field"),
        "chosen": None,
        "alternatives": [],
        "rationale": "",
        "impact": "",
        "source": "user",
        "artifact_ref": None,
        "question_ref": None,
        "because": [args.decision],
        "evidence": [],
        "prior": None,
        "ai_recommendation": None,
        "changed_after_reveal": None,
        "falsification": {
            "condition": masked_condition,
            "check_at_step": args.check_at_step,
        },
        "kind": "falsification_set",
    }
    if rules:
        record["_phi"] = {"masked": True, "rules": rules}
    _append_jsonl(path, record)
    _append_jsonl(resolve_system_file(args.project_dir, "audit"), {
        "timestamp": at,
        "event": "DECISION_RECORDED",
        "details": {
            "decision_id": record["id"],
            "step": record["step"],
            "level": None,
            "field": record["field"],
            "kind": record["kind"],
        },
    })
    _emit(record, 0)


def cmd_list(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    records = _read_jsonl(_decisions_path(args.project_dir))
    if args.field is not None:
        records = [item for item in records if item.get("field") == args.field]
    if args.step is not None:
        records = [item for item in records if item.get("step") == args.step]
    _emit(records, 0)


def cmd_transition(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    if args.from_step not in range(1, 14) or args.to_step not in range(1, 14):
        _emit({"error": "--from and --to must be steps 1 through 13"}, 1)
    path = _decisions_path(args.project_dir)
    now = datetime.now(timezone.utc)
    decision_id, through_step = _latest_continuous_run(_read_jsonl(path), now)
    via = "continuous_run" if through_step is not None and through_step >= args.to_step else "question"
    _append_jsonl(resolve_system_file(args.project_dir, "audit"), {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "event": "STEP_TRANSITION_CONFIRMED",
        "step": args.to_step,
        "details": {
            "from_step": args.from_step,
            "to_step": args.to_step,
            "via": via,
            "decision_id": decision_id if via == "continuous_run" else None,
        },
    })
    _emit({"ok": True}, 0)


def cmd_show(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    records = _read_jsonl(_decisions_path(args.project_dir))
    if args.step is not None:
        records = [record for record in records if record.get("step") == args.step]
    ordered = _ordered_records(records)
    if args.why:
        latest = next((
            record for record in reversed(ordered)
            if record.get("kind") == "decision" and record.get("field") == args.why
        ), None)
        lines = _why_lines(latest, ordered, args.why)
    else:
        lines = [
            "| id | step | level | field | chosen | source | at |",
            "|---|---|---|---|---|---|---|",
        ]
        for record in ordered:
            if record.get("kind") == "falsification_set":
                continue
            values = [
                record.get("id"), record.get("step"), record.get("level"),
                record.get("field"), record.get("chosen"), record.get("source"),
                record.get("at"),
            ]
            lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")
            if record.get("kind") == "decision":
                decision_id = record.get("id")
                for update in ordered:
                    if update.get("kind") != "falsification_set" or decision_id not in _because_ids(update):
                        continue
                    falsification = update.get("falsification")
                    if not isinstance(falsification, dict):
                        continue
                    lines.append(
                        f"  - Falsification set {_markdown_cell(update.get('id'))}: "
                        f"{_markdown_cell(falsification.get('condition'))} "
                        f"(check at step {_markdown_cell(falsification.get('check_at_step'))})"
                    )

    objection_lines = _objection_lines(ordered)
    if objection_lines:
        lines.extend(["", "### Objections", "", *objection_lines])

    audit = _read_jsonl(resolve_system_file(args.project_dir, "audit"))
    bundle_groups: List[Tuple[Tuple[str, ...], set[str], Any]] = []
    for event in audit:
        if event.get("event") != "DECISION_BUNDLE_WARNED":
            continue
        details = event.get("details") if isinstance(event.get("details"), dict) else {}
        step = details.get("step")
        if args.step is not None and step != args.step:
            continue
        decision_ids = details.get("decision_ids")
        if not isinstance(decision_ids, list):
            continue
        safe_ids = [item for item in decision_ids if isinstance(item, str) and DECISION_ID_RE.fullmatch(item)]
        if not safe_ids:
            continue
        ids = tuple(dict.fromkeys(safe_ids))
        ids_set = set(ids)
        if any(existing_set == ids_set for _existing_ids, existing_set, _step in bundle_groups):
            continue
        bundle_groups.append((ids, ids_set, step))
    maximal_groups = [
        (ids, step)
        for ids, ids_set, step in bundle_groups
        if not any(ids_set < other_set for _other_ids, other_set, _other_step in bundle_groups)
    ]
    bundle_lines: List[str] = []
    for ids, step in maximal_groups:
        step_label = f" (Step {_markdown_cell(step)})" if step is not None else ""
        bundle_lines.append(f"- Level C bundle warning{step_label}: {', '.join(ids)}")
    if bundle_lines:
        lines.extend(["", *bundle_lines])
    print("\n".join(lines))


def _why_lines(
    latest: Optional[Dict[str, Any]], records: List[Dict[str, Any]], field: str,
) -> List[str]:
    if latest is None:
        return ["No decision recorded for field: " + _markdown_cell(field)]
    by_id = {
        record["id"]: record for record in records
        if isinstance(record.get("id"), str)
    }
    lines: List[str] = []
    visited: set[str] = set()

    def visit(record: Dict[str, Any], depth: int) -> None:
        decision_id = record.get("id")
        if not isinstance(decision_id, str) or decision_id in visited:
            return
        visited.add(decision_id)
        field = record.get("field")
        if not isinstance(field, str) or not field:
            field = record.get("kind", "")
        parts: List[str] = []
        because = _because_ids(record)
        if because:
            parts.append("because " + ", ".join(_markdown_cell(ref) for ref in because))
        evidence = record.get("evidence")
        if isinstance(evidence, str):
            evidence = [evidence]
        if isinstance(evidence, list):
            safe_evidence = [
                _markdown_cell(ref) for ref in evidence if isinstance(ref, str)
            ]
            if safe_evidence:
                parts.append("evidence " + ", ".join(safe_evidence))
        suffix = f" ({'; '.join(parts)})" if parts else ""
        line = (
            f"{'  ' * depth}- {_markdown_cell(decision_id)} "
            f"{_markdown_cell(field)} = {_markdown_cell(record.get('chosen'))}{suffix}"
        )
        lines.append(line)
        for update in records:
            if update.get("kind") != "falsification_set" or decision_id not in _because_ids(update):
                continue
            falsification = update.get("falsification")
            if not isinstance(falsification, dict):
                continue
            lines.append(
                f"{'  ' * (depth + 1)}- Falsification set "
                f"{_markdown_cell(update.get('id'))}: "
                f"{_markdown_cell(falsification.get('condition'))} "
                f"(check at step {_markdown_cell(falsification.get('check_at_step'))})"
            )
        for reference in because:
            ancestor = by_id.get(reference)
            if ancestor is not None:
                visit(ancestor, depth + 1)

    visit(latest, 0)
    return lines


def _objection_lines(records: List[Dict[str, Any]]) -> List[str]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        if record.get("kind") != "objection_response":
            continue
        for target in _because_ids(record):
            if DECISION_ID_RE.fullmatch(target):
                grouped.setdefault(target, []).append(record)
    lines: List[str] = []
    for target, objections in grouped.items():
        lines.append(f"#### {_markdown_cell(target)}")
        for record in objections:
            objection = record.get("alternatives")
            if isinstance(objection, list):
                objection_text = "; ".join(
                    _markdown_cell(item) for item in objection if isinstance(item, str)
                )
            else:
                objection_text = _markdown_cell(objection)
            lines.append(
                f"- {_markdown_cell(record.get('chosen'))}: {objection_text} — "
                f"{_markdown_cell(record.get('rationale'))}"
            )
    return lines


def _last_pre_t0_chosen(records: List[Dict[str, Any]], field: Any, t0: datetime) -> Optional[str]:
    last: Optional[str] = None
    last_at: Optional[datetime] = None
    for record in records:
        if record.get("kind") == "falsification_set":
            continue
        if record.get("field") != field:
            continue
        at = _parse_iso(record.get("at"))
        if at is None or at > t0:
            continue
        chosen = record.get("chosen")
        if last_at is None or at >= last_at:
            last_at = at
            last = chosen if isinstance(chosen, str) else None
    return last


def _post_hoc_ids(records: List[Dict[str, Any]], t0: datetime) -> List[str]:
    """Return ids of post-T0 primary_* changes that are still in effect.

    A field is judged by its *latest* post-T0 decision record: if that record
    reverts to the last pre-T0 value, the whole field is treated as restored and
    none of its earlier post-hoc records are reported. Exploratory and
    knowledge_check records never count.
    """
    by_field: Dict[str, List[Dict[str, Any]]] = {}
    triggered_review_fields = _eligible_triggered_review_fields(records, t0)
    for record in records:
        if record.get("kind") != "decision":
            continue
        if _has_eligible_triggered_review(record, triggered_review_fields):
            continue
        field = record.get("field")
        if field not in POST_HOC_FIELDS:
            continue
        at = _parse_iso(record.get("at"))
        if at is None or not (at > t0):
            continue
        by_field.setdefault(field, []).append(record)

    ids: List[str] = []
    for field, post in by_field.items():
        baseline = _last_pre_t0_chosen(records, field, t0)
        post.sort(key=lambda r: (_parse_iso(r.get("at")) or t0, str(r.get("id"))))
        latest = post[-1].get("chosen")
        if baseline is not None and isinstance(latest, str) and latest == baseline:
            continue  # reverted — field restored to its pre-specified value
        for record in post:
            chosen = record.get("chosen")
            if baseline is not None and isinstance(chosen, str) and chosen == baseline:
                continue
            decision_id = record.get("id")
            if isinstance(decision_id, str):
                ids.append(decision_id)
    return ids


def _scientific_decision_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    scientific: List[Dict[str, Any]] = []
    for record in records:
        if record.get("kind") != "decision":
            continue
        field = record.get("field")
        if field in COSMETIC_FIELDS:
            continue
        if field in POST_HOC_FIELDS:
            scientific.append(record)
    return scientific


def cmd_check(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    state = _load_state(args.project_dir)
    records = _read_jsonl(_decisions_path(args.project_dir))
    t0, t0_reason = _resolve_t0(state, args.project_dir)
    scientific = _scientific_decision_records(records)
    falsification_due = _falsification_due(records, state)
    if t0 is None:
        if t0_reason == "t0_unknown" and scientific:
            ids = [item["id"] for item in scientific if isinstance(item.get("id"), str)]
            _emit({
                "ok": False,
                "reason": "t0_unknown",
                "note": T0_UNKNOWN_NOTE,
                "decisions": ids,
                "falsification_due": falsification_due,
            }, 2)
        _emit({"ok": True, "falsification_due": falsification_due}, 0)
    missing_at = [
        item for item in scientific
        if _parse_iso(item.get("at")) is None
    ]
    if missing_at:
        ids = [item["id"] for item in missing_at if isinstance(item.get("id"), str)]
        _emit({
            "ok": False,
            "reason": "decision_time_unknown",
            "note": DECISION_TIME_UNKNOWN_NOTE,
            "decisions": ids,
            "falsification_due": falsification_due,
        }, 2)
    ids = _post_hoc_ids(records, t0)
    if not ids:
        _emit({"ok": True, "falsification_due": falsification_due}, 0)
    _emit({
        "ok": False,
        "blocker": {
            "what": "실제 분석 결과를 확인한 뒤에 주요 과학적 결정이 바뀌었습니다",
            "why": "결과를 본 뒤 질문·추정 대상·비교·시점·대상·공변량·결측·민감도 전략 또는 주분석을 바꾸면, 미리 정해 둔 분석이 아니라 결과에 맞춰 해석을 고른 것으로 읽힙니다",
            "unlock": "원래 사전 지정한 결정으로 되돌리거나, 이번 변경을 탐색적 분석으로 기록하면 진행할 수 있습니다",
            "meanwhile": "탐색적 분석과 민감도 분석은 따로 정리할 수 있습니다",
        },
        "decisions": ids,
        "falsification_due": falsification_due,
    }, 2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record and check ResearchFellow decisions.")
    sub = parser.add_subparsers(dest="command", required=True)

    record = sub.add_parser("record")
    record.add_argument("--project-dir", required=True)
    record.add_argument("--step", type=int)
    record.add_argument("--level", choices=LEVELS)
    record.add_argument("--field")
    record.add_argument("--chosen", required=True)
    record.add_argument("--alternatives", default="")
    record.add_argument("--rationale", default="")
    record.add_argument("--impact", default="")
    record.add_argument("--source", required=True, choices=SOURCES)
    record.add_argument("--artifact-ref", dest="artifact_ref", default=None)
    record.add_argument("--question-ref", dest="question_ref", default=None)
    record.add_argument("--because", action="append", default=[])
    record.add_argument("--evidence", action="append", default=[])
    record.add_argument("--prior")
    record.add_argument("--prior-reason")
    record.add_argument("--prior-skipped", action="store_true")
    record.add_argument("--ai-recommendation")
    record.add_argument("--falsify")
    record.add_argument("--falsify-step", type=int, choices=(9, 10, 11))
    record.add_argument("--kind", choices=KINDS, default="decision")

    falsify = sub.add_parser("falsify")
    falsify.add_argument("--project-dir", required=True)
    falsify.add_argument("--decision", required=True)
    falsify.add_argument("--condition", required=True)
    falsify.add_argument("--check-at-step", type=int, choices=(9, 10, 11), default=10)
    falsify.add_argument("--source", required=True, choices=("user",))

    listing = sub.add_parser("list")
    listing.add_argument("--project-dir", required=True)
    listing.add_argument("--field")
    listing.add_argument("--step", type=int)

    check = sub.add_parser("check")
    check.add_argument("--project-dir", required=True)

    transition = sub.add_parser("transition")
    transition.add_argument("--project-dir", required=True)
    transition.add_argument("--from", dest="from_step", required=True, type=int)
    transition.add_argument("--to", dest="to_step", required=True, type=int)

    show = sub.add_parser("show")
    show.add_argument("--project-dir", required=True)
    show.add_argument("--step", type=int)
    show.add_argument("--why", metavar="FIELD")

    stale = sub.add_parser("stale")
    stale.add_argument("--project-dir", required=True)

    mode = sub.add_parser("mode")
    mode.add_argument("--project-dir", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "record":
        cmd_record(args)
    elif args.command == "falsify":
        cmd_falsify(args)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "check":
        cmd_check(args)
    elif args.command == "transition":
        cmd_transition(args)
    elif args.command == "show":
        cmd_show(args)
    elif args.command == "stale":
        _emit({"needs_reconfirm": find_stale_decisions(read_decisions(args.project_dir))}, 0)
    elif args.command == "mode":
        _require_project_dir(args.project_dir)
        engagement_mode, decision_id = effective_engagement(read_decisions(args.project_dir))
        _emit({"engagement_mode": engagement_mode, "decision_id": decision_id}, 0)
    else:  # pragma: no cover - argparse enforces choices
        _emit({"error": f"unknown command {args.command}"}, 1)


if __name__ == "__main__":
    main()
