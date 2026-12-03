---
name: hotel-seo-lite
description: MetaHotels hotel SEO base. Use when the user runs /hotel-seo-lite (init, init --check, crawl <domain>), wants this machine set up or health-checked for hotel SEO work, wants a hotel website crawled with LibreCrawl, or wants data from Search Console, GA4, Keyword Planner, Bing Webmaster, Serper rankings, nearby places, Google Business Profile, or a read from a hotel site's WordPress MCP.
---

# hotel-seo-lite

Lean base of the MetaHotels hotel-seo plugin: setup, crawl, and the API handlers. No audits, agents or reports yet.
Page speed / Core Web Vitals optimisation is out of scope for this plugin (metahotels-optimize covers it).

## Commands

| Command | What happens |
|---|---|
| `/hotel-seo-lite init` | One-time setup on this machine (CLI or desktop Code tab). Safe to re-run. |
| `/hotel-seo-lite init --check` | Health check: install, Google sign-in, API keys, sites.csv. Touches no website. |
| `/hotel-seo-lite crawl <domain>` | Full LibreCrawl crawl of the site into `<domain>/crawl-<date>/`. |
| `/hotel-seo-lite initiate-seo <domain>` | Crawl, confirm the hotels, then pull and save every data source into `<domain>/snapshot-<date>/` for later steps. |

No argument: ask what they want. Any other request: use the tools below directly.

## /hotel-seo-lite init

Needs a shell (CLI or Code tab). In desktop chat run `health_check` and tell the user to run init from Claude Code.
The plugin root is two folders above this skill (`<plugin>/skills/hotel-seo-lite` → `<plugin>`).

1. **uv.** If `uv --version` fails: Windows `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`,
   macOS `curl -LsSf https://astral.sh/uv/install.sh | sh`; then use the full path it prints.
2. **Install:** `uv run --quiet --project "<plugin>/server" python "<plugin>/setup/init.py" --skip-google` (timeout 10 min;
   `PYTHONUTF8=1` on Windows): LibreCrawl (127.0.0.1:5057), Chromium, the desktop-app copy and the skill zip. If it
   says files are in use, ask the user to quit the Claude desktop app completely (tray icon → Quit) and run it again.
3. **Google sign-in** (GA4, Search Console read-only, Keyword Planner, Business Profile): `uv run --quiet
   --project "<plugin>/server" hotel-seo-ads-login --manager 437-179-3247`, then start `uv run --quiet --project
   "<plugin>/server" hotel-seo-auth` in the background. The user signs in as **metahotels.m@gmail.com** and allows
   everything (unverified app: Advanced → Go to MetaHotels SEO). `--no-browser` prints the link instead. Relay any
   `MISSING PERMISSIONS` line (run again, tick every box) and each `BUSINESS PROFILE <API>: not working` line with
   the enable link it prints. `gbp_api_check` repeats that test any time.
4. **API keys** go in the work folder's `.env`; the user adds them. Never read, print or type a key.
   - `MOZ_API=` — moz.com API, free plan.
   - `GEOAPIFY_KEY=` — myprojects.geoapify.com, free (`nearby_places`).
   - `SERPER_API=` — serper.dev (`serp_check`).
   - Per machine instead: `! uv run --quiet --project "<plugin>/server" hotel-seo-key-login moz|geoapify|serper`.
5. **Optional:** Bing Webmaster (`! uv run --quiet --project "<plugin>/server" hotel-seo-bing-login`).
6. **sites.csv:** the exported site sheet saved as `sites.csv` in the work folder root (columns Website Name, App name,
   User name, App Password, Content endpoint). `sites_csv_status` shows incomplete rows by name.
7. **Check:** step 2's command with `--check`, then `health_check`. Tell the user what was set up; `/mcp` reconnects
   hotel-seo-lite-gsc / -ga4 after the sign-in.

Init never touches a website. Never commit, print or paste token files, keys or passwords.

## /hotel-seo-lite crawl <domain>

1. Normalise the domain (no scheme, no `www.`).
2. `crawl_site("https://<domain>/", "<domain>/crawl-<YYYY-MM-DD>")`. Crawls take 10–30 min: while `state` is
   `running`, call `job_status(job_id)`. If the MCP server restarted, `list_crawls` + `export_crawl` recover it.
   Use `js=true` only if the plain crawl misses content.
3. Report: URL count, status codes, and the path to `overview.md`. Read details with `read_crawl_file`.

## /hotel-seo-lite initiate-seo <domain>

Collects everything once and saves it; later steps (audit, agents) read the snapshot, never the live APIs.
Data only: no analysis, findings or advice in this command.

1. **Folder.** Normalise the domain (no scheme, no `www.`); work in `<domain>/`.
2. **Crawl:** `crawl_site("https://<domain>/", "<domain>/crawl-<YYYY-MM-DD>")`; `job_status` until done (10–30 min).
3. **Hotels:** `detect_hotels(crawl_dir)`. Show the user the proposed hotels (name, paths, city) in one message and
   ask them to confirm or correct, plus each hotel's country. Then `save_group("<domain>", {name, site:
   "https://<domain>/"}, hotels)`. Leave Search Console / GA4 properties empty unless the user names them: the next
   step finds them by the domain. Then `partition_crawl(crawl_dir, "<domain>")`.
4. **Collect:** `collect_snapshot("<domain>", crawl_dir)`; `job_status` until done (5–20 min). If several Business
   Profiles match a hotel, the manifest says so: ask the user which one, `gbp_link`, then run `collect_snapshot` again.
5. **Finish:** the manifest path, what was collected per hotel, and every skipped or failed source with its reason
   in plain words (e.g. "Bing: not set up", "Business Profile: not managed by this account"). Serper rankings are never pulled here (paid
   credits); offer `serp_check` only if the user asks for exact rankings.

Snapshot layout (`<domain>/snapshot-<date>/`; a group site has `hotels/<slug>/` per hotel and `site/` for site-wide):
`gsc/` `ga4/` `gbp/` `places/` `keywords/` per hotel, `index/` `bing/` site-wide, `manifest.json`.
The crawl stays in `<domain>/crawl-<date>/`, and the manifest points to it.

## Tools (hotel-seo-lite-tools MCP server)

- **Snapshot:** `collect_snapshot`.

- **Setup / crawl:** `health_check`, `crawl_site`, `job_status`, `list_crawls`, `export_crawl`, `read_crawl_file`,
  `custom_search` (count terms across every crawled page), `librecrawl_control`.
- **Hotels on a site:** `detect_hotels`, `save_group` (writes `<domain>/site.json`), `partition_crawl`.
- **Google:** `index_status` (URL Inspection), `keyword_ideas`, `keyword_volumes`; Search Console queries and GA4
  reports come from the separate **hotel-seo-lite-gsc** and **hotel-seo-lite-ga4** servers.
- **Other APIs:** `bing_report`, `serp_check` (call with `confirm=false` first, show the credit count, then
  `confirm=true`), `geo_lookup`, `nearby_places`.
- **Business Profile:** `gbp_locations`, `gbp_link`, `gbp_api_check`, `gbp_report`, `gbp_amenities`, `gbp_photos`,
  `gbp_history`, `gbp_reviews_pending`, `gbp_review_drafts_check`, `gbp_review_sheet_import`, `gbp_propose`,
  `gbp_apply`. Changes: `gbp_propose` sends nothing; show its preview word for word, and call `gbp_apply` only after
  the user approves that change id in a later message.
- **Site WordPress MCP:** `sites_csv_status`, `site_mcp_status`, `site_mcp_read` (read tools only).
