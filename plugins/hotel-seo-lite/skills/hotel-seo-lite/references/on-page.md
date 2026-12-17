# /hotel-seo-lite on-page

```
/hotel-seo-lite on-page <activity> <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
                [--hotel <slug>] [--lang <code>] [--pages <path-prefix>]
/hotel-seo-lite on-page status <domain>
```

Activities, each with its own reference file:
- `titles`: page titles and meta descriptions (`references/on-page-titles.md`);
- `alt-text`: image descriptions (`references/on-page-alt-text.md`);
- `schema`: structured data, the JSON-LD Google reads (`references/on-page-schema.md`);
- `hreflang`: language setup, the links between language versions (`references/on-page-hreflang.md`);
- `indexing`: what Google should and should not index (`references/on-page-indexing.md`);
- `internal-links`: links between the site's pages (`references/on-page-internal-links.md`);
- `headings`: the H1 to H6 of each page (`references/on-page-headings.md`);
- `rooms`: the room pages (`references/on-page-rooms.md`);
- `faq`: questions guests ask (`references/on-page-faq.md`);
- `location`: getting here and what is nearby (`references/on-page-location.md`);
- `freshness`: text that goes out of date (`references/on-page-freshness.md`);
- `nap`: name, address and phone, the same everywhere (`references/on-page-nap.md`);
- `booking`: the path to booking (`references/on-page-booking.md`);
- `redirections`: broken addresses and redirects that go wrong (`references/on-page-redirections.md`).

- The default step is `check`.
- The default scope is **every hotel × every language** in `site.json`. `--hotel`, `--lang` and `--pages /rooms/`
  only narrow it. `--pages` matches the path with or without the language prefix, then takes each matching page's
  whole translation cluster, so `/rooms/` also covers `/ar/غرف/` and `/ru/nomera/`.
- Needs `initiate-seo` first (`site.json`, `pages.csv`, `translations.json`, a snapshot). `keywords` is optional but
  better (see Keywords below).

## Lifecycle

| Step | What you do | Writes to the site |
|---|---|---|
| check | `onpage_check` (background job): problems per hotel × language → `check.json` | never |
| propose | `onpage_worklist` → write drafts → `save_onpage_drafts` (fix rejected ones) → `onpage_propose` → PDF + XLSX | never |
| apply | only after the user approves **in a later message**: `onpage_approve`, then `onpage_apply(..., confirm=<change id>)` | yes |
| verify | `onpage_verify` re-reads the site and the public page | never |
| undo | after the user confirms: `onpage_undo(..., confirm=<batch id>)` | yes |

### Check
1. Call `onpage_capabilities(domain)` once per site to see what the site's WordPress MCP can do. Unsupported
   operations become Chrome tasks in the document, not failures.
