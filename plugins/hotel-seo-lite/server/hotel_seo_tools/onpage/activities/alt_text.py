"""Activity: alt-text, the descriptions of the images on hotel pages, per image x language.

check: the images on each page (from the crawl: what Google sees), matched to the media library through the site's
MCP. Flags (code, then the plain words): alt_missing, alt_filename ("IMG_2231", "pool-view-2.jpg"), alt_generic
("image of..."), alt_duplicate (the same text on different images in one language), alt_wrong_language,
alt_too_long (over 125 characters), alt_stuffing (a word or keyword list repeated). Decorative images are left out:
icons, spacers and tracking pixels, SVG and tiny images, role="presentation" / aria-hidden, and images from other
websites.

draft: Claude looks at each image first (onpage_image downloads a small copy to view) and writes what it shows in
the page's language, at most 125 characters; a keyword only when it truly describes the image.

apply: the media library's alt field (write_media_alt). When the site shares one media item across languages
(capabilities: media_shared_across_languages), only the default language is written; the other languages become
Chrome tasks with the text ready to paste once media translation is on. Images whose alt text the page builder
sets on the page itself, and images that are not in the media library, are Chrome tasks too.
"""
import base64
import hashlib
import json
import re
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime

from ... import copylint, facts, group, languages, paths, sites
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register
from .titles import claims, has_keyword, wrong_language

NAME = 'alt-text'
ALT_MAX = copylint.ALT_MAX_CHARS                 # 125: screen readers stop around here
MIN_SIDE = 48                                    # px: smaller images are icons
THUMB_MAX_BYTES = 8_000_000
FIGURE_MAX_BYTES = 600_000                       # bigger previews are left out of the PDF
GENERIC = re.compile(
    r'^\s*(?:an?\s+)?(?:image|photo|picture|photograph|pic|graphic|img)\s+(?:of|showing)\b|'
    r'^\s*(?:изображение|фото(?:графия)?|картинка|снимок)\b|^\s*(?:صورة|صوره)\b|'
    r'^\s*(?:ein\s+)?(?:bild|foto)\s+(?:von|vom|der|des)\b|^\s*(?:une?\s+)?(?:image|photo)\s+(?:de|du|des)\b|'
    r'^\s*(?:un[a\']?\s+)?(?:immagine|foto)\s+(?:di|del|della)\b|^\s*(?:una?\s+)?(?:imagen|foto)\s+(?:de|del)\b|'
    r'^\s*(?:图片|照片)', re.I)
FILENAME = re.compile(
    r'(?i)\b(?:img|dsc|dscn|dcim|pxl|mvimg|screenshot|whatsapp[ _-]?image|photo|image)[ _-]?\d{2,}|'
    r'\.(?:jpe?g|png|webp|gif|svg|avif|heic)\b|^[\w-]*\d{5,}[\w-]*$|^[^\s]+(?:[-_][^\s]+){1,}$')
DECOR_NAME = re.compile(r'(?i)(?:^|[/_-])(?:icon|ico|spacer|pixel|blank|transparent|arrow|bullet|spinner|loader|'
                        r'loading|placeholder|divider|separator|dot|shadow|pattern|bg)(?:[_.-]|\d|$)')
SIZE_SUFFIX = re.compile(r'-\d+x\d+(?=\.[a-z0-9]+$)|-scaled(?=\.[a-z0-9]+$)', re.I)
PLAIN = {
    'alt_missing': 'No description (alt text)', 'alt_filename': 'The description is a file name',
    'alt_generic': 'The description starts "image of"', 'alt_duplicate': 'Same description as another image',
    'alt_wrong_language': 'Description in another language', 'alt_too_long': 'Description over 125 characters',
    'alt_stuffing': 'Words repeated in the description'}
RULES = ('Look at every image before you describe it: call onpage_image(domain, image) and read the file it returns. '
         'Write what the image shows, in the page\'s language, natively (never word for word from English), in at '
         'most 125 characters: the room, view, food or place, and the detail that makes it this hotel\'s ("Deluxe '
         'room with a balcony over the pool"). Name the hotel only when it is part of the picture (sign, facade). '
         'Do not start with "image of" or "photo of", do not list keywords, no prices, dates or "best". Add a '
         'keyword (field "keyword") only when it truly describes the image and it is one of the page\'s keywords. '
         'One draft per image and language: {"image": <key>, "lang": "ar", "alt": "...", "why": "..."}. '
         'A purely decorative image: {"image": <key>, "lang": ..., "decorative": true, "why": "..."}. '
         'When media are shared across languages, still write every language: the other languages become tasks '
         'for Claude in Chrome with your text ready to paste.')


# ---------------------------------------------------------------- images

