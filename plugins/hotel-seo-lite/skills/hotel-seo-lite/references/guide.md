# /hotel-seo-lite guide [<command> | <question>]

Explains how to use the plugin. **Read only:** it calls no API, runs no command and changes nothing.
`/hotel-seo-lite help` and `/hotel-seo-lite` with no argument both start here.

Write for someone who is not an SEO specialist: plain English, short sentences, no jargon without a few words on
what it means, British spelling, no em dashes.

## 1. No argument: the overview

Show these four parts, in this order, then ask what they would like to do.

**What it does (two sentences).** hotel-seo-lite sets up a hotel website once (its hotels, languages and the
countries guests come from), then does keyword research, checks and fixes the pages in every language (titles and descriptions, images,
structured data, language setup, indexing, links, headings, room pages, FAQs, location, out-of-date text, name,
address and phone, and the path to booking), improves each hotel's Google Business Profile and its review replies,
and ends with a final report. Nothing is written to a website or sent to Google until you approve it in a later
message.

**The commands, in the order you usually need them.** Show the "Commands" table below as it is.

**Safety rules (three bullets).**
- Every change is proposed first, as a PDF and a spreadsheet. It goes live only after you approve its change id in
  a later message. You can approve all of it or only some rows, languages or hotels.
- Paid searches (Serper) run only after you agree to the credit count.
- Passwords, keys and tokens are never shown or typed in the chat.

**Where you are.** When the work folder (the folder Claude was started in; in the desktop app
`~/Documents/MetaHotels SEO`) holds site folders, list each one and what has been done, then suggest the next
command. A site folder is any folder with a `site.json`. Look for:

| Done | Found in `<domain>/` |
|---|---|
| crawl | `crawl-<date>/` |
| initiate-seo | `site.json` and `snapshot-<date>/` |
| keywords | `keyword-research-<date>/` |
| on-page (each activity) | `onpage/<activity>/<date>/` with a `check.json` (titles, alt-text, schema, hreflang, indexing, internal-links, headings, rooms, faq, location, freshness, nap, booking, redirections) |
| gbp optimize | `gbp/optimize/<date>/` (in a group: `hotels/<slug>/gbp/optimize/<date>/`) |
| gbp reviews | `gbp/reviews/<date>/` (in a group: `hotels/<slug>/gbp/reviews/<date>/`) |
| report | `report/SEO Report - <name> - <date>.pdf` |

Give the latest date for each. Name proposals still waiting for an approval: an on-page `change-<id>.json` with
status "proposed", or a Business Profile `gbp-change-<date>-<id>.json` with no apply after it. Business Profile
proposals expire 24 hours after they are made; after that, propose again. For on-page, list the activities checked and the ones not yet
checked. Suggest the first step that is missing, in the order of the table; when most of the work is done, suggest
`/hotel-seo-lite report <domain>`. If there is no site folder yet, suggest `/hotel-seo-lite init --check`, then
`/hotel-seo-lite initiate-seo <domain>`. Without file tools (desktop chat), skip this part.

## 2. A command name: how that command works

For example `guide keywords`, `guide on-page alt-text`, `guide gbp reviews`. Read that command's reference file
(the "Read first" column of SKILL.md), then explain it in this shape. Keep it under about 25 lines.

1. **What it does**, in two or three sentences.
2. **How to run it:** the usage line, each option in a few words, and two real-looking examples.
3. **What it needs first** (see the table below).
4. **What happens, step by step**, including what you will be asked and where it stops for your approval.
5. **What you get:** the documents and where they are saved.
6. **How long** it takes and anything that costs money.
7. **What it can't do** (manual tasks), when the reference lists any.

Don't run the command. End with the exact line to type to start it.

## 3. A question: answer it

For example "guide how do I approve only the Arabic changes?" or "guide why was my photo rejected?". Answer from the
reference files, in a few lines, and name the command and the step. If the references don't cover it, say so
rather than guess.

## Commands

