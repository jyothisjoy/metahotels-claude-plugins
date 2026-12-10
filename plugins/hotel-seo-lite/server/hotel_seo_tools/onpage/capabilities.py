"""What a site's WordPress MCP can do, as operations the on-page activities need.

The mapping comes from the site's own tool list (names, descriptions, input schemas) matched against the
patterns in data/wp-operations.json; on an abilities server, from the abilities discover-abilities lists.
Nothing is guessed: an operation with no matching tool is "unsupported" with the reason, and activities turn
its changes into manual tasks. Cached in <domain>/onpage/capabilities.json for 7 days.

This module only reads. It builds write calls (tool + arguments) but never sends them: onpage/apply.py does.
"""
import json
import re
from datetime import datetime, timedelta

from .. import group, markets, paths, sites

CACHE_DAYS = 7
OPERATIONS = ('read_page', 'list_pages', 'read_seo_meta', 'write_seo_meta', 'read_media', 'write_media_alt',
              'read_schema', 'write_schema', 'read_content', 'write_content', 'list_translations',
              'link_translations', 'list_redirects', 'write_redirect', 'set_status', 'purge_cache', 'resolve_url',
              'find_text', 'create_post', 'read_404_log')


def rules():
    return json.loads(markets.data_path('wp-operations.json').read_text(encoding='utf-8'))


def site_of(domain):
    reg = group.load(domain) or {}
    site = (reg.get('group') or {}).get('site') or str(domain)
    return re.sub(r'^https?://', '', site).strip('/').split('/')[0]


def cache_file(domain):
    return paths.resolve(domain) / 'onpage' / 'capabilities.json'


# ---------------------------------------------------------------- matching

def _props(schema):
    """Top-level properties and, for batch tools, the properties of their list items: (top, item, batch_key)."""
    props = (schema or {}).get('properties') or {}
    for key in ('posts', 'items', 'updates', 'entries'):
        p = props.get(key) or {}
        if p.get('type') == 'array' or 'array' in (p.get('type') or []):
            return set(props), set(((p.get('items') or {}).get('properties') or {})), key
    return set(props), set(), ''


def _matches(pattern, tool, kind):
    name, desc = tool['short'], tool.get('description') or ''
    if not re.search(pattern['name'], name, re.I):
        return False
    if pattern.get('not_name') and re.search(pattern['not_name'], name, re.I):
        return False
    if pattern.get('desc') and not re.search(pattern['desc'], desc, re.I):
        return False
    top, item, _ = _props(tool.get('input_schema'))
    allp = top | item
    if pattern.get('schema_all') and not set(pattern['schema_all']) <= allp:
        return False
    if pattern.get('schema_any') and not set(pattern['schema_any']) & allp:
        return False
    return tool['read_only'] == (kind == 'read')


def _first(cands, present):
    return next((c for c in cands if c in present), None)


def map_operations(tool_list, cfg=None, via_ability=None):
    """{operation: {status, tool, style, batch_key, fields, ability?} | {status: unsupported, reason}}."""
    cfg = cfg or rules()
    out = {}
    for op in OPERATIONS:
        spec = cfg['operations'].get(op)
        if not spec:
            out[op] = {'status': 'unsupported', 'reason': 'no pattern for this operation in wp-operations.json'}
            continue
        hit = None
        for pat in spec['patterns']:
            hit = next((t for t in tool_list if _matches(pat, t, spec['kind'])), None)
            if hit:
                break
        if not hit:
            out[op] = {'status': 'unsupported', 'kind': spec['kind'],
                       'reason': f'no {"read" if spec["kind"] == "read" else "write"} tool on this site matches '
                                 f'{op.replace("_", " ")}'}
            continue
        top, item, batch_key = _props(hit.get('input_schema'))
        present = item if batch_key else top
        fields = {}
        for f in ('post_id', 'write_title', 'write_description', 'attachment_id', 'write_alt', 'write_robots',
                  'write_canonical'):
            k = _first(cfg['fields'][f], present)
            if k:
                fields[f] = k
        entry = {'status': 'supported', 'kind': spec['kind'], 'tool': hit['name'], 'short': hit['short'],
                 'style': 'batch' if batch_key else 'single', 'batch_key': batch_key, 'fields': fields,
                 'ids_key': _first(['post_ids', 'ids'], top) or '', 'description': (hit.get('description') or '')[:160]}
        if via_ability:
            entry.update(via_ability)
            entry['ability'] = hit['name']
        if op == 'write_seo_meta' and not ({'write_title', 'write_description'} & set(fields)):
            entry = {'status': 'unsupported', 'kind': 'write',
                     'reason': f'{hit["short"]} has no title or description field in its input'}
        if op == 'write_media_alt' and not ({'write_alt', 'attachment_id'} <= set(fields)):
            entry = {'status': 'unsupported', 'kind': 'write',
                     'reason': f'{hit["short"]} has no alt text or attachment id field in its input'}
        entry['params'] = sorted(top)
        out[op] = entry
    return out


