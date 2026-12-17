"""on-page schema: check per page type, the JSON-LD the code builds, draft validation, apply as a snippet on one page,
verify on the public page, and the Chrome tasks."""
import json

import pytest

from hotel_seo_tools.onpage import apply, changes, document, engine, verify
from hotel_seo_tools.onpage.activities import common, schema

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

LISTING = {'title': 'Sea View Resort', 'phoneNumbers': {'primaryPhone': '+20 65 344 0000'},
           'storefrontAddress': {'addressLines': ['Sheraton Road'], 'locality': 'Hurghada', 'regionCode': 'EG'},
           'latlng': {'latitude': 27.2, 'longitude': 33.8},
           'metadata': {'mapsUri': 'https://maps.google.com/?cid=123'}}


@pytest.fixture
def profiled(site):
    d = site / 'gbp' / 'optimize' / '2026-12-04'
    d.mkdir(parents=True)
    (d / 'check.json').write_text(json.dumps({'data': {'listing': LISTING}}), encoding='utf-8')
    (site / 'hotel-facts.json').write_text(json.dumps({'facts': [
        {'fact': 'Check-in from 2 pm, check-out by 12:00', 'source': 'hotel email, 2026-11-01'},
        {'fact': 'A 5-star resort', 'source': 'hotel email, 2026-11-01'}]}), encoding='utf-8')
    return site


def _check(site):
    engine.check(site, 'schema')
    return json.loads((engine.current_run(site, 'schema') / 'check.json').read_text(encoding='utf-8'))


def _f(chk, code, path):
    return next(f for p in chk['pages'] for f in p['findings'] if f['code'] == code and f['url'] == U(path))


def test_check_flags_by_page_type(profiled, swp):
    chk = _check(profiled)
    codes = {(f['code'], f['url']) for p in chk['pages'] for f in p['findings']}
    assert ('schema_hotel_incomplete', U('/')) in codes          # Hotel node has no phone or url
    assert ('schema_room_missing', U('/rooms/deluxe/')) in codes
    assert ('schema_room_missing', U('/ru/nomera/deluks/')) in codes
    assert ('schema_breadcrumb_missing', U('/rooms/')) in codes
    assert not any(c == 'schema_breadcrumb_missing' and u == U('/') for c, u in codes)   # home has none to show
    assert not any(c == 'schema_restaurant_missing' for c, _ in codes)                 # /dining/ is the list page
    inc = _f(chk, 'schema_hotel_incomplete', '/')
    assert 'telephone' in inc['detail'] and 'checkinTime' in inc['detail']


def test_hotel_node_built_from_profile_and_confirmed_facts(profiled, swp):
    chk = _check(profiled)
    n = _f(chk, 'schema_hotel_incomplete', '/')['suggested']
    assert n['@type'] == 'Hotel' and n['telephone'] == '+20 65 344 0000'
    # the page already prints a Hotel block: its values are kept, only what it lacks is added
    assert n['address']['addressLocality'] == 'Al Ghardaqa' and n['geo']['latitude'] == 27.2
    assert n['checkinTime'] == '14:00' and n['checkoutTime'] == '12:00'
    assert n['starRating']['ratingValue'] == '5' and n['sameAs'] == ['https://maps.google.com/?cid=123']
    assert 'priceRange' not in n and 'description' not in n               # unknown or Claude's part
    assert schema.check_ld(n) == []
    room = _f(chk, 'schema_room_missing', '/ru/nomera/deluks/')['suggested']
    assert room['containedInPlace']['@id'].endswith('/ru/#hotel')


def test_no_profile_makes_hotel_fixes_manual(site, swp):
    chk = _check(site)
    f = _f(chk, 'schema_hotel_incomplete', '/')
    assert f['fix'] == 'manual' and 'gbp optimize check' in f['manual']


def test_check_ld_rules():
    n = {'@context': 'https://schema.org', '@type': 'Hotel', 'name': 'X', 'url': 'https://x.com/', 'address': {}}
    assert 'Hotel needs telephone' in schema.check_ld(n) and 'Hotel needs address' in schema.check_ld(n)
    n.update(address={'addressLocality': 'Y'}, telephone='1', description='Pool [CONFIRM]')
    assert any('[CONFIRM]' in e for e in schema.check_ld(n))


