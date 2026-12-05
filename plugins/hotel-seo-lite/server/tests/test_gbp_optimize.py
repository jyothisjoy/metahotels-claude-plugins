"""gbp optimize: scope, UTM links, description rules, the 10-area scorecard, photos from the hotel's own site only,
the post plan against Google's hotel post policy, locked fields, partial approval, apply / verify and the documents.
Every Google call goes to the fake API in gbp_fake (no network)."""
import json

import pytest

from hotel_seo_tools import gbp_optimize as go, gbp_write, group

import gbp_fake as F
from gbp_fake import google  # noqa: F401 - fixture

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x04\x00\x00\x00\x03\x00\x08\x02\x00\x00\x00' + b'\x00' * 20_000)


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(go, '_today', lambda: F.TODAY)
    return F.bluebay(tmp_path)


def _check(site):
    out = go.check(site, 'alpha', today=F.TODAY, render=False)
    assert out['checked'], out
    return json.loads((site / 'hotels' / 'alpha' / 'gbp' / 'optimize' / F.TODAY.isoformat() / 'check.json')
                      .read_text(encoding='utf-8'))


def _look(site, url, body=PNG):
    return go.photo(site, 'alpha', url, download=lambda u, h: (body, 'image/png'))


# ---------------------------------------------------------------- links

def test_utm_url_per_hotel_page(site):
    reg = group.load(site)
    alpha = next(h for h in reg['hotels'] if h['slug'] == 'alpha')
    assert go.hotel_page(reg, alpha) == F.SITE + '/hotels/alpha/'
    assert go.hotel_page(reg, alpha, 'ar') == F.SITE + '/ar/hotels/alpha/'
    u = go.utm_url(go.hotel_page(reg, alpha))
    assert u == F.SITE + '/hotels/alpha/?utm_source=google&utm_medium=organic&utm_campaign=gbp'
    assert go.has_utm(u) and not go.has_utm(F.SITE + '/hotels/alpha/')
    # old tags replaced, other parameters kept, a post gets its own utm_content
    v = go.utm_url(F.SITE + '/hotels/alpha/?lang=en&utm_source=fb&utm_campaign=x', 'post-week-2')
    assert 'lang=en' in v and 'utm_source=google' in v and 'utm_source=fb' not in v and 'utm_content=post-week-2' in v
    assert go.same_page(u, F.SITE + '/hotels/alpha')


def test_scope_lists_hotels_without_a_profile_with_the_fix(site):
    reg, linked, unlinked = go.scope(site)
    assert [h['slug'] for h in linked] == ['alpha'] and linked[0]['account'] == F.ACC
    assert unlinked[0]['slug'] == 'beta' and 'gbp_link' in unlinked[0]['fix']
    _, linked, unlinked = go.scope(site, managed={'locations/999': F.ACC})
    assert not linked and any('not managed by metahotels.m@gmail.com' in u['fix'] for u in unlinked)


# ---------------------------------------------------------------- description

GOOD = ('Alpha Hotel Dubai sits on Beach Road, a short walk from the metro, with 120 rooms facing the Gulf. '
        'Guests start the day with breakfast on the terrace, spend the afternoon at the spa or the pool, and end it '
        'with dinner at the seafood restaurant. A good base for a beach hotel stay in Dubai, close to the marina.')


@pytest.mark.parametrize('text, problem', [
    (GOOD + ' ' + 'x' * 600, '750'),
    (GOOD + ' Book at www.bluebay.com today.', 'link'),
    (GOOD + ' Rooms from AED 450 a night.', 'price'),
    (GOOD + ' Ask about our special offers.', 'offer'),
    (GOOD + ' THE BEST LUXURY STAY IN TOWN.', 'capitals'),
    ('Keywords: beach hotel dubai, hotel dubai, sea view, cheap hotel, dubai hotel, family hotel', 'keyword list'),
    (GOOD + ' Every beach hotel dubai guest loves a beach hotel dubai view at this beach hotel dubai.', 'stuffing'),
    ('فندق ألفا على شاطئ دبي مع إطلالة على البحر وغرف واسعة ومطعم للمأكولات البحرية ومنتجع صحي.', 'script'),
])
def test_description_validation_rejects(text, problem):
    probs, _ = go.validate_description(text, 'en', [{'keyword': 'beach hotel dubai'}], 'Alpha Hotel Dubai')
    assert any(problem in p for p in probs), probs


