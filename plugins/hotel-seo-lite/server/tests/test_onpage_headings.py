"""on-page headings: H1 problems, keyword, language, skipped levels and theme headings; one heading's text changed
in the page content, nothing else."""
import json

import pytest

from hotel_seo_tools.onpage import apply, changes, engine, verify

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import PAGES, U, site  # noqa: F401 - fixture

BODIES = {
    '/': '<h1>Sea View Resort</h1><h2>Rooms</h2><h4>Skip a level</h4>',
    '/rooms/': '<h1>Rooms</h1><h1>Deluxe card</h1>',
    '/rooms/deluxe/': '<h1>Our Suite</h1><h2>Room features</h2><p>A quiet room.</p>',
    '/dining/': '<h1>Restaurants</h1>',
    '/ru/nomera/deluks/': '<h1>Deluxe Room with a view</h1>',
}


@pytest.fixture
def headed(site, swp):
    for path in PAGES:
        body = BODIES.get(path, '<p>Text only.</p>')
        swp.posts[swp._post(U(path))[0]]['body'] = body + '<h2>Best Rates</h2>'      # the theme's banner
    return site


def _check(site):
    engine.check(site, 'headings')
    return json.loads((engine.current_run(site, 'headings') / 'check.json').read_text(encoding='utf-8'))


def _f(chk, code, path):
    return next(f for p in chk['pages'] for f in p['findings'] if f['code'] == code and f['url'] == U(path))


def test_check_finds_each_problem(headed, swp):
    chk = _check(headed)
    assert _f(chk, 'h_missing_h1', '/contact/')
    assert '"Deluxe card"' in _f(chk, 'h_multiple_h1', '/rooms/')['detail']
    assert 'deluxe room hurghada' in _f(chk, 'h_h1_keyword', '/rooms/deluxe/')['detail']
    assert _f(chk, 'h_wrong_lang', '/ru/nomera/deluks/')
    assert 'H2 then H4' in _f(chk, 'h_skipped', '/')['detail']
    tpl = [f for p in chk['pages'] for f in p['findings'] if f['code'] == 'h_styling']
    assert any('Best Rates' in f['detail'] for f in tpl)
    assert not any('Best Rates' in f['detail'] and f['url'] == U('/rooms/deluxe/') for f in tpl)   # once per language


def test_h1_drafts_are_checked(headed, swp):
    chk = _check(headed)
    k = _f(chk, 'h_h1_keyword', '/rooms/deluxe/')['id']
    bad = engine.save_drafts(headed, 'headings', [{'finding': k, 'h1': 'Restaurants', 'why': 'x',
                                                   'h2': [{'old': 'Not there', 'new': 'Features'}]}])
    errs = ' '.join(bad['rejected'][0]['errors'])
    assert 'already has this H1' in errs and 'not an H2 on the page' in errs
    ok = engine.save_drafts(headed, 'headings', [{'finding': k, 'h1': 'Deluxe Room in Hurghada with Sea View',
                                                  'why': 'The heading did not say which room.'}])
    assert not ok['rejected']


def test_propose_apply_verify(headed, swp):
    chk = _check(headed)
    drafts = [{'finding': _f(chk, 'h_h1_keyword', '/rooms/deluxe/')['id'], 'h1': 'Deluxe Room in Hurghada',
               'h2': [{'old': 'Room features', 'new': 'What the deluxe room offers'}],
               'why': 'The heading did not say which room.'},
              {'finding': _f(chk, 'h_multiple_h1', '/rooms/')['id'], 'accept': True, 'h1': 'Rooms in Hurghada',
               'why': 'Card titles are marked as main headings.'}]
    assert not engine.save_drafts(headed, 'headings', drafts)['rejected']
    res = engine.propose(headed, 'headings', render=False)
    assert res['changes'] == 2 and res['manual_tasks'] == 1
    cid = res['change_id']
    changes.approve(headed, cid, 'all', '"approve all" (user, 5 Dec)')
    assert apply.apply(headed, cid, cid)['written'] == 2
    body = swp.posts[swp._post(U('/rooms/deluxe/'))[0]]['body']
    assert '<h1>Deluxe Room in Hurghada</h1>' in body and '<h2>What the deluxe room offers</h2>' in body
    assert '<p>A quiet room.</p>' in body
    assert verify.verify(headed, 'headings', cid)['counts']['live'] == 2
