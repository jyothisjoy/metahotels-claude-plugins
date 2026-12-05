"""A fake Google Business Profile API for the gbp tests: every endpoint the plugin calls (Account Management, Business
Information, Performance, Lodging, My Business v4 media / posts / reviews), answered from memory. No network.

bluebay(tmp_path) writes a two-hotel group site (bluebay.com): alpha (linked to locations/111, English + Arabic pages,
a Mirai booking engine, photos, facts, a keyword map) and beta (no profile).
"""
import copy
import csv
import json
import re
from datetime import date, timedelta
from urllib.parse import urlparse

import pytest

from hotel_seo_tools import gbp, gbp_write, geo, group

SITE = 'https://bluebay.com'
UP = SITE + '/wp-content/uploads/2026/01/'
LOC = 'locations/111'
ACC = 'accounts/1'
ENGINE = 'https://book.mirai.com/en/?idtokenprovider=4321'
TODAY = date(2026, 12, 5)


class Resp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data
        self.text = json.dumps(data or {})
        self.content = self.text.encode() if data is not None else b''

    def json(self):
        return self._data


def _review(rid, stars, text, day, reply=None, reply_day=None, updated=None, name='Sam Taylor'):
    r = {'reviewId': rid, 'name': f'{ACC}/{LOC}/reviews/{rid}', 'starRating': stars, 'comment': text,
         'createTime': f'{day}T10:00:00Z', 'updateTime': f'{updated or day}T10:00:00Z',
         'reviewer': {'displayName': name}}
    if reply:
        r['reviewReply'] = {'comment': reply, 'updateTime': f'{reply_day or day}T12:00:00Z'}
    return r


def default_reviews():
    return [
        _review('r1', 'FIVE', 'Lovely stay, the Deluxe room had a great sea view and Omar at reception was so helpful.',
                '2026-11-28', name='Laura Smith'),
        _review('r2', 'ONE', 'The room was dirty and nobody answered the phone. Very disappointing.', '2026-11-25',
                name='Mark Jones'),
        _review('r3', 'FOUR', 'Отличный отель, очень чистые номера и вкусный завтрак.', '2026-11-20', name='Ольга'),
        _review('r4', 'FIVE', 'الفندق ممتاز والموظفين كويسين اوي والفطور حلو', '2026-11-18', name='محمد علي'),
        _review('r5', 'TWO', 'Ich hatte nach dem Abendessen eine Lebensmittelvergiftung. Das Zimmer war laut.',
                '2026-11-10', name='Klaus Weber'),
        _review('r6', 'FOUR', 'Updated: the pool was fixed on our second visit, the breakfast is still good.',
                '2026-09-01', reply='Thank you for staying with us.', reply_day='2026-09-02', updated='2026-11-30',
                name='Anna Lee'),
        _review('r7', 'FIVE', '', '2026-11-29', name='A Google User'),
        _review('r8', 'FIVE', 'Great location near the metro.', '2026-06-01', reply='Thank you!',
                reply_day='2026-06-03', name='Tom Fox'),
    ]


