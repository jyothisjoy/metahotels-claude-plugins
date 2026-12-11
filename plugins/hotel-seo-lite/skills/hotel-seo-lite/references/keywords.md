# /hotel-seo-lite keywords <domain> [--hotel <slug>] [--market <lang-CC>] [--serp] [--refresh]

Keyword research per **hotel × source market**. A market is where guests search from: a country and the language
they search in, written `de-DE`, `ru-KZ`, `ar-SA`, `en-GB`. Markets come from `site.json` (set during
`initiate-seo`, changed with `/hotel-seo-lite site`). The code counts, fetches and scores. You write the seeds,
label the candidates, settle unclear pages and write the document's words. Every decision is saved to a file, so
a run can be repeated and checked.

- `--hotel <slug>`: one hotel of a group only.
- `--market <lang-CC>`: one market only. If it is not in `site.json` for the hotel, say so and ask whether to add it.
- `--serp`: also check page one with Serper (paid; ask first).
- `--refresh`: ignore the 30-day Keyword Planner cache.

## 1. Before starting

1. Call `keyword_markets(domain)`. If it returns an error (no `site.json`, no snapshot, or a snapshot from before
   per-language data), tell the user to run `/hotel-seo-lite initiate-seo <domain>` first and stop.
2. Show the plan as a table: hotel | market | already done. Give the estimate (`estimate_minutes`). A run that
   already has files picks up where it stopped. Do not repeat finished steps unless `--refresh` was given.
3. With `--serp`, say that the credit count comes per market before anything is spent (step 2.6).

## 2. Per hotel × market

Run hotels one after another, and markets one after another within a hotel. The hotels of a group share one
Keyword Planner cache, so the second hotel in the same market costs fewer calls.

