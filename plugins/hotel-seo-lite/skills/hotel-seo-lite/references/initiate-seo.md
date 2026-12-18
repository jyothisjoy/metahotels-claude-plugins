# /hotel-seo-lite initiate-seo <domain>

Collects everything once and saves it; later steps (keywords, audit, agents) read the snapshot, never the live APIs.
**Data only:** no analysis, findings or advice in this command.

The unit is **hotel × language**. Each hotel also gets **source markets** (country + language pairs its guests
search from); this command only records them.

1. **Crawl.** Normalise the domain (no scheme, no `www.`); work in `<domain>/`.
   `crawl_site("https://<domain>/", "<domain>/crawl-<YYYY-MM-DD>")`; `job_status` until done (10–30 min).
2. **Languages, then hotels.** `detect_languages(crawl_dir)`, then `detect_hotels(crawl_dir)`.
3. **One confirmation message.** A table, one row per hotel:

   | Hotel | City | Country | Languages found (pages) | Proposed markets |
   |---|---|---|---|---|
   | Rose Park Al Barsha | Dubai | AE | English (42), Arabic (40) | GB/en, SA/ar, IN/en, KZ/ru, DE/de, AE/en, AE/ar |

   Below it: the main language, the translation plugin, every warning from `detect_hotels` in plain words (a hotel
   missing a language, JavaScript translation, translations on other domains, missing hreflang). Say the markets
   are a starting draft: every language of the site has one, and Russian is read from Kazakhstan (KZ), because Google's Keyword Planner cannot target Russia. If guests from Russia matter to a hotel, offer to add RU/ru: it uses Yandex Wordstat, and the user only has to sign in to Yandex. Ask the user to confirm or correct hotel names, countries and markets to add or remove.
   **Do not continue without an answer.**
4. **Save and collect.** `save_group("<domain>", {name, site: "https://<domain>/"}, hotels, languages)`. Pass each
   hotel with its `paths` (per language) and `markets` as confirmed, and the `languages` block from `detect_hotels`.
   Leave the Search Console / GA4 properties empty unless the user names them: the snapshot finds them by the domain.
   Then `partition_crawl(crawl_dir, "<domain>")`, then `collect_snapshot("<domain>", crawl_dir)`, and `job_status`
   until done (5–20 min). If several Business Profiles match a hotel, the manifest says so. Ask the user which one,
   call `gbp_link`, then run `collect_snapshot` again.
5. **Finish.**
   - The manifest path.
   - Per hotel × language, what was collected (Search Console, GA4, the URL Inspection sample), plus Business
     Profile and places per hotel.
   - Every skipped or failed source, with its reason in plain words ("Bing: not set up", "Business Profile: not
     managed by this account", "Beta Hotel: no Arabic pages").
   - `totals_not_adding_up` if it is not empty: the language numbers don't add up to the hotel's total, usually
     because some pages sit outside the hotel's language folders.

   Then suggest the next steps, without running them: `/hotel-seo-lite keywords <domain>` (keyword research per
   market) and `/hotel-seo-lite audit <domain>`. Serper rankings are never pulled here (paid credits). Offer
   `serp_check` only if the user asks for exact rankings.

Corrections after saving (a market, a hotel's name, a language's paths): `/hotel-seo-lite site <domain>`.

## What it writes

- `<domain>/site.json`, version 2: hotels, paths per language, markets and the languages block. See `site.md`.
- `<domain>/crawl-<date>/`: the crawl, plus:
  - `languages.json`
  - `translations.json`: clusters of pages that are translations of each other, each link `hreflang` or
    `prefix-fallback`.
  - `pages.csv`: url, hotel, lang, cluster, page_type, status, title, h1, indexable.
  - `partition.json` and `partition-lang.json`.
- `<domain>/snapshot-<date>/`: the hotel at the root for a single hotel, `hotels/<slug>/` per hotel plus `site/` in
  a group.
  - `gsc/<lang>/` and `ga4/<lang>/`: one slice per language. Exact folder filters, so the main language at `/`
    excludes `/ar/`, `/ru/` and the other language folders.
  - `gsc/all/` and `ga4/all/`: the hotel in every language.
  - `index/<lang>/`: URL Inspection on a sample. Home and rooms first, then three more page types, up to 15 URLs.
  - `gbp/` and `places/`, as before.
  - `totals-check.json`.
  - Site-wide: `index/` (every crawled URL) and `bing/`.
  - `manifest.json` (manifest_version 2): every hotel × language × source as ok, skipped (with the reason) or
    error. It also lists the languages and markets, and points to the crawl, `pages.csv` and `translations.json`.

Keyword Planner is not called here any more (the keywords command does it per market). Older snapshots with
`keywords/` are still read.

## Language setups

Subfolder sites (WPML, Polylang, TranslatePress) are analysed. Others are detected and reported, never guessed at:

- `mode: "js"` (Weglot, GTranslate): Google may not see the translations. Only the main language is analysed.
- `mode: "subdomain"` / `"cctld"`: translations on other hosts are left out for now.
- A language needs at least 3 crawled pages.
