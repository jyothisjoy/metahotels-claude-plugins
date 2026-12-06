# on-page hreflang: language setup

```
/hotel-seo-lite on-page hreflang <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

The language links (hreflang) tell Google which page is the same page in another language, so each guest sees
the page in their own language in search. The lifecycle, approval rule and files are the engine's
(`references/on-page.md`). This page covers only what hreflang adds. Keywords are not used.

## What check flags
From the crawl and `translations.json` (the groups of pages that are the same page in other languages):
- **Language versions not linked correctly:** a page with no language links, a link that names another page
  (for example `/ar/room/` naming `/our-hotels/` as its English page), a link the other page does not return
  (one-way), or a language of the group the page does not name. One finding per group, on the main-language page.
- **A language link to a page that is not live:** an error page, a redirect or a noindex page.
- **No self-reference:** the page lists its other languages but not itself.
- **No x-default:** no default page for guests whose language the site does not have. One finding for the site.
- **Canonical URL in another language:** the page tells Google to show a page in another language instead.
- **Page language:** `<html lang>` missing or another language.
- **Not translated:** the title or main heading is in another language (the site name is ignored, and a one or
  two word title such as "Lobby" is not flagged). These pages also go to the "missing translations" list.
- **Language switcher Google can't follow:** pages with no plain link to any of their other languages. One finding
  per hotel, with the count and examples.

## Drafts
The code decides every fix. For each finding send `{"finding": <id>, "accept": true, "why": "..."}`, where
"why" is one or two plain sentences for the hotel: what goes wrong for guests or Google, and what the fix does.
To leave one: `{"finding": <id>, "skip": true, "reason": "..."}`. Any other draft is rejected.

## Apply
- **Linking the language versions:** through the language plugin (Polylang `polylang-link-post-translations`), with
  every language of the group in one change, so no existing link is lost. The pages are first resolved to posts.
  A page that is not a post (an archive, a booking engine page) makes it a web-team task. When the posts are
  already linked but the public pages show other links, it becomes a task: purge the cache and check that the
  theme or SEO plugin does not print its own tags.
- **Canonical:** set back to the page itself through the SEO plugin's canonical field.
- **Web-team tasks, with the steps:** x-default (WPML: Languages > SEO Options; Polylang: the
  `pll_rel_hreflang_attributes` filter, a developer task), the language switcher, `<html lang>`, links to pages
  that are not live, untranslated pages.
- Undo restores the previous translation links and canonical.

## Verify
Verify reads the translation links back from the language plugin and the canonical from the public page. After the
cache is purged, check one page's language links in Search Console (URL Inspection).
