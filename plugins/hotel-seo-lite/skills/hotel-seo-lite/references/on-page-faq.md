# on-page faq: questions guests ask

```
/hotel-seo-lite on-page faq <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

An FAQ answers what guests ask before they book, in their language, and can show in Google as questions and
answers. The lifecycle, approval rule and files are the engine's (`references/on-page.md`). This page covers only
what faq adds.

## What check flags
From the public pages, read once a day. An FAQ is a page of type FAQ, or a page with 3 or more questions, as headings or in an
accordion (Elementor's FAQ and accordion widgets).
- **No FAQ in a language** for a hotel (on the hotel's home page; the details say which languages have one).
- **Answers that go out of date:** a price, a year or a date in an answer.
- **Question keywords not answered:** keyword-map keywords of type "question" whose words are not on the site.
- FAQs shown without FAQPage structured data are listed by `schema`, not here.

## Drafts
The worklist gives a brief per hotel and language: the question keywords, the topics guests mention most in
reviews (from `gbp reviews` insights), the hotel facts and the usual hotel topics (check-in and check-out,
breakfast, parking, airport transfer, pets, children, Wi-Fi, pools and beach, cancellation).
- **No FAQ:** `{"finding": <id>, "faq": [{"q": "...", "a": "..."}], "why": "..."}` with 8 to 15 questions.
- **Not answered:** the same, one question per keyword.
- **Out of date:** `{"finding": <id>, "old": "<the sentence, word for word>", "new": "...", "why": "..."}`, the same
  answer without the price or date.
- Answers of 1 to 3 sentences, in the page's language. **Facts on the site or in the hotel facts only**; times,
  distances, prices and guest numbers only from the hotel facts. Anything else gets `[CONFIRM]`: the FAQ then waits,
  and is never written, until the hotel confirms (`add_facts` or the facts sheet) and it is proposed again.

## Apply
- A new FAQ is a **draft page** (never published). The web team puts it on the hotel's FAQ page (or creates one and
  links it from the menu or footer) and publishes it; publishing is a separate approval. Then run `schema` to add
  the FAQPage data.
- An out-of-date sentence is changed in place with `replace-text`. Undo puts it back.

## Verify
New FAQs: the draft exists on the site. Changed sentences: the public page shows the new text.
