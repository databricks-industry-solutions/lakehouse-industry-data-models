# Probe Catalog

How to decide what each acceptance notebook checks, how to tier the work, and the Databricks pitfalls that broke the prototype. Every probe exists to answer one question validation can't: **does silver mean what the business thinks it means?**

## §1 Shape queries (Setup, one pass per entity)

Run these in the scratchpad during Phase 1. Their answers select probes; they are not persisted as-is.

| Question | Query shape | Triggers |
|---|---|---|
| How many source branches, and each one's share? | `GROUP BY _source_system` on silver | >1 source → E2 mandatory, per-source A1/A2 |
| Does each bronze key map to exactly one silver row? | bronze `COUNT(*)` vs `COUNT(DISTINCT key)` per source | Dups → RECON finding; grain probe |
| Is there a parent document above the key? (print doc, invoice, order header) | bronze `GROUP BY parent` → children per parent | >1 child per parent → GRAIN finding + business question |
| What status / type values exist per source? | silver `GROUP BY _source_system, status` | Different vocabularies → SEMANTIC finding; derived values that never occur → untested-branch finding |
| Date ranges per source vs. any cutover | `MIN/MAX(date)` per source | Overlap or gap at cutover → section C |
| Are any FKs documented as deferred but populated? | `COUNT(fk)` per source | Populated → orphan probe + DOC finding if documented otherwise |
| Where do amounts come from? | amount columns per source, on the entity and its children | Different column per source or GAP on parent → B section notes + RECON finding |
| Are there cancel / reverse / rebill markers? | bronze status × reason × link-column counts | Pairs present → BUSINESS_RULE finding (what counts) |

## §2 Risk tiering and time budgets

Budgets assume one dedicated developer at ~5 productive hours/day, with the validation layer and docs already in place.

| Tier | Budget | Typical signals |
|---|---|---|
| **Simple** | 0.5 day | Reference/dim, single source, no status logic, no cutover, Grade A |
| **Standard** | 1 day | Fact or dim with 2 sources *or* one of: status mapping, cutover, populated self/parent FK |
| **Complex** | 2–3 days | Two or more of: multi-source, cutover, cancel/rebill or reversal logic, parent-document grain ambiguity, amounts from children, validation Grade below A |

Record the tier and the signals that drove it in the notebook header and `acceptance_state.md`. Budget sums plus fixed overhead (ramp 1.5–2 days, remediation loops 2–3, business sessions 1–2, prod promotion 1–2) give the domain estimate.

## §3 Probe library