| Command | What it does | Needs first | Time | Asks for approval |
|---|---|---|---|---|
| `init` | Sets up this computer: crawler, Google sign-in, API keys, site logins. `init --check` only checks. | nothing | 5-10 min | no (it changes no website) |
| `crawl <domain>` | Reads every page of the site, the way Google does. | init | 10-30 min | no |
| `initiate-seo <domain>` | Crawls, finds the hotels and languages, asks you to confirm them and their guests' countries, then saves Search Console, GA4, Business Profile and nearby places data per hotel and language. | init | 20-50 min | one confirmation of the hotels and markets |
| `site <domain>` | Shows the saved hotels, languages, paths and markets as a table, and corrects them. Also sets the review sign-off and contact. | initiate-seo | 1 min | no |
| `keywords <domain>` | Keyword research per hotel and guest country, in that country's language. A keyword map (which page should rank for what), a PDF per hotel and a spreadsheet. | initiate-seo | 20-60 min per hotel | only before paid Serper checks (`--serp`) |
| `on-page titles <domain>` | Checks and rewrites page titles and meta descriptions in every language. | initiate-seo (keywords is better) | check 5 min, propose 20-60 min | yes, before anything is written to the site |
| `on-page alt-text <domain>` | Checks and rewrites image descriptions in every language, after looking at each image. | initiate-seo | as titles | yes, before anything is written to the site |
| `on-page schema <domain>` | Checks the structured data Google reads (hotel, rooms, restaurants, FAQ) in every language and adds what is missing, from confirmed facts only. | initiate-seo, and `gbp optimize check` for the hotel's address and phone | check 5 min, propose 15-30 min | yes, before anything is written to the site |
| `on-page hreflang <domain>` | Checks that each page's language versions point to each other correctly, so guests see their own language in search, and fixes the links through the language plugin. | initiate-seo | check 5 min, propose 10-20 min | yes, before anything is written to the site |
| `on-page indexing <domain>` | Checks which pages Google may show: junk pages open to search, important pages hidden, the sitemap. Never hides a page guests search for. | initiate-seo (keywords is better) | check 5 min, propose 10-20 min | yes, before anything is written to the site |
| `on-page internal-links <domain>` | Checks that every page is linked from the site, main pages are close to the home page and links go to the right language; adds up to 3 links per page by turning phrases already on other pages into links. | initiate-seo (keywords is better) | check 5 min, propose 20-40 min | yes, before anything is written to the site |
| `on-page headings <domain>` | Checks each page's headings: one clear main heading with the keyword, in the right language, no skipped levels; rewrites heading text in every language. | initiate-seo (keywords is better) | check 3-5 min, propose 20-40 min | yes, before anything is written to the site |
| `on-page rooms <domain>` | Checks each room page for thin or copied text, missing basics (size, beds, guests, view), a booking button and photos; writes new room text from facts on the site and in the hotel facts, saved as a draft. | initiate-seo (keywords and hotel facts are better) | check 3-5 min, propose 30-60 min | yes, before anything is written to the site |
| `on-page faq <domain>` | Checks each hotel has an FAQ in every language, answers without prices or dates, and answers to the questions guests search for; writes questions and answers from facts only, saved as a draft. | initiate-seo (keywords, hotel facts and gbp reviews are better) | check 3-5 min, propose 20-40 min | yes, before anything is written to the site |
| `on-page location <domain>` | Checks each hotel has, in every language, a section on getting here and what is nearby, a map, its address and the landmarks guests search for, and that every distance is confirmed by the hotel; writes the section from nearby places, distances marked [CONFIRM]. | initiate-seo (gbp optimize and hotel facts are better) | check 3-5 min, propose 20-40 min | yes, before anything is written to the site |
| `on-page freshness <domain>` | Finds offers and events that are over, past years, prices and discounts in the text, pages called new for over a year, and seasonal pages to update before their peak; updates the text, or unpublishes an ended offer and redirects it to the offers page. | initiate-seo (keywords give the seasons) | check 3-5 min, propose 10-30 min | yes, each change on its own |
| `on-page nap <domain>` | Checks each hotel's name, address and phone against its Business Profile on every page and in its structured data, and phone links phones cannot dial; changes phones in page content, the rest as tasks. | gbp optimize | check 3-5 min, propose 5-10 min | yes, before anything is written to the site |
| `on-page booking <domain>` | Checks every page has a booking button for the right hotel, booking links open in the page's language, guests can call or message from a phone, and booking clicks count in GA4; fixes links in page content, the rest as tasks. | initiate-seo (a snapshot with GA4 is better) | check 3-5 min, propose 5-10 min | yes, before anything is written to the site |
| `on-page redirections <domain>` | Finds addresses that end in "page not found" (crawl, Search Console, the site's 404 log, the sitemap), redirect chains and loops, and redirects to broken pages; redirects each to the most alike live page in the same language through the site's redirect plugin. | initiate-seo (a snapshot with Search Console is better) | check 3-10 min, propose 5-10 min | yes, before anything is written to the site |
| `on-page status <domain>` | Per hotel and language: last checks, open problems, changes proposed, applied and live. | an on-page check | 1 min | no |
| `gbp optimize <domain>` | Scores each hotel's Google Business Profile in 10 areas and proposes fixes (website link, description, categories, amenities, photos, a 4-week post plan). | initiate-seo and a linked profile | check 2-5 min, propose 15-30 min | yes, before anything is sent to Google |
| `gbp reviews <domain>` | Drafts replies to Google reviews in each guest's language, makes a sheet the hotel can edit, sends after approval, and writes a monthly Review Insights summary. | a linked profile | 10-30 min | yes, before any reply is sent |
| `report <domain>` | The final report for the hotel: what changed on the site, what is still open and who fixes it, keywords, Business Profile and reviews, proposals waiting for approval. From the saved results; changes nothing. | on-page checks, keywords, gbp optimize (whatever has run) | 1 min | no |
| `guide [<command>]` | This help. | nothing | instant | no |

Every command is typed as `/hotel-seo-lite <command>`. Steps of the commands that change something:
`check` (find problems, changes nothing), `propose` (make the document, changes nothing), `apply <change-id>`
(only after your approval in a later message), `verify` (check the change is live) and, for on-page, `undo`.

## The usual order

1. `/hotel-seo-lite init` once per computer, then `/hotel-seo-lite init --check` whenever something looks wrong.
2. `/hotel-seo-lite initiate-seo <domain>` once per site. Corrections later with `/hotel-seo-lite site <domain>`.
3. `/hotel-seo-lite keywords <domain>`: which searches each hotel should win, per guest country.
4. `/hotel-seo-lite on-page titles <domain>`, then `alt-text`, `schema`, `hreflang`, `indexing`, `internal-links`, `headings`, `rooms`, `faq`, `location`, `freshness`, `nap`, `booking` and `redirections` the same way.
5. `/hotel-seo-lite gbp optimize <domain>` and `/hotel-seo-lite gbp reviews <domain>`: any time after step 2.
   Set each hotel's review sign-off first (`/hotel-seo-lite site <domain>`).
6. `/hotel-seo-lite report <domain>`: the final report for the hotel, after a round of work.

## Approving a change (the same for every command)

- The proposal shows a **change id** (for example `739087b5`) and the PDF and spreadsheet to read. A Business
  Profile change id is valid for 24 hours.
- In your next message, say what to approve: "approve 739087b5", "approve 739087b5, only the website link",
  "approve 739087b5 for Russian and German", "approve 739087b5 except the Arabic rows".
- Arabic or any language marked "review required" is applied only when you name it.
- Review replies flagged for the manager (safety, illness, theft, legal threats and similar) are never covered by
  "approve all". Name each one.
- A change that someone else made on the site or the profile since the proposal is skipped, never overwritten.
- Website changes can be undone (`on-page <activity> <domain> undo <batch-id>`). Business Profile changes can't be
  undone automatically; propose the old value again.

## Common questions

- **"Nothing happened after I approved."** Approval must come in a message after the proposal. Approve the change id
  again in a new message.
- **"The Google tools are missing."** Run `/mcp` to reconnect `hotel-seo-lite-gsc` and `hotel-seo-lite-ga4` after
  the Google sign-in.
- **"A hotel isn't linked to its Business Profile."** `gbp optimize ... check` lists it with the fix: link it, or ask
  the hotel to add metahotels.m@gmail.com as a manager.
- **"The change isn't live yet."** Website: purge the cache, then `verify`. Business Profile: Google reviews edits;
  `verify` the next day and again after 7 days.
- **"Should I approve this old proposal?"** Not if a newer check no longer finds its problems: `report` marks
  such proposals "out of date: do not approve". Run the check and propose again.
- **"I need one document for the hotel."** `/hotel-seo-lite report <domain>` (or `--hotel <slug>` for one hotel).
- **"It found the wrong hotels."** Correct them with `/hotel-seo-lite site <domain>`.
