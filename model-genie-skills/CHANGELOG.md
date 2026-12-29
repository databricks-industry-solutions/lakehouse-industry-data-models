# Changelog

All notable changes to the vibe-model-skills suite are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); the suite
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
Target: 0.7.0. Assessment grading rules and report coverage in `domain-model-assessment`. The skill and the app ship together, because the app's caller prompt and `grading.py` read the same rules (see the relabel note). In the skill, the grade line gains a PC clause and the app's caller template gains Structure and PC clauses in the app PR. No JSON field, gate value or section name that the app ingests changes. The one new value is `gap_type` = `PARTIAL_POPULATION` in `gaps[]`, for PC columns.

### Added
- candidate-source dispositions (`Used · Populates` / `Used · Enriches` / `Cross-check only` / `Rejected: reason`), with every table Step 2.2 returned given a row
- merge-key check when one entity is held by three or more systems
- key-format sweep over every cross-system key. One scan per source table, format classes computed in the same pass, capped at 20 key columns per run. Keys over the cap are listed as not swept and stay open until swept or accepted
- crosswalk leftovers reported per object type, with fallback and unmatched counts
- informational Next domain line in the Domain Readiness Summary, outside the verdict and the recommended next step
- deterministic cut-off description check (a description whose last character is not `.`, `!`, `?`, `)`, `]` or a closing quote is truncated), with the UC table comment as a fallback source only when that comment is complete. Critical Rule 3 exception
- `scripts/check_assessment_rules.py` (stdlib). It parses the letter table and the grading rules from the skill text, evaluates the grading cases in `examples/assess-grading-fixtures/cases.json`, and checks Blocked-clause parity, banned phrases, self-audit numbering, the grade-line format and the dataset guard. `--app-prompt` checks the app's caller prompt and is expected to fail until the app PR

### Changed
- the fit-grade gate reads Core only. Enrichment coverage sets the letter and never Full, Partial or Blocked
- letter D is Partial only. A Partial gate always carries D
- a Core column sourced for part of the expected population is PC: Partial, with its coverage stated and recorded as a gap (`gaps[]`, `PARTIAL_POPULATION`, and a P1 Gap Registry row)
- an excluded or omitted split-pattern Populating system (split by time or by population) is PC for its Core columns. Duplicate and complementary exclusions are not PC. Accepting the exclusion at Step 2C.4 sets the gap status to `ACCEPTED` and does not change the grade, except for a scope decision that re-bases the population
- a mandatory FK sourced for only part of the population is PC. Orphan values (present but not matching the parent) are `FK_ORPHAN` gaps and do not change the gate. NULLs inside a sourced column are not PC
- P-levels: a Core column (including PC) always goes to P1 or P0; an Enrichment group of more than 3 columns is P1; 3 or fewer is P2
- skill templates use a neutral `"{author}"` (default `domain-model-assessment`) instead of "Genie Code". The operational "edit in place via Genie Code" wording is unchanged
- **Read-time letter relabel.** For a Partial gate the app's letter is now D. Stored results with a complete Core set show D on read where they showed C before. The gate is unchanged, and stored runs are not regraded. Re-run the assessment to see new grades
- not in 0.7.0: the `change_type` next-vibe action (held until its apply path is verified)

### Fixed
- the grade rubric made an Enrichment group a reason for Partial while also describing Enrichment as coverage only
- dataset scrub in `domain-model-assessment` (12 files): customer names, run figures, and customer-specific table, schema and column names are removed or replaced by `{placeholder}` values. The example values left in the skill are illustrative. The shipped `templates/conventions.yml` holds placeholders, and a fully worked example profile is not shipped with the skill. Generic industry and vendor-standard names are kept where they illustrate SQL (for example `wip_job`, `vbak`, `kna1`, `WIP_ENTITY_ID`). Other skills in the suite (`silver-acceptance`, `domain-governance`, and others) still carry customer names and are a separate change
- the rubric's Blocked section now carries the Step 2.7 (f) filter-column clause, matching Critical Rule 5 (the two had drifted apart). The Blocked clauses in both places are checked for parity
- Critical Rule 5 and self-audit 10 point to the rubric's "Report the coverage next to the grade" for the grade-line format, so there is one canonical copy
- "until the Step 2C.4 decision is made" is removed. An excluded Populating system leaves its entity Partial while the data is absent, and accepting the exclusion does not change the grade
- `domain-model-validation/phase-protocol.md`: the LIKE escape clause used `ESCAPE '\'`, which Spark SQL reads as an unterminated string literal. It is now `ESCAPE '\\'`, matching the form in `domain-documentation`

