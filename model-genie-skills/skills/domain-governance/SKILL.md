---
name: domain-governance
description: Publish a completed vibe domain model to the Discover page as a first-pass governed domain — ask the user for the hierarchy shape, create the domain and subdomains (from the vibe model subdomains), tag and certify the built tables and workspace assets, and create concept Pages, all via the Discover/UC APIs with user approval. Re-runnable to assess live governance coverage and add what is missing (including certifying silver tables as they pass silver-acceptance). Load after domain-documentation completes; silver-acceptance may still be in progress.
---

# Domain Governance Skill

> **⚙️ Load `autonomous-validation` alongside this skill** for the execution-discipline
> contract (batching, HITL gates) when applying tags across many entities.

## Overview

This skill is the **"publish to the catalog"** step — the last mile that takes everything
the build loop produced (assess → build → validate → document → accept) and registers it as a
**governed domain** on the Databricks Discover page using Unity Catalog semantics.

The build loop creates rich artifacts — domain narrative, Model Guide, Genie space,
validation dashboard, tutorials, 17+ entity narratives — but none of it surfaces on the
Discover page until this skill runs. It bridges project artifacts to UC governance
primitives: **domains, subdomains, governed tags, certification, and Pages**.

**Key innovation:** The skill reads the vibe model `_metamodel` to drive structure:
- `_metamodel.domain` → domain name, description, industry references
- `_metamodel.product` → subdomain assignments per entity
- `_metamodel.attribute` → `business_glossary_term` per column → Page content
- `conventions.yml` + `build_manifest.md` → what was actually built vs. what the model defines
- `validation_summary.md` → which entities earned certification
- `acceptance_summary.md` / `_acceptance_decision` → which silver tables passed acceptance

**Two operating modes:**

| Mode | When | What it does |
| --- | --- | --- |
| **Initial Setup** | After `domain-documentation` completes | Ask the hierarchy shape, propose domain/subdomains/tags/certification/Pages from the metamodel + project artifacts, get one approval, then create everything via API and verify by reading it back |
| **Assessment** | Any time after initial setup | Read live Discover + UC state via API, gap-analyse against metamodel + project state, apply approved additions incrementally |

A worked reference implementation (Ridgeline Energy / Meter to Cash) is in
`examples/ridgeline-meter-to-cash.md` — use it as the model for tone, depth and structure.

---

## Reference Files

| File | Content |
| --- | --- |
| `metamodel-mapping.md` | How to read `_metamodel` tables and map domain/subdomain/entity/attribute to UC governance primitives. The metamodel-to-governance rosetta stone. |
| `tagging-and-certification.md` | SQL patterns for governed tags (domain, subdomain), `system.certification_status`, custom taxonomy tags, and the idempotent `enrich_uc_governance.sql` script. |
| `pages-generation.md` | Page strategy (overview, architecture/ERD, concept Pages), templates, and the API create/link/publish protocol. |
| `domain-walkthrough.md` | Conversation script: hierarchy question, proposal template, subtitle/description/icon templates, approval gates, and the API write sequence. |
| `examples/ridgeline-meter-to-cash.md` | The live reference implementation: real hierarchy, tag keys, descriptions, tagging pattern, certification decision and Page bodies. |
| `governance-assessment.md` | Audit protocol: query UC for existing tags/certification, gap analysis against metamodel, incremental recommendations, governance scorecard. |

---

## When to Load This Skill

Load when:
- User says "publish this to the Discover page" / "create a governed domain" / "tag the assets"
- User asks "set up a domain for this model" / "walk me through creating a domain"
- User says "what governance is missing?" / "assess the domain" / "what Pages should I add?"
- User asks to certify tables or apply governed tags to a completed model
- After `domain-documentation` completes and the user wants to make it discoverable
- User asks "what subdomains should this have?" / "how should I organize this on Discover?"

