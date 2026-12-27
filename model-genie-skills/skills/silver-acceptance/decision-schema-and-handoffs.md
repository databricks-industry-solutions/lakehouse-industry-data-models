# Decision Schema and Handoffs

The acceptance tables (decisions §1–§3, business tie-out §8, sign-off §9), the notebook cells that write and read them (section I prototyped in `meter_to_cash` → `acceptance_bill`; sections J and I2b not yet run on a live domain), the checkpoint file, and the Finalize / Resolve handoff formats.

## §1 `_acceptance_decision` DDL (cell I1; Setup runs it once too)

```sql
%sql
CREATE TABLE IF NOT EXISTS IDENTIFIER(v_decision) (
  Table_Name        STRING    NOT NULL COMMENT 'Silver entity under acceptance',
  Item_Id           STRING    NOT NULL COMMENT 'Finding id within the entity (F1, F2, ...)',
  Item_Type         STRING    NOT NULL COMMENT 'GRAIN | BUSINESS_RULE | SEMANTIC | LOGIC | DOC | RECON',
  Title             STRING             COMMENT 'Short finding title',
  Evidence_Summary  STRING             COMMENT 'Evidence the reviewer decided on; frozen once the row leaves PENDING',
  Current_Evidence  STRING             COMMENT 'Evidence from the latest notebook generation; refreshed by I2 on every row, decided or not',
  Evidence_Refreshed_At TIMESTAMP      COMMENT 'When Current_Evidence was last written',
  Evidence_As_Of    DATE               COMMENT 'Data watermark (v_data_as_of, cell A0) the current evidence was computed at',
  Suggested_Route   STRING             COMMENT 'Generator suggestion: ACCEPT | FIX | ASK_BUSINESS | DEFER',
  Business_Question STRING             COMMENT 'Plain-language question for the business (ASK_BUSINESS suggestions only; NULL otherwise). Finalize builds the packet from this column',
  Severity          STRING             COMMENT 'Generator suggestion: BLOCKER | MAJOR | MINOR',
  Business_Audience STRING             COMMENT 'Business role that answers the question, e.g. Billing analyst (set whenever Business_Question is)',
  Answer_Options    STRING             COMMENT 'A) meaning -> what changes | B) ... (2-3 options, each with a number citing a cell)',
  Suggested_Answer  STRING             COMMENT 'Generator suggestion: option letter + one-line reason',
  Lookup_Records    STRING             COMMENT 'Up to 5 source-system record ids the business can open, e.g. SAP order 000000001162; or n/a: aggregate question',
  Business_Answer   STRING             COMMENT 'The business answer: option letter and/or free text (I2b; transcribed, never inferred)',
  Answered_By       STRING             COMMENT 'Person and role who gave the answer (not a login)',
  Answered_At       DATE               COMMENT 'When the business gave the answer',
  Answer_Source     STRING             COMMENT 'meeting: {title, date} | email: {subject} | chat | ticket: {id}',
  Answer_Entered_By STRING             COMMENT 'current_user() who typed the answer into I2b',
  Decision          STRING    NOT NULL COMMENT 'PENDING | ACCEPT | FIX | ASK_BUSINESS | DEFER',
  Decision_Notes    STRING             COMMENT 'Reviewer rationale',
  Reviewer          STRING             COMMENT 'current_user() at decision time',
  Routed_To         STRING             COMMENT 'domain-sync | business | upstream-skill | external | none (validation-skill = legacy alias of upstream-skill)',
  Decided_At        TIMESTAMP          COMMENT 'When the decision was recorded',
  Decision_Recorded_Via STRING         COMMENT 'notebook (reviewer ran I3) | agent on reviewer instruction (reviewer stated it in chat)',
  _loaded_at        TIMESTAMP NOT NULL COMMENT 'UTC timestamp of last write',
  CONSTRAINT pk_acceptance_decision PRIMARY KEY (Table_Name, Item_Id)
)
CLUSTER BY (Table_Name)
COMMENT 'Silver acceptance decisions. One row per finding per entity. Written only by src/silver/acceptance notebooks; seeding never overwrites a non-PENDING decision.'
```

Never `DROP`, `TRUNCATE` or `CREATE OR REPLACE` this table: it holds human decisions.

`Severity` values (generator-owned, a suggestion like `Suggested_Route`):

| Severity | Use when | Examples |
|---|---|---|
| `BLOCKER` | A go-live report or KPI would show a wrong number, or the grain is wrong | bills counted twice after cancel/rebill; every SAP time 7 h early; gas reads labelled kWh |
| `MAJOR` | Wrong or missing for one population, source or column, with a workaround | Oracle tender type not mapped; per-source structural gaps |
| `MINOR` | Documentation, comments, cosmetics; nothing a consumer would get wrong | narrative names the wrong source table |

Severity orders the packet and the summary's go-live blockers list. It doesn't change the acceptance status rules: a `BLOCKER` can still be deferred, but the summary lists every deferred `BLOCKER` separately so it can't pass unnoticed.

`Item_Type` values: `GRAIN` (what one row is), `BUSINESS_RULE` (what counts: cancelled, reversed, inactive), `SEMANTIC` (what a value means: vocabularies, units, population), `LOGIC` (a derivation or transformation is wrong or inconsistent across sources, e.g. a date taken from different fields per source), `DOC` (narrative, comment or registry contradicts code/data), `RECON` (bronze-to-silver rows, keys or amounts). The column comment is metadata only, so tables created before `LOGIC` was added accept it without change.

**Tables created by an older version of this skill:** `CREATE TABLE IF NOT EXISTS` won't add columns. At Setup (or the first Batch or Resolve session on an existing domain), compare `information_schema.columns` for every `_acceptance_*` table with its DDL in this file, and add every missing column once with `ALTER TABLE IDENTIFIER(v_x) ADD COLUMNS (…)`, using the types and comments in the DDL. (On `meter_to_cash`, tables from the first prototype lack everything from `Business_Question` on.) This is additive and leaves existing rows and decisions untouched. Rerunning each notebook's I2 then fills generator-owned columns for rows still `PENDING` and `Current_Evidence` / `Evidence_As_Of` for every row. Never recreate a table to add them. Report the columns you added in the session log.

## §2 Seed (I2) and Record (I3)

**I2 — Seed findings as PENDING.** One `VALUES` row per finding in section G. While a row is `PENDING` it refreshes everything the generator owns; once a row is decided it refreshes only `Current_Evidence` (so a `FIX` can be rechecked after the fix lands); it inserts new findings; it never touches `Decision`, `Decision_Notes`, `Reviewer`, `Routed_To`, `Decided_At` or the frozen `Evidence_Summary` of a decided row.

