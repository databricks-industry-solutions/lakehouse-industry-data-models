---
name: silver-acceptance
description: Generate per-table silver acceptance notebooks (bronze-to-silver reconciliation, grain/cutover/logic probes, expectation-first trace pack, findings register, business question packet, recorded decisions) for a built and validated domain model, in resumable Setup/Batch/Finalize sessions like domain-model-validation. Load after domain-documentation when taking silver to production, when the user asks to accept/sign off silver tables, generate acceptance notebooks, reconcile bronze to silver, prepare business sign-off questions, or resolve recorded acceptance decisions.
---

# Silver Acceptance Skill

> **Load `autonomous-validation` alongside this skill.** It is not pulled in automatically. Its Batching Discipline (≤4 entities per batch, author → persist → run → verify → checkpoint) and Multi-Session Execution model are what this skill's Setup/Batch/Finalize roles implement. It also hosts `commentary-protocol.md`, the closeout this skill emits.

## Overview

`domain-model-validation` proves the build matches the spec: PK/FK/BK/POP/DRIFT against the silver table itself. **Acceptance proves the spec matches reality.** It checks silver against bronze, against what each source system actually means, and against what the business counts, then records a human decision per finding.

The agent **generates evidence; the developer decides.** Every notebook is generated in batch so the developer can review asynchronously, record decisions in the notebook, and come back to the agent only for the items they flag.

**Loop position:** assess → build → validate → document → **accept** → govern (`domain-sync` throughout). Acceptance runs after documentation so the Model Guide, narratives and Genie space help the reviewer onboard; fixes it finds go through `domain-sync`, which updates the downstream docs. `domain-governance` should not certify a silver table without an accepted status for it in `acceptance_summary.md` (gold certification depends on validation only).

Proven on Ridgeline Energy `meter_to_cash` silver (`bill`, November 2026). Prototype: `src/silver/acceptance/acceptance_bill` in that project.

**What this skill produces (paths relative to the project root):**

| Artifact | Path | When |
|---|---|---|
| One acceptance notebook per silver entity | `src/silver/acceptance/acceptance_{entity}` | Always (notebook objects, not files) |
| Decision table | `{silver_catalog}.{silver_schema}._acceptance_decision` | Always (created once at Setup) |
| Business tie-out table | `{silver_catalog}.{silver_schema}._acceptance_control_total` | Always (created at Setup; rows for facts / amounts) |
| Business sign-off table | `{silver_catalog}.{silver_schema}._acceptance_signoff` | Always (created at Setup; rows written only by humans via J4) |
| Checkpoint | `docs/.pipeline/state/silver/acceptance_state.md` (+ `acceptance_state.{session}.md` per batch session in multi-session runs) | Always |
| Business question packet (batched across entities) | `docs/.pipeline/handoffs/silver/business_question_packet.md` | Always (Finalize) |
| Accept → govern / sync handoff | `docs/.pipeline/handoffs/silver/acceptance_summary.md` | Always (Finalize; refreshed by Resolve) |
| Readiness one-pager | `docs/.pipeline/handoffs/silver/acceptance_readiness.md` | Always (Finalize; refreshed by Resolve and whenever the user asks for status) |
| Business-facing dashboard | `{Domain} Silver Acceptance Dashboard` in the project root folder | Always (Finalize; live queries, no rebuild at Resolve) |
| Fix requests | `docs/.pipeline/handoffs/silver/acceptance_fix_brief.md` | Only when decisions include `FIX` |
| Skill-level issue briefs | `docs/commentary/{topic}.md` | Only when a finding reveals an upstream skill defect (e.g. `validation-narrative-claim-drift.md`) |
| Closeout commentary | `docs/commentary/acceptance-improvement-recommendations.md` | Always (per `commentary-protocol.md`) |

**Scope:** read-only against bronze and silver model tables. The only tables written are the `_acceptance_*` tables (decisions, business tie-out, sign-off). Never edits pipeline SQL, MERGE notebooks or validation notebooks; route fixes instead (Critical Rule 9).

---

## Reference Files

