"""on-page freshness: offers that are over, past years, prices, "new" pages that are not; each change (text, page
status, redirect) its own item."""
import json
import re
from datetime import date

import pytest

from hotel_seo_tools.onpage import apply, changes, engine
from hotel_seo_tools.onpage.activities import freshness

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

LD = '<script type="application/ld+json">{"@type": "WebPage", "datePublished": "2024-02-01"}</script>'


@pytest.fixture
def dated(site, swp, monkeypatch):
    monkeypatch.setattr(freshness, 'today', lambda: date(2026, 12, 6))
    monkeypatch.setattr(freshness, 'OFFER_PATH', re.compile(r'/dining/'))      # the fixture has no offers page
    body = lambda path, html: swp.posts[swp._post(U(path))[0]].__setitem__('body', html)  # noqa: E731
    body('/dining/', '<h1>Summer dinner offer</h1><p>Valid until 31 August 2025. Book at the restaurant.</p>')
    body('/rooms/', '<h1>Rooms</h1><p>Summer 2025 special: rooms from EUR 120 a night. Open since 1998.</p>')
    body('/rooms/deluxe/', LD + '<h1>Our new Deluxe Room</h1><p>A quiet room.</p>')
    return site


def _check(site):
    engine.check(site, 'freshness')
    return json.loads((engine.current_run(site, 'freshness') / 'check.json').read_text(encoding='utf-8'))


def _f(chk, code, path):
    return next((f for p in chk['pages'] for f in p['findings'] if f['code'] == code and f['url'] == U(path)), None)


def test_check_finds_each_problem(dated, swp):
    chk = _check(dated)
    ended = _f(chk, 'fresh_ended', '/dining/')
    assert '2025-08-31' in ended['detail'] and ended['redirect_to'] == U('/')
    assert 'Summer 2025' in _f(chk, 'fresh_past_year', '/rooms/')['detail']
    assert _f(chk, 'fresh_price', '/rooms/')['figures'] == ['EUR 120']
    assert '2024-02-01' in _f(chk, 'fresh_new_old', '/rooms/deluxe/')['detail']
    assert not _f(chk, 'fresh_past_year', '/rooms/deluxe/')


def test_drafts_are_checked(dated, swp):
    chk = _check(dated)
    k = _f(chk, 'fresh_past_year', '/rooms/')['id']
    bad = engine.save_drafts(dated, 'freshness', [{'finding': k, 'old': 'Summer 2025 special',
                                                   'new': 'Summer 2024 special', 'why': 'x'}])
    assert 'past year' in ' '.join(bad['rejected'][0]['errors'])
    n = _f(chk, 'fresh_new_old', '/rooms/deluxe/')['id']
    bad = engine.save_drafts(dated, 'freshness', [{'finding': n, 'action': 'unpublish', 'why': 'x'}])
    assert 'only for an offer' in ' '.join(bad['rejected'][0]['errors'])


def test_unpublish_and_text_are_separate_items(dated, swp):
    chk = _check(dated)
    drafts = [{'finding': _f(chk, 'fresh_ended', '/dining/')['id'], 'action': 'unpublish',
               'why': 'The offer ended in August 2025.'},
              {'finding': _f(chk, 'fresh_past_year', '/rooms/')['id'], 'old': 'Summer 2025 special: rooms',
               'new': 'Summer special: rooms', 'why': 'The year is past.'},
              {'finding': _f(chk, 'fresh_price', '/rooms/')['id'], 'accept': True, 'why': 'Prices change.'}]
    assert not engine.save_drafts(dated, 'freshness', drafts)['rejected']
    res = engine.propose(dated, 'freshness', render=False)
    assert res['changes'] == 3 and res['manual_tasks'] == 1          # status, redirect, text; the price is a task
    c, _ = changes.load(dated, res['change_id'])
    redirect = next(it for it in c['items'] if it['field'] == 'redirect')
    changes.approve(dated, res['change_id'], {'items': [redirect['item_id']]}, '"approve the redirect only" (user, 6 Dec)')
    out = apply.apply(dated, res['change_id'], res['change_id'])
    assert out['written'] == 1 and swp.redirects == [{'source': '/dining/', 'target': U('/'), 'code': 301}]
    assert swp.posts[swp._post(U('/dining/'))[0]]['status'] == 'publish'      # not approved: not unpublished


def test_past_month_offer_words():
    import re
    from hotel_seo_tools.onpage.activities import freshness as fr
    s = 'September Flash Sale: 30% off chalets'
    assert fr.OFFER_WORDS.search(s) and re.search(fr.MONTH_WORDS[9], s, re.I)
    assert fr.EVENT_WORDS.search('Eid Al Etihad 2026 at Dibba')