```sql
%sql
MERGE INTO IDENTIFIER(v_decision) t
USING (
  SELECT '{entity}' AS Table_Name, * FROM VALUES
    ('F1', '{Item_Type}', '{Severity}', '{Title}', '{cell → value evidence}', '{Suggested_Route}',
     '{H question text}', '{Business_Audience}', '{A) … -> … | B) … -> …}', '{A: reason}', '{SAP order 000000001162; …}')
    -- , ('F2', …, '{Suggested_Route}', CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS STRING))  -- no question
  AS v(Item_Id, Item_Type, Severity, Title, Evidence_Summary, Suggested_Route,
       Business_Question, Business_Audience, Answer_Options, Suggested_Answer, Lookup_Records)
) s
ON t.Table_Name = s.Table_Name AND t.Item_Id = s.Item_Id
WHEN MATCHED AND t.Decision = 'PENDING' THEN UPDATE SET
  t.Item_Type = s.Item_Type, t.Title = s.Title, t.Evidence_Summary = s.Evidence_Summary,
  t.Current_Evidence = s.Evidence_Summary, t.Evidence_Refreshed_At = current_timestamp(), t.Evidence_As_Of = v_data_as_of,
  t.Suggested_Route = s.Suggested_Route, t.Business_Question = s.Business_Question, t.Severity = s.Severity,
  t.Business_Audience = s.Business_Audience, t.Answer_Options = s.Answer_Options, t.Suggested_Answer = s.Suggested_Answer,
  t.Lookup_Records = s.Lookup_Records, t._loaded_at = current_timestamp()
WHEN MATCHED THEN UPDATE SET
  t.Current_Evidence = s.Evidence_Summary, t.Evidence_Refreshed_At = current_timestamp(), t.Evidence_As_Of = v_data_as_of,
  t._loaded_at = current_timestamp()
WHEN NOT MATCHED THEN INSERT
  (Table_Name, Item_Id, Item_Type, Title, Evidence_Summary, Current_Evidence, Evidence_Refreshed_At, Evidence_As_Of,
   Suggested_Route, Business_Question, Severity, Business_Audience, Answer_Options, Suggested_Answer, Lookup_Records, Decision, _loaded_at)
  VALUES (s.Table_Name, s.Item_Id, s.Item_Type, s.Title, s.Evidence_Summary, s.Evidence_Summary, current_timestamp(), v_data_as_of,
   s.Suggested_Route, s.Business_Question, s.Severity, s.Business_Audience, s.Answer_Options, s.Suggested_Answer, s.Lookup_Records,
   'PENDING', current_timestamp())
```

The second `WHEN MATCHED` only runs for rows the first clause skipped (decided rows). For a decided finding, the I2 evidence text is the **current** evidence from the latest run, e.g. `RECHECK 2026-12-22: E1 → 0 rows with raw code 50 (was 101,521)`; the reviewer compares it with the frozen `Evidence_Summary`.

Escape single quotes in evidence and question text by doubling them. Keep evidence to one line; the notebook holds the detail. `Business_Question` carries the section H question that cites the finding, in the same words and with the same counts (2–3 sentences). Every `ASK_BUSINESS` finding needs one. Other findings carry one only when an H question cites them. Write `CAST(NULL AS STRING)` for findings with no question, so the column type holds even if the first row has none. Refer to other entities as `entity Fk`, never by their `Qn`. The `$` rule below applies to this column too.

A finding that carries a `Business_Question` also carries, copied from its section H block:
* `Business_Audience` — the role that answers it (`Billing analyst`, `Collections lead`, `Metering supervisor`). One role per question; split the question if it needs two.
* `Answer_Options` — 2–3 options as `A) {what it means} -> {what changes} | B) …`. Each "what changes" quotes a number from a cell (rows, dollars, a KPI shift): `A) count printed invoices -> KS bill count falls 12.5% (10,122 -> 9,000, D1)`. If you can't quantify an option, run a probe that does before writing it.
* `Suggested_Answer` — the option you'd pick and why, in one line (`A: matches how the business reports invoices`). It's a suggestion the business can overrule.
* `Lookup_Records` — up to 5 record ids from the probe that motivates the question, in the source system's own terms (`SAP order 000000001162; Oracle account 4410096572`), picked deterministically (lowest `XXHASH64` of the key). Use `n/a: aggregate question` only when no single record illustrates it (e.g. a monthly total).

`Severity` is set on every finding, with or without a question.

**Never write `$` inside a `%sql` string literal.** In a `%sql` cell, `$` followed by digits (`$905,398.49`) is read as a parameter reference and silently replaced with an empty string. No error is raised, and the row is stored as `,398.49`. Write currency as `USD 905,398.49` in I2 (and in any other `%sql` literal). Markdown cells (G, H) may use `$`.

**Before writing section G — check for existing rows.** An earlier attempt that never reached the state file may already have seeded rows for this entity, possibly with different F-numbering. Because I2 refreshes any `PENDING` row in place, that would be silently absorbed or left behind as orphan items. Run first:

```sql
%sql
SELECT Item_Id, Item_Type, Title, Decision, Reviewer, Decided_At, _loaded_at
FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}' ORDER BY Item_Id
```

* **0 rows, or rows the state file already explains:** proceed.
* **Unexplained rows, all `PENDING`:** log them in `Batch_Notes` (count, `_loaded_at` dates). Re-check each one against the new results. Keep its `Item_Id` where the finding still reproduces, and renumber new findings after the highest existing id. For a row that no longer reproduces, keep it as a finding whose evidence says so (suggested route `ACCEPT` or `DEFER`), so the G count still equals the row count. Never delete it.
* **Decided rows the state file already knows about** (the entity is `VERIFIED` and this is a Resolve rerun after fixes or answers): proceed. Keep every existing `Item_Id` in G, never renumber, and write each decided finding's evidence from the new results (it lands in `Current_Evidence` only). Add a `Recheck` line to each `FIX` finding in G: `still reproduces` or `no longer reproduces (cell → value)`. New findings get ids after the highest existing one.
* **Decided rows the state file doesn't know about:** stop and report them. A human decision exists that no session recorded; the reviewer must reconcile it before the entity is regenerated.

**I3 — Record your decisions.** Generated with every row NULL so running it unedited is a no-op. Invalid values raise an error.

```sql
%sql
MERGE INTO IDENTIFIER(v_decision) t
USING (
  SELECT '{entity}' AS Table_Name, Item_Id,
    CASE WHEN Decision IS NULL OR UPPER(TRIM(Decision)) IN ('ACCEPT', 'FIX', 'ASK_BUSINESS', 'DEFER')
         THEN UPPER(TRIM(CAST(Decision AS STRING)))
         ELSE RAISE_ERROR(CONCAT('Invalid decision for ', Item_Id, ': ', Decision)) END AS Decision,
    CAST(Decision_Notes AS STRING) AS Decision_Notes,
    CASE WHEN Routed_To IS NULL OR LOWER(TRIM(Routed_To)) IN ('domain-sync', 'business', 'upstream-skill', 'validation-skill', 'external', 'none')
         THEN LOWER(TRIM(CAST(Routed_To AS STRING)))
         ELSE RAISE_ERROR(CONCAT('Invalid Routed_To for ', Item_Id, ': ', Routed_To)) END AS Routed_To
  FROM VALUES
    -- Fill in Decision ('ACCEPT' | 'FIX' | 'ASK_BUSINESS' | 'DEFER'), notes and route
    -- ('domain-sync' | 'business' | 'upstream-skill' | 'external' | 'none'). Leave Decision NULL to skip the row.
    ('F1', NULL, NULL, NULL)
    -- , ('F2', NULL, NULL, NULL)
  AS v(Item_Id, Decision, Decision_Notes, Routed_To)
) s
ON t.Table_Name = s.Table_Name AND t.Item_Id = s.Item_Id
WHEN MATCHED AND s.Decision IS NOT NULL THEN UPDATE SET
  t.Decision = s.Decision, t.Decision_Notes = s.Decision_Notes, t.Routed_To = s.Routed_To,
  t.Reviewer = current_user(), t.Decided_At = current_timestamp(), t.Decision_Recorded_Via = 'notebook',
  t._loaded_at = current_timestamp()
```

The agent generates I3 with every row NULL and never edits the cell. The reviewer either fills it in and runs it, or states decisions in chat (below).

**Recording decisions the reviewer gives in chat.** The reviewer can tell the agent their decisions instead of editing I3 ("accept bill F5, it's a known gap; fix F6 and F7"). The agent records them, under these rules:

