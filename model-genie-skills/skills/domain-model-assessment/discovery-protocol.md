# Discovery Protocol — Phases 1 & 2

## Phase 1: Metamodel Inspection

Run ALL of these queries before touching a single bronze table.
The metamodel is the authoritative source of intent — richer than any brief.

> **Where `{catalog}.{schema}` resolves:** the vibe model is READ-ONLY and lives at
> `conventions.yml` → `vibe_model.catalog` / `vibe_model.schema`. Resolve every `{catalog}`
> and `{schema}` below from those keys — NOT from `catalogs.silver`. `catalogs.silver` is the
> SEPARATE location where the ETL framework later *lands* built tables; this skill never reads
> or writes there. Keeping them distinct is what stops a later build from writing into the
> model you are grading. (Bronze reads still resolve from `bronze_sources`; see Step 2.1.)

### 1.0 Locate the Metamodel (do this FIRST — do not assume the layout)

**The metamodel tables are NOT always where or what you expect.** Two layouts exist in the wild
and the skill must handle both:
- **Co-located, prefixed** — `vibe_metamodel_business` / `_product` / `_attribute` / `_domain`
  live in the SAME schema as the physical model tables (`{catalog}.{schema}.vibe_metamodel_*`).
- **Separate `_metamodel` schema, un-prefixed** — the metamodel tables are `business` / `product`
  / `attribute` / `domain` (NO `vibe_metamodel_` prefix) in a dedicated schema such as
  `{catalog}._metamodel`, while the physical model tables live in `{catalog}.{schema}`.

Do not guess. Resolve two variables before running any Phase 1 query:
- **`{metamodel_schema}`** — the schema holding the metamodel tables (may differ from the physical
  `{schema}`).
- **`{mm_prefix}`** — either `vibe_metamodel_` or empty (`''`).

**Fast path — honor `conventions.yml` if set.** If `vibe_model.metamodel_schema` and/or
`vibe_model.metamodel_prefix` are present, bind the variables from them and skip the probe.
Defaults when absent: `metamodel_schema` = `vibe_model.schema`; `metamodel_prefix` = `vibe_metamodel_`.

**Probe — when the keys are absent or you want to confirm.** The four metamodel tables always
travel as a **co-located set**, so match on the *set*, not on any single name — otherwise a
business dimension literally named `product` or a schema named `domain` (both plausible in an ECM
catalog) produces a false hit. Require the full set in a schema:
```sql
SELECT table_schema,
       COUNT(*)                                                        AS mm_tables,
       MAX(CASE WHEN table_name LIKE 'vibe_metamodel_%' THEN 1 ELSE 0 END) AS is_prefixed
FROM {catalog}.information_schema.tables
WHERE table_name IN ('business','product','attribute','domain')
   OR table_name LIKE 'vibe_metamodel_%'
GROUP BY table_schema
HAVING COUNT(*) >= 4          -- the metamodel schema carries the full set; a stray `product` won't
ORDER BY is_prefixed DESC, mm_tables DESC;
```
- Exactly one schema qualifies → that's `{metamodel_schema}`; `is_prefixed = 1` → `{mm_prefix}` =
  `vibe_metamodel_`, else `{mm_prefix}` = `''` (often a dedicated `_metamodel` schema).
- **More than one schema qualifies** → prefer the `vibe_metamodel_`-prefixed set, else the one
  matching `vibe_model.schema`. If still ambiguous, STOP and ask the user which schema holds the
  metamodel — do not pick arbitrarily.
- **No schema qualifies** → the metamodel isn't in this catalog (or isn't a full set). STOP and ask
  the user for the metamodel location; do not fall back to guessing schema names.

Template every metamodel query below as `{catalog}.{metamodel_schema}.{mm_prefix}{table}` (e.g.
`{catalog}.{metamodel_schema}.{mm_prefix}product`). Reads against `information_schema` for the
**physical** model tables (§1.4–1.6) still use the physical `{schema}` — those are different objects.

### 1.0b Domain Definition (metamodel `domain` table)
```sql
SELECT * FROM {catalog}.{metamodel_schema}.{mm_prefix}domain;
```
Captures the domain roster and (on a shared metamodel) the `domain_id` / domain name used to
scope `product` and `attribute` to a single domain — see §1.2. On a single-domain metamodel this
returns one row; on a shared enterprise metamodel it returns many, which is your first signal that
§1.2/§1.3 MUST be scoped.

### 1.1 Business Context
```sql
SELECT * FROM {catalog}.{metamodel_schema}.{mm_prefix}business;
```
Captures: business name, industry, source systems of record, common jargon, modelling conventions,
data_asset_naming_convention, primary_key_suffix, boolean_format, date/timestamp formats.
Record the `operational_systems_of_records` field — this lists every source system the domain
expects data from. Use it to scope your bronze search in Phase 2.

### 1.2 Target Table Inventory

> **SCOPE FIRST — the metamodel may be shared across domains AND versions.** A shared enterprise
> metamodel holds every domain's tables and every prior version of each. An UNSCOPED
> `SELECT … FROM …product` returns thousands of rows spanning domains and versions — that is NOT
> your target inventory. Before mapping anything, scope to (a) THIS domain and (b) a SINGLE
> resolved version. See "Version resolution" below. If a raw count looks inflated or you see the
> same `table_name` repeated, you have NOT scoped yet — do not proceed to mapping on unscoped rows.

```sql
SELECT p.product, p.table_name, p.type, p.subdomain, p.primary_key, p.description
FROM {catalog}.{metamodel_schema}.{mm_prefix}product p
JOIN {catalog}.{metamodel_schema}.{mm_prefix}domain d
  ON p.domain_id = d.domain_id          -- or p.domain = d.name — inspect the join key in §1.0b
WHERE d.name = '{domain}'               -- conventions.yml `domain`
  AND p.version = '{model_version}'     -- single resolved version — see below
ORDER BY p.product;
```
- `type`: Master | Transactional — determines dim vs fact classification
- `subdomain`: groups tables into FK tiers
- `description`: authoritative intent — quote this verbatim in S2T report
- **Truncation check (deterministic).** A product `description` is truncated when its last character is not `.`, `!`, `?`, `)`, `]` or a closing quote. Report its length as a note, not as the test. For each truncated description, read the physical table's UC comment (`{catalog}.information_schema.tables` `comment` for `{schema}.{table}`). Use it as the Intent source only when that comment is itself complete, and say so in the Intent line ("from UC table comment; metamodel description truncated"). If neither source is complete, say so in the Intent line. Core membership then rests on the PK, grain, event-date and FK declarations, and a column whose Class is in doubt is Enrichment (existing rule), unless its coverage is partial (Grading Rubric, Step 1 precedence, item 4).
- `foreign_key_to`: `{domain}.{table}.{pk_column}` — includes CROSS-DOMAIN references
  that have no physical FK in this schema. These are natural key join targets for discovery.
- `value_regex`: allowed value patterns / enum sets — use as validation rules in mapping

### 1.4 Physical Column List + Comments
```sql
SELECT table_name, column_name, full_data_type, comment
FROM {catalog}.information_schema.columns
WHERE table_schema = '{schema}'
ORDER BY table_name, ordinal_position;
```

### 1.5 FK Graph (Intra-Domain Referential Constraints)

> **`referential_constraints` alone does NOT give you the FK graph.** It lists constraint-name
> pairs — it has no `table_name`/`column_name` you can build tiers from. You MUST join it to
> `key_column_usage` (child side) and to the parent's key columns (via `unique_constraint_name`)
> to resolve which child column points at which parent table. Use the query below, not a bare
> `SELECT *`.

