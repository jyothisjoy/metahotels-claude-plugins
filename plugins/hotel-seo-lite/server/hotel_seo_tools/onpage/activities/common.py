"""Shared parts of the activities that work on findings (schema, hreflang, indexing, internal links, headings, rooms,
faq, location, freshness, nap, booking), so each activity module only says what it checks and what a fix is.

A finding is one problem on one page (or for one hotel x language), with an id that stays the same between runs:
  {id, code, detail, hotel, lang, url, cluster, page_type, fix, suggested, manual}
check() pages carry them under "findings"; the worklist lists them per translation cluster, one language entry per
finding (its "key" is the finding id); a draft names the finding:
  {"finding": <id>, ...the activity's fields...}           a fix written by Claude
  {"finding": <id>, "accept": true, "why": "..."}           take the fix the code suggested
  {"finding": <id>, "skip": true, "reason": "..."}          leave it as it is (kept, with the reason)

Kinds of change (item "field"; the capability operation is item "operation"):
  robots, canonical      the SEO plugin's robots meta / canonical URL of a post   (write_seo_meta)
  text                   replace one piece of text in a post or its builder data (write_content, replace-text only)
  redirect               a 301 from target_id (a path) to "new"                   (write_redirect)
  schema                 a JSON-LD snippet printed on one page                    (write_schema)
  translations           which posts are translations of each other (JSON map)    (link_translations)
  status                 the post status (publish / draft)                        (set_status)
  draft                  a new page saved as a draft, never published here        (create_post)
Undo restores robots, canonical, text, translations and status. A redirect, a snippet or a draft that was created
is not removed by undo: delete it in WordPress (the batch file lists them).
Nothing here sends a write: write_calls only builds the calls, onpage/apply.py sends them.
"""
import hashlib
import html as _html
import json
import re
from collections import defaultdict
from datetime import date
from html.parser import HTMLParser

from ... import copylint, group, languages, paths, sites
from ... import keyword_research as kr
from .. import capabilities

KINDS = {'robots': 'write_seo_meta', 'canonical': 'write_seo_meta', 'text': 'write_content',
         'redirect': 'write_redirect', 'schema': 'write_schema', 'translations': 'link_translations',
         'status': 'set_status', 'draft': 'create_post'}
LABEL = {'robots': 'Robots meta', 'canonical': 'Canonical URL', 'text': 'Text', 'redirect': 'Redirect',
         'schema': 'Structured data', 'translations': 'Translation links', 'status': 'Page status',
         'draft': 'New draft page', 'manual': 'By hand'}
NOT_UNDONE = ('redirect', 'schema', 'draft')


def lname(code):
    return languages.NAMES.get(code, code)


def fid(code, *parts):
    return f"{code}:{hashlib.sha1('|'.join(map(str, parts)).encode()).hexdigest()[:10]}"


# ---------------------------------------------------------------- inputs

_CRAWL = {}


def crawl(domain):
    """{url: crawl record} and the link list of the latest crawl."""
    c = group.latest_crawl(domain)
    f = paths.resolve(c) / 'crawl.json' if c else None
    if not f or not f.exists():
        return {}, []
    k = (str(f), f.stat().st_mtime)
    if k not in _CRAWL:
        data = json.loads(f.read_text(encoding='utf-8'))
        _CRAWL.clear()
        _CRAWL[k] = ({u['url']: u for u in data.get('urls') or []}, data.get('links') or [])
    return _CRAWL[k]


def html_cache_dir(domain):
    return paths.resolve(domain) / 'onpage' / '_pages' / date.today().isoformat()


PAGE_MAX_AGE = 2 * 3600          # s: a page read earlier is read again (changes made in wp-admin or Chrome show up)


def page_html(domain, url, fetch=None):
    """The public HTML of a page (what Google sees), read at most every 2 hours, and again after any on-page change
    was applied or undone (onpage/history.jsonl is newer). '' when it can't be read."""
    import time
    from .. import verify
    d = html_cache_dir(domain)
    f = d / (hashlib.sha1(url.encode()).hexdigest()[:16] + '.html')
    if f.exists():
        hist = paths.resolve(domain) / 'onpage' / 'history.jsonl'
        mt = f.stat().st_mtime
        if time.time() - mt < PAGE_MAX_AGE and not (hist.exists() and hist.stat().st_mtime > mt):
            return f.read_text(encoding='utf-8')
    body = (fetch or verify.fetch)(url) or ''
    if body:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding='utf-8')
    return body


