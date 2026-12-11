"""on-page redirections: broken addresses from the crawl, Search Console, the site's 404 log and the sitemap, each
redirected to the live page in the same language most like it; chains shortened, loops and server redirects as
tasks, rules pointing to a broken page retargeted; files and attack probes never redirected."""
import json

import pytest

from hotel_seo_tools import group
from hotel_seo_tools.onpage import apply, changes, engine
from hotel_seo_tools.onpage.activities import common
from hotel_seo_tools.onpage.activities import redirections as rd

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture

GONE = {U(p) for p in ('/offers/summer-2024/', '/rooms/deluxe-room.html', '/ru/nomera/semeinyi/', '/spa/',
                       '/gone-page/', '/one-hit/')}


@pytest.fixture
def broken(site, swp, monkeypatch):
    crawl = group.latest_crawl(site)
    f = crawl / 'crawl.json'
    data = json.loads(f.read_text(encoding='utf-8'))
    base = next(r for r in data['urls'] if r['url'] == U('/contact/'))

    def add(path, **kw):
        data['urls'].append(dict(base, url=U(path), hreflang=[], json_ld=[], **kw))
    add('/rooms/family/', status_code=404, word_count=0)
    add('/old/', status_code=301, redirects=[{'status_code': 301, 'url': U('/older/')}])
    add('/older/', status_code=301, redirects=[{'status_code': 301, 'url': U('/rooms/')}])
    add('/loop-a/', status_code=301, redirects=[{'status_code': 301, 'url': U('/loop-b/')}])
    add('/loop-b/', status_code=301, redirects=[{'status_code': 301, 'url': U('/loop-a/')}])
    data.setdefault('links', []).append({'source_url': U('/rooms/'), 'target_url': U('/rooms/family/'),
                                         'placement': 'body', 'is_internal': True, 'anchor_text': 'Family'})
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    group.partition(crawl, site)
    common._CRAWL.clear()
    snap = site / 'snapshot-2026-12-01'
    (snap / 'gsc' / 'en').mkdir(parents=True, exist_ok=True)
    (snap / 'gsc' / 'en' / 'pages.json').write_text(json.dumps([
        {'page': U('/offers/summer-2024/'), 'clicks': 30, 'impressions': 900},
        {'page': U('/rooms/'), 'clicks': 50, 'impressions': 2000}]), encoding='utf-8')
    swp.not_found = [
        {'url': '/rooms/deluxe-room.html', 'hits': 12, 'last_seen': '2026-12-08 10:00:00', 'referer': ''},
        {'url': '/ru/nomera/semeinyi/?utm_source=x', 'hits': 5, 'last_seen': '2026-12-07 09:00:00', 'referer': ''},
        {'url': '/wp-login.php', 'hits': 80, 'last_seen': '2026-12-09 01:00:00', 'referer': ''},
        {'url': '/.env', 'hits': 40, 'last_seen': '2026-12-09 01:00:00', 'referer': ''},
        {'url': '/wp-content/uploads/old.jpg', 'hits': 9, 'last_seen': '2026-12-09 01:00:00', 'referer': ''},
        {'url': '/one-hit/', 'hits': 1, 'last_seen': '2026-12-09 01:00:00', 'referer': ''}]
    swp.redirects = [{'source': '/promo/', 'target': '/gone-page/', 'code': 301}]
    live = [U(p) for p in ('/', '/rooms/', '/rooms/deluxe/', '/dining/', '/contact/', '/spa/')]
    monkeypatch.setattr(rd, 'sitemap_urls', lambda s: live)
    probed = []

    def probe(u):
        probed.append(u)
        return (404, '') if u in GONE else (200, '')
    monkeypatch.setattr(rd, 'probe', probe)
    swp.probed = probed
    return site


def _check(site):
    res = engine.check(site, 'redirections')
    chk = json.loads((engine.current_run(site, 'redirections') / 'check.json').read_text(encoding='utf-8'))
    return res, chk


def _fs(chk):
    return [f for p in chk['pages'] for f in p['findings']]


def _f(chk, path):
    return next(f for f in _fs(chk) if f['url'] == U(path))


def test_every_source_found_and_targeted_in_its_language(broken):
    _, chk = _check(broken)
    fam = _f(chk, '/rooms/family/')
    assert fam['code'] == 'rd_broken_linked' and fam['suggested'] == U('/rooms/')
    assert 'linked from 1 page' in fam['detail'] and fam['source'] == '/rooms/family/'
    off = _f(chk, '/offers/summer-2024/')
    assert off['code'] == 'rd_broken_search' and '30 Search Console clicks' in off['detail']
    assert off['suggested'] == U('/')                         # no offers page: the home page in that language
    dlx = _f(chk, '/rooms/deluxe-room.html')
    assert dlx['code'] == 'rd_404_log' and dlx['suggested'] == U('/rooms/deluxe/')    # the most alike address
    assert dlx['source'] == '/rooms/deluxe-room.html' and '12 visits in the 404 log' in dlx['detail']
    ru = _f(chk, '/ru/nomera/semeinyi/')
    assert ru['lang'] == 'ru' and ru['suggested'] == U('/ru/nomera/')                  # never another language
    assert _f(chk, '/spa/')['code'] == 'rd_sitemap_broken'
    chain = _f(chk, '/old/')
    assert chain['code'] == 'rd_redirect_chain' and chain['suggested'] == U('/rooms/')
    assert _f(chk, '/loop-a/')['code'] == 'rd_redirect_loop'
    rule = _f(chk, '/promo/')
    assert rule['code'] == 'rd_redirect_to_broken' and rule['old'] == '/gone-page/' and rule['suggested'] == U('/')