1. **Only explicit decisions**, from the user in this session, for named items (`entity Fk`) or a set the user defines ("all `MINOR` `DOC` items in `payment`"). Expand any set to the full item list before confirming. "Go with your suggestions" is explicit only after you list every item with its suggested route and the user confirms that list.
2. **A reason for `FIX` and `DEFER`.** If the user gave none, ask for one; write the reviewer's words in `Decision_Notes`, not your own rationale. `ACCEPT` and `ASK_BUSINESS` may have empty notes. Propose `Routed_To` from the route table below; the user can change it.
3. **Confirm before writing.** Show one table (entity, item, title, severity, current decision → new decision, notes, routed to), marking any row that changes an existing non-`PENDING` decision, then ask one yes/no question (`askUserQuestions`). Write nothing until the answer is yes.
4. **Write with the I3 statement** run in the scratchpad (`executeCode`), with the rows filled in and `t.Decision_Recorded_Via = 'agent on reviewer instruction'` instead of `'notebook'`. The same validation applies (invalid values raise). `Reviewer = current_user()` is the person in the session. Don't edit the notebook's I3 cell; it stays a NULL template.
5. **Read back** the rows (I4 query) and report them, then refresh `Review_Status` (§4) if this is a Resolve session.
6. **Never:** pick a decision the user didn't state, record a business sign-off (J4) or a control waiver (J2) by this route, or record decisions in an unattended or scheduled run (there is no reviewer to confirm).

**I2b — Record business answers** (placed between I2 and I3). Answering a question doesn't decide the finding: after the answer is in, the reviewer records the decision in I3 (usually `ACCEPT` if the answer confirms silver, `FIX` if it doesn't). Generated with every row NULL, so running it unedited is a no-op. An answer without a named person and a source raises an error.

```sql
%sql
MERGE INTO IDENTIFIER(v_decision) t
USING (
  SELECT '{entity}' AS Table_Name, Item_Id,
    CAST(Business_Answer AS STRING) AS Business_Answer,
    CASE WHEN Business_Answer IS NOT NULL AND (NULLIF(TRIM(Answered_By), '') IS NULL OR NULLIF(TRIM(Answer_Source), '') IS NULL)
         THEN RAISE_ERROR(CONCAT('Answer for ', Item_Id, ' needs Answered_By and Answer_Source'))
         ELSE CAST(Answered_By AS STRING) END AS Answered_By,
    CAST(Answered_At AS DATE) AS Answered_At, CAST(Answer_Source AS STRING) AS Answer_Source
  FROM VALUES
    -- Business_Answer: option letter and/or the answer in the business's words. Answered_By: 'Name, role'.
    -- Answer_Source: 'meeting: Billing review 2026-12-22' | 'email: …' | 'chat' | 'ticket: …'. Leave Business_Answer NULL to skip.
    ('F1', NULL, NULL, NULL, NULL)
    -- , ('F2', NULL, NULL, NULL, NULL)
  AS v(Item_Id, Business_Answer, Answered_By, Answered_At, Answer_Source)
) s
ON t.Table_Name = s.Table_Name AND t.Item_Id = s.Item_Id
WHEN MATCHED AND s.Business_Answer IS NOT NULL THEN UPDATE SET
  t.Business_Answer = s.Business_Answer, t.Answered_By = s.Answered_By,
  t.Answered_At = COALESCE(s.Answered_At, current_date()), t.Answer_Source = s.Answer_Source,
  t.Answer_Entered_By = current_user(), t._loaded_at = current_timestamp()
```

Generate one `VALUES` row per finding that has a `Business_Question`. **Who may fill it in:** the reviewer, or the agent when the user supplies the answer in the session ("billing said count printed invoices, Maria Lopez, billing manager, in today's review"). The agent copies the answer as given: it never infers an answer, never fills one from the suggested option, and never writes `Answered_By` without the user naming the person. After writing, it reads the row back and reports it. I2 never touches the answer columns.

**`Routed_To` values** (one vocabulary for I3, the fix brief and the summary):

| Value | Use for | Artifact |
|---|---|---|
| `domain-sync` | A change to this project's pipeline, MERGE, comments, narratives or Genie space | `acceptance_fix_brief.md`; its **Owner skill** line names which skill `domain-sync` dispatches to |
| `business` | The answer has to come from the business | `business_question_packet.md` |
| `upstream-skill` | The finding is a defect in a skill itself (e.g. narratives that never check claims) | Issue brief in `docs/commentary/` for that skill's owner. `validation-skill` is accepted as a legacy alias |
| `external` | Owned outside the project: source extract, migration keymap, another domain's team | Named owner in `Decision_Notes` |
| `none` | `ACCEPT` / `DEFER` with nothing to route | — |

## §3 Rollup (I4)

```sql
%sql
WITH d AS (
  SELECT * FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}'
), s AS (
  SELECT COUNT(*) AS n,
    COUNT_IF(Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS')) AS open_n,
    COUNT_IF(Decision = 'DEFER') AS defer_n
  FROM d
)
SELECT d.Item_Id, d.Item_Type, d.Severity, d.Title, d.Suggested_Route, d.Business_Answer, d.Answered_By, d.Decision, d.Decision_Notes, d.Routed_To, d.Reviewer, d.Decided_At, d.Decision_Recorded_Via,
  CASE WHEN d.Item_Id IS NULL THEN NULL
       WHEN d.Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS') THEN 'OPEN' ELSE 'CLOSED' END AS item_state,
  CASE WHEN s.n = 0 THEN 'NO DECISION ROWS (accepted only if section G says no findings)'
       WHEN s.open_n > 0 THEN CONCAT('OPEN (', s.open_n, ' of ', s.n, ' items open)')
       WHEN s.defer_n > 0 THEN 'ACCEPTED_WITH_DEFERRALS'
       ELSE 'ACCEPTED' END AS table_acceptance_status
FROM s LEFT JOIN d ON TRUE
ORDER BY d.Item_Id
```

The `s LEFT JOIN d` returns one row even when the entity has no decision rows, so the status is never an empty result.

### Entity acceptance status (the contract other skills read)

One status per entity, derived from `_acceptance_decision` only. I4, `acceptance_state.md` → `Review_Status`, and the `acceptance_summary.md` Status column all use exactly these values:

| Status | Rule | Certifiable by `domain-governance` (also needs business sign-off `SIGNED_OFF`, §9, unless governance runs "acceptance only") |
|---|---|---|
| `ACCEPTED` | ≥ 1 row, every row `ACCEPT` | Yes |
| `ACCEPTED (no findings)` | 0 rows **and** section G says "no findings" explicitly | Yes |
| `ACCEPTED_WITH_DEFERRALS` | No `PENDING` / `FIX` / `ASK_BUSINESS`; ≥ 1 `DEFER` | Yes, with every `DEFER` item carried into the Page Caveats and subdomain description |
| `OPEN (n of m)` | ≥ 1 `PENDING`, `FIX` or `ASK_BUSINESS` | No |
| `NOT_RUN` | No `VERIFIED` notebook for the entity | No |

`DEFER` never blocks acceptance, but it is never silent: a deferred item is a caveat consumers must see.

### Verifying the decision cells (part of the Phase 3 coverage gate)

1. After the first run: `COUNT(*) WHERE Table_Name = '{entity}'` equals the number of findings in G, all `PENDING`.
2. Rerun I2: 0 rows inserted. Run I2b unedited: 0 rows updated.
3. Preservation test (first entity of a domain only): set one row to `DEFER`, rerun I2, confirm it's still `DEFER`, then reset it to `PENDING` with `Reviewer`/`Decided_At` NULL. Report that you did this.
4. Damaged-amount scan: `SELECT Item_Id, Evidence_Summary, Current_Evidence, Business_Question FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}' AND (Evidence_Summary RLIKE '(^|[ (/])[,.][0-9]' OR Current_Evidence RLIKE '(^|[ (/])[,.][0-9]' OR Business_Question RLIKE '(^|[ (/])[,.][0-9]' OR Answer_Options RLIKE '(^|[ (/])[,.][0-9]')` returns 0 rows. A hit means a `$`-prefixed amount was dropped (§2). Rewrite it as `USD n` and rerun I2.
5. Route counts for the state file: `SELECT Suggested_Route, COUNT(*) FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}' GROUP BY 1`. Copy these numbers into `Batch_Notes` (§4); don't retype them from the G cell or from memory.
6. Question coverage:

