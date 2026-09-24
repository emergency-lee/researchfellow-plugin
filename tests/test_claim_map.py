"""claim_map.py — deterministic claim → evidence binding.

Pins the CLI JSON contract, fail-closed schema_version, unmapped heuristic,
and the duplicate-anchor rule (each occurrence is a distinct claim, document order).
"""

from __future__ import annotations

import json

import pytest

import claim_map as cm

SCRIPT = "claim_map.py"
EVIDENCE = "claimmap_unmapped_evidence.json"


def _run(run_script, manuscript, evidence, design=None, primary_anchor=None):
    args = ["--manuscript", str(manuscript), "--evidence", str(evidence)]
    if design is not None:
        args.extend(["--design", design])
    if primary_anchor is not None:
        args.extend(["--primary-anchor", primary_anchor])
    return run_script(SCRIPT, *args)


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _legacy_projection(report):
    """Remove K21 additions to pin the pre-existing output contract."""
    projected = {key: value for key, value in report.items() if key != "spin_summary"}
    projected["claims"] = [
        {
            key: value for key, value in claim.items()
            if key not in {"emphasis", "prespecified", "spin_flags"}
        }
        for claim in report["claims"]
    ]
    return projected


def test_1_normal_mapping_matches_expected_json(run_script, fixtures_dir):
    """(1) 정상 매핑 fixture → 기대 JSON과 diff 0."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_ok_manuscript.md",
        fixtures_dir / "claimmap_ok_evidence.json",
    )
    expected_path = fixtures_dir / "claimmap_ok_expected.json"
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert _legacy_projection(got) == _load(expected_path)
    # Table/figure name mention used to be status=verified. That was unsafe:
    # naming Table 2 does not compare result_cells. Those claims are unverified
    # until --results/--bindings match a numerical_render. Citation identity is
    # separate from scientific support.
    assert [c["status"] for c in got["claims"]] == [
        "unverified",
        "unverified",
        "citation_identity_ok",
    ]
    assert got["claims"][0]["numerical"]["status"] == "unbound"
    assert got["claims"][2]["citation_identity"] == "ok"
    assert got["claims"][2]["scientific_support"] == "not_assessed"
    assert got["unmapped"] == []
    assert "unverified_means" in got["diagnostics"]


def test_2_unknown_pmid_anchor_status(run_script, fixtures_dir):
    """(2) 고의 오인용 — missing PMID → unverified; mixed id → mismatch."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_badpmid_manuscript.md",
        fixtures_dir / "claimmap_badpmid_evidence.json",
    )
    expected_path = fixtures_dir / "claimmap_badpmid_expected.json"
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert _legacy_projection(got) == _load(expected_path)
    assert got["claims"][0]["anchor"] == {"kind": "text", "id": "99999999"}
    assert got["claims"][0]["status"] == "unverified"
    assert got["claims"][0]["sources"] == [
        {"type": "pmid", "id": "99999999", "verified": False},
    ]
    assert got["claims"][1]["status"] == "mismatch"
    assert got["claims"][1]["sources"][0]["verified"] is True
    assert got["claims"][1]["sources"][1]["verified"] is False