def image_key(src):
    """The image's identity across sizes: its path without the WordPress size suffix ("-1024x683", "-scaled")."""
    u = urllib.parse.urlsplit(str(src or '').strip())
    p = urllib.parse.unquote(u.path).lower()
    p = re.sub(r'\.(jpe?g|png)\.webp$', r'.\1', p)
    return SIZE_SUFFIX.sub('', p)


def _file(src):
    return urllib.parse.unquote(urllib.parse.urlsplit(str(src)).path.rsplit('/', 1)[-1])


def _int(v):
    try:
        return int(float(str(v).replace('px', '')))
    except (TypeError, ValueError):
        return None


def _srcs(img):
    """Every URL an <img> may load: src, lazy-load attributes, srcset candidates (url, width)."""
    out = []
    for k in ('src', 'data_src', 'data-src', 'data_lazy_src', 'data-lazy-src', 'data-original'):
        v = img.get(k)
        if v and not str(v).startswith('data:'):
            out.append((str(v), None))
    for k in ('srcset', 'data_srcset', 'data-srcset'):
        for part in str(img.get(k) or '').split(','):
            bits = part.strip().split()
            if bits and not bits[0].startswith('data:'):
                w = _int(bits[1][:-1]) if len(bits) > 1 and bits[1].endswith('w') else None
                out.append((bits[0], w))
    return out


def decorative(img, src, site_host, media=None):
    """'' or why the image is left out."""
    if str(img.get('role') or '').lower() in ('presentation', 'none') or \
            str(img.get('aria_hidden') or img.get('aria-hidden') or '').lower() == 'true':
        return 'marked decorative in the page'
    host = languages.host_of(src) if src.startswith('http') else site_host
    if host and site_host and not (host == site_host or host.endswith('.' + site_host) or
                                   site_host.endswith('.' + host)):
        return 'from another website'
    f = _file(src).lower()
    if f.endswith('.svg') or (media or {}).get('mime', '').endswith('svg+xml'):
        return 'an SVG icon'
    if DECOR_NAME.search(f):
        return 'an icon or spacer (file name)'
    w = _int(img.get('width')) or _int((media or {}).get('width'))
    h = _int(img.get('height')) or _int((media or {}).get('height'))
    if (w and w <= MIN_SIDE) or (h and h <= MIN_SIDE):
        return f'too small to carry content ({w or "?"}x{h or "?"} px)'
    return ''


def _truthy(v):
    """The crawl stores flags as text ("True" / "False"): bool("False") would be True."""
    if isinstance(v, str):
        return v.strip().lower() in ('true', '1', 'yes')
    return bool(v)


def _lazy(imgs):
    """Does the crawl only see lazy-load placeholders on this page (src="data:..." with no real address)?"""
    return any(str(i.get('src') or '').startswith('data:') and not _srcs(i) for i in imgs) or \
        any(i.get('data_lazyloaded') or i.get('data-lazyloaded') for i in imgs)


def page_images(html_text):
    """The <img> tags of a page's HTML with their lazy-load attributes (data-src, data-srcset...), as crawl-style
    dicts: keys with '_' for '-', has_alt when the tag carries an alt attribute."""
    p = _Imgs().P()
    p.feed(html_text or '')
    out = []
    for img in p.imgs:
        img = dict(img)
        img['has_alt'] = 'alt' in img
        out.append(img)
    return out


def _crawl_images(domain):
    """{page url: [img dicts]} from the latest crawl."""
    crawl = group.latest_crawl(domain)
    f = paths.resolve(crawl) / 'crawl.json' if crawl else None
    if not f or not f.exists():
        return {}
    data = json.loads(f.read_text(encoding='utf-8'))
    return {u['url']: u.get('images') or [] for u in data.get('urls') or []}


def _library(caps, langs, shared):
    """{(lang or '', image key): media row}: one list when media are shared, one per language when translated."""
    out = {}
    if not caps or not caps.get('connected') or not capabilities.supported(caps, 'read_media'):
        return out, 'the site\'s WordPress MCP cannot list its media library'
    try:
        for lg in ([''] if shared != 'per-language' else langs):
            for m in capabilities.list_media(caps, language=lg):
                out.setdefault((lg, image_key(m['url'])), m)
    except Exception as e:  # noqa: BLE001 - check still runs on the crawl
        return out, f'media library not read: {str(e)[:150]}'
    return out, ''


def generic_start(alt):
    m = GENERIC.search(alt or '')
    return m.group(0).strip() if m else ''


def filename_like(alt, src=''):
    a = (alt or '').strip()
    if not a:
        return False
    stem = re.sub(r'\.[a-z0-9]+$', '', _file(src).lower()) if src else ''
    bare = re.sub(r'-\d+x\d+$|-scaled$', '', stem)
    return bool(FILENAME.search(a)) or (bool(stem) and a.lower() in (stem, bare))