```sql
SELECT
  kcu.table_name        AS child_table,
  kcu.column_name       AS child_column,
  ccu.table_name        AS parent_table,
  ccu.column_name       AS parent_column
FROM {catalog}.information_schema.referential_constraints rc
JOIN {catalog}.information_schema.key_column_usage kcu
  ON  rc.constraint_name   = kcu.constraint_name
  AND rc.constraint_schema = kcu.constraint_schema
JOIN {catalog}.information_schema.key_column_usage ccu
  ON  rc.unique_constraint_name   = ccu.constraint_name
  AND rc.unique_constraint_schema = ccu.constraint_schema
WHERE rc.constraint_schema = '{schema}'
ORDER BY child_table, child_column;
```
Use this to build the load order (parents before children).
Tables with no inbound FKs are Tier 0 (roots). Build tiers iteratively.

> **Fallback — FKs declared only in the metamodel, not as physical UC constraints.** Many vibe
> models carry FK intent in `{mm_prefix}attribute.foreign_key_to` (`{domain}.{table}.{pk}`) WITHOUT
> emitting physical UC constraints. In that case `information_schema.referential_constraints` comes
> back **empty** and the query above yields a flat, tier-less graph — which is a false "no FKs,"
> not a real one. If the join returns nothing (or far fewer edges than the model has FK columns),
> build the tier graph from the `foreign_key_to` values pulled in §1.3 instead. Always cross-check:
> if §1.3 shows FK columns but §1.5 shows no physical constraints, trust §1.3.

### 1.6 Column Glossary Tags
```sql
SELECT table_name, column_name, tag_name, tag_value
FROM {catalog}.information_schema.column_tags
WHERE schema_name = '{schema}'
ORDER BY table_name, column_name;
```

### Degenerate Placeholder Detection
A degenerate placeholder is a table emitted by the vibe generator that has:
- A single column (`{table}_id`) with no other columns
- An empty or absent `description` in `{mm_prefix}product`
Flag it explicitly and exclude it from all mapping work.

---

## Phase 2: Bronze Source Profiling

### Step 2.1 — Identify Candidate Schemas
Cross-reference the `operational_systems_of_records` from the metamodel_business row
against the customer's **`bronze_sources` map in `conventions.yml`** (logical source name →
`catalog.schema` prefix). That map is the single source of truth for which bronze schemas a
source system lands in — do not hard-code schema names here. Read it and build the candidate
list from the entries whose source system matches the metamodel's systems of record.

> **Example profile** (illustrative values; the shipped `templates/conventions.yml` holds placeholders, and a fully worked example is not shipped with the skill; replace per
> customer). This table is illustrative; the live lookup is `conventions.yml`:
>
> | Source system | `bronze_sources` key → catalog.schema |
> | --- | --- |
> | SAP S/4HANA SD (ERP of record) | `src_sap_sd` → `example_bronze.sap_sd` |
> | Salesforce CRM | `src_salesforce_crm` → `example_bronze.salesforce_crm` |
> | Homegrown EDI middleware | `src_edi_gateway` → `example_bronze.edi_gateway` |
> | Bolt-on RMA / returns web app | `src_returns_portal` → `example_bronze.returns_portal` |
> | Field-service app | `src_field_service` → `example_bronze.field_service` |
>
> Example Co's five sources share ONE catalog (the common single-catalog case). When a customer's
> sources span multiple catalogs (e.g. ERP in one, HR in another, a gold platform in a third),
> each `src_{logical}` prefix simply carries its own `catalog.schema`, so cross-catalog joins
> need no structural change — keep the per-source prefix pattern regardless.
>
> Each logical source becomes a `src_{logical}` runtime widget/param in the generated ETL
> notebooks (see `etl-development-framework/merge-and-defensive-coding.md` "Runtime Parameters").
> Record, per entity, which sources it reads — the build skill needs that to wire `base_parameters`.

### Step 2.2 — Schema-Wide Table Search
For each candidate schema, search by business keyword:
```sql
SELECT table_schema, table_name
FROM {bronze_catalog}.information_schema.tables
WHERE table_schema = '{candidate_schema}'
  AND (
    LOWER(table_name) LIKE '%{keyword1}%'
    OR LOWER(table_name) LIKE '%{keyword2}%'
    OR LOWER(table_name) LIKE '%{keyword3}%'
  )
ORDER BY table_schema, table_name;
```
Run in batches: one query per 2–3 schemas. Use domain-relevant keywords drawn from the
entity group descriptions in the discovery brief (e.g., 'wip', 'bom', 'routing', 'serial',
'oee', 'schedule', 'lot', 'completion', 'move', 'operator').

### Step 2.3 — Row Count & Date Range Profiling
For every confirmed candidate table:
```sql
SELECT COUNT(*) AS row_count,
       MIN({date_col}) AS min_date,
       MAX({date_col}) AS max_date
FROM {catalog}.{schema}.{table};
```
Run in batch UNIONs (up to 10 tables per query) to avoid timeout:
```sql
SELECT 'table_a' AS tbl, COUNT(*) AS rows FROM {catalog}.{schema}.table_a
UNION ALL SELECT 'table_b', COUNT(*) FROM {catalog}.{schema}.table_b
...
```

> **Databricks-safe batching — `LIMIT` must live in a subquery, never bare before `UNION ALL`.**
> A bare `... LIMIT 3 UNION ALL SELECT ...` is a **syntax error** in Databricks SQL (the run hit
> this on its first attempt). When a batch branch needs a `LIMIT` (e.g. date-format sampling below),
> wrap each branch in a subquery so the `LIMIT` binds to that branch, not the whole UNION:
> ```sql
> SELECT '{schema}.{table}.{col}' AS col, {col} AS sample
> FROM (SELECT {col} FROM {catalog}.{schema}.{table} WHERE {col} IS NOT NULL LIMIT 3) t
> UNION ALL
> SELECT '{schema2}.{table2}.{col2}', {col2}
> FROM (SELECT {col2} FROM {catalog}.{schema2}.{table2} WHERE {col2} IS NOT NULL LIMIT 3) t2
> ```
> The plain `COUNT(*)` batch above needs no subquery (no `LIMIT`); this pattern is specifically for
> sampled batches.

**The date range is not optional.** A counts-only batch is fine for the first inventory pass, but
every candidate table for a transactional entity also needs `MIN`/`MAX` of its business event date.
Step 2.3b depends on it.

### Step 2.3b — Source Ownership (run when 2+ systems are candidates for one entity)

When more than one source system can populate an entity, decide what each system contributes
**before** mapping columns. Two systems with the same kind of table are not necessarily copies of
each other. Common real-world shapes:

