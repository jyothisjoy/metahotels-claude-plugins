# on-page rooms: the room pages

```
/hotel-seo-lite on-page rooms <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Room pages are where guests decide to book. The lifecycle, approval rule and files are the engine's
(`references/on-page.md`). This page covers only what rooms adds.

## What check flags
Every room page (page type "room"; the list of rooms and its `/page/2/` are left out), read from the public site.
Runs of 20 words or more shared by most of a hotel's room pages (menu, footer) are taken off first.
- **Room text** (one finding per page, the details say which):
  - **thin:** under 150 words of its own (sentences on 3 or more room pages, such as "We pride ourselves on...",
    do not count);
  - **copied:** half or more of its sentences are on another room page, here or at a sister hotel;
  - **missing basics:** size, beds, guests or view (English, Arabic, German, French, Italian, Spanish, Russian and
    Chinese).
- **No booking button** on the page.
- **Fewer than 3 photos.**
- **A room with no page in a language** the other rooms have.

## Drafts
The worklist gives a brief per room and language: the page's text now, the sentences with its facts, the hotel
facts, its keywords and what is missing. Claude writes:
`{"finding": <id>, "h1": "...", "intro": "...", "facts": ["Size: 30 m²", "Beds: king or twin"], "special": "...",
"booking_line": "...", "why": "..."}` (with `"lang"` for a missing language).
- The H1 leads with the room's main keyword; 120 to 350 words in all; in the page's language; no sentence copied
  from another room.
- **Every fact must be on the site or in the hotel facts.** Guest numbers, distances, times and prices count only
  from the hotel facts. Anything else gets `[CONFIRM]`: the text then waits, and is never written, until the hotel
  confirms the fact (`add_facts` or the facts sheet) and it is proposed again.
- No prices, "best" or dates.
- Booking button and photo findings: `{"finding": <id>, "accept": true, "why": "..."}` (a web-team task).

## Apply
- A **new draft post** holds the text (never published). The web team copies it into the room page (in Elementor,
  the text widgets), publishes the page and deletes the draft. Publishing is a separate approval.
- Booking buttons and photos are tasks.
- Undo does not delete the draft: delete it by hand.

## Verify
Verify checks the draft exists on the site.
