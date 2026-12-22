# Acceptance Notebook Template

Canonical structure for `src/silver/acceptance/acceptance_{entity}`. Cell titles, section letters and finding IDs are stable across entities so reviewers and the Resolve phase can rely on them. Reference implementation: Ridgeline Energy `meter_to_cash` → `src/silver/acceptance/acceptance_bill`.

Placeholders: `{entity}`, `{Entity}`, `{pk}`, `{bk}` (silver business-key column), and per source branch `{SRC}` (the `_source_system` value), `{src_tbl_var}` (session variable for the bronze table), `{src_key_expr}` (bronze expression that becomes `{bk}`), `{src_date_expr}`, `{src_filter_predicate}` (the pipeline's keep-row WHERE condition for that source; `TRUE` if none).

## Cell order

| # | Title | Lang | Required for |
|---|---|---|---|
| 1 | Acceptance Header | md | all |
| 2 | Runtime Parameters | python | all |
| 2a | A0. Data As-Of | sql | all |
| 3 | A. Reconciliation — Notes | md | all |
| 4 | A1. Row and Key Reconciliation by Source | sql | all |
| 5 | A2. Key-Level Anti-Join | sql | all |
| 6 | B. Business Reconciliation Pack — Notes | md | facts, any entity with amounts |
| 7 | B1. Monthly Counts and Totals | sql | facts, any entity with amounts |
| 8 | B2. Child Coverage and Amount Columns by Source | sql | entities with child rows / amounts |
| 9 | C. Cutover Integrity — Notes | md | entities with a migration or source switch |
| 10+ | C1… | sql | same |
| … | D. Grain Probes — Notes, D1… | md / sql | all (at least one grain probe) |
| … | E. Logic and Population Probes — Notes, E1 status values, E2 per-source population, E3 logic checks, E4 distributions | md / sql | E2 for every multi-source entity; E3 for every entity with dates or derived values |
| … | F. Trace Pack — Notes, F0 Build Trace Sample, F1 Bronze Only, F. Reviewer Expectations, F2 Reveal | md / sql | all |
| … | G. Findings Register | md | all |
| … | H. Business Question Packet | md | all (may say "no questions") |
| … | I. Decisions — Notes, I1 Create, I2 Seed, I2b Record Business Answers, I3 Record Decisions, I4 Rollup | md / sql | all |
| … | J. Business Tie-Out and Sign-Off — Notes, J1 Seed Control Points, J2 Enter Business Values, J3 Compare to Silver (J1–J3: facts, any entity with amounts), J4 Record Business Sign-Off, J5 Sign-Off Status (J4–J5: all) | md / sql | all |

Skip a section only when its probe doesn't apply, and say so in one line in the section C/D notes (e.g. "single source, no cutover").

---

## 1. Acceptance Header (md)

```markdown
%md
# {entity} — Silver Acceptance

**Entity:** `{silver_schema}.{entity}` ({type}, grain: {grain}, PK `{pk}` = {key derivation})
**Pipeline:** `{pipeline path}` — {source branch summary, e.g. Oracle `ci_bill` UNION ALL SAP `erch`}
**Risk tier:** {Simple | Standard | Complex} ({why}) — **time budget {0.5 | 1 | 2–3} developer-days**
**Companion:** `src/silver/validation/narrative_{entity}` — read it first, then this notebook.
**Data as of:** {v_data_as_of from A0, e.g. 2026-09-28} (latest `{business_date}` in silver) · silver refreshed {latest refresh time}. Every count below is at this watermark.

## Validation vs. acceptance
| Already proven by validation (`narrative_{entity}`) | What this notebook adds |
|---|---|
| {list the validation checks actually present} | {list sections A–I that apply} |

## Known gaps going in
* {GAP columns, deferred FKs, accepted exceptions from validation_summary.md}

## How to use this notebook
1. Run all cells (or let the job run them). Every query is read-only except section I, which writes only to `_acceptance_decision`.
2. Read each section's **What to look for** note before its results.
3. In section F, write down what you expect **before** running the reveal cell.
4. Record a decision per finding: `ACCEPT` · `FIX` (route to `domain-sync`) · `ASK_BUSINESS` · `DEFER`. Either edit and run I3, or tell Genie Code in chat ("accept F5; fix F6, the narrative names the wrong table"): it shows you the rows and asks before writing. Rerunning never overwrites a decision you've made. Business sign-off (J4) is always done by the business owner in the notebook.
5. The table is accepted when the rollup shows no `PENDING`, `FIX` or `ASK_BUSINESS` items (`ACCEPTED`, or `ACCEPTED_WITH_DEFERRALS` if any item is `DEFER`; deferred items become caveats on the published domain).
```

## 2. Runtime Parameters (python)

One widget per catalog/schema actually used, plus `cutover_date` (if section C applies) and `trace_n`. Defaults are the real project values. Every SQL cell reads tables through session variables.

```python
# Runtime parameters -> session variables used by every SQL cell below (IDENTIFIER(v_*)).
import re, datetime

DEFAULTS = {
    "silver_catalog": "{silver_catalog}",
    "silver_schema":  "{silver_schema}",
    "bronze_catalog": "{bronze_catalog}",
    "{src1}_schema":  "{bronze_schema_1}",
    "{src2}_schema":  "{bronze_schema_2}",
    "cutover_date":   "{YYYY-MM-DD}",   # omit if no cutover
    "trace_n":        "10",
}
for k, v in DEFAULTS.items():
    dbutils.widgets.text(k, v)
# A widget that already exists keeps its old value even when the default changes, so fall back on blank.
p = {k: (dbutils.widgets.get(k).strip() or v) for k, v in DEFAULTS.items()}

for k in p:
    if k.endswith(("_catalog", "_schema")) and not re.fullmatch(r"[A-Za-z0-9_]+", p[k]):
        raise ValueError(f"Invalid identifier for {k}: {p[k]!r}")
cutover = datetime.date.fromisoformat(p["cutover_date"]) if "cutover_date" in p else None
trace_n = int(p["trace_n"])
if not 2 <= trace_n <= 100:
    raise ValueError("trace_n must be between 2 and 100")

silver = f"{p['silver_catalog']}.{p['silver_schema']}"
tables = {
    "v_{entity}":   f"{silver}.{entity}",
    "v_decision":   f"{silver}._acceptance_decision",
    "v_control":    f"{silver}._acceptance_control_total",
    "v_signoff":    f"{silver}._acceptance_signoff",
    # one entry per bronze source table and per related silver table used by the probes
    "v_{src1_tbl}": f"{p['bronze_catalog']}.{p['{src1}_schema']}.{src1_tbl}",
}
for var, name in tables.items():
    spark.sql(f"DECLARE OR REPLACE VARIABLE {var} STRING DEFAULT '{name}'")
if cutover:
    spark.sql(f"DECLARE OR REPLACE VARIABLE v_cutover DATE DEFAULT DATE'{cutover.isoformat()}'")
spark.sql(f"DECLARE OR REPLACE VARIABLE v_trace_n INT DEFAULT {trace_n}")

for var, name in tables.items():
    print(f"{var:<14} = {name}")
print(f"v_cutover      = {cutover}\nv_trace_n      = {trace_n}")
```

The f-string interpolation is safe only because every identifier has passed the regex and the date/int have been parsed. Keep that validation.

## 2a. A0. Data As-Of (sql)

The watermark every count in the notebook is computed at. I2, J1 and J3 write it with the evidence, and the header, packet and sign-off quote it, so the business compares against the same window.

```sql
%sql
DECLARE OR REPLACE VARIABLE v_data_as_of DATE;
SET VAR v_data_as_of = (SELECT MAX(CAST({business_date} AS DATE)) FROM IDENTIFIER(v_{entity}));

SELECT _source_system AS source_system, COUNT(*) AS silver_rows,
  MIN(CAST({business_date} AS DATE)) AS first_business_date, MAX(CAST({business_date} AS DATE)) AS last_business_date,
  v_data_as_of AS data_as_of
FROM IDENTIFIER(v_{entity}) GROUP BY ALL ORDER BY 1
```

`{business_date}` is the entity's main business date (bill date, read time, payment date). For an entity with no business date (most reference dims), use the latest load timestamp the pipeline writes (`MAX(_loaded_at)`), and say so in the header. A source whose `last_business_date` is well before `v_data_as_of` is a finding candidate (a stalled extract or a finished migration): check C and E before raising it.

---

## A. Reconciliation

**Notes (md):** "Every source row is `RECONCILED` and `unexplained_row_diff = 0`. Rows dropped by pipeline expectations are counted in `bronze_null_keys` (or a named filter column) so they aren't unexplained. A2 checks key by key."

`filtered_rows` counts rows the pipeline drops on purpose (e.g. excludes migrated records). Use the pipeline's own filter predicate, negated, per source; with no filter it is `0`. It is subtracted in both `unexplained_row_diff` and the `status` test, so a filtered entity can still be `RECONCILED`. Name the filter in the A notes.

### A1. Row and Key Reconciliation by Source

```sql
%sql
WITH bronze AS (
  SELECT '{SRC1}' AS source_system, COUNT(*) AS bronze_rows,
    COUNT(DISTINCT NULLIF({src1_key_expr}, '')) AS bronze_distinct_keys,
    COUNT_IF({src1_key_expr} IS NULL OR {src1_key_expr} = '') AS bronze_null_keys,
    COUNT_IF({src1_raw_date} IS NOT NULL AND TRY_TO_DATE({src1_raw_date}, '{fmt1}') IS NULL) AS date_parse_failures,
    COUNT_IF(_rescued_data IS NOT NULL) AS rescued_rows,
    COUNT_IF(NULLIF({src1_key_expr}, '') IS NOT NULL AND NOT ({src1_filter_predicate})) AS filtered_rows  -- 0 if no filter
  FROM IDENTIFIER(v_{src1_tbl})
  UNION ALL
  SELECT '{SRC2}', COUNT(*), COUNT(DISTINCT NULLIF({src2_key_expr}, '')),
    COUNT_IF({src2_key_expr} IS NULL OR {src2_key_expr} = ''),
    COUNT_IF({src2_raw_date} IS NOT NULL AND TRY_TO_DATE({src2_raw_date}, '{fmt2}') IS NULL),
    COUNT_IF(_rescued_data IS NOT NULL),
    COUNT_IF(NULLIF({src2_key_expr}, '') IS NOT NULL AND NOT ({src2_filter_predicate}))
  FROM IDENTIFIER(v_{src2_tbl})
), silver AS (
  SELECT _source_system AS source_system, COUNT(*) AS silver_rows, COUNT(DISTINCT {pk}) AS silver_distinct_pk
  FROM IDENTIFIER(v_{entity}) GROUP BY _source_system
)
SELECT b.*, s.silver_rows, s.silver_distinct_pk,
  b.bronze_rows - b.bronze_null_keys - b.filtered_rows - s.silver_rows AS unexplained_row_diff,
  CASE WHEN b.bronze_rows - b.bronze_null_keys - b.filtered_rows = s.silver_rows
        AND s.silver_rows = s.silver_distinct_pk
        AND b.bronze_distinct_keys = b.bronze_rows - b.bronze_null_keys
       THEN 'RECONCILED' ELSE 'INVESTIGATE' END AS status
FROM bronze b FULL OUTER JOIN silver s USING (source_system)
ORDER BY source_system
```

`{srcN_key_expr}` must be the same expression the pipeline uses (e.g. `TRIM(BILL_ID)`; composite keys → `CONCAT_WS('|', TRIM(a), TRIM(b))`). For entities whose bronze grain differs from silver (aggregations, dedup), replace `bronze_rows` with the count at silver grain and say so in the notes.

### A2. Key-Level Anti-Join

```sql
%sql
WITH bronze_keys AS (
  SELECT '{SRC1}' AS source_system, {src1_key_expr} AS {bk} FROM IDENTIFIER(v_{src1_tbl})
  WHERE NULLIF({src1_key_expr}, '') IS NOT NULL AND ({src1_filter_predicate})  -- drop the AND if no filter
  UNION ALL
  SELECT '{SRC2}', {src2_key_expr} FROM IDENTIFIER(v_{src2_tbl})
  WHERE NULLIF({src2_key_expr}, '') IS NOT NULL AND ({src2_filter_predicate})
), silver_keys AS (
  SELECT _source_system AS source_system, {bk} FROM IDENTIFIER(v_{entity})
)
SELECT COALESCE(b.source_system, s.source_system) AS source_system,
  COUNT_IF(s.{bk} IS NULL) AS in_bronze_not_silver,
  COUNT_IF(b.{bk} IS NULL) AS in_silver_not_bronze,
  COUNT_IF(b.{bk} IS NOT NULL AND s.{bk} IS NOT NULL) AS matched
FROM bronze_keys b FULL OUTER JOIN silver_keys s
  ON b.source_system = s.source_system AND b.{bk} = s.{bk}
GROUP BY 1 ORDER BY 1
```

---

## B. Business Reconciliation Pack (facts / amounts)

**Notes (md):** explain what the business should compare it to, how amounts are computed, which amount column each source fills, and what to look for (missing months, unusual counts, cancelled rows carrying amounts).

### B1. Monthly Counts and Totals

Aggregate children per parent **first**, then join (Critical Rule 12). If the entity carries its own amounts, drop the CTE and sum directly.

```sql
%sql
WITH child AS (
  SELECT {pk}, COUNT(*) AS child_count, SUM(COALESCE({amount_col_a}, {amount_col_b})) AS amount
  FROM IDENTIFIER(v_{child}) GROUP BY {pk}
)
SELECT DATE_TRUNC('MONTH', e.{business_date})::DATE AS period_month, e._source_system AS source_system, e.{status_col},
  COUNT(*) AS {entity}_count, COUNT(c.{pk}) AS with_children, SUM(c.child_count) AS child_count, SUM(c.amount) AS total_amount
FROM IDENTIFIER(v_{entity}) e LEFT JOIN child c ON c.{pk} = e.{pk}
GROUP BY ALL ORDER BY period_month, source_system, e.{status_col}
```

### B2. Child Coverage and Amount Columns by Source

```sql
%sql
WITH child AS (
  SELECT {pk}, _source_system, COUNT(*) AS child_count,
    COUNT({amount_col_a}) AS with_{amount_col_a}, COUNT({amount_col_b}) AS with_{amount_col_b}
  FROM IDENTIFIER(v_{child}) GROUP BY ALL
)
SELECT COALESCE(e._source_system, c._source_system) AS source_system,
  COUNT_IF(e.{pk} IS NOT NULL AND c.{pk} IS NULL) AS parents_without_children,
  COUNT_IF(e.{pk} IS NULL) AS child_parent_ids_without_parent,
  SUM(c.child_count) AS total_children,
  SUM(c.with_{amount_col_a}) AS with_{amount_col_a}, SUM(c.with_{amount_col_b}) AS with_{amount_col_b},
  SUM(c.child_count) - SUM(c.with_{amount_col_a}) - SUM(c.with_{amount_col_b}) AS children_with_no_amount
FROM IDENTIFIER(v_{entity}) e FULL OUTER JOIN child c ON c.{pk} = e.{pk}
GROUP BY 1 ORDER BY 1
```

(The `no_amount` arithmetic assumes each source fills exactly one of the two columns; adjust if not.)

---

## C. Cutover Integrity (migrations / source switches)

**Notes (md):** which population moved, on what date, which system is the record for whom, and that `expectation = OK` on every row.

```sql
%sql
WITH bronze AS (
  SELECT '{SRC1}' AS source_system, COALESCE(TRIM(a.{segment_col}), '(no match)') AS segment,
    TRY_TO_DATE(b.{src1_raw_date}, '{fmt1}') AS d
  FROM IDENTIFIER(v_{src1_tbl}) b LEFT JOIN IDENTIFIER(v_{segment_tbl}) a ON TRIM(a.{join_key}) = TRIM(b.{join_key})
  UNION ALL
  SELECT '{SRC2}', '{label for migrated population}', TRY_TO_DATE({src2_raw_date}, '{fmt2}') FROM IDENTIFIER(v_{src2_tbl})
)
SELECT source_system, segment, CASE WHEN d < v_cutover THEN 'pre_cutover' ELSE 'post_cutover' END AS period,
  COUNT(*) AS row_count, MIN(d) AS first_date, MAX(d) AS last_date,
  CASE
    WHEN source_system = '{SRC1}' AND segment = '{migrated segment}' AND d >= v_cutover THEN 'INVESTIGATE: migrated segment still in old system after cutover'
    WHEN source_system = '{SRC2}' AND d < v_cutover THEN 'INVESTIGATE: new system row before cutover'
    WHEN segment = '(no match)' THEN 'INVESTIGATE: row without segment'
    ELSE 'OK' END AS expectation
FROM bronze GROUP BY ALL ORDER BY source_system, segment, period
```

Always `TRIM` segment/division codes; CHAR-padded codes are common in legacy CIS extracts.

---

## D. Grain Probes

Pick from [probe-catalog.md](probe-catalog.md) §3. Typical cells:

* **Rows per upstream document** (e.g. SAP billing docs per print doc): `GROUP BY parent_doc` → distribution of children per parent.
* **Status × reason × link flag** in bronze (e.g. cancelled + rebill pairs).
* **Self-reference integrity:**

```sql
%sql
SELECT c._source_system AS source_system, COALESCE(p.{status_col}, '(orphan)') AS referenced_status,
  COUNT(*) AS child_rows,
  COUNT_IF(p.{pk} IS NOT NULL AND p.{business_date} > c.{business_date}) AS child_dated_before_parent,
  COUNT(DISTINCT c.{self_fk}) AS distinct_parents
FROM IDENTIFIER(v_{entity}) c LEFT JOIN IDENTIFIER(v_{entity}) p ON p.{pk} = c.{self_fk}
WHERE c.{self_fk} IS NOT NULL
GROUP BY ALL ORDER BY ALL
```

---

## E. Logic and Population Probes

### E1. Status / Category Vocabulary by Source

```sql
%sql
SELECT _source_system AS source_system, COALESCE({status_col}, '(null)') AS {status_col}, COUNT(*) AS row_count
FROM IDENTIFIER(v_{entity}) GROUP BY ALL ORDER BY ALL
```

### E2. Column Population by Source (mandatory for multi-source entities)

Include every non-GAP business column plus every populated FK. GAP columns are listed in the header, not here.

```sql
%sql
WITH by_src AS (
  SELECT _source_system AS source_system, COUNT(*) AS n,
    COUNT({col1}) AS {col1}, COUNT({col2}) AS {col2} -- … one per column
  FROM IDENTIFIER(v_{entity}) GROUP BY _source_system
)
SELECT source_system, column_name, populated, n AS total_rows, ROUND(100.0 * populated / n, 2) AS populated_pct
FROM by_src LATERAL VIEW STACK({k}, '{col1}', {col1}, '{col2}', {col2} /* … */) s AS column_name, populated
ORDER BY column_name, source_system
```

### E3. Logic Checks (expect all 0)

One `COUNT_IF` per rule, grouped by source. Common rules: end before start, due before issue, non-positive or implausible durations, future dates, created after business date, derived value inconsistent with its inputs.

### E4. Distributions

Min / median (`PERCENTILE_APPROX`) / max of numeric and derived columns, and distinct values of code columns, by source.

---

## F. Expectation-First Trace Pack

**Notes (md):** list the pick classes, then:
1. Run F0 and F1 (bronze only).
2. For at least 3 rows (one per edge class that exists), write down the expected silver value of each mapped column, including timezone conversions.
3. Run F2 and compare. Anything surprising is a finding.

### F0. Build Trace Sample

The sample lives in a session variable because temp views can't use `IDENTIFIER(variable)` and temp tables aren't available on serverless (probe-catalog §5).

```sql
%sql
DECLARE OR REPLACE VARIABLE v_trace_keys ARRAY<STRUCT<source_system STRING, {bk} STRING, pick_class STRING>>;

SET VAR v_trace_keys = (
  SELECT COLLECT_LIST(NAMED_STRUCT('source_system', source_system, '{bk}', {bk}, 'pick_class', pick_class))
  FROM (
    WITH pool AS (
      SELECT '{SRC1}' AS source_system, {src1_key_expr} AS {bk},
        CASE WHEN {edge_predicate_1} THEN 'edge: {edge label 1}'
             WHEN {edge_predicate_2} THEN 'edge: {edge label 2}'
             ELSE 'random' END AS pick_class,
        XXHASH64({src1_key_expr}) AS h, TRY_TO_DATE({src1_raw_date}, '{fmt1}') AS d
      FROM IDENTIFIER(v_{src1_tbl})
      UNION ALL
      SELECT '{SRC2}', {src2_key_expr},
        CASE WHEN {edge_predicate_3} THEN 'edge: {edge label 3}' ELSE 'random' END,
        XXHASH64({src2_key_expr}), TRY_TO_DATE({src2_raw_date}, '{fmt2}')
      FROM IDENTIFIER(v_{src2_tbl})
    ), picks AS (
      SELECT source_system, {bk}, pick_class,
        ROW_NUMBER() OVER (PARTITION BY source_system, pick_class ORDER BY h) AS rn
      FROM pool
    )
    SELECT source_system, {bk}, pick_class FROM picks
    WHERE (pick_class = 'random' AND rn <= GREATEST(1, v_trace_n DIV 2))
       OR (pick_class LIKE 'edge:%' AND rn <= 2)
    -- boundary rows (optional): UNION the last row before and first row after v_cutover
  )
);

SELECT SIZE(v_trace_keys) AS trace_rows;
```

Window functions (`COUNT(*) OVER (PARTITION BY parent_doc)`) are fine inside `pool` for edge classes like "shares a parent document".

### F1. Bronze Only

```sql
%sql
WITH k AS (SELECT * FROM (SELECT INLINE(v_trace_keys)))
SELECT k.pick_class, k.source_system, k.{bk},
  COALESCE(s1.{raw_col_a}, s2.{raw_col_a2}) AS raw_{a}  -- … every raw column that feeds a mapped silver column
FROM k
LEFT JOIN IDENTIFIER(v_{src1_tbl}) s1 ON k.source_system = '{SRC1}' AND {src1_key_expr_on_s1} = k.{bk}
LEFT JOIN IDENTIFIER(v_{src2_tbl}) s2 ON k.source_system = '{SRC2}' AND {src2_key_expr_on_s2} = k.{bk}
ORDER BY k.pick_class, k.source_system, k.{bk}
```

### F. Reviewer Expectations (md)

```markdown
%md
### Your expectations (fill in before running F2)
| {bk} | Field | I expect silver to show | Matched? |
|---|---|---|---|
| | | | |
```

### F2. Reveal

Same as F1 plus a `trace_status` column (`CASE WHEN e.{pk} IS NULL THEN 'MISSING IN SILVER' ELSE 'FOUND' END`) and each silver column placed directly after its raw source column. Join silver on `_source_system` + `{bk}`; for self-references also join the parent row and show its `{bk}`.

---

## G. Findings Register (md)

```markdown
%md
## G. Findings register
Each finding gives the evidence first (cell → value at generation on {YYYY-MM-DD}), then a hypothesis, then a suggested route. The decision is yours (section I).

| ID | Type | Severity | Evidence (cell → value at generation) | Hypothesis | Suggested route |
|---|---|---|---|---|---|
| **F1** | GRAIN | BLOCKER | D1 → … | … | ASK_BUSINESS (Q1) |

**Checked and clean (no finding):** {sections whose results were fully as expected}
```

Types: `GRAIN`, `BUSINESS_RULE`, `SEMANTIC`, `LOGIC`, `DOC`, `RECON`; severities `BLOCKER`, `MAJOR`, `MINOR` (definitions in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) §1). Order the register by severity, then id. Number findings `F1..Fn` per entity; IDs are the `Item_Id` in `_acceptance_decision`, so never renumber after seeding — retire an item by having the reviewer `DEFER` or `ACCEPT` it.