class FakeGoogle:
    def __init__(self):
        self.loc = {'name': LOC, 'title': 'Alpha Hotel Dubai', 'languageCode': 'en',
                    'websiteUri': SITE + '/', 'phoneNumbers': {'primaryPhone': '+971 4 123 4567'},
                    'categories': {'primaryCategory': {'name': 'categories/gcid:hotel', 'displayName': 'Hotel'},
                                   'additionalCategories': []},
                    'storefrontAddress': {'addressLines': ['1 Beach Road'], 'locality': 'Dubai', 'regionCode': 'AE'},
                    'latlng': {'latitude': 25.2, 'longitude': 55.27},
                    'profile': {'description': ''}, 'metadata': {'mapsUri': 'https://maps.google.com/?cid=1'}}
        self.google_updated = {'diffMask': ''}
        self.attrs = [{'name': 'attributes/has_wheelchair_accessible_entrance', 'values': [True]}]
        self.meta = [{'parent': 'attributes/url_reservations', 'displayName': 'Reservations link', 'valueType': 'URL'},
                     {'parent': 'attributes/has_wheelchair_accessible_entrance', 'displayName': 'Wheelchair entrance',
                      'valueType': 'BOOL'},
                     {'parent': 'attributes/has_wheelchair_accessible_restroom', 'displayName': 'Wheelchair restroom',
                      'valueType': 'BOOL'}]
        self.lodging = {'name': f'{LOC}/lodging', 'policies': {'checkinTime': {'hours': 14, 'minutes': 0}},
                        'pools': {'pool': True}}
        self.owner = [{'name': f'{ACC}/{LOC}/media/o{i}', 'mediaFormat': 'PHOTO', 'createTime': '2025-01-10T00:00:00Z',
                       'locationAssociation': {'category': cat}, 'insights': {'viewCount': '10'}}
                      for i, cat in enumerate(['COVER', 'EXTERIOR', 'ROOMS', 'ROOMS', 'FOOD_AND_DRINK'])]
        self.guest = [{'name': f'{ACC}/{LOC}/media/g1', 'mediaFormat': 'PHOTO', 'createTime': '2026-10-01T00:00:00Z',
                       'locationAssociation': {'category': 'ROOMS'}, 'insights': {'viewCount': '900'}}]
        self.posts = [{'name': f'{ACC}/{LOC}/localPosts/p1', 'topicType': 'STANDARD', 'state': 'LIVE',
                       'createTime': '2026-08-01T00:00:00Z', 'summary': 'Summer at the pool'}]
        self.reviews = default_reviews()
        self.views_now, self.views_before = 700, 1000           # per month: -30%
        self.terms = [{'searchKeyword': 'alpha hotel dubai', 'insightsValue': {'value': '500'}},
                      {'searchKeyword': 'hotel near metro', 'insightsValue': {'threshold': '15'}}]
        self.calls = []
        self.created = 0
        self.reject_description = False

    # ---- routing
    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.calls.append((method, url, copy.deepcopy(params), copy.deepcopy(json)))
        u = urlparse(url)
        host, path = u.netloc, u.path
        p = dict(params) if isinstance(params, dict) else dict(params or [])
        try:
            data = self.route(method, host, path, p, json, params)
        except KeyError as e:
            return Resp(404, {'error': {'message': f'not found {e}'}})
        if isinstance(data, Resp):
            return data
        return Resp(200, data)

    def route(self, method, host, path, p, body, raw_params):
        if host.startswith('mybusinessaccountmanagement'):
            return {'accounts': [{'name': ACC, 'accountName': 'MetaHotels'}]}
        if host.startswith('mybusinessbusinessinformation'):
            return self.info(method, path, p, body)
        if host.startswith('businessprofileperformance'):
            return self.perf(path, raw_params)
        if host.startswith('mybusinesslodging'):
            if path.endswith(':getGoogleUpdated'):
                return {}
            if method == 'PATCH':
                for m in p['updateMask'].split(','):
                    if m.endswith('Exception'):
                        continue
                    src, dst = body, self.lodging
                    parts = m.split('.')
                    for x in parts[:-1]:
                        src = (src or {}).get(x, {})
                        dst = dst.setdefault(x, {})
                    if parts[-1] in (src or {}):
                        dst[parts[-1]] = src[parts[-1]]
                return self.lodging
            return self.lodging
        if host.startswith('mybusiness.googleapis.com'):
            return self.v4(method, path, p, body)
        raise KeyError(host)

    def info(self, method, path, p, body):
        if path == f'/v1/{ACC}/locations':
            return {'locations': [self.loc]}
        if path == f'/v1/{LOC}':
            if method == 'PATCH':
                if self.reject_description and 'profile' in body:
                    return Resp(400, {'error': {'message': 'description is not allowed for this category'}})
                if p.get('validateOnly') == 'true':
                    return {}
                for m in p['updateMask'].split(','):
                    top = m.split('.')[0]
                    self.loc[top] = body[top]
                return self.loc
            return self.loc
        if path == f'/v1/{LOC}:getGoogleUpdated':
            return dict(self.google_updated, location=self.loc)
        if path == f'/v1/{LOC}/attributes':
            if method == 'PATCH':
                keep = {a['name']: a for a in self.attrs}
                for m in p['attributeMask'].split(','):
                    keep.pop(m, None)
                for a in body['attributes']:
                    keep[a['name']] = a
                self.attrs = list(keep.values())
            return {'attributes': self.attrs}
        if path == '/v1/attributes':
            if p.get('parent') and p.get('languageCode'):     # Google: "Field must not be set when parent is set."
                return Resp(400, {'error': {'message': 'language_code: Field must not be set when parent is set.'}})
            return {'attributeMetadata': self.meta}
        if path == '/v1/categories':
            name = p['filter'].split('=', 1)[1]
            if ' ' in name and not name.startswith('"'):
                return Resp(400, {'error': {'message': 'filter: displayName is the only supported filter'}})
            name = name.strip('"')
            return {'categories': [{'name': f'categories/gcid:{name.lower().replace(" ", "_")}', 'displayName': name}]}
        raise KeyError(path)

    def perf(self, path, raw_params):
        if path.endswith(':fetchMultiDailyMetricsTimeSeries'):
            series = []
            for metric in gbp.DAILY_METRICS:
                vals = []
                d = date(2024, 12, 1)
                while d <= date(2026, 11, 1):
                    recent = d >= date(2025, 12, 1)
                    v = (self.views_now if recent else self.views_before) if 'IMPRESSIONS' in metric else 30
                    vals.append({'date': {'year': d.year, 'month': d.month, 'day': 1}, 'value': str(v)})
                    d = (d + timedelta(days=32)).replace(day=1)
                series.append({'dailyMetric': metric, 'timeSeries': {'datedValues': vals}})
            return {'multiDailyMetricTimeSeries': [{'dailyMetricTimeSeries': series}]}
        if '/searchkeywords/' in path:
            return {'searchKeywordsCounts': self.terms}
        raise KeyError(path)

    def v4(self, method, path, p, body):
        base = f'/v4/{ACC}/{LOC}'
        if path == f'{base}/media':
            if method == 'POST':
                self.created += 1
                item = {'name': f'{ACC}/{LOC}/media/new{self.created}', 'mediaFormat': 'PHOTO',
                        'locationAssociation': body['locationAssociation'], 'googleUrl': 'https://lh3/x'}
                self.owner.append(dict(item, createTime='2026-12-05T00:00:00Z'))
                return item
            return {'mediaItems': self.owner, 'totalMediaItemCount': len(self.owner)}
        if path == f'{base}/media/customers':
            return {'mediaItems': self.guest, 'totalMediaItemCount': len(self.guest)}
        if path == f'{base}/localPosts':
            if method == 'POST':
                self.created += 1
                post = dict(body, name=f'{ACC}/{LOC}/localPosts/new{self.created}', state='LIVE',
                            createTime='2026-12-05T00:00:00Z')
                self.posts.append(post)
                return post
            return {'localPosts': self.posts}
        if path.startswith(f'{base}/localPosts/') or path.startswith(f'{base}/media/'):
            name = path[len('/v4/'):]
            for x in self.posts + self.owner:
                if x['name'] == name:
                    return x
            raise KeyError(name)
        if path == f'{base}/reviews':
            st = [gbp.STARS[r['starRating']] for r in self.reviews]
            return {'reviews': self.reviews, 'averageRating': round(sum(st) / len(st), 1),
                    'totalReviewCount': len(self.reviews)}
        m = re.fullmatch(base + r'/reviews/([^/]+)(/reply)?', path)
        if m:
            rv = next(r for r in self.reviews if r['reviewId'] == m.group(1))
            if m.group(2) and method == 'PUT':
                rv['reviewReply'] = {'comment': body['comment'], 'updateTime': '2026-12-05T09:00:00Z'}
                return rv['reviewReply']
            return rv
        raise KeyError(path)


