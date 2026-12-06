# on-page internal-links: links between the site's pages

```
/hotel-seo-lite on-page internal-links <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

How the site's pages link to each other, so guests and Google reach every page. The lifecycle, approval rule and
files are the engine's (`references/on-page.md`). This page covers only what internal-links adds.

## What check flags
From the crawl's links (menus, footers and page text):
- **Orphan pages:** an indexable page no other page in its language links to.
- **Deep pages:** an important page more than 3 clicks from its language's home page, counted along links in the
  same language (paged archives such as `/page/2/` are not counted).
- **Home pages:** a hotel's home page with no link to its rooms, dining, offers or location page; a group home
  page with no link to a hotel. The hotel's home is its path in `site.json`; the group's home is the language's
  root.
- **Links across languages** in page text (not the language switcher): fix, the same page in the link's language.
- **Links to a redirect** (fix: the final page) or **to an error page** (a task).
- **Vague link text** ("read more", "click here" and the same in each language) and pages with 3 or more links
  with no text: tasks.

## Drafts
For a page that needs links, the worklist gives up to 5 **candidates**: other pages in the same language and
hotel that are linked themselves and do not link here yet, each with up to 3 sentences that mention the page's
topic. Menu and footer text (the same sentence on several pages) is left out, and brand and hotel names are not
used to match.

Turn up to 3 existing phrases into links:
`{"finding": <id>, "links": [{"source": "<url>", "phrase": "..."}], "why": "..."}`.
- The phrase is copied word for word, 2 to 8 words, appears on the source page exactly once and is not already a
  link. Best with the target page's keyword in that language (a warning when it has none).
- When the finding names a source (a home page), the link goes on that page.
- Nothing else on the page changes: the phrase becomes the same phrase inside a link.
- No good phrase: skip it with a reason (a menu or footer link is then the better fix, by hand).

Other findings: `{"finding": <id>, "accept": true, "why": "..."}` or skip.

## Apply
- `replace-text` on the source post: the phrase becomes `<a href="...">phrase</a>`; a wrong link address becomes
  the right one. A phrase or address that changed since the proposal is skipped.
- An address that other links on the page start with (for example `/rooms/` and `/rooms/deluxe/`) is a task, so
  no other link is changed by mistake.
- Menus and footers are tasks (Appearance > Menus or the theme's templates).
- Undo puts the old text back.

## Verify
Verify reads the public page: the phrase must be a link to the target, or the page must link to the new address
and no longer to the old one.