def stuffed(alt, brands):
    from .titles import stuffing
    a = alt or ''
    return bool(stuffing(a, brands)) or a.count(',') >= 4 or a.count('|') >= 2


# ---------------------------------------------------------------- check

def check(ctx):
    caps = ctx.caps or {}
    reg = ctx.reg
    default = reg['languages']['default']
    shared = caps.get('media_shared_across_languages', 'unknown') if caps.get('connected') else 'unknown'
    # the owner keeps one image for every language on purpose: only the main language is checked and written
    main_only = (reg.get('group') or {}).get('media_translation') == 'off'
    site_host = languages.host_of((reg.get('group') or {}).get('site') or str(ctx.domain))
    crawl = _crawl_images(ctx.domain)
    lib, lib_note = _library(caps, sorted({p['lang'] for p in ctx.pages}), shared)
    pages = []
    for p in ctx.pages:
        if main_only and p['lang'] != default:
            continue
        brands = p['brand_names'] + ([p['group_name']] if p.get('group_name') else [])
        imgs, seen, left_out = [], set(), Counter()
        found = crawl.get(p['url'], [])
        if found and _lazy(found):
            # the crawl keeps only src: with lazy loading (LiteSpeed and others) every photo is a data: placeholder,
            # so read the page itself, where data-src / data-srcset carry the real addresses
            live = page_images(common.page_html(ctx.domain, p['url']))
            if live:
                found = live
        for img in found:
            cands = _srcs(img)
            if not cands:
                continue
            src = urllib.parse.urljoin(p['url'], cands[0][0])
            key = image_key(src)
            if key in seen:
                continue
            seen.add(key)
            media = lib.get(((p['lang'] if shared == 'per-language' else ''), key))
            why = decorative(img, src, site_host, media)
            if why:
                left_out[why] += 1
                continue
            alt = re.sub(r'\s+', ' ', str(img.get('alt') or '')).strip()
            small = sorted((w, urllib.parse.urljoin(p['url'], u)) for u, w in cands[1:] if w and w >= 300)
            imgs.append({'key': key, 'src': src, 'file': SIZE_SUFFIX.sub('', _file(src)), 'alt': alt,
                         'has_alt': _truthy(img.get('has_alt', bool(alt))),
                         'attachment_id': (media or {}).get('attachment_id'),
                         'library_alt': (media or {}).get('alt') if media else None,
                         'width': _int((media or {}).get('width')) or _int(img.get('width')),
                         'height': _int((media or {}).get('height')) or _int(img.get('height')),
                         'small': small[0][1] if small else '', 'problems': [], 'brands': brands})
        pages.append({**{k: p.get(k) for k in ('hotel', 'hotel_name', 'group_name', 'lang', 'url', 'path', 'cluster',
                                               'page_type', 'h1', 'post_id', 'keyword_source', 'keyword_note',
                                               'cluster_members', 'brand', 'brand_names')},
                      'keywords': [{k: v for k, v in kw.items() if k in ('keyword', 'type', 'volume', 'position',
                                                                         'priority', 'english', 'from_lang')}
                                   for kw in (p.get('keywords') or [])[:6]],
                      'images': imgs, 'left_out': dict(left_out), 'problems': [], 'kept': '',
                      'media_shared': shared, 'default_lang': default, 'library_note': lib_note,
                      'main_language_only': main_only})
    # same text on different images, per language
    by_text = defaultdict(set)
    for pg in pages:
        for im in pg['images']:
            if im['alt']:
                by_text[(pg['lang'], kr.norm(im['alt']))].add(im['key'])
    for pg in pages:
        for im in pg['images']:
            a = im['alt']
            codes = []
            if not a:
                codes.append(('alt_missing', 'No alt text' if not im['has_alt'] else 'Empty alt text (alt="")'))
            else:
                if filename_like(a, im['src']):
                    codes.append(('alt_filename', f'"{a[:60]}" is a file name'))
                if generic_start(a):
                    codes.append(('alt_generic', f'Starts "{generic_start(a)}": say what is in the photo'))
                if len(by_text[(pg['lang'], kr.norm(a))]) > 1:
                    codes.append(('alt_duplicate', f'"{a[:60]}" is on {len(by_text[(pg["lang"], kr.norm(a))])} '
                                                   'different images'))
                wl = wrong_language(a, pg['lang'], im['brands'])
                if wl:
                    codes.append(('alt_wrong_language', f'Alt text {wl}'))
                if len(a) > ALT_MAX:
                    codes.append(('alt_too_long', f'{len(a)} characters (keep it under {ALT_MAX})'))
                if stuffed(a, im['brands']):
                    codes.append(('alt_stuffing', 'Reads like a keyword list'))
            im.pop('brands', None)
            im['problems'] = [c for c, _ in codes]
            for c, text in codes:
                pg['problems'].append({'code': c, 'field': 'alt', 'image': im['key'], 'text': f'{im["file"]}: {text}'})
    return {'pages': pages, 'missing_translations': []}


