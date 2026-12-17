"""Activity 1: page titles and meta descriptions, per page x language, through the SEO plugin.

check flags (codes, then the plain words the document uses):
  title_missing / description_missing, title_duplicate / description_duplicate (same language),
  same_as_other_language (the page carries another language's title), wrong_language (script or words of another
  language), title_too_wide (> 580 px in Google's desktop results), title_too_short, description_too_long /
  description_too_short (120-155 characters, or the same width in Arabic / Cyrillic), keyword_missing (main keyword
  from the keyword map), brand_missing, stuffing (one word 3+ times), claim (prices, dates, best / cheapest without
  a source), all_caps, double_brand (the SEO template adds the brand a second time).
A page that ranks in the top 3 for its main keyword and has no title problem is kept as it is.
"""
import re
import unicodedata
from collections import Counter, defaultdict

from ... import copylint, facts, languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register

TITLE_MAX_PX = copylint.TITLE_MAX_PX          # 580
TITLE_MIN_PX = 300                            # about 30 Latin characters: shorter wastes the space
META_MIN, META_MAX = 120, 155                 # Latin characters, or the same width in other scripts
_SAMPLE = 'Book the Family Suite at the hotel by the sea, with breakfast and two bedrooms for families.'
LATIN_CHAR_PX = copylint.text_px(_SAMPLE) / len(_SAMPLE)
ENGLISH_MARKERS = {'the', 'with', 'and', 'for', 'your', 'our', 'view', 'rooms', 'offers', 'book', 'near', 'stay',
                   'room', 'beach', 'family', 'deals'}
SUPERLATIVE = re.compile(copylint.SUPERLATIVE.pattern + r'|\bcheap(?:est)?\b|\blowest price|лучш|дешев|самый|'
                         r'أفضل|أرخص|الأرخص|\bbeste[nrs]?\b|günstigste|meilleur|migliore|el mejor|najlepsz|'
                         r'最佳|最好|最优|最便宜|最低价|第一|顶级',
                         re.I)
DATE = re.compile(r'\b(?:19|20)\d{2}\b|\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|'
                  r'jul|aug|sep|oct|nov|dec)[a-z]*\b', re.I)
PROMISE = re.compile(r'\bwill (?:rank|be (?:first|top|#?1))\b|\bguarantee', re.I)
PLAIN = {
    'title_missing': 'No title', 'description_missing': 'No meta description',
    'title_duplicate': 'Same title as another page in this language',
    'description_duplicate': 'Same meta description as another page in this language',
    'same_as_other_language': 'Carries the title of the page in another language',
    'wrong_language': 'Written in another language',
    'title_too_wide': 'Title too long: Google cuts it off', 'title_too_short': 'Title too short',
    'description_too_long': 'Meta description too long: Google cuts it off',
    'description_too_short': 'Meta description too short',
    'keyword_missing': 'Main search missing from the title', 'brand_missing': 'Hotel name missing from the title',
    'stuffing': 'The same word repeated 3 or more times', 'claim': 'A price, date or "best" claim without a source',
    'all_caps': 'Written in capital letters', 'double_brand': 'Hotel name shown twice'}


# ---------------------------------------------------------------- measuring

def title_px(t):
    return copylint.text_px(t)


def meta_chars(t):
    """Characters in Latin-equivalent width (an Arabic description can hold more letters than an English one)."""
    return round(copylint.text_px(t) / LATIN_CHAR_PX)


def _strip_brands(text, brands):
    s = kr.norm(text)
    for b in sorted({kr.norm(x) for x in brands if x}, key=len, reverse=True):
        if b:
            s = s.replace(b, ' ')
    return re.sub(r'\s+', ' ', s).strip()


def has_brand(text, brands):
    if '%sitename%' in str(text):
        return True
    vt = kr.variant_key(text)
    for b in brands:
        vb = kr.variant_key(b)
        if vb and vb in vt:
            return True
        toks = [w for w in vb.split() if len(w) > 2 and w not in ('hotel', 'resort', 'the', 'and', 'spa')]
        if toks and all(w in vt.split() for w in toks):
            return True
    return False