# ---------------------------------------------------------------- detection

def _abilities(site, tool_list):
    """Abilities as tool-like entries, and how execute-ability takes them."""
    ex = next((t for t in tool_list if t['short'] == 'execute-ability'), None)
    res = sites.call(site, 'discover-abilities', {})
    data = res.get('structured') or {}
    items = data.get('abilities') if isinstance(data, dict) else data
    cfg = rules()
    top = set(((ex or {}).get('input_schema') or {}).get('properties') or {})
    via = {'via': 'execute-ability', 'tool': (ex or {}).get('name', 'execute-ability'),
           'name_key': _first(cfg['fields']['ability_name'], top) or 'ability_name',
           'params_key': _first(cfg['fields']['ability_params'], top) or 'parameters'}
    out = []
    for a in items or []:
        name = a.get('name') or a.get('id') or ''
        out.append({'name': name, 'short': name.rsplit('/', 1)[-1], 'description': a.get('description') or '',
                    'input_schema': a.get('input_schema') or a.get('inputSchema') or {},
                    'read_only': sites.ability_read_only(a)})
    return out, via


def _status_info(site, names):
    """SEO plugin, language plugin, builder, cache, languages: from content-integrations-status when the site has it,
    else from tool names."""
    info = {'seo_plugin': 'none', 'language_plugin': 'none', 'builder': 'classic', 'page_cache': [],
            'languages': [], 'media_shared_across_languages': 'unknown', 'source': 'tool names'}
    if 'content-integrations-status' in names:
        try:
            st = sites.call(site, 'content-integrations-status', {}).get('structured') or {}
            tools_ = st.get('site_tools') or {}
            info['seo_plugin'] = {'rank_math': 'Rank Math', 'yoast': 'Yoast'}.get(tools_.get('seo_provider'), 'none')
            pl = st.get('polylang') or {}
            if pl.get('active'):
                info['language_plugin'] = 'Polylang'
                info['languages'] = pl.get('languages') or []
                info['default_language'] = pl.get('default_language', '')
            el = st.get('elementor') or {}
            info['builder'] = 'Elementor' if el.get('active') else 'blocks or classic'
            info['page_cache'] = tools_.get('page_cache') or []
            info['source'] = 'content-integrations-status'
            return info
        except Exception as e:  # noqa: BLE001 - fall back to names
            info['status_error'] = str(e)[:200]
    joined = ' '.join(names)
    info['seo_plugin'] = 'Rank Math' if re.search(r'rank-?math', joined) else 'Yoast' if 'yoast' in joined else \
        ('unknown' if re.search(r'\bseo', joined) else 'none')
    info['language_plugin'] = 'Polylang' if 'polylang' in joined else 'WPML' if 'wpml' in joined else 'none'
    info['builder'] = 'Elementor' if 'elementor' in joined else 'blocks or classic'
    return info


