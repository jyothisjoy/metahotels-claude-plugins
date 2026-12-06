"""on-page hreflang: the language setup checks, linking a cluster through Polylang, the canonical fix, and the
web-team tasks for plugin and theme settings."""
import json

import pytest

from hotel_seo_tools import group
from hotel_seo_tools.onpage import apply, changes, engine, verify
from hotel_seo_tools.onpage.activities import common

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture


def _crawl_edit(site, fn):
    f = group.latest_crawl(site) / 'crawl.json'
    data = json.loads(f.read_text(encoding='utf-8'))
    recs = {r['url']: r for r in data['urls']}
    fn(recs, data)
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    common._CRAWL.clear()


@pytest.fixture
def broken(site):
    def fn(recs, data):
        ru_rooms = recs[U('/ru/nomera/')]
        ru_rooms['hreflang'] = [dict(h, url=U('/contact/')) if h['lang'].startswith('en') else h
                                for h in ru_rooms['hreflang']]                       # wrong English page
        recs[U('/ar/مطاعم/')]['canonical_url'] = U('/dining/')                     # canonical in English
        recs[U('/ru/kontakty/')]['lang'] = ''                                       # no <html lang>
        ar = recs[U('/ar/')]
        ar['hreflang'] = [h for h in ar['hreflang'] if h['url'] != U('/ar/')]       # no self-reference
        recs[U('/ar/')]['hreflang'] = [h for h in ar['hreflang'] if h['lang'] != 'x-default']
        deluxe = recs[U('/ar/غرف/ديلوكس/')]
        deluxe['hreflang'] = [dict(h, url=U('/ru/old/')) if h['lang'].startswith('ru') else h
                              for h in deluxe['hreflang']]
        data['urls'].append(dict(recs[U('/ru/nomera/deluks/')], url=U('/ru/old/'), status_code=404))
        r = recs[U('/ru/restorany/')]
        r['title'] = 'Restaurants and bars at the resort | Sea View Resort'
        r['h1'] = 'Restaurants and bars'
    _crawl_edit(site, fn)
    return site


def _check(site):
    engine.check(site, 'hreflang')
    return json.loads((engine.current_run(site, 'hreflang') / 'check.json').read_text(encoding='utf-8'))


def _codes(chk):
    return {(f['code'], f['url']) for p in chk['pages'] for f in p['findings']}


def _f(chk, code, path=None):
    return next(f for p in chk['pages'] for f in p['findings'] if f['code'] == code and (path is None or
                                                                                          f['url'] == U(path)))


def test_clean_site_has_only_the_switcher_task(site, swp):
    codes = _codes(_check(site))
    # the test crawl has no links at all; the Arabic home title is in English in the fixture
    assert {c for c, _ in codes} == {'hreflang_switcher', 'hreflang_untranslated'}
    assert ('hreflang_untranslated', U('/ar/')) in codes


def test_check_finds_each_problem(broken, swp):
    chk = _check(broken)
    codes = _codes(chk)
    assert ('hreflang_not_linked', U('/rooms/')) in codes                 # one finding for the rooms cluster
    nl = _f(chk, 'hreflang_not_linked')
    assert '/ru/nomera/ names /contact/' in nl['detail']
    assert nl['suggested'] == {'ar': U('/ar/غرف/'), 'en': U('/rooms/'), 'ru': U('/ru/nomera/')}
    assert ('hreflang_canonical_other_lang', U('/ar/مطاعم/')) in codes
    assert ('hreflang_html_lang', U('/ru/kontakty/')) in codes
    assert ('hreflang_no_self', U('/ar/')) in codes
    assert ('hreflang_xdefault_missing', U('/')) in codes
    bad = _f(chk, 'hreflang_bad_target', '/ar/غرف/ديلوكس/')
    assert '404' in bad['detail'] and bad['fix'] == 'manual'
    assert ('hreflang_untranslated', U('/ru/restorany/')) in codes
    assert any(m['url'] == U('/ru/restorany/') for m in chk['missing_translations'])


def test_drafts_only_accept_or_skip(broken, swp):
    chk = _check(broken)
    k = _f(chk, 'hreflang_not_linked')['id']
    res = engine.save_drafts(broken, 'hreflang', [{'finding': k, 'description': 'x'}])
    assert res['rejected'] and 'decided by the code' in ' '.join(res['rejected'][0]['errors'])


def test_propose_apply_verify(broken, swp):
    chk = _check(broken)
    drafts = [{'finding': _f(chk, 'hreflang_not_linked')['id'], 'accept': True,
               'why': 'The Russian rooms page tells Google its English version is the contact page.'},
              {'finding': _f(chk, 'hreflang_canonical_other_lang')['id'], 'accept': True,
               'why': 'The Arabic restaurants page tells Google to show the English page instead.'},
              {'finding': _f(chk, 'hreflang_xdefault_missing')['id'], 'accept': True,
               'why': 'Guests in other languages are not sent to a default page.'},
              {'finding': _f(chk, 'hreflang_html_lang')['id'], 'skip': True, 'reason': 'theme is being replaced'}]
    assert not engine.save_drafts(broken, 'hreflang', drafts)['rejected']
    res = engine.propose(broken, 'hreflang', render=False)
    assert res['changes'] == 2 and res['manual_tasks'] == 1 and res['kept'] == 1
    c, _ = changes.load(broken, res['change_id'])
    link = next(it for it in c['items'] if it['field'] == 'translations')
    assert json.loads(link['new']) == {'ar': swp._post(U('/ar/غرف/'))[0], 'en': swp._post(U('/rooms/'))[0],
                                       'ru': swp._post(U('/ru/nomera/'))[0]}
    cid = res['change_id']
    changes.approve(broken, cid, {'langs': ['en', 'ar']}, '"approve en and ar" (user, 5 Dec)')
    out = apply.apply(broken, cid, cid)
    assert out['written'] == 2 and not out['skipped']
    rooms = swp._post(U('/rooms/'))[0]
    assert swp.links[rooms] == json.loads(link['new'])
    assert swp.posts[swp._post(U('/ar/مطاعم/'))[0]]['canonical'] == U('/ar/مطاعم/')
    v = verify.verify(broken, 'hreflang', cid)
    assert v['counts']['live'] == 2


def test_already_linked_posts_become_a_cache_task(broken, swp):
    ids = {l: swp._post(U(p))[0] for l, p in (('ar', '/ar/غرف/'), ('en', '/rooms/'), ('ru', '/ru/nomera/'))}
    for i in ids.values():
        swp.links[i] = dict(ids)
    chk = _check(broken)
    engine.save_drafts(broken, 'hreflang', [{'finding': _f(chk, 'hreflang_not_linked')['id'], 'accept': True,
                                             'why': 'The language links are wrong on the public page.'}])
    res = engine.propose(broken, 'hreflang', render=False)
    it = changes.load(broken, res['change_id'])[0]['items'][0]
    assert it['manual'] and 'purge the cache' in it['manual_reason']