def brand_count(text, brands):
    vt = kr.variant_key(text)
    best = 0
    for b in brands:
        vb = kr.variant_key(b)
        if len(vb) > 3:
            best = max(best, len(re.findall(rf'(?<!\S){re.escape(vb)}(?!\S)', vt)))
    return best


def has_keyword(text, kw):
    vt, vk = kr.variant_key(text), kr.variant_key(kw)
    if not vk:
        return True
    if vk in vt:
        return True
    words = [w for w in vk.split() if len(w) > 2]
    return bool(words) and all(w in vt.split() or any(t.startswith(w[:max(4, len(w) - 2)]) for t in vt.split())
                               for w in words)


def wrong_language(text, lang, brands, en_twin=''):
    """'' or why the text is not in the page's language."""
    rest = _strip_brands(text, brands)
    if not re.search(r'[^\W\d_]', rest):
        return ''
    want = kr.SCRIPTS.get(lang, 'latin')
    got = kr.script_of(rest)
    if got and got != want:
        return f'written in {got} script, the page is {kr.lang_name(lang)}'
    if lang != 'en' and want == 'latin':
        if en_twin and kr.norm(text) == kr.norm(en_twin):
            return 'the English title'
        if len(ENGLISH_MARKERS & set(rest.split())) >= 2:
            return 'English words on a ' + kr.lang_name(lang) + ' page'
    return ''


def stuffing(text, brands):
    words = [w for w in _strip_brands(text, brands).split() if len(w) > 2]
    c = Counter(words)
    return [w for w, n in c.items() if n >= 3]


def claims(text, corpus, confirmed):
    """Prices, dates and superlatives with no source (site text for site facts, hotel-facts.json for prices)."""
    out = []
    if facts.MARK.search(text):
        return out
    m = SUPERLATIVE.search(text)
    if m:
        out.append(f'"{m.group(0).strip()}" needs a source (or leave it out)')
    for m in copylint.PRICE.finditer(text):
        if not facts._verified(m.group(0), confirmed):
            out.append(f'price "{m.group(0).strip()}" is not in the hotel facts (prices change)')
    for m in DATE.finditer(text):
        out.append(f'date "{m.group(0)}" goes out of date')
    for m in facts.FACT_RE.finditer(text):
        kind = m.lastgroup
        evidence = confirmed if kind in facts.HOTEL_CONFIRMED else corpus
        if kind != 'price' and not facts._verified(m.group(0), evidence):
            out.append(f'"{m.group(0)}" is not on the site or in the hotel facts: check it or add [CONFIRM]')
    return out


def all_caps(text):
    words = re.findall(r'[^\W\d_]{4,}', text)
    caps = [w for w in words if w.isupper()]
    return len(caps) >= 2 and len(caps) >= len(words) / 2


# ---------------------------------------------------------------- check

def _cur(p, field):
    """What Google sees (the crawl), else what the SEO plugin stores."""
    shown = p.get(f'shown_{field}')
    return shown if shown else (p.get(f'seo_{field}') or '')


def _main_keyword(p):
    for k in p['keywords']:
        if k.get('type') not in ('competitor',):
            return k
    return None


