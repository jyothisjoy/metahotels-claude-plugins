"""gbp reviews: drafts per review language (dialect, register, stars-only), the sign-off, 1-2 star rules, needs_manager
kept out of any approval of "all", edited reviews, the sheet round trip with Arabic text, propose / subset / apply, and
insights (topic counting, render). Google is the fake API in gbp_fake (no network)."""
import json

import pytest

from hotel_seo_tools import gbp_insights as gi, gbp_reviews as gr, gbp_write

import gbp_fake as F
from gbp_fake import google  # noqa: F401 - fixture

SIGN = 'Omar, Guest Relations Manager'


@pytest.fixture
def site(tmp_path):
    return F.bluebay(tmp_path)


def _drafts(site):
    res = gr.pending(site, 'alpha')
    assert res['checked'], res
    return res, json.loads(open(res['drafts_file'], encoding='utf-8').read())


def _by_id(d):
    return {r['review_id']: r for r in d['replies']}


REPLIES = {
    'r1': f'Thank you, Laura! We are glad the sea view from the Deluxe room made your stay, and we will pass your kind '
          f'words to Omar at reception. {SIGN}',
    'r2': f'Mark, we are sorry the room was not clean and that no one picked up the phone. That is not the welcome we '
          f'want to give. Please write to us at stay@bluebay.com so we can look into it. {SIGN}',
    'r3': f'Ольга, спасибо за Ваш отзыв! Мы рады, что Вам понравились чистые номера и завтрак. Будем рады видеть Вас '
          f'снова. {SIGN}',
    'r4': f'شكرا يا محمد على كلامك الحلو، مبسوطين إن الفطور والفريق عجبوك، ومستنيينك تاني. {SIGN}',
    'r5': f'Wir bedauern sehr, dass Sie nach dem Abendessen krank wurden und das Zimmer laut war. Bitte schreiben Sie '
          f'uns an stay@bluebay.com, damit unser Manager mit Ihnen sprechen kann. {SIGN}',
    'r6': f'Anna, thank you for updating your review after your second visit. We are glad the pool was ready for you '
          f'and that breakfast still hit the spot. {SIGN}',
    'r7': f'Thank you for the five stars. We hope to welcome you back soon. {SIGN}',
}


def _fill(d, replies=REPLIES):
    for r in d['replies']:
        r['reply'] = replies.get(r['review_id'], '')
    return d


def _write(res, d):
    open(res['drafts_file'], 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False))


# ---------------------------------------------------------------- drafts

def test_pending_detects_language_dialect_register_and_flags(site, google):
    res, d = _drafts(site)
    rows = _by_id(d)
    assert 'r8' not in rows                         # answered, not edited since
    assert {k: rows[k]['language'] for k in rows} == {'r1': 'en', 'r2': 'en', 'r3': 'ru', 'r4': 'ar', 'r5': 'de',
                                                      'r6': 'en', 'r7': 'en'}
    assert rows['r7']['stars_only'] and rows['r4']['dialect'] == 'egyptian'
    assert rows['r3']['register'] == 'formal' and rows['r5']['register'] == 'formal'
    assert rows['r6']['edited'] and rows['r6']['reason'].startswith('the guest edited')
    assert rows['r5']['needs_manager'] and rows['r5']['manager_reasons'] == ['health']
    assert rows['r2']['check_with_user_first'] and not rows['r2']['needs_manager']
    assert d['signoff'] == SIGN and d['contacts']['email'] == ['stay@bluebay.com']
    assert res['needs_manager'][0]['review_id'] == 'r5'
    assert '/gbp/reviews/' in res['drafts_file'].replace('\\', '/')
    only_low = gr.pending(site, 'alpha', stars='1-2')
    assert {r['review_id'] for r in only_low['reviews']} == {'r2', 'r5'}


def test_stars_only_review_takes_the_profile_language(site, google):
    google.loc['languageCode'] = 'ar'
    _, d = _drafts(site)
    assert _by_id(d)['r7']['language'] == 'ar'


def test_clean_drafts_pass_lint(site, google):
    res, d = _drafts(site)
    _write(res, _fill(d))
    chk = gr.check_drafts(res['drafts_file'])
    assert chk['problems'] == [] and chk['ready'], chk['problems']
    assert set(chk['by_language']) == {'en', 'ru', 'ar', 'de'}
    assert chk['needs_manager'] == ['r5'] and chk['review_sheet']


def _lint(rid, reply, d, **over):
    review = dict(_by_id(d)[rid], **over)
    return gr.lint_reply(reply, review, d['hotel'], d['city'], d['contacts'], d['signoff'], d['keywords'])['problems']


