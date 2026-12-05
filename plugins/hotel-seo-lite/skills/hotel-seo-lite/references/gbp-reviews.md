# gbp reviews: replies and review insights

```
/hotel-seo-lite gbp reviews <domain> [draft|sheet|import <xlsx>|propose|apply <change-id>|insights]
                                     [--hotel <slug>] [--since <days>] [--stars 1-5]
```

Replies to the hotel's Google reviews in the guest's own language, and a monthly summary of what guests say.
**Nothing is sent until the user approves that change id in a later message.** `gbp_apply` is the only sender.
Scope and the unlinked-hotel list are the same as `gbp optimize` (`references/gbp-optimize.md`).

Files: `<hotel dir>/gbp/reviews/<date>/`, holding the drafts file (review-replies-<date>.json), the Review Replies sheet,
the proposals, insights-data.json and the documents.

## Hotel settings (site.json, per hotel, optional)
- `review_signoff`: the name and role that end every reply, e.g. "Ahmed, Guest Relations Manager". Ask the user for
  one before drafting; until it is set, drafts are not checked for a sign-off.
- `review_contact`: the email or phone offered in replies to complaints, e.g. "guestrelations@hotel.com". Without
  it, only contacts in hotel-facts.json can be used.
Set them with `edit_site(domain, {"set_field": [{"hotel": "<slug>", "field": "review_signoff", "value": "..."}]})`.

## draft
1. `gbp_reviews_pending(domain, slug, since_days, stars)`: reviews with no reply, plus reviews the guest edited
   after the hotel replied. For each: stars, date, first name, **language**, Arabic **dialect** (Egyptian / Gulf),
   **register** (formal / informal), `stars_only`, `edited`, `needs_manager` with its reasons, and
   `check_with_user_first`. It writes the drafts file with the sign-off, contacts and keywords.
2. Write one reply per review in the drafts file (`reply`), then run `gbp_review_drafts_check(file)`. It runs
   `lint_reply` on every reply. Fix every problem and check again. **Never show a reply that has a problem.**
3. Show the user the 1-2 star and needs-manager replies first, then the rest, grouped by language.

### Reply rules
- **The review's language.** Write natively, never a translation. For a stars-only review, write a short reply in
  the profile's language.
- **Arabic:** follow the guest's dialect. Egyptian (كويس، اوي، عجبني، مستنيينك) and Gulf (وايد، زين، حيل،
  نتشرف) both read naturally. When the guest wrote in Modern Standard Arabic, reply in Modern Standard Arabic.
- **German and Russian:** formal (Sie / Вы, capital В) unless the guest wrote informally (du / ты).
- **Specific.** Name the room, outlet or staff member the guest praised. 2-4 sentences, 600 characters at most.
- **The sign-off at the end,** exactly as in site.json. The hotel name at most once. At most one natural keyword
  (a room type or landmark the guest mentioned).
- **Never:** prices, offers, codes, links, surnames, booking or room numbers, arguing, blaming the guest, or
  "as an AI" phrasing.
- **1-2 stars:** apologise, don't argue or explain away, give no booking details, and invite the guest to contact
  the hotel offline using a confirmed contact.
- **needs_manager:** safety, health (illness, food poisoning), theft, discrimination, staff misconduct and legal
  threats. Draft the reply, but the manager decides. These replies go in a separate proposal that an approval of
  "all" never covers. The user must name each one.
- **Edited reviews:** a new reply that acknowledges the update ("thank you for updating your review").

### Examples (fresh, not real reviews)
English, 5 stars ("the pool bar staff made our week"):
> Thank you, Sarah! We are so glad Karim and the pool bar team made your week, and that the sunsets from the
> terrace were part of it. We would love to welcome you back. Ahmed, Guest Relations Manager

English, 2 stars (a noisy room, slow check-in):
> David, we are sorry your room was noisy and that check-in took so long. That is not the stay we want for our
> guests. Please write to us at guestrelations@hotel.com so we can look into it properly. Ahmed, Guest Relations
> Manager

Arabic, Egyptian, 5 stars:
> شكرا يا منى على كلامك الجميل! مبسوطين اوي إن الأوضة والفطار عجبوكي، ومستنيينك تاني قريب. Ahmed, Guest Relations Manager

