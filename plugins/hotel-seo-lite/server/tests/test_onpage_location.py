"""on-page location: no page on getting here, no map, distances without a source; new text from the places brief,
distances only from the hotel facts."""
import json

import pytest

from hotel_seo_tools.onpage import engine
from hotel_seo_tools.onpage.activities import faq, location

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

PLACES = {'airport': [{'name': 'Hurghada International Airport', 'distance_m': 21000}],
          'beach': [{'name': 'Mahmya Beach', 'distance_m': 900}]}


@pytest.fixture
def located(site, swp, monkeypatch):
    monkeypatch.setattr(location, 'places', lambda *a: PLACES)
    swp.posts[swp._post(U('/contact/'))[0]]['body'] = (
        '<h2>Getting here</h2><p>The resort is 20 km from Hurghada airport, about 25 minutes by car.</p>')
    return site


def _check(site):
    engine.check(site, 'location')
    return json.loads((engine.current_run(site, 'location') / 'check.json').read_text(encoding='utf-8'))


def _fs(chk, code):
    return [f for p in chk['pages'] for f in p['findings'] if f['code'] == code]


def test_check_finds_each_problem(located, swp):
    chk = _check(located)
    assert sorted(f['lang'] for f in _fs(chk, 'loc_no_page')) == ['ar', 'ru']
    d = _fs(chk, 'loc_distance')[0]
    assert d['url'] == U('/contact/') and d['figures'] == ['20 km', '25 minutes']
    assert {f['lang'] for f in _fs(chk, 'loc_no_map')} == {'en', 'ar', 'ru'}
    ru = next(f for f in _fs(chk, 'loc_no_page') if f['lang'] == 'ru')
    assert ru['places']['airport'][0] == {'name': 'Hurghada International Airport', 'name_local': '',
                                          'distance_km': 21.0}


def _ru(fid, how):
    return {'finding': fid, 'h1': 'Как добраться до Sea View Resort в Хургаде',
            'intro': 'Отель стоит на берегу Красного моря, рядом с пляжем Махмия.',
            'getting_here': [{'from': 'Аэропорт Хургады', 'how': how}],
            'nearby': [{'name': 'Mahmya Beach', 'distance': '900 м [CONFIRM]'}], 'why': 'Нет страницы.'}


def test_distances_need_the_hotel(located, swp):
    chk = _check(located)
    fid = next(f for f in _fs(chk, 'loc_no_page') if f['lang'] == 'ru')['id']
    bad = engine.save_drafts(located, 'location', [_ru(fid, 'на такси 21 km')])
    assert '21 km' in ' '.join(bad['rejected'][0]['errors'])
    ok = engine.save_drafts(located, 'location', [_ru(fid, 'на такси, 21 km [CONFIRM]')])
    assert not ok['rejected']
    res = engine.propose(located, 'location', render=False)
    assert res['changes'] == 0 and res['needs_confirm'] == 1


def test_unsourced_distance_is_taken_off_or_confirmed(located, swp):
    chk = _check(located)
    fid = _fs(chk, 'loc_distance')[0]['id']
    bad = engine.save_drafts(located, 'location', [{'finding': fid, 'old': 'about 25 minutes by car',
                                                    'new': 'about 25 minutes by taxi', 'why': 'x'}])
    assert 'still has' in ' '.join(bad['rejected'][0]['errors'])
    ok = engine.save_drafts(located, 'location', [{'finding': fid, 'accept': True, 'why': 'Ask the hotel.'}])
    assert not ok['rejected']
    assert engine.propose(located, 'location', render=False)['manual_tasks'] == 1


def test_faq_reads_accordions():
    page = ''.join(f'<details><summary><div>Question {i}?</div></summary><p>Answer {i}.</p></details>'
                   for i in range(3))
    assert faq._qa(page) == [(f'Question {i}?', f'Answer {i}.') for i in range(3)]


def test_map_point_skips_a_zoomed_out_viewport_and_clock_times():
    from hotel_seo_tools.onpage.activities import location as L
    from hotel_seo_tools import facts
    assert L.map_point(['google.com/maps/dir//X/@51.1758,10.4541,6z/data']) is None
    assert L.map_point(['google.com/maps/place/X/@25.6123,56.2711,17z']) == (25.6123, 56.2711)
    assert L.map_point(['data=!3d25.6123!4d56.2711']) == (25.6123, 56.2711)
    assert not [m for m in facts.FACT_RE.finditer('Check-in 15:00hrs') if m.lastgroup == 'distance_time']
    assert [m for m in facts.FACT_RE.finditer('15 minutes from Dibba') if m.lastgroup == 'distance_time']
    assert L._has('迪巴海滩', '我们靠近迪巴海滩和山脉', set())