def test_3_unanchored_effect_estimate_is_unmapped(run_script, fixtures_dir):
    """(3) 앵커 없는 수치 주장 → unmapped에 잡힘."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_unmapped_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    expected_path = fixtures_dir / "claimmap_unmapped_expected.json"
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert _legacy_projection(got) == _load(expected_path)
    assert got["claims"] == []
    assert len(got["unmapped"]) == 1
    assert "OR" in got["unmapped"][0]["text"]
    assert "1.45" in got["unmapped"][0]["text"]


def test_4_duplicate_anchor_ids_are_deterministic(run_script, fixtures_dir):
    """(4) 같은 (kind, id) 중복 앵커 → 문서 순서대로 각각 별도 claim (명시 규칙)."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_dup_manuscript.md",
        fixtures_dir / "claimmap_dup_evidence.json",
    )
    expected_path = fixtures_dir / "claimmap_dup_expected.json"
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert _legacy_projection(got) == _load(expected_path)
    anchors = [c["anchor"] for c in got["claims"]]
    assert anchors == [
        {"kind": "table", "id": "2"},
        {"kind": "table", "id": "2"},
    ]
    assert got["claims"][0]["text"] != got["claims"][1]["text"]
    assert got["unmapped"] == []

    malformed = _run(
        run_script,
        fixtures_dir / "claimmap_malformed_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    assert malformed.returncode != 0
    assert "malformed claim anchor" in malformed.stderr
    assert "graph:1" in malformed.stderr


def test_5_schema_version_mismatch_is_fail_closed(run_script, fixtures_dir):
    """(5) schema_version 불일치 evidence → fail-closed 비-0 exit."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_unmapped_manuscript.md",
        fixtures_dir / "claimmap_schema_evidence.json",
    )
    assert proc.returncode != 0
    assert "schema_version mismatch" in proc.stderr
    # Do not echo the raw schema_version token (arbitrary values).


def test_unmapped_or_was_without_ci(run_script, fixtures_dir):
    """The crude OR was 1.45. (no CI) → unmapped."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_or_was_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"] == []
    assert any("OR was 1.45" in item["text"] for item in got["unmapped"])


def test_unmapped_ahr(run_script, fixtures_dir):
    """aHR=0.72 → unmapped."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_ahr_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"] == []
    assert any("aHR=0.72" in item["text"] for item in got["unmapped"])


def test_fake_table_anchor_is_unverified(run_script, fixtures_dir):
    """<!-- claim: table:999 --> with no Table 999 in the manuscript → unverified."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_fake_table_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert len(got["claims"]) == 1
    assert got["claims"][0]["anchor"] == {"kind": "table", "id": "999"}
    assert got["claims"][0]["status"] == "unverified"