def test_description_validation_accepts_a_good_one():
    probs, warns = go.validate_description(GOOD, 'en', [{'keyword': 'beach hotel dubai'}], 'Alpha Hotel Dubai')
    assert probs == []
    assert not any('none of the top keywords' in w for w in warns)


# ---------------------------------------------------------------- scorecard

def test_scorecard_scores_each_area(site, google):
    c = _check(site)
    st = {r['area']: r for r in c['scorecard']}
    assert [r['area'] for r in c['scorecard']] == [k for k, _ in go.AREAS]
    # 1 core: the link goes to the group home page, without UTM
    assert st['core']['status'] == 'problem' and 'group home page' in st['core']['reason']
    assert 'UTM' in st['core']['reason']
    # 2 categories: the site has a spa and a restaurant, the profile lists neither
    assert st['categories']['status'] == 'improve' and {'Spa', 'Restaurant'} <= set(st['categories']['suggested'])
    # 3 description: empty on a hotel profile
    assert st['description']['status'] == 'improve' and 'Google writes the description' in st['description']['reason']
    # 4 lodging: check-in 14:00 on the profile, 15:00 in the facts
    assert st['lodging']['status'] == 'problem' and 'Check-in' in st['lodging']['reason']
    assert st['lodging']['ready_changes'] == {'policies.checkinTime': '15:00'}
    # 5 attributes: no reservations link; the booking engine comes from the crawl, not Booking.com
    assert st['attributes']['status'] == 'improve' and 'book.mirai.com' in st['attributes']['reason']
    assert c['booking_engine'] == F.ENGINE
    # 6 photos: no logo, few owner photos, a guest photo leads ROOMS, nothing new since Jan 2025
    r = st['photos']['reason']
    assert st['photos']['status'] == 'problem' and 'no owner photo of the profile (logo)' in r
    assert 'guest photo is the most viewed in ROOMS' in r and 'nothing new since 2025-01-10' in r
    # 7 posts: last one in August
    assert st['posts']['status'] == 'improve' and 'days old' in st['posts']['reason']
    # 8 reviews: an unanswered 1-star review
    assert st['reviews']['status'] == 'problem' and 'unanswered 1-2 star' in st['reviews']['reason']
    # 9 performance: views down 30%; profile search terms vs the keyword map
    assert st['performance']['status'] == 'problem' and '-30.0%' in st['performance']['reason']
    assert 'hotel near metro' in ' '.join(st['performance']['details'])
    # 10 consistency: no audit findings for the crawl yet
    assert st['consistency']['status'] == 'not checked'
    assert all(m[0] == 'GET' for m in google.calls), 'check is read only'