def _media_total(c_like, args):
    res = read_call(c_like, 'read_media', {**args, 'per_page': 1})
    st = res.get('structured') or {}
    if isinstance(st, dict) and isinstance(st.get('total'), int):
        return st['total']
    return len(_rows(st))


def _media_sharing(site, ops, info):
    """"shared" (one alt text per image for every language), "per-language" (the language plugin translates media)
    or "unknown". Read from the media tool: with a language filter, translated media are found in the default
    language; shared media carry no language, so the filtered list is empty."""
    op = ops.get('read_media') or {}
    if info.get('language_plugin') in (None, 'none'):
        return 'shared'
    if op.get('status') != 'supported' or 'language' not in (op.get('params') or []) or \
            not info.get('default_language'):
        return 'unknown'
    c_like = {'site': site, 'operations': ops}
    try:
        everything = _media_total(c_like, {})
        default = _media_total(c_like, {'language': info['default_language']})
    except Exception:  # noqa: BLE001
        return 'unknown'
    if not everything:
        return 'unknown'
    return 'per-language' if default else 'shared'


def _templates(site, ops, info):
    """The SEO plugin's title templates per post type and the separator, when the site can read its settings."""
    out = {'separator': '', 'by_type': {}, 'note': ''}
    try:
        res = sites.call(site, 'seo-get-settings', {'group': 'titles'}).get('structured') or {}
    except Exception as e:  # noqa: BLE001
        out['note'] = f'title templates not read: {str(e)[:120]}'
        return out
    st = res.get('settings') or {}
    out['separator'] = st.get('title_separator') or st.get('separator') or ''
    for k, v in st.items():
        m = re.match(r'^(?:pt_(.+?)_title|title-(.+))$', k)
        if m and isinstance(v, str):
            out['by_type'][m.group(1) or m.group(2)] = v
    out['homepage'] = st.get('homepage_title', '')
    out['note'] = ('A custom SEO title replaces the template (Rank Math and Yoast), so drafts carry the brand '
                   'themselves unless they use %sitename%.')
    return out


def detect(domain, refresh=False):
    """Map the site's WordPress MCP to operations; cached 7 days in <domain>/onpage/capabilities.json."""
    f = cache_file(domain)
    if f.exists() and not refresh:
        c = json.loads(f.read_text(encoding='utf-8'))
        if datetime.fromisoformat(c['checked']) > datetime.now() - timedelta(days=CACHE_DAYS):
            return c
    site = site_of(domain)
    st = sites.status(site)
    if not st.get('connected'):
        c = {'checked': datetime.now().isoformat(timespec='seconds'), 'site': site, 'connected': False,
             'reason': st.get('reason', 'not connected'),
             'operations': {op: {'status': 'unsupported', 'reason': 'the site\'s WordPress MCP is not connected: ' +
                                 st.get('reason', '')} for op in OPERATIONS}}
        _save(f, c)
        return c
    tool_list = sites.tools(site)
    names = [t['short'] for t in tool_list]
    server = 'tools'
    if 'discover-abilities' in names and 'execute-ability' in names and 'seo-get-posts' not in names:
        abil, via = _abilities(site, tool_list)
        ops = map_operations(abil, via_ability=via)
        server = 'abilities'
    else:
        ops = map_operations(tool_list)
    info = _status_info(site, names)
    tpl = _templates(site, ops, info) if 'seo-get-settings' in names else \
        {'separator': '', 'by_type': {}, 'note': 'this site cannot read its SEO title templates'}
    c = {'checked': datetime.now().isoformat(timespec='seconds'), 'site': site, 'connected': True,
         'server': server, 'tools': len(tool_list), **info, 'title_templates': tpl, 'operations': ops,
         'media_shared_across_languages': _media_sharing(site, ops, info),
         'unsupported': sorted(op for op, v in ops.items() if v['status'] != 'supported')}
    _save(f, c)
    return c


def _save(f, c):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding='utf-8')


