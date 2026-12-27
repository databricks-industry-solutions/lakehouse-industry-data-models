# Domain Walkthrough

Conversation script for Mode A. The skill proposes every value from the metamodel and
project artifacts, the user approves, and the skill writes it through the API (following
the built-in `domains` and `discover-pages` skills) and reads it back.

## Walkthrough Structure

Five stages. Pause for approval after Stage 2 (the full proposal) and before publishing
Pages in Stage 5. Stages 3 and 4 run as approved batches: one plan table, one approval,
then one call per item, finishing the batch even if an item fails.

---

## Stage 1: Pre-Flight & Hierarchy Question

Check by reading, not by asking:
- **Discover available:** list domains per the `domains` skill. An error or empty public
  list may mean restricted permission — say so and ask the user to check, don't conclude
  there are no domains.
- **Existing nodes:** compare the org name, process name and subdomain names
  case-insensitively against what the list returns.
- **Documentation complete:** the Model Guide, Genie Agents and validation dashboard exist
  (find their ids now; you need them for tagging and Page links).

Then ask the hierarchy question with `askUserQuestions` (skip it if an existing domain
already settles the shape):

> How should {Process Name} sit on Discover?
> - Two tiers: {Process Name} with its subdomains (recommended for a single organization)
> - Three tiers: {Org Name} > {Process Name} > subdomains (subsidiaries modeled separately, or a demo grouping several processes)
> - Under an existing domain: {existing domain name} > {Process Name} > subdomains

Only offer "Under an existing domain" when a plausible parent exists.

---

## Stage 2: Propose Domain Structure

Present the metamodel-derived proposal as a clear, reviewable summary:

**Template — present to user:**

> **Proposed Discover structure for {Process Name}** ({chosen shape}):
>
> | Node | Tag key | Parent | Icon | Status |
> | --- | --- | --- | --- | --- |
> | {Org Name} (three tiers only) | `{Org Name}` | — | PLUGS_CONNECTED | New / Exists |
> | {Process Name} | `{Org Name}/{Process Name}` or `{Process Name}` | {Org Name} or — | COINS | New |
> | Metering | `{...}/Metering` | {Process Name} | SPEEDOMETER | New |
> | Billing | `{...}/Billing` | {Process Name} | RECEIPT | New |
> | ... | | | | |
> | {Inactive subdomain} | — | — | — | Created when its entities are built |
>
> Subtitles and descriptions for each node are below the table (templates in this file).
>
> **Table assignments:** {n} silver + {n} gold tables; shared: `dim_date` (process level only)
>
> **Certification:** gold {n}/{n} (Grade A/B, validation passed); silver {a}/{n} (Grade A/B,
> accepted and signed off by the business); held: {silver tables still in acceptance or awaiting
> sign-off}. Silver requires business sign-off: keep that, or certify on acceptance alone (demos)?
>
> **Workspace assets to tag:** Model Guide, {Genie Agent names}, {dashboard}, {tutorials}
>
> **Pages** (created as drafts):
>
> | Title | Domain node | Description | Synonyms |
> | --- | --- | --- | --- |
> | {Process Name} | {Process Name} | {one line} | {abbreviations} |
> | {Process Name} Data Architecture & ERD | {Process Name} | ... | ERD, Star schema |
> | {Concept} | {Subdomain} | ... | ... |
>
> Approve, or tell me what to change.

### Description templates (from the live Ridgeline example)

**Organization node (three tiers only)** — subtitle: "Governed data domains for {Org},
built through the vibe modeling project." Description: what the organization does, that
each business process is a subdomain, source systems, and the model catalog.

**Process node** — subtitle (aim for under 120 characters, max 280): the process in one
phrase + the model shape, e.g. "Ridgeline Energy's revenue cycle: metering energy use
through billing to cash collection. Silver 3NF + gold star." Description (max 4096):
1. What the process covers end to end
2. Model shape: silver schema (operational SSOT) and gold schema (analytics); which to prefer
3. Scale: source system count, entity count, approximate rows
4. Quality: overall grade and grade distribution
5. Known gaps with priority (P0/P1) and deferred entities
6. Certification policy by layer

