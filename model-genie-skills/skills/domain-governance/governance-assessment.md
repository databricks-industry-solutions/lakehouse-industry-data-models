# Governance Assessment

Protocol for auditing current governance state, running gap analysis against the
metamodel, and generating incremental recommendations. Used in Mode B (assessment)
and as the verification step in Mode A (initial setup).

## Audit Current State

### Step 1: Query UC for Applied Tags

```sql
-- Full tag inventory for the domain schema
SELECT
  t.table_name,
  t.tag_name,
  t.tag_value
FROM {catalog}.information_schema.table_tags t
WHERE t.schema_name = '{schema}'
ORDER BY t.table_name, t.tag_name;
```

Classify each tag into categories:
- **Domain tag:** `tag_name = '{domain}'` → entity is in the domain
- **Subdomain tag:** `tag_name LIKE '{domain}/%'` → entity is in a subdomain
- **Certification:** `tag_name = 'system.certification_status'` → certified or deprecated
- **Custom taxonomy:** `tag_name IN ('source_system', 'entity_type', 'domain_layer')` → metadata
- **Other:** tags not managed by this skill

### Step 2: Query UC for COMMENTs

```sql
-- Table-level comments
SELECT table_name, comment
FROM {catalog}.information_schema.tables
WHERE table_schema = '{schema}'
  AND table_name NOT LIKE '_validation_%'
  AND table_name != '_gap_registry'
ORDER BY table_name;

-- Column-level comments (scoped to schema)
SELECT table_name, column_name, comment
FROM {catalog}.information_schema.columns
WHERE table_schema = '{schema}'
  AND comment IS NOT NULL
  AND TRIM(comment) != ''
ORDER BY table_name, ordinal_position;
```

### Step 3: Read Discover State via API

No user confirmation needed — read it (reads run without an approval card):

1. **Domains:** list domains per the `domains` skill, find the process domain (and org
   domain if three tiers), then `GET /api/2.0/domains?parent_domain_id={id}` for
   subdomains. Capture `tag_key`, `display_name`, `subtitle`, `description`, `icon`,
   `effective_draft`.
2. **Pages:** `GET /api/2.0/knowledge/pages` with `filter=domain = "domains/{process_id}"`
   (includes subdomain Pages; follow `next_page_token` until none, even after an empty
   page), then `GET` each Page for body, synonyms and state.
3. **Tagged workspace assets:** `searchAssets` with `tags: [process_tag, subdomain tags]`;
   compare against the Model Guide, Genie Agents, validation dashboard and tutorials.
4. **Page links:** cannot be listed. Compare against link ids in `governance_manifest.md`;
   flag any Page body that says "linked below" without a recorded link.

If a read returns `PERMISSION_DENIED`, report it and fall back to asking the user for that
item only.

### Step 4: Read Current Metamodel

The metamodel may have evolved since the last governance run:

```sql
-- Check for new subdomains
SELECT DISTINCT subdomain
FROM {metamodel_catalog}._metamodel.product
WHERE domain = '{domain_name}'
  AND table_name NOT LIKE '%.%'
  AND subdomain IS NOT NULL
  AND TRIM(subdomain) != '';

-- Check for new business terms
SELECT DISTINCT business_glossary_term
FROM {metamodel_catalog}._metamodel.attribute
WHERE domain = '{domain_name}'
  AND business_glossary_term IS NOT NULL
  AND TRIM(business_glossary_term) != ''
  AND product NOT LIKE '%.%';
```

### Step 5: Read Current Project State

- `build_manifest.md` — current entity list (may have grown since last run)
- `validation_summary.md` — current grades (may have changed)
- `acceptance_summary.md` and the live `{silver_schema}._acceptance_decision`,
  `_acceptance_control_total` and `_acceptance_signoff` tables — current silver acceptance and
  sign-off status per table (decides silver certification; the table wins over a
  stale summary). Compute each table's status with the rule in
  `silver-acceptance/decision-schema-and-handoffs.md` §3
- `docs/governance/pages/README.md` — which Pages were previously generated
- `docs/.pipeline/handoffs/governance_manifest.md` — last governance state. It can be
  stale: re-check each Pending item and each recorded asset id against live state before
  relying on it (on Ridgeline it said domains were blocked after they had been created)

---

## Gap Analysis

Compare the audit results against what SHOULD exist:

### Tag Gaps

