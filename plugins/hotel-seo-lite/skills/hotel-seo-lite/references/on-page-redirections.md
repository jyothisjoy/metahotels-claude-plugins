# on-page redirections: broken addresses and redirects that go wrong

```
/hotel-seo-lite on-page redirections <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Addresses guests, links or Google still ask for that end in "page not found", and redirects that go wrong. The
lifecycle, approval rule and files are the engine's (`references/on-page.md`). This page covers only what
redirections adds.

## What check reads
- The crawl: error pages (4xx, 5xx) and the pages of the site that link to them; redirects the crawl followed.
- Search Console: pages of the snapshot with clicks or impressions, and URL Inspection rows "Not found (404)".
- The site's 404 log, through the WordPress MCP (`redirects-404-log`, Meta MCP 1.8.2+): Rank Math's 404 Monitor or
  the Redirection plugin's log. Addresses with at least 2 visits in 180 days that are not yet redirected. When the
  site has no such tool, or logging is off, check says so in its warnings and goes on without it.
- The live sitemap (read once a day).
- The rules of the redirect plugin (`redirects-list`): where each sends visitors.

An address the crawl did not reach is checked with one request (redirects not followed), at most 300 a day, the
most visited first; the answers are kept for the day. An address that answers or already redirects is left alone.
Files (images, PDFs...), attack probes (`wp-login.php`, `xmlrpc.php`, `.env`...) and WordPress system paths are
never redirected. Each address is placed in a hotel and language by its path; others are left out of the scope.

## What check flags
One finding per address, with every source as evidence, named by the strongest:
- **Broken page still linked** from the site (`rd_broken_linked`);
- **Broken page Google still shows** (`rd_broken_search`);
- **Broken address in the 404 log** (`rd_404_log`);
- **Broken page listed in the sitemap** (`rd_sitemap_broken`).
Fix: a 301 to the live, indexable page in the same language whose address is most like it (an old
`/rooms/deluxe-room.html` to `/rooms/deluxe/`), else the nearest live page above it, else the language's home.

- **Redirect chains** (`rd_redirect_chain`): the first redirect is pointed straight to the final page. When the
  redirect is not in the redirect plugin (the server, Cloudflare or the theme makes it), a task.
- **Redirect loops** (`rd_redirect_loop`): a task naming the redirects.
- **A rule that sends visitors to a broken page** (`rd_redirect_to_broken`): the rule is pointed to a live page.

## Drafts
The code decides each fix; the worklist gives the reason for the target and up to 3 "alternatives". Send
`{"finding": <id>, "accept": true, "why": "..."}`, where "why" is one or two plain sentences for the hotel. To send
the address elsewhere: `{"finding": <id>, "target": "<url>", "why": "..."}`; the target must be a live, indexable
page of the crawl in the same language. Choose the page the guest wanted (an old room to that room or the rooms
page, an old offer to the offers page), not home when a closer page exists.

Leave an address as it is with `{"finding": <id>, "skip": true, "reason": "..."}` when a 404 is the right answer:
spam left by a hack (addresses in another script or full of product names), test or attack addresses, a page
removed on purpose that nobody links to. Redirecting those to the home page looks like a soft 404 to Google.

## Apply
- Each redirect is a 301 through `redirects-create`, in whichever redirect plugin the site uses (Redirection, Rank
  Math or Yoast Premium; Redirection first when several are active). An existing rule for the address is updated.
- No redirect plugin, or a redirect made by the server: a task for the web team.
- Undo does not remove a created redirect: delete it in the redirect plugin.

## Verify
Verify opens each old address and checks it lands on the new page. Search Console's Page indexing report drops the
404s over the following weeks.
