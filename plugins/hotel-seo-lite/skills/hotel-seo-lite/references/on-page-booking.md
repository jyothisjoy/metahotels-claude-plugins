# on-page booking: the path to booking

```
/hotel-seo-lite on-page booking <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Every page should make booking direct one tap away, in the guest's language, for the right hotel. The lifecycle,
approval rule and files are the engine's (`references/on-page.md`). This page covers only what booking adds.

## What check flags
Per hotel and language, every page of the hotel (in a group, the group's home page, the language's root, is left
out), read from the public site once a day:
- **No booking button:** no booking widget (Mirai `data-mirai-id`), booking-engine link or "Book" button (legal,
  booking and account pages left out).
- **Booking link in the wrong language:** a booking-engine link whose `lang=`, `language=` or `locale=` is not the
  page's language. Script widgets such as Mirai take their language from the page, which the HTML does not show.
- **Booking for another hotel:** a widget id of another hotel of the group. Each hotel's id is the one most of its
  pages use.
- **No way to call or message from a phone:** no dialable `tel:+...` link and no WhatsApp link on the hotel's home
  and contact pages. A broken `tel:` link does not count (see `nap`).
- **Booking clicks not counted in GA4:** no key event that looks like booking (book, reserve, purchase, checkout) in
  the snapshot's GA4 key events. Without such a snapshot the check says it was not checked.

## Drafts
A fix list per hotel and language: `{"finding": <id>, "accept": true, "why": "..."}` takes the suggested fix (the
link with the page's language, the hotel's widget id); `{"finding": <id>, "skip": true, "reason": "..."}` leaves it.

## Apply
- A booking link in a page's content: `replace-text` on each page it is on (the link with the page's language).
  Undo puts the old link back.
- Buttons, widgets and links in the header, footer or theme (on 80% or more of the pages), missing buttons, call
  links, the widget's hotel id and GA4 key events: tasks for the web team.

## Verify
The public page's booking link has the new language.