| File | Content |
|---|---|
| [acceptance-notebook-template.md](acceptance-notebook-template.md) | Canonical cell structure (sections A–I) with the SQL for every cell, plus dim / fact / bridge variants |
| [probe-catalog.md](probe-catalog.md) | How to choose probes per entity (grain, cutover, multi-source, status vocabulary, self-reference, amount source, cancel/rebill), risk tiering, and the Databricks pitfalls hit while building the prototype |
| [dashboard-spec.md](dashboard-spec.md) | The business-facing acceptance dashboard: pages, dataset queries, build and sharing rules |
| [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) | `_acceptance_decision` DDL, seed / record / rollup patterns, `acceptance_state.md`, business packet, `acceptance_summary.md` and fix-brief formats |

---

## When to Load

Load when the user:
* wants to take a validated silver layer to production, or asks for acceptance / sign-off / UAT of silver tables
* asks to generate acceptance notebooks, reconcile bronze to silver, or trace records bronze → silver
* wants business questions prepared for grain, active flags, counts and totals
* has recorded decisions and asks to resolve them, route fixes, or report acceptance status ("where are we on acceptance?", "what are we waiting on?")

Do NOT load for:
* PK/FK/BK/POP/DRIFT regression, scorecards or validation dashboards — `domain-model-validation`
* gold metric parity — `domain-model-validation` (gold mode)
* fixing pipeline or MERGE code — `etl-development-framework` via `domain-sync`
* certification, tags, Discover pages — `domain-governance`

---

## Prerequisites

* Silver built and validated: `docs/.pipeline/handoffs/silver/validation_summary.md` and `docs/.pipeline/handoffs/silver/build_manifest.md` exist.
* Pipeline / load source for every entity is readable (`src/silver/pipeline/*.sql` for SDP, or `src/silver/transformations/` notebooks). Acceptance reads the code to derive **source lineage** (FROM/JOIN targets, NULL-stubbed columns, derivations); the manifest stays authoritative for intent.
* Bronze source tables are readable by the session.
* `{silver_schema}._gap_registry` (written by `domain-model-validation`) and the per-table `src/silver/validation/narrative_{entity}` notebooks exist (acceptance cross-checks their claims). No skill writes a markdown gap registry; don't look for one.

If the manifest or validation summary is missing, stop and ask; do not reverse-engineer intent.

---

## Checkpoint & Session Roles

Same structure as `domain-model-validation` (and the shared mechanism in `autonomous-validation` → Multi-Session Execution), with its own checkpoint file. Format in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md).

**`Notebook_Status` enum (generator-owned):** `NOT_STARTED → AUTHORED → VERIFIED`. Only the Phase 3 coverage gate moves a row to `VERIFIED`.
**`Review_Status` (derived from `_acceptance_decision`, never typed by the agent):** one of the entity acceptance statuses in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) §3: `ACCEPTED`, `ACCEPTED (no findings)`, `ACCEPTED_WITH_DEFERRALS`, `OPEN (n of m)` or `NOT_RUN`.

| Role | Runs | Does | Stops when |
|---|---|---|---|
| **Setup** (once) | Phases 1–2 | Gather context, derive lineage, risk-tier every entity, create `_acceptance_decision`, write `acceptance_state.md` with every entity `NOT_STARTED` + tier + type + assigned session, reconciled against the live schema | State file written and reconciled; decision table exists |
| **Batch** (1..M, may be parallel) | Phase 3 for its assigned rows | Author ≤ 4 notebooks per batch in tier order, scratchpad-validate every query, persist, run, coverage gate, flip rows to `VERIFIED`, mini-scorecard, proceed | All assigned rows `VERIFIED` |
| **Finalize** (once) | Phase 4 | Completeness gate, aggregate the business packet, emit `acceptance_summary.md`, commentary, Self-Audit | Handoffs emitted; "Remaining before handoff" list rendered |
| **Resolve** (re-runnable, after human review) | Phase 5 | Read decisions, write fix brief, refresh packet, rerun affected notebooks, refresh summary | Summary reflects current decisions |