# ---------------------------------------------------------------- worklist

def _images(chk):
    """{image key: {...shared facts, langs: {lang: {pages, alts, problems, keywords}}}} for images with problems."""
    out = {}
    for pg in chk['pages']:
        for im in pg['images']:
            e = out.setdefault(im['key'], {'image': im['key'], 'file': im['file'], 'src': im['src'],
                                           'small': im.get('small', ''), 'width': im.get('width'),
                                           'height': im.get('height'), 'attachment_ids': {}, 'library_alt': {},
                                           'langs': {}, 'hotels': set(), 'cluster': pg['cluster'],
                                           'page_type': pg['page_type'], 'first_url': pg['url']})
            e['hotels'].add(pg['hotel_name'])
            lg = e['langs'].setdefault(pg['lang'], {'pages': [], 'alts': Counter(), 'problems': set(),
                                                    'keywords': [], 'hotel': pg['hotel'], 'post_ids': [],
                                                    'keyword_source': pg['keyword_source'], 'cluster': pg['cluster']})
            lg['pages'].append(pg['url'])
            if pg.get('post_id'):
                lg['post_ids'].append(pg['post_id'])
            lg['alts'][im['alt']] += 1
            lg['problems'] |= set(im['problems'])
            e['attachment_ids'][pg['lang']] = im.get('attachment_id')
            e['library_alt'][pg['lang']] = im.get('library_alt')
            for kw in pg['keywords'][:3]:
                if kw['keyword'] not in [k['keyword'] for k in lg['keywords']]:
                    lg['keywords'].append(kw)
    return out


def worklist(chk):
    imgs = _images(chk)
    shared = next((p['media_shared'] for p in chk['pages']), 'unknown')
    default = next((p['default_lang'] for p in chk['pages']), 'en')
    out = []
    for key, e in sorted(imgs.items(), key=lambda kv: (-sum(len(v['pages']) for v in kv[1]['langs'].values()),
                                                       kv[1]['first_url'])):
        if not any(v['problems'] for v in e['langs'].values()):
            continue
        langs = []
        for lang, v in sorted(e['langs'].items(), key=lambda kv: (kv[0] != default, kv[0])):
            langs.append({'lang': lang, 'key': f'{key}|{lang}', 'url': v['pages'][0], 'hotel': v['hotel'],
                          'pages': v['pages'][:6], 'on_pages': len(v['pages']),
                          'alt_now': v['alts'].most_common(1)[0][0], 'library_alt': e['library_alt'].get(lang),
                          'needs': ['alt'] if v['problems'] else [],
                          'problems': [PLAIN[c] for c in sorted(v['problems'])],
                          'keywords': v['keywords'][:5], 'keyword_source': v['keyword_source'],
                          'written_by': 'Chrome (media shared across languages)' if
                          shared != 'per-language' and lang != default else 'apply'})
        out.append({'image': key, 'file': e['file'], 'src': e['src'], 'cluster': e['cluster'],
                    'page_type': e['page_type'], 'hotel': ', '.join(sorted(e['hotels'])),
                    'size': f"{e['width']}x{e['height']}" if e['width'] and e['height'] else '',
                    'look_first': f'onpage_image(domain, "{key}")', 'media': shared, 'languages': langs})
    return out


# ---------------------------------------------------------------- looking at the image

def _thumb_candidates(e):
    src = e['src']
    out = []
    if e.get('small'):
        out.append(e['small'])
    w, h = _int(e.get('width')), _int(e.get('height'))
    if w and h and max(w, h) > 300:
        w2, h2 = (300, round(h * 300 / w)) if w >= h else (round(w * 300 / h), 300)
        out.append(re.sub(r'(\.[a-z0-9]+)$', rf'-{w2}x{h2}\1', SIZE_SUFFIX.sub('', src.split('?')[0]), flags=re.I))
    out.append(src)
    return list(dict.fromkeys(out))


