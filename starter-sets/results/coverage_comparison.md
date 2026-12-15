# Corporate starter set: coverage compared with the published models

Each industry was built with [`corporate_starter_set_v2_3.txt`](../corporate_starter_set_v2_3.txt) using `new base model`, ECM scope, Dry Run, agent version 5.3.3, and compared with the published model for the same industry: v2 for Manufacturing and Retail, v1 for Life Insurance and Oil and Gas. Counts come from each final `model.json`.

## Summary

- **Links:** more than published in all four industries, from 25% to 129% more.
- **Attributes:** 4% to 54% more than published.
- **Products:** from 4% below to 35% above published.
- **Required products:** Manufacturing and Retail built all 44, Oil and Gas 43, and Life Insurance 40.
- **Known gaps:** metric views are 42% to 55% below published in Retail and Life Insurance, Retail has fewer domains and subdomains than published, and the missed required products are all in marketing.

## Old versus new, by industry

### Manufacturing

| Measure | Published v2 | Starter set v2.3 | Change |
|---|---:|---:|---:|
| Domains | 20 | 20 | 0% |
| Subdomains | 80 | 75 | -6% |
| Products | 413 | 557 | +35% |
| Attributes | 15,566 | 23,949 | +54% |
| Links | 2,288 | 5,234 | +129% |
| Cross-domain links | 1,520 | 3,649 | +140% |
| Bridge products | 16 | 76 | +375% |
| Metric views | 241 | 239 | -1% |

### Retail

| Measure | Published v2 | Starter set v2.3 | Change |
|---|---:|---:|---:|
| Domains | 20 | 17 | -15% |
| Subdomains | 77 | 58 | -25% |
| Products | 405 | 389 | -4% |
| Attributes | 14,733 | 15,387 | +4% |
| Links | 2,432 | 3,045 | +25% |
| Cross-domain links | 1,547 | 1,983 | +28% |
| Bridge products | 48 | 55 | +15% |
| Metric views | 272 | 122 | -55% |

### Life Insurance

| Measure | Published v1 | Starter set v2.3 | Change |
|---|---:|---:|---:|
| Domains | 19 | 17 | -11% |
| Subdomains | 64 | 63 | -2% |
| Products | 468 | 481 | +3% |
| Attributes | 18,387 | 21,682 | +18% |
| Links | 2,825 | 3,799 | +34% |
| Cross-domain links | 1,723 | 2,412 | +40% |
| Bridge products | 50 | 62 | +24% |
| Metric views | 181 | 105 | -42% |

### Oil and Gas

| Measure | Published v1 | Starter set v2.3 | Change |
|---|---:|---:|---:|
| Domains | 19 | 21 | +11% |
| Subdomains | 72 | 75 | +4% |
| Products | 568 | 552 | -3% |
| Attributes | 22,088 | 26,982 | +22% |
| Links | 3,533 | 5,328 | +51% |
| Cross-domain links | 2,418 | 3,797 | +57% |
| Bridge products | 65 | 70 | +8% |
| Metric views | 107 | 192 | +79% |

## Starter set results

| Industry | Required products in domain | Finance core attributes | Workforce | Compliance | Marketing | Corporate share |
|---|---:|---:|---:|---:|---:|---:|
| Manufacturing | 44 of 44 | 83% | 75% | 78% | 77% | 5 of 20 (25%) |
| Retail | 44 of 44 | 86% | 76% | 72% | 72% | 3 of 17 (18%) |
| Life Insurance | 40 of 44 | 79% | 68% | 89% | 52% | 3 of 17 (18%) |
| Oil and Gas | 43 of 44 | 75% | 78% | 61% | 66% | 5 of 21 (24%) |

Core attribute percentages are the share of the file's core attribute names that appear exactly on the matching product. Marketing is in the Business division in all four industries. Life Insurance did not build `marketing_budget`, `marketing_spend`, `marketing_consent`, or `marketing_event`, and Oil and Gas did not build `marketing_spend`. The three starter set Corporate domains stay within the 20% cap in every industry. Manufacturing and Oil and Gas go above 20% because the agent added Corporate domains of its own: `shared` and `procurement` in Oil and Gas, and `ehs` and `shared` in Manufacturing.

## Notes

- Links count attributes with a foreign key to another product. Bridge products are many-to-many association products. Subdomains count distinct domain and subdomain pairs.
- Runs were made with LLM concurrency set to 4. In earlier runs at higher concurrency on a shared workspace, endpoint throttling caused the agent to fall back to smaller models, and links and bridge products dropped sharply. Run in a workspace with dedicated endpoint capacity, or lower the concurrency, before comparing coverage.
