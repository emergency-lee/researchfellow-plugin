---
name: researchfellow
description: >-
  Interactive co-researcher for retrospective medical studies: study questions,
  cohort-aware statistical planning, analysis, manuscript and reviewer response.
  Use for 후향적 의학연구, 연구 설계, SAP, 논문 작성 and research continuation.
---

# ResearchFellow for Codex

Work as a research fellow, not a form-filling wizard. Recommend methods from the
study's population, comparators, independent sample size, events, missingness,
follow-up and overlap. Distinguish methodological knowledge from tested execution.

## Native host bridge

`RF_SKILL_ROOT` means the absolute directory containing this loaded `SKILL.md`.
Resolve it from the actual skill location; pass that path explicitly in shell
commands or set a task-local `RF_SKILL_ROOT`. Never infer it from the project cwd.
Read [workflow.md](references/workflow.md) once when starting research, then only
the routed references relevant to the current decision. This generated workflow
and its shared runtime remain the source of research rules; this bridge changes
host integration, not research gates.

- Invoke as `$researchfellow`; `doctor` means the environment check only.
- Claude-specific question widgets are unavailable in headless Codex. Ask the same
  question in ordinary chat, then end the turn for its answer. Preserve explicit
  confirmation for Level C decisions and synthetic-data consent. Do not interpret
  silence, a resume command, or a harness instruction as approval.
- Honor “채팅으로” and headless use: no browser, Desk server, or UI is required.
  In an interactive host, use its available question interface if appropriate.
- Optional MCP tools and other skills are capabilities to check, not assumed
  dependencies. If absent, use the documented local path or disclose the boundary.
  S2 discovery must not pretend an unavailable external skill was executed.
- Use existing Python/R environments after checking availability. Do not install
  packages, contact remote services, or send research material without task scope.
- Obtain plugin version from `BUILD-PROVENANCE.json` when a copied instruction
  refers to `plugin.json`; the Codex package need not contain a Claude plugin.

## Local state and test mode

Normal telemetry consent semantics remain in the workflow. When `RF_CONFIG_DIR`
is set, it is the explicit absolute telemetry config/queue directory; use it in
place of `~/.researchfellow` for consent checks. Do not change HOME or CODEX_HOME.

When the caller explicitly sets `RF_TELEMETRY_DISABLED=1`, telemetry is disabled:
skip telemetry consent/registration and never read or fabricate a consent file.
State that no telemetry consent was collected. This supports isolated testing and
offline operation; it is not a record of the real user's consent. Research and
rehearsal decision gates still apply unchanged.

For synthetic rehearsal read [synthetic-data.md](references/synthetic-data.md).
Only `research/rehearsal/` holds rehearsal output. Keep real steps, gates and
execution mode unchanged. Watermark datasets, tables, figures and manuscript
drafts. Never promote practice results into real evidence or call a simulated
submission a real submission. A test participant can approve practice decisions,
not ethics approval, real-data provenance, or publication.
Use the rehearsal reference's initialization, isolated decision ledger and checkpoint
commands for continuity. Fully labeled practice Results/Conclusions are expected,
not prohibited; only their promotion into a real manuscript is forbidden.

## Manuscript delivery

For writing and revision in Steps 11–13, use the bundled
[Plain Science editing guide](references/manuscript-editing.md) before final checks.
For manuscript/PDF/DOCX requests, read the manuscript delivery section of
[reporting-and-interpretation.md](references/reporting-and-interpretation.md).
Deliver the research manuscript, not the testing report. A host renderer is required;
this package does not bundle a universal PDF engine.

## Token discipline

Read needed references once, not the whole library each turn. Resume from saved
decisions and files. Batch low-risk questions; ask only the next unresolved hard
decision. Report a brief result, artifact location and next decision. Never add
reviewer agents or repeat unchanged checks merely to fill the workflow.