def _download(url, site_host):
    host = languages.host_of(url)
    if not url.startswith(('http://', 'https://')) or not (host == site_host or host.endswith('.' + site_host)):
        raise ValueError(f'{url} is not on {site_host}')
    def on_site(u):
        h = languages.host_of(u)
        return u.startswith(('http://', 'https://')) and (h == site_host or h.endswith('.' + site_host))

    class StayOnSite(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not on_site(newurl):
                raise ValueError(f'{url} redirects off the site ({languages.host_of(newurl)})')
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    req = urllib.request.Request(url, headers={'User-Agent': sites.USER_AGENT})
    with urllib.request.build_opener(StayOnSite).open(req, timeout=30) as r:
        ctype = (r.headers.get_content_type() or '').lower()
        if not ctype.startswith('image/'):
            raise ValueError(f'{url} is {ctype or "not an image"}')
        body = r.read(THUMB_MAX_BYTES + 1)
    if len(body) > THUMB_MAX_BYTES:
        raise ValueError(f'{url} is over {THUMB_MAX_BYTES // 1_000_000} MB')
    return body, ctype


def fetch_image(domain, image, download=None):
    """Download a small copy of an image of the current alt-text check, for Claude to look at (Read the file).
    Recorded in images.json: drafts are accepted only for images that were looked at."""
    from .. import engine
    run = engine.current_run(domain, NAME)
    chk = json.loads((run / 'check.json').read_text(encoding='utf-8'))
    imgs = _images(chk)
    e = imgs.get(image) or next((v for k, v in imgs.items() if str(image).lower() in (v['file'].lower(),
                                                                                     k.rsplit('/', 1)[-1])), None)
    if not e:
        raise LookupError(f'{image} is not an image of the current alt-text check')
    reg = group.load(domain) or {}
    site_host = languages.host_of((reg.get('group') or {}).get('site') or str(domain))
    get = download or _download
    errors = []
    for url in _thumb_candidates(e):
        try:
            body, ctype = get(url, site_host)
            break
        except Exception as ex:  # noqa: BLE001 - try the next size
            errors.append(f'{url}: {str(ex)[:120]}')
    else:
        raise ValueError('could not download the image: ' + '; '.join(errors[:3]))
    ext = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/gif': '.gif',
           'image/avif': '.avif', 'image/svg+xml': '.svg'}.get(ctype, '.img')
    d = run / 'images'
    d.mkdir(parents=True, exist_ok=True)
    f = d / (hashlib.sha1(e['image'].encode()).hexdigest()[:16] + ext)
    f.write_bytes(body)
    idx_f = run / 'images.json'
    idx = json.loads(idx_f.read_text(encoding='utf-8')) if idx_f.exists() else {}
    idx[e['image']] = {'file': str(f), 'from': url, 'bytes': len(body), 'type': ctype,
                       'at': datetime.now().isoformat(timespec='seconds')}
    idx_f.write_text(json.dumps(idx, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'image': e['image'], 'file': str(f), 'bytes': len(body), 'type': ctype,
            'view': 'Read this file to look at the image, then write its alt text for every language.',
            'pages': {lg: v['pages'][:3] for lg, v in e['langs'].items()}}


def _looked(domain):
    from .. import engine
    try:
        f = engine.current_run(domain, NAME) / 'images.json'
    except FileNotFoundError:
        return {}
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}


# ---------------------------------------------------------------- validate

def key(d):
    return f"{d.get('image')}|{d.get('lang')}" if d.get('image') and d.get('lang') else None


