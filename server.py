"""PageSpeed Insights MCP server.

Exposes three tools over stdio:
  - run_pagespeed: score and Core Web Vitals for one URL
  - compare_urls: a markdown table comparing several URLs
  - top_opportunities: the fixes with the largest estimated savings

Requires the PAGESPEED_API_KEY environment variable.

Note: in version 2 of the official MCP Python SDK, FastMCP was renamed to
MCPServer. The decorator API is the same.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

# stdio servers must never write to stdout, so log to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("pagespeed-mcp")
# httpx logs full request URLs at INFO; keep it quiet so nothing sensitive reaches the logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

API_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
API_KEY_ENV = "PAGESPEED_API_KEY"

# PageSpeed runs a full Lighthouse audit server side; 30 to 90 seconds is normal.
REQUEST_TIMEOUT = httpx.Timeout(180.0, connect=20.0)
SECONDS_BETWEEN_CALLS = 5.0
CACHE_TTL_SECONDS = 15 * 60
MAX_COMPARE_URLS = 10
VALID_STRATEGIES = ("mobile", "desktop")

mcp = MCPServer(
    "pagespeed",
    instructions=(
        "Google PageSpeed Insights tools. Each call runs a real Lighthouse audit and can take "
        "30 to 90 seconds. Results are cached for 15 minutes per URL and strategy."
    ),
)


class PageSpeedError(Exception):
    """An error with a message that is safe and useful to show the user."""


# ---------------------------------------------------------------------------
# Rate limiting and caching
# ---------------------------------------------------------------------------

_api_lock = asyncio.Lock()
_last_call_finished: float | None = None
_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


async def _fetch_pagespeed(url: str, strategy: str) -> dict[str, Any]:
    """Call the API once, enforcing a 5 second gap between consecutive calls."""
    global _last_call_finished

    key = (url, strategy)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        log.info("cache hit for %s (%s)", url, strategy)
        return cached[1]

    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        raise PageSpeedError(
            f"The {API_KEY_ENV} environment variable is not set. Create a key at "
            "https://developers.google.com/speed/docs/insights/v5/get-started and set it, "
            "then restart Claude Code."
        )

    async with _api_lock:
        if _last_call_finished is not None:
            wait = SECONDS_BETWEEN_CALLS - (time.monotonic() - _last_call_finished)
            if wait > 0:
                log.info("waiting %.1fs before next PageSpeed call", wait)
                await asyncio.sleep(wait)

        params = {"url": url, "strategy": strategy, "category": "performance"}
        # Send the key as a header, not a query parameter, so it never appears in URLs or logs.
        headers = {"X-Goog-Api-Key": api_key}
        log.info("calling PageSpeed for %s (%s)", url, strategy)
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(API_URL, params=params, headers=headers)
        except httpx.TimeoutException:
            raise PageSpeedError(
                f"PageSpeed timed out after {int(REQUEST_TIMEOUT.read)} seconds testing {url}. "
                "The site may be very slow or blocking Google's tester. Try again in a minute."
            ) from None
        except httpx.HTTPError as exc:
            raise PageSpeedError(
                f"Could not reach the PageSpeed API ({type(exc).__name__}). Check your internet connection."
            ) from None
        finally:
            _last_call_finished = time.monotonic()

    data = _parse_response(response, url)
    _cache[key] = (time.monotonic(), data)
    return data


def _parse_response(response: httpx.Response, url: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        data = {}

    if response.status_code != 200:
        message = clean_text(str((data.get("error") or {}).get("message") or response.text[:300]))
        # Never echo the API key back, even if Google includes the request in the message.
        api_key = os.environ.get(API_KEY_ENV, "")
        if api_key:
            message = message.replace(api_key, "***")
        code = response.status_code
        if code == 400 and "api key" in message.lower():
            code = 403  # Google reports an invalid key as 400; treat it as an auth problem.
        if code == 400:
            raise PageSpeedError(f"PageSpeed could not test {url}. {_explain_lighthouse_error(message)}")
        if code in (401, 403):
            raise PageSpeedError(
                f"The PageSpeed API rejected the API key (HTTP {response.status_code}). Check that {API_KEY_ENV} is correct "
                f"and that the PageSpeed Insights API is enabled for it. Details: {message}"
            )
        if code == 429:
            raise PageSpeedError(
                "PageSpeed API quota exceeded (HTTP 429). Wait a few minutes and try again, "
                "or check your quota in the Google Cloud console."
            )
        if code >= 500:
            raise PageSpeedError(
                f"PageSpeed had a problem testing {url} (HTTP {code}). {_explain_lighthouse_error(message)}"
            )
        raise PageSpeedError(f"PageSpeed returned HTTP {code} for {url}: {message}")

    lighthouse = data.get("lighthouseResult")
    if not lighthouse:
        raise PageSpeedError(f"PageSpeed returned no Lighthouse result for {url}.")
    runtime_error = lighthouse.get("runtimeError")
    if runtime_error and runtime_error.get("code") not in (None, "NO_ERROR"):
        raise PageSpeedError(
            f"Lighthouse could not test {url}: {clean_text(runtime_error.get('message', runtime_error['code']))}"
        )
    return data


def _explain_lighthouse_error(message: str) -> str:
    hints = {
        "FAILED_DOCUMENT_REQUEST": "The page could not be loaded. Check the URL is correct and publicly reachable.",
        "DNS_FAILURE": "The domain name does not resolve. Check the spelling of the URL.",
        "ERRORED_DOCUMENT_REQUEST": "The server returned an error page (for example 404 or 500).",
        "NO_FCP": "The page never painted any content, so it could not be measured.",
        "NOT_HTML": "The URL does not point to a web page.",
        "INVALID_URL": "The URL is not valid.",
        "PROTOCOL_TIMEOUT": "The page took too long to respond to the tester.",
    }
    for code, hint in hints.items():
        if code in message:
            return f"{hint} (Lighthouse error: {code})"
    return message


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise PageSpeedError("No URL was given.")
    if " " in url:
        raise PageSpeedError(f"'{raw}' is not a valid URL (it contains spaces).")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise PageSpeedError(f"'{raw}' is not a web address. Use an http:// or https:// URL.")
    host = parsed.hostname or ""
    if not host or ("." not in host and host != "localhost"):
        raise PageSpeedError(f"'{raw}' does not look like a valid website address.")
    if host == "localhost" or host.startswith("127.") or host.startswith("192.168.") or host.startswith("10."):
        raise PageSpeedError(
            f"'{raw}' is a local address. PageSpeed runs on Google's servers and can only test public websites."
        )
    return url


def normalize_strategy(strategy: str) -> str:
    value = (strategy or "mobile").strip().lower()
    if value not in VALID_STRATEGIES:
        raise PageSpeedError(f"Strategy must be 'mobile' or 'desktop', not '{strategy}'.")
    return value


def clean_text(text: str) -> str:
    """Remove em dashes and non-breaking spaces from text shown to users."""
    em_dash, nbsp, narrow_nbsp = chr(0x2014), chr(0x00A0), chr(0x202F)
    text = text.replace(nbsp, " ").replace(narrow_nbsp, " ")
    text = text.replace(f" {em_dash} ", ", ").replace(em_dash, ", ")
    return text


# ---------------------------------------------------------------------------
# Metric extraction
# ---------------------------------------------------------------------------

# (good_max, poor_min) thresholds from web.dev Core Web Vitals guidance.
THRESHOLDS = {
    "LCP": (2500, 4000),
    "CLS": (0.1, 0.25),
    "INP": (200, 500),
    "TBT": (200, 600),
    "FCP": (1800, 3000),
}


def rate(metric: str, value: float | None) -> str | None:
    if value is None:
        return None
    good, poor = THRESHOLDS[metric]
    if value <= good:
        return "good"
    if value <= poor:
        return "needs improvement"
    return "poor"


def fmt_ms(ms: float | None) -> str:
    if ms is None:
        return "n/a"
    return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{round(ms)} ms"


def fmt_data(n: float) -> str:
    """Bytes as KB or MB (1024-based, matching the numbers Lighthouse shows)."""
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{max(1, round(n / 1024))} KB"


def _field_data(data: dict[str, Any]) -> dict[str, Any] | None:
    """Real-user (Chrome UX Report) data, if Google has enough traffic for this URL or origin."""
    for key, source in (("loadingExperience", "this URL"), ("originLoadingExperience", "whole site (origin)")):
        exp = data.get(key) or {}
        metrics = exp.get("metrics") or {}
        if not metrics:
            continue
        if exp.get("origin_fallback"):
            source = "whole site (origin)"

        def pct(name: str) -> float | None:
            return (metrics.get(name) or {}).get("percentile")

        cls_raw = pct("CUMULATIVE_LAYOUT_SHIFT_SCORE")
        lcp_ms, inp_ms, fcp_ms = pct("LARGEST_CONTENTFUL_PAINT_MS"), pct("INTERACTION_TO_NEXT_PAINT"), pct("FIRST_CONTENTFUL_PAINT_MS")
        cls = cls_raw / 100 if cls_raw is not None else None
        ratings = {"LCP": rate("LCP", lcp_ms), "CLS": rate("CLS", cls), "INP": rate("INP", inp_ms), "FCP": rate("FCP", fcp_ms)}

        # Google's Core Web Vitals assessment: LCP, CLS and INP must all be "good" at the
        # 75th percentile. If INP has no data, it is assessed on LCP and CLS alone.
        if ratings["LCP"] is None or ratings["CLS"] is None:
            assessment = "not enough data"
        elif all(ratings[m] in (None, "good") for m in ("LCP", "CLS", "INP")):
            assessment = "passed"
        else:
            assessment = "failed"

        return {
            "source": source,
            "percentile": 75,
            "overall": exp.get("overall_category"),
            "core_web_vitals": assessment,
            "lcp_ms": lcp_ms,
            "cls": cls,
            "inp_ms": inp_ms,
            "fcp_ms": fcp_ms,
            "ratings": ratings,
        }
    return None


def extract_metrics(data: dict[str, Any], requested_url: str, strategy: str) -> dict[str, Any]:
    lighthouse = data["lighthouseResult"]
    audits = lighthouse.get("audits", {})
    perf = (lighthouse.get("categories") or {}).get("performance") or {}
    score = perf.get("score")
    if score is None:
        raise PageSpeedError(f"PageSpeed did not return a performance score for {requested_url}.")

    def num(audit_id: str) -> float | None:
        return (audits.get(audit_id) or {}).get("numericValue")

    lcp, cls, fcp, tbt = (
        num("largest-contentful-paint"),
        num("cumulative-layout-shift"),
        num("first-contentful-paint"),
        num("total-blocking-time"),
    )
    field = _field_data(data)

    # Lab tests cannot measure INP (it needs real user taps), so use real-user INP
    # when Google has it and fall back to lab Total Blocking Time otherwise.
    if field and field.get("inp_ms") is not None:
        responsiveness = {
            "metric": "INP",
            "value_ms": field["inp_ms"],
            "display": fmt_ms(field["inp_ms"]),
            "rating": rate("INP", field["inp_ms"]),
            "source": f"real users, {field['source']}",
        }
    else:
        responsiveness = {
            "metric": "TBT",
            "value_ms": round(tbt) if tbt is not None else None,
            "display": fmt_ms(tbt),
            "rating": rate("TBT", tbt),
            "source": "lab test (INP unavailable: not enough real-user data)",
        }

    return {
        "requested_url": requested_url,
        "final_url": lighthouse.get("finalDisplayedUrl") or lighthouse.get("finalUrl") or data.get("id"),
        "strategy": strategy,
        "performance_score": round(score * 100),
        "lcp": {"value_ms": round(lcp) if lcp is not None else None, "display": fmt_ms(lcp), "rating": rate("LCP", lcp)},
        "cls": {"value": round(cls, 3) if cls is not None else None, "display": f"{cls:.2f}" if cls is not None else "n/a", "rating": rate("CLS", cls)},
        "responsiveness": responsiveness,
        "fcp": {"value_ms": round(fcp) if fcp is not None else None, "display": fmt_ms(fcp), "rating": rate("FCP", fcp)},
        "field_data": field,
        "lighthouse_version": lighthouse.get("lighthouseVersion"),
        "tested_at": data.get("analysisUTCTimestamp") or datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Opportunities
# ---------------------------------------------------------------------------

PLAIN_ENGLISH = {
    "render-blocking-insight": "Some files (usually stylesheets, fonts or scripts) must finish downloading before the page can show anything. Loading them later, or inlining the essential parts, lets visitors see content sooner.",
    "image-delivery-insight": "Images are bigger than they need to be. Compressing them, using modern formats like WebP or AVIF, and sizing them for the screen makes pages load faster, especially on phones.",
    "cache-insight": "Files are not kept on visitors' devices for long, so returning visitors download them again. Longer cache settings make repeat visits faster.",
    "document-latency-insight": "The server is slow to send the first part of the page, or the page goes through redirects. Faster hosting, server caching or removing redirects helps everything else start sooner.",
    "network-dependency-tree-insight": "The page loads files in a chain, where one file has to arrive before the next is even requested. Shortening these chains gets important content on screen sooner.",
    "lcp-discovery-insight": "The browser finds the main image (the biggest thing on screen) late. Telling the browser about it earlier makes the page look ready sooner.",
    "lcp-breakdown-insight": "The largest piece of content on screen takes a while to appear. This shows which stage (server, download or drawing) is causing the delay.",
    "font-display-insight": "Text can be invisible while custom fonts download. Showing a fallback font first means visitors can start reading straight away.",
    "legacy-javascript-insight": "The site sends extra code to support very old browsers. Dropping it makes scripts smaller and faster.",
    "duplicated-javascript-insight": "The same code is downloaded more than once. Removing the duplicates means less to download.",
    "third-parties-insight": "Outside services (chat widgets, analytics, video embeds, ads) are slowing the page. Load them later, or remove the ones you do not need.",
    "dom-size-insight": "The page is built from a very large number of elements, which makes it slower to draw and slower to respond to taps.",
    "forced-reflow-insight": "Scripts make the browser recalculate the page layout over and over, which can make the page feel sluggish.",
    "cls-culprits-insight": "Things on the page jump around while it loads (often images, ads or banners without a reserved space). This annoys visitors and causes mis-taps.",
    "viewport-insight": "The page is not set up properly for mobile screens, which can delay responses to taps.",
    "inp-breakdown-insight": "The page is slow to react after a tap or click. This shows which part of the response is slow.",
    "render-blocking-resources": "Some files must finish downloading before the page can show anything. Loading them later lets visitors see content sooner.",
    "uses-optimized-images": "Images could be compressed further without visible loss of quality.",
    "modern-image-formats": "Images could use modern formats like WebP or AVIF, which are much smaller.",
    "uses-responsive-images": "Images are larger than the space they are shown in, so phones download more than they need.",
    "offscreen-images": "Images further down the page load straight away. Loading them only when visitors scroll to them speeds up the first view.",
    "uses-long-cache-ttl": "Files are not kept on visitors' devices for long, so returning visitors download them again.",
    "server-response-time": "The server takes a long time to start sending the page. Better hosting or server-side caching would help.",
    "redirects": "The page goes through one or more redirects before loading, and each one adds delay.",
    "unused-javascript": "Visitors download code that this page never uses. Removing it, or loading it only when needed, saves time.",
    "unused-css-rules": "Visitors download styling rules that this page never uses.",
    "unminified-css": "Style files contain extra spaces and comments. Minifying them makes them smaller.",
    "unminified-javascript": "Script files contain extra spaces and comments. Minifying them makes them smaller.",
    "uses-text-compression": "Text files are sent uncompressed. Turning on compression (gzip or Brotli) on the server shrinks them a lot.",
    "bootup-time": "The browser spends a long time running scripts, which delays the page becoming usable.",
    "mainthread-work-breakdown": "The browser is busy for a long time doing work for this page, which delays responses to visitors.",
    "long-tasks": "Some scripts run for a long time without a break, which freezes the page briefly.",
    "total-byte-weight": "The page is heavy overall. Less data means faster loading, especially on mobile connections.",
    "unsized-images": "Images have no set width and height, so the page jumps around as they load.",
    "layout-shifts": "Things on the page move around while it loads, which annoys visitors and causes mis-taps.",
    "non-composited-animations": "Some animations are expensive for the browser to run and can cause stutter.",
    "font-display": "Text can be invisible while custom fonts download. Showing a fallback font first fixes this.",
    "prioritize-lcp-image": "The main image is not marked as important, so the browser loads it later than it should.",
    "critical-request-chains": "The page loads files in a chain, where one file has to arrive before the next is requested.",
    "third-party-summary": "Outside services (chat widgets, analytics, embeds, ads) are slowing the page.",
    "dom-size": "The page is built from a very large number of elements, which makes it slower to draw.",
    "legacy-javascript": "The site sends extra code to support very old browsers.",
    "duplicated-javascript": "The same code is downloaded more than once.",
}

SKIP_MODES = {"notApplicable", "manual", "error"}

# Cache audits only help repeat visits. Lighthouse lab runs start with an empty cache, so a
# cache fix cannot change lab load time. Lighthouse 13 still attaches LCP/FCP numbers to
# cache-insight's metricSavings (10.5 s LCP for nike.com), so those are ignored and only
# the bytes are reported.
REPEAT_VISIT_AUDITS = {"cache-insight", "uses-long-cache-ttl"}

# Time metrics in ranking priority order, with a plain-English label for each.
TIME_METRICS = {
    "LCP": "Largest Contentful Paint: main content appears",
    "FCP": "First Contentful Paint: first content appears",
    "TBT": "Total Blocking Time: page is frozen while loading",
}
FALLBACK_TIME_LABEL = "page load (Lighthouse overall estimate, metric not specified)"
# Tie-break order when two items save the same amount of time.
RANK_PRIORITY = ["LCP", "FCP", "TBT", "load"]

OVERLAP_NOTE = (
    "Savings are Lighthouse lab estimates for one first visit on a simulated slow phone. "
    "Fixes overlap, so their savings should not be added together."
)


def _fallback_description(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "")
    text = re.sub(r"\s*Learn (more|how)[^.]*\.?", "", text)
    return clean_text(text).strip()


def _time_saved_ms(audit: dict[str, Any]) -> dict[str, float]:
    """Milliseconds saved per metric, read only from Lighthouse time fields (never from bytes).

    Uses metricSavings LCP, FCP and TBT. Falls back to details.overallSavingsMs (stored under
    the key "load") only when metricSavings has no time value at all.
    """
    metric_savings = audit.get("metricSavings") or {}
    saved = {m: float(metric_savings[m]) for m in TIME_METRICS if (metric_savings.get(m) or 0) > 0}
    if not saved:
        overall = (audit.get("details") or {}).get("overallSavingsMs") or 0
        if overall > 0:
            saved["load"] = float(overall)
    return saved


def _bytes_saved(audit: dict[str, Any]) -> float:
    """Bytes saved: overallSavingsBytes, else debugData.wastedBytes, else the sum of item wastedBytes.

    debugData is preferred over summing items because some insights (for example duplicated
    JavaScript) repeat bytes across sub-items, which would double count.
    """
    details = audit.get("details") or {}
    if isinstance(details.get("overallSavingsBytes"), (int, float)):
        return float(details["overallSavingsBytes"])
    debug = details.get("debugData") or {}
    if isinstance(debug.get("wastedBytes"), (int, float)):
        return float(debug["wastedBytes"])
    items = details.get("items")
    if isinstance(items, list):
        return float(
            sum(i["wastedBytes"] for i in items if isinstance(i, dict) and isinstance(i.get("wastedBytes"), (int, float)))
        )
    return 0.0


def _time_impact(time_ms: dict[str, float], shift: float) -> str:
    biggest = max(time_ms.values(), default=0)
    if biggest >= 1000 or shift >= 0.1:
        return "high"
    if biggest >= 300 or shift >= 0.05:
        return "medium"
    return "low"


def _data_impact(size: float) -> str:
    if size >= 1024 * 1024:
        return "high"
    if size >= 250 * 1024:
        return "medium"
    return "low"


def extract_opportunities(data: dict[str, Any], limit: int) -> dict[str, list[dict[str, Any]]]:
    """Split Lighthouse findings into time-saving fixes and data-only (byte) fixes.

    "top_fixes" are ranked by each item's single largest time saving across metricSavings
    LCP, FCP and TBT (overallSavingsMs is used only when metricSavings has no time values).
    Ties go to LCP, then FCP, then TBT. Items with only a layout-shift saving, or no
    quantified saving, follow. "also_worth_fixing"
    holds cache and other byte-only items, ranked by bytes. Bytes are never converted to time.
    """
    lighthouse = data["lighthouseResult"]
    audits = lighthouse.get("audits", {})
    refs = ((lighthouse.get("categories") or {}).get("performance") or {}).get("auditRefs") or []

    time_fixes, data_fixes = [], []
    for ref in refs:
        if ref.get("group") == "metrics":
            continue
        audit_id = ref.get("id")
        audit = audits.get(audit_id) or {}
        if not audit or audit.get("scoreDisplayMode") in SKIP_MODES:
            continue
        score = audit.get("score")
        # Lighthouse treats 0.9 and above as passed; their "savings" are just totals.
        if score is not None and score >= 0.9:
            continue

        repeat_visit = audit_id in REPEAT_VISIT_AUDITS
        time_ms = {} if repeat_visit else _time_saved_ms(audit)
        size = _bytes_saved(audit)
        shift = float((audit.get("metricSavings") or {}).get("CLS") or 0)
        failing = score is not None and audit.get("scoreDisplayMode") != "informative"
        if not time_ms and size <= 0 and shift <= 0 and not failing:
            continue

        base = {
            "id": audit_id,
            "title": clean_text(audit.get("title", audit_id)),
            "plain_english": PLAIN_ENGLISH.get(audit_id) or _fallback_description(audit.get("description", "")),
            "lighthouse_score": score,
        }

        if not time_ms and shift <= 0 and size > 0:
            improves = "repeat visits" if repeat_visit else "data use"
            suffix = "less to download on repeat visits" if repeat_visit else "less data to download"
            data_fixes.append(
                {
                    **base,
                    "improves": improves,
                    "saving_unit": "bytes",
                    "data_saving_bytes": round(size),
                    "estimated_saving": f"{fmt_data(size)} {suffix}",
                    "impact": _data_impact(size),
                }
            )
            continue

        parts = []
        for key, ms in time_ms.items():
            label = TIME_METRICS.get(key, FALLBACK_TIME_LABEL)
            verb = "less" if key == "TBT" else "sooner"
            parts.append(f"{key if key != 'load' else 'Load'} ({label}): about {fmt_ms(ms)} {verb}")
        if shift > 0:
            parts.append(f"CLS (Cumulative Layout Shift: page jumping around): reduced by {shift:.2f}")

        if time_ms:
            unit = "seconds"
        elif shift > 0:
            unit = "layout shift score"
        else:
            unit = None

        # Primary metric: the largest time saving; on a tie, the earlier metric in
        # RANK_PRIORITY wins (LCP, then FCP, then TBT, then the overallSavingsMs fallback).
        primary = max(time_ms, key=lambda k: (time_ms[k], -RANK_PRIORITY.index(k))) if time_ms else None

        time_fixes.append(
            {
                **base,
                "primary_metric": primary,
                "improves": [k for k in time_ms] + (["CLS"] if shift > 0 else []),
                "saving_unit": unit,
                "time_savings_seconds": {k: round(v / 1000, 2) for k, v in time_ms.items()},
                "cls_saving": round(shift, 3) if shift > 0 else None,
                "estimated_saving": "; ".join(parts) if parts else "not quantified by Lighthouse",
                "also_saves_data": fmt_data(size) if size > 0 else None,
                "impact": _time_impact(time_ms, shift),
                # Largest single time saving first; ties go to LCP, then FCP, then TBT.
                # Items with no time saving follow, ordered by layout shift reduction.
                "_rank": (
                    time_ms[primary] if primary else 0,
                    -RANK_PRIORITY.index(primary) if primary else -len(RANK_PRIORITY),
                    shift,
                ),
            }
        )

    time_fixes.sort(key=lambda o: o["_rank"], reverse=True)
    for i, fix in enumerate(time_fixes, 1):
        del fix["_rank"]
        fix["rank"] = i
    data_fixes.sort(key=lambda o: o["data_saving_bytes"], reverse=True)
    return {"top_fixes": time_fixes[:limit], "also_worth_fixing": data_fixes[:limit]}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


async def _run(url: str, strategy: str) -> dict[str, Any]:
    url = normalize_url(url)
    strategy = normalize_strategy(strategy)
    data = await _fetch_pagespeed(url, strategy)
    return extract_metrics(data, url, strategy)


@mcp.tool()
async def run_pagespeed(url: str, strategy: str = "mobile") -> dict[str, Any]:
    """Run a Google PageSpeed Insights (Lighthouse) performance test on one URL.

    Returns the performance score (0 to 100), Largest Contentful Paint, Cumulative Layout Shift,
    Interaction to Next Paint (from real users; falls back to lab Total Blocking Time when Google
    has no real-user data), First Contentful Paint, and the final URL tested after redirects.
    Takes 30 to 90 seconds.

    Args:
        url: Page to test, for example https://example.com. https:// is added if missing.
        strategy: "mobile" (default) or "desktop".
    """
    try:
        return await _run(url, strategy)
    except PageSpeedError as exc:
        raise ToolError(str(exc)) from None


@mcp.tool()
async def compare_urls(urls: list[str], strategy: str = "mobile") -> str:
    """Test several URLs with PageSpeed Insights and return a markdown table sorted by score.

    URLs are tested one at a time with a 5 second pause between calls, so allow about
    40 to 90 seconds per URL. URLs that fail are listed at the bottom with the reason.

    Args:
        urls: Up to 10 page URLs to compare.
        strategy: "mobile" (default) or "desktop".
    """
    try:
        strategy = normalize_strategy(strategy)
    except PageSpeedError as exc:
        raise ToolError(str(exc)) from None
    urls = [u for u in dict.fromkeys(u.strip() for u in (urls or [])) if u]
    if not urls:
        raise ToolError("No URLs were given to compare.")
    if len(urls) > MAX_COMPARE_URLS:
        raise ToolError(f"Too many URLs ({len(urls)}). Compare at most {MAX_COMPARE_URLS} at a time.")

    results, failures = [], []
    for url in urls:
        try:
            results.append(await _run(url, strategy))
        except PageSpeedError as exc:
            failures.append((url, str(exc)))

    results.sort(key=lambda r: r["performance_score"], reverse=True)
    resp_label = "INP / TBT"
    lines = [
        f"PageSpeed comparison ({strategy})",
        "",
        f"| Rank | URL | Score | LCP | CLS | {resp_label} | FCP |",
        "|---:|---|---:|---|---|---|---|",
    ]
    for i, r in enumerate(results, 1):
        resp = r["responsiveness"]
        lines.append(
            f"| {i} | {r['final_url']} | {r['performance_score']} | {r['lcp']['display']} | "
            f"{r['cls']['display']} | {resp['metric']} {resp['display']} | {r['fcp']['display']} |"
        )
    for url, reason in failures:
        lines.append(f"| - | {url} | error | - | - | - | - |")
    if failures:
        lines.append("")
        lines.append("Errors:")
        lines.extend(f"- {url}: {reason}" for url, reason in failures)
    lines.append("")
    lines.append("INP comes from real-user data when available; otherwise lab Total Blocking Time (TBT) is shown.")
    return "\n".join(lines)


@mcp.tool()
async def top_opportunities(url: str, strategy: str = "mobile", limit: int = 5) -> dict[str, Any]:
    """List the Lighthouse fixes with the largest estimated time savings for one URL.

    Returns two lists:
      - top_fixes: ranked by each item's largest single time saving across LCP, FCP and TBT
        (ties: LCP, then FCP, then TBT). Each item names its primary_metric and every metric it
        improves, with savings in seconds (saving_unit "seconds"), or a layout shift reduction
        (saving_unit "layout shift score").
      - also_worth_fixing: cache-lifetime and other byte-only items that help repeat visits or
        data use, with savings in KB or MB (saving_unit "bytes"). These never carry a time saving,
        because lab tests use an empty cache.
    Each item has a plain-English explanation and an impact rating (high, medium, low).
    Fixes overlap, so savings should not be added together. Reuses a recent run_pagespeed
    result for the same URL and strategy when available.

    Args:
        url: Page to analyse.
        strategy: "mobile" (default) or "desktop".
        limit: Maximum number of items in each list (1 to 20, default 5).
    """
    try:
        norm_url = normalize_url(url)
        strategy = normalize_strategy(strategy)
        limit = max(1, min(int(limit), 20))
        data = await _fetch_pagespeed(norm_url, strategy)
        metrics = extract_metrics(data, norm_url, strategy)
        found = extract_opportunities(data, limit)
    except PageSpeedError as exc:
        raise ToolError(str(exc)) from None
    nothing = not found["top_fixes"] and not found["also_worth_fixing"]
    return {
        "final_url": metrics["final_url"],
        "strategy": strategy,
        "performance_score": metrics["performance_score"],
        "top_fixes": found["top_fixes"],
        "also_worth_fixing": found["also_worth_fixing"],
        "note": "No significant opportunities found. This page is already well optimised." if nothing else OVERLAP_NOTE,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
