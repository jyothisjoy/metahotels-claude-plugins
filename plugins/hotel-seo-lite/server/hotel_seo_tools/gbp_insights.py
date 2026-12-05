"""/hotel-seo-lite gbp reviews insights: what guests say, per hotel x language, as a PDF and XLSX.

  data(domain, slug)          reads the reviews (Google, read only) and counts: monthly rating, volume and reply rate
                              and time; volume by reviewer language; praised and criticised topics (rooms,
                              cleanliness, breakfast, staff, pool, noise, Wi-Fi, location, value); topics by market
                              (reviewer language as the market); hand-off candidates. Writes insights-data.json and
                              returns short snippets for Claude to paraphrase.
  save_notes(domain, slug, n) Claude's paraphrased examples (2-3 per topic and side, never quotes), the summary and the
                              hand-offs (website FAQ / rooms, Business Profile, hotel operations)
  render(domain, slug)        "Review Insights - <Hotel> - <date>" PDF + XLSX. Operational issues are for the hotel
                              team only: their own section and sheet, never published.

Counting is plain keyword matching per language (one mention per review and topic); a mention is criticised when its
sentence has a negative word, praised when positive, else follows the stars (4-5 praised, 1-2 criticised).
"""
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from . import copylint, gbp, gbp_lodging, group, paths
from . import gbp_reviews as gr
from . import keyword_research as kr

TOPICS = {
    'rooms': r'\b(?:rooms?|suites?|beds?|bathroom|shower|balcon\w*|view)\b|غرف\w*|الغرف\w*|سرير|حمام|номер\w*|кроват\w*|'
             r'душ\w*|балкон\w*|zimmer\w*|bett\w*|bad\b|dusche|camer\w*|letto|bagno|pok[oó]j\w*|łóżk\w*|chambre\w*|lit\b',
    'cleanliness': r'\b(?:clean\w*|dirty|dirt|dust\w*|hygien\w*|smell\w*|stain\w*|towels?)\b|نظيف\w*|نظافة|النظافة|وسخ|'
                   r'متسخ\w*|رائحة|чист\w*|грязн\w*|запах\w*|sauber\w*|schmutzig\w*|dreckig|pulit\w*|sporc\w*|'
                   r'czyst\w*|brudn\w*|propre\w*|sale\b',
    'breakfast': r'\b(?:breakfast|buffet|food|dinner|lunch|meals?|restaurant|all[- ]inclusive)\b|فطور|إفطار|الفطور|بوفيه|'
                 r'الأكل|اكل|طعام|завтрак\w*|еда|ед[ыу]|питани\w*|ресторан\w*|шведск\w*|frühstück\w*|essen|buffet|'
                 r'colazion\w*|cibo|śniadan\w*|jedzeni\w*|petit[- ]déjeuner|nourriture|repas',
    'staff': r'\b(?:staff|reception\w*|service|employees?|manager|waiters?|housekeeping|concierge|team)\b|موظف\w*|'
             r'الموظفين|طاقم|الاستقبال|الخدمة|خدمة|персонал\w*|сотрудник\w*|ресепшн|обслуживани\w*|personal\w*|'
             r'mitarbeiter\w*|rezeption|service|personale|servizio|obsług\w*|personel|accueil',
    'pool': r'\b(?:pools?|swimming|beach|sea|lagoon|aqua ?park|slides?)\b|مسبح|حمام السباحة|بحر|شاطئ|بسين|бассейн\w*|'
            r'пляж\w*|мор[еяю]\w*|pool\w*|strand|meer|piscin\w*|spiaggia|mare\b|basen\w*|plaż\w*|plage|mer\b',
    'noise': r'\b(?:nois\w*|loud|quiet|sound\w*|music|party|construction)\b|ضوضاء|إزعاج|ازعاج|صوت|هادئ\w*|шум\w*|громк\w*|'
             r'тих\w*|музык\w*|lärm\w*|laut\w*|ruhig\w*|rumor\w*|silenzi\w*|hałas\w*|głośn\w*|cich\w*|bruit\w*|calme',
    'wifi': r'\b(?:wi-?fi|internet|connection)\b|واي ?فاي|الانترنت|انترنت|вай-?фай|интернет\w*|wlan|internet\w*',
    'location': r'\b(?:location|located|area|walk(?:ing)? distance|close to|near|metro|mall|airport|downtown|centre|center)\b|'
                r'موقع\w*|الموقع|قريب\w*|المترو|расположени\w*|рядом|близко|метро|lage\b|zentral\w*|nähe|posizion\w*|'
                r'vicin\w*|lokalizac\w*|blisko|emplacement|proche',
    'value': r'\b(?:value|price\w*|expensive|cheap|money|worth|overpriced|cost\w*)\b|سعر|الأسعار|غالي|رخيص|يستاهل|'
             r'цен[аыу]\w*|дорог\w*|дешев\w*|стоит|preis\w*|teuer|günstig|wert|prezz\w*|caro|cen[aey]\b|drog\w*|'
             r'prix|cher\b',
}
TOPICS = {k: re.compile(v, re.I) for k, v in TOPICS.items()}
TOPIC_LABEL = {'rooms': 'Rooms', 'cleanliness': 'Cleanliness', 'breakfast': 'Breakfast and food', 'staff': 'Staff',
               'pool': 'Pool and beach', 'noise': 'Noise', 'wifi': 'Wi-Fi', 'location': 'Location', 'value': 'Value'}
