# on-page headings: the H1 to H6 of each page

```
/hotel-seo-lite on-page headings <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Each page's headings tell guests and Google what the page is and how it is organised. The lifecycle, approval rule
and files are the engine's (`references/on-page.md`). This page covers only what headings adds.

## What check flags
From the public page, read once a day (8 pages at a time; a site of 500 pages takes 2 to 3 minutes the first time):
- **No H1**, or **more than one H1** (often card titles on a list page marked as H1).
- **The same H1 on other pages** in the same language (for example "Gallery" for two hotels). Only pages with one
  H1 count, and paged archives (`/page/2/`) are left out.
- **An H1 without the main keyword**, when the keyword map gives the page keywords (brand words do not count).
- **Headings in another language** than the page (H1 and H2).
- **Skipped levels** (H2 then H4).
- **Headings used for styling:** very long, or with no words. Headings of the theme's header and footer (on most
  pages of a language, such as a "Best Rates Guaranteed" banner) are left out of each page's checks and listed once
  per language.

## Drafts
- **Rewrite findings** (same H1, no keyword, wrong language):
  `{"finding": <id>, "h1": "...", "h2": [{"old": "<an H2 on the page>", "new": "..."}], "why": "..."}`.
  The H1 is 3 to 70 characters, in the page's language, says what the page is with the main keyword used
  naturally, and differs from every other page's H1. At most 4 H2s, each replacing an H2 that is on the page word
  for word. No prices, "best" or dates without a source.
- **Structure findings** (no H1, several H1s, skipped levels, styling): `{"finding": <id>, "accept": true, "why":
  "..."}`, with an `"h1"` when the page has none or several; it goes into the web team's task.
- Leave one with `{"finding": <id>, "skip": true, "reason": "..."}`.

## Apply
- `replace-text` on the post: one heading's text becomes the new text. Nothing else changes.
- A heading whose text appears more than once on the page, or an H1 the theme prints (not in the page content),
  becomes a task.
- Heading levels and new headings are tasks: Elementor, the heading widget's HTML Tag; the theme's header and
  footer under Templates > Theme Builder.
- Undo puts the old text back.

## Verify
Verify reads the public page's headings at the same level: the new text must be there.
