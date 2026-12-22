# Pages Generation

How to plan, write, link and publish Discover Pages from the vibe model `_metamodel`
and project artifacts. Pages are governed, authoritative definitions of business concepts
that Genie One prioritizes when answering questions. API mechanics (endpoints, body
shape, errors) are owned by the built-in `discover-pages` skill — load it first.

## What Are Discover Pages?

A Page is a governed business concept definition authored within a domain on the
Discover page. Pages are part of Unity Catalog semantics — the human-modeled layer
of the Genie Ontology. When Genie One answers a question about a concept defined
in a Page, it prioritizes the Page's definition over inferred context.

Pages are created via `POST /api/2.0/knowledge/pages` (body: `domain` =
`domains/<domain_id>`, `display_name`, `body`, `description`, `synonyms`; omit `state` for
DRAFT; set `owner_ids` to the owning subdomain's steward group id from the approved
proposal, or omit it so the caller owns it when no owner was given). Published titles must be unique within
a domain. Each Page payload is also saved to `docs/governance/pages/page_{slug}.md` as the
record.

**Design principle: fewer, denser Pages.** Table and column COMMENTs, the Model Guide
and the Genie Agents already describe each table. Pages exist for what those can't
carry: the process as a whole, how the data fits together, and business concepts that
span tables. Do not create one Page per entity.

**Every fact needs a source.** Each number, percentage, row count, gap or rule in a Page
body must trace to a named artifact (`build_manifest.md`, `validation_summary.md`,
`_gap_registry`, `acceptance_summary.md`, `business_question_packet.md`,
`domain_narrative.md`) or to a live query run in this session, and that artifact must be
listed under `## Sources`. If a claim can't be traced, drop it or mark it
"(to confirm)". Never carry a figure forward from an older Page body without re-checking
it. On Ridgeline this rule removed two claims from a rewrite proposal (a meter-read id
mismatch and a 20-plus-1 schedule count) that no artifact supported.

## Page Types

Four Page types. The first two are required; concept Pages are the first-pass set of
business terms; subdomain overview Pages are optional. Templates follow the two live Ridgeline Pages (see
`examples/ridgeline-meter-to-cash.md`). The title is `display_name`, so the body starts at
`##` (no `#` heading).

### 1. Process Overview Page (required, on the process domain)

**Title:** `{Process Name}` (e.g. "Meter to Cash")
**Description:** one sentence, ≤ 160 chars. **Synonyms:** abbreviations and alternate
spellings (e.g. `M2C`, `Meter-to-Cash`, `Revenue cycle`).
**Sources:** `_metamodel.domain.description`, `domain_narrative.md`, `build_manifest.md`,
`validation_summary.md`, gap registry, cross-domain `foreign_key_to`.

```markdown
## Definition
{What the process is, end to end, in 1-2 sentences}

## How the data is organized
* **Silver (3NF)** `{catalog}.{silver_schema}`: {n} entities, the operational single source of truth...
* **Gold (star)** `{catalog}.{gold_schema}`: {n} entities ({dims}, {facts}, {bridges}). **Prefer gold for analytical queries.**
* Subdomains: **{A}**, **{B}**, ... `{shared_dim}` is a shared conformed dimension.
* Sources: {systems}. {Migration / cutover rule, e.g. ZMIG_KEYMAP exclusion}

## Quality and certification
{Overall grade, distribution, layer certification policy}

## Known limitations
* P0: {gap} ...
* P1: {gap} ...
* Deferred entities: ... Cross-domain keys deferred to: ...

## Sources
* Metamodel: `{catalog}._metamodel.attribute` ({business}, v{n}, {domain})
* Domain narrative: `docs/explanation/domain_narrative.md`
```

**File:** `docs/governance/pages/page_process_overview.md`

### 2. Data Architecture & ERD Page (required, on the process domain)

**Title:** `{Process Name} Data Architecture & ERD`
**Synonyms:** `ERD`, `Entity relationship diagram`, `Data model diagram`, `Star schema`,
`{Process} architecture`.
**Sources:** `domain_narrative.md` join map, `build_manifest.md` FK resolution, live gold
key columns from `information_schema.columns` (scoped to the gold schema).

Sections:
1. `## Overview` — one paragraph; state that UC has no declared FKs on pipeline-built MVs
   and where the relationships came from
2. `## Data architecture` — ASCII diagram in a code block: bronze sources → silver
   entities grouped by subdomain → gold star
3. `## Gold star schema` — ASCII star diagram with a legend for resolved / partial / GAP
   (unknown member `-1`), then a fact-by-dimension table of join status with percentages
4. `## Silver key relationships` — cardinality lines (`meter 1---* meter_read`) with gap
   notes
5. `## How to query` — gold for analytics, silver for lineage; point to the Genie Agents
   and Model Guide (and link them)
