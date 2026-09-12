#!/usr/bin/env python3
"""Reporting-checklist coverage mapper (FREE integrity guardrail).

Selects the design-appropriate reporting guideline(s), then does a DETERMINISTIC,
section-scoped coverage pass over a manuscript draft. This is a *candidate
screen for manual review*, not certification, quality scoring, or official
compliance.

Design -> guidelines:
    cohort | case_control | cross_sectional  -> STROBE (+ RECORD if routinely-collected)
    prediction                               -> TRIPOD+AI (TRIPOD 2015 JSON is legacy)

Usage:
    python3 checklist_map.py --design cohort --manuscript manuscript.md \
        --output .research/checklist-report.json [--routinely-collected]

Exit codes:
    0  no REQUIRED items missing/partial
    2  at least one required reporting item is missing or partial
    1  input error
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from typing import Any, Dict, List, Tuple

CHECKLIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "checklists")

DESIGN_GUIDELINES = {
    "cohort": ["strobe"],
    "case_control": ["strobe"],
    "cross_sectional": ["strobe"],
    "prediction": ["tripod_ai"],
}

# Phrases that imply routinely-collected data and so pull in the RECORD extension.
# Matched on word boundaries and kept specific — bare "claims" is avoided because
# it collides with "numeric claims" etc. (data-source claims are "claims data").
ROUTINELY_COLLECTED_HINTS = (
    "electronic health record", "ehr", "claims data", "claims database",
    "insurance claims", "registry", "registries", "administrative data",
    "administrative database", "routinely collected", "icd-9", "icd-10",
    "icd code", "atc code",
)

HEADER_RE = re.compile(r"^(#{1,6})\s*(.+?)\s*$", re.MULTILINE)

BUCKET_ALIASES = (
    ("abstract", ("abstract", "summary")),
    ("introduction", ("introduction", "background", "rationale", "objective")),
    ("methods", ("method", "material", "statistical analys")),
    ("results", ("result", "findings")),
    ("discussion", ("discussion", "limitation", "interpretation", "generali")),
    ("other", ("funding", "acknowledg", "conflict", "data avail", "supplement", "other information")),
)

VERDICT = "candidate_manual_review"
NOTE = (
    "Automated result is a candidate for manual review, NOT certification of "
    "reporting compliance or scientific adequacy. Hits are content availability "
    "in the relevant section, not adequacy of that content. Empty headings are "
    "not coverage. AUC/c-statistic is discrimination, not calibration."
)


def _mentions_routinely_collected(text_lc: str) -> bool:
    return any(re.search(r"\b" + re.escape(h) + r"\b", text_lc) for h in ROUTINELY_COLLECTED_HINTS)


def _strip_comments(text: str) -> str:
    """Remove HTML comments before scanning.

    The manuscript template embeds `<!-- REPORTING: ... -->` anchors that contain
    reporting keywords. Those must NOT count as coverage — otherwise an unfilled
    template would score as fully reported. Coverage is judged on authored prose
    only.
    """
    return re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)


def _load_checklist(name: str) -> Dict[str, Any]:
    path = os.path.join(CHECKLIST_DIR, f"{name}.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _header_bucket(header: str) -> str:
    h = header.strip().lower()
    for bucket, aliases in BUCKET_ALIASES:
        if any(alias in h for alias in aliases):
            return bucket
    return "other"


def split_sections(manuscript: str) -> Dict[str, str]:
    """Map canonical buckets to authored body text (headers excluded except title).

    Title content is the first ATX heading's own text. Other buckets use the
    body under matching headers, not the heading line — so `## Limitations`
    with an empty body is not coverage.
    """
    buckets: Dict[str, List[str]] = {
        "title": [],
        "abstract": [],
        "introduction": [],
        "methods": [],
        "results": [],
        "discussion": [],
        "other": [],
        "_all_bodies": [],
    }
    matches = list(HEADER_RE.finditer(manuscript))
    if not matches:
        body = manuscript.strip()
        if body:
            buckets["_all_bodies"].append(body)
        return {k: "\n".join(v).strip() for k, v in buckets.items()}

    first = matches[0]
    if first.group(1) == "#":
        buckets["title"].append(first.group(2).strip())
    preamble = manuscript[: first.start()].strip()
    if preamble:
        buckets["_all_bodies"].append(preamble)

    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(manuscript)
        body = manuscript[start:end].strip()
        header = match.group(2).strip()
        bucket = _header_bucket(header)
        if match.group(1) == "#" and i == 0:
            # H1 already stored as title; if it is also a named section, keep body.
            if bucket != "other" or _header_bucket(header) == "other":
                if bucket == "other" and i == 0:
                    pass
        if body:
            buckets[bucket].append(body)
            buckets["_all_bodies"].append(body)
        elif bucket == "title" and match.group(1) == "#":
            pass
    return {k: "\n".join(v).strip() for k, v in buckets.items()}


def _section_headers(manuscript: str) -> List[str]:
    """Lowercased markdown header texts (presence only; not coverage)."""
    return [m.group(2).strip().lower() for m in HEADER_RE.finditer(manuscript)]


def _scope_text(item: Dict[str, Any], sections: Dict[str, str]) -> str:
    scope = (item.get("match_scope") or item.get("section") or "").strip().lower()
    mapping = {
        "title": "title",
        "title_or_abstract": None,
        "abstract": "abstract",
        "introduction": "introduction",
        "methods": "methods",
        "results": "results",
        "discussion": "discussion",
        "other": "other",
        "document": "_all_bodies",
    }
    if scope in ("title and abstract", "title/abstract", "title_or_abstract"):
        return "\n".join(x for x in (sections.get("title"), sections.get("abstract")) if x)
    if scope in mapping:
        key = mapping[scope]
        if key is None:
            return "\n".join(x for x in (sections.get("title"), sections.get("abstract")) if x)
        return sections.get(key, "")
    # Fall back: named STROBE-style section.
    for bucket in ("abstract", "introduction", "methods", "results", "discussion", "other", "title"):
        if scope == bucket:
            return sections.get(bucket, "")
    return sections.get("_all_bodies", "")


def _hits(needles: List[str], text_lc: str) -> bool:
    return any(n and n.lower() in text_lc for n in needles)


def _item_status(item: Dict[str, Any], sections: Dict[str, str], headers: List[str]) -> Tuple[str, str]:
    """Return (status, availability_note).

    candidate — section-scoped content hits every required group
    partial   — some but not all required groups (e.g. AUC without calibration)
    missing   — no required content in scope (empty heading is missing)
    """
    scoped = _scope_text(item, sections)
    scoped_lc = scoped.lower()
    groups = item.get("require_groups")
    anchors = [a.lower() for a in item.get("anchors", []) if a]

    if groups:
        group_hits = []
        for group in groups:
            needles = [str(n).lower() for n in group if n]
            group_hits.append(_hits(needles, scoped_lc))
        if all(group_hits) and group_hits:
            return "candidate", "content_available"
        if any(group_hits):
            return "partial", "content_available_incomplete"
        return "missing", "content_absent"
    if anchors and _hits(anchors, scoped_lc):
        return "candidate", "content_available"
    return "missing", "content_absent"


def screen(manuscript: str, guideline_names: List[str]) -> Dict[str, Any]:
    authored = _strip_comments(manuscript)
    sections = split_sections(authored)
    headers = _section_headers(authored)

    guidelines_out: List[Dict[str, Any]] = []
    required_missing: List[str] = []
    candidate = partial = missing = 0

    for name in guideline_names:
        cl = _load_checklist(name)
        item_reports = []
        for item in cl["items"]:
            status, availability = _item_status(item, sections, headers)
            if status == "candidate":
                candidate += 1
            elif status == "partial":
                partial += 1
            else:
                missing += 1
            if item.get("required") and status != "candidate":
                required_missing.append(item["id"])
            item_reports.append({
                "id": item["id"],
                "label": item["label"],
                "section": item.get("section"),
                "required": bool(item.get("required")),
                "status": status,
                "content_availability": availability,
                "adequacy": "not_assessed",
            })
        guidelines_out.append({
            "guideline": cl["guideline"],
            "version": cl.get("version"),
            "legacy": bool(cl.get("legacy")),
            "extraction_status": cl.get("extraction_status", "unknown"),
            "citation": cl.get("citation"),
            "items": item_reports,
        })

    total = candidate + partial + missing
    return {
        "guidelines": guidelines_out,
        "summary": {
            "total_items": total,
            "candidate": candidate,
            "partial": partial,
            "missing": missing,
            "covered": candidate,  # alias; not certification
            "unclear": partial,
            "required_missing": required_missing,
            "content_availability": (
                "candidate/partial count local section text, not adequacy"
            ),
            "adequacy": "not_assessed",
        },
        "verdict": VERDICT,
        "not_certification": True,
        "note": NOTE,
        "generated_at": datetime.now().isoformat(),
    }


def select_guidelines(design: str, manuscript: str, routinely_collected: bool) -> List[str]:
    names = list(DESIGN_GUIDELINES.get(design, []))
    is_rc = routinely_collected or _mentions_routinely_collected(_strip_comments(manuscript).lower())
    if is_rc and "strobe" in names:
        names.append("record")
    return names


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Map a manuscript against a reporting checklist (candidate screen, not certification)"
    )
    parser.add_argument("--design", required=True, choices=sorted(DESIGN_GUIDELINES))
    parser.add_argument("--manuscript", required=True, help="Path to manuscript markdown")
    parser.add_argument("--output", required=True, help="Output path for checklist report JSON")
    parser.add_argument("--routinely-collected", action="store_true",
                        help="Force the RECORD extension (auto-detected from EMR/claims wording otherwise)")
    args = parser.parse_args()

    if not os.path.exists(args.manuscript):
        print(f"ERROR: manuscript not found: {args.manuscript}", file=sys.stderr)
        sys.exit(1)

    with open(args.manuscript, encoding="utf-8") as f:
        manuscript = f.read()

    guideline_names = select_guidelines(args.design, manuscript, args.routinely_collected)
    if not guideline_names:
        print(f"ERROR: no checklist for design '{args.design}'", file=sys.stderr)
        sys.exit(1)

    report = screen(manuscript, guideline_names)
    report["design"] = args.design
    report["guidelines_applied"] = [g["guideline"] for g in report["guidelines"]]

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    s = report["summary"]
    print(
        f"Checklist candidate/manual_review "
        f"({', '.join(report['guidelines_applied'])}, design={args.design}) — NOT certification:"
    )
    print(
        f"  candidate={s['candidate']} partial={s['partial']} "
        f"missing={s['missing']} / {s['total_items']}"
    )
    if s["required_missing"]:
        print(f"  REQUIRED items needing attention: {', '.join(s['required_missing'])}")
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
