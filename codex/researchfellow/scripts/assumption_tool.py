#!/usr/bin/env python3
"""Record and review researcher assumption cards.

Stdlib only. JSON on stdout except for the markdown ``list`` view; exit codes
are the contract.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

import phi_detect
from rf_paths import resolve_state_path, resolve_system_dir


ASSUMPTIONS_FILENAME = "assumptions.jsonl"
ASSUMPTION_ID_RE = re.compile(r"^a-(\d+)$")
DECISION_ID_RE = re.compile(r"^d-\d{4,}$")
TESTABILITIES = {"checkable", "untestable"}
WORRY_RANKS = {1, 2, 3}
CHECK_OUTCOMES = {"pass", "concern", "fail"}


def _emit(payload: Any, exit_code: int) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


def _fail(message: str) -> None:
    _emit({"error": message}, 1)


class JsonArgumentParser(argparse.ArgumentParser):
    """Keep command-line errors in the tools' JSON + exit-1 contract."""

    def error(self, message: str) -> None:
        _fail(message)


def _require_project_dir(project_dir: str) -> None:
    if not os.path.isdir(project_dir):
        _fail(f"project directory not found: {project_dir}")


def _assumptions_path(project_dir: str) -> str:
    return os.path.join(resolve_system_dir(project_dir), ASSUMPTIONS_FILENAME)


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


def _redact(text: Optional[str]) -> Tuple[Optional[str], List[str]]:
    if text is None:
        return None, []
    try:
        masked, findings = phi_detect.redact_text(text)
    except Exception:
        # Match decision_tool's fail-closed text handling.
        return "", []
    rules: List[str] = []
    for finding in findings:
        rule_id = finding.get("rule_id")
        if isinstance(rule_id, str) and rule_id not in rules:
            rules.append(rule_id)
    return masked, rules


def _merge_rules(*groups: List[str]) -> List[str]:
    merged: List[str] = []
    for group in groups:
        for rule_id in group:
            if rule_id not in merged:
                merged.append(rule_id)
    return merged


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


def _real_results_registered(project_dir: str) -> bool:
    state = _load_state(project_dir)
    artifacts = state.get("artifacts")
    return isinstance(artifacts, dict) and isinstance(artifacts.get("real_results"), dict)


def _known_decision_ids(project_dir: str) -> set[str]:
    decisions_path = os.path.join(resolve_system_dir(project_dir), "decisions.jsonl")
    return {
        record["id"] for record in _read_jsonl(decisions_path)
        if isinstance(record.get("id"), str)
    }