**Shared root cause:** when a finding has the same cause as a finding in another entity's notebook (for example the same keymap gap, source parsing defect or timezone rule), end its evidence with `Same root cause as {other_entity} F{k}`. Do this in G and in the I2 evidence text. Finalize groups these into the summary's cross-entity themes (decision-schema-and-handoffs §5).

* Use exactly that wording, with the **silver entity name** (`payment F10`), never the notebook name (`acceptance_payment F10`) or a paraphrase ("same gap as …", "repeats the … gap", "see …"). Finalize matches the literal marker; anything else is missed.
* Several causes: one marker per cause, separated by `; ` (`Same root cause as payment F10; Same root cause as meter_read F2`).
* To find candidates while authoring, query the findings already seeded for other entities: `SELECT Table_Name, Item_Id, Title, Evidence_Summary FROM IDENTIFIER(v_decision) WHERE Table_Name <> '{entity}' AND (Title ILIKE '%{keyword}%' OR Evidence_Summary ILIKE '%{keyword}%')` with keywords from the cause (`keymap`, `Europe/Berlin`, `CHAR-padded`, a source table name).

## H. Business Question Packet (md)

One question per business-facing finding, in this block:

```markdown
**Qn — {topic} (Fn)** · *For: {Business_Audience}* · Severity: {Severity}
{2–3 sentences in plain language with the motivating counts}

| Option | What it means | What changes if you pick it |
|---|---|---|
| A | {meaning, in business terms} | {quantified: rows, dollars or a KPI shift, citing a cell} |
| B | … | … |

**Suggested:** {option} — {one-line reason}
**Records you can look up:** {up to 5 source-system ids, e.g. SAP order 000000001162} (or "n/a: aggregate question")
```