def test_scorecard_ok_when_the_profile_is_healthy(site, google):
    google.loc['websiteUri'] = go.utm_url(F.SITE + '/hotels/alpha/')
    google.loc['categories']['additionalCategories'] = [{'displayName': 'Spa'}, {'displayName': 'Restaurant'}]
    google.loc['profile']['description'] = GOOD
    google.lodging['policies']['checkinTime'] = {'hours': 15, 'minutes': 0}
    google.lodging['policies']['checkoutTime'] = {'hours': 12, 'minutes': 0}
    google.lodging['connectivity'] = {'freeWifi': True, 'wifiAvailable': True}
    google.lodging['wellness'] = {'spa': True}
    google.attrs += [{'name': 'attributes/url_reservations', 'uriValues': [{'uri': F.ENGINE}]},
                     {'name': 'attributes/has_wheelchair_accessible_restroom', 'values': [True]}]
    google.owner = [{'name': f'o{i}', 'mediaFormat': 'PHOTO', 'createTime': '2026-11-01T00:00:00Z',
                     'locationAssociation': {'category': c}, 'insights': {'viewCount': '1000'}}
                    for c in ('COVER', 'PROFILE') for i in range(1)] + \
                   [{'name': f'{c}{i}', 'mediaFormat': 'PHOTO', 'createTime': '2026-11-01T00:00:00Z',
                     'locationAssociation': {'category': c}, 'insights': {'viewCount': '1000'}}
                    for c in ('EXTERIOR', 'ROOMS', 'COMMON_AREA', 'FOOD_AND_DRINK') for i in range(10)]
    google.posts[0]['createTime'] = '2026-11-28T00:00:00Z'
    for r in google.reviews:
        r['reviewReply'] = {'comment': 'Thank you', 'updateTime': r['createTime']}
        r['starRating'] = 'FOUR' if r['starRating'] in ('ONE', 'TWO') else r['starRating']
    google.views_now = google.views_before
    st = {r['area']: r['status'] for r in _check(site)['scorecard']}
    assert st == {'core': 'ok', 'categories': 'ok', 'description': 'ok', 'lodging': 'ok', 'attributes': 'ok',
                  'photos': 'ok', 'posts': 'ok', 'reviews': 'ok', 'performance': 'ok', 'consistency': 'not checked'}, st


def test_a_section_google_refuses_is_not_checked(site, google, monkeypatch):
    orig = google.route

    def no_perf(method, host, path, p, body, raw):
        if host.startswith('businessprofileperformance'):
            return F.Resp(403, {'error': {'message': 'quota 0'}})
        return orig(method, host, path, p, body, raw)
    monkeypatch.setattr(google, 'route', no_perf)
    st = {r['area']: r for r in _check(site)['scorecard']}
    assert st['performance']['status'] == 'not checked' and '403' in st['performance']['reason']


# ---------------------------------------------------------------- worklist, photos, draft

def test_photos_only_from_the_hotels_own_site(site, google):
    _check(site)
    wl = go.worklist(site, 'alpha')
    urls = [p['url'] for p in wl['photo_candidates']]
    assert F.UP + 'facade.jpg' in urls and F.UP + 'deluxe.jpg' in urls      # full size, size suffix dropped
    assert not any('cdn.other.com' in u for u in urls)
    assert not any('ChIJ' in u or 'guest-face' in u for u in urls), 'review-widget avatars are photos of guests'
    other = wl['photos_in_other_formats']
    assert other['count'] == 1 and other['examples'][0]['url'] == F.UP + 'lagoon-pool.webp'
    assert 'JPG originals' in other['manual_task']
    with pytest.raises(ValueError, match="not on the hotel's site"):
        go.photo(site, 'alpha', 'https://cdn.other.com/pool.jpg', download=lambda u, h: (PNG, 'image/png'))
    c = json.loads((go.current_run(site, 'alpha') / 'check.json').read_text(encoding='utf-8'))
    reg = group.load(site)
    _, errors, _ = go.validate_draft({'photos': [{'url': F.UP + 'facade.jpg', 'category': 'EXTERIOR'}]}, c, reg, {})
    assert any('not looked at yet' in e for e in errors)
    _, errors, _ = go.validate_draft({'photos': [{'url': 'https://cdn.other.com/x.jpg', 'category': 'EXTERIOR'}]},
                                     c, reg, {})
    assert any("not an https image on the hotel's own site" in e for e in errors)
    got = _look(site, F.UP + 'facade.jpg')
    assert got['width'] == 1024 and got['height'] == 768 and got['usable']
    tiny = _look(site, F.UP + 'buffet.jpg', PNG[:16] + b'\x00\x00\x00\x64\x00\x00\x00\x64' + b'\x00' * 20_000)
    assert not tiny['usable'] and '250 px' in tiny['issues'][0]