```
For each entity in build_manifest.md:
  IF entity is missing domain tag:
    GAP: "{entity} missing domain tag"
    ACTION: tag via entity-tag-assignments API (SQL: ALTER TABLE ... SET TAGS ('{process_tag}' = ''))
    PRIORITY: P0 (breaks Discover browsing)

  IF entity has subdomain(s) in _metamodel.product BUT missing subdomain tag(s):
    GAP: "{entity} missing subdomain tag {domain}/{subdomain}"
    ACTION: tag via entity-tag-assignments API (SQL: ALTER TABLE ... SET TAGS ('{process_tag}/{Subdomain}' = ''))
    PRIORITY: P0

  eligible = Grade A/B in validation_summary
             AND (entity is gold
                  OR (acceptance status IN (ACCEPTED, ACCEPTED (no findings), ACCEPTED_WITH_DEFERRALS)
                      AND (signoff status = SIGNED_OFF OR manifest policy = acceptance only)))

  IF eligible BUT is NOT certified:
    GAP: "{entity} (Grade {grade}{, silver accepted on {date}}) not certified"
    ACTION: SET TAG ON TABLE ... system.certification_status = certified
    PRIORITY: P1

  IF silver entity is Grade A/B, NOT certified, and acceptance status is OPEN / NOT_RUN:
    NOT A GAP — report as "held for silver acceptance ({status})" in the scorecard

  IF silver entity is Grade A/B, accepted, NOT certified, and sign-off is NOT_SIGNED / STALE:
    NOT A GAP — report as "accepted, awaiting business sign-off ({status})", with the
    acceptance notebook path (cell J4)

  IF silver entity IS certified BUT sign-off is now STALE or REVOKED:
    GAP: "{entity} certified but business sign-off is {status}"
    ACTION: UNSET TAG ... system.certification_status (with user confirmation)
    PRIORITY: P1

  IF entity IS certified BUT grade dropped below B:
    GAP: "{entity} certified but grade is now {grade}"
    ACTION: UNSET TAG ... system.certification_status (with user confirmation)
    PRIORITY: P1

  IF silver entity IS certified BUT acceptance status is now OPEN (a decision reopened, or a
  new finding was seeded after certification):
    GAP: "{entity} certified but silver acceptance reopened ({status})"
    ACTION: UNSET TAG ... system.certification_status (with user confirmation)
    PRIORITY: P1

  IF silver entity IS certified with ACCEPTED_WITH_DEFERRALS AND a DEFER item is missing from
  its subdomain description or the Caveats of a Page that names it:
    GAP: "{entity} deferred item {Item_Id} not surfaced"
    ACTION: add it to the description / Page Caveats (Page rewrite needs its own approval)
    PRIORITY: P2

  IF entity is missing custom taxonomy tags:
    GAP: "{entity} missing {tag_name} tag"
    ACTION: ALTER TABLE ... SET TAGS ('{tag_name}' = '{value}')
    PRIORITY: P2
```

### Structural Gaps

```
For each subdomain in _metamodel.product (with >= 1 built entity):
  IF subdomain governed tag does not exist on any table:
    GAP: "Subdomain {subdomain} has built entities but no tag applied"
    RECOMMENDATION: Create the subdomain via API + apply tags
    PRIORITY: P1

  IF subdomain domain object exists BUT its description's tables/row counts/gaps
     differ from build_manifest.md, validation_summary.md or the gap registry:
    GAP: "Subdomain {subdomain} description is stale"
    ACTION: PATCH subtitle/description (show current vs. new)
    PRIORITY: P2

For each entity in _metamodel.product NOT in build_manifest.md:
  INFO: "Metamodel entity {entity} not yet built"
  RECOMMENDATION: Cross-reference with NEXT_STEPS.md for build priority
  PRIORITY: P3 (informational)
```

### Page Gaps

```
IF no live process overview Page or no Architecture & ERD Page:
  GAP: "Required Page missing: {title}"
  ACTION: Create as DRAFT via API (pages-generation.md types 1-2)
  PRIORITY: P1

For each concept cluster selected by pages-generation.md (first-pass ranking):
  IF no live Page with a matching title or synonym:
    GAP: "No concept Page for '{concept}'"
    ACTION: Create as DRAFT on the owning subdomain
    PRIORITY: P2

For each live Page:
  IF its facts (row counts, grades, gap status) differ from current artifacts:
    GAP: "Page '{title}' is stale"
    ACTION: PATCH body (show current vs. new)
    PRIORITY: P2
  IF state = DRAFT for longer than the user expects:
    INFO: "Page '{title}' awaiting review/publish"
  IF body is missing sections its template requires (pages-generation.md):
    GAP: "Page '{title}' predates the current template"
    ACTION: Propose a body rewrite; apply only after separate approval of the diff
    PRIORITY: P2
  IF body names a column absent from information_schema.columns, or omits the gold
     column for its concept:
    GAP: "Page '{title}' column references drifted"
    ACTION: PATCH body (show current vs. new)
    PRIORITY: P2

For each OPEN or ACCEPTED P0/P1 row in silver + gold _gap_registry:
  IF it appears in no Page's Caveats and not in the overview's Known limitations:
    GAP: "{Gap_Id} on {Table_Name}.{Column_Name} not documented on any Page"
    ACTION: Add to the Caveats of the Page whose tables include it
    PRIORITY: P1
For each Page Caveat citing a gap now RESOLVED:
  GAP: "Page '{title}' cites resolved {Gap_Id}"
  ACTION: Remove the caveat (PATCH body)
  PRIORITY: P2

For each Page whose Related concepts are not all RELATED_ASSETS Page links:
  GAP: "Page '{title}' related concepts are text only"
  ACTION: Add ASSET_TYPE_ACCOUNT_PAGE links; record link ids
  PRIORITY: P2

For each domain node or Page with no owner, or owned by an individual in a non-demo run:
  GAP: "{node or Page} has no steward group owner"
  ACTION: Ask the user for the group; PATCH owners
  PRIORITY: P2

For each Page with no link ids recorded in governance_manifest.md:
  GAP: "Page '{title}' has no recorded links"
  ACTION: Propose links within the link budget (pages-generation.md); state call count
  PRIORITY: P1 for overview and ERD, P2 otherwise
```

