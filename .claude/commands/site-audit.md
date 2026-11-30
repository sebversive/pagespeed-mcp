---
description: Run a PageSpeed audit on a URL and write a plain-English report to reports/
argument-hint: <url> [comparison-url ...]
allowed-tools: mcp__pagespeed__run_pagespeed, mcp__pagespeed__compare_urls, mcp__pagespeed__top_opportunities, Write
---

Run a website performance audit and save the report.

Arguments: `$ARGUMENTS`

The first argument is the main URL to audit. Any further arguments are optional comparison URLs (competitors or other pages on the same site). If no URL was given, stop and ask for one.

## Steps

Call the tools one at a time, in this order. Each PageSpeed call takes 30 to 90 seconds and the server pauses 5 seconds between calls, so tell the user up front that the audit will take a few minutes.

1. `run_pagespeed` on the main URL with `strategy: "mobile"`.
2. `run_pagespeed` on the main URL with `strategy: "desktop"`.
3. `top_opportunities` on the main URL with `strategy: "mobile"` and `limit: 5`. (Google ranks sites using mobile results, so mobile fixes matter most. This reuses the cached mobile run.) It returns `top_fixes` (time savings, ranked) and `also_worth_fixing` (data-only savings in KB or MB, such as cache lifetimes).
4. Only if one or more comparison URLs were passed: `compare_urls` with the main URL first, followed by the comparison URLs, using `strategy: "mobile"`. The main URL is served from cache. If only the main URL was passed, skip this step.

If a tool returns an error, do not retry more than once. Record the error message in the report in plain English and continue with the remaining steps.

## Report file

- Domain: take the hostname of the final URL tested, lowercase, with any leading `www.` removed (for example `sebversive.com`).
- Date and time: take them from `tested_at` in the mobile `run_pagespeed` result. It is in UTC, for example `2026-11-30T17:12:17.725Z` gives date `2026-11-30` and time `1712`. Do not guess the time from anything else.
- Path: `reports/<domain>-<YYYY-MM-DD>-<HHMM>.md`, for example `reports/nike.com-2026-11-30-1712.md`.
- Always create the report as one complete new file with a single Write call. Never use Edit on a report, never append to an existing report, and never read an old report to update it.
- If Write says the file already exists, do not overwrite it. Write to the same name with `-2` added before `.md` (then `-3`, and so on).

Use this structure. Every report contains each section once and only once, in this order.