def _assumption_index(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {
        record["id"]: record for record in records
        if record.get("type") == "add" and isinstance(record.get("id"), str)
    }


def _require_assumption(records: List[Dict[str, Any]], assumption_id: str) -> Dict[str, Any]:
    assumption = _assumption_index(records).get(assumption_id)
    if assumption is None:
        _fail(f"unknown assumption id: {assumption_id}")
    return assumption


def _next_assumption_id(records: List[Dict[str, Any]]) -> str:
    highest = 0
    for record in records:
        if record.get("type") != "add":
            continue
        match = ASSUMPTION_ID_RE.fullmatch(str(record.get("id", "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"a-{highest + 1:04d}"


def _phi_metadata(rules: List[str]) -> Dict[str, Any]:
    return {"masked": True, "rules": rules} if rules else {}


def cmd_add(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    if not 1 <= args.step <= 13:
        _fail("step must be between 1 and 13")
    statement = args.statement.strip()
    if not statement:
        _fail("statement must contain at least one character")
    if args.testability not in TESTABILITIES:
        _fail("testability must be checkable or untestable")
    diagnostic = args.diagnostic
    if args.testability == "checkable" and (diagnostic is None or not diagnostic.strip()):
        _fail("diagnostic is required when testability is checkable")
    if diagnostic is not None and not diagnostic.strip():
        diagnostic = None
    decision_ref = args.decision_ref
    if decision_ref is not None:
        if not DECISION_ID_RE.fullmatch(decision_ref):
            _fail("decision_ref must be a decision id")
        if decision_ref not in _known_decision_ids(args.project_dir):
            _fail(f"unknown decision id: {decision_ref}")

    path = _assumptions_path(args.project_dir)
    records = _read_jsonl(path)
    masked_statement, statement_rules = _redact(statement)
    masked_diagnostic, diagnostic_rules = _redact(diagnostic)
    record: Dict[str, Any] = {
        "type": "add",
        "id": _next_assumption_id(records),
        "step": args.step,
        "decision_ref": decision_ref,
        "statement": masked_statement,
        "testability": args.testability,
        "diagnostic": masked_diagnostic,
    }
    rules = _merge_rules(statement_rules, diagnostic_rules)
    if rules:
        record["_phi"] = _phi_metadata(rules)
    _append_jsonl(path, record)
    _emit(record, 0)


def cmd_sign(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    if args.source != "user":
        _fail("source must be user")
    basis = args.basis.strip()
    if not basis:
        _fail("basis must contain at least one character")
    path = _assumptions_path(args.project_dir)
    records = _read_jsonl(path)
    _require_assumption(records, args.assumption_id)
    masked_basis, rules = _redact(basis)
    record: Dict[str, Any] = {
        "type": "sign",
        "assumption_id": args.assumption_id,
        "basis": masked_basis,
        "source": "user",
    }
    if rules:
        record["_phi"] = _phi_metadata(rules)
    _append_jsonl(path, record)
    _emit(record, 0)


def cmd_worry(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    if args.rank not in WORRY_RANKS:
        _fail("rank must be 1, 2, or 3")
    path = _assumptions_path(args.project_dir)
    records = _read_jsonl(path)
    _require_assumption(records, args.assumption_id)
    record = {
        "type": "worry",
        "assumption_id": args.assumption_id,
        "rank": args.rank,
    }
    _append_jsonl(path, record)
    _emit(record, 0)


def cmd_check_result(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    if args.outcome not in CHECK_OUTCOMES:
        _fail("outcome must be pass, concern, or fail")
    ref = args.ref
    if ref is not None and not ref.strip():
        _fail("ref must be a non-empty cell or artifact reference")
    path = _assumptions_path(args.project_dir)
    records = _read_jsonl(path)
    assumption = _require_assumption(records, args.assumption_id)
    if assumption.get("testability") != "checkable":
        _fail("check-result requires a checkable assumption")
    masked_ref, rules = _redact(ref)
    record: Dict[str, Any] = {
        "type": "check_result",
        "assumption_id": args.assumption_id,
        "outcome": args.outcome,
        "ref": masked_ref,
    }
    if rules:
        record["_phi"] = _phi_metadata(rules)
    _append_jsonl(path, record)
    _emit(record, 0)


def _latest_by_type(records: List[Dict[str, Any]], record_type: str) -> Dict[str, Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for record in records:
        if record.get("type") != record_type:
            continue
        assumption_id = record.get("assumption_id")
        if isinstance(assumption_id, str):
            latest[assumption_id] = record
    return latest


def _signed_ids(records: List[Dict[str, Any]]) -> set[str]:
    return {
        record["assumption_id"] for record in records
        if record.get("type") == "sign" and isinstance(record.get("assumption_id"), str)
    }


def _safe_markdown(value: Any) -> str:
    if value is None:
        return "—"
    masked, _ = _redact(str(value))
    text = (masked or "").replace("\\", "\\\\").replace("|", "\\|")
    return text.replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def _assumption_rows(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    additions = [record for record in records if record.get("type") == "add"]
    signed = _signed_ids(records)
    worries = _latest_by_type(records, "worry")
    checks = _latest_by_type(records, "check_result")
    rows: List[Dict[str, Any]] = []
    for assumption in additions:
        assumption_id = assumption.get("id")
        if not isinstance(assumption_id, str):
            continue
        statement, _ = _redact(str(assumption.get("statement", "")))
        worry = worries.get(assumption_id)
        check = checks.get(assumption_id)
        rows.append({
            "id": assumption_id,
            "statement": statement or "",
            "testability": assumption.get("testability"),
            "signed": assumption_id in signed,
            "worry": worry.get("rank") if worry else None,
            "check_outcome": check.get("outcome") if check else None,
            "check_result": check,
            "add_record": assumption,
        })
    return rows


def cmd_list(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    records = _read_jsonl(_assumptions_path(args.project_dir))
    rows = _assumption_rows(records)
    print("| id | statement | testability | signed? | worry | check outcome |")
    print("|---|---|---|---|---:|---|")
    for row in rows:
        print("| " + " | ".join((
            _safe_markdown(row["id"]),
            _safe_markdown(row["statement"]),
            _safe_markdown(row["testability"]),
            "yes" if row["signed"] else "no",
            _safe_markdown(row["worry"]),
            _safe_markdown(row["check_outcome"]),
        )) + " |")


def cmd_open(args: argparse.Namespace) -> None:
    _require_project_dir(args.project_dir)
    records = _read_jsonl(_assumptions_path(args.project_dir))
    rows = _assumption_rows(records)
    real_results_registered = _real_results_registered(args.project_dir)
    open_items: List[Dict[str, Any]] = []
    untestable_unsigned = 0
    checks_pending = 0
    for row in rows:
        item = row["add_record"]
        reason: Optional[str] = None
        if item.get("testability") == "untestable" and not row["signed"]:
            reason = "untestable_unsigned"
            untestable_unsigned += 1
        elif (
            item.get("testability") == "checkable"
            and real_results_registered
            and row["check_result"] is None
        ):
            reason = "check_pending"
            checks_pending += 1
        if reason is None:
            continue
        statement, _ = _redact(str(item.get("statement", "")))
        open_items.append({
            "id": row["id"],
            "statement": statement or "",
            "testability": item.get("testability"),
            "reason": reason,
        })
    _emit({
        "open": open_items,
        "count": len(open_items),
        "untestable_unsigned": untestable_unsigned,
        "checks_pending": checks_pending,
    }, 0)


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(description="Record and review assumption cards.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=JsonArgumentParser)

    add = sub.add_parser("add")
    add.add_argument("--project-dir", required=True)
    add.add_argument("--step", required=True, type=int)
    add.add_argument("--decision-ref", default=None)
    add.add_argument("--statement", required=True)
    add.add_argument("--testability", required=True)
    add.add_argument("--diagnostic", default=None)

    sign = sub.add_parser("sign")
    sign.add_argument("--project-dir", required=True)
    sign.add_argument("--assumption-id", required=True)
    sign.add_argument("--basis", required=True)
    sign.add_argument("--source", required=True)

    worry = sub.add_parser("worry")
    worry.add_argument("--project-dir", required=True)
    worry.add_argument("--assumption-id", required=True)
    worry.add_argument("--rank", required=True, type=int)

    check_result = sub.add_parser("check-result")
    check_result.add_argument("--project-dir", required=True)
    check_result.add_argument("--assumption-id", required=True)
    check_result.add_argument("--outcome", required=True)
    check_result.add_argument("--ref", default=None)

    listing = sub.add_parser("list")
    listing.add_argument("--project-dir", required=True)

    open_cmd = sub.add_parser("open")
    open_cmd.add_argument("--project-dir", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "add":
        cmd_add(args)
    elif args.command == "sign":
        cmd_sign(args)
    elif args.command == "worry":
        cmd_worry(args)
    elif args.command == "check-result":
        cmd_check_result(args)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "open":
        cmd_open(args)
    else:  # pragma: no cover - argparse enforces choices
        _fail(f"unknown command {args.command}")


if __name__ == "__main__":
    main()