def check(ctx):
    pages = ctx.pages
    by_lang = defaultdict(list)
    for p in pages:
        by_lang[p['lang']].append(p)
    out = []
    for p in pages:
        t, d = _cur(p, 'title'), _cur(p, 'description')
        brands = p['brand_names'] + ([p['group_name']] if p['group_name'] else [])
        probs = []

        def add(code, field, text=''):
            probs.append({'code': code, 'field': field, 'text': text or PLAIN[code]})
        twins = {m['lang']: m['url'] for m in p['cluster_members']}
        en_twin = ctx.shown.get(twins.get('en', ''), {}).get('title', '') if 'en' in twins else ''
        if not t.strip():
            add('title_missing', 'title')
        else:
            dup = [q['url'] for q in by_lang[p['lang']] if q['url'] != p['url'] and q['hotel'] == p['hotel']
                   and kr.norm(_cur(q, 'title')) == kr.norm(t)] or \
                  [q['url'] for q in by_lang[p['lang']] if q['url'] != p['url'] and kr.norm(_cur(q, 'title')) == kr.norm(t)]
            if dup:
                add('title_duplicate', 'title', f'Same title as {dup[0]}')
            other = [lg for lg, u in twins.items() if lg != p['lang']
                     and kr.norm(ctx.shown.get(u, {}).get('title', '')) == kr.norm(t)]
            if other:
                add('same_as_other_language', 'title', f'Same title as the {kr.lang_name(other[0])} page')
            wl = wrong_language(t, p['lang'], brands, en_twin)
            if wl and not other:
                add('wrong_language', 'title', f'Title {wl}')
            px = title_px(t)
            if px > TITLE_MAX_PX:
                add('title_too_wide', 'title', f'Title is {px} px wide; Google shows about {TITLE_MAX_PX} px')
            elif px < TITLE_MIN_PX:
                add('title_too_short', 'title', f'Title is only {px} px wide: room to say what the page offers')
            mk = _main_keyword(p)
            if mk and p['keyword_source'] == 'keyword-map' and not has_keyword(t, mk['keyword']):
                add('keyword_missing', 'title', f'Main search "{mk["keyword"]}" is not in the title')
            if not has_brand(t, brands):
                add('brand_missing', 'title')
            elif brand_count(t, brands) >= 2:
                add('double_brand', 'title', 'Hotel name shown twice (the SEO template may add it again)')
            st = stuffing(t, brands)
            if st:
                add('stuffing', 'title', f'"{st[0]}" repeated in the title')
            for c in claims(t, ctx.corpus, ctx.confirmed(p)):
                add('claim', 'title', c)
            if all_caps(t):
                add('all_caps', 'title')
        if not d.strip():
            add('description_missing', 'description')
        else:
            dup = [q['url'] for q in by_lang[p['lang']] if q['url'] != p['url'] and kr.norm(_cur(q, 'description'))
                   == kr.norm(d)]
            if dup:
                add('description_duplicate', 'description', f'Same meta description as {dup[0]}')
            wl = wrong_language(d, p['lang'], brands)
            if wl:
                add('wrong_language', 'description', f'Meta description {wl}')
            n = meta_chars(d)
            if n > META_MAX:
                add('description_too_long', 'description', f'Meta description is about {n} characters wide '
                                                           f'(Google shows about {META_MAX})')
            elif n < META_MIN:
                add('description_too_short', 'description', f'Meta description is about {n} characters '
                                                             f'(aim for {META_MIN} to {META_MAX})')
            st = stuffing(d, brands)
            if st:
                add('stuffing', 'description', f'"{st[0]}" repeated 3 or more times')
            for c in claims(d, ctx.corpus, ctx.confirmed(p)):
                add('claim', 'description', c)
            if all_caps(d):
                add('all_caps', 'description')
        mk = _main_keyword(p)
        kept = ''
        if mk and mk.get('position') and mk['position'] <= 3 and not [x for x in probs if x['field'] == 'title']:
            kept = f'currently #{kr.pos_text(mk["position"])} for "{mk["keyword"]}": kept as is'
        out.append({'url': p['url'], 'hotel': p['hotel'], 'hotel_name': p['hotel_name'], 'lang': p['lang'],
                    'cluster': p['cluster'], 'page_type': p['page_type'], 'post_id': p['post_id'],
                    'post_type': p['post_type'], 'value_source': p['value_source'],
                    'current': {'title': t, 'description': d, 'seo_title': p['seo_title'],
                                'seo_description': p['seo_description'], 'h1': p['h1']},
                    'keywords': p['keywords'][:8], 'main_keyword': mk['keyword'] if mk else '',
                    'keyword_source': p['keyword_source'], 'keyword_note': p['keyword_note'],
                    'brand': p['brand'], 'brand_names': brands, 'facts': p['facts'][:30],
                    'is_group_page': p['is_group_page'], 'cluster_members': p['cluster_members'],
                    'problems': probs, 'kept': kept})
    return {'pages': out}


# ---------------------------------------------------------------- worklist