6. `## Sources`

Use ASCII art in fenced code blocks; Mermaid is not guaranteed to render on Pages.

**File:** `docs/governance/pages/page_architecture_erd.md`

### 3. Concept Pages (first pass, on the owning subdomain)

**Source:** grouped `_metamodel.attribute.business_glossary_term` values, plus the
narrative, build manifest and gap registry for how the concept is actually computed and
where it breaks.

**Purpose:** define the business vocabulary so Genie One grounds answers in the
organization's terms — the highest-value Pages for AI grounding.

**Selecting the first pass (aim for 2-4 per active subdomain, ~8-15 total):**
0. Filter out noise first. The glossary is large (483 distinct terms on Ridgeline) and the
   most frequent terms are audit and key columns. Drop terms that are audit timestamps
   (`Record Created/Updated Timestamp`), structural (`Sub-Domain`), keys (`... ID`,
   `... Id (Foreign Key)`, `Primary Key for ...`, `Source System ... Business Key`) or
   belong only to unbuilt entities (check `product` against `build_manifest.md`). Rank
   what remains.
1. Group glossary terms into concept clusters (e.g. "Tariff Rider" + "Rider Rate" +
   "Rider Applicability" → one Page "Tariff Rider").
2. Rank clusters by (a) presence in `docs/.pipeline/handoffs/silver/business_question_packet.md`
   (questions the business owners must answer, written in business language; the
   strongest signal), (b) presence in Genie sample questions or the narrative, (c) number
   of built columns carrying the terms, (d) whether a known gap or business rule changes
   how the concept must be queried.
3. Prefer concepts a business user would ask about (Interval Usage, Bill Line Item /
   Charge Category, Payment Application, Disconnect/Reconnect Cycle Time, Rate Schedule)
   over technical ones (surrogate keys, audit columns).
4. Put each Page on the subdomain that owns the concept; concepts spanning subdomains go
   on the process domain.

**Template:**

```markdown
## Definition
{1-3 sentences, from the metamodel attribute descriptions and narrative}

## Business use
{How the business uses it; only what the sources say}

## How it is calculated / where it lives
| Table | Column | Notes |
| --- | --- | --- |
| `{gold table}` | `{column}` | {unit, derivation, grain} |
| `{silver table}` | `{column}` | {source system mapping} |

## How to query
{One to three rules a user or Genie One must follow to get a correct answer, e.g. "For a
bill total, sum `fact_bill_line_item.Net_Amount` by `Bill_Key`; `fact_bill.Total_Amount_Due`
is empty." Use gold unless the concept only exists in silver}

## Caveats
{Known gaps, null rates, unresolved keys that affect this concept, with gap ids, and
deferred silver acceptance findings cited as `entity Fk`, all from the gap and acceptance
mapping in Step 2}

## Open business questions
{Only while silver acceptance is open: the undecided questions that could change this
concept's definition, cited by `entity Fk` (the stable `_acceptance_decision` key), never by
the packet's `Qn` (the packet is renumbered on every Finalize and Resolve run), e.g.
"`interval_usage` F3: which day the 23:45-00:00 interval belongs to". Remove each one once
its finding is decided, and the section once none remain}

## Related concepts
{Other concept Pages in this domain, by title. Each one must also be added as a
`RELATED_ASSETS` link (`ASSET_TYPE_ACCOUNT_PAGE`) so it is clickable}

## Sources
{Every artifact a fact above came from}
```

Description ≤ 160 chars.

**Synonyms** (up to 50), gathered in this order:
1. The cluster's `business_glossary_term` values
2. Metamodel attribute names and column names, humanized (`vee_status` → `VEE Status`)
3. Source-system table and field names from `build_manifest.md` source mapping (e.g.
   `ci_reg_read`, `eabl`, `interval_read`); users from those teams search with them
4. Abbreviations and spellings (`TOU`, `Time of use`)

Don't add a synonym that is the title of another Page in the domain.

**File:** `docs/governance/pages/page_concept_{slug}.md`

### 4. Subdomain Overview Pages (optional, one per active subdomain)

Allowed, and present on Ridgeline. Ask in the Phase 1 proposal whether to create them.
The subdomain's Discover description is a paragraph; the overview Page is the structured
version Genie One can ground on.

**Title:** the subdomain display name (e.g. "Billing"). **Synonyms:** alternate business
names (e.g. `AMI data`, `Meter data`).