Single-session runs still write the checkpoint at each transition so an overflow is resumable. A batch session touches only rows assigned to it. When more than one session is assigned, each batch session checkpoints to its own `acceptance_state.{session}.md` and Finalize folds them in (decision-schema-and-handoffs §4), because full-file rewrites of a shared file lose updates. Never run Finalize from a batch session.

---

## Execution Phases

### Phase 1 — Gather Context (Setup)

1. Read `validation_summary.md` (grades, accepted exceptions), `build_manifest.md` (strategy, filters, exceptions, row counts), the open gaps in `{silver_schema}._gap_registry` (`Status IN ('OPEN', 'ACCEPTED', 'IN_PROGRESS', 'DEFERRED')`; these become the header's "Known gaps going in" and are not re-raised as findings unless acceptance finds the gap is wrong or worse than recorded), `conventions.yml`, and the per-table narrative headers.
2. Enumerate entities from `information_schema.tables` in the silver schema, excluding `_validation_*` and `_acceptance_*`. The deployed schema, not the manifest, is the denominator.
3. For each entity, read its pipeline / load code and record **lineage**: bronze tables per source branch, join keys, key derivation, NULL-stubbed (GAP) columns, derived columns, status mappings, filters, timezone handling.
4. `DESCRIBE` / `readTable` each silver entity and each bronze source. Trust the deployed columns, not the spec.
5. Run the cheap shape queries from [probe-catalog.md](probe-catalog.md) §1 (source share, cardinality per key, status values per source, date ranges per source) to decide which probes apply.
6. Assign each entity a **risk tier and time budget** (probe-catalog §2): Simple 0.5 day, Standard 1 day, Complex 2–3 days.

**Gate:** every entity has lineage, a column contract, a probe selection and a tier.

### Phase 2 — Setup Writes

1. Create `_acceptance_decision`, `_acceptance_control_total` and `_acceptance_signoff` (DDL in decision-schema-and-handoffs §1, §8, §9). Create only; never drop or truncate. If a table already exists without a column in its DDL, add it with `ALTER TABLE … ADD COLUMNS` (§1 note).
2. Write `docs/.pipeline/state/silver/acceptance_state.md`, one row per entity: tier, type, budget, assigned session, `NOT_STARTED`. Order rows dims → facts → bridges so FK targets are reviewed first.

**Gate:** state file has exactly one row per non-metadata silver table.

### Phase 3 — Author Notebooks (Batch)

For each assigned entity, one at a time (author → persist → run → verify → checkpoint):

**Step 0 — existing decision rows.** Before step 1, query `_acceptance_decision` for the entity (decision-schema-and-handoffs §2, "Before writing section G"). Log unexplained `PENDING` rows from earlier attempts and keep their `Item_Id` numbering where the finding still reproduces. Decided rows are expected on a Resolve rerun of a `VERIFIED` entity: keep their ids and refresh only their current evidence. Stop and report only decided rows the state file doesn't know about.

1. Build every query in the scratchpad first (`executeCode`) using the session-variable setup from the template, with real names. Fix until it runs and the results make sense.
2. Write the findings from the actual results: evidence first (cell → value → date), then hypothesis, then suggested route. **Compare every narrative-header claim to the lineage and the per-source population** and raise a `DOC` finding for each contradiction (probe-catalog §4). If a finding shares its cause with a finding already recorded for another entity, end its evidence with `Same root cause as {entity} F{k}` (template §G).
3. `createAsset` the notebook at `src/silver/acceptance/acceptance_{entity}` (create the `src/silver/acceptance` folder first if it doesn't exist) and add the cells in template order.
4. Run all code cells with `dataScience_runAsset`. Every cell must succeed and return rows.
5. **Coverage gate** (all must hold before `VERIFIED`):
   * A0 present and `v_data_as_of` non-NULL; the header quotes it
   * A1 and A2 present; A1 status `RECONCILED`, or a `RECON` finding explains the gap
   * E2 per-source population present for every multi-source entity
   * B1 business pack present for every fact (and any entity with amounts)
   * J1–J3 present for the same entities: ≥ 2 control points (one before and one after any cutover), all `AWAITING_BUSINESS` with a non-NULL silver value; J2 unedited updates 0 rows (decision-schema-and-handoffs §8)
   * J4 unedited inserts 0 rows without raising; J5 returns `NOT_SIGNED` (§9)
   * F0 trace size ≥ `trace_n` and F2 shows 0 `MISSING IN SILVER`, or a finding explains it
   * G findings register present (an explicit "no findings" line is allowed); every finding cites a cell
   * `_acceptance_decision` row count for the entity = number of findings in G; all new rows `PENDING`
   * Damaged-amount scan on the entity's `Evidence_Summary` returns 0 rows (decision-schema-and-handoffs §3 step 4). No `$` in any `%sql` literal (§2)
   * Question coverage (§3 step 6): every `ASK_BUSINESS` row has a `Business_Question`; every question row has an audience, 2–3 quantified options, a suggested answer and lookup records; every finding has a severity; and the number of distinct questions equals section H's question count
6. Update the entity's row in the session's state file (`acceptance_state.md`, or `acceptance_state.{session}.md` in a multi-session run) to `VERIFIED` with a one-line note whose counts come from the route-count query (decision-schema-and-handoffs §3 step 5), e.g. `6 findings (F1–F6): 3 FIX, 3 ASK_BUSINESS suggested`. Never type the counts from memory or from the G cell. Record the notebook by path (`src/silver/acceptance/acceptance_{entity}`), not by object id.

After each batch emit a mini-scorecard (entity, tier, findings by type, reconciliation status) and **proceed** to the next batch. Do not ask "should I continue?" (autonomous-validation HITL contract).

### Phase 4 — Finalize

1. **Completeness gate:** first fold every `acceptance_state.{session}.md` into `acceptance_state.md` (decision-schema-and-handoffs §4). Then every row in `acceptance_state.md` is `VERIFIED` and the row set still matches `information_schema.tables`. If not, list what's missing and stop. Then **reconcile counts**:
   * Query `_acceptance_decision` for rows per entity, `Suggested_Route` per entity, `Item_Type` totals and the overall total. Its set of `Table_Name` values must equal the state-file row set.
   * Compare each entity's row count with its G findings count recorded in the state file.
   * Rerun the damaged-amount scan across all rows (expect 0).
   * Where the state file disagrees with the table, the table wins: correct the state row and record the correction in the session log and the Self-Audit.
   * List `src/silver/acceptance/` and confirm exactly one `acceptance_{entity}` notebook per state row, with no extras. Resolve notebook links from this listing, never from ids recorded in earlier sessions.
   * Every count used in steps 2–6 comes from these queries.
2. Build `business_question_packet.md` from the `Business_Question` column (one query; decision-schema-and-handoffs §7). Fall back to section H only for entities seeded before the column existed. Dedupe across entities, renumber `Q1..Qn`, and group by theme: grain, counting rules (active/cancel), status vocabulary, totals, and dates and times. Keep each question in plain language with the counts that motivate it, and end with the per-entity coverage table.
3. Emit `acceptance_summary.md` (format in decision-schema-and-handoffs §5) from `_acceptance_decision`, including the cross-entity themes section when two or more entities share a root cause.
4. If any finding reveals a defect in an upstream skill (e.g. narratives contradicting code), write a standalone issue brief in `docs/commentary/` for that skill's owner.
5. Emit `docs/commentary/acceptance-improvement-recommendations.md`.
6. Build the **`{Domain} Silver Acceptance Dashboard`** per [dashboard-spec.md](dashboard-spec.md) (project root, scratchpad-tested datasets, no silver values on awaiting controls). Ask the user how to share it with business viewers; don't grant table access unasked.
7. Write `acceptance_readiness.md` from the readiness queries (decision-schema-and-handoffs §10), linking the dashboard.
8. Render the **Acceptance Completion Self-Audit** unprompted, ending with a **"Remaining before handoff"** list. Open human decisions are expected at this point and are listed, not treated as agent failures.

### Phase 5 — Resolve (after human review; rerun as often as needed)

1. Read `_acceptance_decision`. Decisions are human-owned: never choose, change or default them. When the reviewer states decisions in chat, record them by the chat protocol (decision-schema-and-handoffs §2: explicit items, reasons for FIX/DEFER, confirm, write, read back).
2. `FIX` → write or refresh `acceptance_fix_brief.md` (entity, finding, evidence, requested change, owner skill) and hand it to `domain-sync`.
3. `ASK_BUSINESS` → make sure the question is in the packet. When the user supplies a business answer, record it in that notebook's I2b with the person, date and source they give (decision-schema-and-handoffs §2), read it back, and leave the decision to the reviewer. Never infer an answer or fill one from `Suggested_Answer`.
4. **Business numbers:** when the user supplies a business number, enter it in that notebook's J2 with the person and report they name, rerun J3, and read the result back. Turn each `FAIL` into a `RECON` finding (decision-schema-and-handoffs §8). Waivers are the reviewer's.
5. After fixes land, regenerate the affected acceptance notebooks through Phase 3 (Step 0 keeps every existing `Item_Id`). Rerun the cited cells, write each `FIX` finding's `Recheck` line in G from the new values, and rerun I2: decided rows get fresh `Current_Evidence`, while `Decision` and the frozen `Evidence_Summary` stay untouched. List them under "Fixes awaiting reviewer recheck" in the summary so the reviewer can close each one with `ACCEPT` (or reopen it).
6. **Sign-off readiness:** list every entity whose J5 shows `ready_for_signoff = yes` and status `NOT_SIGNED` or `STALE`, with its notebook path, as "ready for business sign-off (J4)". Never run J4 with values yourself.
7. Refresh `acceptance_summary.md` and `acceptance_readiness.md` (§10). An entity is **accepted** only when it has no `PENDING`, `FIX` or `ASK_BUSINESS` rows; its status is `ACCEPTED_WITH_DEFERRALS` if any row is `DEFER` (decision-schema-and-handoffs §3).

---

## Critical Rules

1. **Notebooks go in `src/silver/acceptance/` under the project root**, named `acceptance_{entity}`, created with `createAsset(assetType='notebook')`. One notebook per entity.
2. **Read-only against bronze and silver.** The only writes are to the `_acceptance_*` tables. Write cells (sections I and J) are the last cells in the notebook.
3. **Scratchpad-validate every query before persisting it** (autonomous-validation Golden Rule). Findings quote values you actually saw.
4. **Evidence first, hypothesis second.** Every finding cites the cell, the value, the generation date and the data as-of date (A0). Don't put conclusions in front of the reviewer before the data. In `%sql` literals write currency as `USD n`, never `$n` (a `$` before a digit is silently dropped).
5. **Decisions are human-owned.** The agent seeds `PENDING` and suggests a route; it never chooses `ACCEPT`/`FIX`/`ASK_BUSINESS`/`DEFER` itself. It may **record** decisions the reviewer states explicitly in chat, after showing the rows and getting a yes, marked `Decision_Recorded_Via = 'agent on reviewer instruction'` (decision-schema-and-handoffs §2). Accepting an exception is HITL gate (c). Business answers and control numbers are facts, not decisions: the agent may transcribe one into I2b / J2 only when the user supplies it, with the person who gave it. **Sign-off is human-only:** the agent never runs J4 with values or waives a control, even when told the business agreed.
6. **Seeding never overwrites a decision.** The seed MERGE fully updates only rows still `PENDING`, refreshes just `Current_Evidence` on decided rows, and inserts new ones. Check for existing rows before writing G (Phase 3 step 0), because the MERGE would otherwise silently absorb seeds from an unrecorded earlier attempt.
7. **Per-source breakdowns are mandatory** for any entity with more than one source branch. A single blended percentage hides structural gaps and is what let the original `bill` narrative state the period dates came from the wrong system.
8. **Reconcile key by key, not just by count** (A2 anti-join). Matching totals can hide offsetting drops and duplicates.
9. **Route, don't fix.** Pipeline/MERGE/comment changes go to `domain-sync` via the fix brief; defects in a skill itself go to an issue brief for the owning skill (`Routed_To = upstream-skill`); source or migration issues are `external` (decision-schema-and-handoffs §2). Edit another skill's artifact only when the user explicitly asks.
10. **Deterministic trace samples.** Order by a hash of the business key so every rerun picks the same rows; include named edge-case classes, not just random rows.
11. **Expectation-first trace pack.** F1 shows bronze only; the reviewer writes expectations; F2 reveals silver. Never merge F1 and F2.
12. **Aggregate children per parent before joining** (e.g. line items per bill) so totals can't fan out.
13. **Parameters via a Python cell with non-blank defaults, a blank-value fallback, and identifier validation**, exposed to SQL as session variables used through `IDENTIFIER(v_*)`. See probe-catalog §5 for why SQL `CREATE WIDGET` + `:param` in one cell breaks.
14. **No temp views or temp tables for parameterized state.** Use session variables (scalars, or an `ARRAY<STRUCT>` for the trace sample).
15. **Business questions are written for a billing/operations analyst**, not a data engineer: no column names without explanation, include the counts that motivate the question. Each one names its audience, offers 2–3 options with what changes under each (numbers from a cell), recommends one, and lists record ids the business can look up in their own system.
16. **Batch ≤ 4 entities, in tier order, checkpoint after each.** Never author all notebooks then run them.
17. **Finalize only after every row is `VERIFIED`**, and render the Self-Audit unprompted.
18. **Companion pointer.** Each notebook header names its `narrative_{entity}` companion and states the reading order (narrative first, acceptance second).

---

## Folder Ownership

| Folder / File | Owner |
|---|---|
| `src/silver/acceptance/` | **silver-acceptance** |
| `docs/.pipeline/state/silver/acceptance_state*.md` | **silver-acceptance** |
| `docs/.pipeline/handoffs/silver/business_question_packet.md` | **silver-acceptance** |
| `docs/.pipeline/handoffs/silver/acceptance_summary.md` | **silver-acceptance** (read by `domain-governance`, `domain-sync`) |
| `docs/.pipeline/handoffs/silver/acceptance_readiness.md` | **silver-acceptance** |
| `docs/.pipeline/handoffs/silver/acceptance_fix_brief.md` | **silver-acceptance** (read by `domain-sync`) |
| `{silver_schema}._acceptance_decision` | **silver-acceptance** (rows decided by the human reviewer) |
| `src/silver/validation/` | domain-model-validation (read-only here) |
| `src/silver/pipeline/`, `src/silver/transformations/` | etl-development-framework (read-only here) |

---

## Interaction with Other Skills

* **Reads from `domain-model-validation`:** `validation_summary.md`, narrative notebooks, `_validation_check_detail` (to avoid re-asserting what validation already proves).
* **Reads from `etl-development-framework`:** `build_manifest.md`, pipeline / load code (lineage only).
* **Reads from `domain-documentation`:** Model Guide and Genie space, to point the reviewer at onboarding material.
* **Hands off to `domain-sync`:** `acceptance_fix_brief.md`.
* **Hands off to `domain-governance`:** `acceptance_summary.md` and `_acceptance_signoff`. Governance certifies a silver entity when its acceptance Status is `ACCEPTED`, `ACCEPTED (no findings)` or `ACCEPTED_WITH_DEFERRALS` (decision-schema-and-handoffs §3) **and** its sign-off status is `SIGNED_OFF` (§9; the proposal can relax this to acceptance only), and carries every `DEFER` item into the published caveats.
* **Hands off to upstream skill owners:** issue briefs in `docs/commentary/` when a finding is a skill defect rather than a data or project defect.

---

## Configuration

| Parameter | Source | Used for |
|---|---|---|
| `silver_catalog`, `silver_schema` | `conventions.yml` / `progress.md` | Silver entities and `_acceptance_decision` |
| `bronze_catalog`, per-source bronze schemas | Pipeline code lineage | Section A/C/F bronze references |
| Cutover date(s) | `build_manifest.md`, bronze table comments, `decisions.md` | Section C |
| `trace_n` | Default 10 (half per source) | Section F |
| Entity list | `information_schema.tables` | Coverage denominator |
