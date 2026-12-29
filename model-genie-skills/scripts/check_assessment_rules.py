#!/usr/bin/env python3
"""Check the domain-model-assessment grading rules, report text, and dataset guard.

Stdlib only. Reads markdown and JSON text. It does not import any app code.

What it checks:
  - The letter table in source-to-target-mapping.md is parsed from the table rows. Its rules are
    checked against the expected rule text.
  - Grading cases (examples/assess-grading-fixtures/cases.json) are evaluated. The letter for a
    Full gate comes from the thresholds parsed out of the letter table, not from a hard-coded rule.
    The gate semantics (PC, FK partial, NULL_SOURCE, proxy-only, orphans) are the rubric's text, and
    the rubric's sentences are asserted below.
  - Text assertions for the Full and Partial gate sentences, the PC / FK_ORPHAN / NULL definitions,
    the Blocked clause parity between Critical Rule 5 and the rubric, the excluded-system post-decision
    state, and the Full + Rework rule.
  - Banned phrases, tolerant of small variants (regex).
  - Completion Self-Audit items 1 to 19 present with no gaps, and the wording of items 10, 11, 15, 17.
  - The grade-line format, with its PC clause, in the rubric, Critical Rule 5 and the S2T template.
  - The truncation rule is deterministic.
  - gap_type is PARTIAL_POPULATION (uppercase) in the skill, the fixtures and the CHANGELOG.
  - The dataset guard: 0 occurrences of the guard list in skills/domain-model-assessment/, empty allowlist.
  - Optional --app-prompt: the letter rows, the grade-line template (with Structure and PC clauses)
    and the decision block (Resolve via) in the app's assess_prompt.md. This is expected to FAIL until
    the app PR updates assess_prompt.md. It is not a gate for this change.

Usage:
  python3 -I scripts/check_assessment_rules.py
  python3 -I scripts/check_assessment_rules.py --root /path/to/model-genie-skills
  python3 -I scripts/check_assessment_rules.py --app-prompt /path/to/assess_prompt.md   (expected to fail until the app PR)

Exit status: 0 when every check passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = SCRIPT_DIR.parent

# Dataset guard (design section 2.3, extended for the customer names named in review).
# Case-insensitive. Entries in GUARD_WORDS match whole words only.
GUARD_SUBSTRINGS = [
    "ridgeline", "kansas", "ccb", "cc&b", "sap_isu", "meter_to_cash", "lockbox", "itron",
    "meridian", "orcy", "fieldlink", "componentmaster", "zmig", "greenchoice", "acuity",
    "mvm_ecm", "sales-order", "sales_order", "windchill", "bridgestone", "mazda",
]
GUARD_WORDS = ["EBS", "DFF", "o9", "ball"]
GUARD_ALLOWLIST: list[str] = []  # must stay empty

EXPECTED_LETTER_RULES = {
    "A": "Gate Full and enrichment_pct ≥ 75%",
    "B": "Gate Full and 25% ≤ enrichment_pct < 75%",
    "C": "Gate Full and enrichment_pct < 25%",
    "D": "Gate Partial. At least one Core column is unsourced for the full population, including PC columns",
    "F": "Gate Blocked",
}

# Clauses that must read the same in Critical Rule 5 and in the rubric's Blocked section.
BLOCKED_CLAUSES = [
    "the natural key has no source",
    "the only source is a proxy for a different process (step 2.7 (g))",
    "a filter column the mapping needs is absent (step 2.7 (f))",
]

BANNED_PATTERNS = [
    r"Partial\s+(with|having)\s+(every|all)\s+Core",
    r"Partial\s+(can\s+be\s+)?(triggered|caused)\s+by\s+an?\s+Enrichment",
    r"wholly\s+unsourced",
]

GRADE_LINE_PC = "sourced · PC:".lower()


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []

    def check(self, ok: bool, label: str, detail: str = "") -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" :: {detail}" if detail and not ok else ""))
        if not ok:
            self.failures.append(label)


def norm(text: str) -> str:
    """Whitespace collapsed and lowercased, for phrase matching only. Tables are parsed from raw lines."""
    return re.sub(r"\s+", " ", text).lower()


def section(text: str, start: str, end: str) -> str:
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find(end, i + len(start))
    return text[i:j] if j > i else text[i:]


def parse_letter_table(raw: str) -> dict[str, str]:
    """Return {letter: rule text} from the '| Letter | Rule |' table."""
    lines = raw.splitlines()
    rows: dict[str, str] = {}
    in_table = False
    for line in lines:
        if re.match(r"\|\s*Letter\s*\|\s*Rule\s*\|", line):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 2 and re.fullmatch(r"[A-F]", cells[0]):
                rows[cells[0]] = cells[1]
    return rows


def parse_self_audit(raw: str) -> dict[int, str]:
    """Return {item number: row text} for the Completion Self-Audit table."""
    rows: dict[int, str] = {}
    start = raw.find("#### Phase 5 → 6 Completion Self-Audit")
    end = raw.find("Deviation escape-hatch surfacing", start)
    if start < 0 or end < 0:
        return rows
    for line in raw[start:end].splitlines():
        m = re.match(r"\|\s*(\d+)\s*\|", line)
        if m:
            rows[int(m.group(1))] = line
    return rows


def thresholds_from_letters(rules: dict[str, str]) -> tuple[float, float] | None:
    """Parse the enrichment_pct cut-offs for A and B from the letter table (percent, as numbers)."""
    a = re.search(r"enrichment_pct\s*≥\s*(\d+)%", rules.get("A", ""))
    b = re.search(r"(\d+)%\s*≤\s*enrichment_pct\s*<\s*(\d+)%", rules.get("B", ""))
    if not a or not b:
        return None
    return float(a.group(1)), float(b.group(1))


def evaluate_case(case: dict, rules: dict[str, str]) -> tuple[str, str]:
    """Gate and letter for one case. The Full letter cut-offs come from the parsed letter table."""
    if case["natural_key"] in ("none", "proxy_only"):
        return "Blocked", "F"
    core = case["core"]
    fk = case["mandatory_fk"]
    # PC, NULL_SOURCE and unsourced Core gate the entity. FK orphans and NULLs inside a sourced
    # column do not (rubric: FK_ORPHAN and NULL rules).
    gate_short = core["unsourced"] + len(core["pc"]) + core["null_source"] + fk["partial"]
    if gate_short:
        return "Partial", "D"
    enr = case["enrichment"]
    pct = 100.0 if enr["total"] == 0 else 100.0 * enr["sourced"] / enr["total"]
    cut = thresholds_from_letters(rules)
    if cut is None:
        return "?", "?"
    a_min, b_min = cut
    if pct >= a_min:
        return "Full", "A"
    if pct >= b_min:
        return "Full", "B"
    return "Full", "C"


def check_letter_table(rep: Report, raw: str) -> dict[str, str]:
    rules = parse_letter_table(raw)
    rep.check(set(rules) == set(EXPECTED_LETTER_RULES), "letter table parsed with rows A to F",
              f"found rows {sorted(rules)}")
    for letter, expected in EXPECTED_LETTER_RULES.items():
        got = rules.get(letter, "")
        rep.check(got == expected, f"letter {letter} rule text as specified", f"got {got!r}")
    rep.check("partial with every core" not in norm(raw), "letter table has no 'Partial with every Core' row")
    return rules


def check_banned(rep: Report, files: list[Path]) -> None:
    for path in files:
        text = norm(path.read_text(encoding="utf-8"))
        for pat in BANNED_PATTERNS:
            hit = re.search(pat, text, re.I)
            rep.check(hit is None, f"no banned clause /{pat}/ in {path.name}", f"matched {hit.group(0) if hit else ''}")


def check_gate_text(rep: Report, s2t_raw: str, disc_raw: str, rule5: str) -> None:
    """Exact rule sentences, each asserted inside the section it belongs to (normalised whitespace)."""
    step1 = norm(section(s2t_raw, "### Step 1 ", "### Full\n"))           # per-column precedence, FK rules
    rubric = norm(section(s2t_raw, "### Step 1 ", "### Letter grade"))     # Step 1 through Blocked
    full_partial = norm(section(s2t_raw, "### Full\n", "### Blocked"))
    truncation = norm(section(disc_raw, "### 1.2 Target Table Inventory", "### 1.3"))
    # Full / Partial gate sentences
    rep.check("enrichment coverage does not affect the gate" in full_partial, "rubric Full gate: enrichment does not affect the gate")
    rep.check("partial is never triggered by an enrichment column or group" in full_partial,
              "rubric Partial gate: never triggered by an Enrichment column or group")
    rep.check("every mandatory intra-domain fk column is sourced" in full_partial, "rubric Full gate: mandatory FK is sourced")
    rep.check("enrichment coverage sets the letter only and never the gate" in norm(rule5), "Critical Rule 5: Enrichment never sets the gate")
    # R1 definitions (rubric)
    rep.check("supplies no source column, or no source rows, for part of the expected population" in full_partial,
              "R1: PC definition (no source column or rows)")
    rep.check("nulls inside a column that is sourced for that system" in full_partial, "R1: NULLs inside a sourced column are not PC")
    rep.check("an fk orphan (a value that is present but does not match its parent). that is an `fk_orphan` gap, not pc" in full_partial,
              "R1: FK orphan is FK_ORPHAN, not PC")
    rep.check("the orphan is not pc" in full_partial or "gap, not pc" in full_partial, "R1: orphan gap is not PC")
    rep.check("nulls inside a sourced column are not partial" in norm(section(s2t_raw, "### Per-Column Fields", "> **The `Source column`")), "R1: Gap? legend (Per-Column Fields) says NULLs are not Partial")
    # R2 (Step 1 precedence and FK rule; PC sentence in the rubric)
    rep.check("structure rework applies only when the relationship's shape is the problem" in step1,
              "R2: Rework only for a shape problem (Step 1 precedence)")
    rep.check("a source that lacks the value for part of the population is pc and partial, whether or not a decision cites the column" in rubric,
              "R2: a shortfall is PC and Partial even when a decision cites it (rubric)")
    # R3 (rubric, excluded system)
    rep.check("sets the gap status to `accepted`, and the grade does not change: the entity stays partial while the data is absent" in full_partial,
              "R3: accepting an exclusion sets ACCEPTED; the grade stays Partial while the data is absent")
    rep.check("re-bases the population" in full_partial, "R3: scope decision re-bases the population")
    # R6 (Step 1.2)
    rep.check("a product `description` is truncated when its last character is not `.`, `!`, `?`, `)`, `]` or a closing quote" in truncation,
              "R6: deterministic truncation rule (last character)")
    rep.check("250 characters" not in truncation and "longer than" not in truncation,
              "R6: no length test in the truncation check")
    # rubric conflict: no 'until the decision is made' anywhere in the skill
    for label, text in [("S2T guide", s2t_raw), ("discovery", disc_raw)]:
        rep.check(not re.search(r"until (the )?(step 2c\.4 )?decision is made", norm(text)),
                  f"no 'until the decision is made' wording in {label}")


def check_blocked_parity(rep: Report, rubric: str, rule5: str) -> None:
    rubric_blocked = norm(section(rubric, "### Blocked", "### Letter grade"))
    rule5_n = norm(rule5)
    rep.check(bool(rubric_blocked), "rubric Blocked section located")
    for clause in BLOCKED_CLAUSES:
        rep.check(clause in rule5_n, f"Blocked clause in Critical Rule 5: {clause[:55]}")
        rep.check(clause in rubric_blocked, f"Blocked clause in rubric: {clause[:55]}")


def check_self_audit(rep: Report, raw: str) -> None:
    rows = parse_self_audit(raw)
    rep.check(sorted(rows) == list(range(1, 20)), "Completion Self-Audit items 1 to 19, no gaps", f"found {sorted(rows)}")
    if 10 in rows:
        rep.check("report the coverage next to the grade" in norm(rows[10]), "self-audit 10 points to the canonical grade-line format")
    if 11 in rows:
        rep.check("disposition" in norm(rows[11]), "self-audit 11 uses dispositions")
    if 15 in rows:
        rep.check("fallback" in norm(rows[15]) and "unmatched" in norm(rows[15]), "self-audit 15 has fallback and unmatched counts")
    if 17 in rows:
        rep.check("listed as not swept; the item stays open until swept or accepted" in norm(rows[17]),
                  "self-audit 17 wording (R5)")


def check_grade_line(rep: Report, rubric: str, rule5: str, tpl: str) -> None:
    rep.check(GRADE_LINE_PC in norm(rule5), "Critical Rule 5 grade-line format carries 'sourced · PC:'")
    rep.check("core {n}/{n} sourced · pc:" in norm(rubric), "rubric grade-line template carries 'sourced · PC:'")
    rep.check("core {n}/{n} sourced · pc:" in norm(tpl), "templates/s2t_map.md grade-line carries 'sourced · PC:'")


def check_truncation(rep: Report, disc: str) -> None:
    d = norm(disc)
    rep.check("last character is not" in d, "truncation check is deterministic (last character)")
    rep.check("unfinished sentence" not in d, "truncation check has no 'unfinished sentence' test")


def check_sweep_sql(rep: Report, disc: str) -> None:
    rep.check("lateral view stack" in norm(disc), "key-format sweep: one scan per table (LATERAL VIEW stack)")


def check_author(rep: Report, skill_dir: Path) -> None:
    for name in ("s2t_map.md", "integration_assessment.md"):
        t = (skill_dir / "templates" / name).read_text(encoding="utf-8")
        front = t.split("---", 2)[1] if t.count("---") >= 2 else ""
        rep.check('author: "{author}"' in front, f"templates/{name} author is quoted \"{{author}}\"")
        rep.check("Genie Code" not in front, f"templates/{name} frontmatter has no 'Genie Code' author")


def check_dataset_guard(rep: Report, skill_dir: Path) -> None:
    sub = re.compile("|".join(re.escape(s) for s in GUARD_SUBSTRINGS), re.I)
    word = re.compile(r"\b(" + "|".join(re.escape(w) for w in GUARD_WORDS) + r")\b", re.I)
    hits: list[str] = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file():
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            for m in list(sub.finditer(line)) + list(word.finditer(line)):
                if m.group(0).lower() in [a.lower() for a in GUARD_ALLOWLIST]:
                    continue
                hits.append(f"{path.relative_to(skill_dir)}:{lineno}:{m.group(0)}")
    rep.check(not GUARD_ALLOWLIST, "dataset guard allowlist is empty")
    rep.check(not hits, "dataset guard: 0 occurrences in domain-model-assessment/", f"{len(hits)} hits, first {hits[:5]}")


def check_gap_type(rep: Report, paths: list[Path]) -> None:
    bad = [str(p) for p in paths if p.is_file() and "partial_population" in p.read_text(encoding="utf-8", errors="ignore")]
    rep.check(not bad, "gap_type is PARTIAL_POPULATION (uppercase) in skill, fixtures and CHANGELOG", f"lowercase in {bad}")


def check_changelog_heading(rep: Report, changelog: Path) -> None:
    rep.check("## [Unreleased]" in changelog.read_text(encoding="utf-8"), "CHANGELOG uses the heading '## [Unreleased]'")


def check_fixtures(rep: Report, fixtures: Path, rules: dict[str, str]) -> None:
    if not fixtures.exists():
        rep.check(False, "grading fixtures present", f"missing {fixtures}")
        return
    cases = json.loads(fixtures.read_text(encoding="utf-8"))["cases"]
    rep.check(len(cases) >= 8, "grading fixtures: at least the 8 design cases", f"found {len(cases)}")
    ids = [c["id"] for c in cases]
    rep.check(len(ids) == len(set(ids)), "grading fixtures: ids are unique")
    for c in cases:
        gate, letter = evaluate_case(c, rules)
        exp = c["expected"]
        rep.check((gate, letter) == (exp["gate"], exp["letter"]), f"fixture {c['id']}: {exp['gate']} {exp['letter']}",
                  f"got {gate} {letter}")
        reason = c.get("reason", "")
        for bad in c.get("reason_must_not_contain", []):
            rep.check(bad not in reason, f"fixture {c['id']}: reason does not cite '{bad}'")
        for p in c["core"]["pc"]:
            rep.check(p["column"] in reason and "PC:" in reason, f"fixture {c['id']}: PC reason names '{p['column']}' and says 'PC:'")


def check_app_prompt(rep: Report, app_prompt: Path, rules: dict[str, str]) -> None:
    text = app_prompt.read_text(encoding="utf-8")
    app_rules = parse_letter_table(text)
    for letter, expected in EXPECTED_LETTER_RULES.items():
        rep.check(app_rules.get(letter) == expected, f"app prompt letter row {letter} matches the skill")
    n = norm(text)
    rep.check("structure:" in n and "pc:" in n, "app prompt grade-line template has Structure and PC clauses")
    rep.check("resolve via" in n, "app prompt decision block has the Resolve via line")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                    help="the model-genie-skills directory (holds skills/, examples/, CHANGELOG.md). Default: this checkout.")
    ap.add_argument("--app-prompt", type=Path, default=None,
                    help="the app's assess_prompt.md. Expected to FAIL until the app PR updates that file; "
                         "this is not a gate for the skills change.")
    args = ap.parse_args()

    root = args.root.resolve()
    skill_dir = root / "skills" / "domain-model-assessment"
    s2t_raw = (skill_dir / "source-to-target-mapping.md").read_text(encoding="utf-8")
    skill_raw = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    disc_raw = (skill_dir / "discovery-protocol.md").read_text(encoding="utf-8")
    tpl_raw = (skill_dir / "templates" / "s2t_map.md").read_text(encoding="utf-8")
    rubric = section(s2t_raw, "### Full\n", "### Letter grade")
    rule5 = section(skill_raw, "5. **Grade the process", "6. **Produce the Gap Registry")
    fixtures = root / "examples" / "assess-grading-fixtures" / "cases.json"
    changelog = root / "CHANGELOG.md"

    rep = Report()
    print(f"root: {root}")
    rules = check_letter_table(rep, s2t_raw)
    banned_files = [p for p in skill_dir.rglob("*") if p.is_file() and p.suffix in {".md", ".yml", ".json", ".py"}]
    check_banned(rep, banned_files)
    check_gate_text(rep, s2t_raw, disc_raw, rule5)
    check_blocked_parity(rep, s2t_raw, rule5)
    check_self_audit(rep, skill_raw)
    check_grade_line(rep, s2t_raw, rule5, tpl_raw)
    check_truncation(rep, disc_raw)
    check_sweep_sql(rep, disc_raw)
    check_author(rep, skill_dir)
    check_dataset_guard(rep, skill_dir)
    check_gap_type(rep, [*skill_dir.rglob("*"), fixtures, changelog])
    check_changelog_heading(rep, changelog)
    check_fixtures(rep, fixtures, rules)
    if args.app_prompt is not None:
        check_app_prompt(rep, args.app_prompt, rules)

    print()
    if rep.failures:
        print(f"FAILED: {len(rep.failures)} check(s)")
        return 1
    print("All checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
