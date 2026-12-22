# Example: Ridgeline Energy — Meter to Cash

The live reference implementation of this skill, read back from the APIs on
2026-12-21. Use it as a pattern for shape, tone and density. Do not copy its values into
another project, and re-read the live objects before relying on any id below.

**This is the three-tier demo shape.** Ridgeline groups several processes under one
organization node because it is a demo. For a customer with one organization (no
separately modeled subsidiaries), the typical choice is **two tiers**: `Meter to Cash` →
`Meter to Cash/Billing`. The skill asks which one the user wants.

## Hierarchy

| Node | domain_id | tag_key | Icon |
| --- | --- | --- | --- |
| Ridgeline Energy | `<id>` | `Ridgeline Energy` | PLUGS_CONNECTED |
| Meter to Cash | `<id>` | `Ridgeline Energy/Meter to Cash` | COINS |
| Metering | `<id>` | `Ridgeline Energy/Meter to Cash/Metering` | SPEEDOMETER |
| Billing | `<id>` | `Ridgeline Energy/Meter to Cash/Billing` | RECEIPT |
| Payments & Collections | `<id>` | `Ridgeline Energy/Meter to Cash/Payments & Collections` | PIGGY_BANK |
| Rates & Tariffs | `<id>` | `Ridgeline Energy/Meter to Cash/Rates & Tariffs` | SCALES |

Notes:
* Tag keys are display-name paths; spaces and `&` work
* Subtitles are one short sentence; descriptions carry the detail

## Description pattern

* **Process node** — subtitle: "Ridgeline Energy's revenue cycle: metering energy use
  through billing to cash collection. Silver 3NF + gold star." Description: scope,
  silver vs. gold schemas (prefer gold for analytics), source systems, entity and row
  scale, quality grade, P0/P1 gaps, layer certification policy
* **Subdomain nodes** — subtitle names the entities in plain words. Description:
  business activity and source tables, `Silver:` tables with row counts, `Gold:` tables,
  `Known gaps:` with percentages and gap ids

## Tables and tags

Catalog `ridgeline_energy_vibe_model`; schemas `meter_to_cash_silver` (13 tables) and
`meter_to_cash_gold` (13 tables).

* All 26 tables carry the process tag `Ridgeline Energy/Meter to Cash` plus one subdomain
  tag (Metering has 4 silver tables; the other subdomains have 3 each)
* Gold tables carry the subdomain of the silver entity they come from; bridges follow
  their fact
* `dim_date` is a shared conformed dimension: process tag only
* Tag values are empty
* Tables were tagged one by one (not by schema), so validation and gap-registry tables
  stay off Discover

## Certification decision

* Gold: all 13 tables certified (validation passed)
* Silver: not certified, held until `silver-acceptance` completes. The process
  description says so

## Pages (19, all published; read back 2026-12-21)

Required, on Meter to Cash:

| Title | page_id | Sections |
| --- | --- | --- |
| Meter to Cash | `<id>` | Definition, How the data is organized, Quality and certification, Known limitations, Sources. Synonyms include `M2C` |
| Meter to Cash Data Architecture & ERD | `<id>` | Overview, Data architecture (ASCII), Gold star schema (ASCII + join-status table), Silver key relationships, How to query, Sources |

Subdomain overview Pages (optional type 4), one per subdomain: Metering, Billing,
Payments & Collections, Rates & Tariffs.

Concept Pages (13), on the owning subdomain:

| Subdomain | Concept Pages |
| --- | --- |
| Metering | Interval Usage; Validation, Estimation and Editing (VEE) Status; Meter Multiplier; Register Read |
| Billing | Bill Line Item Type; Net Line Amount; Net Metering Credit |
| Payments & Collections | Payment Application; Disconnect/Reconnect Order Type; Disconnect Protection Holds |
| Rates & Tariffs | Rate Schedule; Tariff Rider; Time-of-Use (TOU) Period |

The concept Pages predate the current template: they have Definition / Business use /
Where it lives (bullets) / Sources, without the column table, Caveats or Related concepts.

## Workspace assets and taxonomy tags (applied 2026-12-21)

* 9 workspace assets carry `Ridgeline Energy/Meter to Cash`: Model Guide, Silver and Gold
  Genie Agents, 3 validation dashboards, 3 tutorials (slashed key accepted)
* All 26 tables carry `source_system` (e.g. `oracle_ccb,sap_isu`, `itron_mdm`, `ratebook`,
  `generated` for `dim_date`), `entity_type` (silver: `reference`, `master`, `transaction`,
  `transaction_header`, `transaction_line`, `bridge`; gold: `dimension`, `fact`, `bridge`)
  and `domain_layer` (`silver` / `gold`). Gold tables inherit `source_system` from their
  silver source

## Gaps on the reference, still to close

* Concept Pages not yet rewritten to the current template
* No Page asset links recorded, so SOURCE / RELATED_ASSETS links can't be verified
* `governance_manifest.md` is stale (still says domains blocked); no
  `docs/governance/pages/` payload records or index yet

## API lessons from this build

* `GET /api/2.1/tag-policies/{tag_key}` with an unencoded slashed key returned
  `404 ENDPOINT_NOT_FOUND`. URL-encode the key (`/` → `%2F`, space → `%20`, `&` → `%26`)
* The workspace `entity-tag-assignments` schema says `/` is not allowed in `tag_key`. Test
  it on one asset before batching; fall back to **Add to domain** in Discover if rejected