```markdown
## Definition
{What the subdomain covers, one or two sentences}

## Entities
| Layer | Table | Grain |
| --- | --- | --- |
| Gold | `{gold table}` | {one row per ...; row count from build_manifest.md} |
| Silver | `{silver tables}` | Normalized source-of-truth equivalents |

## Business rules
{Conversions, migration/cutover rules, from build_manifest.md}

## Known limitations
{Gaps with percentages and gap ids}

## Planned, not built
{Entities `_metamodel.product` assigns to this subdomain that are not in
build_manifest.md. One line each, with what questions can't be answered until they exist.
Omit the section if every entity is built}

Ridgeline example (from `_metamodel.product`): Payments & Collections plans
`payment_arrangement` and `collection_case`; Billing (`billing_revenue`) plans `deposit`,
`payment_arrangement` and `collection_case`. An entity can sit in several subdomains; list
it on each. An unbuilt entity with an empty `subdomain` (Ridgeline: `autopay_enrollment`)
goes in the process overview Page's Known limitations instead.

## Sources
```

The subdomain's Discover description carries the same "Planned, not built" list in one
sentence, so a browsing user sees the scope before opening the Page.

Keep it in step with the subdomain description: same tables, counts and gaps. Do not
repeat concept definitions; link the concept Pages instead.

**File:** `docs/governance/pages/page_subdomain_{slug}.md`

### Not generated

- **Entity Pages** — table COMMENTs, the Model Guide column dictionary and Genie Agents
  cover per-table semantics. Generate one only if the user asks.
- **Cross-domain relationship Pages** — deferred keys go in the overview Page's Known
  limitations.

## Linking Pages

Right after creating each Page, add links with
`POST /api/2.0/knowledge/pages/{page_id}/asset-link-categories/{category}/asset-links`
(body: `asset_type`, `asset_scope_id`, `asset_id`). Record every returned link id in
`governance_manifest.md` — links cannot be listed later.

| Page | `SOURCE` | `RELATED_ASSETS` |
| --- | --- | --- |
| Process overview | Metamodel `attribute` table (`ASSET_TYPE_UC_TABLE`) | Model Guide (notebook), Genie Agents, validation dashboard, architecture Page (`ASSET_TYPE_ACCOUNT_PAGE`) |
| Architecture & ERD | — | Gold fact and dim tables, Genie Agents, Model Guide, overview Page |
| Concept | — | The gold and silver tables in its "where it lives" table, and every Page under its Related concepts (`ASSET_TYPE_ACCOUNT_PAGE`) |

**Link budget.** Each link is one call and one approval card. Default to the overview and
ERD Pages in full, then 2-3 links per concept or subdomain Page (its main gold table, its
silver table, one related concept Page). State the total call count in the plan.

Scope ids: metastore UUID for UC tables; decimal workspace id for notebooks, dashboards and
Genie Agents (Genie Agent id is 32 hex chars, no hyphens); account UUID for Pages. If a
body says "linked below", the link must exist — create it or remove the phrase.

## Page Generation Protocol

### Step 1: Gather raw material

```sql
-- Domain description
SELECT DISTINCT description, reference
FROM {metamodel_catalog}._metamodel.domain
WHERE domain = '{domain_name}';

-- Entity descriptions + subdomain assignments
SELECT DISTINCT table_name, subdomain, type, description
FROM {metamodel_catalog}._metamodel.product
WHERE domain = '{domain_name}'
  AND table_name NOT LIKE '%.%';

-- Business glossary terms
SELECT product, attribute, column_name, type,
       business_glossary_term, description
FROM {metamodel_catalog}._metamodel.attribute
WHERE domain = '{domain_name}'
  AND business_glossary_term IS NOT NULL
  AND TRIM(business_glossary_term) != ''
  AND product NOT LIKE '%.%'
ORDER BY business_glossary_term, product;

-- Cross-domain FK references
SELECT product, attribute, foreign_key_to
FROM {metamodel_catalog}._metamodel.attribute
WHERE domain = '{domain_name}'
  AND foreign_key_to IS NOT NULL
  AND SPLIT(foreign_key_to, '\\.')[0] != '{domain_name}'
  AND product NOT LIKE '%.%';
```

### Step 2: Cross-reference with built state

- Read `build_manifest.md` for the entity list, sources, FK resolution, row counts
- Read `validation_summary.md` for grades and the layer certification decision
- Read `domain_narrative.md` for business context and the join map (architecture Page)
- Read `business_question_packet.md` and `acceptance_summary.md` (silver handoffs) when
  they exist. The packet ranks concepts and supplies Open business questions; the summary
  gives each silver table's acceptance Status, which decides its certification (SKILL.md
  Certification Policy)
- Map the gap registry to concept Pages, so Caveats are generated rather than
  remembered. A gap belongs to a Page when its `Table_Name` / `Column_Name` appears in
  the Page's "where it lives" table:

