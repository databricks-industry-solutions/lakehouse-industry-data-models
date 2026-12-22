# Tagging & Certification

Patterns for applying domain/subdomain tags, certification and custom taxonomy tags to
Unity Catalog tables and workspace assets. All patterns are idempotent.

**Primary path: the tag-assignment APIs** (see the built-in `domains` skill, "Add or remove
an asset"). SQL is the fallback and the form used in `enrich_uc_governance.sql`.

| Asset | Call | Key fields |
| --- | --- | --- |
| UC table | `POST /api/2.1/unity-catalog/entity-tag-assignments` | `entity_type: "tables"`, `entity_name: "catalog.schema.table"`, `tag_key` |
| Notebook / dashboard / Genie space / app | `POST /api/2.0/entity-tag-assignments` | `entity_type: "notebooks" / "dashboards" / "geniespaces" / "apps"`, `entity_id`, `tag_key` |

Leave `tag_value` empty for domain tags (that is how the live Ridgeline domain is tagged;
never invent values like `'member'`). Run the calls as one approved batch.

The workspace endpoint's schema says `/` is not allowed in `tag_key`, but slashed domain
keys are accepted in practice: on Ridgeline (2026-12-21) `Ridgeline Energy/Meter to Cash`
was assigned to notebooks, dashboards and Genie spaces with HTTP 200. Still test one asset
before batching; if rejected, quote the error and list those assets for the user to add
with **Add to domain** in Discover. Verify with `searchAssets` `tags: [process_tag]`.

## SQL Syntax Reference

### ALTER ... SET TAGS (default for every tag with a key and value)

Use this form for domain, subdomain and custom taxonomy tags. It works on pipeline-built
materialized views too (`ALTER TABLE` succeeded on all 26 Ridgeline MVs; no
`ALTER MATERIALIZED VIEW` fallback was needed).

```sql
-- Apply tags to a table
ALTER TABLE catalog.schema.table_name SET TAGS ('tag_key' = 'tag_value');

-- Apply tags to a column
ALTER TABLE catalog.schema.table_name ALTER COLUMN col_name SET TAGS ('pii' = 'true');

-- Remove tags
ALTER TABLE catalog.schema.table_name UNSET TAGS ('tag_key');
```

### SET TAG ON (certification and value-less keys only)

```sql
-- Certification (value is an unquoted identifier)
SET TAG ON TABLE catalog.schema.table_name system.certification_status = certified;

-- Value-less domain tag (backtick the key)
SET TAG ON TABLE catalog.schema.table_name `Ridgeline Energy/Meter to Cash`;

-- Remove a tag
UNSET TAG ON TABLE catalog.schema.table_name tag_key;
```

**Do not** write `SET TAG ON TABLE t source_system = 'ratebook'`: a quoted string value
fails with `[INVALID_SET_SYNTAX]` (seen on serverless, 2026-12-21). Use
`ALTER TABLE t SET TAGS ('source_system' = 'ratebook')` instead.

Both `ALTER ... SET TAGS` and `SET TAG ON` are upserts.

## Permission Requirements

| Action | Required Permissions |
| --- | --- |
| Apply governed tag | `ASSIGN` on the governed tag + `APPLY TAG` on the object + `USE SCHEMA` + `USE CATALOG` |
| Apply certification | `ASSIGN` on `system.certification_status` + `APPLY TAG` on the object |
| Apply custom tag | `APPLY TAG` on the object + `USE SCHEMA` + `USE CATALOG` |
| Remove tag | Same as apply |

If the user lacks permissions, the skill should report which permissions are needed
and generate the `GRANT` statements for an admin to run.

## Domain Tag Application

**Tag tables individually** (silver and gold), with the process domain's tag key.
The `_validation_table_result`, `_validation_column_result`, `_validation_run` and
`_gap_registry` tables are not business assets and must not appear on Discover. Tag a
schema only if the user asks for it.

Domain tag keys contain spaces, `/` and sometimes `&`, so quote them in SQL:

```sql
-- Two tiers: process tag = 'Meter to Cash'
-- Three tiers: process tag = 'Ridgeline Energy/Meter to Cash'
ALTER TABLE {catalog}.{silver_schema}.bill SET TAGS ('{process_tag}' = '');
ALTER TABLE {catalog}.{gold_schema}.fact_bill SET TAGS ('{process_tag}' = '');
-- ... repeat for each built table in build_manifest.md
```

Verify the exact key against `GET /api/2.0/domains/{id}` (`tag_key`) before writing.

## Subdomain Tag Application

A subdomain's tag key is its parent's `tag_key` + `/` + its display name, e.g.
`Meter to Cash/Billing` or `Ridgeline Energy/Meter to Cash/Payments & Collections`.
A table carries **both** the process tag and its subdomain tag(s) — the live Ridgeline
tables do.

```sql
-- Silver entity and the gold tables built from it share the subdomain
ALTER TABLE {catalog}.{silver_schema}.bill SET TAGS ('{process_tag}/Billing' = '');
ALTER TABLE {catalog}.{gold_schema}.fact_bill SET TAGS ('{process_tag}/Billing' = '');
ALTER TABLE {catalog}.{gold_schema}.bridge_bill_service_agreement SET TAGS ('{process_tag}/Billing' = '');

-- Shared conformed dimension: process tag only, no subdomain tag
ALTER TABLE {catalog}.{gold_schema}.dim_date SET TAGS ('{process_tag}' = '');
```

**Many-to-many handling:** An entity may belong to multiple subdomains in the metamodel.
Apply ALL relevant subdomain tags. This is correct — the Discover page supports it.

## Certification Application

```sql
-- Certify a Grade A/B entity
SET TAG ON TABLE {catalog}.{schema}.order system.certification_status = certified;

-- Revoke certification (Grade dropped below B on re-validation)
UNSET TAG ON TABLE {catalog}.{schema}.order system.certification_status;
```

**Rules:**
- Only apply to entities with Grade A (≥95%) or Grade B (85–94%) from `validation_summary.md`
- Never certify an entity that hasn't been validated
- Layer policy: certify gold once validation passes; certify a silver table only when its
  `acceptance_summary.md` Status is `ACCEPTED`, `ACCEPTED (no findings)` or
  `ACCEPTED_WITH_DEFERRALS` and its business sign-off is `SIGNED_OFF` (unless the manifest
  records "acceptance only"), even at Grade A (SKILL.md Certification Policy). Ridgeline:
  13/13 gold certified, silver held while every acceptance item was still `PENDING`
- On assessment re-run, revoke certification if grade dropped below B
- Revocation requires user confirmation (Mode B, Rule 6)

## Custom Taxonomy Tags

Additional tags for discoverability and filtering:

```sql
-- Source system (from build_manifest.md)
ALTER TABLE {catalog}.{schema}.order SET TAGS (
  'source_system' = 'sap_sd',
  'entity_type' = 'Transactional',
  'domain_layer' = 'silver',
  'load_strategy' = 'materialized_view'
);

-- For hybrid models, tag gold tables too
ALTER TABLE {gold_catalog}.{gold_schema}.fact_orders SET TAGS (
  'source_system' = 'sap_sd',
  'entity_type' = 'Fact',
  'domain_layer' = 'gold',
  'load_strategy' = 'materialized_view'
);
```

## Generating `enrich_uc_governance.sql`

The skill produces an idempotent SQL script at
`docs/.pipeline/handoffs/enrich_uc_governance.sql` that can be run on every deploy.

**Template:**

```sql
-- enrich_uc_governance.sql
-- Idempotent UC governance tags for {domain} domain
-- Generated by domain-governance skill · {date}
-- Re-run safe: SET TAG is upsert-semantic; UNSET is no-op if absent.

-- ============================================================
-- 1. DOMAIN TAGS (silver + gold, utility tables excluded)
-- ============================================================
{for each built table in build_manifest.md}
ALTER TABLE {catalog}.{schema}.{table} SET TAGS ('{process_tag}' = '');
{end for}

-- ============================================================
-- 2. SUBDOMAIN TAGS (from _metamodel.product.subdomain; gold inherits from source silver)
-- ============================================================
{for each (table, subdomain) pair; skip shared dimensions}
ALTER TABLE {catalog}.{schema}.{table} SET TAGS ('{process_tag}/{Subdomain Display Name}' = '');
{end for}

-- ============================================================
-- 3. CERTIFICATION (Grade A/B entities only)
-- ============================================================
{for each table with Grade A or B that passes the layer policy}
SET TAG ON TABLE {catalog}.{schema}.{table} system.certification_status = certified;
{end for}

-- ============================================================
-- 4. CUSTOM TAXONOMY TAGS
-- ============================================================
{for each entity}
ALTER TABLE {catalog}.{schema}.{entity} SET TAGS (
  'source_system' = '{source}',
  'entity_type' = '{type}',
  'domain_layer' = 'silver'
);
{end for}
```

## Verification Queries

After applying tags, verify with these queries:

```sql
-- Check domain tags
SELECT table_name, tag_name, tag_value
FROM {catalog}.information_schema.table_tags
WHERE schema_name = '{schema}'
  AND tag_name = '{process_tag}'
ORDER BY table_name;

-- Check subdomain tags
SELECT table_name, tag_name, tag_value
FROM {catalog}.information_schema.table_tags
WHERE schema_name = '{schema}'
  AND tag_name LIKE '{process_tag}/%'
ORDER BY tag_name, table_name;

-- Expected-vs-actual counts per tag per schema (compare to the approved plan)
SELECT schema_name, tag_name, COUNT(*) AS tables
FROM {catalog}.information_schema.table_tags
WHERE schema_name IN ('{silver_schema}', '{gold_schema}')
  AND (tag_name LIKE '{process_tag}%' OR tag_name = 'system.certification_status')
GROUP BY ALL
ORDER BY schema_name, tag_name;

-- Check certification
SELECT table_name, tag_name, tag_value
FROM {catalog}.information_schema.table_tags
WHERE schema_name = '{schema}'
  AND tag_name = 'system.certification_status'
ORDER BY table_name;

-- Full governance summary
SELECT
  t.table_name,
  MAX(CASE WHEN t.tag_name = '{process_tag}' THEN 'yes' END) AS domain_tag,
  COLLECT_SET(CASE WHEN t.tag_name LIKE '{process_tag}/%' THEN t.tag_name END) AS subdomain_tags,
  MAX(CASE WHEN t.tag_name = 'system.certification_status' THEN t.tag_value END) AS certification,
  MAX(CASE WHEN t.tag_name = 'entity_type' THEN t.tag_value END) AS entity_type,
  MAX(CASE WHEN t.tag_name = 'source_system' THEN t.tag_value END) AS source_system
FROM {catalog}.information_schema.table_tags t
WHERE t.schema_name = '{schema}'
GROUP BY t.table_name
ORDER BY t.table_name;
```

## Tag Name Constraints

- Domain tag keys are display-name paths: spaces and `&` are allowed (verified on
  Ridgeline Energy); `/` separates levels, so a single node's name cannot contain `/`
- The top-level key has no `/`; each level down adds one (up to five levels in total)
- Tag values: leave empty for domain tags; max 256 characters otherwise
- Max 50 tags per object — a table with several subdomains plus taxonomy tags can approach it
- The workspace tag-assignment API documents `/` as disallowed in `tag_key`; test before
  relying on it for subdomain tags on workspace assets
