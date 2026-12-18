# hotel-seo-lite

The lean MetaHotels hotel SEO plugin for Claude Code. Give it a hotel website, or a hotel group's website, and it:

- sets the site up once: its hotels, its languages, and the countries each hotel's guests search from;
- researches keywords per hotel and guest country, in that country's language;
- checks and rewrites page titles, meta descriptions and image descriptions in every language, and writes them
  to the site through its WordPress MCP;
- scores each hotel's Google Business Profile and proposes fixes;
- drafts replies to Google reviews in each guest's own language, and summarises what guests say each month.

**Nothing is written to a website or sent to Google until you approve that change in a later message.** Every
proposal comes as a PDF and a spreadsheet first.

Page speed is not part of this plugin (use metahotels-optimize). Full audits and the specialist agents are in
hotel-seo.

Not sure where to start? Type `/hotel-seo-lite guide`.

## Install (once per computer, Windows or macOS)

You need access to the private repo and a GitHub login on your computer (see "Before you start" in the
[repo README](../../README.md)).

1. In Claude Code (the terminal, or the Code tab of the Claude desktop app):
   ```
   /plugin marketplace add jyothisjoy/metahotels-claude-plugins
   /plugin install hotel-seo-lite@metahotels
   ```
   Then start a new Claude Code session.
2. Sign in to Google Drive as **metahotels.m@gmail.com**, find
   [`client_secret.json`](https://drive.google.com/drive/folders/1KgUScqtLb2-8ht4CLtHoTBrYLN0HJPUt) and download it. Keep it private
   there: do not share the file or its folder. `init` stops without it and
   never installs half a setup. Never send it by chat or email, or commit it.
3. Run `/hotel-seo-lite init` and say where you saved the file; it is copied to the right place. It installs what it needs (`uv`, which brings Python 3.11+, the LibreCrawl crawler,
   Chromium for the PDFs, the desktop-app setup) and walks you through one Google sign-in as
   **metahotels.m@gmail.com** (get the password from the team; never put it in this repo). The sign-in covers GA4,
   Search Console (read only), Keyword Planner (through the MetaHotels Manager Ads account 437-179-3247) and the
   Business Profile. Allow every box. It takes 5 to 10 minutes.
4. Add the API keys to the `.env` file in your work folder (you add them; Claude never reads or types them):
   - `MOZ_API=`: moz.com API, free plan.
   - `GEOAPIFY_KEY=`: myprojects.geoapify.com, free. Used for nearby places.
   - `SERPER_API=`: serper.dev. Exact Google positions. Paid per search, and only used after you agree to the
     credit count.
5. Site logins: export the team's site sheet as `sites.csv` into the work folder (columns Website Name, App name,
   User name, App Password, Content endpoint). It holds application passwords: never commit it.
6. Optional: Bing Webmaster (links, sitemaps and extra keyword ideas). Put `BING_WEBMASTER_API_KEY=` in `.env` (Bing
   Webmaster Tools, Settings, API access), or save it once per computer with `! uv run --quiet --project "<plugin>/server" hotel-seo-bing-login`.
7. Check: `/hotel-seo-lite init --check` shows what works and what is missing. After the Google sign-in, run `/mcp`
   so the Search Console and GA4 servers reconnect.

**The work folder** is the folder you start Claude in. Each site gets its own folder in it, named after the domain
(`nubian-hotels.com/`). In the desktop app it is `~/Documents/MetaHotels SEO`.

## Quick start

```
/hotel-seo-lite guide                                    what to run next, for every site in this folder
/hotel-seo-lite initiate-seo rosehotelsgroup.com         set the site up (asks you to confirm the hotels and markets)
/hotel-seo-lite site rosehotelsgroup.com                 show or correct the hotels, languages and markets
/hotel-seo-lite keywords rosehotelsgroup.com             keyword research per hotel and guest country
/hotel-seo-lite on-page titles rosehotelsgroup.com       titles and meta descriptions: check
/hotel-seo-lite on-page titles rosehotelsgroup.com propose
/hotel-seo-lite on-page alt-text rosehotelsgroup.com propose --hotel rose-park --lang ar
/hotel-seo-lite gbp optimize rosehotelsgroup.com         Business Profile scorecard
/hotel-seo-lite gbp reviews rosehotelsgroup.com draft --since 30
/hotel-seo-lite report rosehotelsgroup.com               the final report for the hotel
```

