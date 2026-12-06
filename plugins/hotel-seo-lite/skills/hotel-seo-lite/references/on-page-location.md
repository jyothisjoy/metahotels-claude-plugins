# on-page location: getting here and what is nearby

```
/hotel-seo-lite on-page location <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Guests want to know where the hotel is, how to get there from the airport and what is nearby. The lifecycle,
approval rule and files are the engine's (`references/on-page.md`). This page covers only what location adds.

## What check flags
Per hotel and language, from the public pages (read once a day):
- **No location page or section:** no page of type location, no heading such as "Getting here", "Location",
  "Anfahrt", "Как добраться", and no list of 3 or more places with distances.
- **No map** (Google Maps embed or link) on the hotel's home, contact or location page.
- **The address is not shown** on those pages, in the site's main language (other languages may translate it).
  The address is the Business Profile's (from `gbp optimize`), else the street address in the site's structured data.
- **Places guests search for are not mentioned:** landmark keywords (keyword map type "landmark") whose words are on
  none of the hotel's pages.
- **Distances or travel times without a source:** any figure ("8 km", "10 minutes", "8 км", "8 公里") not in the
  hotel facts. One finding per page, with the figures and sentences.

## The brief
For a missing location section or landmarks, the worklist gives the nearby places, nearest first, by kind (airport,
attraction, beach, mall, marina, venue, station): from the snapshot's places when there is one, else from
OpenStreetMap around the Business Profile's pin (else the geocoded address or name). It also gives the address, the
landmark keywords and the hotel facts.

## Drafts
- **Location text:** `{"finding": <id>, "h1": "...", "intro": "...", "address": "...", "getting_here": [{"from":
  "...", "how": "..."}], "nearby": [{"name": "...", "distance": "..."}], "why": "..."}`, built around the landmark
  keywords. **Distances and travel times only from the hotel facts**, else `[CONFIRM]`: the text then waits, and is
  never written, until the hotel confirms (`add_facts`) and it is proposed again. A nearby place not in the brief is
  a warning.
- **Unsourced distance:** `{"finding": <id>, "accept": true}` (a task: confirm the figures with the hotel, then add
  them with `add_facts`), or `{"finding": <id>, "old": "<part of a sentence>", "new": "<without the figure>"}`.
- **Map, address:** `{"finding": <id>, "accept": true}`, tasks for the web team.

## Apply
- Location text is a **draft page** (never published); the web team puts it on the location page or the contact
  page and publishes it. Publishing is a separate approval.
- A sentence without the figure goes in through `replace-text`; undo puts it back.
- Maps, addresses and confirming distances are tasks.

## Verify
Drafts: the draft exists on the site. Changed sentences: the public page shows the new text.