Rules for the block:
* **Options are real choices**, 2–3 of them, each quantified from a cell you ran. If an option's impact isn't known, write the probe that measures it (e.g. bill count under "printed invoices" vs "billing documents") before writing the option. Don't add "other": the business can always write their own answer.
* **What changes** names the reports, KPIs or totals affected in business words ("monthly bill count", "days to reconnect"), not column names.
* **Suggested** is your recommendation; say it plainly so the business can just agree.
* **Records** come from the probe that motivates the question (probe-catalog §6), so the business can open them in their own system and see the problem.
* **Audience** is one role. If the question needs two, split it.

`Qn` is local to this notebook. `Qn` is local to this notebook. When a question overlaps another table, cite it as `{entity} F{k}`, never as that notebook's `Qn` ("Same question as `meter` F2", not "as `acceptance_meter` Q2"): Finalize renumbers questions across the domain, so `Qn` references break.

The same question text goes into the finding's `Business_Question` value in I2, and the audience, options (`A) … -> … | B) …`), suggestion and records go into `Business_Audience`, `Answer_Options`, `Suggested_Answer` and `Lookup_Records` (decision-schema-and-handoffs §2). Write it once and copy it, rewriting `$n` as `USD n` for the I2 copy. Finalize builds the domain-wide packet from the column, so H and I2 must agree.

