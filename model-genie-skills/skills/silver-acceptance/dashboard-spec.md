# Dashboard Specification — Silver Acceptance

The business-facing view of acceptance: what's ready, what we're waiting on, and the questions and numbers each business role owes. Business users read it; they don't open notebooks or repo files. It is **read-only**: answers, numbers and sign-off still go in through the notebook (I2b, J2, J4) or, for answers, numbers and reviewer decisions, through Genie Code in chat.

**Name:** `{Domain} Silver Acceptance Dashboard` (e.g. "Meter to Cash Silver Acceptance Dashboard").
**Built:** at Finalize (Phase 4), after the readiness queries run. **Refresh:** live (queries run on open); no rebuild is needed at Resolve unless this spec changes.
**Data source:** only `{silver_catalog}.{silver_schema}._acceptance_decision`, `_acceptance_control_total`, `_acceptance_signoff`, and `information_schema.tables` for the table list. Never query model or bronze tables from the dashboard.

## Build rules

* **Placement:** create the dashboard in the **project root folder**, the same way `domain-model-validation` creates its quality dashboard (its `dashboard-spec.md` header): not the user home directory, never `renderChartV2`. Verify placement after creating it and move it if needed. On serverless Genie Code, follow the same deploy routing (`etl-development-framework/deployment-and-dab.md`, "Deploy is environment-routed"): author it, then hand off; never retry in a loop.
* **Fully qualified names.** Dashboard datasets can't read notebook session variables, so write `{silver_catalog}.{silver_schema}._acceptance_*` with the real names substituted at build time. No `IDENTIFIER(v_*)`.
* **Scratchpad first.** Run every dataset query in the scratchpad (`executeCode`) and confirm it returns rows (or an intended empty result) before adding it.
* **Column names come from the DDL** in [decision-schema-and-handoffs.md](decision-schema-and-handoffs.md) §1, §8, §9. Don't invent names; `DESCRIBE` the table if unsure.
* **No anchoring.** Never show `Silver_Value`, `Variance` or `Result` for a control point that is still `AWAITING_BUSINESS` (same rule as the packet).
* **Business words.** Column labels are plain language (`Question`, `Options`, `What to report`), not column names. Use `entity Fk` / `entity Ck` as the reference everyone quotes.
* **Global filters:** `Business_Audience` and `Table_Name` on every page, so one link can be filtered to "Billing analyst".
* **Template:** there is no `.lvdash.json` template yet. After the first live build, export the dashboard and propose committing it as `templates/acceptance_dashboard.lvdash.json` (note it in the closeout commentary).

## Page 1: Readiness

**Purpose:** "Can we go live, and who are we waiting on?" Mirrors `acceptance_readiness.md`.

* **Counters:** tables signed off / total · ready for sign-off · still open · go-live blockers · questions waiting · numbers waiting. Source: the readiness query (decision-schema-and-handoffs §10), aggregated.
* **Bar:** waiting on the business, by audience (questions and numbers stacked). Source: §10 "Waiting on the business, by audience".
* **Table: Table status** — the readiness query as is, labelled: Table · Acceptance · Sign-off · Ready · Open · Blockers · Questions waiting · Numbers waiting · Controls OK · Signed off by · Signed.

## Page 2: Questions for the business

**Purpose:** each role's questions, with options and records to check.

```sql
SELECT CONCAT(Table_Name, ' ', Item_Id) AS Ref, Table_Name, Business_Audience, Severity,
  Business_Question AS Question, Answer_Options AS Options, Suggested_Answer AS Suggested,
  Lookup_Records AS `Records to look up`,
  CASE WHEN Business_Answer IS NULL AND Decision IN ('PENDING', 'ASK_BUSINESS') THEN 'Waiting on business'
       WHEN Decision IN ('PENDING', 'ASK_BUSINESS') THEN 'Answered, awaiting reviewer'
       ELSE CONCAT('Decided: ', Decision) END AS Status,
  Business_Answer AS Answer, Answered_By AS `Answered by`, Answered_At AS `Answered on`, Evidence_As_Of AS `Data as of`
FROM {silver_catalog}.{silver_schema}._acceptance_decision
WHERE Business_Question IS NOT NULL
ORDER BY CASE Severity WHEN 'BLOCKER' THEN 1 WHEN 'MAJOR' THEN 2 ELSE 3 END, Business_Question, Table_Name, Item_Id
```