def _posts(photo):
    topics = ['room', 'dining', 'experience', 'local event']
    pages = ['/hotels/alpha/rooms/deluxe/', '/hotels/alpha/dining/', '/hotels/alpha/spa/', '/hotels/alpha/location/']
    texts = ['Our Deluxe rooms look over the Gulf, with a balcony for slow mornings.',
             'The seafood restaurant serves the catch of the day on the terrace every evening.',
             'The spa has six treatment rooms; book a massage after a day on the beach.',
             'The Dubai Marina is a ten-minute walk away, with cafes along the water.']
    return [{'week': i + 1, 'topic': t, 'type': 'STANDARD', 'summary': s, 'button': 'LEARN_MORE',
             'url': F.SITE + p, 'photo_url': photo, 'language': 'en'}
            for i, (t, p, s) in enumerate(zip(topics, pages, texts))]


def test_post_plan_passes_the_hotel_post_policy(site, google):
    _check(site)
    _look(site, F.UP + 'facade.jpg')
    run = go.current_run(site, 'alpha')
    c = json.loads((run / 'check.json').read_text(encoding='utf-8'))
    reg, looked = group.load(site), go._looked(run)
    clean, errors, _ = go.validate_draft({'posts': _posts(F.UP + 'facade.jpg')}, c, reg, looked, F.TODAY)
    assert errors == []
    assert all(go.has_utm(p['url']) and f"utm_content=post-week-{p['week']}" in p['url'] for p in clean['posts'])
    assert [p['date'] for p in clean['posts']] == ['2026-12-07', '2026-12-14', '2026-12-21', '2026-12-28']
    for p in clean['posts']:          # what gbp_write would send passes the policy
        gbp_write._hotel_post_policy(p)
    bad = _posts(F.UP + 'facade.jpg')
    bad[0]['summary'] = 'Special offer: 20% off the Deluxe room this weekend.'
    bad[1]['type'] = 'OFFER'
    bad[2]['photo_url'] = F.UP + 'spa.png'          # not looked at
    _, errors, _ = go.validate_draft({'posts': bad[:3]}, c, reg, looked, F.TODAY)
    joined = ' '.join(errors)
    assert 'deals, promotions or discounts' in joined and 'STANDARD or EVENT only' in joined
    assert 'photo not looked at yet' in joined and 'one post for each of weeks 1-4' in joined


def test_locked_fields_are_never_proposed(site, google):
    _check(site)
    draft = {'title': 'Alpha Beach Hotel Dubai', 'address': {'addressLines': ['2 Beach Road']},
             'primary_category': 'Resort hotel', 'website': F.SITE + '/hotels/alpha/',
             'why': {'title': 'the signage says Alpha Beach Hotel'}}
    res = go.save_draft(site, 'alpha', draft)
    assert res['saved'], res
    saved = json.loads((go.current_run(site, 'alpha') / 'draft.json').read_text(encoding='utf-8'))
    assert not set(go.LOCKED) & set(saved)
    assert {m['what'] for m in saved['manual']} >= {'Business name', 'Address', 'Primary category'}
    assert all('re-verification' in m['risk'] for m in saved['manual'] if m['what'] in go.LOCKED.values())
    out = go.propose(site, 'alpha', render_doc=False)
    change = json.loads(open(out['change_file'], encoding='utf-8').read())
    sent = {k for op in change['ops'] for k in (op.get('body') or {})}
    assert sent == {'websiteUri'} and not change['allow_risky']


# ---------------------------------------------------------------- propose, partial approval, apply, verify

def _full_draft(site):
    _check(site)
    _look(site, F.UP + 'facade.jpg')
    return {'website': F.SITE + '/hotels/alpha/', 'description': GOOD,
            'description_why': 'no description yet; says where the hotel is and what it has',
            'attributes': {'url_reservations': F.ENGINE}, 'additional_categories': ['Spa', 'Conference center'], 'lodging': True,
            'photos': [{'url': F.UP + 'facade.jpg', 'category': 'EXTERIOR', 'why': 'the facade at dusk, sharp'}],
            'posts': _posts(F.UP + 'facade.jpg'),
            'why': {'website': 'the hotel page with UTM tags', 'attributes': 'the booking engine'}}


