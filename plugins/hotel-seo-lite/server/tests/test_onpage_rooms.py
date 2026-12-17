"""on-page rooms: thin, copied or incomplete room text, booking button, photos; new text checked against the site
and the hotel facts, saved as a draft post (never published)."""
import json

import pytest

from hotel_seo_tools.onpage import apply, changes, engine
from hotel_seo_tools.onpage.activities import rooms

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

EN = ('<h1>Deluxe Room</h1><p>A quiet room with a king bed and a balcony.</p>'
      '<img src="/wp-content/uploads/deluxe-1.jpg"><a href="https://book.example.com/?room=deluxe">Book now</a>')
RU = ('<h1>Номер делюкс</h1><p>Номер площадью 32 м² с видом на море, кроватью king size, для 2 взрослых. '
      + 'Спокойный номер на верхнем этаже с балконом и креслами. ' * 30 + '</p>'
      + ''.join(f'<img src="/wp-content/uploads/ru-{i}.jpg">' for i in range(4))
      + '<a href="https://book.example.com/?room=deluxe">Забронировать</a>')


@pytest.fixture
def roomy(site, swp):
    swp.posts[swp._post(U('/rooms/deluxe/'))[0]]['body'] = EN
    swp.posts[swp._post(U('/ru/nomera/deluks/'))[0]]['body'] = RU
    swp.posts[swp._post(U('/ar/غرف/ديلوكس/'))[0]]['body'] = '<h1>غرفة ديلوكس</h1><p>غرفة.</p>'
    return site


def _check(site):
    engine.check(site, 'rooms')
    return json.loads((engine.current_run(site, 'rooms') / 'check.json').read_text(encoding='utf-8'))


def _f(chk, code, path):
    return next((f for p in chk['pages'] for f in p['findings'] if f['code'] == code and f['url'] == U(path)), None)


def test_shared_header_and_template_are_not_the_room_text():
    FOOT = ' '.join(f'footer{i}' for i in range(20))
    head = ' '.join(f'menu{i}' for i in range(20))
    mine = ['a garden suite', 'the sea loft', 'one pool villa', 'our family room']
    texts = {m: f'{head} {m} ' + FOOT for m in mine}
    own = rooms._own(texts)
    assert own == {m: m for m in mine}


def test_check_finds_each_problem(roomy, swp):
    chk = _check(roomy)
    t = _f(chk, 'room_text', '/rooms/deluxe/')
    assert 'thin' in t['detail'] and 'size' in t['detail'] and 'guests' in t['detail'] and 'beds' not in t['detail']
    assert _f(chk, 'room_photos', '/rooms/deluxe/')
    assert not _f(chk, 'room_no_booking', '/rooms/deluxe/')
    assert _f(chk, 'room_no_booking', '/ar/غرف/ديلوكس/')
    assert not _f(chk, 'room_text', '/ru/nomera/deluks/') and not _f(chk, 'room_photos', '/ru/nomera/deluks/')
    assert not _f(chk, 'room_text', '/rooms/')                       # the list of rooms is not a room


def _draft(fid, **kw):
    d = {'finding': fid, 'h1': 'Deluxe Room in Hurghada with a Balcony',
         'intro': 'The Deluxe Room is a quiet room with a king bed and a private balcony. ' * 4,
         'facts': ['Beds: one king bed', 'Outdoor space: a private balcony'],
         'special': 'It is the quietest room type, on the upper floors, away from the pools. ' * 3,
         'booking_line': 'Book the Deluxe Room direct on the official site.',
         'why': 'The page had 12 words and no basics.'}
    d.update(kw)
    return d


def test_facts_must_have_a_source(roomy, swp):
    fid = _f(_check(roomy), 'room_text', '/rooms/deluxe/')['id']
    bad = engine.save_drafts(roomy, 'rooms', [_draft(fid, facts=['Size: 45 m²', 'Guests: up to 4 people'])])
    errs = ' '.join(bad['rejected'][0]['errors'])
    assert '45 m²' in errs and '4 people' in errs
    ok = engine.save_drafts(roomy, 'rooms', [_draft(fid, facts=['Size: 45 m² [CONFIRM]', 'Beds: one king bed'])])
    assert not ok['rejected'] and any('CONFIRM' in w for a in ok['accepted'] for w in a['warnings'])


def test_propose_apply_makes_a_draft_post(roomy, swp):
    chk = _check(roomy)
    drafts = [_draft(_f(chk, 'room_text', '/rooms/deluxe/')['id']),
              {'finding': _f(chk, 'room_photos', '/rooms/deluxe/')['id'], 'accept': True, 'why': 'One photo.'}]
    assert not engine.save_drafts(roomy, 'rooms', drafts)['rejected']
    res = engine.propose(roomy, 'rooms', render=False)
    assert res['changes'] == 1 and res['manual_tasks'] == 1
    cid = res['change_id']
    changes.approve(roomy, cid, 'all', '"approve all" (user, 5 Dec)')
    assert apply.apply(roomy, cid, cid)['written'] == 1
    d = swp.drafts[0]
    assert d['status'] == 'draft' and '<h1>Deluxe Room in Hurghada with a Balcony</h1>' in d['content']
    assert '<li>Beds: one king bed</li>' in d['content']
    assert swp.posts[swp._post(U('/rooms/deluxe/'))[0]]['body'] == EN          # the live page is not touched


def test_confirm_text_is_never_applied(roomy, swp):
    fid = _f(_check(roomy), 'room_text', '/rooms/deluxe/')['id']
    engine.save_drafts(roomy, 'rooms', [_draft(fid, facts=['Size: 45 m² [CONFIRM]', 'Beds: one king bed'])])
    res = engine.propose(roomy, 'rooms', render=False)
    assert res['changes'] == 0 and res['needs_confirm'] == 1


def test_list_facts_from_the_room_list_page():
    from hotel_seo_tools.onpage.activities import rooms
    text = ('Classic Room  The Classic Room of 36 m² sleeps up to 3 guests.  One-Bedroom Chalet  76 m², 3 guests. '
            'Contact  +971 56 595 5779 info@x.com')
    got = rooms._list_facts('Classic Room', text)
    assert any('36 m²' in s for s in got) and not any('+971' in s for s in got)