| Ownership pattern | What the data shows | Population | Disposition of each system |
| --- | --- | --- | --- |
| **Split by time** | One system's event dates stop where the other's start (a migration cutover). The old system often keeps the moved records as inactive or closed | Union of both | Both **Populate**, each for its own period |
| **Split by population** | Same period, disjoint keys (a region, business unit, product line or acquired company per system) | Union of both | Both **Populate**, each for its own slice |
| **Duplicate** | Same period, same keys, same events (an integration copy or downstream feed) | One system | One **Populates**; the other is a **Cross-check** (dedupe against it) |
| **Complementary** | Same events, different columns (a carrier's tracking feed carries delivery scans the ERP lacks) | One system | One **Populates**; the other **Enriches** via a join key |

Probe each candidate pair. Per system, at the entity's grain:
```sql
SELECT '{system}' AS system,
       COUNT(*)                          AS event_rows,
       COUNT(DISTINCT {owner_key})       AS distinct_owners,   -- the account/customer/site the events belong to
       MIN({event_date})                 AS first_event,
       MAX({event_date})                 AS last_event
FROM {catalog}.{schema}.{event_table}
-- UNION ALL the same for each candidate system (dates parsed with the Step 2.4c mask)
```
Then measure the overlap. Map the owner key across systems with the crosswalk or bridge column
(Step 2.4d D), and count events per owner per month in each system:
- **No month where both systems have events for the same owner** → split (by time or population).
- **Both systems have the same owner's events in the same months** → duplicate or complementary.
  Compare a few events side by side (amount and date) to tell which.

**Rules:**
- **The expected population is the union of every system that owns part of the process.** Never
  define it as "whatever the system I picked contains". A system with a larger master table (it
  kept every record, including ones moved elsewhere) is not, by that fact, the owner of all the
  activity. Check the event dates.
- **Every schema in `conventions.yml` `bronze_sources` gets a disposition** for each entity it has candidate tables for: `Used · Populates`, `Used · Enriches`, `Cross-check only`, or `Rejected: reason`. Never leave a configured system unused without a reason. Excluding a system is a **decision** (Step 2C.4 gate). For a **split** pattern (by time or by population), the excluded system's share of each Core column is PC, and the entity is graded Partial while the data is absent. For a **duplicate** or **complementary** pattern, exclusion is not PC: a duplicate does not shrink the population, and an Enriching system's exclusion is an Enrichment loss (see the Partial rules in `source-to-target-mapping.md`).
- **Every candidate table gets a disposition.** The Candidate sources table lists every table that Step 2.2 returned for the entity, including empty tables and tables the mapping does not use. Each row's Disposition is exactly one of:
  - `Used · Populates` or `Used · Enriches`: feeds the mapping
  - `Cross-check only`: compared against a used source; no rows are loaded from it
  - `Rejected: {reason}`: not used. The reason cites the evidence (for example "snapshot of another table", "zero rows in the window", "different business process")

  "Excluded" is retired as a disposition. A Rejected system maps to PC only when its ownership pattern is split. A table missing from the Candidate sources table fails self-audit 11.
- Record the ownership pattern, both date ranges and the overlap result in the S2T **Candidate
  sources** table (`Disposition` column) and in the report's **Source Ownership** section. Downstream steps
  (units, time zones, key formats, sign encoding in Step 2.4d) must run on **every Populating
  system**, not only the first one.

**Merge-key check (three or more systems).** When one master entity is held by three or more systems,
add a Merge-key check table before the column mapping:

| System | Table | Merge key | Key format | Matched into merge | Unmatched | Disposition |
|---|---|---|---|---:|---:|---|

Every system with a candidate table for the entity has a row. A system whose rows cannot be keyed to the
merge is either merged through a crosswalk (its rows then route through it) or Rejected with its unmatched
count. "Not merged" is not a disposition. Two systems are covered by the overlap test above, not by this table.

### Step 2.4 — Column Structure for Top Candidates
For tables with confirmed row counts that match domain entities, run DESCRIBE:
```sql
DESCRIBE TABLE {catalog}.{schema}.{table};
-- OR for richer info:
SELECT column_name, data_type
FROM {catalog}.information_schema.columns
WHERE table_schema = '{schema}' AND table_name = '{table}'
ORDER BY ordinal_position;
```
Always use `information_schema.columns` (not DESCRIBE) when column names are unknown
and you want to avoid an UNRESOLVED_COLUMN error from specifying them in SELECT.

**Discover bronze types + date formats — do NOT assume them.** The `data_type` returned above is
the ground truth for each source. Some bronze extracts land everything as STRING (e.g. a stripped
SAP dump where dates are `yyyyMMdd` strings); others are properly typed (real DATE/TIMESTAMP/DECIMAL
columns). **These are per-source facts to discover, not a global assumption** — do not write "all
bronze is STRING" or "SAP dates are `yyyyMMdd`" into the S2T report or handoff spec unless the
profiled `data_type` (and a sample) confirm it for that source. When a column is STRING but holds a
date, sample it to confirm the format before choosing a `TO_DATE(...)` mask:
```sql
SELECT {date_col}, COUNT(*) AS n
FROM {catalog}.{schema}.{table}
WHERE {date_col} IS NOT NULL
GROUP BY {date_col} ORDER BY n DESC LIMIT 5;   -- confirms 'yyyyMMdd' vs 'yyyy-MM-dd' vs epoch, etc.
```
Record the observed type + format per source column in the S2T column mapping (it drives the CAST /
`TO_DATE` mask in the spec). A properly-typed source needs no CAST; a STRING source does — the spec
must reflect what you actually found, per source.

### Step 2.4b — Source Column Reconciliation (target attribute name ≠ bronze column name)

> **This is the single highest-value step for a clean downstream build.** The metamodel
> `attribute.attribute` field is the **TARGET** column name the vibe model *wants* (`credit_status`,
> `channel_code`, `unit_price`). It is **NOT** the bronze source column name — the actual bronze
> column is very often different (`result`, `vtweg`, `list_price`) or absent. Writing the target
> name into the S2T "Source" position is what caused **76% of files to be rewritten** at build time
> in a prior SDP run. Reconcile the two names here, once, against the real schema.

For every mapped entity, after Step 2.4 has the actual `information_schema.columns` list for its
source table(s):

1. Pull the metamodel attribute list (TARGET names) for the entity.
2. Pull the actual bronze source columns (from Step 2.4).
3. Match each target attribute to its best-fit source column — exact, then case-insensitive, then
   prefix/suffix/fuzzy (`unit_price`→`list_price`, `channel_code`→`vtweg` via domain knowledge).
   **Confirm every non-obvious match by sampling** — do not trust a name resemblance alone.
4. Classify each target attribute:
   - **Direct map** — a real bronze column populates it (record `source_table.source_col`).
   - **Derived** — computed from other sourced columns (record the expression, no single source col).
   - **GAP** — no plausible source column exists (flag; it becomes a gap-registry / ingestion ask,
     and the build emits `CAST(NULL AS <type>)` for it, not a guessed column).

Emit the reconciled mapping into the S2T report's per-entity column table (Step 2.4b feeds the
`Source table` + `Source column` columns of the format in `source-to-target-mapping.md`). **Never
write a target attribute name in the source-column position.** A target column with no confirmed
source column is a GAP, full stop — the downstream build must never see a bronze column name that
was not verified to exist here.

```sql
-- Reconcile: does each target attribute have a real bronze column? (per entity's source table)
SELECT column_name AS actual_bronze_column, data_type
FROM {catalog}.information_schema.columns
WHERE table_schema = '{schema}' AND table_name = '{source_table}'
ORDER BY ordinal_position;
-- Diff this list against the metamodel target attribute list; anything with no match = Derived or GAP.
```

**Carry the target TYPE, and probe every mapped column for all-null (feeds the typed handoff +
NULL_SOURCE).** For each reconciled target attribute, record its **metamodel declared type**
(already pulled in Phase 1.3) alongside the verified source column — this becomes the S2T
`Target Type` column and the handoff spec §2 `Type`. Then, for **every mapped non-key source
column** (not just keys), probe the null rate — batched per source table, one pass:

```sql
SELECT
  COUNT(*)                               AS n,
  COUNT({col_a})                         AS non_null_a,
  COUNT({col_b})                         AS non_null_b
  -- ... one COUNT({col}) per mapped column in this source table
FROM {src_table};
```

A column with `n > 0` and `non_null = 0` is **100% NULL** → set its S2T `Gap?` to **`NULL_SOURCE`**
and its `Null Disposition` from `conventions.yml` `null_columns.disposition` (blank in the S2T if it
matches the global default; explicit only when overridden). `n = 0` (empty table) is the existing
Blocked / 0-row case, NOT `NULL_SOURCE`. Record every `NULL_SOURCE` column in the Gap &
Enhancement Registry (see `iteration-loop.md`).

