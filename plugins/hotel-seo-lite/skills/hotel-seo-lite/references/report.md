# report: the final report

```
/hotel-seo-lite report <domain> [--hotel <slug>]
```

One document for the hotel at the end of a round of work: what changed on the site, what is still open and who
fixes it, the keywords, the Business Profile and the reviews. It reads only the results the other commands saved
(nothing is fetched again, no Google, Serper or WordPress calls), so it is as fresh as the last checks. Read only:
it changes nothing.

## Steps
1. Call `site_report(domain, hotel)` (hotel: a slug, or empty for the whole site).
2. If it returns an error (no `site.json`), tell the user to run `initiate-seo` first.
3. Report in plain words: the two file paths, then 3 to 5 headlines from the result: changes made and seen live,
   pages with open problems, tasks for the web team, proposals waiting for approval (name any marked out of date:
   they should not be approved), and what was not checked.
4. If some areas were checked long ago or never, say which command brings them up to date. Do not run checks
   unless the user asks.

## What is in it
- **At a glance:** per hotel and language: pages with open problems, tasks for the web team, changes made, changes
  seen live on the public page.
- **Per hotel** (and "The whole site" for pages of no single hotel, such as a group's home page):
  - what changed on the site: page, language, before and after, seen live or not yet;
  - problems still open: grouped by area and problem, with the number of pages, the languages, examples and what
    to do, and who does it (the web team, or a rewrite through the site connection after approval). A problem a
    written change fixed is left out;
  - keywords: per market, how many, high priority, on Google's first page now, the most searched;
  - Google Business Profile: the latest scorecard (good, can be better, needs fixing, not checked);
  - Google reviews: number, average rating, reply rate and speed, the topics guests talk about most.
- **Waiting for your approval:** the newest proposal of each area not yet applied, with its changes, web team tasks
  and facts to confirm. A proposal whose problems the latest check no longer finds is marked **out of date: do not
  approve**.
- **Not checked:** areas never checked, and the checks' own warnings (no keyword research for a market, no GA4
  data).
- **How this report was made:** the date of each area's latest check.

## Files
`<domain>/report/SEO Report - <owner> - <date>.pdf` and `.xlsx` (sheets: At a glance, Waiting, Open problems with
every page, Changes made, Keywords, Business Profile), and `report-<date>.json`.
