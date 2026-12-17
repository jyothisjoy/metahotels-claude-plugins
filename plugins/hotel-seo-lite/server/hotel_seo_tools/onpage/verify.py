"""Verify applied changes: re-read the value through the site's MCP and fetch the public page (plain HTTP GET), which is
what Google sees. The SEO plugin's value can be overridden by the theme, another plugin or a stale cache.

Per item: live (the site stores the new value and the public page shows it), not-live (the site does not store the
new value), overridden (stored, but the public page shows something else).
"""
import html
import json
import re
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

from .. import paths, sites
from . import activities, capabilities, changes


class _Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.description, self._in_title = '', None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title' and not self.title:
            self._in_title = True
        elif tag == 'meta' and (a.get('name') or '').lower() == 'description' and self.description is None:
            self.description = a.get('content') or ''

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def head_values(page_html):
    p = _Head()
    p.feed(page_html or '')
    return {'title': html.unescape(p.title).strip(), 'description': html.unescape(p.description or '').strip()}


def fetch(url):
    """The public HTML of a page ('' when it can't be fetched)."""
    req = urllib.request.Request(url, headers={'User-Agent': sites.USER_AGENT, 'Cache-Control': 'no-cache'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read(3_000_000).decode(r.headers.get_content_charset() or 'utf-8', 'replace')
    except Exception:  # noqa: BLE001
        return ''


def _norm(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip().casefold()


def _shows(public, new, sep=''):
    """Does the public value show the new one? Plugin variables (%sep%, %sitename%) are compared loosely."""
    if '%' in str(new):
        parts = [p for p in re.split(r'%[a-z_]+%', str(new)) if p.strip(' |-–')]
        return all(_norm(p.strip(' |-–')) in _norm(public) for p in parts)
    return _norm(public) == _norm(new)


def verify(domain, activity, ref, progress=None):
    """ref: a change id or a batch id. progress(text) is told how far the page reads are."""
    batch_only = None
    m = re.fullmatch(r'(.+-\d{8}-[0-9a-f]{4})-b\d{2}', str(ref))
    change_id = m.group(1) if m else str(ref)
    if m:
        batch_only = str(ref)
    c, f = changes.load(domain, change_id)
    if c['activity'] != activity:
        raise ValueError(f'{change_id} is a {c["activity"]} change, not {activity}')
    results = c.get('results') or {}
    items = [it for it in c['items'] if (results.get(it['item_id']) or {}).get('status') == 'written'
             and (not batch_only or results[it['item_id']].get('batch') == batch_only)]
    if not items:
        return {'checked': 0, 'reason': 'no written items to verify (apply first)'}
    act = activities.get(c['activity'])
    caps = capabilities.detect(domain)
    if progress:
        progress(f'reading the stored values of {len(items)} items')
    stored = act.read_live(caps, items)
    pages = {}
    urls = list(dict.fromkeys(it['url'] for it in items))
    for n, url in enumerate(urls, 1):
        pages[url] = fetch(url)
        if progress and (n % 5 == 0 or n == len(urls)):
            progress(f'checked {n} of {len(urls)} pages')
    sep = (caps.get('title_templates') or {}).get('separator', '')
    out, counts = [], {'live': 0, 'not-live': 0, 'overridden': 0}
    for it in items:
        st = stored.get(it['item_id'])
        pub = act.public_value(pages[it['url']], it)
        if st is None or _norm(st) != _norm(it['new']):
            state, note = 'not-live', 'the site does not store the new value' + (f' (it has "{st}")' if st else '')
        elif not pages[it['url']]:
            state, note = 'not-live', 'the public page could not be read'
        elif pub is None:
            state, note = 'overridden', 'stored, but the public page no longer shows this ' + act.unit
            pub = ''
        elif _shows(pub, it['new'], sep):
            state, note = 'live', ''
        else:
            state, note = 'overridden', f'stored, but the public page shows "{pub[:120]}" (theme, another plugin or cache)'
        counts[state] += 1
        out.append({'item_id': it['item_id'], 'url': it['url'], 'lang': it['lang'], 'field': it['field'],
                    'state': state, 'note': note, 'public': pub})
        results[it['item_id']]['verified'] = state
    c['results'] = results
    c['verified_at'] = datetime.now().isoformat(timespec='seconds')
    if all(o['state'] == 'live' for o in out) and c['status'] == 'applied':
        c['status'] = 'verified'
    changes.save(c, f)
    vf = f.parent / f'verify-{ref}-{datetime.now().strftime("%Y%m%d-%H%M")}.json'
    vf.write_text(json.dumps({'ref': ref, 'at': c['verified_at'], 'counts': counts, 'items': out}, indent=1,
                             ensure_ascii=False), encoding='utf-8')
    return {'checked': len(out), 'counts': counts, 'file': str(vf),
            'problems': [o for o in out if o['state'] != 'live'][:30],
            'tell_user': ('If items show as overridden, purge the cache and verify again; if they stay overridden, '
                          + ('Elementor may still serve its cached widget HTML: clear it in wp-admin (Elementor > '
                             'Tools > Clear Files & Data, through Claude in Chrome), or the page builder sets its own '
                             'alt text on the widget.' if c['activity'] == 'alt-text' else
                             'the theme or another plugin writes its own title.')) if counts['overridden'] else ''}