| Probe | Section | When | Finding type |
|---|---|---|---|
| Row and key reconciliation by source | A1 | always | RECON |
| Key-level anti-join | A2 | always | RECON |
| Monthly counts and totals by source and status | B1 | facts, any amounts | RECON (business compare) |
| Child coverage and amount column per source | B2 | parent/child entities | RECON |
| Cutover segment × source × period | C1 | migration / source switch | RECON |
| Code padding (`col <> TRIM(col)`) on join/segment columns | C2 | legacy CIS / mainframe sources | note only (owned by the source's domain) |
| Children per parent document | D | parent doc exists in bronze | GRAIN |
| Status × reason × link flag | D | cancel/rebill/reversal markers | BUSINESS_RULE |
| Self-reference integrity (orphans, parent status, date order) | D | self-FK populated | DOC (if documented as deferred) or RECON |
| SCD / active-flag behavior (one current row per key, no overlapping validity, active flag agrees with dates) | D | dims with history or flags | BUSINESS_RULE |
| Status vocabulary by source | E1 | always | SEMANTIC |
| Population by source | E2 | multi-source | SEMANTIC |
| Logic checks | E3 | dates / derived values | RECON or SEMANTIC |
| Distributions of derived values and codes | E4 | derived columns | SEMANTIC |
| Timezone handling per source | F (trace) | any timestamps | SEMANTIC if inconsistent |
| Expectation-first trace | F | always | any |

**Edge classes for the trace sample:** one per finding-worthy population — cancelled, rebill/credit-note, shares-a-parent-document, reversed, last row before cutover, first row after cutover, rows with a GAP-adjacent field populated. Two rows each, plus `trace_n / 2` random per source.

## §4 Narrative claim check (mandatory)

Compare every factual claim in `narrative_{entity}`'s header and FK note against Phase 1 lineage and E2:

* **Source tables named** vs. FROM/JOIN targets in the pipeline code
* **"Only populated for X" / percentages** vs. E2 per-source counts
* **FK classification** ("deferred", "cross-domain", "no intra-domain FKs") vs. populated counts and the manifest
* **Grain statement** vs. D probes

Each contradiction is a `DOC` finding routed `FIX`. If the same class of error shows up in more than one narrative, write one issue brief for `domain-model-validation` in `docs/commentary/` (reference: `validation-narrative-claim-drift.md` in `meter_to_cash`) rather than one per table.

## §5 Databricks pitfalls and design traps (from building the prototype)

Rows 1, 2, 4 and 5 are errors actually hit on serverless while building `acceptance_bill`; row 3 is documented temp-table behavior that ruled them out; the last row was hit silently in the `meter_to_cash` payment-family I2 seeds; the rest are design traps the prototype avoids.

| Symptom | Cause | Do this |
|---|---|---|
| `PARSE_EMPTY_STATEMENT` at `USE CATALOG IDENTIFIER(:silver_catalog)` | Widget already existed with a blank value. `CREATE WIDGET … DEFAULT 'x'` / `dbutils.widgets.text(name, 'x')` don't change an existing widget's value, so `:param` bound to `''` | Python parameters cell; `dbutils.widgets.get(k).strip() or default` |
| `NOT_A_CONSTANT_STRING` creating a temp view over `IDENTIFIER(v_table)` | View bodies can't reference session variables in `IDENTIFIER` | Don't use temp views for parameterized state |
| `CREATE TEMPORARY TABLE` unavailable / `CREATE OR REPLACE TEMP TABLE` rejected | Temp tables aren't supported on serverless or classic compute yet, and never support `OR REPLACE` | Hold small sets (trace keys) in an `ARRAY<STRUCT<…>>` session variable; read with `SELECT * FROM (SELECT INLINE(v_x))` |
| `TEMP_TABLE_OR_VIEW_ALREADY_EXISTS` after a failed attempt | Temp tables and temp views share a namespace in the session | Pick a different name or drop the old object first |
| `DESCRIBE HISTORY` fails with `EXPECT_TABLE_NOT_VIEW` | SDP silver entities are materialized views | Prove write scope by reading the code (only sections I and J write, and only to `_acceptance_*` tables), not by table history |
| Totals inflate after joining children | Join before aggregate | Aggregate children per parent in a CTE, then join |
| Wrong totals for one source | Sources fill different amount columns | `COALESCE(source_a_col, source_b_col)` and document it in B notes; B2 proves which column each source fills |
| Segment joins silently miss | CHAR-padded codes (`'KS   '`) | `TRIM` both sides; C2 makes it visible |
| Sample size must follow a widget | Keep sampling portable across runtimes | Use `ROW_NUMBER()` and filter `rn <= v_trace_n` rather than `LIMIT` with a variable |
| Dollar amounts lose their leading digits in `_acceptance_decision` (`$905,398.49` stored as `,398.49`), with no error | In a `%sql` cell, `$` followed by digits is treated as a parameter reference and replaced with an empty string | Write `USD 905,398.49` in every `%sql` literal. Run the damaged-amount scan (decision-schema-and-handoffs §3 step 4) after I2 |

## §6 Lookup records for business questions

Every business question lists up to 5 records the business can open in their own system. Add an `example_records` column to the probe cell that motivates the question, so the ids are evidence, not a separate pick:

```sql
-- inside the probe's GROUP BY: 5 deterministic example keys per group, in source-system terms
TRANSFORM(
  SLICE(ARRAY_SORT(COLLECT_LIST(NAMED_STRUCT('h', XXHASH64({src_key_expr}), 'k', {src_key_expr}))), 1, 5),
  x -> CONCAT('{system label} {record label} ', x.k)
) AS example_records
```

* Use the id a business user sees on their screen (bill number, account number, order number), with the system and record label (`SAP order`, `Oracle account`). If the source key is an internal surrogate, join to the table that holds the display number.
* Prefer records from the edge class the question is about (the cancelled bill, the unreconnected order), not random ones.
* Copy the ids into H and `Lookup_Records` as `SAP order 000000001162; SAP order 000000001175`.
