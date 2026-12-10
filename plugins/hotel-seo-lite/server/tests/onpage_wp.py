"""A fuller fake WordPress MCP for the finding-based on-page activities (schema, hreflang, indexing...): the titles
fake (FakeWP) plus Elementor Custom Code snippets, find-text / replace-text, redirects, translations, post status
and draft posts, with the public page built from all of it. No network.
"""
import json
import re

import pytest

from hotel_seo_tools import sites
from hotel_seo_tools.onpage import verify
from hotel_seo_tools.onpage.activities import common

from test_onpage_titles import ADAPTER_TOOLS, PAGES, U, FakeWP, _tool

EXTRA_TOOLS = [
    _tool('mcp-adapter-elementor-get-custom-code', 'Read one Elementor Custom Code snippet', {'post_id': {}}, True),
    _tool('mcp-adapter-elementor-set-custom-code', 'Create an Elementor Custom Code snippet, or change one',
          {'post_id': {}, 'title': {}, 'code': {}, 'conditions': {}, 'location': {}, 'status': {}}, False),
    _tool('mcp-adapter-find-text', 'Find where a piece of text is stored on the site', {'find': {}, 'post_ids': {},
                                                                                       'match_mode': {}}, True),
    _tool('mcp-adapter-replace-text', 'Find and replace text site-wide in one call',
          {'find': {}, 'replace': {}, 'post_ids': {}, 'match_mode': {}, 'purge_cache': {}}, False),
    _tool('mcp-adapter-create-post', 'Create a post of any registered post type',
          {'post_type': {}, 'title': {}, 'content': {}, 'status': {}, 'language': {}, 'translation_of': {}}, False),
]


SEO_UPDATE = _tool('mcp-adapter-seo-update-posts', 'Write SEO fields in the active SEO plugin on up to 100 posts per call',
                   {'posts': {'type': 'array', 'items': {'type': 'object', 'properties': {
                       'post_id': {}, 'title': {}, 'description': {}, 'robots': {}, 'canonical_url': {}}}},
                    'dry_run': {}}, False)


NOT_FOUND_LOG = _tool('mcp-adapter-redirects-404-log', 'Read the 404 log: the URLs that answered "page not found"',
                      {'source': {}, 'days': {}, 'min_hits': {}, 'unredirected_only': {}, 'per_page': {}, 'page': {}},
                      True)