```sql
SELECT COUNT_IF(Suggested_Route = 'ASK_BUSINESS' AND Business_Question IS NULL) AS missing,
  COUNT_IF(Business_Question IS NOT NULL AND (Business_Audience IS NULL OR Answer_Options IS NULL
           OR Answer_Options NOT LIKE '%|%' OR Suggested_Answer IS NULL OR Lookup_Records IS NULL)) AS incomplete,
  COUNT_IF(Severity IS NULL OR Severity NOT IN ('BLOCKER', 'MAJOR', 'MINOR')) AS bad_severity,
  COUNT(DISTINCT Business_Question) AS distinct_questions
FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}'
```

   Expect `missing` = `incomplete` = `bad_severity` = 0 and `distinct_questions` = the number of questions in section H. One H question can cite several findings (`(F1, F2, F4)`), and each cited finding carries the same text, including a cited finding routed `FIX`. So count distinct questions, not rows.

## §4 `docs/.pipeline/state/silver/acceptance_state.md`

Full-file replacement on every write (read → edit only your rows → write back). Rows below are illustrative; only `bill` reflects the real prototype.

**Single writer per file.** Full-file replacement loses updates when two sessions write the same file, so:
* **Setup, Finalize and Resolve** write `acceptance_state.md`.
* **Batch sessions** write `acceptance_state.md` only when Setup assigned every entity to one session. When Setup assigned two or more sessions, each Batch session writes **only** its own `docs/.pipeline/state/silver/acceptance_state.{Assigned_Session}.md`, with the same table columns and only its assigned rows, and never touches `acceptance_state.md`.
* **Finalize** (Phase 4 step 1) folds every `acceptance_state.{session}.md` into `acceptance_state.md` before the completeness gate, then deletes nothing: the per-session files remain as the batch record.
* A resumed session reads `acceptance_state.md` **and** every per-session file; a per-session row is newer than the same entity's row in the main file.

```markdown
# Acceptance State — {domain} silver
Updated: {YYYY-MM-DD HH:MM} · Setup run: {stamp} · Total entities: {N} · Total budget: {sum} dev-days + overhead

| Entity | Type | Tier | Budget | Assigned_Session | Notebook_Status | Review_Status | Batch_Notes |
|---|---|---|---|---|---|---|---|
| rate_schedule | DIM  | Simple  | 0.5 | session_A | VERIFIED    | OPEN (2 of 2) | 2 findings, 1 ASK_BUSINESS |
| bill          | FACT | Complex | 2–3 | session_A | VERIFIED    | OPEN (8 of 8) | 8 findings, 5 ASK_BUSINESS |
| payment       | FACT | Standard| 1   | session_B | NOT_STARTED | —             | — |
```

`Review_Status` is refreshed from `_acceptance_decision` at Finalize and Resolve only.

`Batch_Notes` record the notebook by **path** (`src/silver/acceptance/acceptance_{entity}`), not by workspace object id: ids change when a notebook is recreated, imported or moved. Note any pre-existing decision rows found by the §2 check here. `Batch_Notes` finding and route counts are written from the route-count query (§3 step 5), never typed. At Finalize, recompute them for every entity and correct any mismatch in place, noting the old value (e.g. `6 FIX, 4 ASK_BUSINESS suggested (corrected at Finalize from 5/5)`).

## §5 `docs/.pipeline/handoffs/silver/acceptance_summary.md` (accept → govern / sync)

```markdown
# Acceptance Summary — {domain} silver
Generated: {YYYY-MM-DD} · Data as of: {min–max v_data_as_of across entities} · Entities: {N} · Accepted: {a} · Accepted with deferrals: {d} · Open: {o} · Not run: {r}

## Status by entity
| Entity | Tier | Findings | PENDING | ASK_BUSINESS | FIX | DEFER | ACCEPT | Status |
|---|---|---|---|---|---|---|---|---|

`Status` uses only the values in §3 "Entity acceptance status"; `domain-governance` certifies silver from this column.

## Business answers received
| Entity | Item | Question (short) | Answer | Answered by | Date | Source | Decision |
|---|---|---|---|---|---|---|---|

Every row with a `Business_Answer`. An answered row whose `Decision` is still `ASK_BUSINESS` or `PENDING` is waiting on the reviewer; say so in the Self-Audit's "Remaining before handoff". Omit the section when no answers exist.

## Go-live blockers
| Entity | Item | Title | Decision | Suggested_Route | Business_Audience |
|---|---|---|---|---|---|

Every `BLOCKER` row whose `Decision` is `PENDING`, `FIX`, `ASK_BUSINESS` **or `DEFER`** (a deferred blocker is still listed, marked "deferred"). Omit the section when there are none.

## Open items (blocking certification)
| Entity | Item | Severity | Type | Title | Decision | Suggested_Route | Routed_To |
|---|---|---|---|---|---|---|---|

Sort by Severity (`BLOCKER` first), then entity.

`Suggested_Route` is the generator's suggestion, shown so the table carries information while every `Decision` is still `PENDING` (always true at Finalize). Label it as a suggestion, never as a decision.

## Fixes awaiting reviewer recheck (Resolve only)
| Entity | Item | Title | Decided evidence (`Evidence_Summary`) | Current evidence (`Current_Evidence`, date) | Recheck |
|---|---|---|---|---|---|

One row per `FIX` item whose notebook was rerun after the fix. `Recheck` is `no longer reproduces` or `still reproduces`, from the G `Recheck` line. The reviewer closes the item by recording `ACCEPT` in I3; the agent never does. Omit the section when no `FIX` item has been rerun.

## Deferred items (not blocking; carry into governance caveats)
| Entity | Item | Title | Decision_Notes |
|---|---|---|---|

## Cross-entity themes (optional; include when ≥ 2 entities share a root cause)
* **{theme}:** {entity Fk}, {entity Fk}, … — {one line: the shared cause, and whether one fix likely closes them all}

## Business sign-off
| Entity | Acceptance status | Sign-off status | Ready for sign-off | Business owner (role) | Signed | Data as of | Caveats accepted |
|---|---|---|---|---|---|---|---|

From J5's logic for every entity (§9). List the entities that are ready but `NOT_SIGNED` or `STALE` in the Self-Audit's "Remaining before handoff", with the notebook path and "run J4".

## Business tie-out
| Entity | Control | Month | Source | Metric | Business | Silver | Variance % | Tolerance % | Result | Provided by / report |
|---|---|---|---|---|---|---|---|---|---|---|

From `_acceptance_control_total` (§8), every row. Counts by `Result` go in the header line. `AWAITING_BUSINESS` rows are listed in the packet's "Numbers we need from you".

## Reconciliation evidence
| Entity | A1 status | Bronze rows | Silver rows | Unexplained diff |
|---|---|---|---|---|

## Handoffs
* Fix brief: `docs/.pipeline/handoffs/silver/acceptance_fix_brief.md` ({k} items) → domain-sync
* Business packet: `docs/.pipeline/handoffs/silver/business_question_packet.md` ({q} questions)
* Skill issue briefs: {list of docs/commentary files}
* Dashboard: [{Domain} Silver Acceptance Dashboard]({link}) · shared with {group / embedded credentials / not yet}
* Readiness: `docs/.pipeline/handoffs/silver/acceptance_readiness.md`
```

Build the cross-entity themes from evidence that ends in `Same root cause as {entity} F{k}` (template §G), plus any link you confirm at Finalize by comparing evidence across entities. Also scan for informal cross-references that predate the rule, and treat each one as a candidate to confirm:

```sql
SELECT Table_Name, Item_Id, Title, Evidence_Summary
FROM IDENTIFIER(v_decision)
WHERE Evidence_Summary RLIKE '(?i)(same (root cause|gap|class|issue) as|repeats? the|see `?acceptance_[a-z_]+`? F[0-9]+|together with [a-z_]+ F[0-9]+)'
ORDER BY Table_Name, Item_Id
```

