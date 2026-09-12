# Release process

Keep plugin source, generated Codex content and local validation in one release commit.

1. Update `.claude-plugin/plugin.json`, CHANGELOG and the executable support map.
2. Build with `python scripts/build_codex_skill.py`; then run it with `--check`.
3. Run the affected checks and the integration suite in the scoped Python/R environment.
   Record exact versions, outcomes and limitations; skipped optional backends do not count
   as verified methods. Re-run only changed or failed scopes after a passing full suite.
4. Run `git diff --check`, stage the reviewed source/generated files and commit.
   Confirm the commit tree contains the version and generated provenance, and the working
   tree is clean. Tagging follows the version commit when release publication is authorized.
5. Align the static download page with the chosen plugin release and validate its exact
   version against an explicit local manifest or an independently retrieved release version.
   A page-derived expected value is not an independent version check.
6. Push, tags, installed-skill replacement and production deployment are separate actions;
   execute them within the user's authorized scope. Keep local/published state distinct.
7. Verify published artifacts against their exact revision after publication. Deliver the
   source/evidence and commit identifiers through the user's iCloud Downloads folder.

For0.7.0, local verification was764 tests without skips, generated-package drift check,
independent reviews and three-case offline evaluator reproduction. Search coverage and
method inference limitations are in the two0.7.0 verification reports. Runtime libraries,
secrets, review XML and local execution caches are not source-commit contents.