def test_reply_language_must_match_the_review(site, google):
    _, d = _drafts(site)
    p = _lint('r3', f'Thank you, Olga, for your kind words about the rooms and breakfast. {SIGN}', d)
    assert any('the review is in Russian' in x for x in p)
    p = _lint('r5', f'We are sorry you fell ill. Please email stay@bluebay.com. {SIGN}', d)
    assert any('the review is in German' in x for x in p)


def test_sign_off_is_applied(site, google):
    _, d = _drafts(site)
    assert _lint('r1', REPLIES['r1'], d) == []
    p = _lint('r1', REPLIES['r1'].replace(SIGN, '').strip(), d)
    assert any('sign-off' in x for x in p)


def test_one_and_two_star_rules(site, google):
    _, d = _drafts(site)
    p = _lint('r2', f'Mark, the room was cleaned before you arrived, as you were told. {SIGN}', d)
    joined = ' '.join(p)
    assert 'argues with the guest' in joined and 'needs an apology' in joined and 'offline contact' in joined
    p = _lint('r2', f'Mark, we are sorry. Your booking number 88231 is noted; email stay@bluebay.com. {SIGN}', d)
    assert any('booking or personal detail' in x for x in p)
    # a contact that is not confirmed
    p = _lint('r2', f'Mark, we are sorry about the room. Please email manager@gmail.com. {SIGN}', d)
    assert any('not a confirmed hotel contact' in x for x in p)


def test_review_contact_from_site_json_is_allowed(tmp_path, google):
    site = F.bluebay(tmp_path, contact='guestrelations@bluebay.com')
    _, d = _drafts(site)
    assert d['contacts']['email'][0] == 'guestrelations@bluebay.com'
    assert _lint('r2', f'Mark, we are sorry the room was not clean. Please write to guestrelations@bluebay.com so we '
                       f'can put it right. {SIGN}', d) == []


def test_german_and_russian_replies_stay_formal(site, google):
    _, d = _drafts(site)
    p = _lint('r3', f'Ольга, спасибо тебе за отзыв! Рады, что тебе понравился завтрак. {SIGN}', d)
    assert any('informal' in x for x in p)
    p = _lint('r5', f'Es tut uns leid, dass du krank wurdest. Schreib uns an stay@bluebay.com. {SIGN}', d)
    assert any('informal' in x for x in p)
    # a guest who wrote with du gets du
    assert not any('informal' in x for x in _lint('r5', f'Es tut uns leid, dass du krank wurdest. Schreib uns an '
                                                        f'stay@bluebay.com. {SIGN}', d, register='informal'))


def test_edited_review_reply_acknowledges_the_update(site, google):
    _, d = _drafts(site)
    assert _lint('r6', REPLIES['r6'], d) == []
    p = _lint('r6', f'Anna, we are glad the pool and the breakfast were good. {SIGN}', d)
    assert any('acknowledge the update' in x for x in p)


def test_one_keyword_at_most(site, google):
    _, d = _drafts(site)
    p = _lint('r1', f'Thank you, Laura! Glad the sea view room at our beach hotel dubai was a hit. {SIGN}', d)
    assert any('one natural keyword at most' in x for x in p)


# ---------------------------------------------------------------- propose and approval

def test_needs_manager_is_never_in_an_approval_of_all(site, google):
    res, d = _drafts(site)
    _write(res, _fill(d))
    out = gr.propose_replies(res['drafts_file'])
    assert out['proposed'], out
    kinds = {p['kind']: p for p in out['proposals']}
    assert set(kinds) == {'replies', 'needs the manager'}
    assert kinds['needs the manager']['review_ids'] == ['r5'] and 'r5' not in kinds['replies']['review_ids']
    mgr = json.loads(open(kinds['needs the manager']['change_file'], encoding='utf-8').read())
    assert gbp_write.select(mgr, 'all') == [] and gbp_write.select(mgr, {'stars': [2]}) == []
    assert gbp_write.select(mgr, {'items': ['review:r5']}) == ['review:r5']
    assert 'NEEDS THE MANAGER' in kinds['needs the manager']['preview']
    assert gbp_write.subset(kinds['needs the manager']['change_file'], 'all', 'approve all')['checked'] is False
    # approve by language, then by stars excluding one id
    main = kinds['replies']
    sub = gbp_write.subset(main['change_file'], {'langs': ['ar', 'ru']}, 'send the Arabic and Russian ones')
    assert sorted(sub['items']) == ['review:r3', 'review:r4']
    res2 = gbp_write.apply(sub['change_file'], main['change_id'])
    assert res2['status'] == 'applied' and [r['result'] for r in res2['results']] == ['sent', 'sent']
    sent = [c for c in google.calls if c[0] == 'PUT']
    assert {c[1].rsplit('/reviews/', 1)[1] for c in sent} == {'r3/reply', 'r4/reply'}