**Why non-key columns only:** a 100%-null **key** column is a harder failure than a NULL_SOURCE
business column — a natural/business key with no values cannot produce a usable surrogate and
collapses the grain. It is caught by the existing key-quality profiling (the key null-rate check)
and demotes the entity to **Blocked**, not classified `NULL_SOURCE` (which is a keep/drop-able
non-key finding). So an all-null key never silently becomes a kept all-null column — it blocks the
entity. (This is the harder-failure path the validation skill's kept-null note refers to.)

### Step 2.4c — Date Format Discovery (structured, per source system)

Date-format sampling (Step 2.4) should not stay scattered across tool-call results — collect it
into **one structured table per source system** that drops straight into the handoff spec's
type-casting section, so the build never re-samples or guesses a mask:

| Source system | Date columns | Observed format | Cast mask |
| --- | --- | --- | --- |
| `sap_sd` | `erdat`, `vdatu`, `edatu`, … | `yyyyMMdd` | `TRY_TO_DATE(col, 'yyyyMMdd')` |
| `salesforce_crm` | `quote_date`, `valid_until` | `yyyy-MM-dd` | `TRY_TO_DATE(col, 'yyyy-MM-dd')` |
| `edi_gateway` | `transmission_ts` | `yyyy-MM-dd` | `TRY_TO_DATE(col, 'yyyy-MM-dd')` |

Sample each date-like column (Step 2.4's `GROUP BY col ORDER BY n DESC LIMIT 5` probe) once, record
the observed format, and derive the mask **per source system** (formats are usually uniform within a
system, mixed across systems). Emit this as a first-class S2T report section (see the Bronze Type
Profile in `source-to-target-mapping.md`).

> **All-STRING bronze fast path.** When EVERY column across ALL source tables profiles as `STRING`
> (common for stripped SAP dumps, flat-file / CDC ingestions), several steps change and you should
> say so once in the report header ("All-STRING bronze — full type casting required"):
> 1. Step 2.6's timestamp-divergence signal is moot — there are no typed timestamps, so the
>    load strategy resolves immediately (see Step 2.6.0 fast-exit).
> 2. Date-format sampling (Step 2.4c) is **mandatory** for every date-like column — you cannot infer
>    it from `data_type`.
> 3. Sample **numeric precision** for amount/quantity columns (is `netwr` a 2-decimal amount?) and
>    **boolean encoding** for flag columns (`'TRUE'/'FALSE'` vs `'X'/' '` vs `'1'/'0'`) so the spec's
>    casts are correct, not assumed.

### Step 2.4d — Value Semantics Probes (units, time, exclusions, keys, signs, codes)

Steps 2.4–2.4c establish what each column *is* (name, type, date mask). This step establishes what
its values *mean* — the things that make a type-correct mapping produce wrong numbers. They matter
most when an entity merges **two or more source systems**: each system encodes the same fact its own
way, and a cast alone won't reconcile them. Run all six probes for every measure, timestamp, row
status, coded column and join key that an entity draws from more than one source, or that is
joined across systems. Results go into the S2T **Value Semantics** section (`source-to-target-mapping.md`) and into
each affected column's `Transformation`.

**A. Units of measure.**
1. Find unit columns (`uom`, `unit`, `*_unit`, `meins`, `massbill`-style names) for every measure and
   profile them per source: `SELECT {uom_col}, COUNT(*) FROM {t} GROUP BY 1 ORDER BY 2 DESC`.
2. When two systems measure the same thing for the same object and period, compare magnitudes even
   if neither has a unit column. Ratios near 1000, 100, 60, 3.6, 2.2 or 0.45 between medians of the
   same object mean different units, not different facts:
   ```sql
   SELECT a.median_val / NULLIF(b.median_val, 0) AS ratio
   FROM (SELECT percentile_approx(CAST({measure_a} AS DOUBLE), 0.5) median_val FROM {source_a}) a,
        (SELECT percentile_approx(CAST({measure_b} AS DOUBLE), 0.5) median_val FROM {source_b}) b;
   ```
   Compare like with like: the same objects and the same period, joined if a key allows it.
3. Look for published conversion factors in reference, rate, price or config tables before
   assuming a textbook factor, and cite where the factor came from.
4. **Any filter or CASE on a unit literal uses the values the probe observed**, never the unit
   names in the model or the metamodel description. Filtering on a unit spelling no source uses
   silently returns zero rows.
5. **Conform to one unit per target column.** When Populating systems record the same measure in
   different units, pick the target unit and convert every other system's rows into it, citing the
   factor's source. Recording the observed units is not a rule. Carrying each system's own unit
   through, or splitting one measure into per-unit columns that each fill from only one system,
   leaves a column that can't be summed across the population. If no factor can be found in bronze,
   record the open risk and raise a P-item for the factor; don't pass the values through unconverted.

**B. Time zones and DST.**
1. Classify every timestamp column: **offset-aware** (ends in `Z` or `±hh:mm`), or **naive** (no
   offset). For naive columns, establish the zone they are written in: system docs, a config
   column, or comparing the same event against an offset-aware source.
2. If an entity merges naive-local and UTC timestamps, the transform converts explicitly (e.g.
   `to_utc_timestamp(ts, '{zone}')`). Record the zone per source.
3. **Fall-back duplicates.** A naive local clock repeats one hour each autumn, so two distinct events
   can share one local timestamp. Probe every naive timestamp the mapping uses in any of these ways:
   part of a key or a dedupe rule; matched against another system's events; the `ORDER BY` of a
   window function (`LAG`, `LEAD`, `ROW_NUMBER`, running totals); or one end of a duration. A
   surrogate key built from the source's own row ID does **not** exempt the column: a tie in a
   window's `ORDER BY` still makes "previous value" and "first/last" derivations nondeterministic.
   Group by the **object the events belong to** (the device, account or asset), not by the row's
   own ID, which is unique by construction:
   ```sql
   SELECT {owning_object_key}, {ts_col}, COUNT(*) AS n
   FROM {t}
   GROUP BY 1, 2
   HAVING COUNT(*) > 1
   ORDER BY n DESC
   LIMIT 50;
   ```
   Then check whether the duplicates fall in a local fall-back hour:
   `SELECT date_format({ts}, 'yyyy-MM-dd HH') AS local_hour, COUNT(*) FROM (<above>) GROUP BY 1 ORDER BY 2 DESC`.
   If they cluster there, they are two real events. The key, dedupe rule and window ordering must
   keep both apart (add the source's own sequence/ID as a tie-breaker, or take the instant from an
   offset-aware source). Never collapse them as duplicates. Record the duplicate count in the Value
   Semantics row even when it is 0. The spring-forward gap is the mirror case: local times in the
   skipped hour shouldn't exist, so their presence is a data-quality flag.

**C. Row-exclusion columns (soft deletes, cancellations, reversals).**
1. Find candidate columns by name across every source table the entity uses:
   ```sql
   SELECT table_name, column_name
   FROM {catalog}.information_schema.columns
   WHERE table_schema = '{schema}'
     AND column_name RLIKE '(?i)(is_?del|deleted|del_?fl|loevm|void|cancel|canc_|storno|revers|inactive|active_?fl|stat(us)?_?(fl|cd))';
   ```
2. Profile each one's distinct values with counts.
3. Decide per entity and record it as the entity's **Row filter**:
   - **Soft-deleted / voided rows** are excluded. A filter rule, not a raw load.
   - **Cancelled or reversed documents** are often real events. Carry them with their status, but
     every downstream measure must exclude them. If a corrected document replaces a cancelled one,
     record the link column so totals don't count both.

**D. Keys joined across systems.**
For every key used to join records from different systems — IDs typed into a downstream system by a
person or an export, external references, IDs mapped through a crosswalk:

   **Key-format sweep (section D, before item 1; every cross-system key).** A customer-entered or externally typed key is a column that a person or an outside party types, pastes, scans or imports (reference numbers, account numbers, serials keyed by hand, payment or remittance references, purchase or contract references), **and** that a join across systems uses. Enumerate every such key: (a) each cross-source FK (Step 2.7 (e)) and each column a crosswalk or key map reads; (b) each customer-entered or externally typed reference used in such a join, even when its source looks clean. Each enumerated key gets one row in the S2T "Cross-system key sweep" table. A clean key still gets a row ("one format, 0 unmatchable").
   **Cap:** profile at most **N = 20** key columns per run, ranked by the number of entities that join through them, then by typed-ness. A key over the cap is recorded as **"not swept"** in the Remaining list. The item stays open until it is swept or accepted (self-audit 17). It is never silently dropped.
   **Cost and shape:** one scan per source table, not one query per key. Stack the table's key columns into rows and compute the format class in the same pass:
   ```sql
   SELECT key_name, LENGTH(key_value) AS len,
          regexp_extract(key_value, '^([^0-9]*)', 1) AS prefix,
          key_value RLIKE '^0' AS leading_zero, COUNT(*) AS n
   FROM {catalog}.{schema}.{table}
   LATERAL VIEW stack({k}, '{key_a}', CAST({key_a} AS STRING), '{key_b}', CAST({key_b} AS STRING)) s AS key_name, key_value
   GROUP BY key_name, len, prefix, leading_zero;
   ```
   The sweep runs once per (system, key column). A key that several entities join through is profiled once and its result is reused.
   batched UNION ALL, as Step 2.3b already does.

1. Profile the format mix:
   ```sql
   SELECT length({key_col})                        AS len,
          regexp_extract({key_col}, '^([^0-9]*)', 1) AS prefix,
          {key_col} RLIKE '^0'                      AS leading_zero,
          COUNT(*)                                  AS n
   FROM {t}
   GROUP BY 1, 2, 3
   ORDER BY n DESC;
   ```
2. For each format, measure the match rate against every candidate parent key set. Use the same
   fan-out-safe membership test as Step 2.7 (e).
3. **Crosswalk coverage.** When a key-map / crosswalk table bridges two systems, measure the share
   of the objects that need it which actually appear in it. An unmapped share is a duplicate/orphan
   risk, even when every mapped row is correct.
   **Classify the unmapped objects before naming them.** An object in the new system with no
   crosswalk row is either *moved but unmapped* or *genuinely new*, and the two need opposite
   handling. Test both before writing either label:
   - **Count the old system's retired records.** Count the old-system records whose status, end
     date or flag marks them as moved, closed or retired at the cutover. If that count equals mapped
     + unmapped, the unmapped objects were moved, not created.
   - **Check creation dates.** A genuinely new object was created on or after the cutover. One
     created earlier, or whose first activity is the cutover date, was moved.
   - **Try a secondary match.** Match unmapped objects to old-system records on a stable attribute
     the two systems share (serial number, tax ID, name + address, email).
   *Moved but unmapped* objects split one real-world object into two silver rows, and their old
   history won't link to their new activity. Record the count, propose the secondary-match rule as a
   fallback, and raise a P-item to complete the crosswalk. Only objects that pass the creation-date
   test with no old-system counterpart are *new*, and a source-scoped key is correct for those.
4. Record a normalization rule per format (strip prefix, left-pad, trim) and size the **unmatched
   bucket**. A non-zero unmatched bucket becomes a P-item; never an inner join that drops the rows
   silently.
5. **Report the leftovers, not a verdict.** For every crosswalk or key map used, emit one row per object
   type: Crosswalk · Object type · Needing it · Matched via crosswalk · Matched via fallback (rule) ·
   Matched nothing · Unmapped share · Downstream effect (duplicate silver rows, orphan FK rows) · P-item.
   Never write "none unresolved", "all keys resolved" or "0 unmapped" when any row used the fallback. Write
   the counts instead: "N matched through the fallback rule; M matched nothing (X% of Y needing it)."

**E. Sign and number encoding.**
Amounts stored as text may carry the sign in a trailing minus (`125.00-`), parentheses (`(125.00)`),
or a separate debit/credit indicator column. Some systems store money as integer cents or as
binary-float strings. Probe before casting:
`SELECT COUNT_IF({amt} RLIKE '-$'), COUNT_IF({amt} RLIKE '^\\('), COUNT_IF({amt} RLIKE '\\.\\d{3,}$') FROM {t}`.
A plain `CAST` turns a trailing-minus credit into NULL and a parenthesized one into an error.

**F. Code vocabularies across systems.**
Run for every coded column (status, type, reason, class, and product / price / tariff / plan codes)
that two or more Populating systems fill, and for every code used as a lookup key into a parent
built from one system's codes.
1. Profile the distinct values per system and measure the overlap:
   ```sql
   SELECT '{system_a}' AS system, TRIM({code_a}) AS code, COUNT(*) AS n FROM {t_a} GROUP BY 1, 2
   UNION ALL
   SELECT '{system_b}', TRIM({code_b}), COUNT(*) FROM {t_b} GROUP BY 1, 2
   ORDER BY code, system;
   ```
   A code that appears in only one system, while both systems carry the same business concept,
   means the two systems use different vocabularies.
2. **Look for a crosswalk in bronze first:** a reference, price, rate, product or config table that
   carries both systems' codes on one row. Cite it, and measure how many of its rows carry each
   system's code. For rows missing one system's code, find a fill rule from another shared column
   (a description, a published sheet or document number) or raise a P-item.
3. The target column holds **one vocabulary**. The transform maps every system's codes into it,
   through the crosswalk or a CASE whose meanings were confirmed from sample rows. Passing raw codes
   through (`TRIM(code_a / code_b)`) leaves one target column with two meanings for one concept.
4. **Lookup keys:** build the parent's natural key from a vocabulary every child system can produce,
   or route each child system's lookup through the crosswalk. A parent keyed on one system's codes
   and looked up with another system's codes resolves 0% for that system. Step 2.7 (d)/(e) run per
   system to catch it.

**Don't stop at the first finding per check.** A domain with two systems for one process usually has
several of these at once. Run each probe for each merged column, even after an earlier probe has
already turned up a problem.

### Step 2.5 — Gold Schema Check (Do This Before Any Ingestion Ask)
Before writing a gap/blocked entry, check the production gold catalog (`catalogs.gold`
from `conventions.yml` — `example_gold` in the Example Co profile):
```sql
SELECT table_schema, table_name, table_type
FROM {gold_catalog}.information_schema.tables   -- conventions.yml catalogs.gold
WHERE LOWER(table_schema) LIKE '%{domain}%'
   OR LOWER(table_name) LIKE '%{entity}%'
   OR LOWER(table_name) LIKE '%{keyword}%'
ORDER BY table_schema, table_name;
```
Gold tables frequently contain source data (planning-system supply plans, aggregated actuals) that was
processed but never re-ingested to bronze. Finding a gold table can demote a Blocked grade
to Partial without any new ingestion work.

### Step 2.6 — Mutability Probe (drives the load strategy — run for EVERY fact)

**Step 2.6.0 — Timestamp existence fast-exit (check this FIRST).** Before running the three-signal
tree below, look at the profiled `data_type`s (Step 2.4) for the entity's source set. If **no
source column is a typed `TIMESTAMP`/`DATE`, and any date-looking columns are STRING business dates
(not audit/update timestamps)** — the common case for stripped SAP extracts and raw CSV/JSON
ingestions — then there is **no watermark to build and nothing to measure**:

> → **All such entities → `FULL_MERGE` (→ `MV` in `sdp_pipeline` mode). Skip Signals 1–3.**
> Record: "No update timestamps in any source → full recompute only." This is not a fallback; it is
> the definitive answer whenever no audit timestamp exists. Do not walk the multi-step tree for
> entities that can only resolve one way.

Only when at least one source carries a real creation/update timestamp do you continue to the
three signals below.

**This is the probe that decides `APPEND_ONLY` vs `INCREMENTAL_MERGE` vs `SDP`.** Row count
alone does NOT determine the strategy — *mutability after insert* does. You cannot pick a
load strategy without answering: **once a source row is written, does it ever change?** Answer
it from three signals, in this order:

**Signal 1 — Entity semantics (decide this first, from the metamodel `type` + name/grain).**
`vibe_metamodel_product.type = 'Transactional'` plus an event-grain name is the strongest
tell. A row that records *something that happened* is append-only by nature — the business
never edits a past event; corrections arrive as new reversing rows.

| Entity shape | Mutability | Default strategy |
| --- | --- | --- |
| Transaction / event / posting / movement / completion / reading / log line | **Append-only** (write-once) | `APPEND_ONLY` |
| Status / header / master / order / job / schedule (has a lifecycle) | **Mutable** (status, dates, qty change over time) | `INCREMENTAL_MERGE` or `FULL_MERGE` by size |

**Signal 2 — Timestamp divergence (confirm Signal 1 against the actual data).** If the source
carries both a creation timestamp and a last-update timestamp, one query settles it:

```sql
SELECT
  COUNT(*)                                                              AS total_rows,
  SUM(CASE WHEN {last_update_col} > {creation_col} THEN 1 ELSE 0 END)   AS mutated_rows,
  ROUND(100.0 * SUM(CASE WHEN {last_update_col} > {creation_col} THEN 1 ELSE 0 END)
        / NULLIF(COUNT(*), 0), 2)                                       AS pct_mutated
FROM {catalog}.{schema}.{table};
```

Interpret:
- `pct_mutated ≈ 0` (creation == last-update for ~all rows) → **nothing is updated after
  insert → `APPEND_ONLY`.** The `{creation_col}` becomes the watermark used only to *skip
  re-reading history*, not to catch updates.
- `pct_mutated` meaningfully > 0 → **rows are mutated → `INCREMENTAL_MERGE`**, and
  `{last_update_col}` is the watermark column. Record it — the build skill wires it into the
  `WHERE {watermark} > (SELECT MAX(_source_updated_at) FROM tgt)` predicate.
- **Only one timestamp, or neither** → you cannot measure mutation and (for a mutable entity)
  cannot build a safe watermark. This is the escalation trigger — see Signal 3.

**Signal 3 — Watermark availability (gates whether incremental is even possible).** A mutable
fact with **no reliable update timestamp** (or one that isn't reset on updates) has no safe
watermark: a watermarked read would silently miss in-place edits. Per the skill's escalation
rule, **stamp these `SDP` (Lakeflow AUTO CDC)**, not a silent `FULL_MERGE` — and record it as a
cross-team dependency, because SDP's CDC path needs **Change Data Feed enabled on the bronze
source going forward** (see below). Do NOT downgrade to full MERGE just because it "works" — a
100M+ mutable fact on nightly full MERGE is the exact shape the ETL skill forbids.

> **Change Data Feed is NOT required for `APPEND_ONLY` or watermarked `INCREMENTAL_MERGE`.**
> Those read bronze as-is and filter on a timestamp column — no CDF, no streaming, no bronze
> reconfiguration. CDF (`table_changes(...)`, `delta.enableChangeDataFeed = true`) is needed
> ONLY to (a) capture **deletes**, or (b) drive **SDP / AUTO CDC** for a mutable fact with no
> usable watermark. CDF is not retroactive — it must be enabled on bronze *before* the changes
> occur — and it's owned by the bronze ingestion team, so flag it as a dependency, never assume
> it. **Most facts — event-ledger facts especially — need none of this.**

> **In `sdp_pipeline` mode, `SDP` is not automatically AUTO CDC.** The `SDP` label above means
> "escalate — a plain watermark MERGE won't do." In a Lakeflow pipeline that resolves to one of two
> primitives depending on how changes arrive: **AUTO CDC INTO** (a real per-row keyed change feed
> exists — needs CDF) or an **incremental `REPLACE WHERE` flow** (large fact with windowed / late-
> arriving corrections but *no* per-row CDC feed — needs no CDF). Pick per `sdp-strategy-mapping.md`
> "The large mutable fact"; do not assume CDF is required until you've confirmed which primitive fits.

Record the probe result per fact — it maps straight to `etl_detailed_spec.md` Section 5 and the
S2T report's per-table **Load strategy** line:

| Fact (shape) | Row tier | pct_mutated | Watermark col | → Strategy |
| --- | --- | --- | --- | --- |
| event ledger (completion / transaction) | high-volume | ≈ 0 | creation ts (history-skip only) | APPEND_ONLY |
| lifecycle record (job / order) | mid-volume, mutable | > 0 | last-update ts | INCREMENTAL_MERGE |
| lifecycle record, no update ts | high-volume, mutable | — (no update ts) | none | SDP (CDF dependency) |

---

## Step 2.7 — Model Assertion Validation (the surgical lens — run for EVERY entity)

Phase 2C (in `model-completeness-protocol.md`) is the **additive** lens ("what did the model
*omit*?"). Step 2.7 is the **surgical** lens: **"what did the model *assert* that the data
contradicts?"** The vibe model declares a
grain, a type, a primary key, and FK targets for every entity. Those declarations are hypotheses
until profiled bronze confirms them. A model can be perfectly *complete* yet *wrong* about a
grain or a key — Step 2C won't catch that; this step does.

Run these assertion probes per entity, in the same style as the Phase 2 queries (unqualified
names resolved via the `conventions.yml` `bronze_sources` map, batchable across entities).
Assertions (a)–(d) are intra-source; **(e) covers cross-source FKs** — run it whenever an FK's
declared parent lives in a different source system than the child. **(f)** checks filter columns,
and **(g)** checks that the chosen source records the entity's own process, not a neighbouring one.
**Never auto-correct** — every contradiction becomes a **decision** routed to the Step 2C.4 human
gate, each carrying either a **Suggested next_vibes.md action** (iterate upstream) or an in-place
Genie-Code `vibe_metamodel_*` edit (small correction).

**Assertion (a) — Grain uniqueness.** The model declares "one row per {X}". Test whether the
declared natural key actually holds at that grain in the best source, or whether the real grain
is finer (e.g. the model says one row per `job`, but the source is one row per `job`+`operation`):
```sql
SELECT COUNT(*)                                   AS source_rows,
       COUNT(DISTINCT {declared_natural_key})     AS distinct_at_declared_grain,
       COUNT(*) - COUNT(DISTINCT {declared_natural_key}) AS excess_rows
FROM {catalog}.{schema}.{best_source_table};
```
`distinct_at_declared_grain < source_rows` ⇒ the declared grain does NOT hold — the natural key
repeats. Either the real grain is finer, or the source carries duplicates to dedupe. Surface it.

**Assertion (b) — Type vs mutability cross-check** (reuse the Step 2.6 `pct_mutated` result — do
not re-query). The model declares `Master` or `Transactional`. Cross-check against mutability:
- Declared **`Master`** but the source is **append-only** (`pct_mutated ≈ 0`, event-shaped name)
  ⇒ contradiction — likely a transactional/event entity mislabeled as a master.
- Declared **`Transactional`** but the source is **mutable with a lifecycle** (`pct_mutated` > 0,
  status/date columns change) ⇒ contradiction — likely a lifecycle master mislabeled as a fact.
No new query — this is a table lookup against the Step 2.6 result per entity.

**Assertion (c) — PK duplicate count.** The declared natural key must be unique in the best
source. Quantify the violation directly:
```sql
SELECT COUNT(*) AS duplicate_key_groups
FROM (
  SELECT {declared_natural_key}
  FROM {catalog}.{schema}.{best_source_table}
  GROUP BY {declared_natural_key}
  HAVING COUNT(*) > 1
) dup_keys;
```
`duplicate_key_groups > 0` ⇒ the declared PK is not unique at source. Either the key is composite
(needs another column) or the grain assertion (a) is wrong. Surface with the count as evidence.

**Assertion (d) — FK cardinality probe.** The model declares an FK (`foreign_key_to`) that is
expected to resolve 1:many (each child points to exactly one parent). Two things can be wrong:
the child can be **unresolvable** (orphans), and the relationship can be **many:many** (the
"parent" key is not unique on the parent side). Test **both** — and note that a naive
`LEFT JOIN` count silently *under-reports* orphans when the parent key is non-unique, because the
join fans out and inflates the row count. So measure the orphan rate against the parent's
**distinct** key set, and probe parent-key uniqueness separately:
```sql
SELECT
  c.child_rows,
  c.unresolved_children,
  ROUND(100.0 * c.unresolved_children / NULLIF(c.child_rows, 0), 2) AS pct_unresolved,
  p.parent_rows,
  p.distinct_parent_keys,
  (p.parent_rows > p.distinct_parent_keys)                          AS parent_key_not_unique
FROM (
  -- orphan rate, fan-out-safe: compare child FK values to the DISTINCT parent key set
  SELECT
    COUNT(*)                                                        AS child_rows,
    SUM(CASE WHEN {child_fk_col} NOT IN (
          SELECT {parent_key} FROM {catalog}.{schema}.{parent_source}
          WHERE {parent_key} IS NOT NULL
        ) THEN 1 ELSE 0 END)                                        AS unresolved_children
  FROM {catalog}.{schema}.{child_source}
) c
CROSS JOIN (
  -- parent-key uniqueness: parent_rows > distinct_parent_keys ⇒ many:many
  SELECT COUNT(*) AS parent_rows, COUNT(DISTINCT {parent_key}) AS distinct_parent_keys
  FROM {catalog}.{schema}.{parent_source}
) p;
```
High `pct_unresolved` ⇒ the declared FK does not resolve (wrong join key or wrong parent).
`parent_key_not_unique = true` ⇒ the relationship is **many:many** and needs a bridge entity —
the declared 1:many FK is wrong. Surface either as a decision.

**Test per Populating system, against the key the build will compute.** When Step 2.3b gives the
child two or more Populating systems, run (d), and (e) where it applies, **once per system**. Use
each system's own lookup column and transform, and test against the parent key **as the parent's
S2T key derivation builds it**, not against a raw parent column:
```sql
SELECT '{system_a}' AS system, COUNT(*) AS child_rows,
       COUNT_IF({lookup_expr_a} NOT IN (SELECT {parent_key_expr} FROM {parent_source}
                                        WHERE {parent_key_expr} IS NOT NULL)) AS unresolved
FROM {child_source_a}
UNION ALL
SELECT '{system_b}', COUNT(*),
       COUNT_IF({lookup_expr_b} NOT IN (SELECT {parent_key_expr} FROM {parent_source}
                                        WHERE {parent_key_expr} IS NOT NULL))
FROM {child_source_b};
```
A pooled rate hides a system whose rows all fail. If the larger system resolves 100% and the
smaller one 0%, the pooled rate still looks healthy. Report the rate per system. The usual cause
of a 0% system is a code-vocabulary mismatch (Step 2.4d F): the parent key is built from one
system's codes. Fix the key or the lookup through a crosswalk, then re-test. **Never write "0
orphans" for an FK unless every Populating system was tested.**

**Assertion (e) — Cross-source FK resolution (run when parent and child come from DIFFERENT source
systems).** Assertion (d) assumes parent and child sit in the same bronze schema. The FKs that
actually fail in production are **cross-source** — the child and parent are mastered in different
systems with different ID vocabularies, and the join runs through a *bridge column*, not a shared
key. In a prior run these were the real breakage points:
- `order.quotation_id` resolves via `quote.converted_order_number → vbak.vbeln` (CRM → SAP)
- `return_order.order_id` resolves via `rma_request.original_order_number → vbak.vbeln` (Portal → SAP)
- `edi_order_message.order_id` resolves via `edi_message_log.order_number → vbak.vbeln` (EDI → SAP)

Detect these from §1.3: an FK whose `foreign_key_to` target lives in a different source system than
the child (different `bronze_sources` entry), OR where the join needs a bridge column rather than a
same-named key. Probe resolution across the two systems explicitly:
```sql
-- Cross-source FK: {child_system}.{child_table}.{bridge_col} → {parent_system}.{parent_table}.{parent_key}
-- Fan-out-safe: test the child bridge value against the DISTINCT parent key set (no JOIN).
-- A LEFT JOIN here would multiply child rows whenever the parent bridge key is non-unique
-- (e.g. several quote rows share one converted_order_number), inflating BOTH counts and
-- corrupting pct_resolved. Membership-test instead so each child row is counted exactly once.
SELECT
  COUNT(*)                                                          AS child_rows,
  SUM(CASE WHEN c.{bridge_col} IN (
        SELECT {parent_key} FROM {parent_catalog}.{parent_schema}.{parent_table}
        WHERE {parent_key} IS NOT NULL
      ) THEN 1 ELSE 0 END)                                          AS resolved,
  ROUND(100.0 * SUM(CASE WHEN c.{bridge_col} IN (
        SELECT {parent_key} FROM {parent_catalog}.{parent_schema}.{parent_table}
        WHERE {parent_key} IS NOT NULL
      ) THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 1)                AS pct_resolved
FROM {child_catalog}.{child_schema}.{child_table} c;
-- If the join needs a transform (e.g. c.converted_order_number = p.vbeln with a cast/trim),
-- apply it to {bridge_col} inside the IN-subquery's SELECT, keeping the single-row-per-child count.
```
Interpret cross-source resolution rates by *design intent*, not against a 100% bar:
- A **low** rate can be **expected and correct** — only ~20% of quotes convert to orders, so
  `order → quotation` resolving at ~20% is the business truth, not a defect. State the expected
  rate in the finding.
- A **0% / near-0%** rate on a relationship that *should* resolve is the real signal — usually a
  vocabulary gap (portal reason codes `code_a/code_b/code_c` never map to SAP `augru`) or a wrong bridge
  column. That becomes a decision (accept NULL FK, or build a mapping table) at the Step 2C.4 gate.

Record each cross-source FK with its bridge column, the two systems, the observed `pct_resolved`
(per Populating child system, as in (d)), and the expected rate — this feeds the S2T report's
"Cross-Source FK Resolution Summary".

**Indirect (multi-hop) FK resolution.** When the child source carries no column for the parent key,
don't defer the FK yet. Try lookup paths of up to **two hops** through entities this run has already
mapped, e.g. `interval_usage → meter → meter_installation (effective-dated) → rate_schedule`. Pick the
path whose every hop is a declared FK or a verified bridge, and match effective-dated hops on the
child's event date. Then run the per-system orphan test (d) on the path's result. Record the path in
the `FK Lookup` cell (`via meter → meter_installation`). The FK is "no conforming source" only when no
path of two hops or fewer exists. Name the paths you tried in the evidence.

**Assertion (f) — Filter-column existence (run for any entity whose mapping carries a WHERE clause).**
When an entity is populated by *filtering* a shared source (e.g. `delivery_schedule` = `vbep` rows
`WHERE ettyp IN ('LP','LZ','LZE')`), the filter column MUST exist in the actual bronze table. If it
does not, the entity produces **0 rows always** — that is **Blocked (filter column absent)**, not
Partial. A "Partial" grade implies some columns populate; a missing filter column means the entity's
source selection is unapplicable. Validate the filter column against `information_schema.columns`
during Step 2.4:

```sql
SELECT COUNT(*) AS filter_col_present
FROM {catalog}.information_schema.columns
WHERE table_schema = '{schema}' AND table_name = '{source_table}'
  AND column_name = '{filter_column}';   -- 0 ⇒ the WHERE predicate can never match → Blocked
```

If `filter_col_present = 0`: grade the entity **Blocked (filter column absent)** and record:
"Expected filter column `{col}` not present in `{source}`. Entity requires either a different source
or the filter column added to the bronze extract." The build then emits a `WHERE FALSE` stub (with
that reason as a comment) rather than a WHERE clause on a column that does not exist.

**Assertion (g) — Source-process fit (run for EVERY entity before grading it).** A source can have
the right *shape* (a key, a date, a status, an account FK) and still record a **different business
process** than the entity describes. Mapping it anyway yields a full-looking table of the wrong
facts, and the grade comes out Partial when the honest answer is Blocked. Typical proxies are
upstream or downstream steps of the real process, or one of its outcomes:

| Entity intent (from the product description) | Tempting proxy | Why it isn't the entity |
| --- | --- | --- |
| Warranty claim (customer files a claim; adjudicated, paid or denied) | Service visits flagged "under warranty" | Visits are a field outcome. Most claims have no visit, and the adjudication fields have no home |
| Return / RMA (customer requests a return; authorized, received, credited) | Credit memos | A credit is one possible ending of a return, and credits also exist with no return behind them |
| Sales quotation | Draft orders with a "quote" type | Captures only the quotes that converted; lost quotes, the win-rate denominator, are missing |

Run two checks:

1. **Intent match.** Put the entity's product description next to the candidate source: its table
   name, its grain, and the event its dates mark. Ask: *"Does one row of this source mean one
   instance of what the description says the entity records?"* If the source's own event belongs to
   a different step of the process, it is a proxy.
2. **Shared grain source.** Go through your draft mapping (not bronze) and list each source table
   that is the **grain source** (the table whose key becomes the entity's key) for two or more
   entities in the domain. Two entities with different intents cannot both take their grain from the same rows. Either one
   is a proxy, or the model splits one process into two entities that should be one. Unless the
   model explicitly declares a 1:1 split, surface it.

**Disposition.** A proxy-only entity is graded **Blocked (proxy source only)** in the S2T report.
Record the proxy as an enrichment or cross-check source for the entity (it often supplies a few
real columns once the true source lands). The ingestion ask names the real system of record for the
process. Never fill the entity from the proxy to avoid a Blocked grade: Blocked plus an ingestion
ask is the correct, honest answer.

**Assertion (h) — Single-valued FK fan-in (run for every single-valued FK on a Transactional
entity).** Each row of the entity is meant to have exactly one parent. Measure it on the source, at
the entity's grain, per Populating system:
```sql
SELECT '{system}' AS system, COUNT(*) AS entity_keys,
       COUNT_IF(n_parents > 1) AS keys_with_many_parents
FROM (SELECT {entity_natural_key}, COUNT(DISTINCT {parent_key_expr}) AS n_parents
      FROM {source joined to its line/segment/allocation table} GROUP BY {entity_natural_key});
```
`keys_with_many_parents > 0` is a **cardinality contradiction** (a header spanning several service
agreements, a payment allocated across bills). Record it as a `Kind: structure` decision, even when
the count is small, and quote the count. Don't skip it because the relationship looks obviously
single-valued: this check is what keeps the finding from depending on which tables a run happens to
open.

### Step 2.7 output — Model Assertion Findings

Output a findings table; contradictions flow to the **same** human gate as Phase 2C (Step 2C.4 in
`model-completeness-protocol.md`).

| # | Entity | Assertion tested | Model declared | Data shows | Contradiction? | Suggested disposition (prompt or in-place edit) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | (example) `wip_job` | Grain (a) | one row per `WIP_ENTITY_ID` | `WIP_ENTITY_ID` repeats across `ORGANIZATION_ID` | Yes | vibe-model prompt: "Correct `wip_job` natural key to composite `WIP_ENTITY_ID + ORGANIZATION_ID`; grain is one row per job per org." |
| 2 | (example) `oee_record` | Type (b) | `Master` | append-only, `pct_mutated ≈ 0`, event-shaped | Yes | vibe-model prompt: "Reclassify `oee_record` from Master to Transactional — it is an append-only reading event." |
| 3 | (example) `routing_operation` | FK (d) | FK to `routing` resolves 1:many | 10% unresolved children | Yes | in-place Genie-Code edit: fix `foreign_key_to` join column, OR prompt if a bridge entity is needed |
| 4 | (example) `return_order` | Cross-source FK (e) | `order_reason_id` resolves to SAP `augru` | 0% — portal codes `code_a/code_b/code_c` unmapped to SAP vocab | Yes (unexpected 0%) | decision: accept NULL FK (P1), or build a portal→SAP reason mapping table |
| 5 | (example) `order` | Cross-source FK (e) | `quotation_id` resolves CRM→SAP | about 20% resolved (only converted quotes) | No — expected | none; ~20% is the business conversion rate, record as expected |
| 6 | (example) `warranty_claim` | Source-process fit (g) | claims filed, adjudicated, paid | only source is service visits flagged warranty; same table is also the grain source for `service_visit` | Yes (proxy) | grade Blocked (proxy source only); keep visits as a cross-check source; ingestion ask = the warranty/claims system |

**Do NOT auto-correct.** Present the evidence (counts, pct) and the suggested disposition; the
user decides at the Step 2C.4 gate whether to iterate upstream or edit in place via Genie Code.

---

## Step 2.8 — Cross-Domain FK Availability Check

The FK graph (§1.3 / §1.5) enumerates FKs whose parent lives in **another domain**
(`manufacturing.plant`, `customer.account`, `pricing.price_list`, …). Merely listing them is not
enough — the build needs to know, per parent, whether the FK can *ever* resolve. Grade each unique
cross-domain parent:

```sql
-- Per unique cross-domain target (parent_catalog.parent_schema.parent_table):
SELECT COUNT(*) AS parent_rows
FROM {parent_catalog}.{parent_schema}.{parent_table};   -- errors ⇒ table doesn't exist
```

| Grade | Condition | Build guidance |
| --- | --- | --- |
| **Resolvable** | Parent silver table exists **and is populated** | Soft `EXPECT (fk IS NOT NULL)` — track resolution rate in the event log |
| **Deferred** | Parent table exists but is **empty** (parent domain not built yet) | FK will be NULL until the parent domain loads — expected NULL, not a defect; do not gate on it |
| **Blocked** | Parent table **does not exist** at all | Structural gap — the FK cannot resolve; record as an ingestion/build dependency on the parent domain |

Record the grade per cross-domain FK in the S2T report so the build knows which FKs to EXPECT
(Resolvable), which to accept as NULL (Deferred), and which are a cross-domain dependency (Blocked).
This turns "43 cross-domain FKs noted and moved on" into an actionable, graded list. In `normalized`
mode all three are nullable by convention (no `-1` sentinel); the grade still tells the build and
the downstream validation skill what NULL rate is *expected* vs a real orphan.

**Next domain (informational, for the Executive Summary).** Derive it from this step's output and the
Step 2.2 search:
1. Candidates are the unique cross-domain parent products graded **Deferred** above (the parent exists but
   is empty). The parent's domain comes from the metamodel.
2. Keep only candidates for which bronze holds candidate tables (the Step 2.2 search finds sources for the
   parent entity).
3. Rank by the number of Deferred FKs in this domain that the candidate would unblock. Break ties by the
   candidate's count of sourced entities, then by the smaller domain.

> **Next — Phases 2B & 2C** continue in `model-completeness-protocol.md`: inventory any existing
> V1/MVP or sibling-variant build (2B), then run the reverse coverage check and the shared human
> gate (2C). Do that before drafting the S2T report.

---

## Parallel Query Strategy

Run independent queries in parallel (not sequentially) by issuing multiple `executeCode`
tool calls in the same turn:
- **Turn 1:** Metamodel queries 1.2 + 1.4 in parallel
- **Turn 2:** Schema-wide table search (all schemas) + V1/MVP inventory in parallel
  (inventory protocol: `model-completeness-protocol.md` Phase 2B)
- **Turn 3:** Row count batches + column DESCRIBE for top candidates in parallel
- **Turn 4:** Model completeness check (unmapped sources) after S2T mapping is drafted
  (`model-completeness-protocol.md` Phase 2C)

Never wait for one query to return before issuing the next if they are independent.
Typical discovery requires 4–6 turns of parallel queries before moving to Phase 3.