Also look for one cause named in several entities' evidence (the same source table, timezone, keymap or vocabulary). On `meter_to_cash`, `meter_read` F2 and `disconnect_reconnect_order` F1 both hard-code `Europe/Berlin` for SAP times, and neither carried a marker. Each theme lists every `entity Fk` it covers. A theme groups findings for review only and never changes their decisions. Omit the section when no root cause spans two entities.

Build the tables from `_acceptance_decision` and the A1 results, not from memory. The same applies to every count in the Self-Audit and closeout commentary: total decision rows, rows per entity, suggested-route and `Item_Type` totals all come from a query run in the Finalize session. If a count differs from the state file or an earlier session's notes, the table wins. List the difference as a correction in the Self-Audit and the state-file session log.

## §6 `acceptance_fix_brief.md` (Resolve, only when decisions include FIX)

One block per FIX item:

```markdown
### {entity} · {Item_Id} — {Title}
* **Evidence:** {Evidence_Summary} (notebook `src/silver/acceptance/acceptance_{entity}`, cell {X})
* **Reviewer decision:** FIX — {Decision_Notes} ({Reviewer}, {Decided_At})
* **Requested change:** {what should change, in which artifact}
* **Owner skill:** etl-development-framework | domain-model-validation | domain-documentation (dispatched by `domain-sync`; only for `Routed_To = domain-sync`)
* **Recheck:** rerun acceptance_{entity} sections {…}; expected result {…}
```

## §7 `business_question_packet.md` (Finalize)

```markdown
# Business Questions — {domain} silver acceptance
Prepared {YYYY-MM-DD} for {business owner / session}. **Data as of {v_data_as_of}** (latest business date in silver; compare against your reports for the same window). Send answers back by any route (reply, meeting, ticket); they are recorded in each table's acceptance notebook (cell I2b) with your name and the date.

## Summary
| For | Questions | Blockers | Records to check |
|---|---|---|---|
| {Business_Audience} | {n} | {n BLOCKER} | {n} |

# For: {Business_Audience}
Each section stands alone so it can be sent to that person or session by itself.

## Grain — what is one record?
**Q{n} — {topic}** ({entity} F{k}) · Severity: {Severity}
{2–3 sentences, plain language, with the counts}

| Option | What it means | What changes if you pick it |
|---|---|---|
| A | {meaning} | {quantified impact, e.g. KS bill count falls 12.5% (10,122 → 9,000)} |
| B | {meaning} | {quantified impact} |

**Suggested:** {Suggested_Answer}
**Records you can look up:** {Lookup_Records}
**Your answer:** ______ (A / B / other) · **Answered by:** ______ · **Date:** ______

## Counting rules — cancelled, reversed, inactive
## Status and category values
## Numbers we need from you
Please look these up in your own reports for the months shown and send them back with the report name. We don't show our numbers here, so yours aren't anchored to ours; we compare them automatically once you send them.

| Ref | Table | Month | What to report | Unit | Your number | Report / screen |
|---|---|---|---|---|---|---|
| {entity} C1 | {entity} | {Mon YYYY} | {Metric_Definition} | {Unit} | | |
## Dates and times
{timezones, which day a boundary interval or rate change belongs to, stand-in dates for migrated records}

# For: {next Business_Audience}
…
```

**Build it from the table:** `SELECT Table_Name, Item_Id, Item_Type, Severity, Title, Business_Question, Business_Audience, Answer_Options, Suggested_Answer, Lookup_Records FROM IDENTIFIER(v_decision) WHERE Business_Question IS NOT NULL ORDER BY Business_Audience, CASE Severity WHEN 'BLOCKER' THEN 1 WHEN 'MAJOR' THEN 2 ELSE 3 END, Table_Name, Item_Id` gives every question in one query, already in packet order (audience, then severity). Within each audience, group by theme as above. Read section H only for an entity whose rows predate the column and haven't been reseeded. Number the packet `Q1..Qn` fresh; per-notebook `Qn` numbers don't carry over.

Build "Numbers we need from you" from `SELECT Table_Name, Control_Id, Period_Month, Metric_Definition, Unit, Business_Audience FROM IDENTIFIER(v_control) WHERE Result = 'AWAITING_BUSINESS'`, one table per audience section. Cite control points as `{entity} C{k}`.

Dedupe questions that apply to several entities into one, listing every `entity Fk` it covers; keep the highest severity, merge the lookup records (still ≤ 5), and if the merged question has two audiences, put it under the one that owns the decision and list it in the other section as "See Q{n} under {audience}". Use the `Same root cause as …` markers (template §G) to find candidates. End the packet with a coverage table: entity → notebook question count → packet question numbers, so no question is dropped in the merge. Omit any heading with no questions.

## §8 `_acceptance_control_total` — business tie-out (cells I1, J1–J3)

The business's own report numbers for a few months, compared to silver automatically. One row per control point (entity × month × source × metric).

```sql
%sql
CREATE TABLE IF NOT EXISTS IDENTIFIER(v_control) (
  Table_Name        STRING        NOT NULL COMMENT 'Silver entity under acceptance',
  Control_Id        STRING        NOT NULL COMMENT 'Control point id within the entity (C1, C2, ...)',
  Period_Month      DATE          NOT NULL COMMENT 'First day of the month the control covers',
  Source_System     STRING                 COMMENT '_source_system value, or NULL for all sources combined',
  Metric            STRING        NOT NULL COMMENT 'Metric key computed by J3, e.g. row_count, amount_total',
  Metric_Definition STRING                 COMMENT 'What the business should report, in their words, including what silver counts',
  Unit              STRING                 COMMENT 'count | USD | kWh | ...',
  Business_Audience STRING                 COMMENT 'Business role that supplies the number',
  Tolerance_Pct     DECIMAL(9,4)  NOT NULL COMMENT 'PASS when |silver - business| / |business| * 100 <= this',
  Business_Value    DECIMAL(38,4)          COMMENT 'Number from the business report (J2; transcribed)',
  Source_Report     STRING                 COMMENT 'Report or screen the number came from',
  Provided_By       STRING                 COMMENT 'Person and role who supplied it',
  Provided_At       TIMESTAMP              COMMENT 'When it was entered',
  Waived_Reason     STRING                 COMMENT 'Reviewer reason for waiving this control (no business number will come)',
  Entered_By        STRING                 COMMENT 'current_user() who ran J2',
  Silver_Value      DECIMAL(38,4)          COMMENT 'Silver value at Data_As_Of (J3)',
  Variance          DECIMAL(38,4)          COMMENT 'Silver_Value - Business_Value',
  Variance_Pct      DECIMAL(18,4)          COMMENT '|Variance| / |Business_Value| * 100',
  Result            STRING        NOT NULL COMMENT 'AWAITING_BUSINESS | PASS | FAIL | WAIVED',
  Data_As_Of        DATE                   COMMENT 'v_data_as_of when J3 ran',
  Computed_At       TIMESTAMP              COMMENT 'When J3 last ran',
  _loaded_at        TIMESTAMP     NOT NULL COMMENT 'UTC timestamp of last write',
  CONSTRAINT pk_acceptance_control_total PRIMARY KEY (Table_Name, Control_Id)
)
CLUSTER BY (Table_Name)
COMMENT 'Silver acceptance business tie-out. Agent owns definitions and silver values; business values and waivers are human-supplied. Never drop or recreate.'
```

Never `DROP`, `TRUNCATE` or `CREATE OR REPLACE` this table: it holds business-supplied numbers.

**Choosing control points (J1).** For every fact and every entity with amounts:
* **Months:** 2–3 complete months on or before `v_data_as_of` (never the partial last month). With a cutover (section C), one month before it and one after; otherwise the latest complete month and one ~6 months earlier.
* **Metrics:** the B1 measures, defined exactly as in B1: `row_count`, and `amount_total` when the entity has amounts. Add a metric when a finding changes what counts (e.g. `countable_bill_count` excluding cancelled bills): give the business both, so the tie-out shows which rule matches their report.
* **Source:** `NULL` (all sources) by default, because business reports usually cover every customer. Use one row per source only when the business reports per system.
* **Definition:** say what silver includes in business words: `Bills issued in March 2026, all customers, including 212 cancelled bills`.
* **Tolerance:** 0.5% unless the business sets another; 0 for counts the business expects to match exactly.

