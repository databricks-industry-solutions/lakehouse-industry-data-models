# Metamodel-to-Governance Mapping

This reference file explains how to read the vibe model `_metamodel` and map its
structure to Unity Catalog governance primitives for the Discover page.

## Locating the Metamodel

The metamodel location is defined in `conventions.yml`:

```yaml
vibe_model:
  catalog:          manufacturing_mvm_v1    # catalog containing the metamodel
  schema:           sales_order             # the domain's schema in the metamodel
  metamodel_schema: _metamodel              # always _metamodel
```

The fully qualified metamodel tables are:
- `{vibe_model.catalog}.{vibe_model.metamodel_schema}.domain`
- `{vibe_model.catalog}.{vibe_model.metamodel_schema}.product`
- `{vibe_model.catalog}.{vibe_model.metamodel_schema}.attribute`
- `{vibe_model.catalog}.{vibe_model.metamodel_schema}.business`

## Table: `_metamodel.domain`

**Purpose:** Domain-level metadata — the top-level governed domain.

| Column | Governance Use |
| --- | --- |
| `domain` | **Process domain name** — title-case it for `display_name` (`meter_to_cash` → "Meter to Cash"). The tag key is the display name, prefixed by the org name only if the user chooses three tiers. |
| `description` | **Seed for the process domain description and overview Page** — combine with build and validation facts per the template in `domain-walkthrough.md`; don't paste it verbatim. |
| `division` | **Organizational grouping** — used for domain card sorting or as a top-level filter on Discover. E.g., `business`, `operations`, `corporate`. |
| `reference` | **Industry standards** — e.g., "ISO 9001 / Order-to-Cash Best Practices". Cite in the overview Page's Sources section. |

**Hierarchy choice (ask the user):** the metamodel gives process → subdomain. Whether
an organization node sits above the process is not in the metamodel — it is the
hierarchy question in Mode A Phase 1. Default: two tiers (`{Process}` →
`{Process}/{Subdomain}`). Three tiers (`{Org}` → `{Org}/{Process}` →
`{Org}/{Process}/{Subdomain}`) only for separately modeled subsidiaries or demos. The
org name, if needed, comes from `_metamodel.business`.

**Query pattern:**
```sql
SELECT DISTINCT domain, description, division, reference
FROM {metamodel_catalog}._metamodel.domain
WHERE domain = '{domain_name}'
```

Note: The domain table may have duplicate rows across versions. Use `DISTINCT` or
filter by `version = (SELECT MAX(version) FROM ... WHERE domain = '{domain_name}')`.

## Table: `_metamodel.product`

**Purpose:** Entity-level metadata with subdomain assignments.

| Column | Governance Use |
| --- | --- |
| `domain` | Filter key — matches `conventions.yml` domain name |
| `subdomain` | **Subdomain node** — title-case for `display_name`; tag key is `{process_tag}/{Subdomain Display Name}` (e.g. `Meter to Cash/Billing`). Merge or rename metamodel subdomains only with user approval. NULL/empty = tagged at the process level only. |
| `table_name` | Entity name — cross-reference with `build_manifest.md` to check if built. **IMPORTANT:** Rows where `table_name` contains a dot (e.g., `sales_order.order`) are fully-qualified duplicates of the bare rows — filter them out: `AND table_name NOT LIKE '%.%'` |
| `type` | **Entity type tag** — `Transactional`, `Master`, `Reference`. Apply as `entity_type` tag. |
| `description` | **Subdomain description and concept Page input** — summarize per subdomain; table COMMENTs already carry per-entity text. |

