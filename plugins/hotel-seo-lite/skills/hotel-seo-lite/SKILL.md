---
name: hotel-seo-lite
description: MetaHotels hotel SEO base. Use when the user runs /hotel-seo-lite (init, crawl, initiate-seo, site, keywords, on-page, gbp optimize, gbp reviews, report, guide, help), asks how to use the plugin or what to run next, wants this machine set up or health-checked, a hotel site crawled, its hotels, languages and source markets set up or corrected, keyword research per hotel and market (keyword map, PDF and spreadsheet), page titles, meta descriptions or image alt text checked, rewritten in every language, approved and written through the site's WordPress MCP, a hotel's Google Business Profile scored and improved with a proposal to approve, Google review replies drafted in each guest's language or a review insights summary, a final report for the hotel, or data from Search Console, GA4, Keyword Planner, Bing, Serper, nearby places, Business Profile or a site's WordPress MCP.
---

# hotel-seo-lite

Lean base of the MetaHotels hotel-seo plugin: setup, crawl, site set-up per hotel and language, and the API
handlers. No audits or agents yet. Page speed / Core Web Vitals optimisation is out of scope for this
plugin (metahotels-optimize covers it).

## Commands

Read `references/<command>.md` before running a command, and follow it step by step.

| Command | What happens | Read first |
|---|---|---|
| `/hotel-seo-lite init` | One-time setup on this machine (CLI or desktop Code tab). Safe to re-run. | `references/init.md` |
| `/hotel-seo-lite init --check` | Health check: install, Google sign-in, API keys, sites.csv. Touches no website. | `references/init.md` |
| `/hotel-seo-lite crawl <domain>` | Full LibreCrawl crawl of the site into `<domain>/crawl-<date>/`. | `references/crawl.md` |
| `/hotel-seo-lite initiate-seo <domain>` | Crawl, detect languages and hotels, confirm them and their source markets with the user, then save every data source per hotel × language into `<domain>/snapshot-<date>/`. | `references/initiate-seo.md` |
| `/hotel-seo-lite site <domain>` | Show the saved site (hotels, languages, paths, markets) as a table and apply corrections. | `references/site.md` |
| `/hotel-seo-lite keywords <domain> [--hotel <slug>] [--market <lang-CC>] [--serp] [--refresh]` | Keyword research per hotel × source market in the market's language: seeds, Keyword Planner, labels, scores, keyword → page map, tracked set; a PDF per hotel (+ group summary), an XLSX and `keyword-research.json` in `<domain>/keyword-research-<date>/`. | `references/keywords.md` |
| `/hotel-seo-lite on-page <activity> <domain> [check\|propose\|apply <change-id>\|verify [<batch-id>]\|undo <batch-id>] [--hotel <slug>] [--lang <code>] [--pages <prefix>]` | On-page work per hotel × language (activities `titles`: titles and meta descriptions; `alt-text`: image descriptions; `schema`: structured data; `hreflang`: language setup; `indexing`: what Google indexes; `internal-links`: links between pages; `headings`: H1 to H6; `rooms`: room pages; `faq`: questions guests ask; `location`: getting here and nearby; `freshness`: out-of-date text; `nap`: name, address, phone; `booking`: the path to booking; `redirections`: broken addresses and bad redirects): check, draft every language of a page together, propose (PDF + XLSX), apply only after the user's approval in a later message, verify on the public page, undo. | `references/on-page.md`, then `references/on-page-<activity>.md` |
| `/seo-checklist` | Opens the side panel with each site's checklist: open tasks per activity, tick boxes. | `references/on-page.md` |
| `/hotel-seo-lite on-page status <domain>` | Per hotel × language: last checks, open problems, changes proposed / applied / live, and how many main searches are in their page's title. | `references/on-page.md` |
| `/hotel-seo-lite gbp optimize <domain> [check\|propose\|apply <change-id>\|verify] [--hotel <slug>]` | Business Profile per linked hotel: a 10-area scorecard, then a proposal (website link with UTM, description, categories, amenities, reservations link, photos from the hotel's own site, a 4-week post plan) as "Business Profile Proposal" PDF + XLSX; locked fields become manual tasks; apply all or some rows after approval in a later message; verify the next day and after 7 days. | `references/gbp-optimize.md` |
| `/hotel-seo-lite gbp reviews <domain> [draft\|sheet\|import <xlsx>\|propose\|apply <change-id>\|insights] [--hotel <slug>] [--since <days>] [--stars 1-5]` | Google review replies in each guest's language and dialect, signed off per hotel, linted; a Review Replies sheet for the hotel; proposals with needs-manager replies kept apart; sending after approval in a later message; "Review Insights" PDF + XLSX with hand-offs. | `references/gbp-reviews.md` |
| `/hotel-seo-lite report <domain> [--hotel <slug>]` | The final report for the hotel from the saved results: changes made and seen live, problems still open and who fixes them, keywords, Business Profile, reviews, proposals waiting (out-of-date ones marked), what was not checked. "SEO Report" PDF + XLSX. Read only. | `references/report.md` |
| `/hotel-seo-lite guide [<command> \| <question>]` (also `help`) | How to use the plugin: what each command does, the usual order, how approvals work, and where each site in the work folder is up to. Read only. | `references/guide.md` |

No argument: follow `references/guide.md` part 1 (the overview and where each site is up to), then ask what they
want. Any other request: use the tools below directly.

## Shared rules

- The user is not an SEO specialist: plain English, short sentences, no jargon without a word on what it means.
- A site is a **single hotel** (the whole domain) or a **group** (hotels as sections of one domain). Each hotel is
  tracked **per language** (`/ar/`, `/ru/`... subfolders) and has **source markets** (country + language its guests
  search from). `<domain>/site.json` holds all of it; `group.load` reads older `site.json` / `group.json` too.
- Long tools (crawl, snapshot, URL inspection, Serper) run as background jobs: call `job_status` while `state` is
  `running`.
- Never read, print or type a key, token or password; never commit token files, keys or sites.csv.
- Paid calls (Serper) only after the user agreed to the credit count.
- Website changes only through `onpage_apply`, after `onpage_approve` recorded the user's approval from a later
  message (quoted). Never approve in the same turn as a proposal.
- Data-collecting commands report data and skipped sources only, with no findings or advice.

## Tools (hotel-seo-lite-tools MCP server)

- **Setup / crawl:** `health_check`, `crawl_site`, `job_status`, `list_crawls`, `export_crawl`, `read_crawl_file`,
  `custom_search` (count terms across every crawled page), `librecrawl_control`.
- **Site set-up:** `detect_languages` (languages, plugin, translation clusters), `detect_hotels` (hotels with paths
  per language and proposed markets), `save_group` (writes `<domain>/site.json` v2), `partition_crawl` (hotel,
  language, cluster and page type per page: `pages.csv`), `edit_site` (show / correct site.json).
- **Snapshot:** `collect_snapshot`.
- **Keywords:** `keyword_markets`, `keyword_sources`, `save_keyword_seeds`, `wordstat_plan` and `wordstat_import`
  (`ru-RU` only: Yandex results), `keyword_expand` (background job, cached 30 days per market), `keyword_candidates`, `save_keyword_labels`, `keyword_serp_check` (`confirm=false`
  first), `keyword_score`, `build_keyword_map`, `save_keyword_map_edits`, `save_tracked_keywords`,
  `build_keyword_document`.
- **On-page:** `onpage_capabilities`, `onpage_check` (job), `onpage_worklist`, `save_onpage_drafts`,
  `onpage_image` (alt-text: download an image to look at), `onpage_propose`, `onpage_approve` (only after the user's approval message), `onpage_apply` (job,
  `confirm=<change id>`), `onpage_verify` (job), `onpage_undo` (job, `confirm=<batch id>`), `onpage_document`,
  `onpage_status`.
- **Checklist:** `todo_list` (the site's open tasks by activity, also shown in the SEO checklist side panel),
  `todo_tick` (tick a Chrome task once it is done and checked on the page).
- **Report:** `site_report` (the final report; reads saved files only).
- **Google:** `index_status` (URL Inspection), `keyword_ideas`, `keyword_volumes`; Search Console queries and GA4
  reports come from the separate **hotel-seo-lite-gsc** and **hotel-seo-lite-ga4** servers.
- **Other APIs:** `bing_report`, `serp_check` (call with `confirm=false` first, show the credit count, then
  `confirm=true`), `geo_lookup`, `nearby_places`.
- **Business Profile:** `gbp_locations`, `gbp_link`, `gbp_api_check`, `gbp_report`, `gbp_amenities`, `gbp_photos`,
  `gbp_history`, `gbp_propose`, `gbp_change_subset` (approval of some rows: a new signed change file), `gbp_apply`.
  Optimize: `gbp_optimize_check` (job), `gbp_optimize_worklist`, `gbp_optimize_photo` (download a site photo to look
  at), `gbp_optimize_save_draft`, `gbp_optimize_propose`, `gbp_optimize_propose_post`, `gbp_optimize_verify`.
  Reviews: `gbp_reviews_pending`, `gbp_review_drafts_check`, `gbp_review_sheet`, `gbp_review_sheet_import`,
  `gbp_reviews_propose`, `gbp_review_insights`, `gbp_review_insights_save`, `gbp_review_insights_render`.
  Changes: proposals send nothing; show each preview word for word, and call `gbp_apply` only after the user
  approves that change id in a later message. needs-manager review replies are never part of an approval of "all".
- **Site WordPress MCP:** `sites_csv_status`, `site_mcp_status`, `site_mcp_read` (read tools only; writes go only
  through `onpage_apply`).