**J1 — Seed control points.** Refreshes a definition only while no business number or waiver has been entered.

```sql
%sql
MERGE INTO IDENTIFIER(v_control) t
USING (
  SELECT '{entity}' AS Table_Name, * FROM VALUES
    ('C1', DATE'{YYYY-MM-01}', CAST(NULL AS STRING), 'row_count',    '{plain-language definition}', 'count', '{Business_Audience}', 0.0),
    ('C2', DATE'{YYYY-MM-01}', CAST(NULL AS STRING), 'amount_total', '{plain-language definition}', 'USD',   '{Business_Audience}', 0.5)
  AS v(Control_Id, Period_Month, Source_System, Metric, Metric_Definition, Unit, Business_Audience, Tolerance_Pct)
) s
ON t.Table_Name = s.Table_Name AND t.Control_Id = s.Control_Id
WHEN MATCHED AND t.Business_Value IS NULL AND t.Waived_Reason IS NULL THEN UPDATE SET
  t.Period_Month = s.Period_Month, t.Source_System = s.Source_System, t.Metric = s.Metric,
  t.Metric_Definition = s.Metric_Definition, t.Unit = s.Unit, t.Business_Audience = s.Business_Audience,
  t.Tolerance_Pct = s.Tolerance_Pct, t._loaded_at = current_timestamp()
WHEN NOT MATCHED THEN INSERT
  (Table_Name, Control_Id, Period_Month, Source_System, Metric, Metric_Definition, Unit, Business_Audience, Tolerance_Pct, Result, _loaded_at)
  VALUES (s.Table_Name, s.Control_Id, s.Period_Month, s.Source_System, s.Metric, s.Metric_Definition, s.Unit, s.Business_Audience,
          s.Tolerance_Pct, 'AWAITING_BUSINESS', current_timestamp())
```

No `$` in definitions (§2). Never renumber `Control_Id`s once a business value exists.

**J2 — Enter business values.** Generated with every row NULL, so running it unedited is a no-op. A value needs the person and the report it came from; a waiver needs a reason and can't carry a value. Write the number as a plain numeric literal (`905398.49`), with no `$`, commas or quotes.

```sql
%sql
MERGE INTO IDENTIFIER(v_control) t
USING (
  SELECT '{entity}' AS Table_Name, Control_Id,
    CAST(Business_Value AS DECIMAL(38,4)) AS Business_Value,
    CASE WHEN Business_Value IS NOT NULL AND (NULLIF(TRIM(Provided_By), '') IS NULL OR NULLIF(TRIM(Source_Report), '') IS NULL)
         THEN RAISE_ERROR(CONCAT('Value for ', Control_Id, ' needs Provided_By and Source_Report'))
         ELSE CAST(Provided_By AS STRING) END AS Provided_By,
    CAST(Source_Report AS STRING) AS Source_Report,
    CASE WHEN Waived_Reason IS NOT NULL AND Business_Value IS NOT NULL
         THEN RAISE_ERROR(CONCAT('Control ', Control_Id, ': give a value or a waiver, not both'))
         ELSE CAST(Waived_Reason AS STRING) END AS Waived_Reason
  FROM VALUES
    -- Business_Value: number from the report. Provided_By: 'Name, role'. Source_Report: report or screen name.
    -- Waived_Reason (reviewer only): why no number will come. Leave both NULL to skip.
    ('C1', NULL, NULL, NULL, NULL)
    -- , ('C2', NULL, NULL, NULL, NULL)
  AS v(Control_Id, Business_Value, Provided_By, Source_Report, Waived_Reason)
) s
ON t.Table_Name = s.Table_Name AND t.Control_Id = s.Control_Id
WHEN MATCHED AND (s.Business_Value IS NOT NULL OR s.Waived_Reason IS NOT NULL) THEN UPDATE SET
  t.Business_Value = s.Business_Value, t.Provided_By = s.Provided_By, t.Source_Report = s.Source_Report,
  t.Waived_Reason = s.Waived_Reason, t.Provided_At = current_timestamp(), t.Entered_By = current_user(),
  t._loaded_at = current_timestamp()
```

**Who may fill it in:** a business value, like a business answer (§2 I2b), may be typed by the reviewer, or by the agent when the user supplies the number in the session with the person and report it came from. A **waiver** is a decision: only the reviewer writes it.

**J3 — Compare to silver.** Recomputes the silver side for every control point and sets `Result`. Never touches the business columns. Reuse B1's expressions exactly (same date column, same child aggregation, same amount `COALESCE`).

```sql
%sql
MERGE INTO IDENTIFIER(v_control) t
USING (
  WITH silver AS (
    -- Same grain and expressions as B1. Add one column per extra metric J1 seeds.
    SELECT DATE_TRUNC('MONTH', e.{business_date})::DATE AS Period_Month, e._source_system AS Source_System,
      CAST(COUNT(*) AS DECIMAL(38,4)) AS row_count,
      CAST(SUM(c.amount) AS DECIMAL(38,4)) AS amount_total
    FROM IDENTIFIER(v_{entity}) e
    LEFT JOIN (SELECT {pk}, SUM(COALESCE({amount_col_a}, {amount_col_b})) AS amount FROM IDENTIFIER(v_{child}) GROUP BY {pk}) c
      ON c.{pk} = e.{pk}
    GROUP BY ALL
  ), silver_long AS (
    SELECT Period_Month, Source_System, Metric, Value
    FROM silver LATERAL VIEW STACK(2, 'row_count', row_count, 'amount_total', amount_total) m AS Metric, Value
  ), cp AS (
    SELECT Table_Name, Control_Id, Period_Month, Source_System, Metric FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}'
  )
  SELECT cp.Table_Name, cp.Control_Id, COALESCE(SUM(l.Value), 0) AS Silver_Value
  FROM cp LEFT JOIN silver_long l
    ON l.Period_Month = cp.Period_Month AND l.Metric = cp.Metric
   AND (cp.Source_System IS NULL OR l.Source_System = cp.Source_System)
  GROUP BY cp.Table_Name, cp.Control_Id
) s
ON t.Table_Name = s.Table_Name AND t.Control_Id = s.Control_Id
WHEN MATCHED THEN UPDATE SET
  t.Silver_Value = s.Silver_Value,
  t.Variance = s.Silver_Value - t.Business_Value,
  t.Variance_Pct = CASE WHEN t.Business_Value IS NULL OR t.Business_Value = 0 THEN NULL
                        ELSE ROUND(100 * ABS(s.Silver_Value - t.Business_Value) / ABS(t.Business_Value), 4) END,
  t.Result = CASE WHEN t.Waived_Reason IS NOT NULL THEN 'WAIVED'
                  WHEN t.Business_Value IS NULL THEN 'AWAITING_BUSINESS'
                  WHEN t.Business_Value = 0 THEN IF(s.Silver_Value = 0, 'PASS', 'FAIL')
                  WHEN 100 * ABS(s.Silver_Value - t.Business_Value) / ABS(t.Business_Value) <= t.Tolerance_Pct THEN 'PASS'
                  ELSE 'FAIL' END,
  t.Data_As_Of = v_data_as_of, t.Computed_At = current_timestamp(), t._loaded_at = current_timestamp();

SELECT Control_Id, Period_Month, COALESCE(Source_System, 'all') AS source_system, Metric, Unit, Metric_Definition,
  Business_Value, Silver_Value, Variance, Variance_Pct, Tolerance_Pct, Result, Provided_By, Source_Report, Data_As_Of
FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}' ORDER BY Control_Id
```