The usual order: `init` once per computer, `initiate-seo` once per site, then `keywords`, then `on-page titles` and
`on-page alt-text`. `gbp optimize` and `gbp reviews` can run any time after `initiate-seo`. `report` makes the
final report for the hotel at the end.

## Commands

Every command starts with `/hotel-seo-lite`. Commands that change something have steps: `check` (find problems;
changes nothing), `propose` (make the document; changes nothing), `apply <change-id>` (only after your approval in a
later message), `verify` (check the change is live) and, for on-page, `undo`.

### guide [&lt;command&gt; | &lt;question&gt;]
How to use the plugin. With no argument: what it does, the commands in order, the safety rules, and where each site
in the work folder is up to, with the next command to run. With a command (`guide keywords`, `guide gbp reviews`):
how that command works, what it needs, what it asks and what you get. With a question ("guide how do I approve only
the Arabic rows?"): the answer. `help` does the same. It never runs anything.

### init [--check]
Sets up this computer (see Install). `--check` is a health check only: the install, the Google sign-in, each API
key and `sites.csv`. It never touches a website.

### crawl &lt;domain&gt;
Reads every page of the site with LibreCrawl, the way Google sees it, into `<domain>/crawl-<date>/`. 10 to 30
minutes.

### initiate-seo &lt;domain&gt;
Crawls the site, finds its languages and hotels, and shows one table to confirm: each hotel, its city and country,
the languages found, and the proposed source markets (the countries and languages its guests search from). It waits
for your answer. Then it saves `site.json` and a snapshot of Search Console, GA4, URL Inspection, Business Profile and
nearby places, per hotel and language. Data only: no advice. 20 to 50 minutes.

### site &lt;domain&gt;
Shows the saved site as a table and corrects it: add or remove a market, rename a hotel, change a hotel's paths in a
language, add a language, or set a field (city, country, Business Profile location, Search Console or GA4 property,
the review sign-off and the review contact).

### keywords &lt;domain&gt; [--hotel &lt;slug&gt;] [--market &lt;lang-CC&gt;] [--serp] [--refresh]
Keyword research per hotel and market (`de-DE`, `ru-RU`, `ar-SA`), written the way people in that country search,
not translated. It gets Keyword Planner volumes, labels and scores every keyword, and maps each one to the page that
should rank for it (keep, improve, create, translate or merge). It picks 15 to 30 keywords per market to follow.
For Russia (`ru-RU`) it uses Yandex Wordstat: the plugin chooses the Russian phrases, and Claude reads the results in
your Chrome once you sign in to Yandex, or you download them with a step-by-step guide.
`--serp` checks page one with Serper (paid; asks first). You get a PDF per hotel (and a Group Keyword Summary), a
spreadsheet and `keyword-research.json` in `<domain>/keyword-research-<date>/`.

### on-page &lt;activity&gt; &lt;domain&gt; [check | propose | apply &lt;change-id&gt; | verify | undo &lt;batch-id&gt;] [--hotel] [--lang] [--pages]
Works on every hotel and language unless you narrow it (`--pages /rooms/` also covers the translations of those
pages). Every language of a page is drafted together, so the facts match. A value someone changed on the site since
the proposal is skipped, never overwritten. Writes go in batches of 10, with the old values saved for `undo`.
- **titles:** SEO titles (width measured in pixels, as Google cuts them) and meta descriptions, with the page's
  keyword from the keyword map. Pages already at position 1 to 3 are kept.
- **alt-text:** image descriptions, in the page's language. Claude looks at every image before describing it.
- **schema:** structured data (JSON-LD) for the hotel, rooms, restaurants and FAQ, built from the Business Profile
  and confirmed facts only, added to each page as its own snippet.
- **hreflang:** the language setup: checks that each page's language versions point to each other, and links
  them through the language plugin. Plugin and theme settings become Chrome tasks with the steps.
- **indexing:** which pages Google may show: junk pages open to search, important pages hidden, the sitemap and
  the other versions of the site address. A page guests search for is never proposed for noindex.
- **internal-links:** orphan pages, pages too many clicks from home, links to the wrong language, to redirects
  or errors, and vague link text. New links are made from phrases already on the page, word for word.
- **headings:** a missing, repeated or duplicated main heading (H1), headings without the keyword or in the
  wrong language, skipped levels and theme banners marked as headings. Heading text is rewritten in each language.
- **rooms:** thin or copied room text, missing size, beds, guests or view, no booking button, too few photos and
  rooms missing in a language. New text uses only facts from the site and the hotel facts, and is saved as a draft.
- **faq:** hotels with no FAQ in a language, answers with prices or dates, and question keywords with no answer.
  New questions come from keywords, review topics and the usual hotel topics; answers from facts only, saved as a draft.
- **location:** no section on getting here and what is nearby, no map or address, landmarks guests search for
  not mentioned, and distances the hotel never confirmed. Nearby places come from OpenStreetMap.
- **freshness:** offers and events that are over, past years, prices and discounts in the text, "new" pages
  over a year old, and seasonal pages to update before their peak. An ended offer is unpublished and redirected.
- **nap:** the hotel's name, address and phone against its Business Profile on every page and in its structured
  data, however the phone is written; phone links that phones cannot dial.
- **booking:** pages without a booking button, booking links in the wrong language or for another hotel, no
  tap-to-call or WhatsApp, and booking clicks not counted as a GA4 key event.
- **redirections:** addresses that end in "page not found" (from the crawl, Search Console, the 404 log of Rank
  Math or the Redirection plugin, and the sitemap), redirect chains and loops, and redirects that point to a broken
  page. Each gets a 301 to the most alike live page in the same language, written to Redirection, Rank Math or
  Yoast Premium. The 404 log needs Meta MCP 1.8.2 on the site.
- **status &lt;domain&gt;:** per hotel and language, the last checks, open problems, and changes proposed, applied and
  live.

Documents: "On-page Titles", "On-page Alt Text", "On-page Schema", "On-page Hreflang", "On-page Indexing", "On-page Internal Links", "On-page Headings", "On-page Rooms", "On-page FAQ", "On-page Location", "On-page Freshness", "On-page NAP" and "On-page Booking" PDF and XLSX in `<domain>/onpage/<activity>/<date>/`.

### gbp optimize &lt;domain&gt; [check | propose | apply &lt;change-id&gt; | verify] [--hotel &lt;slug&gt;]
For each hotel linked to its Business Profile:
- **check:** a scorecard in 10 areas (core info and the website link, categories, description, amenities and
  policies, attributes, photos, posts, reviews, performance against the keyword map, and consistency with the
  website). Each area is ok, improve, problem or not checked.
- **propose:** one "Business Profile Proposal" PDF and XLSX: the website link to the hotel's own page with tracking
  tags, a description from confirmed facts only, extra categories, amenities, photos from the hotel's own site
  (each looked at first) and a 4-week post plan. Google checks it without saving anything. The name, address and
  main category are never changed: they become manual tasks, because editing them can take the profile offline
  for re-verification.
- **apply:** all rows, or only the ones you name.
- **verify:** the next day and after 7 days: live, waiting for Google, overridden by Google, or not live.

### gbp reviews &lt;domain&gt; [draft | sheet | import &lt;xlsx&gt; | propose | apply &lt;change-id&gt; | insights] [--hotel] [--since &lt;days&gt;] [--stars 1-5]
- **draft:** a reply to every unanswered review (and every review the guest edited) in the guest's language: Egyptian
  or Gulf Arabic when the guest wrote that way, formal Sie and Вы unless the guest was informal. Each reply is
  checked: the sign-off, no prices, links or booking details, an apology and an offline contact for 1 and 2 stars.
  Reviews about safety, illness, theft, discrimination, staff conduct or legal threats are flagged for the manager.
- **sheet / import:** a "Review Replies" spreadsheet the hotel can edit (final reply, send yes or no, notes), read
  back and checked again.
- **propose / apply:** the replies to approve, with manager-flagged replies in a separate proposal that "approve
  all" never covers.
- **insights:** a monthly "Review Insights" PDF and XLSX: ratings and volume by month and language, reply rate and
  speed, what guests praise and criticise by market, and hand-offs (questions the website should answer, amenities
  the profile is missing, and operational issues for the hotel team only).

Set each hotel's sign-off and complaint contact first, with `/hotel-seo-lite site <domain>`. Claude can also set up a
weekly task that drafts new replies every Monday and stops before sending.

### report &lt;domain&gt; [--hotel &lt;slug&gt;]
The final report for the hotel, from the results the other commands saved (nothing is fetched again and nothing
changes): at a glance per hotel and language, then per hotel what changed on the site, the problems still open
with what to do and who does it, keywords, the Business Profile scorecard and reviews; then the proposals waiting
for approval (out-of-date ones marked "do not approve") and what was not checked. "SEO Report" PDF and XLSX in
`<domain>/report/`.

## Approvals

- A proposal shows a change id (for example `739087b5`). Read the PDF, then approve in your **next** message:
  "approve 739087b5", "approve 739087b5, only the website link", "approve 739087b5 for ru and de",
  "approve 739087b5 except the Arabic rows". Claude never approves in the same turn as the proposal.
- Languages marked "review required" in `site.json` (for example Arabic) are applied only when you name them.
- Items marked `[CONFIRM]` (a fact nobody has confirmed) are never applied.
- Business Profile change ids are valid for 24 hours; after that, propose again so the "before" values are fresh.
- Website changes can be undone. Business Profile changes can't be undone automatically.

## Where things are saved

```
<work folder>/
  .env                                 API keys (you add them)
  sites.csv                            site logins (never committed)
  <domain>/
    site.json                          hotels, languages, paths, markets, review sign-off and contact
    crawl-<date>/                      the crawl, pages.csv, languages.json, translations.json
    snapshot-<date>/                   Search Console, GA4, URL Inspection, Business Profile, places
    keyword-research-<date>/           keyword PDFs, XLSX, keyword-research.json
    onpage/<activity>/<date>/          check, drafts, change files, PDF and XLSX, batches for undo
    report/                            the final SEO Report PDF and XLSX
    hotels/<slug>/                     per hotel in a group (a single hotel uses <domain>/ itself):
      keywords/<lang-CC>/              seeds, volumes, labels, scores
      keyword-map.csv, tracked.json
      gbp/optimize/<date>/             scorecard, draft, proposal PDF and XLSX, verify results
      gbp/reviews/<date>/              drafts, Review Replies sheet, proposals, Review Insights PDF and XLSX
~/.metahotels-seo/                     LibreCrawl, Google sign-in, the change log and its signing key
```

## What Google's APIs can't do

These stay manual, in the Business Profile dashboard or elsewhere. The documents list them as manual tasks.
- Scheduling posts: each week's post is proposed in its own week instead.
- Questions and answers: Google retired the Q&A API.
- Changing the name, address or main category without the risk of re-verification.
- Reporting a review, and reviews from other sites (Booking.com, Tripadvisor).
- Hotel booking clicks: the Performance API counts Reserve with Google bookings only.
- Hotel prices and free booking links: they come from the booking engine's connection to Google, not the profile.
- WebP and AVIF photos: Google takes JPG or PNG only.

## When something goes wrong

| What you see | What to do |
|---|---|
| Search Console or GA4 tools missing | `/mcp`, then reconnect `hotel-seo-lite-gsc` and `hotel-seo-lite-ga4` |
| `MISSING PERMISSIONS` during sign-in | Run the sign-in again and tick every box |
| `BUSINESS PROFILE <API>: not working` | Open the enable link it prints, then `gbp_api_check` |
| Init says files are in use | Quit the Claude desktop app completely (tray icon, Quit) and run init again |
| A hotel "not managed by metahotels.m@gmail.com" | Ask the hotel to add that account as a manager of its profile |
| A hotel not linked to its profile | `gbp optimize <domain> check` names it; Claude links it with `gbp_link` |
| Wrong hotels or languages found | `/hotel-seo-lite site <domain>` |
| A website change is not live | Purge the cache in WordPress, then `verify` |
| Keyword Planner stopped on quota | Run `keywords` again later; finished calls are cached for 30 days |

## For developers

```
.claude-plugin/plugin.json     the plugin manifest
.mcp.json                      three MCP servers: hotel-seo-lite-tools, hotel-seo-lite-gsc, hotel-seo-lite-ga4
skills/hotel-seo-lite/         SKILL.md (the command table and tool list), references/ (one file per command),
                               data/ (markets, keyword scoring, WordPress operations)
server/hotel_seo_tools/        the MCP server (server.py) and its modules; onpage/ is the on-page engine
server/tests/                  pytest; gbp_fake.py stands in for Google
setup/init.py                  the machine setup run by /hotel-seo-lite init
docs/                          build prompts (not shipped)
```

Run the tests from the plugin folder:

```
uv run --project server pytest server/tests -q
```

Rules for changes:
- Tests never call real Google or Serper APIs. Mock `requests` (see `server/tests/gbp_fake.py`).
- Writes go only through `onpage_apply` (websites) and `gbp_apply` (Business Profile), from a signed change file the
  user approved in a later message.
- Never print, log or commit keys, tokens, passwords, `sites.csv` or `setup/google/client_secret.json`.
- A new command needs a row in SKILL.md, a `references/<command>.md`, and a line in `references/guide.md`.
- User-facing text: plain British English, no em dashes.
