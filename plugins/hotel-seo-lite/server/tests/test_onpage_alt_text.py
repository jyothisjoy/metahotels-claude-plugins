"""on-page alt-text: check (flags, decorative images left out), worklist per image, looking at images, validation,
items (shared media -> Chrome tasks), apply / verify / undo through a fake media library, documents, status.

Uses the seaview.com fixture and FakeWP of test_onpage_titles; the media tools are shaped like the real ones
(list-media with per_page / page / language, update-media with items [{attachment_id, alt_text}]). No network.
"""
import json
from urllib.parse import quote

import pytest

from hotel_seo_tools import group, sites
from hotel_seo_tools.onpage import apply, capabilities, changes, engine, verify
from hotel_seo_tools.onpage.activities import alt_text

import test_onpage_titles as T
from test_onpage_titles import site  # noqa: F401 - fixture

SITE = 'https://seaview.com'
UP = SITE + '/wp-content/uploads/2026/01/'
U = T.U

MEDIA_TOOLS = [t for t in T.ADAPTER_TOOLS if t['short'] not in ('list-media', 'update-media')] + [
    T._tool('mcp-adapter-list-media', 'Page through the media library, up to 100 items per call',
            {'per_page': {}, 'page': {}, 'language': {}, 'missing_alt': {}, 'mime_type': {}}, True),
    T._tool('mcp-adapter-update-media', 'Set the alt text, title, caption or description of media items',
            {'items': {'type': 'array', 'items': {'type': 'object', 'properties': {
                'attachment_id': {}, 'url': {}, 'alt_text': {}, 'caption': {}}}}}, False)]

LIBRARY = {   # attachment_id: (file, alt)
    501: ('pool.jpg', 'IMG_2231'), 502: ('deluxe-room.jpg', ''), 503: ('restaurant.jpg', 'Image of the restaurant'),
    504: ('beach.jpg', 'Hotel view'), 505: ('balcony.jpg', 'Hotel view'), 506: ('icon-wifi.png', ''),
    507: ('logo.svg', ''),
}
PAGE_IMAGES = {   # path: [(src, alt or None for no alt attribute, extra attributes)]
    '/': [(UP + 'pool-1024x683.jpg', 'IMG_2231', {'srcset': UP + 'pool-300x200.jpg 300w, ' + UP + 'pool.jpg 1600w'}),
          (UP + 'logo.svg', '', {}), ('https://www.facebook.com/tr?id=1', '', {'width': '1', 'height': '1'}),
          (UP + 'icon-wifi.png', None, {'width': '32', 'height': '32'})],
    '/rooms/': [(UP + 'deluxe-room.jpg', None, {}), (UP + 'pool-1024x683.jpg', 'IMG_2231', {})],
    '/dining/': [(UP + 'restaurant.jpg', 'Image of the restaurant', {})],
    '/contact/': [(UP + 'beach.jpg', 'Hotel view', {}), (SITE + '/wp-content/themes/seaview/lobby.jpg', '', {})],
    '/rooms/deluxe/': [(UP + 'balcony.jpg', 'Hotel view', {})],
    '/ar/': [(UP + 'pool-1024x683.jpg', 'IMG_2231', {})],
    '/ar/غرف/': [(UP + 'deluxe-room.jpg', 'Deluxe room with a sea view', {})],
    '/ru/': [(UP + 'pool-1024x683.jpg', 'IMG_2231', {})],
}
POOL = alt_text.image_key(UP + 'pool.jpg')
DELUXE = alt_text.image_key(UP + 'deluxe-room.jpg')
LOBBY = alt_text.image_key(SITE + '/wp-content/themes/seaview/lobby.jpg')