The `{amount_col_a}` / `{amount_col_b}` join is the B1 pattern for amounts on child rows; drop it when the entity carries its own amount, and drop `amount_total` when it has none.

**After J3 shows a `FAIL`** (Resolve): add a `RECON` finding per failing control, with evidence `J3 → C2 2026-03 amount_total: silver USD 905,398.49 vs business USD 912,004.10 (0.72%, tolerance 0.5%) from {Source_Report}`, severity `BLOCKER` when `Variance_Pct` is more than twice the tolerance and `MAJOR` otherwise, and route `ASK_BUSINESS` or `FIX` according to the cause the other cells show. It goes through the normal decision flow (Phase 3 Step 0 keeps existing ids).

**Verifying (part of the Phase 3 coverage gate):** after the first run, every control row is `AWAITING_BUSINESS` with a non-NULL `Silver_Value`; rerunning J1 inserts 0 rows; running J2 unedited updates 0 rows.

## §9 `_acceptance_signoff` — business sign-off (cells I1, J4–J5)

The business owner's sign-off on one silver table, at one data watermark, with the caveats they accepted. Append-only: a new sign-off is a new row; a revocation sets `Revoked_*` on the existing row.

```sql
%sql
CREATE TABLE IF NOT EXISTS IDENTIFIER(v_signoff) (
  Table_Name                   STRING    NOT NULL COMMENT 'Silver entity signed off',
  Signoff_Id                   STRING    NOT NULL COMMENT 'uuid()',
  Business_Owner               STRING    NOT NULL COMMENT 'Person who signed off (name, not a login)',
  Business_Role                STRING             COMMENT 'Their role, e.g. Billing manager',
  Signed_At                    TIMESTAMP NOT NULL COMMENT 'When the sign-off was recorded',
  Signoff_Source               STRING             COMMENT 'meeting: {title, date} | email: {subject} | ticket: {id}',
  Data_As_Of                   DATE               COMMENT 'v_data_as_of the business reviewed',
  Acceptance_Status_At_Signoff STRING             COMMENT 'Entity acceptance status (§3) at sign-off',
  Findings_At_Signoff          INT                COMMENT 'Number of findings at sign-off; more findings later makes the sign-off STALE',
  Controls_Pass_At_Signoff     INT                COMMENT 'Control points PASS or WAIVED at sign-off',
  Caveats_Accepted             STRING             COMMENT 'DEFER items (id + title) the business accepted as caveats',
  Recorded_By                  STRING    NOT NULL COMMENT 'current_user() who ran J4',
  Revoked_At                   TIMESTAMP          COMMENT 'Set when the sign-off is withdrawn',
  Revoke_Reason                STRING             COMMENT 'Why it was withdrawn',
  _loaded_at                   TIMESTAMP NOT NULL COMMENT 'UTC timestamp of last write',
  CONSTRAINT pk_acceptance_signoff PRIMARY KEY (Table_Name, Signoff_Id)
)
CLUSTER BY (Table_Name)
COMMENT 'Silver acceptance business sign-off. Append-only; written only by a human via J4. Never drop or recreate.'
```

**Sign-off status** (derived by J5 from the latest row; never stored):

| Status | Rule |
|---|---|
| `NOT_SIGNED` | No sign-off row |
| `SIGNED_OFF` | Latest row not revoked, acceptance status still `ACCEPTED*`, every control `PASS`/`WAIVED`, finding count not above `Findings_At_Signoff` |
| `STALE` | Latest row not revoked, but one of those no longer holds (a finding reopened or was added, a control failed). Ask the business owner to re-sign |
| `REVOKED` | Latest row has `Revoked_At` |

**J4 — Record business sign-off.** Generated with every value NULL, so running it unedited inserts nothing. It refuses (raises) while the table isn't accepted or any control is `AWAITING_BUSINESS` / `FAIL`, so a sign-off can't be recorded early. **Only a human runs it with values**: the agent never records a sign-off, even when told the business agreed; it tells the reviewer the table is ready and where J4 is.

```sql
%sql
INSERT INTO IDENTIFIER(v_signoff)
  (Table_Name, Signoff_Id, Business_Owner, Business_Role, Signed_At, Signoff_Source, Data_As_Of,
   Acceptance_Status_At_Signoff, Findings_At_Signoff, Controls_Pass_At_Signoff, Caveats_Accepted,
   Recorded_By, Revoked_At, Revoke_Reason, _loaded_at)
SELECT '{entity}', uuid(), s.Business_Owner, s.Business_Role, current_timestamp(), s.Signoff_Source, v_data_as_of,
  CASE WHEN st.n = 0 THEN 'ACCEPTED (no findings)' WHEN st.defer_n > 0 THEN 'ACCEPTED_WITH_DEFERRALS' ELSE 'ACCEPTED' END,
  CAST(st.n AS INT), CAST(st.ctl_ok AS INT), st.caveats, current_user(), CAST(NULL AS TIMESTAMP), CAST(NULL AS STRING), current_timestamp()
FROM (SELECT * FROM VALUES
        -- Business_Owner: 'Name'. Business_Role: 'Billing manager'. Signoff_Source: 'meeting: Billing review 2026-12-22'.
        (CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS STRING))
      AS v(Business_Owner, Business_Role, Signoff_Source)) s
CROSS JOIN (
  SELECT
    (SELECT COUNT(*) FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}') AS n,
    (SELECT COUNT_IF(Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS')) FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}') AS open_n,
    (SELECT COUNT_IF(Decision = 'DEFER') FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}') AS defer_n,
    (SELECT ARRAY_JOIN(COLLECT_LIST(CONCAT(Item_Id, ' ', Title)), '; ') FROM IDENTIFIER(v_decision)
      WHERE Table_Name = '{entity}' AND Decision = 'DEFER') AS caveats,
    (SELECT COUNT(*) FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}') AS ctl_n,
    (SELECT COUNT_IF(Result IN ('PASS', 'WAIVED')) FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}') AS ctl_ok
) st
WHERE CASE WHEN NULLIF(TRIM(s.Business_Owner), '') IS NULL THEN FALSE
           WHEN st.open_n > 0 THEN RAISE_ERROR(CONCAT('Cannot sign off {entity}: ', st.open_n, ' findings still open (I4)'))
           WHEN st.ctl_n > st.ctl_ok THEN RAISE_ERROR(CONCAT('Cannot sign off {entity}: ', st.ctl_n - st.ctl_ok, ' control points not PASS or WAIVED (J3)'))
           WHEN NULLIF(TRIM(s.Signoff_Source), '') IS NULL THEN RAISE_ERROR('Signoff_Source is required')
           ELSE TRUE END
```

The `CASE` checks the owner first, so the unedited cell never raises. An entity with 0 decision rows may be signed off only if section G says "no findings" (§3).

**Revoking** (reviewer, by hand; not a generated cell): `UPDATE IDENTIFIER(v_signoff) SET Revoked_At = current_timestamp(), Revoke_Reason = '…', _loaded_at = current_timestamp() WHERE Table_Name = '{entity}' AND Signoff_Id = '…'`.

**J5 — Sign-off status.**

```sql
%sql
WITH latest AS (
  SELECT * FROM IDENTIFIER(v_signoff) WHERE Table_Name = '{entity}' ORDER BY Signed_At DESC LIMIT 1
), st AS (
  SELECT
    (SELECT COUNT(*) FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}') AS findings_now,
    (SELECT COUNT_IF(Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS')) FROM IDENTIFIER(v_decision) WHERE Table_Name = '{entity}') AS open_now,
    (SELECT COUNT(*) FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}') AS controls,
    (SELECT COUNT_IF(Result IN ('PASS', 'WAIVED')) FROM IDENTIFIER(v_control) WHERE Table_Name = '{entity}') AS controls_ok
)
SELECT
  CASE WHEN l.Signoff_Id IS NULL THEN 'NOT_SIGNED'
       WHEN l.Revoked_At IS NOT NULL THEN 'REVOKED'
       WHEN st.open_now > 0 OR st.controls > st.controls_ok OR st.findings_now > l.Findings_At_Signoff THEN 'STALE'
       ELSE 'SIGNED_OFF' END AS signoff_status,
  CASE WHEN st.open_now = 0 AND st.controls = st.controls_ok THEN 'yes' ELSE 'no' END AS ready_for_signoff,
  l.Business_Owner, l.Business_Role, l.Signed_At, l.Signoff_Source, l.Data_As_Of, l.Caveats_Accepted,
  st.findings_now, st.open_now, st.controls, st.controls_ok
FROM st LEFT JOIN latest l ON TRUE
```