def validate(drafts, chk, ctx):
    imgs = _images(chk) if chk['pages'] and 'images' in chk['pages'][0] else {}
    looked = _looked(ctx.domain)
    brands = {}
    for pg in chk['pages']:
        brands.setdefault(pg['lang'], set()).update(pg.get('brand_names') or [])
    texts = defaultdict(list)
    for d in drafts:
        if d.get('alt') and not d.get('decorative') and not d.get('keep'):
            texts[(d.get('lang'), kr.norm(d['alt']))].append(d.get('image'))
    out = {}
    for d in drafts:
        k = key(d)
        errs, warns = [], []
        e = imgs.get(d.get('image'))
        lg = d.get('lang')
        if not k:
            out['?'] = {'errors': ['each draft needs "image" (the key from the worklist) and "lang"'], 'warnings': []}
            continue
        if not e:
            out[k] = {'errors': [f'{d.get("image")} is not an image of this check'], 'warnings': []}
            continue
        if lg not in e['langs']:
            out[k] = {'errors': [f'the image is not on any {kr.lang_name(lg)} page of this check '
                                 f'(it is on {", ".join(sorted(e["langs"]))})'], 'warnings': []}
            continue
        if d.get('keep'):
            if not str(d.get('reason', '')).strip():
                errs.append('reason: why this alt text stays as it is')
            out[k] = {'errors': errs, 'warnings': warns}
            continue
        if e['image'] not in looked:
            errs.append(f'look at the image first: onpage_image(domain, "{e["image"]}"), then Read the file')
        if not str(d.get('why', '')).strip():
            errs.append('why: one plain line for the hotel manager')
        if d.get('decorative'):
            out[k] = {'errors': errs, 'warnings': ['listed as decorative: its alt text is left as it is']}
            continue
        a = re.sub(r'\s+', ' ', str(d.get('alt') or '')).strip()
        if not a:
            errs.append('alt: what the image shows (or "decorative": true)')
            out[k] = {'errors': errs, 'warnings': warns}
            continue
        if len(a) > ALT_MAX:
            errs.append(f'{len(a)} characters: at most {ALT_MAX}')
        if kr.SCRIPTS.get(lg, 'latin') == 'latin' and len(a.split()) < 2 or len(a) < 6:
            errs.append('too short to describe the image: say what is in it')
        if filename_like(a, e['src']):
            errs.append('reads like a file name')
        if generic_start(a):
            errs.append(f'starts "{generic_start(a)}": describe the photo directly')
        wl = wrong_language(a, lg, sorted(brands.get(lg, ())))
        if wl:
            errs.append(f'alt text {wl}')
        if stuffed(a, sorted(brands.get(lg, ()))):
            errs.append('reads like a keyword list: describe the image in a sentence')
        if facts.MARK.search(a):
            errs.append('alt text describes the photo: leave out facts that need [CONFIRM]')
        for c in claims(a, ctx.corpus if hasattr(ctx, 'corpus') else '', ''):
            errs.append(c)
        others = [x for x in texts[(lg, kr.norm(a))] if x != e['image']]
        if others:
            errs.append(f'the same alt text is drafted for {others[0]}: each image needs its own')
        kw = str(d.get('keyword') or '').strip()
        if kw:
            page_kws = {kr.norm(x['keyword']) for x in e['langs'][lg]['keywords']}
            if not has_keyword(a, kw):
                errs.append(f'the keyword "{kw}" is not in the alt text')
            elif kr.norm(kw) not in page_kws:
                errs.append(f'"{kw}" is not a keyword of the pages this image is on (leave "keyword" out, or use '
                            f'one of: {", ".join(x["keyword"] for x in e["langs"][lg]["keywords"][:4]) or "none"})')
        rep = copylint.report_units([{'kind': 'alt', 'text': a, 'where': k}])
        errs += [x.split(': ', 1)[-1] for x in rep['problems'] if 'characters' not in x]
        warns += [x.split(': ', 1)[-1] for x in rep['warnings'] if 'hotel name' not in x and 'same alt' not in x
                  and 'characters' not in x]
        out[k] = {'errors': errs, 'warnings': warns}
    return out


# ---------------------------------------------------------------- items

def to_items(drafts, chk, ctx):
    imgs = _images(chk)
    caps = ctx.caps or {}
    shared = next((p['media_shared'] for p in chk['pages']), 'unknown')
    default = next((p['default_lang'] for p in chk['pages']), 'en')
    can_write = bool(caps.get('connected')) and capabilities.supported(caps, 'write_media_alt')
    no_write = (caps.get('operations') or {}).get('write_media_alt', {}).get('reason') or \
        'the site\'s WordPress MCP cannot set alt text'
    looked = _looked(ctx.domain)
    plugin = (chk.get('capabilities') or {}).get('language_plugin') or 'the language plugin'
    items, done = [], set()
    for d in drafts:
        e = imgs[d['image']]
        lg = d['lang']
        v = e['langs'][lg]
        aid = e['attachment_ids'].get(lg)
        lib_alt = e['library_alt'].get(lg)
        shown = v['alts'].most_common(1)[0][0]
        kwrow = next((x for x in v['keywords'] if kr.norm(x['keyword']) == kr.norm(d.get('keyword', ''))), {})
        base = {'hotel': v['hotel'], 'lang': lg, 'cluster': v['cluster'], 'url': v['pages'][0], 'post_id': None,
                'target_id': aid, 'operation': 'write_media_alt', 'field': 'alt',
                'old': lib_alt if lib_alt is not None else shown, 'keyword': d.get('keyword', ''),
                'volume': kwrow.get('volume') or 0, 'position': kwrow.get('position'), 'why': d.get('why', ''),
                'checks': {'image': e['image'], 'file': e['file'], 'src': e['src'], 'pages': v['pages'][:20],
                           'page_ids': sorted(set(v['post_ids'])), 'shown_alt': shown,
                           'thumb': (looked.get(e['image']) or {}).get('file', ''),
                           'warnings': d.get('_warnings', [])}}
        done.add((e['image'], lg))
        if d.get('keep') or d.get('decorative'):
            items.append({**base, 'new': base['old'] or '', 'kept': True,
                          'why': d.get('reason') or ('decorative: ' + d.get('why', ''))})
            continue
        new = re.sub(r'\s+', ' ', str(d['alt'])).strip()
        if kr.norm(new) == kr.norm(base['old'] or '') and kr.norm(new) == kr.norm(shown):
            continue
        manual = ''
        if not can_write:
            manual = no_write
        elif not aid:
            manual = ('this image is not in the media library (a theme or page-builder file): set its alt text where '
                      'the image is added')
        elif shared != 'per-language' and lg != default:
            manual = (f'media are shared across languages on this site, so one alt text serves every language. Turn '
                      f'on media translation in {plugin} (Polylang: Languages > Settings > Media; WPML: WPML > '
                      f'Settings > Media Translation), then paste this text into the {kr.lang_name(lg)} copy of the '
                      'image' if shared == 'shared' else
                      'the site could not tell whether media are translated, so only the main language is written: '
                      f'paste this text into the {kr.lang_name(lg)} copy of the image once media translation is on')
        elif shown and lib_alt is not None and kr.norm(shown) != kr.norm(lib_alt):
            manual = ('the page builder sets this image\'s alt text on the page itself (the page shows '
                      f'"{shown[:60]}", the media library has "{(lib_alt or "")[:60]}"): change it in the image '
                      'widget on the page')
        items.append({**base, 'new': new, 'manual': bool(manual), 'manual_reason': manual,
                      'checks': {**base['checks'], 'chars': len(new)}})
    return items