RULES = ('Write each language natively with that language\'s keywords, never word for word from English. '
         'Title: main keyword early, then what makes the page specific, then "| <Hotel name>" ("| <Group name>" on '
         'group pages); at most 580 px. Meta description: one or two sentences, a supporting keyword, a concrete reason '
         'to click that the site or the facts file confirms, and a plain call to action; 120 to 155 characters (or the '
         'same width). No fact that is not on the site or in the facts file: write [CONFIRM]. Only keywords this page '
         'owns in the keyword map. Same facts in every language of a page. Latin brand names are fine in Arabic and '
         'Russian titles. Full rules: references/on-page-titles.md.')


def worklist(chk):
    by_cl = defaultdict(list)
    for p in chk['pages']:
        by_cl[p['cluster']].append(p)
    out = []
    for cl, ps in by_cl.items():
        if not any(p['problems'] and not p['kept'] for p in ps):
            continue
        langs = []
        for p in sorted(ps, key=lambda x: x['lang']):
            needs = sorted({x['field'] for x in p['problems']}) if not p['kept'] else []
            langs.append({'lang': p['lang'], 'url': p['url'], 'hotel': p['hotel'], 'needs': needs,
                          'current_title': p['current']['title'], 'current_description': p['current']['description'],
                          'h1': p['current']['h1'], 'problems': [x['text'] for x in p['problems']],
                          'keywords': [{k: v for k, v in kw.items() if k in ('keyword', 'type', 'volume', 'position',
                                                                            'priority', 'english', 'from_lang')}
                                       for kw in p['keywords'][:6]],
                          'main_keyword': p['main_keyword'], 'keyword_source': p['keyword_source'],
                          'keyword_note': p['keyword_note'], 'brand': p['brand'], 'kept': p['kept'],
                          'title_px': title_px(p['current']['title'])})
        out.append({'cluster': cl, 'page_type': ps[0]['page_type'], 'hotel': ps[0]['hotel_name'],
                    'facts': ps[0]['facts'][:15], 'languages': langs})
    return out


# ---------------------------------------------------------------- validate

def _assigned_elsewhere(kw, page, ctx):
    """The page the keyword map gives this keyword in this language, when it is another page."""
    for m in ctx.map_rows(page['hotel']):
        if m['lang'] == page['lang'] and kr.variant_key(m['keyword']) == kr.variant_key(kw) and \
                m['target_page'] and m['target_page'] != page['url']:
            return m['target_page']
    return ''


def _numbers(text):
    """Room sizes in a text as plain numbers with one unit ('36 м²', '36 m2', '٣٦ م²' -> '36 m2'), so languages that
    write the unit in their own script compare equal."""
    out = set()
    for num, unit in re.findall(r'(\d+(?:[.,]\d+)?)\s*(m²|m2|sqm|sq\.? ?m|sq ?ft|м²|м2|кв\.? ?м|م²|م2|متر مربع|㎡|平方米|'
                                r'平米)', unicodedata.normalize('NFKC', str(text)), re.I):
        num = ''.join(str(unicodedata.digit(c)) if c.isdigit() else c for c in num).replace(',', '.')
        out.add(num + (' sqft' if 'ft' in unit.lower() else ' m2'))
    return out