def test_partial_approval_builds_a_subset_change_file(site, google):
    assert go.save_draft(site, 'alpha', _full_draft(site))['saved']
    out = go.propose(site, 'alpha', render_doc=False)
    assert out['proposed'] and out['post_plan']
    change = json.loads(open(out['change_file'], encoding='utf-8').read())
    ids = [i['id'] for i in gbp_write.items(change)]
    assert {'listing:websiteUri', 'listing:profile', 'listing:categories', 'attribute:url_reservations',
            'lodging:policies.checkinTime', 'photo:1'} <= set(ids)
    assert not [c for c in google.calls if c[0] in ('PATCH', 'POST', 'PUT') and 'validateOnly' not in (c[2] or {})]
    # the user approves only the website link (the UTM change)
    sub = gbp_write.subset(out['change_file'], {'items': ['listing:websiteUri']}, 'approve just the website link')
    assert sub['checked'] and sub['parent'] == out['change_id'] and sub['change_id'] != out['change_id']
    new = json.loads(open(sub['change_file'], encoding='utf-8').read())
    assert len(new['ops']) == 1 and new['ops'][0]['body'] == {'websiteUri': go.utm_url(F.SITE + '/hotels/alpha/')}
    assert new['ops'][0]['params']['updateMask'] == 'websiteUri'
    # the original can no longer be sent as a whole
    assert 'split' in gbp_write.apply(out['change_file'], out['change_id'])['reason']
    res = gbp_write.apply(sub['change_file'], out['change_id'])          # the id the user approved
    assert res['status'] == 'applied' and res['results'][0]['read_back'] == 'live now'
    writes = [c for c in google.calls if c[0] == 'PATCH' and 'validateOnly' not in (c[2] or {})]
    assert len(writes) == 1 and writes[0][2]['updateMask'] == 'websiteUri'
    assert google.loc['websiteUri'].endswith('utm_campaign=gbp') and not google.loc['profile']['description']
    # a subset of attributes / lodging items
    out2 = go.propose(site, 'alpha', render_doc=False)
    sub2 = gbp_write.subset(out2['change_file'], {'kinds': ['lodging', 'attribute']}, 'yes to amenities and link')
    kinds = {op['kind'] for op in json.loads(open(sub2['change_file'], encoding='utf-8').read())['ops']}
    assert kinds == {'lodging', 'attributes'}


def test_verify_reports_live_and_overridden(site, google):
    _check(site)
    assert go.save_draft(site, 'alpha', {'website': F.SITE + '/hotels/alpha/', 'lodging': True})['saved']
    out = go.propose(site, 'alpha', render_doc=False)
    res = gbp_write.apply(out['change_file'], out['change_id'])
    assert res['status'] == 'applied', res
    from datetime import date, timedelta
    v = go.verify(site, 'alpha', out['change_id'], today=date.fromisoformat(res_day := json.loads(
        open(out['change_file'], encoding='utf-8').read())['applied'][:10]))
    assert {r['state'] for r in v['rows']} == {'live'}
    assert v['days_since'] == 0 and v['next_check'] == (date.fromisoformat(res_day) + timedelta(days=1)).isoformat()
    # Google puts its own website back
    google.loc['websiteUri'] = F.SITE + '/'
    google.google_updated = {'diffMask': 'websiteUri'}
    v = go.verify(site, 'alpha', out['change_id'], today=F.TODAY)
    web = next(r for r in v['rows'] if r['what'] == 'Website link')
    assert web['state'] == 'overridden by Google'


def test_google_refusing_the_description_keeps_the_rest(site, google):
    google.reject_description = True
    d = _full_draft(site)
    d.pop('posts')
    assert go.save_draft(site, 'alpha', d)['saved']
    out = go.propose(site, 'alpha', render_doc=False)
    assert out['proposed'] and out['refused_by_google'][0]['what'] == 'Description'
    change = json.loads(open(out['change_file'], encoding='utf-8').read())
    assert 'profile' not in change['ops'][0]['body']