# ---------------------------------------------------------------- hooks: read, write, verify, status

def read_live(caps, items):
    ids = [it.get('target_id') for it in items if it.get('target_id')]
    langs = sorted({it.get('lang') for it in items if it.get('lang')}) \
        if caps.get('media_shared_across_languages') == 'per-language' else []
    stored = capabilities.media_alt(caps, ids, langs) if ids else {}
    return {it['item_id']: stored.get(int(it['target_id'])) if it.get('target_id') else None for it in items}


def write_calls(caps, items, value_key):
    by_id = {}
    for it in items:
        by_id[int(it['target_id'])] = it
    out = []
    for tool, args, aids in capabilities.media_write_calls(
            caps, [{'attachment_id': a, 'alt': it[value_key]} for a, it in by_id.items()]):
        out.append((tool, args, {by_id[a]['item_id']: a for a in aids}))
    return out


class _Imgs:
    def __init__(self):
        from html.parser import HTMLParser

        class P(HTMLParser):
            def __init__(s):
                super().__init__()
                s.imgs = []

            def handle_starttag(s, tag, attrs):
                if tag == 'img':
                    s.imgs.append({k.replace('-', '_'): (v or '') for k, v in attrs})
        self.P = P


def public_value(page_html, item):
    """The alt text the public page gives this image; None when the image is not on the page."""
    import html as _html
    if not page_html:
        return None
    p = _Imgs().P()
    p.feed(page_html)
    want = (item.get('checks') or {}).get('image') or ''
    for img in p.imgs:
        if any(image_key(u) == want for u, _ in _srcs(img)):
            return _html.unescape(img.get('alt', '')).strip()
    return None


def purge_ids(items):
    """[] = purge the whole site. An image is shown on many pages, and Elementor keeps each widget's HTML in its
    element cache; only a full purge clears that (with the page cache and Elementor's files), so the new alt text
    shows everywhere."""
    return []


def status_count(pages):
    """Images with open problems (each image once, however many pages show it)."""
    return len({x['image'] for p in pages for x in p['problems']})


# ---------------------------------------------------------------- document

def _lname(code):
    return languages.NAMES.get(code, code)


def _figures(its, chk):
    seen, figs = [], []
    for it in its:
        ch = it.get('checks') or {}
        if ch.get('image') in seen:
            continue
        seen.append(ch.get('image'))
        src = ''
        f = ch.get('thumb')
        try:
            from pathlib import Path
            fp = Path(f) if f else None
            if fp and fp.exists() and fp.stat().st_size <= FIGURE_MAX_BYTES and fp.suffix in ('.jpg', '.png', '.webp',
                                                                                              '.gif'):
                mime = {'.jpg': 'jpeg'}.get(fp.suffix, fp.suffix[1:])
                src = f'data:image/{mime};base64,' + base64.b64encode(fp.read_bytes()).decode()
        except OSError:
            src = ''
        figs.append({'src': src, 'caption': ch.get('file', '')})
    return [{'figures': figs[:12]}] if figs else []


def _change_table(its):
    rows = []
    for it in sorted(its, key=lambda x: ((x.get('checks') or {}).get('file', ''), x['lang'])):
        ch = it.get('checks') or {}
        status = ' (Chrome)' if it['manual'] else ''
        rows.append([ch.get('file', ''), _lname(it['lang']), ch.get('shown_alt') or '(none)', it['new'] + status,
                     it['keyword'] or '', it['why']])
    return ['Image', 'Language', 'Now', 'Proposed', 'Search it describes', 'Why'], rows


def _kept_table(kept):
    return ['Image', 'Language', 'Alt text now', 'Reason'], \
        [[(it.get('checks') or {}).get('file', ''), _lname(it['lang']), it['old'] or '(none)', it['why']]
         for it in kept]