1. **`keyword_sources(domain, slug, market)`**: read what comes back: Search Console queries in the market's
   language and from its country, page titles in that language, Business Profile categories and amenities,
   landmarks, rival hotels, name spellings and place names. Pass on any `notes` to the user (for example "no
   Russian pages", "Search Console by country not fetched").
2. **Write 30 to 80 seeds** the way people in that country type them, in that language. Do not translate the
   English seeds word for word. Cover every type that fits:

   | Type | What it is | Example |
   |---|---|---|
   | brand | the hotel or group name, any spelling | rose park al barsha |
   | brand-intent | the name plus a booking or info word | rose park al barsha booking |
   | landmark | the hotel near a place | hotel near mall of the emirates |
   | feature | a facility or trait | hurghada hotel private beach |
   | room-offer | a room type or deal | family suite hurghada |
   | seasonal | tied to a date or season | new year dinner hurghada |
   | question | a question a guest asks | is breakfast included … |
   | generic | the city plus "hotel" and similar | hotels in hurghada |
   | competitor | another hotel's name (never kept) | |

   Use the Search Console queries as the strongest hint: they are what people already type. Add `variant_of` when a
   seed is a spelling of another. Then call **`save_keyword_seeds`**. Fix duplicates. A script warning means the
   seed is in the wrong alphabet for the market. Latin text is fine for brand, landmark and competitor seeds.
3. **`keyword_expand(domain, slug, market)`** (background job; call `job_status` while it runs). It gets Keyword
   Planner ideas and searches per month for the market's country and language. If it stops on quota, tell the
   user and run it again later: finished calls are cached.
4. **Label every candidate.** Call `keyword_candidates` page by page (150 at a time), then **`save_keyword_labels`**
   for each page: `{keyword, keep, type, intent, relevance, variant_group, english, note?}`.
   - `intent`: `book` (ready to book), `research` (comparing), `info` (a fact), `navigational` (looking for a
     site).
   - `relevance`: 3 = describes this hotel exactly, 2 = fits well, 1 = loosely, 0 = not this hotel.
   - `english`: the English meaning of every non-English keyword. The document needs it.
   - **Drop** (`keep: false`): jobs and careers, flights only, visas, other cities or areas, adult terms, "cheap" or
     "budget" for a 5-star hotel, and anything the hotel does not offer.
   - **Other hotels' names**: type `competitor`, `keep: false`. They are never targets.
   - Spellings of one search share a `variant_group`.
   Keep going until `still_to_label` is 0.
5. **SERP check (only with `--serp`)**: call `keyword_serp_check(..., confirm=false)`. Show `max_credits` and ask.
   Only after the user agrees **in a later message**, call it again with `confirm=true` (background job). It
   searches from the market's country in its language. Brand terms are also searched from the hotel's own city.
6. **`keyword_score(domain, slug, market)`**: scores come from `data/keyword-scoring.json` (searches × relevance ×
   chance to win). Look at the top 15 and check they make sense. A wrong label is the usual cause; fix it and
   score again.

## 3. Per hotel

1. **`build_keyword_map(domain, slug)`**: for every kept keyword, it picks the page in the market's language that
   should rank, plus an action: keep, optimise, create page, translate page or merge. Flags:
   - `gap`: no page of the right kind in that language → create page.
   - `missing-language`: the page exists only in another language → translate page.
   - `conflict`: two of the hotel's pages both get real impressions for it → merge or pick one.
   - `ambiguous`: several pages fit equally.
2. Settle every `ambiguous` and `conflict` row with **`save_keyword_map_edits`**:
   `[{market, keyword, target_page, action, reason}]`. Give a short reason each time. Edits are kept and re-applied
   when the map is rebuilt.
3. **`save_tracked_keywords(domain, slug, market, keywords_list)`** per market: 15 to 30 keywords (fewer only when
   fewer were kept). Include every main brand term, then the best of each other type, so rooms, features,
   landmarks and questions are all followed. Today's Search Console position is saved as the baseline.

## 4. Document

1. Call **`build_keyword_document(domain)`** (add `slug` for one hotel). The first call saves the numbers and returns
   `needs` per hotel: summary bullets, a brief for each page to make (keyed by page key), and the keywords still
   missing an English meaning.
2. Write the narrative and call it again with
   `narrative = {"hotels": {slug: {"summary": [...], "briefs": {key: "..."}, "meanings": {keyword: "..."}}},
   "group": {"summary": [...]}}` (the group summary only for a whole group site).
   - **Summary, 5 to 7 bullets:** where guests search from, the biggest opportunities, how searches for the hotel's
     own name are doing ("your name is at position 1 in 4 of 5 markets; in Russia a booking site ranks above you"). copylint flags "first", "best" and other superlatives: write "position 1", how many
     pages to create or translate.
   - **Briefs:** one line on what the page should cover. Write `[CONFIRM]` for any hotel fact that is not on the
     site (prices, opening dates, what is included).
   - Rules: short sentences; round numbers (1,300 not 1,287); British English; no em dashes; no promises about
     rankings ("should help", never "will rank"); explain any SEO word in a few plain words.
3. If it returns `problems` (copylint, em dashes, unrounded numbers, missing meanings or briefs), fix them and call
   again. Never render around a problem.
4. Report: the file paths (a PDF per hotel, a Group Keyword Summary PDF for groups, the XLSX and
   `keyword-research.json`), 3 to 5 headline findings in plain words, Keyword Planner calls and Serper credits used,
   and anything skipped.

## Arabic and other markets

- **UAE and the Gulf:** many Arabic speakers search in English. Check the Search Console queries from the country
  before assuming Arabic searches. If the country's queries are mostly English, keep `ar-AE` small and say so.
- **Egyptian vs Gulf Arabic:** phrasing differs. Egyptians often use colloquial words, and Gulf searchers write
  differently. Write seeds for the market's own dialect, not Modern Standard Arabic textbook phrasing.
- **Latin brand names in Arabic searches are normal** ("فندق rose park"), so do not flag them.
- Letter forms (ي/ى, ة/ه, أ/إ/ا), Latin accents and place-name spellings (Sharm el Sheikh / Sheik, Hurghada /
  Al Ghardaqa) are merged automatically. The spelling with the most searches leads.
- **Russian and Cyrillic markets:** people often type Latin hotel names inside Cyrillic queries. That is fine for
  brand seeds.

## Files

Per hotel (the domain folder for a single hotel, `hotels/<slug>/` in a group):
`keywords/<lang-CC>/` holds `sources.json`, `seeds.json`, `ideas.csv`, `volumes.csv`, `candidates.csv`,
`labels.json`, `serp.json` and `scored.csv`. The hotel folder also holds `keyword-map.csv`,
`keyword-map-edits.json` and `tracked.json`. Every file carries the market, `generated_on` and the data dates.
Deliverables go in `<domain>/keyword-research-<date>/`. The Keyword Planner cache is in
`~/.metahotels-seo/keyword-cache/`.