def test_partial_approval_by_stars_excluding_ids(site, google):
    res, d = _drafts(site)
    _write(res, _fill(d))
    main = next(p for p in gr.propose_replies(res['drafts_file'])['proposals'] if p['kind'] == 'replies')
    c = json.loads(open(main['change_file'], encoding='utf-8').read())
    assert gbp_write.select(c, {'stars': [5], 'exclude': ['review:r7']}) == ['review:r1', 'review:r4']
    assert sorted(gbp_write.select(c, 'all')) == ['review:r1', 'review:r2', 'review:r3', 'review:r4', 'review:r6',
                                                  'review:r7']


def test_apply_skips_a_review_changed_since_the_proposal(site, google):
    res, d = _drafts(site)
    _write(res, _fill(d))
    main = next(p for p in gr.propose_replies(res['drafts_file'])['proposals'] if p['kind'] == 'replies')
    next(r for r in google.reviews if r['reviewId'] == 'r1')['reviewReply'] = {'comment': 'Answered by the hotel',
                                                                               'updateTime': '2026-12-05T08:00:00Z'}
    out = gbp_write.apply(main['change_file'], main['change_id'])
    results = [r['result'] for r in out['results']]
    assert out['status'] == 'partly applied' and results.count('skipped') == 1 and results.count('sent') == 5


# ---------------------------------------------------------------- the sheet

def test_sheet_round_trip_with_arabic_text(site, google):
    res, d = _drafts(site)
    _write(res, _fill(d))
    chk = gr.check_drafts(res['drafts_file'])
    from openpyxl import load_workbook
    wb = load_workbook(chk['review_sheet'])
    ws = wb['Replies']
    head = [c.value for c in ws[1]]
    rid, final, send = head.index('Review ID'), head.index('Final reply (edit here)'), head.index('Send? (Yes / No)')
    rows = {r[rid].value: r for r in ws.iter_rows(min_row=2)}
    assert rows['r4'][final].value == REPLIES['r4'] and rows['r4'][final].alignment.horizontal == 'right'
    assert rows['r5'][send].value == 'No' and rows['r2'][send].value == 'No'      # manager / complaint: No first
    edited = f'شكرا يا محمد، مبسوطين إن الفطور عجبك ونستناك تاني. {SIGN}'
    rows['r4'][final].value = edited
    rows['r5'][send].value = 'نعم'                    # Arabic "yes" accepted
    wb.save(chk['review_sheet'])
    back = gr.read_sheet(chk['review_sheet'])
    got = {r['review_id']: r for r in back['replies']}
    assert got['r4']['reply'] == edited and back['problems'] == []
    assert got['r5']['needs_manager'] and 'r2' not in got
    out = gr.import_sheet(chk['review_sheet'])
    assert {p['kind'] for p in out['proposals']} == {'replies', 'needs the manager'}
    assert gr.read_sheet(chk['review_sheet'])['replies'] == []          # marked Proposed


# ---------------------------------------------------------------- insights

def _raw(n_ru=4):
    rs = F.default_reviews()
    for i in range(n_ru):
        rs.append(F._review(f'ru{i}', 'FIVE', 'Очень вкусный завтрак, большой выбор. Номер чистый.', '2026-10-0' + str(i + 1)))
    rs.append(F._review('x1', 'TWO', 'The wifi was slow and the room was noisy at night. Is there parking?',
                        '2026-10-15'))
    rs.append(F._review('x2', 'ONE', 'Dirty bathroom, the staff were rude. Free parking was full.', '2026-10-20'))
    return rs


def test_insights_count_topics_and_markets():
    a = gi.analyse(_raw(), today=F.TODAY, lodging_flat={})
    t = a['topics']
    assert t['breakfast']['mentions'] == 8 and t['breakfast']['by_lang']['ru']['mentions'] == 5
    assert t['cleanliness']['criticised'] >= 2 and t['wifi']['criticised'] == 1 and t['noise']['criticised'] >= 2
    assert t['staff']['praised'] >= 2 and t['staff']['criticised'] >= 1
    ru = next(x for x in a['by_language'] if x['lang'] == 'ru')
    assert ru['reviews'] == 5 and ru['rating'] == 4.8
    nov = next(m for m in a['by_month'] if m['month'] == '2026-11' and m['lang'] == 'all')
    assert nov['reviews'] == 6 and nov['reply_rate_pct'] == 0.0
    assert any('parking' in q['text'] for q in a['handoff_candidates']['onpage'])
    assert any(x['field'] == 'parking.freeParking' for x in a['handoff_candidates']['gbp']) is False
    assert {x['topic'] for x in a['handoff_candidates']['hotel']} >= {'Cleanliness'}
    # one mention per review and topic, praise / criticism follows the sentence
    m = gi.mentions('The breakfast was great. Breakfast staff were rude.', 3)
    assert m['breakfast'][0] == 'praised' and m['staff'][0] == 'criticised'