def summary(c):
    return {'site': c['site'], 'connected': c.get('connected'), 'server': c.get('server'),
            'seo_plugin': c.get('seo_plugin'), 'language_plugin': c.get('language_plugin'),
            'builder': c.get('builder'), 'page_cache': c.get('page_cache'),
            'media_shared_across_languages': c.get('media_shared_across_languages', 'unknown'),
            'default_language': c.get('default_language', ''),
            'supported': {op: v.get('short') or v.get('ability') for op, v in c['operations'].items()
                          if v['status'] == 'supported'},
            'unsupported': {op: v['reason'] for op, v in c['operations'].items() if v['status'] != 'supported'},
            'title_templates': c.get('title_templates'), 'checked': c['checked'], 'file': str(cache_file_for(c))}


def cache_file_for(c):
    return f"{c['site']}/onpage/capabilities.json"


# ---------------------------------------------------------------- calls (built here; reads sent here, writes not)

def _get(d, path):
    for part in path.split('.'):
        if not isinstance(d, dict) or part not in d:
            return None
        d = d[part]
    return d


def _wrap(op, args):
    """(tool, args) for an operation; on an abilities server the call goes through execute-ability."""
    if op.get('via') == 'execute-ability':
        return op['tool'], {op['name_key']: op['ability'], op['params_key']: args}
    return op['tool'], args


def supported(c, op):
    return (c.get('operations') or {}).get(op, {}).get('status') == 'supported'


def read_call(c, op_name, args):
    op = c['operations'][op_name]
    if op['status'] != 'supported':
        raise LookupError(op['reason'])
    tool, a = _wrap(op, args)
    return sites.call(c['site'], tool, a)


def _rows(structured):
    if isinstance(structured, list):
        return structured
    if isinstance(structured, dict):
        for k in ('posts', 'results', 'items', 'data'):
            if isinstance(structured.get(k), list):
                return structured[k]
        return [structured]
    return []


def resolve_urls(c, urls):
    """{url: {post_id, post_type, language}} for the URLs the site resolves (100 per call)."""
    out = {}
    if not supported(c, 'resolve_url'):
        return out
    urls = list(urls)
    for i in range(0, len(urls), 100):
        res = read_call(c, 'resolve_url', {'urls': urls[i:i + 100]})
        for r in _rows(res.get('structured')):
            if r.get('resolved', True) and r.get('post_id'):
                out[r.get('input') or r.get('url')] = {'post_id': int(r['post_id']), 'post_type': r.get('post_type', ''),
                                                       'language': r.get('language', ''), 'url': r.get('url', '')}
    return out


def read_seo(c, post_ids):
    """{post_id: {title, description}} as stored in the SEO plugin ('' = empty, so the template applies)."""
    cfg = rules()
    op = c['operations'].get('read_seo_meta') or {}
    out = {}
    ids = [int(x) for x in post_ids]
    if not ids:
        return out
    if op.get('ids_key'):
        chunks = [{op['ids_key']: ids[i:i + 100]} for i in range(0, len(ids), 100)]
    else:
        key = op.get('fields', {}).get('post_id', 'post_id')
        chunks = [{key: x} for x in ids]
    for args in chunks:
        res = read_call(c, 'read_seo_meta', args)
        if res.get('is_error'):
            raise RuntimeError(res.get('text', '')[:300])
        for r in _rows(res.get('structured')):
            pid = next((r[k] for k in cfg['fields']['post_id'] if r.get(k) is not None), None)
            if pid is None:
                continue
            vals = {}
            for f in ('title', 'description'):
                v = next((_get(r, k) for k in cfg['fields'][f] if _get(r, k) is not None
                          and not (f == 'description' and k == 'description' and isinstance(r.get('seo'), dict))),
                         None)
                vals[f] = v if isinstance(v, str) else ''
            out[int(pid)] = vals
    return out