**Query pattern — subdomains with built entities:**
```sql
WITH built_entities AS (
  -- From build_manifest.md: list all entities that were actually built
  SELECT table_name FROM ({build_manifest_entity_list})
),
metamodel_entities AS (
  SELECT DISTINCT domain, subdomain, table_name, type, description
  FROM {metamodel_catalog}._metamodel.product
  WHERE domain = '{domain_name}'
    AND table_name NOT LIKE '%.%'
    AND subdomain IS NOT NULL
    AND TRIM(subdomain) != ''
)
SELECT
  m.subdomain,
  COUNT(DISTINCT m.table_name) AS total_metamodel_entities,
  COUNT(DISTINCT CASE WHEN b.table_name IS NOT NULL THEN m.table_name END) AS built_entities,
  COLLECT_SET(CASE WHEN b.table_name IS NOT NULL THEN m.table_name END) AS built_list,
  COLLECT_SET(CASE WHEN b.table_name IS NULL THEN m.table_name END) AS unbuilt_list
FROM metamodel_entities m
LEFT JOIN built_entities b ON m.table_name = b.table_name
GROUP BY m.subdomain
ORDER BY built_entities DESC
```

**Many-to-many note:** An entity can appear in multiple subdomains in the metamodel
(e.g., `delivery_schedule` appears in `contract_delivery`, `contract_pricing`, and
`delivery_planning`). Apply ALL relevant subdomain tags to that entity. This is by
design — entities participate in multiple business processes.

## Table: `_metamodel.attribute`

**Purpose:** Column-level metadata with business glossary terms.

| Column | Governance Use |
| --- | --- |
| `product` | Entity name (matches `product.table_name`) |
| `attribute` | Attribute/column name in the vibe model |
| `column_name` | Physical column name in the built table |
| `business_glossary_term` | **Concept Page candidate** — group related terms into concept clusters and rank them (see `pages-generation.md`). |
| `description` | **Definition input** for concept Pages |
| `foreign_key_to` | **Cross-domain reference** — format: `{domain}.{entity}.{column}`. When the target domain differs, list it under Known limitations on the overview Page. |
| `type` | Data type — used in a concept Page's "where it lives" table when relevant |

**Query pattern — distinct business terms for Pages:**
```sql
SELECT
  business_glossary_term,
  COUNT(*) AS usage_count,
  COLLECT_SET(CONCAT(product, '.', attribute)) AS appears_in
FROM {metamodel_catalog}._metamodel.attribute
WHERE domain = '{domain_name}'
  AND business_glossary_term IS NOT NULL
  AND TRIM(business_glossary_term) != ''
  AND product NOT LIKE '%.%'
GROUP BY business_glossary_term
ORDER BY usage_count DESC
```

**Query pattern — cross-domain FK references:**
```sql
SELECT DISTINCT
  product AS source_entity,
  attribute AS source_column,
  foreign_key_to,
  SPLIT(foreign_key_to, '\\.')[0] AS target_domain
FROM {metamodel_catalog}._metamodel.attribute
WHERE domain = '{domain_name}'
  AND foreign_key_to IS NOT NULL
  AND SPLIT(foreign_key_to, '\\.')[0] != '{domain_name}'
  AND product NOT LIKE '%.%'
ORDER BY target_domain, source_entity
```

## Table: `_metamodel.business`

**Purpose:** Organization-level context (rarely needed for per-domain governance).

Useful for:
- `data_domains` — full list of all domains in the business model (for cross-references)
- `orgnaization_divisions` — division names for organizational tag taxonomy
- `description` — business-level context for the top-level Discover page curation

## Mapping Summary

```
_metamodel.business
  └─ business name           →  Org node (three tiers only, if the user chooses it)

_metamodel.domain
  └─ domain.domain          →  Process domain (display_name + tag key)
  └─ domain.description     →  Process domain description + overview Page
  └─ domain.division        →  Organizational grouping tag
  └─ domain.reference       →  Overview Page Sources

_metamodel.product
  └─ product.subdomain      →  Subdomain node ({process_tag}/{Subdomain})
  └─ product.type           →  entity_type tag value
  └─ product.description    →  Subdomain description, concept Pages
  └─ product.table_name     →  Cross-ref with build_manifest.md (built vs. unbuilt)

_metamodel.attribute
  └─ attribute.business_glossary_term  →  Concept Pages (grouped)
  └─ attribute.description             →  Concept Page definitions
  └─ attribute.foreign_key_to          →  Overview Page Known limitations
```
