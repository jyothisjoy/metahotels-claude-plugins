"""on-page booking: pages without a booking button, booking links in the wrong language, no call link, booking not
a GA4 key event; a booking link in the content gets the page's language."""
import json

import pytest

from hotel_seo_tools.onpage import apply, changes, engine

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import PAGES, U, site  # noqa: F401 - fixture

LINK = 'https://book.seaview-engine.com/booking-engine?hotel=55&lang=en'


@pytest.fixture
def booky(site, swp):
    for path in PAGES:
        swp.posts[swp._post(U(path))[0]]['body'] = '<p>Text.</p><div data-mirai-id="55"></div>'
    swp.posts[swp._post(U('/ru/nomera/deluks/'))[0]]['body'] = f'<p>Номер.</p><a href="{LINK}">Забронировать</a>'
    swp.posts[swp._post(U('/dining/'))[0]]['body'] = '<p>Dinner every night.</p>'
    swp.posts[swp._post(U('/contact/'))[0]]['body'] = ('<p>Call us.</p><a href="tel:+20653440000">Call</a>'
                                                       '<div data-mirai-id="55"></div>')
    ga4 = site / 'snapshot-2026-12-01' / 'ga4'
    ga4.mkdir(parents=True)
    (ga4 / 'key_events.json').write_text(json.dumps([{'event_name': 'form_submit'}]), encoding='utf-8')
    return site


def _check(site):
    engine.check(site, 'booking')
    return json.loads((engine.current_run(site, 'booking') / 'check.json').read_text(encoding='utf-8'))


def _fs(chk, code):
    return [f for p in chk['pages'] for f in p['findings'] if f['code'] == code]


def test_check_finds_each_problem(booky, swp):
    chk = _check(booky)
    lang = _fs(chk, 'book_lang')
    assert len(lang) == 1 and lang[0]['url'] == U('/ru/nomera/deluks/') and lang[0]['suggested'].endswith('lang=ru')
    assert [f['url'] for f in _fs(chk, 'book_no_button')] == [U('/dining/')]
    assert sorted(f['lang'] for f in _fs(chk, 'book_call')) == ['ar', 'ru']      # en: the contact page has one
    assert 'form_submit' in _fs(chk, 'book_ga4')[0]['detail']


def test_link_language_is_fixed_in_the_content(booky, swp):
    chk = _check(booky)
    k = _fs(chk, 'book_lang')[0]['id']
    assert not engine.save_drafts(booky, 'booking', [{'finding': k, 'accept': True,
                                                      'why': 'The Russian page opens the booking engine in English.'}])['rejected']
    res = engine.propose(booky, 'booking', render=False)
    assert res['changes'] == 1
    changes.approve(booky, res['change_id'], 'all', '"approve all" (user, 6 Dec)')
    assert apply.apply(booky, res['change_id'], res['change_id'])['written'] == 1
    assert 'lang=ru' in swp.posts[swp._post(U('/ru/nomera/deluks/'))[0]]['body']


def test_tasks_need_accept_or_skip(booky, swp):
    k = _fs(_check(booky), 'book_no_button')[0]['id']
    bad = engine.save_drafts(booky, 'booking', [{'finding': k, 'note': 'x'}])
    assert bad['rejected']


def test_popup_link_belongs_to_the_popup_and_amp_is_unescaped():
    from hotel_seo_tools.onpage.activities import booking, common
    page = ('<div data-elementor-type="wp-page" data-elementor-id="2760"><p>Hi</p></div>'
            '<div data-elementor-type="popup" data-elementor-id="2366"><a href="https://reservations.mirai.com/'
            'x?lang=en&amp;idtokenprovider=1">Book</a></div>')
    links = booking._engine_links(page)
    assert links and '&amp;' not in links[0]
    assert common.owner_of(page, links[0]) == (2366, 'popup')
    assert booking._with(links[0], 'lang', 'ar').endswith('lang=ar&idtokenprovider=1')