def test_insights_topics_by_market():
    rs = [F._review(f'e{i}', 'FIVE', 'Great location and friendly staff.', '2026-11-0' + str(i + 1)) for i in range(6)]
    rs += [F._review(f'r{i}', 'FIVE', 'Очень вкусный завтрак!', '2026-11-1' + str(i)) for i in range(4)]
    a = gi.analyse(rs, today=F.TODAY)
    m = next(x for x in a['by_market'] if x['lang'] == 'ru')
    assert m['topic'] == 'Breakfast and food' and m['ratio'] == 2.5


def test_insights_render_and_paraphrase_rule(site, google):
    google.reviews = _raw()
    out = gi.data(site, 'alpha')
    assert out['checked'] and out['reviews'] == 14
    bad = gi.save_notes(site, 'alpha', {'examples': {'breakfast': {'praised': [
        'Очень вкусный завтрак, большой выбор']}}})
    assert not bad['saved'] and 'copies the review' in bad['errors'][0]
    ok = gi.save_notes(site, 'alpha', {
        'summary': 'Guests like the breakfast and the staff; cleanliness and noise come up in the low ratings.',
        'examples': {'breakfast': {'praised': ['Russian guests like how much choice there is at breakfast']},
                     'cleanliness': {'criticised': ['a bathroom was not clean on arrival']}},
        'handoffs': {'onpage': ['Add a parking question to the FAQ'], 'gbp': [], 'hotel': ['Check the night noise']}})
    assert ok['saved'], ok
    files = gi.render(site, 'alpha')
    assert files[0].endswith(f'Review Insights - Alpha Hotel Dubai - {gi._run(site, "alpha").name}.pdf')
    from openpyxl import load_workbook
    wb = load_workbook(files[1])
    assert 'Hotel team only' in wb.sheetnames and wb['Hotel team only']['A2'].value == 'Check the night noise'


# ---------------------------------------------------------------- the reference page's examples

def test_reference_examples_pass_lint():
    """Every example reply in references/gbp-reviews.md passes lint_reply, in its language, dialect and register."""
    import re
    from pathlib import Path
    md = (Path(__file__).parents[2] / 'skills' / 'hotel-seo-lite' / 'references' / 'gbp-reviews.md').read_text(
        encoding='utf-8')
    block = md.split('### Examples', 1)[1].split('\n## ', 1)[0]
    langs = {'English': 'en', 'Arabic': 'ar', 'Russian': 'ru', 'German': 'de'}
    found = []
    for head, body in re.findall(r'^(\w+, [^\n]*\d stars?[^\n]*):\n((?:> [^\n]*\n?)+)', block, re.M):
        lang = langs[head.split(',')[0]]
        stars = int(re.search(r'(\d) stars?', head).group(1))
        reply = ' '.join(x[2:].strip() for x in body.strip().splitlines())
        review = {'review_id': head, 'stars': stars, 'language': lang, 'register': 'formal',
                  'dialect': 'egyptian' if 'Egyptian' in head else 'gulf' if 'Gulf' in head else ''}
        out = gr.lint_reply(reply, review, 'Seaside Hotel', 'Hurghada',
                            {'email': ['guestrelations@hotel.com'], 'phone': []}, 'Ahmed, Guest Relations Manager')
        assert out['problems'] == [], (head, out['problems'])
        assert gr.language(reply.replace('Ahmed, Guest Relations Manager', '')) == lang, head
        found.append(lang)
    assert sorted(found) == sorted(['en', 'en', 'ar', 'ar', 'ru', 'ru', 'de', 'de'])


def test_manager_flags_ignore_lookalikes_and_kazakh_is_its_own_language():
    assert gr.manager_reasons('Отличные теннисные корты', 'Great tennis court and a lovely courtyard') == []
    assert gr.manager_reasons('We will see you in court', '') == ['legal threat']
    assert gr.manager_reasons('the staff were aggressive at the pool bar') == ['staff misconduct']
    assert gr.language('Жақсы демалыс орны ұнады') == 'kk'
    assert gr.language('Відпочивали в готелі в кінці червня') == 'uk'
    assert gr.language('Один из лучших отелей в Шарме.') == 'ru'
