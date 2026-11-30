# pagespeed-mcp

An MCP server that gives Claude Code direct access to Google PageSpeed Insights. Ask Claude how fast a site is, compare it with competitors, or get a ranked list of fixes, and it runs real Lighthouse audits through the PageSpeed Insights v5 API.

It also ships a `/site-audit` slash command that writes a full report, with a plain-English summary a business owner can read, to `reports/`.

## What it does

The server exposes three tools:

| Tool | What it returns |
|---|---|
| `run_pagespeed(url, strategy="mobile")` | Performance score (0 to 100), Largest Contentful Paint (LCP), Cumulative Layout Shift (CLS), Interaction to Next Paint (INP, from real-user data) or Total Blocking Time (TBT) when INP is unavailable, First Contentful Paint (FCP), and the final URL tested after redirects. Each metric includes a good / needs improvement / poor rating. |
| `compare_urls(urls, strategy="mobile")` | Tests up to 10 URLs and returns a markdown table sorted by score. URLs that fail are listed with the reason. |
| `top_opportunities(url, strategy="mobile", limit=5)` | Two lists. `top_fixes`: Lighthouse fixes ranked by their largest single estimated time saving across LCP, FCP and TBT (ties go to LCP, then FCP, then TBT), each naming the metrics it improves, with savings in seconds. `also_worth_fixing`: cache-lifetime and other data-only fixes, with savings in KB or MB (these help repeat visits and data use, not first-visit load time). Every item has a plain-English explanation and a high / medium / low impact rating. |

Behaviour worth knowing:

- **Rate limited.** The server waits 5 seconds between consecutive PageSpeed API calls, including between URLs in `compare_urls`.
- **Slow by nature.** Each audit takes 30 to 90 seconds. The request timeout is 180 seconds.
- **Cached.** Results are cached in memory for 15 minutes per URL and strategy, so `top_opportunities` right after `run_pagespeed` on the same URL does not repeat the audit.
- **Clear errors.** Bad URLs, unreachable sites, timeouts, quota limits and key problems come back as readable error messages rather than crashes.
- **Key stays out of logs.** The API key is sent in a request header, never in the URL.

Built with the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (`mcp` 2.x, where FastMCP is now called `MCPServer`) and `httpx`.

## Setup (Windows PowerShell)

Requires Python 3.10 or newer.

```powershell
# 1. From the project folder, create and activate a virtual environment
cd path\to\pagespeed-mcp
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install requirements
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If activation is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call `.\.venv\Scripts\python.exe` directly.

### Get and set your API key

1. Create a key at <https://developers.google.com/speed/docs/insights/v5/get-started> (click "Get a Key"), or in the Google Cloud console enable the **PageSpeed Insights API** and create an API key.
2. Save it as a user environment variable so every new terminal (and Claude Code) can see it:

```powershell
[Environment]::SetEnvironmentVariable("PAGESPEED_API_KEY", "your-key-here", "User")

# Also set it for the current terminal session
$env:PAGESPEED_API_KEY = "your-key-here"
```

Close and reopen any terminals (and Claude Code) afterwards so they pick up the new variable.

## Register with Claude Code

From the project folder, register the server using the venv's Python and the absolute path to `server.py`:

```powershell
claude mcp add pagespeed -s local -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

- `-s local` makes it available in this project only, for you only. Use `-s user` to make it available in every project.
- The server reads `PAGESPEED_API_KEY` from the environment Claude Code was started in, so the key is not stored in any Claude config file.

Check it:

```powershell
claude mcp list
```

You should see `pagespeed: ... - Connected`. Start (or restart) Claude Code in this folder, then run `/mcp` inside Claude Code to confirm the three tools are listed.

## Example prompts

- "Run PageSpeed on https://example.com"
- "What is the desktop performance score for https://example.com?"
- "Compare https://example.com, https://competitor-a.com and https://competitor-b.com on mobile"
- "What are the top 3 things slowing down https://example.com on mobile? Explain them simply."
- "Does https://example.com pass Core Web Vitals?"

### Slash command

```
/site-audit https://example.com
/site-audit https://example.com https://competitor-a.com https://competitor-b.com
```

This runs mobile and desktop tests, finds the top fixes, compares against any extra URLs you pass (the Comparison section only appears when you pass some), and writes a new file `reports/<domain>-<YYYY-MM-DD>-<HHMM>.md` with real-visitor results, lab scores, fixes ranked by time saved, data-saving fixes, and a short summary for non-developers. The date and time come from the PageSpeed test timestamp, in UTC, so runs on the same day never overwrite each other. A full audit takes a few minutes. The `reports/` folder is git-ignored.

## Demo

![Demo](docs/demo.gif)

Running /site-audit on a live site: Claude calls the PageSpeed tools and writes a plain-English report.

[Sample report](examples/sample-report.md)

## Troubleshooting

| Problem | Fix |
|---|---|
| `PAGESPEED_API_KEY environment variable is not set` | Set the variable as shown above, then fully restart Claude Code so it inherits it. |
| `rejected the API key (HTTP 400/403)` | Check the key is correct and that the PageSpeed Insights API is enabled for its Google Cloud project. |
| `quota exceeded (HTTP 429)` | Wait a few minutes. The free quota is generous but not unlimited. |
| `FAILED_DOCUMENT_REQUEST` | The site could not be loaded by Google. Check the URL is public and spelled correctly. |
| Server shows as failed in `claude mcp list` | Run `.\.venv\Scripts\python.exe server.py` directly to see the error. It should start and wait silently; press Ctrl+C to stop. |