def validate(drafts, chk, ctx):
    pages = {(p['url']): p for p in chk['pages']}
    redrafted = {d.get('url') for d in drafts}
    taken = defaultdict(dict)       # lang -> {norm title: url}, current titles of pages not being redrafted
    for p in chk['pages']:
        if p['url'] not in redrafted and p['current']['title']:
            taken[p['lang']][kr.norm(p['current']['title'])] = p['url']
    seen = defaultdict(dict)
    by_cluster = defaultdict(list)
    out = {}
    for d in drafts:
        url = d.get('url', '')
        errs, warns = [], []
        p = pages.get(url)
        if not p:
            out[url or '?'] = {'errors': ['url is not one of the checked pages (run onpage_check with this scope)'],
                               'warnings': []}
            continue
        if d.get('keep'):
            if not str(d.get('reason', '')).strip():
                errs.append('keep needs a reason')
            out[url] = {'errors': errs, 'warnings': warns}
            continue
        brands = p['brand_names']
        if not ({'title', 'description'} & set(d)):
            errs.append('give a title, a description, or keep: true with a reason')
        why = str(d.get('why', '')).strip()
        if not why:
            errs.append('why: one plain-English line on what changes and why')
        if '—' in why or PROMISE.search(why):
            errs.append('why: no em dashes and no promises about rankings')
        kw = str(d.get('keyword', '')).strip()
        if 'title' in d:
            t = str(d['title']).strip()
            px = title_px(t.replace('%sitename%', p['hotel_name']).replace('%sep%', '|'))
            if px > TITLE_MAX_PX:
                errs.append(f'title is {px} px wide (max {TITLE_MAX_PX}): shorten it')
            elif px < TITLE_MIN_PX:
                errs.append(f'title is only {px} px wide (at least {TITLE_MIN_PX}): say what the page offers')
            wl = wrong_language(t, p['lang'], brands)
            if wl:
                errs.append(f'title {wl}')
            if not has_brand(t, brands):
                errs.append(f'title needs the hotel name ("| {p["brand"]}")' if not p['is_group_page'] else
                            f'title needs the group name ("| {p["brand"]}")')
            elif brand_count(t, brands) >= 2:
                errs.append('hotel name twice in the title')
            borrowed = next((k for k in p['keywords'] if k.get('from_lang') and kr.norm(k['keyword']) == kr.norm(kw)),
                            None)
            if not kw:
                errs.append('keyword: the main search this title targets')
            elif borrowed and kr.script_of(kw) != kr.SCRIPTS.get(p['lang'], 'latin'):
                warns.append(f'"{kw}" comes from the {kr.lang_name(borrowed["from_lang"])} page: check the '
                             f'{kr.lang_name(p["lang"])} title says the same thing in natural {kr.lang_name(p["lang"])}')
            elif not has_keyword(t, kw):
                errs.append(f'the keyword "{kw}" is not in the title')
            if kw:
                other = _assigned_elsewhere(kw, p, ctx)
                if other:
                    errs.append(f'"{kw}" belongs to {other} in the keyword map: one keyword, one page')
            st = stuffing(t, brands)
            if st:
                errs.append(f'"{st[0]}" repeated 3 or more times')
            n = kr.norm(t)
            if n in taken[p['lang']] and taken[p['lang']][n] != url:
                errs.append(f'same title as {taken[p["lang"]][n]}')
            if n in seen[p['lang']]:
                errs.append(f'same title as the draft for {seen[p["lang"]][n]}')
            seen[p['lang']][n] = url
            if all_caps(t):
                errs.append('title in capital letters')
            for c in claims(t, ctx.corpus, ctx.confirmed(p)):
                (warns if facts.MARK.search(t) else errs).append('title: ' + c)
        if 'description' in d:
            ds = str(d['description']).strip()
            n = meta_chars(ds)
            if not META_MIN <= n <= META_MAX:
                errs.append(f'meta description is about {n} characters wide (aim for {META_MIN} to {META_MAX})')
            wl = wrong_language(ds, p['lang'], brands)
            if wl:
                errs.append(f'meta description {wl}')
            st = stuffing(ds, brands)
            if st:
                errs.append(f'meta description repeats "{st[0]}"')
            for c in claims(ds, ctx.corpus, ctx.confirmed(p)):
                errs.append('meta description: ' + c)
        units = [{'kind': 'title', 'text': d['title'], 'where': url}] if 'title' in d else []
        units += [{'kind': 'meta', 'text': d['description'], 'where': url}] if 'description' in d else []
        if units:
            rep = copylint.report_units(units, p['hotel_name'])
            errs += [x for x in rep['problems'] if not re.search(r' characters \(max |px wide', x)]
            warns += rep['warnings']
        text = f"{d.get('title', '')} {d.get('description', '')}"
        if facts.MARK.search(text):
            warns.append('has [CONFIRM]: it is listed for the hotel and cannot be applied until confirmed')
        by_cluster[p['cluster']].append((url, _numbers(text)))
        out[url] = {'errors': errs, 'warnings': warns}
    for cl, rows in by_cluster.items():
        sizes = {frozenset(n) for _, n in rows if n}
        if len(sizes) > 1:
            for url, _ in rows:
                out[url]['warnings'].append('sizes differ between the languages of this page: keep the facts the same')
    return out


# ---------------------------------------------------------------- items