Arabic, Gulf, 2 stars (a dirty bathroom):
> نعتذر منك يا سالم عن مستوى نظافة الحمام، وهذا مو المستوى اللي نبيه لضيوفنا. نتمنى تتواصل معنا على
> guestrelations@hotel.com عشان نتابع الموضوع بنفسنا. Ahmed, Guest Relations Manager

Russian, 5 stars (formal):
> Ирина, спасибо Вам за тёплый отзыв! Мы очень рады, что Вам понравились вид на море из номера и завтраки на
> террасе. Будем рады видеть Вас снова. Ahmed, Guest Relations Manager

Russian, 1 star (formal):
> Андрей, приносим извинения за шум и долгое ожидание при заселении. Пожалуйста, напишите нам на
> guestrelations@hotel.com, чтобы мы могли во всём разобраться. Ahmed, Guest Relations Manager

German, 5 stars (formal):
> Vielen Dank für Ihre freundliche Bewertung! Es freut uns sehr, dass Ihnen das Spa und unser
> Frühstück gefallen haben. Wir freuen uns auf Ihren nächsten Besuch. Ahmed, Guest Relations Manager

German, 2 stars (formal):
> Es tut uns leid, dass Ihr Zimmer bei der Ankunft nicht sauber war. Bitte schreiben Sie uns an
> guestrelations@hotel.com, damit wir uns persönlich darum kümmern können. Ahmed, Guest Relations Manager

## sheet / import
For hotels that review replies themselves:
- `gbp_review_sheet(file)` writes the Review Replies sheet next to the drafts file. It has every review, the
  plugin's reply, a yellow "Final reply" column, "Send? (Yes / No)" and "Notes". Arabic is right-aligned. 1-2 star
  and needs-manager rows start at "No".
- `gbp_review_sheet_import(xlsx)` reads it back. It accepts yes / نعم / да / ja / oui / sì / tak. Every "Final reply" is linted again,
  and problems block it. When the sheet is clean, it makes the proposals: one for the replies and a separate one
  for needs-manager replies. The rows are marked "Proposed". The user still approves the change id in chat.

## propose / apply
`gbp_reviews_propose(file)` makes the proposals (sends nothing). Show every reply and each preview word for word.
Stop. In a later message the user approves:
- **all:** `gbp_apply(change_file, confirm=<id>)`. needs-manager replies are never part of "all".
- **a subset:** `gbp_change_subset(change_file, scope, note)` with `{"stars": [4, 5]}`, `{"langs": ["ar", "ru"]}`,
  `{"items": ["review:<id>"]}`, optionally `"exclude": [...]`. note quotes the user. Then `gbp_apply` on the new
  file with the approved id.
- **needs-manager:** only by naming each review (`{"items": ["review:<id>"]}`) on that proposal.

Report each reply: sent, skipped (the guest or someone else changed the review or reply since drafting), or failed.

## insights
A monthly summary per hotel, by language (the reviewer's language stands for the market).
1. `gbp_review_insights(domain, slug, months)` (read only) returns:
   - the rating and volume by month and language;
   - the reply rate and median reply time;
   - topic counts (rooms, cleanliness, breakfast, staff, pool, noise, Wi-Fi, location, value), praised and
     criticised, with short snippets;
   - topics by market ("Russian guests mention breakfast 2.5x more often");
   - hand-off candidates.
2. `gbp_review_insights_save(domain, slug, notes)`: a 1-2 sentence summary, 2-3 short **paraphrased** examples per
   topic in English (copying 6 or more words in a row from a review is rejected), and the hand-offs:
   - `onpage`: questions and confusions the website should answer (FAQ, rooms pages);
   - `gbp`: amenities guests mention that the profile doesn't list (for `gbp optimize`);
   - `hotel`: operational issues. These go in a section and sheet for the hotel team only, never published.
3. `gbp_review_insights_render(domain, slug)`: "Review Insights - <Hotel> - <date>" PDF and XLSX. Read the PDF
   before sharing it.

## Weekly drafts (offer it once)
Offer a weekly scheduled task. Every Monday, it runs `gbp reviews draft --since 7` for every linked hotel and sends
the user the drafts summary (counts by language and stars, needs-manager first). It **stops before propose**,
because sending always needs a person. Set it up with the scheduled-task tool only if the user says yes.

## What the API can't do
- Reply to Q&A: retired by Google; answer questions in the dashboard or on Maps.
- Report or flag a review: only in the dashboard ("Report review").
- See reviews from other sites (Booking.com, Tripadvisor): only Google reviews come through this API.