```sql
SELECT Gap_Id, Table_Name, Column_Name, Priority, Status, Gap_Description, Impact_Description
FROM {catalog}.{gold_schema}._gap_registry
WHERE Status IN ('OPEN', 'ACCEPTED', 'DEFERRED')
UNION ALL
SELECT Gap_Id, Table_Name, Column_Name, Priority, Status, Gap_Description, Impact_Description
FROM {catalog}.{silver_schema}._gap_registry
WHERE Status IN ('OPEN', 'ACCEPTED', 'DEFERRED');
```

  Every OPEN or ACCEPTED P0/P1 gap must land in at least one Page's Caveats (or the
  overview's Known limitations). Report gaps that map to no Page. A gap with
  `Status = RESOLVED` must be removed from Caveats
- Same for silver acceptance findings, mapped by `Table_Name` to the Pages whose "where it
  lives" table names that table:

```sql
SELECT Table_Name, Item_Id, Item_Type, Title, Decision, Business_Question, Decision_Notes
FROM {catalog}.{silver_schema}._acceptance_decision
WHERE (Decision IN ('PENDING', 'ASK_BUSINESS') AND Business_Question IS NOT NULL)  -- open questions
   OR Decision = 'DEFER'                                                          -- caveats
ORDER BY Table_Name, Item_Id;
```

  * **Open questions** → the Page's Open business questions, using the `Business_Question`
    text (shorten to one line) and cited as `{Table_Name} {Item_Id}`. A row whose
    suggestion was `ASK_BUSINESS` but whose `Decision` is now `ACCEPT`, `FIX` or `DEFER` is
    no longer an open question. For tables seeded before `Business_Question` existed, take
    the text from `business_question_packet.md`, still cited by `entity Fk`.
  * **`DEFER` rows** → the Page's Caveats (title + `Decision_Notes`, cited `{Table_Name}
    {Item_Id}`). Deferred findings are accepted limitations consumers must see; every one
    must land on at least one Page or the overview's Known limitations. Report any that
    map to no Page.
- Find the ids of the Model Guide, Genie Agents and validation dashboard for links

### Step 3: Plan, approve, create

1. List existing Pages under the process domain (follow every `next_page_token`). Match
   titles case-insensitively; offer updates rather than duplicates.
2. Show the Page plan as one table (title, domain node, action, description, synonyms) and
   get approval.
3. Create each as DRAFT, one call per Page; link it immediately; save the payload file.
   Don't stop at the first failure — finish the batch and report each result.
4. Present `[<title>](/discover/pages/<page_id>)` for each draft and ask the user to review.
5. Publish on approval with `PATCH /api/2.0/knowledge/pages/{page_id}`, `update_mask=state`,
   body `{"state": "PUBLISHED"}`. `ALREADY_EXISTS` means a published Page in that domain has
   the same title.

### Step 4: Write the Page index

Write `docs/governance/pages/README.md`:

```markdown
# Discover Pages — {Process Name}

Generated by domain-governance skill · {date}

| Page | File | Domain node | page_id | State | Links (ids) |
| --- | --- | --- | --- | --- | --- |
| Meter to Cash | page_process_overview.md | Meter to Cash | 1c005156-... | PUBLISHED | ... |
| Meter to Cash Data Architecture & ERD | page_architecture_erd.md | Meter to Cash | 08708633-... | PUBLISHED | ... |
| {Concept} | page_concept_{slug}.md | {Subdomain} | ... | DRAFT | ... |
```

## Assessment Mode: Incremental Page Generation

On re-run, the skill:
1. Lists live Pages via the API and reads the `docs/governance/pages/README.md` index
2. Queries the metamodel and project artifacts for new concepts, and for facts (row
   counts, grades, gaps) that drifted from what the live Page bodies say
2a. Checks each live Page against its template above. Pages written before a template
   change (e.g. concept Pages without the "where it lives" table, Caveats or Related
   concepts) get a rewrite proposal
2b. Re-runs the gap and acceptance mapping in Step 2: adds newly opened gaps and newly
   deferred acceptance items to Caveats, removes resolved ones, drops Open business
   questions whose finding is now decided, and rewrites any `Qn` citation from an older Page
   body as `entity Fk`
2c. Checks every column a Page names against `information_schema.columns` for the silver
   and gold schemas (exclude `__materialization_*` tables). Flag columns that don't exist
   and gold columns the Page leaves out. Ridgeline example: silver
   `bill_line_item.vee_status` is not carried to gold, and gold `fact_payment.Applied_Amount`
   exists but is 0% populated; both belong in Caveats
3. Creates new concept Pages as DRAFT and proposes updates to drifted Pages (show current
   vs. new before each `PATCH`; a body update replaces the whole body, so get a separate
   approval for rewrites of published Pages and offer 1-2 as a sample first)
4. Updates the README index with page ids, states and link ids
5. Reports: "{N} Pages created, {M} updated since last run"

New Pages can come from:
- New entities built and validated since last run
- Metamodel updates that added new business_glossary_term values
- New subdomains activated by building their first entity
- Cross-domain references resolved by building a previously-deferred domain