Do NOT load for:
- Building ETL — use `etl-development-framework`
- Validating data quality — use `domain-model-validation`
- Documenting the model — use `domain-documentation`
- Propagating a point fix — use `domain-sync`
- Creating metric views — that is a separate UC semantics concern (future skill)

---

## Prerequisites

### For Initial Setup (Mode A)
- A completed ETL project with documentation done (assess, build, validate and document passed).
  `silver-acceptance` may still be running: governance can publish first, certify gold, hold
  silver, and certify silver tables on Assessment re-runs as they are accepted
- `conventions.yml` — domain identity, catalogs, schemas, metamodel location
- `docs/.pipeline/handoffs/silver/build_manifest.md` — what was built
- `docs/.pipeline/handoffs/silver/validation_summary.md` — per-entity grades
- `docs/explanation/domain_narrative.md` — authored by `domain-documentation`
- If `silver-acceptance` has run: `docs/.pipeline/handoffs/silver/business_question_packet.md`
  (ranks concept Pages, supplies Open business questions) and `acceptance_summary.md`
  (decides silver certification per table: see the Certification Policy layer rule)
- `{silver_schema}._gap_registry` and `{gold_schema}._gap_registry` — the source for Page
  Caveats (see `pages-generation.md` Step 2)
- Access to `_metamodel` catalog (read-only) for domain/subdomain/attribute lookup
- **Discover page enabled** on the account and workspace
- **MANAGE DISCOVERY** (or domain admin) for the user — to create domains and Pages, and to
  list a domain's Pages
- Permission to **create governed tags** (tag policies), plus **ASSIGN** on those tags and
  **APPLY TAG** on the target tables and workspace objects
- The built-in `domains` and `discover-pages` skills (loaded in Phases 2 and 4)

### For Assessment (Mode B)
- An existing domain on the Discover page (or at minimum, governed tags applied)
- Same project artifacts as above (they may have evolved since initial setup)

---

## Governance Primitives — How Each Is Written

Every primitive this skill needs can be written from chat with the `databricksApi` tool.
Each write shows an Allow/Decline card — say what you will write, then call it.

**Delegate the mechanics.** This skill decides *what* to create from the vibe model and
project artifacts. The built-in skills own *how*; load them and follow their rules
(describe each endpoint before first use, query params vs. body, listing, errors):
- `skills/domains/SKILL.md` — domains, subdomains, governed tags, asset tagging, depth limit
- `skills/discover-pages/SKILL.md` — Pages, synonyms, publish state, asset links

| Primitive | Mechanism | Source in this project |
| --- | --- | --- |
| Governed tag (one per domain node) | `GET` then `POST /api/2.1/tag-policies` | Hierarchy choice + `_metamodel.domain` / `_metamodel.product.subdomain` |
| Domain / subdomain | `POST /api/2.0/domains` (`tag_key`, `display_name`, `subtitle`, `description`, `icon`, `parent_domain_id`) | Metamodel + `domain_narrative.md` + `build_manifest.md` + `validation_summary.md` |
| Update domain text / icon | `PATCH /api/2.0/domains/{id}` with `update_mask` | Assessment re-runs |
| Tag UC tables | `POST /api/2.1/unity-catalog/entity-tag-assignments` (SQL `SET TAG` is the idempotent fallback) | `build_manifest.md` entities |
| Tag workspace assets (notebooks, dashboards, Genie spaces, apps) | `POST /api/2.0/entity-tag-assignments` | Model Guide, Genie Agents, validation dashboard, tutorials |
| Certification | `system.certification_status = certified` (UC tag API or SQL `SET TAG`) | `validation_summary.md` + layer policy |
| Custom taxonomy tags | `ALTER TABLE ... SET TAGS` | `build_manifest.md` |
| Pages | `POST /api/2.0/knowledge/pages` (DRAFT), `PATCH` `state` to publish | `pages-generation.md` |
| Page links | `POST /api/2.0/knowledge/pages/{id}/asset-link-categories/{SOURCE or RELATED_ASSETS}/asset-links` | Tables, Genie Agents, Model Guide, dashboard |
| Table/column COMMENTs | Already handled by `domain-documentation` Phase 3 | Audit only |