NEG = re.compile(r"\b(?:not|no|never|bad|poor|dirty|rude|slow|broken|old|small|terrible|awful|horrible|worst|noisy|"
                 r"loud|cold|disappoint\w*|problem\w*|issue\w*|smell\w*|weak|didn'?t|wasn'?t|don'?t|overpriced|"
                 r"expensive|lack\w*|missing|nothing)\b|ليس|لا يوجد|سيء|سيئ\w*|سيئة|وسخ|ضعيف\w*|بطيء|مزعج|غالي|للأسف|"
                 r"\bне\b|плох\w*|грязн\w*|ужасн\w*|шумн\w*|слаб\w*|медленн\w*|дорог\w*|к сожалению|"
                 r"\bnicht\b|kein\w*|schlecht\w*|schmutzig|laut\b|leider|teuer|\bnon\b|sporc\w*|pessim\w*|"
                 r"\bnie\b|brudn\w*|słab\w*|\bpas\b|sale\b|mauvais\w*", re.I)
POS = re.compile(r'\b(?:great|good|excellent|amazing|clean|friendly|helpful|nice|lovely|perfect|beautiful|delicious|'
                 r'quiet|comfortable|spacious|fast|wonderful|fantastic)\b|ممتاز\w*|رائع\w*|جميل\w*|نظيف\w*|لطيف\w*|'
                 r'хорош\w*|отличн\w*|прекрасн\w*|чист\w*|вкусн\w*|gut\b|sehr gut|toll\w*|sauber|freundlich\w*|'
                 r'lecker|ottim\w*|bell\w*|pulit\w*|dobr\w*|świetn\w*|super\b|excellent\w*|propre|délicieux', re.I)
QUESTION = re.compile(r'\?|؟|\b(?:didn\'?t know|no information|nobody told|wasn\'?t clear|unclear|couldn\'?t find|'
                      r'not mentioned|website (?:said|says|didn\'?t))\b|لم نعرف|غير واضح|не знали|не было информации|'
                      r'непонятно|wussten nicht|nicht klar|unklar', re.I)
OPERATIONAL = {'cleanliness', 'staff', 'noise', 'wifi', 'rooms', 'breakfast', 'pool'}
SNIPPET_MAX = 160
EXAMPLES_MAX = 3
MARKET_RATIO = 2.0
MARKET_MIN = 3


def _sentences(text):
    return [x.strip() for x in re.split(r'(?<=[.!?؟。])\s+|\n+', text or '') if x.strip()]


def _snip(s):
    s = re.sub(r'\s+', ' ', s).strip()
    return s if len(s) <= SNIPPET_MAX else s[:SNIPPET_MAX - 1].rsplit(' ', 1)[0] + '…'


