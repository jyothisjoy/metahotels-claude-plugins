# on-page indexing: what Google should and should not index

```
/hotel-seo-lite on-page indexing <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Which pages Google may show in search. The lifecycle, approval rule and files are the engine's
(`references/on-page.md`). This page covers only what indexing adds.

## What check reads
The crawl (the site's own HTML pages; Cloudflare and WordPress system paths are ignored), `pages.csv`, the live
sitemap and robots.txt (read once a day), Search Console clicks and impressions, the keyword map, and the URL
Inspection results of the snapshot. Error and redirect pages are placed in a hotel and language by their path.

## What check flags
- **Junk open to indexing:** tag, category and author archives, site search, feeds, attachment pages, and URLs with
  booking or tracking parameters. Fix: noindex, follow.
- **Very short pages** (under 150 words) of no particular type, with no keywords and no Search Console clicks.
  Fix: noindex, follow (or skip it and add text). Not checked in Chinese, Japanese, Korean or Thai, where a word
  count means nothing.
- **Important pages hidden (noindex):** an important page type, keywords in the map, Search Console clicks, or 50+
  impressions. Fix: index, follow.
- **Important pages blocked by robots.txt:** a web-team task naming the rule to remove.
- **Sitemap:** indexable pages missing from it, and noindex pages listed in it. One task per hotel and language.
  Paged archives (`/page/2/`) are not expected in a sitemap.
- **Broken pages still linked or seen by Google:** fix with a 301 to the closest live page in the same language
  (the nearest parent page, else the language's home).
- **Redirect chains and loops:** the first redirect is pointed straight to the final page; loops are a task.
- **Other versions of the site address** (http, www, `/index.php`) that do not 301 to the site's address: a task.
- **URL Inspection:** important pages Google crawled but did not index, chose another canonical for, or saw as
  a soft 404. A task, with what to improve and how to ask Google again.

**Never noindex a page guests search for:** a page with keywords in the keyword map or with Search Console clicks
is never proposed for noindex.

## Drafts
The code decides each fix. Send `{"finding": <id>, "accept": true, "why": "..."}`, where "why" is one or two plain
sentences for the hotel. For a broken page you may choose another target, a live indexable page in the same
language: `{"finding": <id>, "target": "<url>", "why": "..."}`. To leave one: `{"finding": <id>, "skip": true,
"reason": "..."}`.

## Apply
- Noindex and index through the SEO plugin's robots field (`seo-update-posts`), with "follow" kept. Archives are
  not posts: the document gives the SEO plugin setting instead.
- Redirects through the redirect tool (`redirects-create`). A redirect made by the server or theme is a task.
- robots.txt, sitemap and server settings are web-team tasks.
- Undo restores the robots setting. A created redirect is not removed by undo: delete it in the redirect plugin.

## Verify
Verify reads the robots tag on the public page, and the redirect from the redirect tool. Google takes days to drop
or add pages: check Search Console's Page indexing report a week later.