def write_csv(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, '') for c in cols})


def bluebay(tmp_path, signoff='Omar, Guest Relations Manager', contact=''):
    """The two-hotel site with a crawl, pages.csv, facts and a keyword map. Returns the domain folder."""
    d = tmp_path / 'bluebay.com'
    hotels = [{'slug': 'alpha', 'name': 'Alpha Hotel Dubai', 'city': 'Dubai', 'country': 'AE',
               'paths': {'en': ['/hotels/alpha/'], 'ar': ['/ar/hotels/alpha/']}, 'gbp_location': LOC,
               'review_signoff': signoff, 'review_contact': contact},
              {'slug': 'beta', 'name': 'Beta Resort', 'city': 'Hurghada', 'country': 'EG',
               'paths': {'en': ['/hotels/beta/']}}]
    group.save(d, {'name': 'Bluebay Hotels', 'site': SITE}, hotels,
               {'default': 'en', 'list': [{'code': 'en', 'prefix': '/'}, {'code': 'ar', 'prefix': '/ar/'}]})
    hdir = d / 'hotels' / 'alpha'
    (hdir / 'hotel.json').write_text(json.dumps({'gbp': {'location': LOC, 'account': ACC}}), encoding='utf-8')
    pages = [('/hotels/alpha/', 'en', 'home'), ('/hotels/alpha/rooms/', 'en', 'rooms'),
             ('/hotels/alpha/rooms/deluxe/', 'en', 'room'), ('/hotels/alpha/rooms/suite/', 'en', 'room'),
             ('/hotels/alpha/dining/', 'en', 'dining'), ('/hotels/alpha/spa/', 'en', 'spa-wellness'),
             ('/hotels/alpha/location/', 'en', 'location'), ('/ar/hotels/alpha/', 'ar', 'home'),
             ('/hotels/beta/', 'en', 'home')]
    imgs = {'/hotels/alpha/': [UP + 'facade-1024x683.jpg', 'https://cdn.other.com/pool.jpg'],
            '/hotels/alpha/rooms/deluxe/': [UP + 'deluxe-1024x683.jpg'],
            '/hotels/alpha/dining/': [UP + 'buffet.jpg'], '/hotels/alpha/spa/': [UP + 'spa.png']}
    urls = [{'url': SITE + p, 'status_code': 200, 'title': p, 'images': [{'src': s, 'alt': ''} for s in imgs.get(p, [])]}
            for p, _, _ in pages]
    urls[0]['images'] += [{'src': UP + 'ChIJjXSAnz5MUxQRJ-tJfIs1ifg_839b.jpg', 'alt': 'Maria S profile picture'},
                          {'src': UP + 'guest-face.jpg', 'alt': 'Tom profile picture'},
                          {'src': UP + 'lagoon-pool-1024x683.webp', 'alt': 'Lagoon pool'}]
    crawl = d / 'crawl-2026-12-01'
    crawl.mkdir(parents=True)
    links = [{'source_url': SITE + '/hotels/alpha/', 'target_url': ENGINE},
             {'source_url': SITE + '/hotels/alpha/rooms/', 'target_url': ENGINE},
             {'source_url': SITE + '/hotels/alpha/', 'target_url': 'https://www.booking.com/hotel/ae/alpha.html'}]
    (crawl / 'crawl.json').write_text(json.dumps({'urls': urls, 'links': links, 'stats': {'baseUrl': SITE}}),
                                      encoding='utf-8')
    write_csv(crawl / 'pages.csv', [{'url': SITE + p, 'hotel': 'beta' if 'beta' in p else 'alpha', 'lang': lg,
                                     'page_type': t, 'status': 200, 'title': p, 'indexable': 'True'}
                                    for p, lg, t in pages],
              ['url', 'hotel', 'lang', 'cluster', 'page_type', 'status', 'title', 'h1', 'indexable'])
    (hdir / 'hotel-facts.json').write_text(json.dumps({'facts': [
        {'fact': 'Check-in time: 15:00', 'source': 'hotel questionnaire 2026-11-20'},
        {'fact': 'Reservations email: stay@bluebay.com', 'source': 'hotel email 2026-11-20'},
        {'fact': 'Free Wi-Fi in all rooms', 'source': 'hotel questionnaire 2026-11-20'},
        {'fact': 'The spa has six treatment rooms', 'source': 'hotel questionnaire 2026-11-20'}]}), encoding='utf-8')
    write_csv(hdir / 'keyword-map.csv', [
        {'market': 'en-GB', 'lang': 'en', 'keyword': 'alpha hotel dubai', 'type': 'brand', 'score': 90,
         'target_page': SITE + '/hotels/alpha/'},
        {'market': 'en-GB', 'lang': 'en', 'keyword': 'beach hotel dubai', 'type': 'feature', 'score': 70,
         'target_page': SITE + '/hotels/alpha/'},
        {'market': 'en-GB', 'lang': 'en', 'keyword': 'sea view room', 'type': 'room-offer', 'score': 50,
         'target_page': SITE + '/hotels/alpha/rooms/'}],
        ['market', 'lang', 'keyword', 'type', 'volume', 'score', 'target_page'])
    return d


@pytest.fixture
def google(monkeypatch, tmp_path):
    """The fake API wired in: requests, sign-in, the change key and log, the website check and geocoding."""
    g = FakeGoogle()
    monkeypatch.setattr(gbp.requests, 'request', g.request)
    monkeypatch.setattr(gbp, '_auth', lambda: {})
    monkeypatch.setattr(gbp, 'configured', lambda: (True, ''))
    monkeypatch.setattr(gbp_write, 'KEY_FILE', tmp_path / 'key')
    monkeypatch.setattr(gbp_write, 'LOG', tmp_path / 'log.jsonl')
    monkeypatch.setattr(gbp, '_website_check', lambda uri, site: {
        'website_uri': uri, 'utm': 'utm_' in uri, 'status': 200, 'redirects': 0, 'final_url': uri, 'problems': []})
    monkeypatch.setattr(geo, 'geocode', lambda q: {'found': False})
    return g