def _manual_table(manual):
    return ('The site\'s connection cannot make these changes. The text is ready to paste into each image\'s '
            '"Alternative text" field in WordPress.', ['Image', 'Language', 'Page', 'Alt text to paste', 'Why by hand'],
            [[(it.get('checks') or {}).get('file', ''), _lname(it['lang']), f"`{languages.path_of(it['url'])}`",
              it['new'], it['manual_reason']] for it in manual])


def _method(chk, c):
    n_img = len({im['key'] for p in chk['pages'] for im in p['images']})
    left = sum(sum(p['left_out'].values()) for p in chk['pages'])
    shared = next((p['media_shared'] for p in chk['pages']), 'unknown')
    out = [f"Checked {n_img} images on {len(chk['pages'])} pages on {kr.day_text(chk['generated_on'])}: the alt text "
           'each page shows (from the crawl) and the alt text stored in the media library.',
           f'Left out {left} decorative images: icons, spacers, tracking pixels and images from other websites.',
           'Each description was written after looking at the image itself, in the language of the page, in '
           f'{ALT_MAX} characters or fewer. A search term is used only where it describes the image.']
    if any(p.get('main_language_only') for p in chk['pages']):
        out.append('Image descriptions are in the main language only, on purpose: the site keeps one image for every '
                   'language (media translation is off by decision), so the other languages were not checked.')
    elif shared == 'shared':
        out.append('This site shares each image across its languages, so the main language is written to the media '
                   'library and the other languages are Chrome tasks, ready to paste once media '
                   'translation is turned on.')
    elif shared == 'unknown':
        out.append('It was not clear whether this site translates its images, so only the main language is written; '
                   'the other languages are Chrome tasks.')
    out += ['Every alt text is checked again on the site just before it is written. One someone changed in the '
            'meantime is left alone.',
            'Changes go live in batches of 10, with the old text saved so any batch can be undone.']
    return out


def _xlsx(path, c, chk, sheet, changes):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    res = c.get('results') or {}

    def status(it):
        r = res.get(it['item_id']) or {}
        return r.get('verified') or r.get('status') or changes.blocked(it) or c['status']
    ch = lambda it: it.get('checks') or {}     # noqa: E731
    sheet(wb, 'Changes', ['Item', 'Hotel', 'Language', 'Image', 'Media id', 'Pages', 'Now', 'Proposed', 'Keyword',
                          'Why', 'Status', 'Characters'],
          [[it['item_id'], it['hotel'], it['lang'], ch(it).get('src', ''), it.get('target_id'),
            len(ch(it).get('pages') or []), ch(it).get('shown_alt', ''), it['new'], it['keyword'], it['why'],
            status(it), ch(it).get('chars')] for it in c['items'] if not it['kept'] and not it['manual']],
          {'Image': 45, 'Now': 40, 'Proposed': 50, 'Why': 45})
    sheet(wb, 'Kept', ['Hotel', 'Language', 'Image', 'Alt text now', 'Reason'],
          [[it['hotel'], it['lang'], ch(it).get('src', ''), it['old'], it['why']] for it in c['items'] if it['kept']])
    sheet(wb, 'Manual tasks', ['Hotel', 'Language', 'Image', 'Media id', 'Pages', 'Alt text to paste', 'Why by hand'],
          [[it['hotel'], it['lang'], ch(it).get('src', ''), it.get('target_id'),
            '\n'.join((ch(it).get('pages') or [])[:5]), it['new'], it['manual_reason']]
           for it in c['items'] if it['manual'] and not it['kept']],
          {'Image': 45, 'Pages': 45, 'Alt text to paste': 50, 'Why by hand': 60})
    sheet(wb, 'Missing translations', ['Hotel', 'Page', 'Type', 'Missing in'],
          [[m['hotel'], m['url'], m['page_type'], ', '.join(m['missing'])]
           for m in chk.get('missing_translations') or []])
    sheet(wb, 'Method', ['Item', 'Detail'], [['Change id', c['id']], ['Created', c['created']]] +
          [['Method', line] for line in _method(chk, c)], {'Detail': 100})
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return str(path)


register(Activity(
    name=NAME, label='Image descriptions (alt text)', operations=('read_media', 'write_media_alt'),
    needs_keywords=True, check=check, worklist=worklist, validate=validate, to_items=to_items, rules=RULES,
    fields=('alt',), plain=PLAIN, key=key, read_live=read_live, write_calls=write_calls, public_value=public_value,
    purge_ids=purge_ids, status_count=status_count, status_label='Images to fix', unit='image',
    doc={'figures': _figures, 'change_table': _change_table, 'kept_table': _kept_table,
         'manual_table': _manual_table, 'method': _method, 'xlsx': _xlsx,
         'changes_why': 'Each block is one page with its images, every language side by side. The pictures are the '
                        'images as they were looked at for this proposal.'}))
