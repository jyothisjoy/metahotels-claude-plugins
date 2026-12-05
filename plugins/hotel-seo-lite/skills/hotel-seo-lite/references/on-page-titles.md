# on-page titles: page titles and meta descriptions

The SEO title and meta description of each page, in each language. They are written through the SEO plugin
(Rank Math or Yoast). If the site has no SEO plugin, or its MCP cannot write these fields, the changes go to the
web team as manual tasks.

## What check flags
- **Missing:** no title or no meta description.
- **Duplicate:** the same title or description as another page in the same language.
- **Another language:** the page carries another language's title (for example the Arabic page with the English
  title), or its text is in the wrong script or language.
- **Title width:** over 580 px is too wide, so Google cuts it off. Under 300 px is too short. Width is measured
  with Arial's real letter widths, including Arabic (joined forms) and Cyrillic.
- **Meta description length:** it should be 120 to 155 characters. Arabic and Cyrillic are measured by width,
  so an Arabic description can hold more letters.
- **Main keyword missing:** the main keyword from the keyword map is not in the title.
- **Hotel name:** missing from the title, or shown twice (often the SEO template adds it a second time).
- **Repeated word:** the same word three or more times.
- **Unsourced claims:** prices, dates, or "best" / "cheapest" words with no source.
- **All capitals.**

A page that ranks in the **top 3** for its main keyword, with no title problem, is kept as it is ("currently #2:
kept as is").

## Drafting rules
1. **Write each language natively,** using that language's keywords from the worklist. Never translate the English
   word for word.
2. **Title:**
   - Main keyword early, then what makes the page specific, then `| <Hotel name>`. Group pages end with
     `| <Group name>`.
   - Rank Math and Yoast drop their template when a page has its own SEO title, so write the brand yourself.
     The exception: you may end with `%sep% %sitename%` when the site's template uses it.
   - At most 580 px. The worklist shows the current width.
3. **Meta description:**
   - One or two sentences, with a supporting keyword.
   - Give a concrete reason to click that the site or the facts file confirms: the view, the location, what is
     included.
   - End with a plain call to action ("Book direct on the official site.").
   - 120 to 155 characters (or the same width).
4. **No facts that are not on the site or in `hotel-facts.json`.** Sizes, distances, prices, opening hours and
   counts all need a source. Otherwise write `[CONFIRM]`. Items with `[CONFIRM]` go to the hotel and are never
   applied.
5. **One keyword, one page.** Only target keywords the keyword map gives this page in this language.
6. **Protect what works.** Leave a top-3 page alone unless it has a real problem. To keep a page on purpose, send
   `{"url": ..., "keep": true, "reason": "currently #2: kept as is"}`.
7. **Same facts in every language.** The room, view and size must match across a cluster's languages.
8. **Brand names in Latin script are fine** in Arabic and Russian titles when that is how people search the
   brand. Check the keyword data.
9. **Plain, honest wording:**
   - no "best", "cheapest" or "luxury" without a source;
   - no capitals for emphasis;
   - no em dashes;
   - no promises about rankings in "why".

## Draft format
```json
{"url": "https://hotel.com/ru/nomera/", "title": "Номера отеля в Хургаде у Красного моря | Sea View Resort",
 "description": "…", "keyword": "отель хургада номера", "why": "Removes the repeated word and leads with the search."}
```
- `keyword`: the main keyword the title targets. It must be in the title, unless it is a keyword borrowed from the
  main-language page (no market for this language), in which case the title carries its meaning.
- `why`: one plain-English line for the hotel manager.
- Send only the fields that change: a title alone, a description alone, or both.

## What validation rejects
- A title wider than 580 px or narrower than 300 px.
- A meta description outside 120 to 155 characters (or the same width).
- The wrong script or language.
- The hotel name missing, or shown twice.
- The keyword missing from the title, or owned by another page.
- A word repeated three or more times.
- The same title as another page.
- A price, date or "best" claim without a source.
- Copylint problems.

Copylint warnings come back to you to decide on.