**Table** with a default filter `Status = Waiting on business`. Rows are per finding; a question shared by several tables appears once per table with the same text (sorting by question keeps them together). The packet holds the deduped, numbered version.

## Page 3: Numbers we need and tie-out results

**Table: Numbers we need from you** (no silver values):

```sql
SELECT CONCAT(Table_Name, ' ', Control_Id) AS Ref, Business_Audience, Table_Name,
  DATE_FORMAT(Period_Month, 'MMM yyyy') AS Month, COALESCE(Source_System, 'All') AS `Source system`,
  Metric_Definition AS `What to report`, Unit
FROM {silver_catalog}.{silver_schema}._acceptance_control_total
WHERE Result = 'AWAITING_BUSINESS'
ORDER BY Business_Audience, Table_Name, Period_Month, Control_Id
```

**Table: Tie-out results** (only controls with a business number or a waiver):

```sql
SELECT CONCAT(Table_Name, ' ', Control_Id) AS Ref, Business_Audience, Table_Name,
  DATE_FORMAT(Period_Month, 'MMM yyyy') AS Month, Metric_Definition AS Metric, Unit,
  Business_Value AS `Your number`, Silver_Value AS `Silver`, Variance_Pct AS `Difference %`,
  Tolerance_Pct AS `Tolerance %`, Result, Provided_By AS `Provided by`, Source_Report AS `Report`,
  Waived_Reason AS `Waived because`, Data_As_Of AS `Data as of`
FROM {silver_catalog}.{silver_schema}._acceptance_control_total
WHERE Result <> 'AWAITING_BUSINESS'
ORDER BY CASE Result WHEN 'FAIL' THEN 1 ELSE 2 END, Table_Name, Period_Month
```

Color `Result`: `PASS` green, `FAIL` red, `WAIVED` grey.

## Page 4: Go-live blockers and findings (reviewer view)

**Table: Go-live blockers** — every `BLOCKER` row whose decision isn't `ACCEPT`:

```sql
SELECT CONCAT(Table_Name, ' ', Item_Id) AS Ref, Table_Name, Title, Decision, Suggested_Route,
  CASE WHEN Decision = 'DEFER' THEN 'Deferred (still a blocker)'
       WHEN Business_Question IS NOT NULL AND Business_Answer IS NULL AND Decision IN ('PENDING', 'ASK_BUSINESS')
         THEN CONCAT('Business (', COALESCE(Business_Audience, '?'), ')')
       WHEN Decision = 'FIX' THEN 'Fix (domain-sync)'
       ELSE 'Reviewer' END AS `Waiting on`
FROM {silver_catalog}.{silver_schema}._acceptance_decision
WHERE Severity = 'BLOCKER' AND Decision <> 'ACCEPT'
ORDER BY Table_Name, Item_Id
```

**Table: All findings** — `Ref`, table, type, severity, title, current evidence, suggested route, decision, decision notes, routed to, reviewer, decided at, `Decision_Recorded_Via`, sorted by severity then table.

## Page 5: Sign-off

* **Table: Sign-off by table** — the readiness query's `acceptance_status`, `signoff_status`, `ready_for_signoff`, `Business_Owner`, `Business_Role`, `Signed_At`.
* **Table: Sign-off history** — every `_acceptance_signoff` row (owner, role, signed, source, data as of, acceptance status then, caveats accepted, revoked at / reason), newest first.

## Sharing with business users

Business viewers need to read the three `_acceptance_*` tables, or the dashboard has to be published with the publisher's credentials embedded. **Ask the user which** before sharing, and don't grant table access yourself unless asked: it is a permission change on the customer's catalog. Record the choice and the dashboard link in `acceptance_summary.md` → Handoffs and at the top of `acceptance_readiness.md`.
