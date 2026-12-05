# gbp optimize: the hotel's Google Business Profile

```
/hotel-seo-lite gbp optimize <domain> [check|propose|apply <change-id>|verify] [--hotel <slug>]
```

Scores each hotel's Business Profile in 10 areas, then proposes the fixes in one document the user approves (all
of it or only some rows). **Nothing goes to Google until the user approves that change id in a later message.**
`gbp_apply` is the only tool that sends.

## Scope
Every hotel in `site.json` v2 with a linked profile (`gbp_location`, or the link `gbp_link` saved in hotel.json).
`gbp_optimize_check` lists the other hotels under `unlinked`, each with its fix:
- **"link it with gbp_link"**: the profile exists in the account; run `gbp_link(domain, slug, location)`.
- **"not managed by metahotels.m@gmail.com"**: ask the hotel to add that account as a manager first.

Files: `<hotel dir>/gbp/optimize/<date>/` (check.json, scorecard.md, draft.json, photos/, proposal.json,
post-plan.json, the documents, verify-<id>-<date>.json). For a group, a summary goes to `<domain>/gbp/<date>/`.

## check (read only)
`gbp_optimize_check(domain, hotel)` is a background job, so call `job_status` while it runs. Each area comes back
as **ok** (nothing to do), **improve** (worth doing), **problem** (costs visibility or breaks a Google rule) or
**not checked** (Google refused that part, with the reason). Show the table as it is.