def to_items(drafts, chk, ctx):
    pages = {p['url']: p for p in chk['pages']}
    caps = ctx.caps or {}
    can_write = bool(caps.get('connected')) and capabilities.supported(caps, 'write_seo_meta')
    reason = '' if can_write else ((caps.get('operations') or {}).get('write_seo_meta', {}).get('reason') or
                                   'the site\'s WordPress MCP cannot write SEO titles')
    items, done = [], set()
    for d in drafts:
        p = pages[d['url']]
        kwrow = next((k for k in p['keywords'] if kr.norm(k['keyword']) == kr.norm(d.get('keyword', ''))), {})
        base = {'hotel': p['hotel'], 'lang': p['lang'], 'cluster': p['cluster'], 'url': p['url'],
                'post_id': p['post_id'], 'operation': 'write_seo_meta', 'keyword': d.get('keyword', ''),
                'volume': kwrow.get('volume') or 0, 'position': kwrow.get('position'),
                'why': d.get('why', '') + (f' ({p["keyword_note"]})' if p['keyword_note'] else '')}
        if d.get('keep'):
            items.append({**base, 'field': 'title', 'old': p['current']['title'], 'new': p['current']['title'],
                          'kept': True, 'why': d['reason']})
            done.add(p['url'])
            continue
        for field in ('title', 'description'):
            if field not in d:
                continue
            new = str(d[field]).strip()
            stored = p['current'][f'seo_{field}']
            old = stored if p['value_source'] == 'site' else p['current'][field]
            if kr.norm(new) == kr.norm(old):
                continue
            manual = not can_write or not p['post_id']
            px = title_px(new) if field == 'title' else None
            items.append({**base, 'field': field, 'old': old, 'new': new, 'manual': manual,
                          'manual_reason': (reason if not can_write else _unmatched_reason(p, field, ctx))
                          if manual else '',
                          'checks': {'length_px': px if px is not None else copylint.text_px(new),
                                     'chars': len(new), 'latin_equivalent_chars': meta_chars(new)
                                     if field == 'description' else None, 'warnings': d.get('_warnings', [])}})
        done.add(p['url'])
    for p in chk['pages']:
        if p['kept'] and p['url'] not in done:
            mk = next((k for k in p['keywords'] if k['keyword'] == p['main_keyword']), {})
            items.append({'hotel': p['hotel'], 'lang': p['lang'], 'cluster': p['cluster'], 'url': p['url'],
                          'post_id': p['post_id'], 'operation': 'write_seo_meta', 'field': 'title',
                          'old': p['current']['title'], 'new': p['current']['title'], 'keyword': p['main_keyword'],
                          'volume': mk.get('volume') or 0, 'position': mk.get('position'), 'why': p['kept'],
                          'kept': True})
    return items


def _unmatched_reason(p, field, ctx):
    """Why a URL with no post is a task, and how to do it. A post type archive (/offer/, /ru/room/) has its title in
    Rank Math > Titles & Meta > <post type> > Archive; its other languages are Polylang strings (meta-mcp 1.8.3+
    registers them in the group "Rank Math"; polylang-set-string-translations sets them)."""
    info = {'languages': ctx.reg['languages']['list'], 'default': ctx.reg['languages']['default']}
    path = languages.path_of(p['url']).strip('/').split('/')
    pre = next((l['prefix'].strip('/') for l in info['languages'] if l['code'] == p['lang']), '')
    segs = [s for s in path if s and s != pre]
    if len(segs) == 1:
        key = f'pt_{segs[0]}_archive_{field}'
        if p['lang'] == info['default']:
            return (f'a post type archive: in Rank Math > Titles & Meta > {segs[0]} > Archive set the {field} '
                    f'("{key}")')
        return (f'a post type archive in {common.lname(p["lang"])}: in Languages > Translations (group "Rank Math", '
                f'string "{key}") set the {common.lname(p["lang"])} {field}; needs meta-mcp 1.8.3 or later')
    return 'the site could not match this URL to a post'


register(Activity(name='titles', label='Titles and meta descriptions', operations=('read_seo_meta', 'write_seo_meta'),
                  needs_keywords=True, check=check, worklist=worklist, validate=validate, to_items=to_items,
                  rules=RULES, fields=('title', 'description'), plain=PLAIN,
                  status_label='Pages with title problems'))
