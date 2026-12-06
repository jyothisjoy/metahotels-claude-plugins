# on-page freshness: text that goes out of date

```
/hotel-seo-lite on-page freshness <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Offers that ended, last year's dates and old prices make a site look abandoned and mislead guests. The lifecycle,
approval rule and files are the engine's (`references/on-page.md`). This page covers only what freshness adds.

## What check flags
Every page, read from the public site once a day, with its published and updated dates from its structured data:
- **Offer or event over:** an offer or event page (by type, or "offer", "deal", "package", "promo", "event" in its
  address; meetings and events pages are left out) whose dates are all past, or whose title or H1 has a past year.
- **Past year:** a past year in the title or H1, or next to offer and season words in the text ("Summer 2025").
  "Since 1998", "founded", "renovated in" and copyright lines are left out.
- **Price or discount in the text:** an amount with a currency ("EUR 120", "€99", "LE 500") or a discount
  ("20% off", "10% Rabatt", "10% Скидка"). Prices change; the booking engine shows the real one.
- **"New" for more than a year:** the title or H1 says new and the page was published over a year ago.
- **Before the season:** a seasonal page (keyword map type "seasonal") within 8 weeks of its keyword's peak month
  (Keyword Planner) and not updated in 6 months.

## Drafts
- **Update the text:** `{"finding": <id>, "old": "<text from \"sentences\", word for word>", "new": "...", "why":
  "..."}`, the same text without the past year, price or "new". No new dates or prices are made up.
- **Offer or event over:** `{"finding": <id>, "action": "unpublish", "why": "..."}`. Two items: the page goes back
  to draft, and its address redirects (301) to the offers page in the same language (else the hotel's home page).
- **Tasks:** `{"finding": <id>, "accept": true, "why": "..."}` for prices to check with the hotel and seasonal pages
  to refresh.

## Apply
Each change is its own item and is approved on its own: text through `replace-text`, the page status through the
status tool, the redirect through the redirect plugin. Approving only the redirect writes only the redirect. Undo
puts text and status back; a created redirect is removed by hand.

## Verify
Text: the public page shows the new text. Status: the site reports the page as draft. Redirect: the old address
lands on the offers page.
