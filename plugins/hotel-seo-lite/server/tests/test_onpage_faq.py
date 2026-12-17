"""on-page faq: no FAQ in a language, answers that go out of date, question keywords not answered; new FAQs as
draft pages, answers from facts only."""
import csv
import json

import pytest

from hotel_seo_tools.onpage import apply, changes, engine

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

FAQ = ('<h2>What time is check-in?</h2><p>Check-in is from 14:00 and check-out until 12:00.</p>'
       '<h2>Is there parking?</h2><p>Parking costs USD 10 a day.</p>'
       '<h2>Do you have a pool?</h2><p>Yes, a heated pool, open since 2019.</p>')


@pytest.fixture
def faqsite(site, swp):
    swp.posts[swp._post(U('/contact/'))[0]]['body'] = FAQ
    with open(site / 'keyword-map.csv', 'a', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        for kw in ('is breakfast included', 'what time is check in'):
            w.writerow(['en-GB', 'en', kw, '', 'question', 90, 1, 'medium', '', '', U('/contact/'), 'create', '', '',
                        '', '', '', '2026-12-05'])
    return site


def _check(site):
    engine.check(site, 'faq')
    return json.loads((engine.current_run(site, 'faq') / 'check.json').read_text(encoding='utf-8'))


def _fs(chk, code):
    return [f for p in chk['pages'] for f in p['findings'] if f['code'] == code]


def test_check_finds_each_problem(faqsite, swp):
    chk = _check(faqsite)
    assert sorted(f['lang'] for f in _fs(chk, 'faq_missing')) == ['ar', 'ru']
    assert 'English' in _fs(chk, 'faq_missing')[0]['detail']
    stale = {f['question']: f['detail'] for f in _fs(chk, 'faq_stale')}
    assert 'a price' in stale['Is there parking?'] and '2019' in stale['Do you have a pool?']
    assert 'What time is check-in?' not in stale                     # a time is not a date
    un = _fs(chk, 'faq_unanswered')[0]
    assert un['unanswered'] == ['is breakfast included']


def test_drafts_are_checked(faqsite, swp):
    chk = _check(faqsite)
    ru = next(f for f in _fs(chk, 'faq_missing') if f['lang'] == 'ru')['id']
    few = engine.save_drafts(faqsite, 'faq', [{'finding': ru, 'faq': [{'q': 'Есть ли парковка?', 'a': 'Да.'}],
                                               'why': 'x'}])
    assert '8 to 15 questions' in ' '.join(few['rejected'][0]['errors'])
    st = next(f for f in _fs(chk, 'faq_stale') if 'parking' in f['question'])['id']
    bad = engine.save_drafts(faqsite, 'faq', [{'finding': st, 'old': 'Parking is free.', 'new': 'x', 'why': 'x'}])
    assert 'word for word' in ' '.join(bad['rejected'][0]['errors'])


def test_propose_apply(faqsite, swp):
    chk = _check(faqsite)
    st = next(f for f in _fs(chk, 'faq_stale') if 'parking' in f['question'])['id']
    un = _fs(chk, 'faq_unanswered')[0]['id']
    drafts = [{'finding': st, 'old': 'Parking costs USD 10 a day.', 'new': 'Parking is available at the hotel.',
               'why': 'Prices change.'},
              {'finding': un, 'faq': [{'q': 'Is breakfast included?', 'a': 'Breakfast is included in every rate. '
                                       '[CONFIRM]'}], 'why': 'Guests search for it.'}]
    assert not engine.save_drafts(faqsite, 'faq', drafts)['rejected']
    res = engine.propose(faqsite, 'faq', render=False)
    assert res['changes'] == 1 and res['needs_confirm'] == 1
    cid = res['change_id']
    changes.approve(faqsite, cid, 'all', '"approve all" (user, 6 Dec)')
    assert apply.apply(faqsite, cid, cid)['written'] == 1
    assert 'Parking is available at the hotel.' in swp.posts[swp._post(U('/contact/'))[0]]['body']
    assert not swp.drafts                                            # the [CONFIRM] FAQ waits


def test_faq_read_from_jetkit_accordion_not_the_footer():
    from hotel_seo_tools.onpage.activities import faq
    page = ('<div data-elementor-type="wp-page"><div class="jkit-accordion">'
            '<div class="card"><span class="title">What time is check-in?</span><div class="card-body">At 3 pm.</div></div>'
            '<div class="card"><span class="title">Do you allow pets?</span><div class="card-body">No.</div></div>'
            '<div class="card"><span class="title">How much is a chalet?</span><div class="card-body">400 AED.</div>'
            '</div></div></div>'
            '<div data-elementor-type="footer"><div class="e-n-accordion"><details><summary>Quick Links</summary>'
            '<a href="/">Home</a></details></div></div>')
    qa = faq._qa(page)
    assert [q for q, _ in qa] == ['What time is check-in?', 'Do you allow pets?', 'How much is a chalet?']
    assert qa[2][1] == '400 AED.'
    assert 'breakfast' in faq.missing_topics(qa, 'en') and 'pets' not in faq.missing_topics(qa, 'en')
