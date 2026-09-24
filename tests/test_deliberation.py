"""K13–K17 decision chains, prior, engagement, falsification and objections."""

from __future__ import annotations

import json


DECISION = "decision_tool.py"


def _project(tmp_path, *, state=None):
    project = tmp_path / "research"
    system = project / ".system"
    system.mkdir(parents=True)
    default_state = {
        "project_name": "deliberation",
        "steps": {},
        "gates": {},
        "artifacts": {},
    }
    (system / "state.json").write_text(
        json.dumps(default_state if state is None else state), encoding="utf-8",
    )
    (system / "audit.jsonl").write_text("", encoding="utf-8")
    return project


def _record(
    run_script,
    project,
    *,
    field,
    chosen,
    level="B",
    source="user",
    step=5,
    kind=None,
    extra=(),
):
    args = [
        DECISION, "record", "--project-dir", str(project), "--step", str(step),
        "--level", level, "--field", field, "--chosen", chosen,
        "--source", source,
    ]
    if kind is not None:
        args.extend(["--kind", kind])
    args.extend(extra)
    return run_script(*args)


def _read_jsonl(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_decision_chain_validates_refs_and_show_why_recurses(tmp_path, run_script):
    project = _project(tmp_path)
    first = _record(
        run_script, project, field="primary_analysis", chosen="logistic_regression",
    )
    assert first.returncode == 0, first.stdout
    second = _record(
        run_script, project, field="estimand", chosen="marginal_risk_difference",
        extra=(
            "--because", "d-0001", "--evidence", "pmid:12345",
            "--evidence", "doi:10.1000/example",
        ),
    )
    assert second.returncode == 0, second.stdout
    stored = _read_jsonl(project / ".system" / "decisions.jsonl")[1]
    assert stored["because"] == ["d-0001"]
    assert stored["evidence"] == ["pmid:12345", "doi:10.1000/example"]

    shown = run_script(DECISION, "show", "--project-dir", str(project), "--why", "estimand")
    assert shown.returncode == 0, shown.stderr
    lines = shown.stdout.splitlines()
    assert lines[0].startswith("- d-0002 estimand = marginal_risk_difference")
    assert "(because d-0001; evidence pmid:12345, doi:10.1000/example)" in lines[0]
    assert lines[1] == "  - d-0001 primary_analysis = logistic_regression"

    unknown = _record(
        run_script, project, field="covariates", chosen="age",
        extra=("--because", "d-9999"),
    )
    assert unknown.returncode == 1
    assert json.loads(unknown.stdout)["error"] == "unknown_because"
    invalid_evidence = _record(
        run_script, project, field="covariates", chosen="age",
        extra=("--evidence", "pmid:bad value"),
    )
    assert invalid_evidence.returncode == 1
    assert json.loads(invalid_evidence.stdout)["error"] == "invalid_evidence"


def test_show_why_cycle_guard_visits_each_record_once(tmp_path, run_script):
    project = _project(tmp_path)
    decisions = [
        {"id": "d-0001", "at": "2026-01-01T00:00:00Z", "field": "primary_analysis",
         "chosen": "A", "because": ["d-0002"], "evidence": [], "kind": "decision"},
        {"id": "d-0002", "at": "2026-01-01T00:00:01Z", "field": "estimand",
         "chosen": "B", "because": ["d-0001"], "evidence": [], "kind": "decision"},
    ]
    (project / ".system" / "decisions.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in decisions), encoding="utf-8",
    )
    shown = run_script(DECISION, "show", "--project-dir", str(project), "--why", "primary_analysis")
    assert shown.returncode == 0, shown.stderr
    assert sum(line.startswith("- d-0001 ") for line in shown.stdout.splitlines()) == 1
    assert sum(line.startswith("  - d-0002 ") for line in shown.stdout.splitlines()) == 1


def test_stale_detects_superseded_ancestor_and_reconfirmation_clears_it(tmp_path, run_script):
    project = _project(tmp_path)
    assert _record(run_script, project, field="primary_analysis", chosen="A").returncode == 0
    assert _record(
        run_script, project, field="estimand", chosen="B", extra=("--because", "d-0001"),
    ).returncode == 0
    assert _record(run_script, project, field="primary_analysis", chosen="C").returncode == 0

    stale = run_script(DECISION, "stale", "--project-dir", str(project))
    assert stale.returncode == 0
    assert json.loads(stale.stdout) == {
        "needs_reconfirm": [{
            "decision_id": "d-0002", "field": "estimand",
            "superseded_ancestor": "d-0001", "newer_decision": "d-0003",
        }],
    }

    assert _record(
        run_script, project, field="estimand", chosen="D", extra=("--because", "d-0003"),
    ).returncode == 0
    cleared = run_script(DECISION, "stale", "--project-dir", str(project))
    assert json.loads(cleared.stdout) == {"needs_reconfirm": []}


def test_stale_own_field_replacement_is_not_reconfirm(tmp_path, run_script):
    project = _project(tmp_path)
    first = _record(run_script, project, field="estimand", chosen="ATE")
    assert first.returncode == 0, first.stdout
    replacement = _record(
        run_script, project, field="estimand", chosen="ATT",
        extra=("--because", "d-0001"),
    )
    assert replacement.returncode == 0, replacement.stdout

    stale = run_script(DECISION, "stale", "--project-dir", str(project))
    assert stale.returncode == 0, stale.stdout
    assert json.loads(stale.stdout) == {"needs_reconfirm": []}


def test_prior_storage_skip_conflict_and_changed_after_reveal_normalization(tmp_path, run_script):
    project = _project(tmp_path)
    same = _record(
        run_script, project, field="primary_analysis", chosen="  LOGISTIC   REGRESSION ",
        extra=(
            "--prior", "Logistic regression", "--prior-reason", "Clinical convention",
            "--ai-recommendation", "logistic regression",
        ),
    )
    assert same.returncode == 0, same.stdout
    payload = json.loads(same.stdout)
    assert payload["prior"] == {"choice": "Logistic regression", "reason": "Clinical convention"}
    assert payload["ai_recommendation"] == "logistic regression"
    assert payload["changed_after_reveal"] is False

    changed = _record(
        run_script, project, field="estimand", chosen="risk_difference",
        extra=("--prior", "risk_ratio", "--ai-recommendation", "risk_ratio"),
    )
    assert json.loads(changed.stdout)["changed_after_reveal"] is True
    skipped = _record(
        run_script, project, field="missingness", chosen="complete_case",
        extra=("--prior-skipped", "--ai-recommendation", "complete_case"),
    )
    skipped_payload = json.loads(skipped.stdout)
    assert skipped_payload["prior"] == "skipped"
    assert skipped_payload["changed_after_reveal"] is None

    conflict = _record(
        run_script, project, field="comparator", chosen="usual_care",
        extra=("--prior", "placebo", "--prior-skipped"),
    )
    assert conflict.returncode == 1
    assert "cannot be used together" in json.loads(conflict.stdout)["error"]


def test_prior_missing_depends_on_effective_engagement_mode(tmp_path, run_script):
    project = _project(tmp_path)
    default_mode = run_script(DECISION, "mode", "--project-dir", str(project))
    assert json.loads(default_mode.stdout) == {"engagement_mode": "peer", "decision_id": None}
    peer_decision = _record(
        run_script, project, field="primary_outcome", chosen="mortality", level="C",
        extra=("--question-ref", "peer_question"),
    )
    assert json.loads(peer_decision.stdout)["warnings"] == [{"code": "prior_missing"}]

    fast = _record(
        run_script, project, field="engagement_mode", chosen="fast", level="B",
    )
    assert fast.returncode == 0, fast.stdout
    fast_decision = _record(
        run_script, project, field="primary_outcome", chosen="mortality", level="C",
        extra=("--question-ref", "fast_question"),
    )
    assert json.loads(fast_decision.stdout)["warnings"] == []

    guided = _record(
        run_script, project, field="engagement_mode", chosen="guided", level="B",
    )
    assert guided.returncode == 0, guided.stdout
    guided_level_b = _record(
        run_script, project, field="primary_analysis", chosen="logistic", level="B",
    )
    assert json.loads(guided_level_b.stdout)["warnings"] == [{"code": "prior_missing"}]
    guided_other_b = _record(
        run_script, project, field="comparator", chosen="usual_care", level="B",
    )
    assert json.loads(guided_other_b.stdout)["warnings"] == []
    mode = run_script(DECISION, "mode", "--project-dir", str(project))
    assert json.loads(mode.stdout) == {"engagement_mode": "guided", "decision_id": "d-0004"}


def test_engagement_mode_rejects_non_user_or_invalid_choice(tmp_path, run_script):
    project = _project(tmp_path)
    wrong_source = _record(
        run_script, project, field="engagement_mode", chosen="peer", source="autonomous",
    )
    assert wrong_source.returncode == 1
    assert "source=user" in json.loads(wrong_source.stdout)["error"]
    wrong_choice = _record(
        run_script, project, field="engagement_mode", chosen="automatic",
    )
    assert wrong_choice.returncode == 1
    assert "peer, guided, or fast" in json.loads(wrong_choice.stdout)["error"]


def test_falsification_due_review_and_triggered_change_precommit(tmp_path, run_script):
    state = {
        "project_name": "falsification",
        "steps": {"10": {"status": "in_progress"}},
        "gates": {},
        "artifacts": {"real_results": {
            "path": "10_analysis/real_results/results.json",
            "validity": "valid",
            "verified_at": "2020-01-01T00:00:00Z",
        }},
    }
    project = _project(tmp_path, state=state)
    target = _record(
        run_script, project, field="secondary_method", chosen="method_a",
        extra=("--falsify", "the estimate changes direction",),
    )
    assert target.returncode == 0, target.stdout
    target_payload = json.loads(target.stdout)
    assert target_payload["falsification"] == {
        "condition": "the estimate changes direction", "check_at_step": 10,
    }

    due = run_script(DECISION, "check", "--project-dir", str(project))
    assert due.returncode == 0, due.stdout
    assert json.loads(due.stdout)["falsification_due"] == [{
        "decision_id": "d-0001", "field": "secondary_method",
        "condition": "the estimate changes direction", "check_at_step": 10,
    }]

    review = run_script(
        DECISION, "record", "--project-dir", str(project), "--source", "user",
        "--kind", "falsification_review", "--because", "d-0001",
        "--chosen", "triggered", "--rationale", "The estimate reversed direction.",
    )
    assert review.returncode == 0, review.stdout
    review_payload = json.loads(review.stdout)
    assert review_payload["kind"] == "falsification_review"
    assert review_payload["because"] == ["d-0001"]
    after_review = run_script(DECISION, "check", "--project-dir", str(project))
    assert json.loads(after_review.stdout)["falsification_due"] == []

    records = _read_jsonl(project / ".system" / "decisions.jsonl")
    records[0].update({
        "at": "2019-01-01T00:00:00Z", "field": "primary_outcome",
        "chosen": "A", "level": "C",
    })
    records[1].update({"at": "2021-01-01T00:00:00Z"})
    changed = {
        **records[0], "id": "d-0003", "at": "2021-01-02T00:00:00Z", "step": 11,
        "chosen": "B", "because": ["d-0002"], "falsification": None,
    }
    records.append(changed)
    (project / ".system" / "decisions.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in records), encoding="utf-8",
    )
    precommitted = run_script(DECISION, "check", "--project-dir", str(project))
    assert precommitted.returncode == 0, precommitted.stdout
    assert json.loads(precommitted.stdout)["ok"] is True


def test_triggered_review_does_not_exempt_level_a_other_field_change(tmp_path, run_script):
    state = {
        "project_name": "strict-falsification",
        "steps": {}, "gates": {},
        "artifacts": {"real_results": {
            "path": "10_analysis/real_results/results.json",
            "validity": "valid",
            "verified_at": "2020-01-01T00:00:00Z",
        }},
    }
    project = _project(tmp_path, state=state)
    target = _record(
        run_script, project, field="caption", chosen="original caption", level="A",
        extra=("--falsify", "The caption is inconsistent with the figure."),
    )
    assert target.returncode == 0, target.stdout
    review = run_script(
        DECISION, "record", "--project-dir", str(project), "--source", "user",
        "--kind", "falsification_review", "--because", "d-0001",
        "--chosen", "triggered", "--rationale", "Observed inconsistency.",
    )
    assert review.returncode == 0, review.stdout
    changed = _record(
        run_script, project, field="primary_analysis", chosen="cox_model", level="B",
        step=11, extra=("--because", "d-0002"),
    )
    assert changed.returncode == 0, changed.stdout

    records = _read_jsonl(project / ".system" / "decisions.jsonl")
    records[0]["at"] = "2019-01-01T00:00:00Z"
    records[1]["at"] = "2020-01-02T00:00:00Z"
    records[2]["at"] = "2020-02-01T00:00:00Z"
    (project / ".system" / "decisions.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in records), encoding="utf-8",
    )

    checked = run_script(DECISION, "check", "--project-dir", str(project))
    assert checked.returncode == 2, checked.stdout
    assert "d-0003" in json.loads(checked.stdout)["decisions"]


def test_triggered_review_does_not_exempt_when_t0_is_unknown(tmp_path, run_script):
    state = {
        "project_name": "unknown-t0-falsification",
        "steps": {}, "gates": {},
        "artifacts": {"real_results": {
            "path": "10_analysis/real_results/results.json",
            "validity": "valid",
        }},
    }
    project = _project(tmp_path, state=state)
    target = _record(
        run_script, project, field="primary_analysis", chosen="cox_model", level="C",
        extra=("--falsify", "The primary model fails diagnostics."),
    )
    assert target.returncode == 0, target.stdout
    review = run_script(
        DECISION, "record", "--project-dir", str(project), "--source", "user",
        "--kind", "falsification_review", "--because", "d-0001",
        "--chosen", "triggered", "--rationale", "Diagnostics failed.",
    )
    assert review.returncode == 0, review.stdout
    changed = _record(
        run_script, project, field="primary_analysis", chosen="robust_cox", level="C",
        step=11, extra=("--because", "d-0002"),
    )
    assert changed.returncode == 0, changed.stdout

    checked = run_script(DECISION, "check", "--project-dir", str(project))
    assert checked.returncode == 2, checked.stdout
    payload = json.loads(checked.stdout)
    assert payload["reason"] == "t0_unknown"
    assert "d-0003" in payload["decisions"]


def test_falsification_review_validates_target_and_review_choice(tmp_path, run_script):
    project = _project(tmp_path)
    plain = _record(run_script, project, field="estimand", chosen="risk_difference")
    assert plain.returncode == 0
    bad_target = run_script(
        DECISION, "record", "--project-dir", str(project), "--source", "user",
        "--kind", "falsification_review", "--because", "d-0001",
        "--chosen", "held", "--rationale", "No trigger.",
    )
    assert bad_target.returncode == 1
    assert "with falsification" in json.loads(bad_target.stdout)["error"]

    target = _record(
        run_script, project, field="missingness", chosen="complete_case",
        extra=("--falsify", "missingness above 20%",),
    )
    assert target.returncode == 0
    bad_choice = run_script(
        DECISION, "record", "--project-dir", str(project), "--source", "user",
        "--kind", "falsification_review", "--because", "d-0002",
        "--chosen", "maybe", "--rationale", "Unclear.",
    )
    assert bad_choice.returncode == 1
    assert "held, triggered, or unclear" in json.loads(bad_choice.stdout)["error"]


def test_objection_response_validation_and_show_grouping(tmp_path, run_script):
    project = _project(tmp_path)
    first = _record(run_script, project, field="primary_outcome", chosen="mortality")
    second = _record(run_script, project, field="comparator", chosen="usual_care")
    assert first.returncode == second.returncode == 0

    invalid_choice = run_script(
        DECISION, "record", "--project-dir", str(project), "--step", "6",
        "--source", "user", "--kind", "objection_response", "--field", "reviewer_objection",
        "--chosen", "ignore", "--alternatives", "Concern", "--rationale", "Response",
        "--because", "d-0001",
    )
    assert invalid_choice.returncode == 1
    assert "rebut, accept_limitation, or change" in json.loads(invalid_choice.stdout)["error"]
    invalid_step = run_script(
        DECISION, "record", "--project-dir", str(project), "--step", "5",
        "--source", "user", "--kind", "objection_response", "--field", "reviewer_objection",
        "--chosen", "rebut", "--alternatives", "Concern", "--rationale", "Response",
        "--because", "d-0001",
    )
    assert invalid_step.returncode == 1
    assert "step must be 6 or 11" in json.loads(invalid_step.stdout)["error"]

    one = run_script(
        DECISION, "record", "--project-dir", str(project), "--step", "6",
        "--source", "user", "--kind", "objection_response", "--field", "reviewer_objection",
        "--chosen", "rebut", "--alternatives", "Outcome is too narrow.",
        "--rationale", "We report all-cause mortality.", "--because", "d-0001",
    )
    two = run_script(
        DECISION, "record", "--project-dir", str(project), "--step", "11",
        "--source", "user", "--kind", "objection_response", "--field", "reviewer_objection",
        "--chosen", "accept_limitation", "--alternatives", "Residual confounding.",
        "--rationale", "We added this limitation.", "--because", "d-0001",
        "--because", "d-0002",
    )
    assert one.returncode == two.returncode == 0

    shown = run_script(DECISION, "show", "--project-dir", str(project))
    assert shown.returncode == 0
    assert "### Objections" in shown.stdout
    assert "#### d-0001" in shown.stdout
    assert "#### d-0002" in shown.stdout
    assert "rebut: Outcome is too narrow. — We report all-cause mortality." in shown.stdout
    assert "accept_limitation: Residual confounding. — We added this limitation." in shown.stdout