```markdown
# Website Performance Report: <domain>

Tested: <YYYY-MM-DD> <HH:MM> UTC | URL: <final URL> | Source: Google PageSpeed Insights (Lighthouse <version>)

## Summary
<3 to 5 short sentences for a business owner with no technical background. Follow the Summary rules below. No jargon; if a technical term is unavoidable, explain it in the same sentence.>

## Real visitors (Chrome users, last 28 days)
<If `field_data` is null in the mobile `run_pagespeed` result, replace the table and assessment with one sentence: "Google does not have enough real-visitor data for this page yet, so the figures below come from a lab test only." If `field_data.source` is the whole site (origin), say so in one sentence above the table.>

| Measure | What it means | Phones | Computers | Rating (phones) |
|---|---|---|---|---|
| Largest Contentful Paint (LCP) | How long until the main content appears | <mobile field lcp> | <desktop field lcp> | <rating> |
| Cumulative Layout Shift (CLS) | How much the page jumps around while loading | <value> | <value> | <rating> |
| Interaction to Next Paint (INP) | How quickly the page reacts to taps and clicks | <value> | <value> | <rating> |
| First Contentful Paint (FCP) | How long until anything appears | <value> | <value> | <rating> |

Core Web Vitals assessment (phones): <passed / failed / not enough data, from `field_data.core_web_vitals`>. <One sentence naming which measure fails, if any.> These are the 75th percentile: 3 in 4 visits were this fast or faster.

## Lab test scores
| Device | Performance score (out of 100) | Verdict |
|---|---:|---|
| Mobile | <score> | <Good 90 to 100 / Needs work 50 to 89 / Poor 0 to 49> |
| Desktop | <score> | <verdict> |

The lab test loads the page once, with nothing saved from earlier visits, on a simulated mid-range phone with a slow connection. It is useful for finding problems but usually looks slower than what real visitors experience.

## Lab test details (mobile)
| Measure | What it means | Result | Rating |
|---|---|---|---|
| Largest Contentful Paint (LCP) | How long until the main content appears | <value> | <rating> |
| Cumulative Layout Shift (CLS) | How much the page jumps around while loading | <value> | <rating> |
| <INP or TBT> | How quickly the page reacts to taps and clicks | <value> | <rating> |
| First Contentful Paint (FCP) | How long until anything appears | <value> | <rating> |

<One sentence saying whether the responsiveness figure is from real users (INP) or a lab test (TBT).>

Desktop lab test: <one line with desktop LCP, CLS, INP/TBT and FCP>.

## Top fixes, ranked by time saved
<the `note` from top_opportunities, which says savings are lab estimates and overlap, so they should not be added together>

1. **<Lighthouse title>** (impact: <high/medium/low>, mainly improves: <`primary_metric` in plain words>, estimated saving: <`estimated_saving`, in plain words, keeping the unit and naming each metric>)
   <plain-English explanation of the problem and what to do about it, 1 to 3 sentences. If `also_saves_data` is set, mention it as a data saving, not a time saving.>
...
<If `top_fixes` is empty, write one sentence saying there is no significant time-saving fix.>

## Also worth fixing (repeat visits / data use)
<These items save data, not first-visit time. If `also_worth_fixing` is empty, write one sentence saying there are no data-only fixes worth listing.>

- **<Lighthouse title>** (impact: <high/medium/low>, improves: <repeat visits or data use>, estimated saving: <KB or MB from `estimated_saving`>)
  <1 to 2 plain-English sentences. Never describe this as making the page load a number of seconds faster.>

## Comparison
<Include this section ONLY if comparison URLs were passed. It contains the markdown table returned by compare_urls. If only the main URL was passed, leave out the heading and the section entirely.>

## Next steps
<2 to 4 bullet points: who should do what, for example "Ask your web developer to ...">
```

## Summary rules

- If `field_data` exists, open with the real-visitor experience on phones (for example "Real visitors on phones wait about 3.6 seconds for the main content to appear") and the Core Web Vitals assessment from `field_data.core_web_vitals`. Mention the lab score second, and make clear that it comes from a lab test.
- If `field_data` is null, say that Google does not have enough real-visitor data yet, then describe the lab results and say they come from a lab test.
- Only name a time saving (seconds or milliseconds) if it comes from `top_fixes` with `saving_unit` "seconds", and name the metric it improves (for example "the main content could appear about 1.6 seconds sooner in the lab test"). A TBT saving means the page is frozen for less time, not that it appears sooner. Never turn a KB or MB figure into a time, and never quote a time for anything in `also_worth_fixing`.
- The "most valuable fix" is `top_fixes` rank 1. If `top_fixes` is empty, say there is no significant time-saving fix.

## Writing rules

- Never use em dashes anywhere in the report. Use commas, colons, full stops or parentheses instead.
- Write for a non-developer business owner: short sentences, everyday words, concrete consequences ("visitors on phones wait about 4 seconds before seeing anything").
- Keep fixes in the order `top_opportunities` returns them (`rank`).
- Do not invent numbers. Use only values returned by the tools in this run.
- If a score is 90 or above, say so plainly and do not exaggerate the remaining problems.

## Check before writing

Before the Write call, check the full report text against this list and fix anything that fails:

- Exactly one `Tested:` line, and its URL is the final URL from this run.
- Exactly one each of: `## Summary`, `## Real visitors`, `## Lab test scores`, `## Lab test details (mobile)`, `## Top fixes, ranked by time saved`, `## Also worth fixing (repeat visits / data use)`, `## Next steps`.
- The Lab test scores table has exactly one Mobile row and one Desktop row.
- `## Comparison` appears once if comparison URLs were passed, and not at all otherwise.
- No em dash characters.

After writing the file, reply with the report path, the mobile and desktop scores, and the Summary paragraph.