def mentions(text, stars):
    """{topic: ('praised' | 'criticised' | None, sentence)} for one review: one mention per topic."""
    out = {}
    for s in _sentences(text):
        for t, rx in TOPICS.items():
            if t in out or not rx.search(s):
                continue
            if NEG.search(s):
                side = 'criticised'
            elif POS.search(s):
                side = 'praised'
            else:
                side = 'praised' if (stars or 0) >= 4 else 'criticised' if (stars or 5) <= 2 else None
            out[t] = (side, s)
    return out


def _month(day):
    return day[:7]


def analyse(raw, today=None, months=12, profile_lang='en', lodging_flat=None):
    """Counts from raw v4 reviews (pure: the tests call it). lodging_flat: gbp_lodging.flat() of the profile, to find
    amenities guests mention that the profile doesn't list."""
    today = today or date.today()
    start = (today.replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1).isoformat()
    rows = []
    for r in raw:
        day = (r.get('createTime') or '')[:10]
        if not day or day < start:
            continue
        original, translated = gr._split_comment(r.get('comment'))
        stars = gbp.STARS.get(r.get('starRating'))
        lang = gr.language(original) if gr.LETTER.search(original) else ''
        reply = r.get('reviewReply') or {}
        rd = (reply.get('updateTime') or '')[:10]
        lag = (date.fromisoformat(rd) - date.fromisoformat(day)).days if rd else None
        rows.append({'id': r.get('reviewId', ''), 'day': day, 'stars': stars, 'lang': lang or 'stars only',
                     'text': original, 'translated': translated, 'replied': bool(reply.get('comment')), 'lag': lag,
                     'topics': mentions(original, stars) if original else {}})
    monthly = defaultdict(list)
    for r in rows:
        monthly[(_month(r['day']), r['lang'])].append(r)
        monthly[(_month(r['day']), 'all')].append(r)

    def stats(rs):
        st = [x['stars'] for x in rs if x['stars']]
        lags = sorted(x['lag'] for x in rs if x['lag'] is not None)
        return {'reviews': len(rs), 'rating': round(sum(st) / len(st), 2) if st else None,
                'reply_rate_pct': round(100 * sum(x['replied'] for x in rs) / len(rs), 1) if rs else None,
                'median_reply_days': lags[len(lags) // 2] if lags else None}
    by_month = [{'month': m, 'lang': lg, **stats(rs)} for (m, lg), rs in sorted(monthly.items())]
    langs = Counter(r['lang'] for r in rows)
    by_lang = [{'lang': lg, **stats([r for r in rows if r['lang'] == lg])} for lg, _ in langs.most_common()]
    topics = {}
    for t in TOPICS:
        side = Counter()
        per_lang = defaultdict(Counter)
        snippets = {'praised': [], 'criticised': []}
        for r in rows:
            if t in r['topics']:
                s, sent = r['topics'][t]
                side['mentions'] += 1
                per_lang[r['lang']]['mentions'] += 1
                if s:
                    side[s] += 1
                    per_lang[r['lang']][s] += 1
                    if len(snippets[s]) < 8:
                        snippets[s].append({'review_id': r['id'], 'lang': r['lang'], 'stars': r['stars'],
                                            'text': _snip(sent)})
        topics[t] = {'label': TOPIC_LABEL[t], 'mentions': side['mentions'], 'praised': side['praised'],
                     'criticised': side['criticised'], 'by_lang': {k: dict(v) for k, v in per_lang.items()},
                     'snippets': snippets}
    # topics by market: how much more often a language's guests mention a topic than guests overall
    market = []
    total = len([r for r in rows if r['text']])
    for t, d in topics.items():
        overall = d['mentions'] / total if total else 0
        for lg, c in d['by_lang'].items():
            n = langs.get(lg, 0)
            if lg == 'stars only' or n < MARKET_MIN or c.get('mentions', 0) < MARKET_MIN or not overall:
                continue
            ratio = (c['mentions'] / n) / overall
            if ratio >= MARKET_RATIO:
                market.append({'lang': lg, 'topic': d['label'], 'ratio': round(ratio, 1), 'mentions': c['mentions'],
                               'reviews': n})
    market.sort(key=lambda m: -m['ratio'])
    # hand-off candidates
    questions = [{'review_id': r['id'], 'lang': r['lang'], 'text': _snip(s)} for r in rows for s in _sentences(r['text'])
                 if QUESTION.search(s)][:20]
    flat = lodging_flat or {}
    seen = Counter()
    for r in rows:
        for field in gbp_lodging.mentions(r['text'] + ' ' + r['translated']):
            seen[field] += 1
    not_listed = [{'field': f, 'label': gbp_lodging._label(f), 'reviews': n} for f, n in seen.most_common()
                  if gbp_lodging.state(flat.get(f)) not in ('yes',) and n >= 2][:12] if lodging_flat is not None else []
    operational = [{'topic': topics[t]['label'], 'criticised': topics[t]['criticised']} for t in OPERATIONAL
                   if topics[t]['criticised'] >= 2]
    operational.sort(key=lambda x: -x['criticised'])
    allstats = stats(rows)
    return {'from': start, 'to': today.isoformat(), 'reviews': len(rows), 'profile_language': profile_lang, **allstats,
            'by_month': by_month, 'by_language': by_lang, 'topics': topics, 'by_market': market[:12],
            'handoff_candidates': {'onpage': questions, 'gbp': not_listed, 'hotel': operational}}


def _run(domain, slug, reg=None):
    from .gbp_optimize import run_dir
    return run_dir(domain, slug, kind='reviews', reg=reg)


def _latest(domain, slug, reg=None):
    root = group.hotel_dir(domain, slug, reg) / 'gbp' / 'reviews'
    runs = sorted((p for p in root.glob('20*') if (p / 'insights-data.json').exists()), key=lambda p: p.name) \
        if root.exists() else []
    if not runs:
        raise FileNotFoundError(f'no review insights for "{slug}" yet: gbp_review_insights first')
    return runs[-1]


def data(domain, slug, months=12, limit=1000):
    ok, why = gbp.configured()
    if not ok:
        return {'checked': False, 'reason': why}
    reg = group.load(domain)
    try:
        account, loc, obj = gr._locate(domain, slug)
        raw = gr._fetch(account, loc, limit)
    except (gbp.GbpError, FileNotFoundError, LookupError) as e:
        return {'checked': False, 'reason': str(e)}
    try:
        flat = gbp_lodging.flat(gbp_lodging.fetch(loc))
    except gbp.GbpError:
        flat = None
    res = analyse(raw, months=months, profile_lang=gr._profile_lang(obj, reg), lodging_flat=flat)
    h = next(x for x in reg['hotels'] if x['slug'] == slug)
    res.update(hotel=h['name'], slug=slug, location=loc)
    run = _run(domain, slug, reg)
    run.mkdir(parents=True, exist_ok=True)
    (run / 'insights-data.json').write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'checked': True, 'file': str(run / 'insights-data.json'), 'reviews': res['reviews'],
            'rating': res['rating'], 'reply_rate_pct': res['reply_rate_pct'],
            'topics': {t: {k: d[k] for k in ('mentions', 'praised', 'criticised')} for t, d in res['topics'].items()},
            'snippets': {t: d['snippets'] for t, d in res['topics'].items() if d['mentions']},
            'by_market': res['by_market'], 'handoff_candidates': res['handoff_candidates'],
            'next': 'Paraphrase 2-3 examples per topic and side (never quote: say it in your own words, in English), '
                    'write a 2-3 sentence summary and the hand-offs, then gbp_review_insights_save, then '
                    'gbp_review_insights_render.'}


def _too_close(para, snippets):
    """A paraphrase that copies 6+ words in a row from a review is a quote."""
    p = kr.norm(para).split()
    k = min(6, len(p))
    grams = {' '.join(p[i:i + k]) for i in range(len(p) - k + 1)} if k >= 3 else set()
    return any(g in kr.norm(s['text']) for s in snippets for g in grams)


def save_notes(domain, slug, notes):
    """notes: {summary, examples: {topic: {praised: [..], criticised: [..]}}, handoffs: {onpage: [..], gbp: [..],
    hotel: [..]}}. Each example a short paraphrase in English."""
    reg = group.load(domain)
    run = _latest(domain, slug, reg)
    d = json.loads((run / 'insights-data.json').read_text(encoding='utf-8'))
    errors = []
    ex = notes.get('examples') or {}
    for t, sides in ex.items():
        if t not in d['topics']:
            errors.append(f'unknown topic "{t}" (topics: {", ".join(d["topics"])})')
            continue
        for side, items in (sides or {}).items():
            if side not in ('praised', 'criticised'):
                errors.append(f'{t}: side must be praised or criticised')
                continue
            if len(items) > EXAMPLES_MAX:
                errors.append(f'{t} {side}: at most {EXAMPLES_MAX} examples')
            for e in items:
                if len(e) > SNIPPET_MAX:
                    errors.append(f'{t} {side}: "{e[:40]}…" is over {SNIPPET_MAX} characters')
                if _too_close(e, d['topics'][t]['snippets'].get(side, [])):
                    errors.append(f'{t} {side}: "{e[:60]}" copies the review: paraphrase it')
                elif kr.script_of(e) not in ('latin', ''):
                    errors.append(f'{t} {side}: "{e[:60]}": write the example in English, in your own words')
    texts = [notes.get('summary', '')] + [x for v in (notes.get('handoffs') or {}).values() for x in v]
    rep = copylint.report_units([{'kind': 'copy', 'text': x, 'where': 'insights'} for x in texts if x])
    errors += [p for p in rep['problems'] if 'price' not in p.lower()]
    if errors:
        return {'saved': False, 'errors': errors}
    (run / 'insights-notes.json').write_text(json.dumps(notes, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'saved': True, 'file': str(run / 'insights-notes.json'), 'next': 'gbp_review_insights_render'}


def _lang(code):
    from .languages import NAMES
    return NAMES.get(code, code)


def render(domain, slug, render_pdf=True):
    from . import pdf
    from .onpage.document import _sheet
    from openpyxl import Workbook
    reg = group.load(domain)
    run = _latest(domain, slug, reg)
    d = json.loads((run / 'insights-data.json').read_text(encoding='utf-8'))
    nf = run / 'insights-notes.json'
    n = json.loads(nf.read_text(encoding='utf-8')) if nf.exists() else {}
    ex = n.get('examples') or {}
    month_rows = [[kr.day_text(m['month'] + '-01')[2:], str(m['reviews']), str(m['rating'] or ''),
                   f"{m['reply_rate_pct']}%" if m['reply_rate_pct'] is not None else '',
                   str(m['median_reply_days'] if m['median_reply_days'] is not None else '')]
                  for m in d['by_month'] if m['lang'] == 'all']
    lang_rows = [[_lang(x['lang']), str(x['reviews']), str(x['rating'] or ''),
                  f"{x['reply_rate_pct']}%" if x['reply_rate_pct'] is not None else '',
                  str(x['median_reply_days'] if x['median_reply_days'] is not None else '')] for x in d['by_language']]
    topic_rows = []
    for t, td in sorted(d['topics'].items(), key=lambda kv: -kv[1]['mentions']):
        if not td['mentions']:
            continue
        topic_rows.append([td['label'], str(td['mentions']), str(td['praised']), str(td['criticised']),
                           ' / '.join((ex.get(t) or {}).get('praised') or []) or '-',
                           ' / '.join((ex.get(t) or {}).get('criticised') or []) or '-'])
    market_rows = [[_lang(m['lang']), m['topic'], f"{m['ratio']}x", f"{m['mentions']} of {m['reviews']} reviews"]
                   for m in d['by_market']]
    ho = n.get('handoffs') or {}
    cand = d['handoff_candidates']
    web = ho.get('onpage') or [f"Guests ask: {q['text']}" for q in cand['onpage'][:6]]
    prof = ho.get('gbp') or [f"{x['label']}: mentioned in {x['reviews']} reviews, not on the profile" for x in cand['gbp']]
    hotel_ops = ho.get('hotel') or [f"{x['topic']}: criticised in {x['criticised']} reviews" for x in cand['hotel']]
    lead = (f"{d['reviews']} reviews from {kr.day_text(d['from'])} to {kr.day_text(d['to'])}: rating {d['rating']}, "
            f"{d['reply_rate_pct']}% answered, median reply {d['median_reply_days']} days.")
    sections = [{'title': 'Summary', 'blocks': [{'p': lead}] + ([{'p': n['summary']}] if n.get('summary') else [])},
                {'title': 'Month by month', 'blocks': [{'table': {'columns': ['Month', 'Reviews', 'Rating', 'Answered',
                                                                              'Median reply (days)'],
                                                                  'rows': month_rows}}]},
                {'title': 'By reviewer language', 'why': 'The language a guest writes in stands for their market.',
                 'blocks': [{'table': {'columns': ['Language', 'Reviews', 'Rating', 'Answered', 'Median reply (days)'],
                                       'rows': lang_rows}}]},
                {'title': 'What guests praise and criticise', 'why':
                 'One mention per review and topic. Examples are paraphrased, not quoted.',
                 'blocks': [{'table': {'columns': ['Topic', 'Mentions', 'Praised', 'Criticised', 'Praise, in short',
                                                   'Criticism, in short'], 'rows': topic_rows}}]}]
    if market_rows:
        sections.append({'title': 'Topics by market', 'why': 'Topics a language\'s guests mention at least twice as '
                                                             'often as guests overall.',
                         'blocks': [{'table': {'columns': ['Guests writing in', 'Topic', 'How much more often',
                                                           'Mentions'], 'rows': market_rows}}]})
    sections.append({'title': 'Hand-offs', 'blocks': [
        {'h3': 'For the website (on-page faq / rooms)'}, {'ul': web or ['Nothing this period.']},
        {'h3': 'For the Business Profile (gbp optimize)'}, {'ul': prof or ['Nothing this period.']}]})
    sections.append({'title': 'For the hotel team only', 'why': 'Operational issues: never published, not for the '
                                                                'website or the profile.',
                     'blocks': [{'ul': hotel_ops or ['Nothing that came up twice or more.']}]})
    day = run.name
    doc = {'hotel': d['hotel'], 'title': 'Review Insights', 'date': kr.day_text(day), 'sections': sections,
           'footer': 'Prepared by MetaHotels from the hotel\'s Google reviews.'}
    pdf.validate(doc)
    base = re.sub(r'[<>:"/\\|?*]', '-', f"Review Insights - {d['hotel']} - {day}")
    files = [pdf.render(doc, run, name=base + '.pdf')['file']] if render_pdf else []
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, 'Months', ['Month', 'Reviews', 'Rating', 'Answered', 'Median reply (days)'], month_rows)
    _sheet(wb, 'Months by language', ['Month', 'Language', 'Reviews', 'Rating', 'Answered %', 'Median reply (days)'],
           [[m['month'], _lang(m['lang']), m['reviews'], m['rating'], m['reply_rate_pct'], m['median_reply_days']]
            for m in d['by_month'] if m['lang'] != 'all'])
    _sheet(wb, 'Languages', ['Language', 'Reviews', 'Rating', 'Answered', 'Median reply (days)'], lang_rows)
    _sheet(wb, 'Topics', ['Topic', 'Mentions', 'Praised', 'Criticised', 'Praise, in short', 'Criticism, in short'],
           topic_rows, {'Praise, in short': 60, 'Criticism, in short': 60})
    _sheet(wb, 'Topics by market', ['Language', 'Topic', 'How much more often', 'Mentions'], market_rows)
    _sheet(wb, 'Hand-offs', ['For', 'What'], [['Website', x] for x in web] + [['Business Profile', x] for x in prof],
           {'What': 100})
    _sheet(wb, 'Hotel team only', ['Operational issue'], [[x] for x in hotel_ops], {'Operational issue': 100})
    wb.save(run / (base + '.xlsx'))
    (run / 'document.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding='utf-8')
    return files + [str(run / (base + '.xlsx'))]