def write_calls(c, entries):
    """[(tool, args, post_ids)] that would write [{post_id, title?, description?}]. Not sent here."""
    op = c['operations'].get('write_seo_meta') or {}
    if op.get('status') != 'supported':
        raise LookupError(op.get('reason', 'unsupported'))
    f = op['fields']
    pid_key = f.get('post_id', 'post_id')

    def one(e):
        d = {pid_key: e['post_id']}
        if 'title' in e:
            if 'write_title' not in f:
                raise LookupError(f'{op["short"]} cannot write titles')
            d[f['write_title']] = e['title']
        if 'description' in e:
            if 'write_description' not in f:
                raise LookupError(f'{op["short"]} cannot write meta descriptions')
            d[f['write_description']] = e['description']
        return d
    if op['style'] == 'batch':
        return [(*_wrap(op, {op['batch_key']: [one(e) for e in entries]}), [e['post_id'] for e in entries])]
    return [(*_wrap(op, one(e)), [e['post_id']]) for e in entries]


def purge_call(c, post_ids):
    op = c['operations'].get('purge_cache') or {}
    if op.get('status') != 'supported':
        return None
    return _wrap(op, {'post_ids': list(post_ids)} if post_ids else {})


# ---------------------------------------------------------------- media (alt text)

def list_media(c, max_pages=40, language=''):
    """Every image in the media library: [{attachment_id, url, file, alt, mime, width, height, parent}] (100 a call)."""
    cfg = rules()
    op = c['operations'].get('read_media') or {}
    if op.get('status') != 'supported':
        raise LookupError(op.get('reason', 'this site cannot list its media'))
    params = set(op.get('params') or [])
    out, page = [], 1
    while page <= max_pages:
        args = {k: v for k, v in (('per_page', 100), ('page', page), ('mime_type', 'image'), ('language', language))
                if k in params and v}
        res = read_call(c, 'read_media', args)
        if res.get('is_error'):
            raise RuntimeError(res.get('text', '')[:300])
        st = res.get('structured') or {}
        rows = _rows(st)
        for r in rows:
            aid = next((r[k] for k in cfg['fields']['attachment_id'] if r.get(k) is not None), None)
            if aid is None:
                continue
            alt = next((r[k] for k in cfg['fields']['alt'] if isinstance(r.get(k), str)), '')
            out.append({'attachment_id': int(aid), 'url': r.get('url') or r.get('source_url') or '',
                        'file': r.get('file') or '', 'alt': alt, 'mime': r.get('mime_type') or r.get('mime') or '',
                        'width': r.get('width'), 'height': r.get('height'), 'parent': r.get('parent_id') or
                        r.get('parent') or 0, 'title': r.get('title') or ''})
        total_pages = st.get('total_pages') if isinstance(st, dict) else None
        if not rows or 'page' not in params or (isinstance(total_pages, int) and page >= total_pages) or \
                len(rows) < 100:
            break
        page += 1
    return out


def media_alt(c, ids, languages=()):
    """{attachment_id: stored alt text} for the ids found in the media library (every language's list when media are
    translated)."""
    want = {int(i) for i in ids if i is not None}
    if not want:
        return {}
    found = {}
    for lg in [''] + [x for x in languages if x]:
        found.update({m['attachment_id']: m['alt'] for m in list_media(c, language=lg) if m['attachment_id'] in want})
        if want <= set(found):
            break
    return found


def media_write_calls(c, entries):
    """[(tool, args, attachment_ids)] that would set [{attachment_id, alt}]. Not sent here."""
    op = c['operations'].get('write_media_alt') or {}
    if op.get('status') != 'supported':
        raise LookupError(op.get('reason', 'unsupported'))
    f = op['fields']

    def one(e):
        return {f['attachment_id']: int(e['attachment_id']), f['write_alt']: e['alt']}
    if op['style'] == 'batch':
        return [(*_wrap(op, {op['batch_key']: [one(e) for e in entries[i:i + 100]]}),
                 [int(e['attachment_id']) for e in entries[i:i + 100]]) for i in range(0, len(entries), 100)]
    return [(*_wrap(op, one(e)), [int(e['attachment_id'])]) for e in entries]