**Verifying (Phase 3 gate):** J4 unedited inserts 0 rows and doesn't raise; J5 returns `NOT_SIGNED`.

## §10 Readiness — `acceptance_readiness.md` and the readiness query

One page that answers "where are we, and who are we waiting on?" for a business owner or an executive. Written at Finalize, refreshed at every Resolve, and regenerated whenever the user asks for acceptance status. The same query feeds page 1 of the acceptance dashboard ([dashboard-spec.md](dashboard-spec.md)).

**Readiness query** (one row per silver table; run in the scratchpad with real names):

```sql
WITH entities AS (
  SELECT table_name AS Table_Name
  FROM {silver_catalog}.information_schema.tables
  WHERE table_schema = '{silver_schema}' AND NOT startswith(table_name, '_')
), d AS (
  SELECT Table_Name, COUNT(*) AS findings,
    COUNT_IF(Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS')) AS open_items,
    COUNT_IF(Decision = 'PENDING') AS pending_review,
    COUNT_IF(Decision = 'FIX') AS fixes_open,
    COUNT_IF(Decision = 'DEFER') AS deferred,
    COUNT_IF(Severity = 'BLOCKER' AND Decision IN ('PENDING', 'FIX', 'ASK_BUSINESS', 'DEFER')) AS blockers,
    COUNT_IF(Business_Question IS NOT NULL AND Business_Answer IS NULL AND Decision IN ('PENDING', 'ASK_BUSINESS')) AS questions_waiting,
    COUNT_IF(Business_Answer IS NOT NULL AND Decision IN ('PENDING', 'ASK_BUSINESS')) AS answered_awaiting_decision
  FROM {silver_catalog}.{silver_schema}._acceptance_decision GROUP BY Table_Name
), c AS (
  SELECT Table_Name, COUNT(*) AS controls,
    COUNT_IF(Result IN ('PASS', 'WAIVED')) AS controls_ok,
    COUNT_IF(Result = 'AWAITING_BUSINESS') AS numbers_waiting,
    COUNT_IF(Result = 'FAIL') AS controls_failed
  FROM {silver_catalog}.{silver_schema}._acceptance_control_total GROUP BY Table_Name
), s AS (
  SELECT Table_Name, Business_Owner, Business_Role, Signed_At, Revoked_At, Findings_At_Signoff
  FROM {silver_catalog}.{silver_schema}._acceptance_signoff
  QUALIFY ROW_NUMBER() OVER (PARTITION BY Table_Name ORDER BY Signed_At DESC) = 1
)
SELECT e.Table_Name,
  COALESCE(d.findings, 0) AS findings, COALESCE(d.open_items, 0) AS open_items,
  COALESCE(d.pending_review, 0) AS pending_review, COALESCE(d.fixes_open, 0) AS fixes_open,
  COALESCE(d.blockers, 0) AS blockers, COALESCE(d.questions_waiting, 0) AS questions_waiting,
  COALESCE(d.answered_awaiting_decision, 0) AS answered_awaiting_decision,
  COALESCE(c.controls, 0) AS controls, COALESCE(c.controls_ok, 0) AS controls_ok,
  COALESCE(c.numbers_waiting, 0) AS numbers_waiting, COALESCE(c.controls_failed, 0) AS controls_failed,
  CASE WHEN d.Table_Name IS NULL THEN 'NO_DECISION_ROWS'
       WHEN d.open_items > 0 THEN CONCAT('OPEN (', d.open_items, ' of ', d.findings, ' items open)')
       WHEN d.deferred > 0 THEN 'ACCEPTED_WITH_DEFERRALS'
       ELSE 'ACCEPTED' END AS acceptance_status,
  CASE WHEN s.Table_Name IS NULL THEN 'NOT_SIGNED'
       WHEN s.Revoked_At IS NOT NULL THEN 'REVOKED'
       WHEN COALESCE(d.open_items, 0) > 0 OR COALESCE(c.controls, 0) > COALESCE(c.controls_ok, 0)
            OR COALESCE(d.findings, 0) > s.Findings_At_Signoff THEN 'STALE'
       ELSE 'SIGNED_OFF' END AS signoff_status,
  CASE WHEN d.Table_Name IS NOT NULL AND d.open_items = 0 AND COALESCE(c.controls, 0) = COALESCE(c.controls_ok, 0)
       THEN 'yes' ELSE 'no' END AS ready_for_signoff,
  s.Business_Owner, s.Business_Role, s.Signed_At
FROM entities e
LEFT JOIN d USING (Table_Name) LEFT JOIN c USING (Table_Name) LEFT JOIN s USING (Table_Name)
ORDER BY CASE WHEN COALESCE(d.blockers, 0) > 0 THEN 0 ELSE 1 END, e.Table_Name
```

`NO_DECISION_ROWS` covers both "not run yet" and "ran with no findings"; the readiness page resolves it from `acceptance_state.md` (`NOT_RUN` or `ACCEPTED (no findings)`), the dashboard shows it as is. Statuses follow §3 and §9 exactly.

**Waiting on the business, by audience:**

```sql
SELECT Business_Audience, SUM(questions) AS questions, SUM(numbers) AS numbers
FROM (
  SELECT Business_Audience, 1 AS questions, 0 AS numbers FROM {silver_catalog}.{silver_schema}._acceptance_decision
  WHERE Business_Question IS NOT NULL AND Business_Answer IS NULL AND Decision IN ('PENDING', 'ASK_BUSINESS')
  UNION ALL
  SELECT Business_Audience, 0, 1 FROM {silver_catalog}.{silver_schema}._acceptance_control_total
  WHERE Result = 'AWAITING_BUSINESS'
) GROUP BY ALL ORDER BY questions + numbers DESC
```

Count distinct questions (deduped in the packet) when the same question spans entities: take the packet count for the page, and use the query only to cross-check.

**`docs/.pipeline/handoffs/silver/acceptance_readiness.md`:**

```markdown
# Acceptance readiness — {domain} silver
{YYYY-MM-DD} · Data as of {v_data_as_of} · Dashboard: [{Domain} Silver Acceptance Dashboard]({link})

**{s} of {N} tables signed off · {r} ready for sign-off · {o} still open · {b} go-live blockers**

## Waiting on the business
| For | Questions | Numbers to send | Packet section |
|---|---|---|---|

## Ready for business sign-off
| Table | Ask | Where |
|---|---|---|
| {entity} | {business owner or audience} | `src/silver/acceptance/acceptance_{entity}`, cell J4 |

## Go-live blockers
| Table | Item | Title | Waiting on |
|---|---|---|---|
{every BLOCKER row not ACCEPT; "Waiting on" = business ({audience}) / reviewer / fix (domain-sync) / deferred}

## Waiting on the reviewer
* {n} findings to review across {k} tables · {n} answered questions awaiting a decision · {n} fixes rerun and awaiting recheck

## Waiting on fixes
* {n} FIX items routed to `domain-sync` (`acceptance_fix_brief.md`)

## Table status
| Table | Acceptance | Sign-off | Open | Blockers | Controls OK | Ready |
|---|---|---|---|---|---|---|
```

Every number comes from the queries above, run in the session that writes the page. Write it for someone who will read nothing else: no column names, no cell ids except "cell J4", and no engineering detail; link the summary and packet for that. Omit any section with nothing in it, except the headline.
