"""on-page indexing: junk and thin pages, important pages hidden, sitemap and robots.txt, broken pages, redirect
chains, other host versions and URL Inspection; noindex and redirects written through the site, never noindex on a
page guests search for."""
import json

import pytest

from hotel_seo_tools import group
from hotel_seo_tools.onpage import apply, changes, engine
from hotel_seo_tools.onpage.activities import common
from hotel_seo_tools.onpage.activities import indexing as idx

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture


@pytest.fixture
def messy(site, monkeypatch):
    crawl = group.latest_crawl(site)
    f = crawl / 'crawl.json'
    data = json.loads(f.read_text(encoding='utf-8'))
    recs = {r['url']: r for r in data['urls']}
    base = recs[U('/contact/')]

    def add(path, **kw):
        r = dict(base, url=U(path), hreflang=[], json_ld=[])
        r.update(kw)
        data['urls'].append(r)
        return r
    add('/tag/beach/', status_code=200, word_count=40, robots='index, follow')
    add('/tag/pool/', status_code=200, word_count=40, robots='index, follow')
    add('/thanks/', status_code=200, word_count=30, robots='index, follow', title='Thank you', h1='Thank you',
        meta_description='')
    add('/rooms/family/', status_code=404, word_count=0)
    add('/old/', status_code=301, redirects=[{'status_code': 301, 'url': U('/older/')}])
    add('/older/', status_code=301, redirects=[{'status_code': 301, 'url': U('/rooms/')}])
    recs[U('/contact/')]['robots'] = 'noindex, follow'
    data.setdefault('links', []).append({'source_url': U('/rooms/'), 'target_url': U('/rooms/family/'),
                                         'placement': 'body', 'is_internal': True, 'anchor_text': 'Family'})
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    group.partition(crawl, site)
    common._CRAWL.clear()
    snap = site / 'snapshot-2026-12-01'
    (snap / 'gsc' / 'en').mkdir(parents=True, exist_ok=True)
    (snap / 'gsc' / 'en' / 'pages.json').write_text(json.dumps([{'page': U('/tag/pool/'), 'clicks': 12,
                                                                  'impressions': 300}]), encoding='utf-8')
    (snap / 'index').mkdir(exist_ok=True)
    (snap / 'index' / 'index_status.csv').write_text(
        'url,coverage,inspected\n' + U('/dining/') + ',Crawled - currently not indexed,2026-12-01\n',
        encoding='utf-8-sig')
    live = [U(p) for p in ('/', '/rooms/', '/rooms/deluxe/', '/dining/', '/contact/', '/tag/beach/')]
    monkeypatch.setattr(idx, 'sitemap_urls', lambda s: live)
    monkeypatch.setattr(idx, 'robots_txt', lambda s: 'User-agent: *\nDisallow: /dining/\n')
    monkeypatch.setattr(idx, 'probe', lambda u: (200, '') if u.startswith('http://') else (301, 'https://seaview.com/'))
    return site


def _check(site):
    engine.check(site, 'indexing')
    return json.loads((engine.current_run(site, 'indexing') / 'check.json').read_text(encoding='utf-8'))


def _all(chk, code):
    return [f for p in chk['pages'] for f in p['findings'] if f['code'] == code]


def _f(chk, code, path):
    return next(f for f in _all(chk, code) if f['url'] == U(path))


def test_check_finds_each_problem(messy, swp):
    chk = _check(messy)
    junk = {f['url'] for f in _all(chk, 'idx_junk_indexable')}
    assert U('/tag/beach/') in junk and U('/tag/pool/') not in junk       # pool has Search Console clicks
    assert _f(chk, 'idx_thin', '/thanks/')['suggested'] == 'noindex, follow'
    assert _f(chk, 'idx_important_noindex', '/contact/')['suggested'] == 'index, follow'
    assert 'Disallow: /dining/' in _f(chk, 'idx_robots_blocked', '/dining/')['manual']
    b = _f(chk, 'idx_broken_linked', '/rooms/family/')
    assert b['suggested'] == U('/rooms/') and 'linked from 1 page' in b['detail']
    ch = _f(chk, 'idx_redirect_chain', '/old/')
    assert ch['suggested'] == U('/rooms/') and ch['source'] == '/old/'
    assert any('http://seaview.com/' in f['detail'] for f in _all(chk, 'idx_duplicate_host'))
    assert _f(chk, 'idx_google_not_indexed', '/dining/')
    nis = _all(chk, 'idx_not_in_sitemap')
    assert nis and all(f['fix'] == 'manual' for f in nis)
    assert _all(chk, 'idx_sitemap_noindex')                               # /contact/ is noindex and listed


def test_redirect_target_must_stay_in_language(messy, swp):
    chk = _check(messy)
    k = _f(chk, 'idx_broken_linked', '/rooms/family/')['id']
    res = engine.save_drafts(messy, 'indexing', [{'finding': k, 'target': U('/ru/nomera/'), 'why': 'x'}])
    assert 'must stay in English' in ' '.join(res['rejected'][0]['errors'])
    ok = engine.save_drafts(messy, 'indexing', [{'finding': k, 'target': U('/rooms/deluxe/'),
                                                 'why': 'The family room page was removed.'}])
    assert not ok['rejected']


def test_propose_apply(messy, swp):
    chk = _check(messy)
    drafts = [{'finding': _f(chk, 'idx_important_noindex', '/contact/')['id'], 'accept': True,
               'why': 'Guests cannot find the contact page in Google.'},
              {'finding': _f(chk, 'idx_broken_linked', '/rooms/family/')['id'], 'accept': True,
               'why': 'A removed room page is still linked from the rooms page.'},
              {'finding': _f(chk, 'idx_robots_blocked', '/dining/')['id'], 'accept': True,
               'why': 'robots.txt stops Google reading the restaurant page.'}]
    assert not engine.save_drafts(messy, 'indexing', drafts)['rejected']
    res = engine.propose(messy, 'indexing', render=False)
    assert res['changes'] == 2 and res['manual_tasks'] == 1      # robots.txt is a web-team task
    cid = res['change_id']
    changes.approve(messy, cid, 'all', '"approve all" (user, 5 Dec)')
    out = apply.apply(messy, cid, cid)
    assert out['written'] == 2 and not out['skipped']
    assert swp.redirects == [{'source': '/rooms/family/', 'target': U('/rooms/'), 'code': 301}]
    assert swp.posts[swp._post(U('/contact/'))[0]]['robots'] == ['index', 'follow']
