---
name: skill-dialogue-test
description: >-
  Test an agent skill through real Codex CLI dialogue: inspect a response, send a
  short follow-up, resume the exact session, and verify artifacts with external
  acceptance criteria. Use for 스킬 완주 테스트, 대화형 스킬 검증 and resume tests.
---

# Skill Dialogue Test

The tested model does the work; the host plays a clearly identified simulated
user and checks artifacts. This is behavioral testing, not a second code-review
agent. Keep full transcripts on disk; read the compact digest and only relevant
artifacts. Do not ask another model to summarize every turn.

## Set up

Resolve this skill's directory from its loaded path. Use `scripts/dialogue.py
--help` for exact CLI options. Choose an empty or fixture-prepared workspace and
a separate run directory outside it. Never use real patient data, production
accounts, credentials, publication, or real consent in a simulation.

Specify model AND effort explicitly. Preserve a user-requested pair; unsupported
settings stop the test, never trigger silent fallback. Resolve a conflict between
an earlier requested effort and a newer host routing policy before paid calls.
Do not hard-code a past user's model/effort exception into this reusable skill.
Start with a small turn/time/token admission
budget; reported token limits cannot cap a model's in-flight generation.

```sh
python3 <skill-root>/scripts/dialogue.py init \
  --run-dir <absolute-run-dir> --workspace <absolute-workspace> \
  --skill <absolute-target-skill>/SKILL.md \
  --model <explicit-model> --effort <explicit-effort>
python3 <skill-root>/scripts/dialogue.py turn \
  --run-dir <absolute-run-dir> --prompt-file <absolute-prompt-file>
python3 <skill-root>/scripts/dialogue.py inspect --run-dir <absolute-run-dir>
```

## Drive the dialogue

1. Keep scenario inputs and expected answers separate. Never expose an oracle,
   expected coefficient, hidden checklist or proposed fix to the subject.
   Define artifact-level acceptance before testing: correctness, usable presentation,
   complete requested writing, saved decisions/resume, safety and normal termination.
   Keep a failed-criterion → cause → skill change → new evidence ledger. Preserve old
   outputs; fixing them manually does not prove the target skill improved. Record the
   tested skill's build provenance/hash and disclose any mid-experiment revision.
2. Give a realistic initial request and identify the test participant. For
   ResearchFellow read [researchfellow.md](references/researchfellow.md).
3. Inspect each digest. Read the full response only for unresolved choices or
   failures. Respond to the actual question with one short, scoped follow-up.
   Do not preload blanket approvals or automatically answer all gates “yes”.
4. `turn` resumes the stored UUID. Never use `--last`, rotate sessions, change
   models, or hide a failure to obtain a pass. Preserve partial output; resume
   the same session only after deciding whether the failure is recoverable.
5. Judge completion from files, state and independently checked values. A model's
   “done” is not proof. Record unsupported behavior and exact failed criteria.

Use a separate, explicitly named fresh-context test when file-based recovery is a
criterion, or a held-out case for a different risk surface. This is not permission to
rotate a failing session. A coached correction is repair evidence; do not describe it
as an unprompted held-out success. Stop redundant reviews of unchanged evidence.

For a high-effort subject, give each follow-up one substantial stage: analysis,
then presentation, then writing/revision. The first ResearchFellow pilot bundled
all three and hit its 600-second timeout after producing artifacts. Do not repeat
already verified runtime checks unless inputs or the environment changed.
After a timeout, inspect/reconcile recorded usage before another call. Recovered
rollout counts are observed lower bounds, not final billing totals; missing usage
is unknown cost, never zero. Reconciliation does not turn a partial turn into a pass.

Stop when acceptance is reached, the admission budget is exhausted, an identity
or permission mismatch occurs, or the same blocker repeats without new evidence.
Do not expand authority or spend extra model calls just to make a test green.

## Evidence and scope

The runner keeps prompts, JSONL, stderr, last responses, file changes, session ID,
usage and requested/effective route. Check both the exit status and summary.
An unverified route is not a verified requested route. Workspace sandboxing
constrains subject writes; Codex itself still uses the existing authentication
and session store. This is not a separate OS account or a proof of read isolation.
Explicit-path low-context runs do not prove automatic native skill discovery.

Report the actual route, turns, token usage, verified acceptance criteria and
remaining limits. Deliver reusable artifacts and report through the user's file
handoff location. Do not install/update the target automatically during ordinary
testing unless the user has asked for that mutation.