def test_validation(profiled, swp):
    chk = _check(profiled)
    home = _f(chk, 'schema_hotel_incomplete', '/')['id']
    ru = _f(chk, 'schema_room_missing', '/ru/nomera/deluks/')['id']
    crumbs = _f(chk, 'schema_breadcrumb_missing', '/rooms/')['id']
    res = engine.save_drafts(profiled, 'schema', [
        {'finding': home, 'description': 'The best resort in Hurghada, from $99 a night.', 'why': 'x'},
        {'finding': ru, 'description': 'Deluxe room with a sea view.', 'why': 'x'},
        {'finding': crumbs, 'description': 'n/a'}])
    errs = {r['key']: ' '.join(r['errors']) for r in res['rejected']}
    assert 'best' in errs[home] and '$99' in errs[home]
    assert 'Russian' in errs[ru] or 'script' in errs[ru]
    assert 'Chrome' in errs[crumbs]
    ok = engine.save_drafts(profiled, 'schema', [
        {'finding': home, 'description': 'Beach resort on the Red Sea in Hurghada, with pools and family rooms.',
         'why': 'Adds phone, times and map position'},
        {'finding': ru, 'description': 'Номер делюкс с видом на море в отеле Sea View Resort.', 'why': 'room page'},
        {'finding': crumbs, 'accept': True, 'why': 'breadcrumbs for every page'}])
    assert ok['saved'] == 3 and not ok['rejected']


def _propose(site):
    chk = _check(site)
    drafts = [{'finding': _f(chk, 'schema_hotel_incomplete', '/')['id'],
               'description': 'Beach resort on the Red Sea in Hurghada, with pools and family rooms.', 'why': 'x'},
              {'finding': _f(chk, 'schema_breadcrumb_missing', '/rooms/')['id'], 'accept': True, 'why': 'x'},
              {'finding': _f(chk, 'schema_room_missing', '/rooms/deluxe/')['id'], 'skip': True,
               'reason': 'room page is being rebuilt'}]
    assert not engine.save_drafts(site, 'schema', drafts)['rejected']
    return engine.propose(site, 'schema', render=False)


def test_propose_apply_verify(profiled, swp):
    res = _propose(profiled)
    assert res['changes'] == 1 and res['manual_tasks'] == 1 and res['kept'] == 1
    cid = res['change_id']
    assert apply.apply(profiled, cid, cid)['applied'] is False            # no approval yet
    changes.approve(profiled, cid, 'all', '"approve all" (user, 5 Dec)')
    out = apply.apply(profiled, cid, cid)
    assert out['written'] == 1 and not out['skipped']
    snip = swp.snippets[0]
    assert snip['conditions'] == ['/'] and snip['status'] == 'publish' and snip['location'] == 'elementor_head'
    assert common.ld_of(snip['code'])['telephone'] == '+20 65 344 0000'
    v = verify.verify(profiled, 'schema', cid)
    assert v['counts']['live'] == 1


def test_apply_skips_when_page_already_has_the_block(profiled, swp):
    res = _propose(profiled)
    cid = res['change_id']
    c, _ = changes.load(profiled, cid)
    it = next(i for i in c['items'] if i['field'] == 'schema')
    swp.posts[100]['ld'].append(common.ld_of(it['new']))            # someone added the same block meanwhile
    changes.approve(profiled, cid, 'all', '"approve all"')
    out = apply.apply(profiled, cid, cid)
    assert out['written'] == 0 and out['skipped'][0]['reason'] == 'changed on the site since the proposal'


def test_unsupported_write_becomes_manual(profiled, swp, monkeypatch):
    tools = [t for t in swp.tools('') if t['short'] != 'elementor-set-custom-code']
    monkeypatch.setattr(schema.common.capabilities.sites, 'tools', lambda s: tools)
    (profiled / 'onpage' / 'capabilities.json').unlink(missing_ok=True)
    res = _propose(profiled)
    assert res['changes'] == 0 and res['manual_tasks'] == 2