**Still UI-only:** arranging sections on the domain page ("Edit Sections").

**Owners.** Ask for owners in the Phase 1 proposal instead of defaulting to the person
running the skill. Propose a data steward **group** per domain node (business owner) and
the data team group (technical owner); the person running the skill is a demo-only
fallback. Domains take `business_owner_ids` / `technical_owner_ids`; a Page takes exactly
one `owner_ids` principal (use the owning subdomain's steward group). All are decimal
principal ids, not emails or group names: resolve them with the SCIM API
(`/api/2.0/preview/scim/v2/Groups?filter=displayName eq "..."`) and show name + id in the
proposal. If the user gives no owners, leave them unset and list "owners not assigned" as
a P2 gap.

**API facts learned on Ridgeline Energy:**
- A domain's `tag_key` is the human-readable path, spaces and `&` allowed, and the tag
  value is empty: `Ridgeline Energy/Meter to Cash/Payments & Collections`. Use
  `display_name` for the leaf label. URL-encode the key in tag-policy paths.
- Page links cannot be listed. Record every link id from the create response in
  `governance_manifest.md`, or you cannot audit or remove it later.
- Listing Pages filtered by `domain = "domains/<id>"` includes subdomain Pages and needs
  domain admin. A response can be empty yet carry a `next_page_token` — follow tokens until
  none is returned before concluding a Page is absent.
- The workspace tag-assignment schema says `/` is not allowed in `tag_key`, but slashed
  keys are accepted in practice (Ridgeline, 2026-12-21: notebooks, dashboards and Genie
  spaces all returned 200). Test one asset first; if it is rejected, quote the error, tag
  what works, and list the remaining assets for the user to add with **Add to domain** in
  Discover. Do not route around it.
- The Page list returns few Pages per response (1-6 seen with `page_size=100`). Use
  `databricksApi` with a `jq` filter so it pages automatically, and only conclude a list is
  complete when no `next_page_token` comes back.
- SQL tags: use `ALTER TABLE ... SET TAGS ('k' = 'v')` for any tag with a value (it works
  on pipeline MVs). `SET TAG ON TABLE t k = 'v'` fails with `INVALID_SET_SYNTAX`. See
  `tagging-and-certification.md`.
- Approval cost: every write is one approval card, and Page links cannot be batched. Before
  asking for approval, state the number of calls per batch (e.g. "15 Pages x 4 links = 60
  cards") and propose a smaller default (3-5 links per Page, overview and ERD first).
- Link `asset_scope_id`: metastore UUID for UC tables, decimal workspace id for workspace
  assets. Genie Agent ids are 32 hex characters without hyphens.

---

## Mode A: Initial Setup (5 Phases: Propose → Approve → Write → Verify)

Conversational: the skill proposes everything from project artifacts, the user approves
once per batch, then the skill writes via API and verifies by reading it back. See
`domain-walkthrough.md` for the conversation script and templates.

### Phase 1 · Gather Context, Choose the Hierarchy, Propose

1. Read `conventions.yml`, `_metamodel.domain`, `_metamodel.product`, `_metamodel.attribute`,
   `build_manifest.md`, `validation_summary.md`, `domain_narrative.md`, the gap registry and,
   if silver acceptance has started, `acceptance_summary.md`, `business_question_packet.md`
   and `_acceptance_decision`.
2. Read live Discover state: list domains (follow the `domains` skill's listing rules) and
   compare case-insensitively against the organization name, the process name and each
   subdomain name. Reuse anything that exists; never create a duplicate.
3. **Ask the user how to shape the hierarchy** with `askUserQuestions` (one question),
   unless an existing domain already settles it:

   | Option | Shape | When |
   | --- | --- | --- |
   | Two tiers (default) | `{Process}` → `{Process}/{Subdomain}` | Most customers: one organization, one Discover domain per business process (e.g. Meter to Cash) |
   | Three tiers | `{Org}` → `{Org}/{Process}` → `{Org}/{Process}/{Subdomain}` | Subsidiaries or business units modeled separately, or demo environments grouping several processes under one company |
   | Attach to existing | Existing domain → `{Process}` → subdomains | A business-area or org domain already exists on Discover |

   Check the 5-level depth limit for the chosen shape.
4. Cross-reference metamodel subdomains with built entities (see Subdomain Filtering).

**Output — one proposal for the user to approve:**
- The hierarchy, with each node's display name, tag key, subtitle, description and icon
- Active subdomains with their silver and gold tables; inactive subdomains listed as
  "created when built"
- Shared or conformed tables (e.g. `dim_date`) tagged at the process level only
- Certification list per layer (see Certification Policy)
- Workspace assets to tag: Model Guide, Genie Agents, validation dashboard, silver acceptance
  dashboard (if built), tutorials
- Page plan: title, target domain node, one-line description and synonyms per Page
  (see `pages-generation.md`), including whether to create the optional subdomain
  overview Pages, and the total number of write calls (Pages + links)

**Gate:** the user approves or adjusts. Names come from the approved proposal, never
invented silently.

### Phase 2 · Create Domains & Subdomains (API)

Load `skills/domains/SKILL.md`, then work top-down:
1. For each node, `GET /api/2.1/tag-policies/{tag_key}`; create the governed tag if missing
   and report whether it already existed.
2. `POST /api/2.0/domains` with `tag_key`, `display_name`, `subtitle`, `description`,
   `icon`, and `parent_domain_id` for children. Capture each `domain_id`.
3. `GET` each new domain and confirm its `parent_domain_id` and `tag_key`.

**Gate (auto-check):** every approved node exists with the right parent and tag key.

### Phase 3 · Tag & Certify Assets

1. **Tables** — tag every built silver and gold table with the process tag and its
   subdomain tag(s). Exclude `_validation_*`, `_gap_registry` and other utility tables.
   Shared dimensions get the process tag only.
2. **Workspace assets** — tag the Model Guide, Genie Agents, validation dashboard, the silver
   acceptance dashboard (if `silver-acceptance` built one) and
   tutorials with the process tag (see the slashed-key note above).
3. **Certification** — apply the layer-aware Certification Policy.
4. **Custom taxonomy tags** — `source_system`, `entity_type`, `domain_layer` per table.
5. **Write `enrich_uc_governance.sql`** — the idempotent SQL equivalent of steps 1, 3 and 4
   at `docs/.pipeline/handoffs/enrich_uc_governance.sql`, for re-running on deploy.

**Gate (auto-check):** tag counts per tag per schema in `information_schema.table_tags`
match the plan, and `searchAssets` with `tags: [process_tag]` returns the workspace assets.

### Phase 4 · Create Pages (API)

Load `skills/discover-pages/SKILL.md`, then follow `pages-generation.md`:
1. List existing Pages under the process domain (follow every `next_page_token`); offer to
   update a matching title instead of creating a second Page.
2. Create each planned Page as DRAFT on its domain node: the process overview and
   architecture/ERD Pages on the process domain, each concept Page on the subdomain that
   owns the concept.
3. Add `SOURCE` and `RELATED_ASSETS` links right after each create; record the link ids.
4. Save each Page's payload to `docs/governance/pages/page_{slug}.md` as the record of what
   was written.
5. Publish (`PATCH` `state = PUBLISHED`) after the user reviews the drafts, or straight away
   if they asked to publish in Phase 1.

**Gate:** `GET` each page id: it exists in the expected domain and state.

### Phase 5 · Governance Manifest & Scorecard

**What it does:** Produce the handoff document and verify everything.

1. **Read back live state** (a different method from the writes):
   - Domains and subdomains via `GET /api/2.0/domains` (with `parent_domain_id`)
   - Pages via `GET /api/2.0/knowledge/pages` filtered to the process domain
   - Table tags and certification via `information_schema.table_tags`
   - Tagged workspace assets via `searchAssets` / `tableSearch` with `tags`
   - COMMENTs on tables and business columns

2. **Write `docs/.pipeline/handoffs/governance_manifest.md`:** domain ids and tag keys,
   table and asset assignments, certification by layer, page ids, link ids, and the
   scorecard (see `governance-assessment.md`).

3. **Present the scorecard** and a Markdown link to each Page
   (`[<title>](/discover/pages/<page_id>)`):

   | Category | Applied | Pending |
   | --- | --- | --- |
   | Domains / subdomains | 1 + 4 | 0 |
   | Table domain + subdomain tags | 26/26 | 0 |
   | Workspace assets tagged | 4/5 | 1 rejected (slashed key) — add in Discover |
   | Certification | Gold 13/13 | Silver held for acceptance |
   | Pages | 6 (2 published, 4 draft) | 4 awaiting review |

---

## Mode B: Assessment (Re-runnable Governance Audit)

Designed to be run **any time** after initial setup — or even without it — to assess
governance coverage and recommend additions.

### Phase 1 · Audit Current State

1. **Query UC for existing governance:**
   - `information_schema.table_tags` — what tags exist on schema/tables
   - `system.certification_status` tags — what's certified/deprecated
   - COMMENTs on tables and columns (from `information_schema.tables` / `.columns`)

2. **Read the Discover state via API** (no user confirmation needed):
   - Domains and subdomains (`GET /api/2.0/domains`, `parent_domain_id`), draft state,
     subtitles, descriptions, icons
   - Pages and their states (`GET /api/2.0/knowledge/pages`, then `GET` each for its body)
   - Workspace assets carrying the domain tags (`searchAssets` with `tags`)
   - Page links cannot be listed: compare against link ids in `governance_manifest.md`,
     and ask the user only about links created outside this skill

3. **Read the current metamodel** — it may have evolved since the last run:
   - New subdomains added?
   - New entities defined but not yet built?
   - New business glossary terms?

4. **Reconcile the last manifest with live state.** `governance_manifest.md` can be stale
   (on Ridgeline it still said "domains BLOCKED" after all 6 domains and 19 Pages had been
   created, and listed asset ids that no longer existed). Treat its Pending list as
   candidates: check each against live state, carry forward what is still open, and
   re-resolve workspace asset ids from a fresh project folder listing.

### Phase 2 · Gap Analysis

Compare current state against the full metamodel + project artifacts:

| Check | Source of Truth | Gap If |
| --- | --- | --- |
| Domain tags | `build_manifest.md` entities | Any built table missing the domain tag |
| Subdomain tags | `_metamodel.product.subdomain` | Built entity missing its subdomain tag |
| Certification | `validation_summary.md` grades + silver acceptance status (layer policy) | Eligible entity not certified (gold: Grade A/B; silver: Grade A/B, accepted **and** signed off unless the manifest records "acceptance only"); Grade C or below certified. A Grade A/B silver table held for acceptance is reported as held, not as a gap |
| New entities | `_metamodel.product` vs `build_manifest.md` | Metamodel entity not yet built (recommendation, not gap) |
| New subdomains | `_metamodel.product.subdomain` | Subdomain with built entities but no governed tag |
| Pages | `_metamodel.attribute.business_glossary_term` | Business terms without a corresponding Page |
| Workspace assets | Project folder scan | New dashboards/notebooks/Genie spaces not added to domain |
| Stale certification | Validation re-run results + `_acceptance_decision` | Grade dropped below B, or a certified silver table's acceptance status is now `OPEN` |
| Page template conformance | `pages-generation.md` templates | A live Page is missing required sections (e.g. concept Page without the "where it lives" table, Caveats or Related concepts) |
| Page column drift | `information_schema.columns` (silver + gold schemas, excluding `__materialization_*`) | A Page names a column that doesn't exist, or omits the gold column for a concept that has one |
| Manifest pending items | Last `governance_manifest.md` | A pending item is still open in live state |

### Phase 3 · Recommendations & Incremental Apply

1. **Present recommendations** — prioritized by impact:
   - P0: Missing domain/subdomain tags (breaks Discover browsing)
   - P1: Uncertified eligible entities (gold Grade A/B; silver Grade A/B, accepted and signed off), and certified entities that lost eligibility (hides or misstates the quality signal)
   - P2: Missing Pages (weakens Genie One grounding)
   - P3: New metamodel entities to build next (cross-reference with `NEXT_STEPS.md`)

2. **Apply what's automatable** — with user confirmation:
   - New tags for newly built entities
   - Updated certification for re-validated entities
   - Revoke certification for entities that dropped below threshold

3. **Create or update Pages via API** — for new concepts, for Pages whose facts
   (row counts, grades, gaps, column names) have drifted, and for Pages built to an older
   template. Show current vs. new before each update. A body `PATCH` replaces the whole
   body of a published Page, so rewrites need their **own** approval after the user has
   seen the diff; approving the batch in the proposal is not enough. Offer to apply 1-2
   first as a sample.

4. **Refresh domain descriptions** — `PATCH` subtitle/description when tables, grades or
   known gaps changed.

5. **Update the governance manifest** — append the assessment results

---

## Metamodel-to-Governance Mapping (Quick Reference)

The `_metamodel` lives at `{conventions.yml → vibe_model.catalog}.{vibe_model.metamodel_schema}`.

| Metamodel Table | Column(s) | UC Governance Primitive |
| --- | --- | --- |
| `domain` | `domain`, `description` | Discover domain name + description |
| `domain` | `division` | Organizational grouping (tag or domain hierarchy) |
| `domain` | `reference` | Industry standards → Page content |
| `product` | `subdomain` | Discover subdomain (`{domain}/{subdomain}` tag) |
| `product` | `table_name`, `type` | Table tagging + `entity_type` tag; concept Page candidates |
| `product` | `description` | Subdomain descriptions and concept Page bodies |
| `attribute` | `business_glossary_term` | Concept Pages, grouped by concept (for Genie One grounding) |
| `attribute` | `description` | Attribute-level Page detail |
| `attribute` | `foreign_key_to` | Known limitations / deferred keys in the overview Page |

---

## Subdomain Filtering — Built vs. Unbuilt

The metamodel may define more subdomains and entities than what was actually built.
The skill MUST cross-reference `_metamodel.product` against `build_manifest.md` to
determine which subdomains have real, deployed tables.

**Rules:**
1. A subdomain is **active** if it contains ≥ 1 entity that appears in `build_manifest.md`
2. An **active** subdomain gets a Discover subdomain (governed tag + domain object), its
   silver and gold tables tagged, and a description listing them
3. An **inactive** subdomain (all entities unbuilt) is mentioned as "available when built"
   in the governance manifest but does NOT get a governed tag yet
4. Entities that appear in `build_manifest.md` but have NULL/empty subdomain in the
   metamodel, and shared conformed dimensions (e.g. `dim_date`), are tagged at the process
   domain only (no subdomain tag)
5. An entity may appear in MULTIPLE subdomains in the metamodel (many-to-many). Apply
   ALL relevant subdomain tags to that entity.
6. Gold tables inherit the subdomain of the silver entity they are sourced from (e.g.
   `fact_bill` → Billing). Bridges follow the fact they serve.

---

## Certification Policy

Certification is a quality signal — only validated, trustworthy tables get it.

| Validation Grade | Certification Action |
| --- | --- |
| Grade A (95%+) | Certify — `system.certification_status = certified` |
| Grade B (85–94%) | Certify with caveat — add the caveat to the subdomain description |
| Grade C (70–84%) | Do NOT certify — document gaps in the subdomain description and overview Page |
| Grade D/F (<70%) | Do NOT certify — flag in governance manifest as needs-work |
| Not yet validated | Do NOT certify — cannot certify what hasn't been validated |

**Layer policy (hybrid silver + gold models):** certify per layer, not just per grade.
- **Gold:** certify Grade A/B tables once `domain-model-validation` has passed.
- **Silver:** certify **per table**, and only when both hold: Grade A/B, and the table's
  `Status` in `acceptance_summary.md` is `ACCEPTED`, `ACCEPTED (no findings)` or
  `ACCEPTED_WITH_DEFERRALS` (contract: `silver-acceptance/decision-schema-and-handoffs.md` §3).
  `OPEN (n of m)`, `NOT_RUN`, or no summary at all → hold, even at Grade A.
  `ACCEPTED_WITH_DEFERRALS` → certify, and carry every deferred item into the owning
  subdomain description and the Caveats of the Pages that name the table.
  **Business sign-off (default on):** the table's latest `{silver_schema}._acceptance_signoff`
  row must also give sign-off status `SIGNED_OFF` (rules in
  `silver-acceptance/decision-schema-and-handoffs.md` §9: not revoked, and nothing reopened,
  added or failed since). `NOT_SIGNED` → hold and report "accepted, awaiting business
  sign-off"; `STALE` / `REVOKED` → hold (or revoke, if certified).
  Re-read `_acceptance_decision`, `_acceptance_control_total` and `_acceptance_signoff` live
  rather than trusting a stale summary when they disagree; the tables win. Say what is held in
  the process domain description ("Gold tables are certified; silver tables are certified once
  the business signs them off: {a} of {n} so far"), and name the business owner and sign-off
  date in each certified silver table's subdomain description.
- Ask the user to confirm the layer policy in the Phase 1 proposal, including the sign-off
  requirement. Offer **acceptance only** (no sign-off needed) for demos and sandboxes, and
  record the choice in `governance_manifest.md`; never relax it silently.

On **assessment re-run**, if an entity's grade or silver acceptance status has changed:
- Upgraded to A/B (and, for silver, accepted) → apply certification
- Silver table newly accepted and signed off → apply certification
- Downgraded below B, or a certified silver table's acceptance reopened or its sign-off is now
  `STALE` / `REVOKED` → **revoke**
  certification (`UNSET TAG ... system.certification_status`), with user confirmation, and
  flag in manifest

---

## Integration with domain-sync

This skill does NOT replace `domain-sync` — it complements it:

- **domain-governance** handles the **initial publish** and **periodic assessment** of
  UC governance primitives (tags, certification, Pages, domain structure)
- **domain-sync** handles **point-fix propagation** to derived artifacts (narratives,
  Model Guide, Genie space) when a specific change is made

When `domain-sync` detects a change that affects governance (e.g., a new entity was added
and built), it should recommend re-running `domain-governance` in assessment mode to pick
up the new entity for tagging, certification, and Page generation.

The `governance_manifest.md` carries a `synced-against` stamp like all other derived docs,
so `domain-sync`'s staleness linter can detect when governance is out of date.

---

## Relationship to Other Skills

### Reads from:
- **`_metamodel`** (vibe model catalog) — domain, product, attribute tables for structure
- **`domain-model-assessment`** — `conventions.yml` for metamodel location and project config
- **`etl-development-framework`** — `build_manifest.md` for what was actually built
- **`domain-model-validation`** — `validation_summary.md` for per-entity grades
- **`domain-documentation`** — `domain_narrative.md`, Model Guide, Genie space, tutorials
- **`silver-acceptance`** — `acceptance_summary.md` (silver certification),
  `business_question_packet.md` (concept ranking), `_acceptance_decision` (Open business
  questions and deferred-item Caveats)

### Produces (owns):
- `docs/.pipeline/handoffs/enrich_uc_governance.sql` — idempotent tag/certification script
- `docs/.pipeline/handoffs/governance_manifest.md` — governance state + scorecard
- `docs/governance/pages/` — the payload of record for each Page written via API
- Live Discover domains, subdomains and Pages (with page and link ids in the manifest)
- Applied UC and workspace tags and certification (live in the catalog)

### Triggers re-run of:
- Nothing — this skill is a leaf in the dependency graph (no downstream consumers)

### Triggered by:
- Completion of `domain-documentation` (initial setup)
- Silver acceptance progress: a Finalize or Resolve run that changes any table's acceptance
  status (assessment, to certify or revoke silver)
- `domain-sync` recommendation after entity additions/grade changes (assessment)
- User request at any time

---

## Critical Rules (Always Apply)

1. **Metamodel is the source of truth for structure** — domain name, subdomain assignments,
   and business glossary terms come from `_metamodel`, not from manual invention. The skill
   proposes from the metamodel; the user confirms or adjusts.

2. **Only tag what's built** — never apply a subdomain tag for an entity that doesn't exist
   in `build_manifest.md`. The metamodel is aspirational; the build manifest is real.

3. **Certification reflects validation, not aspiration** — only Grade A/B entities get
   certified. If validation hasn't run, no certification. Period. Silver tables also need an
   accepted status from `silver-acceptance` (Certification Policy, layer rule).

4. **Write via API, with approval** — domains, subdomains, governed tags, asset tags, Pages
   and links are all written through `databricksApi`, following the `domains` and
   `discover-pages` skills. Show one plan table per batch and get approval before writing.
   Never claim a write succeeded without reading it back.

5. **Idempotent SQL** — the `enrich_uc_governance.sql` script must be safe to re-run.
   Both `SET TAG` and `ALTER ... SET TAGS` are upserts; quote domain tag keys as string
   literals (`ALTER ... SET TAGS ('<key>' = '')`). Check before revoking certification.

6. **Assessment is non-destructive** — Mode B never removes tags or certification without
   explicit user confirmation. It reports gaps and recommends; the user decides.

7. **Pages are generated, not fabricated** — every Page's content traces to a specific
   metamodel entry or project artifact. No invented business definitions.

8. **Governance manifest carries `synced-against`** — stamp format matches `domain-sync`'s
   `staleness-linter.md` convention: `<!-- synced-against: progress.md @ {date} -->`

9. **Tag key naming** — each child's tag key is the parent's `tag_key` + `/` + the child's
   display name, e.g. `Meter to Cash/Billing` (two tiers) or
   `Ridgeline Energy/Meter to Cash/Billing` (three tiers). Display names may contain spaces
   and `&` but not `/`. Up to five levels in total.

10. **Cross-domain FKs** — when `_metamodel.attribute.foreign_key_to` references another
    domain (e.g. `customer.account.account_id`), document the deferred key and which
    domain will resolve it in the overview Page's Known limitations and the owning
    subdomain's description. Do not create a separate Page per relationship.

11. **Tag tables individually** — tag each built table rather than the schema, so utility
    tables (`_validation_*`, `_gap_registry`) stay out of the domain and each table can
    carry its own subdomain tag. Tag the schema only if the user asks for it.

12. **Ask the hierarchy, don't assume it** — two tiers is the default for a single
    organization; three tiers only for separately modeled subsidiaries or a demo. Reuse
    any existing domain node rather than duplicating it.

13. **Pages start as drafts** — publish only after review or an explicit request. Rewriting
    an already-published Page needs its own approval after the user sees current vs. new.

14. **Autonomous runs** — in a job or scheduled run, writes are rejected. Do not retry or
    route around them; return the drafted payloads (domains, tags, Pages, links) in the
    manifest so someone can apply them.