class _Owners(HTMLParser):
    """Which Elementor document (page, popup, header, footer, other template) each link and piece of text sits in."""
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []             # [(tag, document id or None, type)]
        self.links, self.texts = [], []

    def _owner(self):
        for _, i, ty in reversed(self.stack):
            if i:
                return i, ty
        return None, ''

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.VOID:
            return
        did = a.get('data-elementor-id') if a.get('data-elementor-type') else None
        self.stack.append((tag, did, a.get('data-elementor-type') or ''))
        if tag == 'a' and a.get('href'):
            self.links.append((a['href'], *self._owner()))

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, -1, -1):
            if self.stack[k][0] == tag:
                del self.stack[k:]
                break

    def handle_data(self, data):
        if data.strip():
            self.texts.append((data, *self._owner()))


def owners(page):
    """{'links': [(href, document id, type)], 'texts': [(text, document id, type)]}: the Elementor document each link
    and text node of a page belongs to (type popup / header / footer / section / wp-page ...)."""
    p = _Owners()
    try:
        p.feed(page or '')
    except Exception:  # noqa: BLE001 - broken HTML: what was read so far
        pass
    return {'links': p.links, 'texts': p.texts}


TEMPLATE_TYPES = {'popup', 'header', 'footer', 'section', 'loop-item', 'container', 'archive', 'single'}


def owner_of(page, needle, kind='links'):
    """(post id, type) of the template (popup, header, footer, saved section) that holds needle on the page, or
    (None, '') when it is the page's own content. A fix must go to that post, not to the page that shows it."""
    import html as _h
    n = _h.unescape(str(needle or ''))
    for val, did, ty in owners(page)[kind]:
        if (n == _h.unescape(val) if kind == 'links' else n[:60] in val) and did and ty in TEMPLATE_TYPES:
            try:
                return int(did), ty
            except ValueError:
                return None, ''
    return None, ''


