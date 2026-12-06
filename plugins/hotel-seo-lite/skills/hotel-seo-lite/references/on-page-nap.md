# on-page nap: name, address and phone

```
/hotel-seo-lite on-page nap <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

Google and guests trust a hotel whose name, address and phone are the same everywhere. The lifecycle, approval rule
and files are the engine's (`references/on-page.md`). This page covers only what nap adds.

## The reference
The hotel's **Business Profile** is the correct version: its name, address and phones as last read by
`gbp optimize` (run that first; a hotel without it is not checked). The user confirms it by approving the change.
Phones are compared however they are written: `+20 100 250 6200`, `0020 100...`, `010 02506200` and
`0100 250 62 00-3` (a range of lines) are the same number.

## What check flags
Per hotel and language, every page of the hotel (in a group, the language's root, which is the group's home and
shows every hotel, is left out):
- **A phone that is not the hotel's:** another hotel's, or one not on the profile.
- **The hotel's phone is not shown** on its home or contact page.
- **A phone link phones cannot dial:** a `tel:` link with spaces, brackets or letters; it must be `tel:+<digits>`.
- **Structured data differs from the profile:** the Hotel node's name, telephone or street address.
- **The hotel's name** is on none of its pages in that language (languages in another script are left out).

A phone or link found on 80% or more of the hotel's pages in a language is in the header or footer.

## Drafts
- `{"finding": <id>, "accept": true, "why": "..."}` takes the profile's version.
- `{"finding": <id>, "phone": "<another profile phone>", "why": "..."}` when the page should show another of the
  profile's phones. Only profile phones are accepted.
- Skip with the reason when the other number is right (a WhatsApp or reservations line).

## Apply
- A phone in a page's content: `replace-text` in phone mode (every way the number is written), on each page it is on.
- Header and footer phones and links (theme options, Elementor Templates > Theme Builder), missing phones and names:
  tasks for the web team.
- Structured data: run `on-page schema`, which writes the Hotel node from the Business Profile.
- Undo puts the old number back.

## Verify
The public page shows the profile's number.