class MediaWP(T.FakeWP):
    def __init__(self, posts, per_language=False):
        super().__init__('adapter', posts)
        self.media = {i: {'file': f, 'alt': a} for i, (f, a) in LIBRARY.items()}
        self.per_language = per_language
        self.builder_alt = {}           # path -> alt the page builder prints instead of the library's

    def tools(self, site):
        return MEDIA_TOOLS

    def call(self, site, tool, args=None, _write_ok=False):
        t = sites.short(tool)
        args = args or {}
        if t == 'list-media':
            self.calls.append((t, args))
            if args.get('language') and not self.per_language:
                return {'structured': {'items': [], 'total': 0, 'total_pages': 0}}
            rows = [{'attachment_id': i, 'url': UP + m['file'], 'file': m['file'], 'alt_text': m['alt'],
                     'mime_type': 'image/svg+xml' if m['file'].endswith('svg') else 'image/jpeg', 'width': 1600,
                     'height': 1067, 'parent_id': 0} for i, m in self.media.items()]
            per, page = args.get('per_page', 50), args.get('page', 1)
            return {'structured': {'items': rows[(page - 1) * per: page * per], 'total': len(rows),
                                   'total_pages': -(-len(rows) // per)}}
        if t == 'update-media':
            if not _write_ok:
                raise PermissionError('write refused')
            res = []
            for e in args['items']:
                if e['attachment_id'] == self.fail_post:
                    res.append({'attachment_id': e['attachment_id'], 'success': False, 'error': 'locked'})
                    continue
                self.media[e['attachment_id']]['alt'] = e['alt_text']
                res.append({'attachment_id': e['attachment_id'], 'success': True})
            self.writes.append(args)
            return {'structured': {'success': True, 'results': res}, 'is_error': False, 'text': ''}
        return super().call(site, tool, args, _write_ok)

    def public_html(self, url):
        path = next(p for p in PAGE_IMAGES if U(p) == url)
        out = []
        for src, alt, _ in PAGE_IMAGES[path]:
            m = next((v for v in self.media.values() if alt_text.image_key(UP + v['file']) ==
                      alt_text.image_key(src)), None)
            shown = self.builder_alt.get(path, m['alt'] if m else (alt or ''))
            out.append(f'<img src="{src}" alt="{shown}">')
        return '<html><body>' + ''.join(out) + '</body></html>'


@pytest.fixture
def media_site(site):
    crawl = group.latest_crawl(site)
    f = crawl / 'crawl.json'
    data = json.loads(f.read_text(encoding='utf-8'))
    for u in data['urls']:
        path = next((p for p in PAGE_IMAGES if U(p) == u['url']), None)
        u['images'] = [{'src': s, **({'alt': a, 'has_alt': True} if a is not None else {'has_alt': False}), **x}
                       for s, a, x in PAGE_IMAGES.get(path, [])]
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return site


def _wp(monkeypatch, per_language=False):
    posts = {}
    for i, (path, (lg, title, desc, _)) in enumerate(T.PAGES.items(), 100):
        posts[i] = {'url': U(path), 'lang': lg, 'title': title, 'description': desc}
    fake = MediaWP(posts, per_language)
    monkeypatch.setattr(sites, 'tools', fake.tools)
    monkeypatch.setattr(sites, 'status', fake.status)
    monkeypatch.setattr(sites, 'call', fake.call)
    monkeypatch.setattr(verify, 'fetch', fake.public_html)
    return fake


@pytest.fixture
def mwp(media_site, monkeypatch):
    return _wp(monkeypatch)


def _png(w=60, h=40, rgb=(40, 120, 180)):
    """A real (tiny, one-colour) PNG, so the document preview renders."""
    import struct
    import zlib
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + \
        chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


def _fake_download(url, site_host):
    assert url.startswith(SITE)
    return _png(), 'image/png'


def _look(dom, *keys):
    for k in keys:
        alt_text.fetch_image(str(dom), k, download=_fake_download)


# ---------------------------------------------------------------- check

def test_check_flags_and_leaves_out_decorative(media_site, mwp):
    res = engine.check(str(media_site), 'alt-text')
    chk = json.loads(open(res['file'], encoding='utf-8').read())
    pg = {p['url']: p for p in chk['pages']}
    home = pg[U('/')]
    assert [im['key'] for im in home['images']] == [POOL]          # logo.svg, tracking pixel, 32 px icon left out
    assert sum(home['left_out'].values()) == 3 and 'from another website' in home['left_out']
    assert home['images'][0]['attachment_id'] == 501 and home['images'][0]['small'].endswith('pool-300x200.jpg')
    codes = lambda u: {x['code'] for x in pg[U(u)]['problems']}      # noqa: E731
    assert 'alt_filename' in codes('/')
    assert codes('/rooms/') >= {'alt_missing', 'alt_filename'}
    assert 'alt_generic' in codes('/dining/')
    assert 'alt_duplicate' in codes('/contact/') and 'alt_duplicate' in codes('/rooms/deluxe/')
    assert 'alt_wrong_language' in codes('/ar/غرف/')
    assert chk['pages'][0]['media_shared'] == 'shared'                # language filter finds nothing: shared media
    assert any(t['problem'] == 'The description is a file name' for t in res['top_problems'])


def test_worklist_one_entry_per_image(media_site, mwp):
    engine.check(str(media_site), 'alt-text')
    wl = engine.worklist(str(media_site), 'alt-text')
    pool = next(e for e in wl['entries'] if e['image'] == POOL)
    assert wl['entries'][0]['image'] == POOL                          # on most pages: first
    assert [l['lang'] for l in pool['languages']] == ['en', 'ar', 'ru']
    assert pool['languages'][0]['on_pages'] == 2 and pool['languages'][0]['key'] == POOL + '|en'
    assert pool['languages'][1]['written_by'].startswith('Chrome')
    assert 'Look at every image' in wl['rules']


# ---------------------------------------------------------------- looking + validation

def test_fetch_image_stays_on_the_site(media_site, mwp):
    engine.check(str(media_site), 'alt-text')
    with pytest.raises(ValueError):
        alt_text._download('https://evil.example/x.jpg', 'seaview.com')
    tried = []

    def dl(url, host):
        tried.append(url)
        if 'pool-300x200' not in url:
            raise ValueError('404')
        return b'\xff\xd8\xff' + b'0' * 10, 'image/jpeg'
    r = alt_text.fetch_image(str(media_site), 'pool.jpg', download=dl)       # by file name
    assert tried[0].endswith('pool-300x200.jpg') and r['file'].endswith('.jpg')
    assert POOL in alt_text._looked(str(media_site))


def test_validation(media_site, mwp):
    dom = str(media_site)
    engine.check(dom, 'alt-text')
    d = {'image': POOL, 'lang': 'en', 'alt': 'Outdoor pool with sun loungers and palm trees', 'why': 'Was a file name.'}
    r = engine.save_drafts(dom, 'alt-text', [d])
    assert 'look at the image first' in ' '.join(r['rejected'][0]['errors'])
    _look(dom, POOL, DELUXE, alt_text.image_key(UP + 'restaurant.jpg'))
    bad = [
        {'image': DELUXE, 'lang': 'en', 'alt': 'Image of a deluxe room', 'why': 'x'},
        {'image': DELUXE, 'lang': 'ar', 'alt': 'Deluxe room with a balcony', 'why': 'x'},
        {'image': alt_text.image_key(UP + 'restaurant.jpg'), 'lang': 'en', 'alt': 'IMG_4410.jpg', 'why': 'x'},
        {'image': POOL, 'lang': 'ru', 'alt': 'Бассейн ' * 20, 'why': 'x'},
        {'image': POOL, 'lang': 'en', 'alt': 'Outdoor pool in Hurghada', 'keyword': 'restaurants hurghada', 'why': 'x'},
        {'image': POOL, 'lang': 'de', 'alt': 'Pool', 'why': 'x'},
    ]
    r = engine.save_drafts(dom, 'alt-text', bad)
    errs = {e['key']: ' '.join(e['errors']) for e in r['rejected']}
    assert 'starts "Image of"' in errs[DELUXE + '|en']
    assert 'latin script' in errs[DELUXE + '|ar']
    assert 'file name' in errs[alt_text.image_key(UP + 'restaurant.jpg') + '|en']
    assert 'at most 125' in errs[POOL + '|ru']
    assert 'not in the alt text' in errs[POOL + '|en']
    assert 'not on any German page' in errs[POOL + '|de']
    assert r['saved'] == 0
    dup = [{'image': POOL, 'lang': 'en', 'alt': 'Outdoor pool with sun loungers', 'why': 'x'},
           {'image': DELUXE, 'lang': 'en', 'alt': 'Outdoor pool with sun loungers', 'why': 'x'}]
    r = engine.save_drafts(dom, 'alt-text', dup)
    assert any('each image needs its own' in ' '.join(e['errors']) for e in r['rejected'])


# ---------------------------------------------------------------- items, apply, verify, undo

DRAFTS = [
    {'image': POOL, 'lang': 'en', 'alt': 'Outdoor pool with sun loungers and palm trees by the Red Sea',
     'why': 'The text was a camera file name.'},
    {'image': POOL, 'lang': 'ar', 'alt': 'مسبح خارجي مع كراسي للتشمس وأشجار النخيل', 'why': 'Arabic for the same.'},
    {'image': POOL, 'lang': 'ru', 'alt': 'Открытый бассейн с шезлонгами и пальмами', 'why': 'Russian for the same.'},
    {'image': DELUXE, 'lang': 'en', 'alt': 'Deluxe room with a king bed and a sea view balcony',
     'why': 'The image had no description.'},
    {'image': LOBBY, 'lang': 'en', 'alt': 'Hotel lobby with marble floor and a seating area',
     'why': 'The image had no description.'},
]


def _proposed(dom):
    engine.check(dom, 'alt-text')
    _look(dom, POOL, DELUXE, LOBBY)
    r = engine.save_drafts(dom, 'alt-text', DRAFTS)
    assert r['saved'] == len(DRAFTS), r['rejected']
    return engine.propose(dom, 'alt-text', render=False)


def test_items_shared_media_become_web_team_tasks(media_site, mwp):
    dom = str(media_site)
    p = _proposed(dom)
    c, _ = changes.load(dom, p['change_id'])
    by = {((it['checks'] or {})['image'], it['lang']): it for it in c['items']}
    en = by[(POOL, 'en')]
    assert en['target_id'] == 501 and not en['manual'] and en['old'] == 'IMG_2231' and en['field'] == 'alt'
    assert by[(POOL, 'ar')]['manual'] and 'media translation' in by[(POOL, 'ar')]['manual_reason']
    assert by[(LOBBY, 'en')]['manual'] and 'not in the media library' in by[(LOBBY, 'en')]['manual_reason']
    assert p['changes'] == 2 and p['manual_tasks'] == 3


def test_items_per_language_media_are_written(media_site, monkeypatch):
    _wp(monkeypatch, per_language=True)
    dom = str(media_site)
    p = _proposed(dom)
    c, _ = changes.load(dom, p['change_id'])
    ar = next(it for it in c['items'] if it['lang'] == 'ar')
    assert not ar['manual'] and ar['target_id'] == 501


def test_apply_verify_undo(media_site, mwp):
    dom = str(media_site)
    cid = _proposed(dom)['change_id']
    assert apply.apply(dom, cid, cid)['applied'] is False                       # no approval yet
    changes.approve(dom, cid, 'all', 'User: "approve all"')
    mwp.media[502]['alt'] = 'Changed by the hotel'                              # someone edited it meanwhile
    res = apply.apply(dom, cid, cid)
    assert res['written'] == 1 and res['skipped'][0]['reason'] == 'changed on the site since the proposal'
    assert mwp.writes[0]['items'] == [{'attachment_id': 501, 'alt_text': DRAFTS[0]['alt']}]
    assert mwp.media[502]['alt'] == 'Changed by the hotel'
    assert res['cache']['purged']
    v = verify.verify(dom, 'alt-text', cid)
    assert v['counts']['live'] == 1
    mwp.builder_alt['/'] = 'Pool'                                               # the page prints its own alt
    v = verify.verify(dom, 'alt-text', cid)
    assert v['counts']['overridden'] == 1
    bid = res['batches'][0]['batch_id']
    u = apply.undo(dom, bid, bid)
    assert u['restored'] == 1 and mwp.media[501]['alt'] == 'IMG_2231'
    b = json.loads(open(res['batches'][0]['file'], encoding='utf-8').read())
    b['items'][0]['target_id'] = 502                                            # a tampered batch is refused
    open(res['batches'][0]['file'], 'w', encoding='utf-8').write(json.dumps(b))
    assert apply.undo(dom, bid, bid)['undone'] is False


def test_documents_and_status(media_site, mwp):
    dom = str(media_site)
    cid = _proposed(dom)['change_id']
    from hotel_seo_tools.onpage import document
    from openpyxl import load_workbook
    try:
        files = document.render_change(dom, cid)
    except Exception as e:  # noqa: BLE001 - no Chromium here
        if 'Executable' not in str(e) and 'playwright' not in str(e).lower():
            raise
        files = document.render_change(dom, cid, render_pdf=False)
    xlsx = next(f for f in files if f.endswith('.xlsx'))
    assert 'On-page Alt Text - Sea View Resort' in xlsx
    wb = load_workbook(xlsx)
    assert [c.value for c in wb['Manual tasks'][1]][:6] == ['Hotel', 'Language', 'Image', 'Media id', 'Pages',
                                                             'Alt text to paste']
    assert any(DRAFTS[1]['alt'] == c.value for c in wb['Manual tasks']['F'])
    doc = json.loads(next((media_site / 'onpage' / 'alt-text').glob('*/document-*.json')).read_text(encoding='utf-8'))
    blocks = next(s for s in doc['sections'] if s['title'] == 'The changes')['blocks']
    figs = [b['figures'] for b in blocks if 'figures' in b]
    assert figs and figs[0][0]['src'].startswith('data:image/png;base64,')
    assert any('media translation' in ' '.join(b) for s in doc['sections'] if s['title'] == 'How this was done'
               for b in [s['blocks'][0]['ul']])
    st = engine.status(dom, render=False)
    en = next(r for r in st['rows'] if r['lang'] == 'en')
    assert en['open']['Images to fix'] == 6       # pool, deluxe, restaurant, beach, balcony, lobby and 'alt-text' in en['last_check']


def test_capabilities_media(media_site, mwp):
    c = capabilities.detect(str(media_site), refresh=True)
    ops = c['operations']
    assert ops['write_media_alt']['fields'] == {'attachment_id': 'attachment_id', 'write_alt': 'alt_text'}
    assert ops['write_media_alt']['style'] == 'batch' and c['media_shared_across_languages'] == 'shared'
    assert capabilities.media_alt(c, [501, 999]) == {501: 'IMG_2231'}
    with pytest.raises(PermissionError):
        sites.call('seaview.com', 'update-media', {'items': []})


def test_lazy_images_read_from_the_page_and_text_flags():
    # #22: LiteSpeed lazy load leaves only a data: placeholder in the crawl; the page's data-src has the photo
    crawl = [{'src': 'data:image/gif;base64,R0lGOD', 'alt': 'Pool', 'has_alt': 'True'}]
    assert alt_text._lazy(crawl)
    imgs = alt_text.page_images('<img src="data:image/gif;base64,R0" data-src="/wp-content/uploads/pool.jpg" '
                                'data-lazyloaded="1" alt="Pool"><img data-src="/wp-content/uploads/spa.jpg">')
    assert [alt_text._srcs(i)[0][0] for i in imgs] == ['/wp-content/uploads/pool.jpg', '/wp-content/uploads/spa.jpg']
    assert imgs[0]['has_alt'] is True and imgs[1]['has_alt'] is False
    # #23: the crawl writes flags as text
    assert alt_text._truthy('False') is False and alt_text._truthy('True') is True


def test_media_translation_off_checks_main_language_only(media_site, mwp):

    group.edit(str(media_site), {"media_translation": "off"})
    assert group.load(str(media_site))["group"]["media_translation"] == "off"
    r = engine.check(str(media_site), "alt-text")
    chk = json.loads(open(r['file'], encoding='utf-8').read())
    assert {p['lang'] for p in chk['pages']} == {'en'}
    group.edit(str(media_site), {"media_translation": ""})
    assert "media_translation" not in group.load(str(media_site))["group"]