### Asset Gaps

```
For each workspace asset (from project folder scan):
  IF asset does not carry the process tag (searchAssets with tags):
    GAP: "{asset_name} not added to domain"
    ACTION: POST /api/2.0/entity-tag-assignments (fallback: Add to domain in Discover
            if the slashed tag key is rejected)
    PRIORITY: P1 (for primary assets like Genie space)
             P2 (for secondary assets like tutorials)
```

---

## Governance Scorecard

Generate after every run (initial setup or assessment):

```markdown
# Governance Scorecard — {Domain Name}

Assessed: {date} | Mode: {Initial Setup / Assessment}

## Summary

| Category | Complete | Pending | Score |
| --- | --- | --- | --- |
| Domain tags | {n}/{total} tables | {gap_count} | {emoji} |
| Subdomain tags | {n}/{total} assignments | {gap_count} | {emoji} |
| Certification — gold | {n}/{eligible} eligible | {gap_count} | {emoji} |
| Certification — silver | {n}/{eligible} eligible; held for acceptance: {held}; awaiting sign-off: {awaiting} | {gap_count} | {emoji} |
| Custom tags | {n}/{total} tables | {gap_count} | {emoji} |
| COMMENTs | {n}/{total} tables | {gap_count} | {emoji} |
| Domain hierarchy | {nodes}/{planned} (draft: {n}) | {gap_count} | {emoji} |
| Subdomain descriptions current | {n}/{active} | {stale_count} | {emoji} |
| Required Pages (overview, ERD) | {n}/2 | {gap_count} | {emoji} |
| Concept Pages | {published} published, {draft} draft / {planned} | {gap_count} | {emoji} |
| Pages on current template | {n}/{live} | {outdated_count} | {emoji} |
| Subdomain overview Pages (optional) | {n}/{active} | — | {emoji} |
| Page links recorded | {n} | {unverified_count} | {emoji} |
| Workspace assets tagged | {tagged}/{total} | {gap_count} | {emoji} |

## Overall: {percentage}% governance coverage

## Gaps by Priority

### P0 — Blocks Discover browsing
{list or "None"}

### P1 — Hides quality signals
{list or "None"}

### P2 — Weakens Genie One grounding
{list or "None"}

### P3 — Informational / future build candidates
{list or "None"}

## Recommendations

{Prioritized action items}
```

Emoji key: ✅ = complete, ⚠️ = partial, ❌ = not started

---

## Governance Manifest

The persistent record of governance state, written to
`docs/.pipeline/handoffs/governance_manifest.md`:

```markdown
<!-- synced-against: progress.md @ {date} (rev: {sha|run_id}) -->

# Governance Manifest — {Domain Name}

Last updated: {date} | Mode: {Initial Setup / Assessment}

## Domain Structure

- **Domain:** {domain_name} (tag: `{domain_tag}`)
- **Description:** {description}
- **Division:** {division}
- **Schema:** {catalog}.{schema}

### Active Subdomains

| Subdomain | Tag | Built Entities | Notes |
| --- | --- | --- | --- |
{rows}

### Inactive Subdomains (entities not yet built)

| Subdomain | Metamodel Entities | Status |
| --- | --- | --- |
{rows}

## Applied Tags

| Entity | Domain | Subdomains | Certification | Source System | Entity Type |
| --- | --- | --- | --- | --- | --- |
{rows with verification status}

## Generated Pages

| Page | page_id | Domain node | State | Link ids |
| --- | --- | --- | --- | --- |
{rows}

## Discover Objects

| Node | domain_id | tag_key | parent | draft |
| --- | --- | --- | --- | --- |
{rows}

## Tagged Workspace Assets

| Asset | Type | id | Tag | Result |
| --- | --- | --- | --- | --- |
{rows, including any rejected calls and the error}

## Scorecard

{embedded scorecard from above}
```

---

## Incremental Assessment Protocol

When running assessment after initial setup:

1. **Read the existing `governance_manifest.md`** to know the baseline
2. **Diff against current state:**
   - New entities in `build_manifest.md` since last manifest
   - Changed grades in `validation_summary.md` since last manifest
   - New metamodel entries (subdomains, business terms)
   - New workspace assets (dashboards, notebooks)
3. **Generate only the delta:**
   - New tags for new entities and workspace assets
   - Updated certification for grade changes (layer policy)
   - New or updated Pages and domain descriptions, written via API after approval
   - Updated scorecard
4. **Append to manifest:**
   - Add a "## Assessment {date}" section with the delta
   - Update the scorecard
   - Re-stamp `synced-against`

This keeps the manifest as a running history of governance evolution,
not just a point-in-time snapshot.
