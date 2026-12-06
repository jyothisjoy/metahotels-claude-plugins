# on-page schema: structured data

```
/hotel-seo-lite on-page schema <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

The structured data (JSON-LD) Google reads to understand each page: the hotel, its rooms, restaurants and FAQ.
The lifecycle, approval rule and files are the engine's (`references/on-page.md`). This page covers only what
schema adds. Keywords are not used: structured data carries facts only.

## What check flags
Per page, from the JSON-LD the crawl found:
- **Hotel's home page:** a Hotel (or LodgingBusiness, Resort) block with name, address, telephone and url. When
  they are known, it should also have the image, map position (geo), check-in and check-out times, star rating and
  a link to the Business Profile (sameAs). The name and phone are compared with the Business Profile.
- **Room pages:** HotelRoom. **Restaurant pages** (the pages under dining): Restaurant.
- **A visible FAQ** (an FAQ page, or three or more headings that are questions): FAQPage.
- **Every page except home:** BreadcrumbList.
- **Group site home:** an Organization that lists each hotel.
- **The same facts in every language:** a phone or address that differs between languages is a problem.
- **The wrong language** in the page's structured data (inLanguage).

A translated page takes the page type of its main-language page, so `/ru/nomera/deluks/` is checked as a room
page because `/rooms/deluxe/` is one.

## What the code builds, and what you write
The worklist's `suggested` is the finished block, built only from:
- the **Business Profile** (name, address, phone, map position, Maps link), as last read by `gbp optimize check`.
  Without it, hotel and restaurant fixes become tasks: run `/hotel-seo-lite gbp optimize <domain> check` first;
- **confirmed hotel facts** (`hotel-facts.json`): check-in and check-out times, star rating;
- **the crawl:** the page URL, its heading and its share image.

Unknown facts are left out. `[CONFIRM]` never goes into structured data, and prices are never added.

Your part, per finding:
- `{"finding": <id>, "description": "...", "why": "..."}`: one or two plain sentences in the page's language,
  written natively, about what the hotel, room or restaurant is. Only what the page or the profile says; no prices,
  "best" or dates; at most 500 characters.
- **FAQ:** add `"faq": [{"q": "...", "a": "..."}]`, copying the questions and answers the page shows, word for word
  (at most 15). A question that is not on the page is rejected.
- **Settings** (breadcrumbs, page language): `{"finding": <id>, "accept": true, "why": "..."}`.
- **Leave it:** `{"finding": <id>, "skip": true, "reason": "..."}`.

Every block is checked before it is proposed: valid JSON, `@context` https://schema.org, and the properties each
type needs (Hotel: name, address, telephone, url; HotelRoom: name, url; Restaurant: name, url, address; FAQPage:
questions with answers; Organization: name, url, the hotels).

## Apply
- Each block is added as its own snippet, printed on that one page only (Elementor Custom Code on the sites we
  know, in the page head). The page's other structured data is not touched. Where the SEO plugin already prints a
  Hotel block, the new one uses the same `@id`, so Google reads them as one hotel.
- A page that already shows the same block is skipped.
- Without a snippet tool, each block is a web-team task with the JSON-LD ready to paste.
- Breadcrumbs and page languages are SEO and language plugin settings: web-team tasks with the steps.
- **Undo doesn't remove a snippet.** To take one off, unpublish or delete it in WordPress (Elementor > Custom
  Code). The batch file names each snippet.

## Verify
Verify reads the public page and looks for the same block. Test one page in Google's Rich Results Test as well.