def test_probes_files_and_noise_left_out(broken, swp):
    _, chk = _check(broken)
    urls = {f['url'] for f in _fs(chk)}
    assert not {U('/wp-login.php'), U('/.env'), U('/wp-content/uploads/old.jpg'), U('/one-hit/')} & urls
    assert U('/rooms/family/') not in swp.probed            # the crawl already knows it
    assert all(not u.endswith('wp-login.php') for u in swp.probed)
    _check(broken)                                             # a second check the same day asks nothing again
    assert len(swp.probed) == len(set(swp.probed))


def test_no_404_log_is_a_warning(broken, swp):
    swp.not_found = None
    res, chk = _check(broken)
    assert any(w.startswith('404 log not read') for w in res['warnings'])
    assert _f(chk, '/rooms/family/') and not any(f['code'] == 'rd_404_log' for f in _fs(chk))


def test_target_must_be_live_and_same_language(broken):
    _, chk = _check(broken)
    k = _f(chk, '/rooms/deluxe-room.html')['id']
    bad = engine.save_drafts(broken, 'redirections', [{'finding': k, 'target': U('/ru/nomera/'), 'why': 'x'}])
    assert 'must stay in English' in ' '.join(bad['rejected'][0]['errors'])
    bad = engine.save_drafts(broken, 'redirections', [{'finding': k, 'target': U('/nowhere/'), 'why': 'x'}])
    assert 'not a page of this site' in ' '.join(bad['rejected'][0]['errors'])
    ok = engine.save_drafts(broken, 'redirections', [{'finding': k, 'target': U('/rooms/'),
                                                      'why': 'The old deluxe room address now opens the rooms page.'}])
    assert not ok['rejected']


def test_propose_apply(broken, swp):
    _, chk = _check(broken)
    why = 'Guests following the old address land on an error page; this sends them to the closest live page.'
    drafts = [{'finding': _f(chk, p)['id'], 'accept': True, 'why': why}
              for p in ('/rooms/family/', '/rooms/deluxe-room.html', '/promo/', '/old/', '/loop-a/')]
    drafts.append({'finding': _f(chk, '/ru/nomera/semeinyi/')['id'], 'skip': True,
                   'reason': 'The family room was removed on purpose and nothing links to it.'})
    assert not engine.save_drafts(broken, 'redirections', drafts)['rejected']
    res = engine.propose(broken, 'redirections', render=False)
    # chain: the redirects are not in the plugin (the server makes them); loop: a task
    assert res['changes'] == 3 and res['manual_tasks'] == 2 and res['kept'] == 1
    cid = res['change_id']
    changes.approve(broken, cid, 'all', '"approve all" (user, 10 Dec)')
    out = apply.apply(broken, cid, cid)
    assert out['written'] == 3 and not out['skipped']
    rules = {r['source']: r['target'] for r in swp.redirects}
    assert rules['/rooms/family/'] == U('/rooms/')
    assert rules['/rooms/deluxe-room.html'] == U('/rooms/deluxe/')
    assert rules['/promo/'] == U('/')                          # the rule that pointed to a broken page, retargeted
    promo = next(a for a in swp.writes if a.get('redirects', [{}])[0].get('source') == '/promo/')
    assert promo['on_existing'] == 'update'


def test_topic_words_and_placeholder():
    from hotel_seo_tools.onpage.activities import redirections as rd
    live = {'https://x.com/': 'en', 'https://x.com/rooms/': 'en', 'https://x.com/best-trails-fujairah/': 'en',
            'https://x.com/fujairah-weather/': 'en', 'https://x.com/about-fujairah/': 'en'}
    titles = {'https://x.com/best-trails-fujairah/': 'Best hiking trails in Fujairah'}
    info = {'languages': [{'code': 'en', 'prefix': '/'}], 'default': 'en'}
    best, why, alts = rd._targets('https://x.com/hiking-in-fujairah/', 'en', live, info, titles)
    assert best == 'https://x.com/best-trails-fujairah/'
    assert rd.PLACEHOLDER.search('/source URL') and rd.PLACEHOLDER.search('/target URL/')
    assert not rd.PLACEHOLDER.search('/old-rooms/deluxe/')
