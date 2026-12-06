"""on-page internal-links: orphans, click depth, home pages, links across languages, to redirects and errors,
vague link text; a new link made from a phrase already on a page, word for word, and a link address corrected."""
import json

import pytest

from hotel_seo_tools import group
from hotel_seo_tools.onpage import apply, changes, engine, verify
from hotel_seo_tools.onpage.activities import common

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture


def L(src, tgt, place='body', text='x'):
    return {'source_url': U(src), 'target_url': U(tgt), 'placement': place, 'is_internal': True, 'anchor_text': text}


@pytest.fixture
def linked(site, swp):
    crawl = group.latest_crawl(site)
    f = crawl / 'crawl.json'
    data = json.loads(f.read_text(encoding='utf-8'))
    base = next(r for r in data['urls'] if r['url'] == U('/contact/'))
    data['urls'].append(dict(base, url=U('/old/'), status_code=301, hreflang=[],
                             redirects=[{'status_code': 301, 'url': U('/contact/')}]))
    data['links'] = [L('/', '/rooms/', 'navigation'), L('/', '/dining/', 'navigation'), L('/', '/contact/', 'navigation'),
                     L('/rooms/', '/ru/nomera/deluks/', 'body', 'Deluxe'), L('/rooms/', '/old/', 'body', 'Contact us'),
                     L('/dining/', '/contact/', 'body', 'read more'),
                     L('/ar/', '/ar/غرف/', 'navigation'), L('/ar/', '/ar/مطاعم/', 'navigation'),
                     L('/ru/', '/ru/nomera/', 'navigation'), L('/ru/', '/ru/restorany/', 'navigation')]
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    group.partition(crawl, site)
    common._CRAWL.clear()
    swp.posts[swp._post(U('/dining/'))[0]]['body'] = \
        '<p>After dinner, relax in our Deluxe Room with a sea view.</p><p><a href="/contact/">read more</a></p>'
    swp.posts[swp._post(U('/rooms/'))[0]]['body'] = \
        f'<p>See the <a href="{U("/ru/nomera/deluks/")}">Deluxe</a> room.</p>'
    return site


def _check(site):
    engine.check(site, 'internal-links')
    return json.loads((engine.current_run(site, 'internal-links') / 'check.json').read_text(encoding='utf-8'))


def _f(chk, code, path):
    return next(f for p in chk['pages'] for f in p['findings'] if f['code'] == code and f['url'] == U(path))


def test_check_finds_each_problem(linked, swp):
    chk = _check(linked)
    assert _f(chk, 'link_orphan', '/rooms/deluxe/')
    x = _f(chk, 'link_cross_lang', '/rooms/')
    assert x['suggested'] == U('/rooms/deluxe/') and x['fix'] == 'swap'
    r = _f(chk, 'link_to_redirect', '/rooms/')
    assert r['suggested'] == U('/contact/')
    assert '"read more"' in _f(chk, 'link_generic', '/dining/')['detail']
    codes = {(f['code'], f['url']) for p in chk['pages'] for f in p['findings']}
    assert not any(c == 'link_orphan' and u == U('/') for c, u in codes)


def test_worklist_offers_sentences_from_same_language_pages(linked, swp):
    chk = _check(linked)
    k = _f(chk, 'link_orphan', '/rooms/deluxe/')['id']
    w = engine.worklist(linked, 'internal-links')
    e = next(l for x in w['entries'] for l in x['languages'] if l['key'] == k)
    srcs = {c['source']: c['sentences'] for c in e['candidates']}
    assert U('/dining/') in srcs and any('Deluxe Room' in s for s in srcs[U('/dining/')])
    assert all(common.languages.path_of(u).count('/ru/') == 0 for u in srcs)


def test_link_drafts_are_checked(linked, swp):
    chk = _check(linked)
    k = _f(chk, 'link_orphan', '/rooms/deluxe/')['id']
    bad = engine.save_drafts(linked, 'internal-links', [{'finding': k, 'why': 'x', 'links': [
        {'source': U('/dining/'), 'phrase': 'Deluxe Suite with a garden'},
        {'source': U('/ru/'), 'phrase': 'Номер делюкс'},
        {'source': U('/dining/'), 'phrase': 'read more'}]}])
    errs = ' '.join(bad['rejected'][0]['errors'])
    assert '0 times' in errs and 'is in Russian' in errs and 'already a link' in errs
    ok = engine.save_drafts(linked, 'internal-links', [{'finding': k, 'why': 'Nothing links to the deluxe room.',
                                                        'links': [{'source': U('/dining/'),
                                                                   'phrase': 'Deluxe Room with a sea view'}]}])
    assert not ok['rejected']


def test_propose_apply_verify(linked, swp):
    chk = _check(linked)
    drafts = [{'finding': _f(chk, 'link_orphan', '/rooms/deluxe/')['id'], 'why': 'Nothing links to the deluxe room.',
               'links': [{'source': U('/dining/'), 'phrase': 'Deluxe Room with a sea view'}]},
              {'finding': _f(chk, 'link_cross_lang', '/rooms/')['id'], 'accept': True,
               'why': 'The English rooms page sends guests to the Russian deluxe page.'},
              {'finding': _f(chk, 'link_generic', '/dining/')['id'], 'accept': True,
               'why': '"read more" does not say where the link goes.'}]
    assert not engine.save_drafts(linked, 'internal-links', drafts)['rejected']
    res = engine.propose(linked, 'internal-links', render=False)
    assert res['changes'] == 2 and res['manual_tasks'] == 1
    cid = res['change_id']
    changes.approve(linked, cid, 'all', '"approve all" (user, 5 Dec)')
    out = apply.apply(linked, cid, cid)
    assert out['written'] == 2 and not out['skipped']
    dining = swp.posts[swp._post(U('/dining/'))[0]]['body']
    assert f'<a href="{U("/rooms/deluxe/")}">Deluxe Room with a sea view</a>' in dining
    assert dining.count('relax in our') == 1                       # nothing else changed
    assert U('/rooms/deluxe/') in swp.posts[swp._post(U('/rooms/'))[0]]['body']
    v = verify.verify(linked, 'internal-links', cid)
    assert v['counts']['live'] == 2