def test_post_of_the_week_is_its_own_proposal(site, google):
    assert go.save_draft(site, 'alpha', _full_draft(site))['saved']
    go.propose(site, 'alpha', render_doc=False)
    p = go.propose_post(site, 'alpha', 2)
    assert p['proposed'] and p['date'] == '2026-12-14'
    change = json.loads(open(p['change_file'], encoding='utf-8').read())
    assert [op['kind'] for op in change['ops']] == ['post']
    assert change['ops'][0]['body']['callToAction']['url'].endswith('utm_content=post-week-2')


# ---------------------------------------------------------------- documents

def test_proposal_and_group_summary_render(site, google, tmp_path):
    assert go.save_draft(site, 'alpha', _full_draft(site))['saved']
    out = go.propose(site, 'alpha', render_doc=True)
    pdf_f, xlsx_f = out['documents']
    assert pdf_f.endswith(f'Business Profile Proposal - Alpha Hotel Dubai - {F.TODAY.isoformat()}.pdf')
    assert open(pdf_f, 'rb').read(5) == b'%PDF-'
    from openpyxl import load_workbook
    wb = load_workbook(xlsx_f)
    assert wb.sheetnames == ['Scorecard', 'Changes', 'Photos', 'Post plan', 'Manual tasks', 'Not changed']
    assert wb['Post plan'].max_row == 5
    doc = json.loads((go.current_run(site, 'alpha') / 'document.json').read_text(encoding='utf-8'))
    titles = [s['title'] for s in doc['sections']]
    assert titles[:4] == ['Scorecard', 'Changes proposed', 'Photos to add', 'Post plan for the next 4 weeks']
    # one page as an image, to look at
    from hotel_seo_tools import pdf
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={'width': 900, 'height': 1270})
        page.set_content(pdf.build_html(pdf.validate(doc)), wait_until='load')
        page.screenshot(path=str(tmp_path / 'proposal-page1.png'))
        b.close()
    assert (tmp_path / 'proposal-page1.png').stat().st_size > 10_000
    # group summary over several hotels
    c = json.loads((go.current_run(site, 'alpha') / 'check.json').read_text(encoding='utf-8'))
    files = go.group_summary(site, group.load(site), [c, dict(c, hotel='Alpha Copy')], F.TODAY)
    assert files[0].endswith('.pdf') and (site / 'gbp' / F.TODAY.isoformat()).exists()


def test_hotel_profile_without_a_reservations_attribute(site, google):
    """Real hotel profiles offer social links only: no reservations link to ask for, and a draft can't send one."""
    google.meta = [{'parent': f'attributes/url_{k}', 'displayName': k, 'valueType': 'URL'}
                   for k in ('facebook', 'instagram', 'tiktok')]
    google.attrs = [{'name': 'attributes/url_facebook', 'uriValues': [{'uri': 'https://facebook.com/alpha'}]}]
    c = _check(site)
    att = next(r for r in c['scorecard'] if r['area'] == 'attributes')
    assert att['status'] == 'ok' and att['reason'] == 'social links set'
    assert any('free booking links' in d for d in att['details'])
    assert c['data']['attributes_offered'] == ['url_facebook', 'url_instagram', 'url_tiktok']
    _, errors, _ = go.validate_draft({'attributes': {'url_reservations': F.ENGINE}}, c, group.load(site), {})
    assert any("doesn't offer it on this profile" in e for e in errors)


def test_reviews_area_scores_the_last_12_months(site, google):
    """An old unanswered backlog is named, but the reply rate is the last 12 months'."""
    for r in google.reviews:
        r['reviewReply'] = {'comment': 'Thank you', 'updateTime': r['createTime']}
    google.reviews += [F._review(f'old{i}', 'FIVE', 'Nice', '2024-05-0' + str(i + 1)) for i in range(8)]
    google.reviews.append(F._review('oldlow', 'ONE', 'Bad', '2024-04-01'))
    rv = next(r for r in _check(site)['scorecard'] if r['area'] == 'reviews')
    assert rv['status'] == 'improve' and '1 older unanswered 1-2 star review' in rv['reason']
    assert 'answered' not in rv['reason'].replace('unanswered', '')
    assert rv['summary']['reply_rate_pct'] == 100.0 and rv['summary']['unanswered_older'] == 9