class SiteWP(FakeWP):
    def __init__(self, posts):
        super().__init__('adapter', posts)
        self.snippets, self.redirects, self.drafts = [], [], []
        self.links = {}                         # post_id -> {lang: post_id}
        self.not_found = None                   # rows of redirects-404-log (Meta MCP 1.8.2); None: no such tool
        for p in posts.values():
            p.setdefault('body', '')
            p.setdefault('status', 'publish')
            p.setdefault('robots', ['index', 'follow'])
            p.setdefault('canonical', '')
            p.setdefault('ld', [])

    def tools(self, site):
        log = [NOT_FOUND_LOG] if self.not_found is not None else []
        return [SEO_UPDATE if t['short'] == 'seo-update-posts' else t for t in ADAPTER_TOOLS] + EXTRA_TOOLS + log

    def _post(self, url):
        return next((k, v) for k, v in self.posts.items() if v['url'] == url)

    def call(self, site, tool, args=None, _write_ok=False):
        args = args or {}
        t = sites.short(tool)
        if not sites.is_read_tool(tool, args) and not _write_ok:
            raise PermissionError('write refused')
        if t == 'seo-get-posts':
            self.calls.append((t, args))
            return {'structured': {'posts': [{'post_id': i, 'seo': {
                'title': self.posts[i]['title'], 'description': self.posts[i]['description'],
                'robots': self.posts[i]['robots'], 'canonical_url': self.posts[i]['canonical']}}
                for i in args['post_ids'] if i in self.posts]}}
        if t == 'seo-update-posts':
            self.calls.append((t, args))
            for e in args['posts']:
                p = self.posts[e['post_id']]
                for k, f in (('title', 'title'), ('description', 'description'), ('robots', 'robots'),
                             ('canonical_url', 'canonical')):
                    if k in e:
                        p[f] = e[k] if e[k] is not None else ([] if k == 'robots' else '')
            self.writes.append(args)
            return {'structured': {'success': True, 'results': [{'post_id': e['post_id'], 'success': True}
                                                                for e in args['posts']]}}
        if t == 'elementor-set-custom-code':
            self.calls.append((t, args))
            self.snippets.append(dict(args, post_id=900 + len(self.snippets)))
            self.writes.append(args)
            return {'structured': {'success': True, 'post_id': 900 + len(self.snippets) - 1}}
        if t == 'find-text':
            self.calls.append((t, args))
            ids = args.get('post_ids') or list(self.posts)
            hits = [i for i in ids if i in self.posts and self._has(self.posts[i], args['find'], args.get('match_mode'))]
            return {'structured': {'total': len(hits), 'matches': [{'post_id': i} for i in hits]}}
        if t == 'replace-text':
            self.calls.append((t, args))
            n = 0
            for i in args.get('post_ids') or list(self.posts):
                p = self.posts[i]
                if self._has(p, args['find'], args.get('match_mode')):
                    p['body'] = p['body'].replace(args['find'], args['replace'])
                    n += 1
            self.writes.append(args)
            return {'structured': {'success': True, 'changed': n}}
        if t == 'create-post':
            self.calls.append((t, args))
            self.drafts.append(dict(args, post_id=700 + len(self.drafts)))
            self.writes.append(args)
            return {'structured': {'success': True, 'post_id': 700 + len(self.drafts) - 1}}
        if t == 'redirects-404-log':
            self.calls.append((t, args))
            done = {r['source'] for r in self.redirects}
            rows = [r for r in self.not_found if not args.get('unredirected_only') or r['url'] not in done]
            return {'structured': {'success': True, 'sources': ['rank_math'], 'urls': rows, 'total': len(rows)}}
        if t == 'redirects-list':
            self.calls.append((t, args))
            rows = [r for r in self.redirects if not args.get('source') or r['source'] == args['source']]
            return {'structured': {'redirects': rows}}
        if t == 'redirects-create':
            self.calls.append((t, args))
            for r in args['redirects']:
                self.redirects = [x for x in self.redirects if x['source'] != r['source']] + [dict(r)]
            self.writes.append(args)
            return {'structured': {'success': True, 'created': len(args['redirects'])}}
        if t == 'polylang-get-post-translations':
            self.calls.append((t, args))
            pid = int(args['post_id'])
            m = self.links.get(pid) or {self.posts[pid]['lang']: pid}
            return {'structured': {'success': True, 'post_id': pid,
                                   'translations': {l: {'id': i, 'status': 'publish'} for l, i in m.items()}}}
        if t == 'polylang-link-post-translations':
            self.calls.append((t, args))
            m = {l: int(i) for l, i in args['translations'].items()}
            for i in m.values():
                self.links[i] = dict(m)
            self.writes.append(args)
            return {'structured': {'success': True, 'translations': m}}
        if t == 'list-posts':
            rows = [{'post_id': d['post_id'], 'title': d['title'], 'status': d.get('status', 'draft')}
                    for d in self.drafts if not args.get('search') or args['search'] in d['title']]
            return {'structured': {'posts': rows}}
        return super().call(site, tool, args, _write_ok)

    @staticmethod
    def _has(p, text, mode=None):
        if mode == 'phone':
            return common.digits(text) in re.sub(r'\D', '', p['body'])
        return text in p['body']

    def public_html(self, url):
        _, p = self._post(url)
        path = common.languages.path_of(url)
        lds = list(p['ld']) + [common.ld_of(s['code']) for s in self.snippets
                                if s.get('status') == 'publish' and path in (s.get('conditions') or [])]
        scripts = ''.join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>'
                          for x in lds)
        canon = f'<link rel="canonical" href="{p["canonical"] or url}">'
        robots = f'<meta name="robots" content="{", ".join(p["robots"])}">'
        return (f'<html lang="{p["lang"]}"><head><title>{p["title"]}</title>{robots}{canon}{scripts}</head>'
                f'<body>{p["body"]}</body></html>')


@pytest.fixture
def swp(site, monkeypatch):
    posts = {}
    for i, (path, (lg, title, desc, _)) in enumerate(PAGES.items(), 100):
        posts[i] = {'url': U(path), 'lang': lg, 'title': title, 'description': desc}
    fake = SiteWP(posts)
    monkeypatch.setattr(sites, 'tools', fake.tools)
    monkeypatch.setattr(sites, 'status', fake.status)
    monkeypatch.setattr(sites, 'call', fake.call)
    monkeypatch.setattr(verify, 'fetch', fake.public_html)
    return fake