| # | Area | What is checked |
|---|---|---|
| 1 | Core info | The name matches the site (flag only, because it is locked). The map pin is within 200 m of the geocoded address (over 500 m is a problem). The phone matches the site. The website link goes to **this hotel's page in the default language** (not the group home page) and carries `utm_source=google&utm_medium=organic&utm_campaign=gbp`. |
| 2 | Categories | The primary category is a lodging type. Useful extra categories come from what the site shows: Spa, Restaurant (only when the outlet has no profile of its own), Wedding venue, Conference center. |
| 3 | Description | Present, 750 characters at most, in the profile's language, uses 1-2 top keywords naturally. No links, prices, offers, capitals or keyword lists. |
| 4 | Amenities and policies | Every confirmed fact is on the profile. A contradiction is a problem. Check-in and check-out times are set. Fields Google changed itself are listed. |
| 5 | Attributes | Only what Google offers on that profile (a hotel profile usually offers social and messaging links only). Where Google offers a reservations link, it goes to the hotel's booking engine (found in the crawl, never Booking.com). Wi-Fi and accessibility are hotel amenities (area 4) on hotel profiles. |
| 6 | Photos | Cover, logo, exterior, rooms, common areas, food and drink. About 10 owner photos per key category. Something new in the last 6 months. Flags a guest photo that is the most viewed in a category. Candidates come only from the hotel's own pages, never a reviews widget's avatars; WebP / AVIF photos can't be sent (Google takes JPG or PNG) and become a manual task. |
| 7 | Posts | The last post is under 30 days old. STANDARD or EVENT only: offers are against Google's hotel policy. |
| 8 | Reviews | A summary only: rating, count, reviews in the last 90 days, the reply rate and median reply time over the last 12 months, and unanswered 1-2 star reviews (recent ones are a problem, an old backlog is named apart). The detail is in `gbp reviews`. |
| 9 | Performance | Views, calls, website clicks and directions over 12 months against the 12 before. Profile search terms against the keyword map (terms people use that the site doesn't target, and the reverse). |
| 10 | Consistency | Name, address, phone and hours against the website and its schema. Needs an audited crawl. |

## propose
1. `gbp_optimize_worklist(domain, slug)` gives what to write from: the suggested website link (UTM included), the
   booking engine, the profile's language and its top keywords, confirmed facts, ready amenity changes, photo
   candidates from the hotel's own site, the pages posts can link to, and the dates of the next 4 Mondays.
2. **Look at every photo** you want to add: `gbp_optimize_photo(domain, slug, url)` downloads it (own site only)
   and returns a local file. **Read that file.** Check that the category is right, the image is sharp, it has no
   watermark, no text over it, no people's faces in close-up, and it is not a render or stock photo. Google's
   limits are checked for you: JPG or PNG, 10 KB to 5 MB, 250 px or more. Photos nobody looked at are rejected.
3. Write the draft and save it with `gbp_optimize_save_draft(domain, slug, draft)`:
   - `website`: the hotel page. UTM is added for you.
   - `description`: written natively in the profile's language from confirmed facts only (a fact marked
     [CONFIRM] can't be used). Say what is specific to this hotel and where it is, and use 1-2 top keywords
     naturally (each no more than twice). Give the reason in `description_why`.
   - `attributes`: only keys Google offers on the profile (`attributes_offered` in check.json), e.g. social links
     the hotel confirmed, or `{"url_reservations": "<booking engine>"}` where it is offered.
   - `additional_categories`, `lodging: true` (sends the ready amenity changes, from confirmed facts only),
     `special_hours` when relevant.
   - `photos`: `[{url, category, why}]`.
   - `posts`: the **post plan**, one post a week for 4 weeks (room, dining, experience, local event), in the profile
     language. 1-3 short sentences, type STANDARD or EVENT, a looked-at photo, and a LEARN_MORE or BOOK button to
     the matching page (`utm_content=post-week-N` is added for you). No deals, discounts, prices or codes.
   - `why`: a reason per key. `manual`: anything only a person can do.
   The save is rejected with the reason when a rule is broken. Fix it and save again.
4. `gbp_optimize_propose(domain, slug)` checks the listing fields with Google's validate-only call and sends
   nothing. It returns the change id, the preview and the documents. If Google refuses the description (common on
   hotel profiles, where Google writes its own), the rest is kept and the description becomes a manual note.
5. **Read the PDF** (`Business Profile Proposal - <Hotel> - <date>`) before showing it. Show the preview word for
   word, with the link to the PDF and XLSX, and ask which rows to approve. Stop.

**Locked fields** (business name, address, primary category) are never proposed. If they look wrong, put them in
`title` / `address` / `primary_category` in the draft with a reason. They become manual tasks in the document, with
the risk spelled out: an edit may trigger re-verification and take the profile offline.

## apply (a later message)
- **Everything approved:** `gbp_apply(change_file, confirm=<change id>)`.
- **Only some rows:** `gbp_change_subset(change_file, scope, note)` first. scope is `{"items": [ids]}`,
  `{"kinds": ["photo", "attribute", "lodging", "listing"]}`, and optionally `"exclude": [ids]`. note quotes the
  user's words. It writes a new signed file and marks the original "split". Then call `gbp_apply` on the new file
  with the same change id the user approved.
- **Posts:** each week's post is its own proposal. In that week, `gbp_optimize_propose_post(domain, slug, week)`,
  show it, and send it only after the user approves that change id. The API can't schedule posts.

Report each item: sent, skipped (the profile changed since the proposal), or failed. Show what Google read back.

## verify
`gbp_optimize_verify(domain, slug, change_id)` the next day and again after 7 days (`next_check` says when). Each
item comes back in plain words:
- **live**;
- **waiting for Google's review**;
- **overridden by Google** (Google put its own value back: getGoogleUpdated);
- **not live** (probably rejected).

Offer to try once more for an overridden item. Never fight Google on the same field more than twice.

## What the API can't do (manual in the Business Profile dashboard)
- Scheduled posts: we propose each week's post in its week instead.
- Questions and answers: the Q&A API is retired. Answer them in the dashboard or on Maps.
- Changing the name, address or primary category without re-verification risk.
- Booking clicks for hotels: the Performance API reports Reserve with Google bookings only.
- Hotel prices and free booking links: they come from the booking engine's connection to Google Hotel Ads, not
  the profile.
