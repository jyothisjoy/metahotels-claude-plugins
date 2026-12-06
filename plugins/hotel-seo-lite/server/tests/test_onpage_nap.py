"""on-page nap: phones that are not the hotel's, phone links phones cannot dial, structured data that differs from
the Business Profile; a phone in the content changed however it is written, header and footer as tasks."""
import json

import pytest

from hotel_seo_tools import group
from hotel_seo_tools.onpage import apply, changes, engine

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import PAGES, U, site  # noqa: F401 - fixture

LISTING = {'title': 'Sea View Resort', 'phoneNumbers': {'primaryPhone': '065 3440000'},
           'storefrontAddress': {'regionCode': 'EG', 'addressLines': ['Corniche Road'], 'locality': 'Hurghada'}}
FOOTER = '<footer><a href="tel:(+20 65 344 0000">Call +20 65 344 0000</a></footer>'
HOTEL_LD = ('<script type="application/ld+json">{"@type": "Hotel", "name": "Sea View Resort", '
            '"telephone": "+20 65 111 2222", "address": {"@type": "PostalAddress", "streetAddress": "Corniche Road"}}'
            '</script>')


@pytest.fixture
def napped(site, swp):
    reg = group.load(site)
    slug = reg['hotels'][0]['slug']
    d = group.hotel_dir(site, slug, reg) / 'gbp' / 'optimize' / '2026-12-05'
    d.mkdir(parents=True)
    (d / 'check.json').write_text(json.dumps({'data': {'listing': LISTING}}), encoding='utf-8')
    for path in PAGES:
        swp.posts[swp._post(U(path))[0]]['body'] = '<p>Welcome.</p>' + FOOTER
    swp.posts[swp._post(U('/contact/'))[0]]['body'] = '<p>Reservations: +20 65 999 8888.</p>' + FOOTER
    swp.posts[swp._post(U('/'))[0]]['body'] = HOTEL_LD + '<p>Welcome.</p>' + FOOTER
    return site


def _check(site):
    engine.check(site, 'nap')
    return json.loads((engine.current_run(site, 'nap') / 'check.json').read_text(encoding='utf-8'))


def _fs(chk, code):
    return [f for p in chk['pages'] for f in p['findings'] if f['code'] == code]


def test_check_finds_each_problem(napped, swp):
    chk = _check(napped)
    other = [f for f in _fs(chk, 'nap_phone_other') if f['lang'] == 'en']
    assert len(other) == 1 and other[0]['url'] == U('/contact/') and other[0]['suggested'] == '+20 65 3440000'
    tel = [f for f in _fs(chk, 'nap_tel_link') if f['lang'] == 'en'][0]
    assert tel['suggested'] == '+20653440000' and 'header or footer' in tel['manual']
    assert '+20 65 111 2222' in _fs(chk, 'nap_schema')[0]['detail']
    assert not _fs(chk, 'nap_phone_missing')                    # the footer shows the right number


def test_only_profile_phones(napped, swp):
    k = next(f for f in _fs(_check(napped), 'nap_phone_other') if f['lang'] == 'en')['id']
    bad = engine.save_drafts(napped, 'nap', [{'finding': k, 'phone': '+20 65 777 6666', 'why': 'x'}])
    assert 'not one of the Business Profile phones' in ' '.join(bad['rejected'][0]['errors'])


def test_content_phone_is_replaced_footer_is_a_task(napped, swp):
    chk = _check(napped)
    other = next(f for f in _fs(chk, 'nap_phone_other') if f['lang'] == 'en')['id']
    tel = next(f for f in _fs(chk, 'nap_tel_link') if f['lang'] == 'en')['id']
    assert not engine.save_drafts(napped, 'nap', [
        {'finding': other, 'accept': True, 'why': 'The contact page shows a number that is not the hotel\'s.'},
        {'finding': tel, 'accept': True, 'why': 'Phones cannot dial the footer link.'}])['rejected']
    res = engine.propose(napped, 'nap', render=False)
    assert res['changes'] == 1 and res['manual_tasks'] == 1
    changes.approve(napped, res['change_id'], 'all', '"approve all" (user, 6 Dec)')
    assert apply.apply(napped, res['change_id'], res['change_id'])['written'] == 1
    body = swp.posts[swp._post(U('/contact/'))[0]]['body']
    assert '+20 65 3440000' in body and '999 8888' not in body
