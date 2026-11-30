# Website Performance Report: ridemcts.com

Tested: 2026-11-30 18:21 UTC | URL: https://www.ridemcts.com/ | Source: Google PageSpeed Insights (Lighthouse 13.6.0)

## Summary
Real visitors on phones see the main content in about 2.3 seconds, which is good, but the page fails Google's Core Web Vitals check because it reacts slowly to taps (about 214 milliseconds, rated "needs improvement"). In Google's lab test on a simulated slow phone, the page scored 34 out of 100 (poor), and the main content took 36.7 seconds to appear, mostly because the images are far larger than they need to be. The most valuable fix is to improve image delivery: in the lab test, the main content could appear about 16.2 seconds sooner, and each visit would download about 9.2 MB less. This audit covered phones only, as requested.

## Real visitors (Chrome users, last 28 days)

| Measure | What it means | Phones | Computers | Rating (phones) |
|---|---|---|---|---|
| Largest Contentful Paint (LCP) | How long until the main content appears | 2.3 s | Not tested | Good |
| Cumulative Layout Shift (CLS) | How much the page jumps around while loading | 0.00 | Not tested | Good |
| Interaction to Next Paint (INP) | How quickly the page reacts to taps and clicks | 214 ms | Not tested | Needs improvement |
| First Contentful Paint (FCP) | How long until anything appears | 1.7 s | Not tested | Good |

Core Web Vitals assessment (phones): failed. The page fails because of Interaction to Next Paint: after a tap, visitors wait about 214 milliseconds for the page to respond, and Google wants this under 200 milliseconds. These are the 75th percentile: 3 in 4 visits were this fast or faster.

## Lab test scores
| Device | Performance score (out of 100) | Verdict |
|---|---:|---|
| Mobile | 34 | Poor |
| Desktop | Not tested | Not tested (mobile-only audit requested) |

The lab test loads the page once, with nothing saved from earlier visits, on a simulated mid-range phone with a slow connection. It is useful for finding problems but usually looks slower than what real visitors experience.

## Lab test details (mobile)
| Measure | What it means | Result | Rating |
|---|---|---|---|
| Largest Contentful Paint (LCP) | How long until the main content appears | 36.7 s | Poor |
| Cumulative Layout Shift (CLS) | How much the page jumps around while loading | 0.00 | Good |
| Interaction to Next Paint (INP) | How quickly the page reacts to taps and clicks | 214 ms | Needs improvement |
| First Contentful Paint (FCP) | How long until anything appears | 7.1 s | Poor |

The responsiveness figure (INP) comes from real users of this page, not from the lab test.

Desktop lab test: not run, because this audit was requested for mobile only.

## Top fixes, ranked by time saved
Savings are Lighthouse lab estimates for one first visit on a simulated slow phone. Fixes overlap, so their savings should not be added together.

1. **Improve image delivery** (impact: high, mainly improves: how long until the main content appears (LCP), estimated saving: main content appears about 16.2 s sooner)
   Images on the page are much bigger than they need to be. Compressing them, saving them in modern formats such as WebP or AVIF, and sizing them for phone screens would fix most of the slow lab result. It would also save about 9.2 MB of data per visit.
2. **Reduce unused JavaScript** (impact: high, mainly improves: how long until the main content appears (LCP), estimated saving: main content appears about 4.7 s sooner; first content appears about 150 ms sooner (FCP))
   Visitors download program code (JavaScript) that this page never uses. Removing it, or loading it only when it is needed, would speed things up and save about 932 KB of data per visit.
3. **Render-blocking requests** (impact: high, mainly improves: how long until anything appears (FCP), estimated saving: first content appears about 1.8 s sooner)
   Some files, such as stylesheets, fonts or scripts, must finish downloading before the phone can show anything. Loading them later, or building the essential parts into the page itself, lets visitors see content sooner.
4. **Reduce unused CSS** (impact: high, mainly improves: how long until the main content appears (LCP), estimated saving: main content appears about 1.1 s sooner; first content appears about 600 ms sooner (FCP))
   Visitors download styling rules (CSS, the code that controls how the page looks) that this page never uses. Trimming them would also save about 140 KB of data per visit.
5. **Reduce JavaScript execution time** (impact: high, mainly improves: how long the page is frozen while loading (TBT, Total Blocking Time), estimated saving: about 1.1 s less time frozen)
   The phone spends a long time running scripts, which stops the page from responding to taps. Cutting down or delaying these scripts would also help with the slow tap response that is failing the real-visitor check.

## Also worth fixing (repeat visits / data use)

- **Use efficient cache lifetimes** (impact: high, improves: repeat visits, estimated saving: 8.0 MB less to download on repeat visits)
  Files are not kept on visitors' phones for long, so people who come back download them all again. Longer cache settings mean returning visitors use much less data.

## Next steps
- Ask your web developer to compress and resize the images on the home page and serve them in WebP or AVIF format. This is the single biggest improvement.
- Ask your web developer to review the scripts on the page (including any third-party add-ons such as chat widgets, trackers or sliders) and remove or delay the ones that are not needed, so the page responds faster to taps and passes Google's Core Web Vitals check.
- Ask your web developer or hosting provider to set longer cache lifetimes for images, scripts and stylesheets so returning visitors load the site faster.
- Run this audit again after the changes, and consider a desktop test as well for a complete picture.