**Subdomain node** — subtitle: the entities in plain words ("Bills, bill line items
(charges and credits) and bill-to-service-agreement links."). Description:
1. What business activity it covers and from which source tables
2. `Silver:` tables with approximate row counts
3. `Gold:` tables and any derived measures or denormalization
4. `Known gaps:` with percentages and gap ids from the gap registry

Every fact must come from `build_manifest.md`, `validation_summary.md`, the gap registry
or the narrative. Pick an icon from the `icon.name` enum on `POST /api/2.0/domains`.

**User interaction:** Wait for confirmation. The user may:
- Adjust subdomain assignments (override metamodel)
- Exclude certain subdomains
- Rename the domain or subdomains
- Adjust the certification threshold
- Add or remove Page candidates

---

## Stage 3: Create Domains & Subdomains (API)

Load `skills/domains/SKILL.md`. Write top-down, because each child needs its parent's
`domain_id`:

1. For each node: `GET /api/2.1/tag-policies/{url-encoded tag_key}`. If missing,
   `POST /api/2.1/tag-policies` with `tag_key` (and a short `description`).
2. `POST /api/2.0/domains` with `tag_key`, `display_name`, `subtitle`, `description`,
   `icon: {name}`, and `parent_domain_id` for children. Leave owner ids unset unless given.
3. `GET /api/2.0/domains/{domain_id}` for each and confirm parent and tag key.

Report a table: node, tag key, domain id, governed tag created or already existed.

---

## Stage 4: Tag & Certify

1. Tag every built silver and gold table with the process tag and its subdomain tag(s)
2. Tag shared dimensions with the process tag only
3. Tag workspace assets (Model Guide, Genie Agents, dashboard, tutorials) with the
   process tag
4. Apply certification per the layer policy
5. Apply custom taxonomy tags
6. Write `enrich_uc_governance.sql`
7. Verify via `information_schema.table_tags` and `searchAssets` with `tags`

See `tagging-and-certification.md` for the API calls and SQL patterns.

---

## Stage 5: Create, Link & Publish Pages (API)

Load `skills/discover-pages/SKILL.md` and follow `pages-generation.md`:

1. Create the Pages as DRAFT in this order: process overview, architecture/ERD, then
   concept Pages on their subdomains.
2. Link each Page right after creating it; record link ids.
3. Present links to each draft (`[<title>](/discover/pages/<page_id>)`) and ask the user to
   review.
4. On approval, `PATCH` each to `state = PUBLISHED` (unless they asked to publish up front).
5. Domains are created non-draft by default (`effective_draft: false`). If a node came
   back as draft, say so and offer to `PATCH` `draft = false`.

The only UI step left is optional: arranging the domain page layout with **Edit Sections**.

---

## Assessment Mode Walkthrough

When running in assessment mode, the walkthrough is lighter:

> **Governance assessment for {Domain Name}:**
>
> **Current state:**
> - Domain: {Exists / Not found / Draft} on Discover (from the Domains API)
> - Subdomains: {N} of {M} active created
> - Workspace assets tagged: {N} of {M}
> - Pages: {N} ({published} published, {draft} draft) — from the Pages API
> - Tags: {N} of {M} tables tagged (from UC query)
> - Certification: {N} tables certified
>
> **Recommendations:**
> {prioritized list of gaps and actions}
>
> **New since last run:**
> - {N} new entities built → need tags + Pages
> - {N} new business terms in metamodel → new Page candidates
> - {N} certification changes → need update
>
> Shall I apply the automated fixes and generate the new Pages?

---

## Conversation Style

The walkthrough is **conversational, not robotic**:

- Use natural language, not step numbers in isolation
- Explain WHY each step matters ("this makes the domain browsable on Discover")
- Group related steps (don't present 30 individual tag commands)
- Summarize automated work ("I applied domain tags to all 17 tables")
- Say what you are about to write before each batch; the Allow/Decline card is the
  approval, so don't also ask "shall I proceed?" in chat
- After each batch, report what was written and read back, and quote any failure as
  returned