class _Parse(HTMLParser):
    SKIP = {'script', 'style', 'noscript', 'template', 'svg'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.headings, self.ld, self.links, self.meta = [], [], [], [], {}
        self._skip, self._h, self._ld, self._a = 0, None, None, None
        self.iframes, self.html_lang = [], ''

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'html':
            self.html_lang = a.get('lang') or ''
        if tag == 'script' and (a.get('type') or '').lower() == 'application/ld+json':
            self._ld = []
        if tag in self.SKIP:
            self._skip += 1
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self._h = [int(tag[1]), [], a.get('class') or '']
        if tag == 'a':
            self._a = [a.get('href') or '', []]
        if tag == 'iframe':
            self.iframes.append(a.get('src') or a.get('data-src') or '')
        if tag == 'meta' and a.get('name'):
            self.meta[a['name'].lower()] = a.get('content') or ''
        if tag == 'link' and (a.get('rel') or '').lower() == 'canonical':
            self.meta['canonical'] = a.get('href') or ''

    def handle_endtag(self, tag):
        if tag == 'script' and self._ld is not None:
            self.ld.append(''.join(self._ld))
            self._ld = None
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if self._h and tag == f'h{self._h[0]}':
            self.headings.append((self._h[0], re.sub(r'\s+', ' ', ''.join(self._h[1])).strip(), self._h[2]))
            self._h = None
        if tag == 'a' and self._a is not None:
            self.links.append((self._a[0], re.sub(r'\s+', ' ', ''.join(self._a[1])).strip()))
            self._a = None

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
            return
        if self._skip:
            return
        self.text.append(data)
        if self._h:
            self._h[1].append(data)
        if self._a is not None:
            self._a[1].append(data)


def parse(page):
    """{text, headings [(level, text, class)], json_ld [objects], links [(href, text)], meta {}, iframes, html_lang}."""
    p = _Parse()
    try:
        p.feed(page or '')
    except Exception:  # noqa: BLE001 - broken HTML: what was read so far
        pass
    blocks = []
    for raw in p.ld:
        try:
            blocks.append(json.loads(raw))
        except ValueError:
            blocks.append({'_invalid': raw[:200]})
    return {'text': re.sub(r'\s+', ' ', ' '.join(p.text)).strip(), 'headings': p.headings, 'json_ld': blocks,
            'links': p.links, 'meta': p.meta, 'iframes': p.iframes, 'html_lang': p.html_lang}


def nodes(blocks):
    """Every JSON-LD node (graphs flattened, nested objects included) as (type set, node)."""
    out = []

    def walk(n):
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            if '@graph' in n:
                walk(n['@graph'])
            t = n.get('@type')
            if t:
                out.append(({str(x) for x in (t if isinstance(t, list) else [t])}, n))
            for k, v in n.items():
                if k != '@graph' and isinstance(v, (dict, list)):
                    walk(v)
    walk(blocks)
    return out


def profile(domain, slug):
    """The hotel's Business Profile listing as last read by gbp optimize (title, phoneNumbers, storefrontAddress,
    latlng, websiteUri), or {}."""
    reg = group.load(domain) or {}
    hdir = paths.resolve(domain) if slug == 'group' else group.hotel_dir(domain, slug, reg)
    for f in sorted((hdir / 'gbp' / 'optimize').glob('*/check.json'), reverse=True):
        try:
            data = json.loads(f.read_text(encoding='utf-8')).get('data') or {}
        except ValueError:
            continue
        if data.get('listing'):
            return data['listing']
    return {}


def digits(phone):
    """A phone number as digits, country code kept when written (+20 / 0020), else as written."""
    d = re.sub(r'\D', '', str(phone or ''))
    return d[2:] if d.startswith('00') else d


CALLING = {'EG': '20', 'AE': '971', 'SA': '966', 'QA': '974', 'OM': '968', 'BH': '973', 'KW': '965', 'JO': '962',
           'MA': '212', 'TN': '216', 'TR': '90', 'GB': '44', 'DE': '49', 'FR': '33', 'IT': '39', 'ES': '34',
           'RU': '7', 'KZ': '7', 'PL': '48', 'GR': '30', 'CY': '357', 'MV': '960', 'TH': '66', 'US': '1'}


def same_phone(a, b, country_code=''):
    """The same number however it is written: +20 100 250 6200, 0020 100..., 010 02506200 (the national form with
    its trunk 0). Compared on the shorter number's significant digits, at least 8 of them."""
    da, db = digits(a).lstrip('0'), digits(b).lstrip('0')
    if not da or not db:
        return False
    short, long_ = sorted((da, db), key=len)
    return len(short) >= 8 and long_.endswith(short)


def intl_phone(phone, region=''):
    """+<country code> form of a phone written nationally ("010 02506200", EG -> "+20 10 02506200")."""
    p = str(phone or '').strip()
    if not p or p.startswith('+'):
        return p
    d = digits(p)
    if str(phone).strip().startswith('00'):
        return '+' + d
    cc = CALLING.get(str(region).upper())
    if not cc:
        return p
    return f'+{cc} ' + re.sub(r'^0', '', p).strip()


def share_types(ctx_pages, default='en'):
    """Translations take the page type of their main-language page: /ru/nomera/deluks/ is a room page because
    /rooms/deluxe/ is, whatever its own slug suggests. Without a main-language page, a page typed "other" takes the
    type another language gives the cluster. Changes ctx_pages in place."""
    main, other = {}, {}
    for p in ctx_pages:
        t = p.get('page_type', 'other')
        if t == 'other':
            continue
        (main if p['lang'] == default else other).setdefault(p.get('cluster'), t)
    for p in ctx_pages:
        cl = p.get('cluster')
        if main.get(cl):
            p['page_type'] = main[cl]
        elif p.get('page_type', 'other') == 'other' and other.get(cl):
            p['page_type'] = other[cl]
    return ctx_pages


# ---------------------------------------------------------------- findings -> engine pages

def finding(code, page, detail, fix='manual', suggested=None, manual='', extra=None, key_parts=()):
    return {'id': fid(code, page['url'], *key_parts), 'code': code, 'detail': detail, 'hotel': page['hotel'],
            'lang': page['lang'], 'url': page['url'], 'cluster': page.get('cluster') or page['url'],
            'page_type': page.get('page_type', 'other'), 'post_id': page.get('post_id'), 'fix': fix,
            'suggested': suggested, 'manual': manual, **(extra or {})}


def to_pages(ctx_pages, findings, plain):
    """Engine pages: one per page in scope, with its findings and problems [{code, detail}]."""
    by_url = defaultdict(list)
    for f in findings:
        by_url[f['url']].append(f)
    out, seen = [], set()
    for p in ctx_pages:
        fs = by_url.get(p['url'], [])
        seen.add(p['url'])
        out.append(_page(p, fs, plain))
    for url, fs in by_url.items():            # findings on pages outside ctx.pages (non-indexable, 404...)
        if url not in seen:
            f = fs[0]
            out.append(_page({'hotel': f['hotel'], 'hotel_name': f.get('hotel_name', f['hotel']), 'lang': f['lang'],
                              'url': url, 'cluster': f['cluster'], 'page_type': f['page_type'],
                              'keyword_source': 'keyword-map', 'cluster_members': [], 'post_id': f.get('post_id')},
                             fs, plain))
    return out


def _page(p, fs, plain):
    for f in fs:
        f['problem'] = plain.get(f['code'], f['code'])
    return {'hotel': p['hotel'], 'hotel_name': p.get('hotel_name', p['hotel']), 'lang': p['lang'], 'url': p['url'],
            'path': languages.path_of(p['url']), 'cluster': p.get('cluster') or p['url'],
            'page_type': p.get('page_type', 'other'), 'keyword_source': p.get('keyword_source', 'keyword-map'),
            'cluster_members': p.get('cluster_members') or [], 'post_id': p.get('post_id'),
            'keywords': (p.get('keywords') or [])[:8], 'brand_names': p.get('brand_names') or [],
            'problems': [{'code': f['code'], 'detail': f['detail'], 'plain': plain.get(f['code'], f['code'])}
                         for f in fs],
            'findings': fs, 'kept': False}


def all_findings(chk):
    return {f['id']: f for p in chk['pages'] for f in p.get('findings') or []}


def worklist(chk, plain, context_of=None):
    """One entry per translation cluster; one language entry per finding."""
    by_cl = defaultdict(list)
    pages = {p['url']: p for p in chk['pages']}
    for p in chk['pages']:
        for f in p.get('findings') or []:
            by_cl[f['cluster']].append(f)
    out = []
    for cl, fs in sorted(by_cl.items(), key=lambda kv: (kv[1][0]['hotel'], languages.path_of(kv[1][0]['url']))):
        langs = []
        for f in sorted(fs, key=lambda x: (x['lang'], x['code'])):
            p = pages.get(f['url'], {})
            e = {'key': f['id'], 'finding': f['id'], 'url': f['url'], 'lang': f['lang'], 'hotel': f['hotel'],
                 'code': f['code'], 'problem': plain.get(f['code'], f['code']), 'detail': f['detail'],
                 'fix': f['fix'], 'suggested': f.get('suggested'), 'manual': f.get('manual') or '',
                 'needs': True, 'keywords': p.get('keywords', [])[:5]}
            if context_of:
                e.update(context_of(f, p) or {})
            langs.append(e)
        out.append({'cluster': cl, 'hotel': fs[0]['hotel'], 'page_type': fs[0]['page_type'], 'languages': langs})
    return out


def key(d):
    return d.get('finding')


def lint(text, where='text'):
    """copylint problems and em dashes in text Claude wrote."""
    if not str(text or '').strip():
        return []
    rep = copylint.report_units([{'kind': 'copy', 'text': str(text), 'where': where}])
    out = list(rep['problems'])
    if '—' in str(text):
        out.append(f'{where}: em dash')
    return out


def script_ok(text, lang, brands=()):
    """'' or why the text is not in the language's script."""
    from .titles import wrong_language
    return wrong_language(re.sub(r'<[^>]+>', ' ', str(text)), lang, list(brands))


def validate(drafts, chk, ctx, check_one):
    """{finding id: {errors, warnings}}. check_one(d, f, ctx) -> (errors, warnings) for written fixes."""
    fs = all_findings(chk)
    out = {}
    for d in drafts:
        k = key(d)
        if not k:
            continue
        f = fs.get(k)
        if not f:
            out[k] = {'errors': [], 'warnings': [f'no finding {k} in the latest check: the draft is ignored']}
            continue
        errs, warns = [], []
        if d.get('skip'):
            if not str(d.get('reason') or '').strip():
                errs.append('a skipped finding needs a reason')
        elif d.get('accept'):
            if f.get('suggested') in (None, '', {}) and f['fix'] != 'manual':
                errs.append('nothing was suggested for this finding: write the fix')
        else:
            e, w = check_one(d, f, ctx)
            errs += e
            warns += w
        # a skip reason is a working note, never published: it may name a page ("Best Rate Guarantee") freely
        errs += lint(d.get('why'), 'why')
        out[k] = {'errors': errs, 'warnings': warns}
    return out


def supported_kind(caps, kind):
    """'' or why the site can't make this kind of change."""
    if kind == 'manual':
        return 'a setting the site\'s connection cannot change'
    if not caps or not caps.get('connected'):
        return 'the site\'s WordPress MCP is not connected'
    op = KINDS[kind]
    entry = (caps.get('operations') or {}).get(op) or {}
    if entry.get('status') != 'supported':
        return entry.get('reason') or f'no {op.replace("_", " ")} tool on this site'
    if kind == 'text' and entry.get('short') != 'replace-text':
        return 'this site has no replace-text tool, so one phrase cannot be changed without rewriting the page'
    if kind in ('robots', 'canonical') and f'write_{kind}' not in (entry.get('fields') or {}):
        return f'{entry.get("short")} has no {kind} field'
    return ''


def item(f, kind, old, new, why, caps, *, target_id=None, keyword='', checks=None, confirm=False, manual=''):
    """A change-file item for a finding; manual when the site can't make the change."""
    reason = manual or supported_kind(caps, kind) or ('' if kind != 'manual' else f.get('manual') or '')
    if kind in ('robots', 'canonical', 'text', 'status', 'translations') and not f.get('post_id') and \
            not (checks or {}).get('post_id') and kind != 'translations' and not reason:
        reason = 'the page was not found through the site\'s connection'
    return {'hotel': f['hotel'], 'lang': f['lang'], 'cluster': f['cluster'], 'url': f['url'],
            'post_id': (checks or {}).get('post_id') or f.get('post_id'), 'target_id': target_id,
            'operation': KINDS.get(kind, 'manual'), 'field': kind if kind != 'manual' else 'manual',
            'old': old if old is not None else '', 'new': new, 'keyword': keyword, 'volume': 0, 'position': None,
            'why': why, 'confirm': confirm, 'manual': bool(reason), 'manual_reason': reason,
            'kept': False, 'checks': {'finding': f['id'], 'code': f['code'], 'problem': f.get('problem', f['code']),
                                       **(checks or {})}}


def kept_item(f, d):
    return {'hotel': f['hotel'], 'lang': f['lang'], 'cluster': f['cluster'], 'url': f['url'], 'post_id': f.get('post_id'),
            'operation': 'manual', 'field': 'manual', 'old': '', 'new': '', 'why': d.get('reason', ''), 'kept': True,
            'checks': {'finding': f['id'], 'code': f['code'], 'problem': f.get('problem', f['code'])}}


def to_items(drafts, chk, ctx, build):
    """build(d, f, ctx) -> [items] for a written or accepted draft."""
    fs = all_findings(chk)
    items = []
    for d in drafts:
        f = fs.get(key(d))
        if not f:
            continue
        if d.get('skip'):
            items.append(kept_item(f, d))
            continue
        items += build(d, f, ctx)
    return items


# ---------------------------------------------------------------- hooks: read, write, verify

def _rows(res):
    return capabilities._rows((res or {}).get('structured'))


def _seo_rows(caps, post_ids):
    out = {}
    ids = sorted({int(x) for x in post_ids if x})
    for i in range(0, len(ids), 100):
        res = capabilities.read_call(caps, 'read_seo_meta', {'post_ids': ids[i:i + 100]})
        for r in _rows(res):
            pid = r.get('post_id') or r.get('id')
            if pid is not None:
                out[int(pid)] = r
    return out


def robots_text(v):
    if isinstance(v, (list, tuple)):
        return ', '.join(str(x) for x in v)
    return str(v or '')


def _seo_value(row, field):
    seo = row.get('seo') if isinstance(row.get('seo'), dict) else row
    if field == 'robots':
        return robots_text(seo.get('robots'))
    return str(seo.get('canonical_url') or seo.get('canonical') or '')


def _find(caps, text, post_id, mode=''):
    args = {'find': text, **({'post_ids': [int(post_id)]} if post_id else {}), **({'match_mode': mode} if mode else {})}
    res = capabilities.read_call(caps, 'find_text', args)
    st = (res or {}).get('structured') or {}
    if isinstance(st, dict) and isinstance(st.get('total'), int):
        return st['total'] > 0
    return bool(_rows(res)) and not (isinstance(st, dict) and st.get('matches') == [])


def _redirect_target(caps, source):
    """The target of the plain rule whose source is exactly this path ('' when there is none). redirects-list
    filters by "source contains", so the rows are compared here."""
    res = capabilities.read_call(caps, 'list_redirects', {'source': source})
    st = (res or {}).get('structured')
    rows = st['redirects'] if isinstance(st, dict) and isinstance(st.get('redirects'), list) else _rows(res)
    for r in rows:
        if str(r.get('source', '')).rstrip('/') == source.rstrip('/'):
            return str(r.get('target') or '')
    return ''


def _translations(caps, post_id):
    res = capabilities.read_call(caps, 'list_translations', {'post_id': int(post_id)})
    st = (res or {}).get('structured') or {}
    tr = st.get('translations') if isinstance(st, dict) else None
    if isinstance(tr, dict):
        return json.dumps({k: int((v.get('post_id') or v.get('id')) if isinstance(v, dict) else v) for k, v in tr.items()
                           if v and (not isinstance(v, dict) or v.get('post_id') or v.get('id'))},
                          sort_keys=True)
    if isinstance(tr, list):
        return json.dumps({r['language']: int(r['post_id']) for r in tr if r.get('post_id')}, sort_keys=True)
    return '{}'


def _status(caps, post_id):
    res = capabilities.read_call(caps, 'read_page', {'post_id': int(post_id), 'include_content': False})
    st = (res or {}).get('structured') or {}
    post = st.get('post', st) if isinstance(st, dict) else {}
    return str(post.get('status') or '')


def _draft_exists(caps, it):
    ch = it.get('checks') or {}
    op = (caps.get('operations') or {}).get('list_pages') or {}
    params = set(op.get('params') or [])
    args = {k: v for k, v in (('search', ch.get('title')), ('status', 'draft'), ('post_status', 'draft'),
                              ('post_type', ch.get('post_type', 'page')), ('language', it.get('lang')),
                              ('per_page', 20)) if v and (not params or k in params)}
    res = capabilities.read_call(caps, 'list_pages', args)
    return any(str(r.get('title') or '').strip() == str(ch.get('title') or '').strip() for r in _rows(res))


def read_live(caps, items):
    """{item_id: what the site has now, comparable with the item's old / new; None when not found}."""
    out = {}
    seo_ids = [it['post_id'] for it in items if it.get('field') in ('robots', 'canonical') and it.get('post_id')]
    seo = _seo_rows(caps, seo_ids) if seo_ids else {}
    for it in items:
        k, iid = it.get('field'), it['item_id']
        try:
            if k in ('robots', 'canonical'):
                row = seo.get(int(it['post_id'])) if it.get('post_id') else None
                out[iid] = _seo_value(row, k) if row is not None else None
            elif k == 'text':
                mode = 'phone' if (it.get('target_id') or '') == 'phone' else ''
                # the new text first: a new link still contains the old phrase. A phone: the old one first, as the
                # right number is often on the page already (in the footer)
                order = ('old', 'new') if mode == 'phone' else ('new', 'old')
                out[iid] = next((it[x] for x in order if _find(caps, it[x], it.get('post_id'), mode)),
                                '(text not found)')
            elif k == 'redirect':
                out[iid] = _redirect_target(caps, it['target_id'])
            elif k == 'schema':
                out[iid] = schema_on_page(it.get('url', ''), it['new'])
            elif k == 'translations':
                out[iid] = _translations(caps, it['post_id'])
            elif k == 'status':
                out[iid] = _status(caps, it['post_id'])
            elif k == 'draft':
                out[iid] = it['new'] if _draft_exists(caps, it) else ''
            else:
                out[iid] = None
        except LookupError:
            out[iid] = None
    return out


def schema_on_page(url, code):
    """code when the public page already prints an equal JSON-LD block, else ''."""
    from .. import verify
    want = ld_of(code)
    if not url or want is None:
        return ''
    got = parse(verify.fetch(url))['json_ld']
    return code if any(_same_ld(want, g) for g in got) else ''


def ld_of(code):
    m = re.search(r'<script[^>]*>(.*?)</script>', str(code or ''), re.S)
    try:
        return json.loads(m.group(1) if m else code)
    except (ValueError, TypeError):
        return None


def _same_ld(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def _op(caps, kind):
    return caps['operations'][KINDS[kind]]


def _filtered(caps, kind, args):
    params = set(_op(caps, kind).get('params') or [])
    return {k: v for k, v in args.items() if not params or k in params}


def write_calls(caps, items, value_key):
    """[(tool, args, {item_id: id the site reports by})]. Created redirects, snippets and drafts are not undone."""
    out = []
    seo = [it for it in items if it.get('field') in ('robots', 'canonical')]
    if seo:
        op = _op(caps, 'robots')
        fields = op.get('fields') or {}
        posts = {}
        for it in seo:
            v = it[value_key]
            e = posts.setdefault(int(it['post_id']), {fields.get('post_id', 'post_id'): int(it['post_id'])})
            if it['field'] == 'robots':
                e[fields.get('write_robots', 'robots')] = [x.strip() for x in str(v).split(',') if x.strip()] or None
            else:
                e[fields.get('write_canonical', 'canonical_url')] = v or None
        entries = list(posts.values())
        tool, args = capabilities._wrap(op, {op['batch_key']: entries} if op.get('style') == 'batch' else entries[0])
        if op.get('style') == 'batch' or len(entries) == 1:
            out.append((tool, args, {it['item_id']: int(it['post_id']) for it in seo}))
        else:
            for e in entries:
                pid = e[fields.get('post_id', 'post_id')]
                out.append((*capabilities._wrap(op, e), {it['item_id']: pid for it in seo if int(it['post_id']) == pid}))
    for it in items:
        k, v = it.get('field'), it[value_key]
        if k in ('robots', 'canonical'):
            continue
        if k in NOT_UNDONE and not v:
            continue                                   # undo of a created redirect / snippet / draft: by hand
        ch = it.get('checks') or {}
        if k == 'text':
            a = {'find': it['old'], 'replace': v, 'post_ids': [int(it['post_id'])], 'purge_cache': False}
            if (it.get('target_id') or '') == 'phone':
                a['match_mode'] = 'phone'
            args = _filtered(caps, k, a)
        elif k == 'redirect':
            args = {'redirects': [{'source': it['target_id'], 'target': v, 'code': 301}],
                    'on_existing': 'update' if it.get('old') else 'error'}
        elif k == 'schema':
            args = _filtered(caps, k, {'title': ch.get('title') or f"JSON-LD {languages.path_of(it['url'])}",
                                       'code': v, 'conditions': [languages.path_of(it['url'])],
                                       'location': 'elementor_head', 'status': 'publish'})
        elif k == 'translations':
            args = {'translations': json.loads(v)}
        elif k == 'status':
            args = {'post_id': int(it['post_id']), 'status': v}
        elif k == 'draft':
            args = _filtered(caps, k, {'post_type': ch.get('post_type', 'page'), 'title': ch.get('title', ''),
                                       'content': v, 'status': 'draft', 'language': it.get('lang'),
                                       **({'translation_of': int(ch['translation_of'])}
                                          if ch.get('translation_of') else {})})
        else:
            continue
        out.append((*capabilities._wrap(_op(caps, k), args), {it['item_id']: it.get('post_id') or it['item_id']}))
    return out


def public_value(page, it):
    """What the public page shows for the item (verify); None when the thing is not on the page."""
    if not page:
        return None
    k = it.get('field')
    pp = parse(page)
    if k == 'robots':
        return pp['meta'].get('robots', '')
    if k == 'canonical':
        return pp['meta'].get('canonical', '')
    if k == 'text':
        plain = lambda s: re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', _html.unescape(str(s)))).strip().casefold()  # noqa: E731
        t = plain(pp['text'] + ' ' + ' '.join(h for h, _ in pp['links']))
        if (it.get('target_id') or '') == 'phone':
            return it['new'] if digits(it['new']) in re.sub(r'\D', '', page) else ''
        return it['new'] if plain(it['new']) in t else it['old'] if plain(it['old']) in t else ''
    if k == 'redirect':
        canon = pp['meta'].get('canonical', '')
        return it['new'] if canon and languages.path_of(canon) == languages.path_of(it['new']) else canon
    if k == 'schema':
        want = ld_of(it['new'])
        return it['new'] if any(_same_ld(want, g) for g in pp['json_ld']) else None
    if k in ('draft', 'translations', 'status'):
        return it['new']                              # drafts are not public; links / status are read from the site
    return None


def purge_ids(items):
    return sorted({int(it['post_id']) for it in items if it.get('post_id')})


def status_count(pages):
    return sum(len(p.get('findings') or []) for p in pages)


# ---------------------------------------------------------------- documents

def _short(v, n=160):
    v = str(v or '')
    return v if len(v) <= n else v[:n - 1] + '…'


def change_table(its):
    rows = []
    for it in sorted(its, key=lambda x: (x['lang'], x['field'])):
        status = ' (Chrome)' if it['manual'] else ' [CONFIRM]' if it['confirm'] and '[CONFIRM' not in str(it['new']) \
            else ''
        new = it['new']
        if it['field'] == 'schema':
            t = ld_of(new)
            new = f"JSON-LD: {t.get('@type')}" if isinstance(t, dict) else new
        rows.append([lname(it['lang']), LABEL.get(it['field'], it['field']), _short(it['old']) or '(none)',
                     _short(new) + status, it['why']])
    return ['Language', 'Change', 'Now', 'Proposed', 'Why'], rows


def kept_table(kept):
    return ['Page', 'Language', 'Problem', 'Reason'], \
        [[f"`{languages.path_of(it['url'])}`", lname(it['lang']), (it.get('checks') or {}).get('problem', ''),
          it['why']] for it in kept]


def manual_table(manual):
    return ('The site\'s connection cannot make these changes, so Claude makes them in Chrome by hand. Each row says '
            'what to change and where.', ['Page', 'Language', 'What to do', 'Why by hand'],
            [[f"`{languages.path_of(it['url'])}`", lname(it['lang']), _todo(it), it['manual_reason']]
             for it in manual])


def _todo(it):
    """What Claude does in Chrome, in a table cell; long code goes to the spreadsheet whole, never cut."""
    if it['field'] == 'schema':
        t = ld_of(it['new'])
        return (f"Add the {t.get('@type') if isinstance(t, dict) else 'JSON-LD'} block to this page's head. The full "
                'code is in the spreadsheet (Manual tasks), ready to paste.')
    if it['field'] == 'draft':
        return 'Create this page as a draft. The full text is in the spreadsheet (Manual tasks), ready to paste.'
    return _short(it['new'], 400)


def xlsx(path, c, chk, sheet, changes):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    res = c.get('results') or {}

    def status(it):
        r = res.get(it['item_id']) or {}
        return r.get('verified') or r.get('status') or changes.blocked(it) or c['status']
    sheet(wb, 'Changes', ['Item', 'Hotel', 'Language', 'Page', 'Change', 'Now', 'Proposed', 'Why', 'Status'],
          [[it['item_id'], it['hotel'], it['lang'], it['url'], LABEL.get(it['field'], it['field']), it['old'],
            it['new'], it['why'], status(it)] for it in c['items'] if not it['kept'] and not it['manual']],
          {'Page': 45, 'Now': 50, 'Proposed': 60, 'Why': 50})
    sheet(wb, 'Kept', ['Hotel', 'Language', 'Page', 'Problem', 'Reason'],
          [[it['hotel'], it['lang'], it['url'], (it.get('checks') or {}).get('code', ''), it['why']]
           for it in c['items'] if it['kept']])
    sheet(wb, 'Manual tasks', ['Hotel', 'Language', 'Page', 'What to do', 'Why by hand'],
          [[it['hotel'], it['lang'], it['url'], it['new'], it['manual_reason']]
           for it in c['items'] if it['manual'] and not it['kept']], {'Page': 45, 'What to do': 70, 'Why by hand': 50})
    sheet(wb, 'Findings', ['Hotel', 'Language', 'Page', 'Problem', 'Detail'],
          [[f['hotel'], f['lang'], f['url'], f['code'], f['detail']] for p in chk['pages']
           for f in p.get('findings') or []], {'Page': 45, 'Detail': 80})
    sheet(wb, 'Missing translations', ['Hotel', 'Page', 'Type', 'Missing in'],
          [[m['hotel'], m['url'], m['page_type'], ', '.join(m['missing'])]
           for m in chk.get('missing_translations') or []])
    sheet(wb, 'Method', ['Item', 'Detail'], [['Change id', c['id']], ['Created', c['created']]] +
          [['Method', line] for line in (c.get('method') or [])], {'Detail': 100})
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return str(path)


DOC = {'change_table': change_table, 'kept_table': kept_table, 'manual_table': manual_table, 'xlsx': xlsx}


def hooks():
    return dict(key=key, read_live=read_live, write_calls=write_calls, public_value=public_value, purge_ids=purge_ids,
                status_count=status_count)


def lang_of(reg):
    return (reg.get('languages') or {}).get('default', 'en')


def hotels(reg):
    return {h['slug']: h for h in reg.get('hotels') or []}


def kw_norm(s):
    return kr.norm(s)


def site_host(domain):
    return languages.host_of('https://' + capabilities.site_of(domain))


def is_read_only(tool):
    return sites.is_read_tool(tool, {})