## I. Decisions

Notes cell, then I1 Create, I2 Seed, I2b Record Business Answers, I3 Record Decisions, I4 Rollup exactly as in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) §1–§3, with `Table_Name = '{entity}'` and the I2 `VALUES` rows matching section G one-to-one. When copying G evidence into I2, rewrite every `$n` as `USD n`: G is markdown, where `$` is safe, but I2 is `%sql`, where `$` before a digit is silently dropped (§2). Run the damaged-amount scan (§3 step 4) after I2.

I1 creates every acceptance table: `_acceptance_decision` (§1), `_acceptance_control_total` (§8) and `_acceptance_signoff` (§9).

## J. Business Tie-Out and Sign-Off

**Notes (md):** "These are the numbers we've asked the business for (see the packet). When they send them, enter them in J2 and rerun J3. A `FAIL` becomes a finding. If no number will ever come, a reviewer can waive the control in J2 with a reason."

Then J1 Seed Control Points, J2 Enter Business Values, J3 Compare to Silver exactly as in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) §8 (facts and entities with amounts), and J4 Record Business Sign-Off, J5 Sign-Off Status as in §9 (every entity). J2 sits before J3 so that one "run all" after entering numbers shows the result. The J notes end with: "When I4 shows the table accepted and J3 shows every control PASS or WAIVED, the business owner signs it off in J4. Rerunning the notebook never removes a sign-off; J5 shows `STALE` if anything changes afterwards."

---

## Variants

| Entity type | Required | Usually skip |
|---|---|---|
| **Dimension / reference** (Simple tier) | A1, A2, D (key cardinality, SCD/active-flag behavior), E1–E2, F, G–I | B, C, J unless the dim switched source or carries amounts |
| **Fact / transaction** (Standard or Complex) | All sections; B and J are mandatory | — |
| **Bridge / associative** | A1, A2 (composite key), D (rows per parent on each side, orphan rate on each side), F, G–I | B (no amounts), E3 if no dates |
| **Single-source entity** | Drop the second source branch everywhere; E2 becomes a plain population table | C |
