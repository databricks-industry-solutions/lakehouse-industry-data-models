# Starter sets

A starter set is a vibe file that gives the agent one shared definition for part of a model. That part comes out the same way in every industry, and everything else stays specific to the business.

Every business has a finance team, a workforce, compliance obligations, and a marketing function, whatever it makes or sells. Without a shared definition, the agent names and shapes these functions differently in each industry: a general ledger account is `gl_account` in one model and `general_ledger_account` in another, and marketing lands in Corporate in some industries and Business in others. A starter set fixes the names and core structure of these functions, so a finance or HR use case built on one industry's model carries over to another.

## What's in this folder

| File | What it is |
|---|---|
| [`corporate_starter_set_v2_3.txt`](./corporate_starter_set_v2_3.txt) | The Corporate starter set, version 2.3. Pass it to the agent as `model_vibes`. |
| [`results/coverage_comparison.md`](./results/coverage_comparison.md) | Test results: four industries built with the file, compared with the published models. |

## The Corporate starter set

The file defines 44 required products across four domains, each with core attributes taken mostly from the columns the published industry models already share for these functions, plus a few standard additions:

- **finance (Corporate), 14 products:** including `legal_entity`, `gl_account`, `journal_entry`, `journal_entry_line`, `cost_center`, `profit_center`, `ap_invoice`, `ar_invoice`, `bank_account`, `exchange_rate`, and `fiscal_calendar`.
- **workforce (Corporate), 12 products:** including `employee`, `org_unit`, `position`, `payroll_run`, `benefit_enrollment`, and a skill, training, and certification set.
- **compliance (Corporate), 3 products:** `obligation`, `audit_finding`, and `regulatory_filing`, plus an instruction to add the regulations and controls the industry actually faces.
- **marketing (Business), 15 products:** including `brand`, `campaign`, `channel`, `audience_segment`, `media_plan`, `lead`, `marketing_consent`, and `attribution_touchpoint`, plus one customer profile that every marketing product joins to.

Marketing always goes in the Business division and does not count toward the Corporate share. Where an industry already uses marketing for its commercial selling, such as downstream fuel marketing in oil and gas, those industry products stay in the same marketing domain.

The file asks the agent to keep its division balance rules: Corporate at most 20% of domains, and no Corporate domains until Operations and Business each have at least two. The agent's own rules still take priority over the vibe file, and the agent may add Corporate domains of its own, such as a shared reference domain, which can put the Corporate share above 20%. Industry-specific products are added freely. These products are the conformed Silver entities that activity and event facts roll up from, not a copy of any source system.

## How to use it

1. Copy `corporate_starter_set_v2_3.txt` to a Unity Catalog volume.
2. Set **08. Model Vibes** to the file's path, for example `/Volumes/<catalog>/<schema>/<volume>/corporate_starter_set_v2_3.txt`. The file is longer than the 2,000-character inline limit, so pass it as a path.
3. Run `new base model` in the agent notebook with **07. Included Org Divisions** set to `Operations, Business and Corporate`.

`model_vibes` is the only instruction source, so to add your own vibes, append them to a copy of the file.

## Results

Tested with agent version 5.3.3 on Manufacturing, Retail, Life Insurance, and Oil and Gas, at Expanded Coverage Model (ECM) scope with `new base model`. Minimum Viable Model (MVM) scope and `vibe modeling of version` have not been tested yet. Every model has more links than the published model for its industry, from 25% to 129% more, and products range from 4% below to 35% above published. Manufacturing and Retail built all 44 required products, Oil and Gas 43, and Life Insurance 40. Full numbers and known gaps: [`results/coverage_comparison.md`](./results/coverage_comparison.md).