2. Call `onpage_check(domain, activity, hotel, lang, pages)`. Tell the user:
   - pages checked per hotel × language;
   - the top problems in plain words;
   - missing translations;
   - the warnings, word for word (for example "Keyword research not run for ru-RU; using current Search Console
     queries only.").

### Propose
1. Call `onpage_worklist` page by page. Each entry is one translation cluster: the same page in every language,
   with its current values, problems, keywords, brand and hotel facts. For `alt-text`, each entry is one image
   with every language it appears in.
2. Draft **every language of a cluster together**, so the facts match. Follow the activity's rules.
3. Send the drafts with `save_onpage_drafts`. Fix every rejected draft and send it again. Read the warnings and
   decide on each one (copylint warnings, `[CONFIRM]`, sizes that differ between languages).
4. When `still_to_draft` is 0, call `onpage_propose`. Show the user:
   - the PDF and XLSX paths;
   - counts of changes, `[CONFIRM]` items, Chrome tasks and kept pages;
   - the languages that must be named in the approval.
   Then stop. **Never approve in the same turn as propose.**

### Approval rule
- Approval can only come from the user's own later message. Call `onpage_approve(domain, change_id, scope, note)`
  with `note` quoting their words.
- `scope`:
  - `"all"`;
  - `{"langs": ["en", "ru"]}`;
  - `{"hotels": [...]}`;
  - `{"items": [...]}`.
  Add `"exclude": [item ids]` for items the user wants left out.
- Languages in `site.json` `review_required` (set with `/hotel-seo-lite site`, for example `["ar"]`) are applied
  only when the user names them ("approve ar"). `"all"` does not cover them. If the user says "approve all" and
  Arabic is review-required, apply the rest and ask about Arabic.
- Items with `[CONFIRM]` are never applied. Chrome tasks are not written by `onpage_apply`: after the approval, Claude does them in wp-admin through Claude in Chrome (the wp-admin screen and exact field and value are in each task), then `onpage_verify` checks them like the MCP writes.

### Apply
- Call `onpage_apply(domain, change_id, confirm=change_id)`. It runs as a background job; poll `job_status`.
- Every value is re-read first. Anything changed on the site since the proposal is skipped, never overwritten.
- It writes in batches of 10. The old values are saved before each batch, and the first error stops the run.
- Tell the user:
  - what was written and what was skipped, and why;
  - the batch ids (for undo);
  - the cache result. If the site cannot purge its cache, say: "Please purge the cache in WordPress so visitors
    and Google see the change."

### Verify and undo
- `onpage_verify(domain, activity, change_id or batch_id)` marks each item:
  - **live**;
  - **not-live**: the site does not store the new value;
  - **overridden**: the value is stored, but the public page shows something else (the theme, another plugin, or
    the cache).
  For overridden items, suggest purging the cache and verifying again.
- Undo only when the user asks or agrees: `onpage_undo(domain, batch_id, confirm=batch_id)`. It restores the old
  value only where the site still shows ours, and reports the rest.

## Keywords
- **With `keywords` run for the language's market:** each page targets the keywords the keyword map assigns to it
  (type, searches a month, priority, current position), plus the brand as people search it.
- **Without it:** the page's own top Search Console searches in that language. The document opens with the warning.
- **No market for the language at all:** the main-language page's keywords, written naturally in that language
  (flagged in "why").
- One keyword, one page. A draft that targets a keyword the map gives another page is rejected.

## Status
Call `onpage_status(domain)`. It gives one table per hotel × language:
- the last check for each activity;
- open problems per activity ("Pages with title problems", "Images to fix") and pages with any problem;
- changes proposed, applied and verified live;
- **main searches in titles**: the share of high-priority keywords whose target page has the keyword in its title.

It also writes a PDF and an XLSX to `<domain>/onpage/status/`.

## Checklist (side panel)
After every on-page step the plugin rewrites `<domain>/todo.json`: what is still to do, grouped by activity. The
**SEO checklist** panel beside the chat shows it (it opens by itself when a site in the work folder has one;
`/seo-checklist` opens it again). Kinds of task:
- **run**: an activity never checked, or open problems with no drafts yet;
- **approve**: a proposal waiting for the user's approval (approval still comes only from a chat message);
- **write**: an approved change not written yet; **verify**: a change written but not yet seen live;
- **chrome**: a task the site's MCP cannot do. Do it in wp-admin with Claude in Chrome, check the public page, then
  call `todo_tick(domain, task_id)`;
- **hotel**: a fact only the hotel can give.

Tasks the saved results show done (problems gone, changes verified live) tick themselves. `todo_list(domain)`
reads the list; the user can tick or untick a task by pressing it in the panel.

## Files
```
<domain>/onpage/capabilities.json         what the site's MCP can do (7 days)
<domain>/onpage/history.jsonl             every apply and undo
<domain>/todo.json                        the checklist shown in the side panel
<domain>/onpage/<activity>/<date>/        check.json, worklist.json, drafts.json, change-<id>.json,
                                          On-page <Activity> - <Hotel or Group> - <date>.pdf / .xlsx, batches/
```