## [0.6.0] - 2026-12-22
Synced from vibe-model-skills (PR #53). Adds the **Accept** and **Govern** loop stations. The
other six core skills and the four clinical standards skills are unchanged.

### Added
- `silver-acceptance` skill: per-table acceptance notebooks (bronze-to-silver reconciliation, grain / cutover / logic probes, expectation-first trace pack, findings register, recorded decisions)
- `domain-governance` skill: publish a built domain to Discover (domains, subdomains, governed tags, layer-aware certification, concept Pages)
- data as-of watermark on every notebook, finding and packet
- severity, audience, answer options and lookup records on findings
- record business answers with who, when and where
- business tie-out against the business's own control totals
- per-table business sign-off with STALE detection
- silver certification requires business sign-off by default
- record reviewer decisions stated in chat
- one-page readiness view and the readiness query
- business-facing acceptance dashboard
- tag the silver acceptance dashboard

### Fixed
- one entity acceptance status contract; I4 always returns a status
- let FIX items close and Resolve re-author decided entities
- one writer per state file so parallel batches don't lose rows
- A1/A2 account for pipeline filters
- one Routed_To vocabulary, validated in I3
- make the shared-root-cause marker matchable
- read the _gap_registry table, not a nonexistent gap_registry.md
- certify silver per table from the acceptance status
- Assessment mode applies the silver layer policy
- Pages cite acceptance findings by entity Fk; DEFER items become Caveats

### Documentation
- register silver-acceptance and domain-governance in the suite docs
- place governance after accept in the loop and read silver-acceptance
- align references with the new tables and sections

## [0.5.0] - 2026-10-21
### Added
- multi-hop FK resolution, single-valued FK fan-in check, prior-tier reuse
- link decisions to next vibes; verdict names the next action
- per-source profiles for multi-system and different-grain columns
- per-system FK probes, unit/code conformance, crosswalk-gap classification
- Structure axis (Sound / Review / Rework) next to the letter; decision Kind
- unattended branch for human gates — record conservative defaults in pending_decisions, never as confirmation
- defer Mode B until silver is populated; dedup qualified product rows; S2T profile columns + derived-expression profiling
- source ownership step (2.3b), FK deferral rules, source roles in S2T
- letter grade, S2T Class column, next-vibe urgency, executive summary

### Fixed
- per-source profile row rules, Deferred FK for wrong Core FKs, orphan/crosswalk/gap sections kept
- hybrid first pass writes only the gold deferral line
- scorecard Grade cells carry the letter; partial population counts as a Core gap (D)
- grade by Core/Enrichment tiers, value-semantics probes, source-process fit

### Documentation
- polish README to the industry-solutions house style
- clean README to match industry-solutions house style## [0.4.0] - 2026-09-04
### Added
- emit improvement-recommendations file at closeout
- add shared commentary-emission protocol + persist/verify principles
- sales_order_mvm worked example + live-run skill fixes (#49)

### Fixed
- keep empty changelog sections from aborting the release
- order commentary emission as the final Self-Audit obligation
- add project-relative-path rule, gold-existence + ownership gates, e2e Model-Guide run, and emit improvement-recommendations at closeout
- apply Genie-query + Model-Guide session-feedback rules (column-dict reads, FK COMMENTs, sandbox gaps, Genie name, dual-links, SQL notebook)
- apply session-feedback rules (persist, aggregate isolation, verify pass, live-query handoff, widget templates) + emit improvement-recommendations at closeout

### Documentation
- document the per-skill commentary-emission convention
- implementation plan for skill commentary + feedback fixes
- spec for skill commentary emission + session-feedback fixes
- add workflow map with getting-started and post-assessment diagrams## [0.3.0] - 2026-09-02
### Added
- config bootstrap, opt-in model deviation, always-on next_vibes (#45)

### Changed
- extract phase protocols into phase-protocol.md (#47)
- split Phase 2B/2C out of discovery-protocol.md (#46)## [0.2.0] - 2026-09-01
### Added
- honor null_columns drop at DDL — omit column with mandatory NULL_SOURCE gap row
- confirmation-only reconciliation for typed handoff + NULL_SOURCE gap class
- mandate complete typed handoff (§2/§3), formula refs, NULL_SOURCE registry rows
- carry target type + probe every mapped column for all-null at 2.4b
- S2T carries target type, FK Lookup, per-FK table, NULL_SOURCE gap + disposition
- typed complete handoff spec — FK Lookup, Null Disposition, per-FK table, formula pointer
- add NULL_SOURCE gap type + kept-null accepted-exception rule
- add null_columns disposition knob + NULL_SOURCE gap type
- entity-first hardening of the ETL build skill (#42)
- harden ETL framework from two sales_order build reports (#41)

### Fixed
- address /code-review — §3 owner column, FK heading, grade-axis + all-null-key clarity
- clarify §3 Values-verified ownership, §2 NULL_SOURCE Notes marker, no-silent-descope vs NULL_SOURCE drop
- correct (intra/cross) parenthetical in §3 handoff row

### Documentation
- add design spec + implementation plan for handoff hardening + null columns

### Changed
- nimble, single-source ETL build skill (#44)## [0.1.0] - 2026-08-30
### Added
- Initial public release of the vibe-model-skills suite: the four-station modeling loop
  (`domain-model-assessment` → `etl-development-framework` → `domain-model-validation` →
  `domain-documentation`) plus the cross-cutting `autonomous-validation` and steady-state
  `domain-sync` skills, the `conventions.yml` config surface with its six `etl_type` ×
  `output_model` variants, and the runnable Meridian example dataset.
