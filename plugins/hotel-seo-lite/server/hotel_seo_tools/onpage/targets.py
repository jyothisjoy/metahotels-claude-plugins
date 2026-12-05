"""Default item hooks: an item is one SEO field (title / description) of one post, read and written through the SEO
plugin. Activities that change something else (media alt text, content...) pass their own hooks to Activity.

Nothing here sends a write: write_calls only builds the calls, onpage/apply.py sends them.
"""
from . import capabilities


def key(d):
    return d.get('url')


def read_live(caps, items):
    """{item_id: stored value or None (post not found)}."""
    stored = capabilities.read_seo(caps, {it['post_id'] for it in items if it.get('post_id')})
    return {it['item_id']: (stored.get(int(it['post_id'])) or {}).get(it['field']) if it.get('post_id') else None
            for it in items}


def write_calls(caps, items, value_key):
    """[(tool, args, {item_id: post_id})]: one entry per post, all its fields together."""
    by_post = {}
    for it in items:
        by_post.setdefault(it['post_id'], {'post_id': it['post_id']})[it['field']] = it[value_key]
    out = []
    for tool, args, pids in capabilities.write_calls(caps, list(by_post.values())):
        out.append((tool, args, {it['item_id']: it['post_id'] for it in items if it['post_id'] in pids}))
    return out


def public_value(page_html, item):
    from .verify import head_values
    if not page_html:
        return None
    return head_values(page_html).get(item['field'], '')


def purge_ids(items):
    return sorted({it['post_id'] for it in items if it.get('post_id')})


def status_count(pages):
    """Pages with open problems."""
    return sum(1 for p in pages if p['problems'] and not p['kept'])