def test_document_renders_and_lists_tasks(profiled, swp):
    res = _propose(profiled)
    files = document.render_change(profiled, res['change_id'], render_pdf=False)
    doc = json.loads((engine.current_run(profiled, 'schema') / f"document-{res['change_id']}.json")
                     .read_text(encoding='utf-8'))
    text = json.dumps(doc, ensure_ascii=False)
    assert 'Chrome tasks' in text and 'Breadcrumbs' in text and '"JSON-LD: Hotel"' in text
    assert 'No HotelRoom structured data on a room page' in text           # plain words, not the code
    assert files[0].endswith('.xlsx')


def test_phone_rules():
    assert common.same_phone('+20 100 250 6200', '010 02506200')
    assert common.same_phone('0020 100 250 6200', '+201002506200')
    assert not common.same_phone('+20 100 250 6200', '+20 100 250 6201')
    assert not common.same_phone('123', '0123')                           # too short to tell
    assert common.intl_phone('010 02506200', 'EG') == '+20 10 02506200'
    assert common.intl_phone('+971 4 123 4567', 'AE') == '+971 4 123 4567'


def test_profile_mismatch_is_a_task_not_a_second_value(profiled, swp):
    import json as _j
    f = profiled / 'gbp' / 'optimize' / '2026-12-04' / 'check.json'
    f.write_text(_j.dumps({'data': {'listing': dict(LISTING, title='Sea View Beach Resort')}}), encoding='utf-8')
    chk = _check(profiled)
    m = _f(chk, 'schema_hotel_mismatch', '/')
    assert m['fix'] == 'manual' and 'Rank Math' in m['manual'] and 'Sea View Beach Resort' in m['detail']
    n = _f(chk, 'schema_hotel_incomplete', '/')['suggested']
    assert n['name'] == 'Sea View Resort'                                  # the page's own value, not a conflict


def test_translations_copy_the_main_language_block(profiled, swp):
    chk = _check(profiled)
    ar = _f(chk, 'schema_hotel_missing', '/ar/')['suggested']
    assert ar['address']['addressLocality'] == 'Al Ghardaqa'               # as the English page prints it
    assert ar['url'] == U('/ar/') and ar['telephone'] == '+20 65 344 0000'


def test_script_cannot_break_out_of_its_tag():
    n = {'@context': 'https://schema.org', '@type': 'FAQPage',
         'mainEntity': [{'@type': 'Question', 'name': 'Pets?', 'acceptedAnswer': {
             '@type': 'Answer', 'text': 'No </script><script>alert(1)</script> & no cats'}}]}
    code = schema.script(n)
    assert code.count('</script>') == 1 and '<script>' not in code[10:]
    assert common.ld_of(code) == n                                       # still the same data


def test_room_points_to_the_hotel_node_the_site_prints():
    # #28: one Hotel node at /#hotel on every language; a /de/ room must point there, not to /de/#hotel
    from hotel_seo_tools.onpage.activities import schema as sc
    reg = {'group': {'site': 'https://x.com'}, 'languages': {'default': 'en', 'list': [
        {'code': 'en', 'prefix': '/'}, {'code': 'de', 'prefix': '/de/'}]},
        'hotels': [{'slug': 'h', 'name': 'H', 'paths': {'en': ['/'], 'de': ['/de/']}}]}
    hotel = {'json_ld': [{'@context': 'https://schema.org', '@type': 'Hotel', '@id': 'https://x.com/#hotel'}]}
    room_en = {'json_ld': [{'@type': 'HotelRoom', 'occupancy': {'@type': 'QuantitativeValue', 'maxValue': 3}}]}
    recs = {'https://x.com/': hotel, 'https://x.com/room/a/': room_en}
    assert sc.site_hotel_id(recs, [], reg, 'h', 'de') == 'https://x.com/#hotel'
    f = {'code': 'schema_room_missing'}
    page = {'hotel': 'h', 'lang': 'de', 'url': 'https://x.com/de/room/a/', 'h1': 'Zimmer A'}
    n = sc.build(f, page, {}, {}, reg, None, 'https://x.com/#hotel', room_en)
    assert n['containedInPlace'] == {'@id': 'https://x.com/#hotel'} and n['occupancy']['maxValue'] == 3