def test_schema_version_integer_is_fail_closed(run_script, fixtures_dir):
    """evidence schema_version: 1 (JSON integer) → fail-closed, including map_claims."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_unmapped_manuscript.md",
        fixtures_dir / "claimmap_schema_int_evidence.json",
    )
    assert proc.returncode != 0
    assert "schema_version mismatch" in proc.stderr
    with pytest.raises(cm.ClaimMapError, match="schema_version mismatch"):
        cm.map_claims("# x\n", {"schema_version": 1, "papers": []})


def test_text_anchor_non_identifier_is_unverified(run_script, fixtures_dir):
    """text 앵커 비식별자 → unverified (not mismatch)."""
    proc = _run(
        run_script,
        fixtures_dir / "claimmap_text_nonid_manuscript.md",
        fixtures_dir / "claimmap_unmapped_evidence.json",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert len(got["claims"]) == 1
    assert got["claims"][0]["anchor"] == {"kind": "text", "id": "not-an-id"}
    assert got["claims"][0]["status"] == "unverified"


_EMPTY_EVIDENCE = {"schema_version": "1", "papers": []}


def test_malformed_ids_cannot_verify_even_when_in_evidence():
    """Syntactic junk in evidence.json must not become verified=true."""
    for bad in ("10.fake", "10.123", "10.1234", "10.123/foo", "10.1234567890/x"):
        report = cm.map_claims(
            f"Result <!-- claim: text:{bad} -->",
            {"schema_version": "1", "papers": [{"doi": bad, "pmid": bad}]},
        )
        assert report["claims"], bad
        claim = report["claims"][0]
        assert claim["status"] == "unverified", bad
        assert all(not src["verified"] for src in claim["sources"]), (bad, claim["sources"])
        assert cm.parse_identifier(bad) is None, bad


def test_valid_doi_forms_preserve_identity():
    ident = "10.1001/JAMA.2024.1234"
    assert cm.parse_identifier(ident) == ("doi", ident)
    assert cm.parse_identifier("https://doi.org/" + ident) == ("doi", ident)
    assert cm.parse_identifier("https://dx.doi.org/" + ident) == ("doi", ident)
    assert cm.parse_identifier("http://doi.org/" + ident) == ("doi", ident)
    assert cm.parse_identifier("doi:" + ident) == ("doi", ident)
    assert cm.parse_identifier("DOI: " + ident) == ("doi", ident)

    paren = "10.1234/foo(bar)"
    assert cm.parse_identifier(paren) == ("doi", paren)
    assert cm.parse_identifier(paren + ".") == ("doi", paren)
    assert cm.parse_identifier(paren + ").") == ("doi", paren)
    assert cm._normalize_doi(paren) == paren

    evidence = {
        "schema_version": "1",
        "papers": [{"doi": "https://doi.org/10.1001/jama.2024.1234"}],
    }
    report = cm.map_claims(
        f"Cite ({ident}). <!-- claim: text:{ident} -->",
        evidence,
    )
    claim = report["claims"][0]
    # sources[].verified remains local identifier identity. Claim status is
    # citation_identity_ok, not scientific verification.
    assert claim["status"] == "citation_identity_ok"
    assert claim["citation_identity"] == "ok"
    assert claim["scientific_support"] == "not_assessed"
    doi_src = [s for s in claim["sources"] if s["type"] == "doi"]
    assert doi_src[0]["id"] == ident
    assert doi_src[0]["verified"] is True


def test_pmid_numeric_behavior_preserved():
    assert cm.parse_identifier("123") == ("pmid", "123")
    assert cm.parse_identifier("38812345") == ("pmid", "38812345")
    assert cm.parse_identifier("PMID:38812345") == ("pmid", "38812345")
    report = cm.map_claims(
        "n=1 <!-- claim: text:123 -->",
        {"schema_version": "1", "papers": [{"pmid": "123"}]},
    )
    assert report["claims"][0]["status"] == "citation_identity_ok"
    assert report["claims"][0]["citation_identity"] == "ok"
    assert report["claims"][0]["sources"] == [
        {"type": "pmid", "id": "123", "verified": True},
    ]


def test_signed_estimates_unmapped_without_anchor():
    cases = [
        "SMD = -0.45.",
        "RD = \u22120.2.",
        "SMD = .5.",
        "HR = +1.2e-3.",
        "OR = 1.2e-3",
        "95% CI -0.2 to 0.3",
        "SMD = -.5",
    ]
    for text in cases:
        assert cm.EFFECT_RE.search(text), text
        report = cm.map_claims(text, _EMPTY_EVIDENCE)
        assert report["claims"] == [], text
        assert report["unmapped"], text
        assert report["unmapped"][0]["text"] == text
        assert "not bound" in report["unmapped"][0]["reason"]


def test_anchored_estimates_remain_mapped():
    manuscript = (
        "The SMD = -0.45.\n"
        "<!-- claim: table:2 -->\n"
        "\n"
        "RD = \u22120.2.\n"
        "<!-- claim: table:2 -->\n"
        "\n"
        "**Table 2.** Results.\n"
    )
    report = cm.map_claims(manuscript, _EMPTY_EVIDENCE)
    assert report["unmapped"] == []
    # Anchored but unbound numbers: mapped to a claim, not verified.
    assert [c["status"] for c in report["claims"]] == ["unverified", "unverified"]
    assert [c["numerical"]["status"] for c in report["claims"]] == ["unbound", "unbound"]
    assert [c["text"] for c in report["claims"]] == [
        "The SMD = -0.45.",
        "RD = \u22120.2.",
    ]


def test_duplicate_anchor_output_preserves_manuscript_order():
    manuscript = (
        "First SMD = -0.45.\n"
        "<!-- claim: table:2 -->\n"
        "\n"
        "Second SMD = .5.\n"
        "<!-- claim: table:2 -->\n"
        "\n"
        "Table 2. Results.\n"
    )
    report = cm.map_claims(manuscript, _EMPTY_EVIDENCE)
    assert [c["anchor"] for c in report["claims"]] == [
        {"kind": "table", "id": "2"},
        {"kind": "table", "id": "2"},
    ]
    assert [c["text"] for c in report["claims"]] == [
        "First SMD = -0.45.",
        "Second SMD = .5.",
    ]
    assert report["unmapped"] == []


def test_effect_word_boundaries_skip_unrelated_prose():
    for text in (
        "STANDARD = 1.0",
        "The ASMD value is unrelated",
        "ORDER 5 was submitted.",
        "HR department 12",
    ):
        assert cm.EFFECT_RE.search(text) is None, text
        report = cm.map_claims(text, _EMPTY_EVIDENCE)
        assert report["unmapped"] == [], text


def test_headline_not_prespecified_flag_and_anchor_attributes(run_script, fixtures_dir, tmp_path):
    manuscript = tmp_path / "headline.md"
    manuscript.write_text(
        "## Abstract\nEstimate was 0.72.\n"
        "<!-- claim: table:2 #main-result emphasis=headline prespecified=no -->\n",
        encoding="utf-8",
    )
    proc = _run(
        run_script, manuscript, fixtures_dir / EVIDENCE,
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    claim = got["claims"][0]
    assert claim["claim_id"] == "main-result"
    assert claim["emphasis"] == "headline"
    assert claim["prespecified"] == "no"
    assert claim["spin_flags"] == ["headline_not_prespecified"]
    assert got["spin_summary"]["headline_not_prespecified"] == 1

    manuscript.write_text(
        "## Abstract\nEstimate was 0.72.\n"
        "<!-- claim: table:2 emphasis=headline prespecified=yes -->\n",
        encoding="utf-8",
    )
    proc = _run(run_script, manuscript, fixtures_dir / EVIDENCE)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["spin_flags"] == []
    assert got["spin_summary"]["headline_not_prespecified"] == 0


def test_primary_anchor_not_headlined_flag_and_negative(run_script, fixtures_dir, tmp_path):
    manuscript = tmp_path / "primary.md"
    manuscript.write_text(
        "## Conclusion\nPrimary estimate was 0.72.\n"
        "<!-- claim: table:2 emphasis=supporting prespecified=yes -->\n",
        encoding="utf-8",
    )
    proc = _run(
        run_script, manuscript, fixtures_dir / EVIDENCE, primary_anchor="table:2",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["spin_flags"] == ["primary_not_headlined"]
    assert got["spin_summary"]["primary_not_headlined"] == 1

    manuscript.write_text(
        "## Conclusion\nPrimary estimate was 0.72.\n"
        "<!-- claim: table:2 emphasis=headline prespecified=yes -->\n",
        encoding="utf-8",
    )
    proc = _run(
        run_script, manuscript, fixtures_dir / EVIDENCE, primary_anchor="table:2",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["spin_flags"] == []
    assert got["spin_summary"]["primary_not_headlined"] == 0


def test_causal_language_design_and_sentence_scope(run_script, fixtures_dir, tmp_path):
    manuscript = tmp_path / "causal.md"
    manuscript.write_text(
        "## Results\nThe intervention reduced readmission.\n"
        "<!-- claim: table:2 -->\n"
        "The estimate was 0.72.\n"
        "<!-- claim: table:3 -->\n",
        encoding="utf-8",
    )
    proc = _run(run_script, manuscript, fixtures_dir / EVIDENCE)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["spin_flags"] == ["causal_language"]
    # A neighboring causal sentence must not flag the sentence bound to table 3.
    assert got["claims"][1]["spin_flags"] == []
    assert got["spin_summary"]["causal_language"] == 1

    proc = _run(
        run_script, manuscript, fixtures_dir / EVIDENCE, design="causal",
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["claims"][0]["spin_flags"] == []


def test_causal_lexicon_boundaries_and_headline_flag_apply_in_any_section(run_script, fixtures_dir, tmp_path):
    manuscript = tmp_path / "lexicon-boundaries.md"
    manuscript.write_text(
        "## Methods\n"
        "We adjusted to prevent confounding; the exposure was associated with the outcome.\n"
        "<!-- claim: text:1 -->\n"
        "## Results\n"
        "고유발현은 노출과 연관되었다.\n<!-- claim: text:2 -->\n"
        "비예방적 항생제는 결과와 연관되었다.\n<!-- claim: text:3 -->\n"
        "The lower bound of the CI was 0.72.\n<!-- claim: text:4 -->\n"
        "## Discussion\n"
        "The estimate was 0.72.\n"
        "<!-- claim: text:5 emphasis=headline prespecified=no -->\n",
        encoding="utf-8",
    )

    proc = _run(run_script, manuscript, fixtures_dir / EVIDENCE)

    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert [claim["spin_flags"] for claim in got["claims"]] == [
        [], [], [], [], ["headline_not_prespecified"],
    ]
    assert got["spin_summary"]["causal_language"] == 0
    assert got["spin_summary"]["headline_not_prespecified"] == 1


@pytest.mark.parametrize("sentence", [
    "the lower bound of the CI",
    "the lower limit of the interval",
    "the lower quartile of the sample",
    "the lower confidence limit",
    "to prevent bias",
    "The adjustment prevented bias in the primary model.",
    "This method prevents confounding in the estimates.",
    "Preventing bias was a design goal.",
    "We adjusted to prevent confounding; the exposure was associated with the outcome.",
])
def test_causal_lexicon_excludes_noncausal_phrases(sentence):
    assert cm._contains_causal_language(sentence) is False


def test_causal_lexicon_still_flags_other_causal_verb_after_prevent_phrase():
    assert cm._contains_causal_language("We prevented bias and reduced risk.") is True


@pytest.mark.parametrize("token", [
    "reduce", "reduced", "reduces", "prevent", "prevented", "prevents",
    "cause", "caused", "causes", "improve", "improved", "improves",
    "led to", "lower", "lowers", "lowered", "effect of", "protective",
    "감소시", "예방했", "예방하였", "예방한다", "예방 효과", "예방효과",
    "유발했", "유발하였", "유발한다", "유발하는", "개선시", "효과가 있", "낮추",
])
def test_causal_lexicon_matches_declared_tokens(token):
    assert cm._contains_causal_language(f"{token} the outcome") is True


def test_primary_anchor_missing_is_document_flag(run_script, fixtures_dir, tmp_path):
    manuscript = tmp_path / "missing-primary-anchor.md"
    manuscript.write_text(
        "The primary estimate was 0.72.\n<!-- claim: table:3 -->\n",
        encoding="utf-8",
    )

    proc = _run(
        run_script, manuscript, fixtures_dir / EVIDENCE, primary_anchor="table:2",
    )

    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    assert got["document_flags"] == ["primary_anchor_missing"]
    assert got["spin_summary"]["primary_anchor_missing"] == 1
    assert got["spin_summary"]["causal_language"] == 0


@pytest.mark.parametrize(
    "heading",
    ["# Abstract", "## 초록", "### Conclusion", "#### Conclusions", "###### 결론"],
)
def test_emphasis_unset_tracks_markdown_heading_sections(heading):
    manuscript = f"{heading}\nEstimate was 0.72.\n<!-- claim: table:2 -->\n"
    report = cm.map_claims(manuscript, _EMPTY_EVIDENCE)
    claim = report["claims"][0]
    assert claim["emphasis"] is None
    assert claim["prespecified"] is None
    assert claim["spin_flags"] == ["emphasis_unset"]
    assert report["spin_summary"]["emphasis_unset"] == 1


def test_old_anchor_outside_emphasis_sections_has_nulls_and_no_emphasis_flags():
    manuscript = "### Methods\nEstimate was 0.72.\n<!-- claim: table:2 -->\n"
    report = cm.map_claims(manuscript, _EMPTY_EVIDENCE)
    claim = report["claims"][0]
    assert claim["emphasis"] is None
    assert claim["prespecified"] is None
    assert claim["spin_flags"] == []
    assert report["spin_summary"] == {
        "headline_not_prespecified": 0,
        "primary_not_headlined": 0,
        "causal_language": 0,
        "emphasis_unset": 0,
    }


def test_nested_heading_remains_inside_abstract_section():
    manuscript = (
        "# Abstract\n"
        "## Methods\n"
        "Estimate was 0.72.\n<!-- claim: table:2 -->\n"
        "# Results\n"
    )
    report = cm.map_claims(manuscript, _EMPTY_EVIDENCE)
    assert report["claims"][0]["spin_flags"] == ["emphasis_unset"]


def test_malformed_emphasis_attribute_fails_closed():
    with pytest.raises(cm.ClaimMapError, match="malformed claim anchor"):
        cm.map_claims(
            "Estimate was 0.72. <!-- claim: table:2 emphasis=primary -->",
            _EMPTY_EVIDENCE,
        )
