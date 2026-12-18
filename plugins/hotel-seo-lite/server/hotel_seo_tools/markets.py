"""Source markets: the countries and languages a hotel's guests search from.

They differ from the hotel's own country (a Hurghada hotel's guests search from Germany in German, the UK, Russia...).
Defaults per destination come from skills/hotel-seo-lite/data/markets.json (a draft to review with MetaHotels);
each hotel's own list is kept in site.json and edited with edit_site. initiate-seo only records them; the keywords
step uses them.
"""
import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import paths

REL = Path('skills') / 'hotel-seo-lite' / 'data' / 'markets.json'


def data_path(name, env=''):
    """A file of skills/hotel-seo-lite/data/ (markets.json, keyword-scoring.json). The desktop app's server copy has
    no skills/ folder: init copies the data files next to its pyproject.toml."""
    for cand in (os.environ.get(env) if env else None, paths.PLUGIN_DIR / REL.parent / name,
                 paths.SERVER_DIR / name):
        if cand and Path(cand).exists():
            return Path(cand)
    raise FileNotFoundError(f'{name} not found (looked in {paths.PLUGIN_DIR / REL.parent}); run /hotel-seo-lite init')


def data_file():
    return data_path('markets.json', 'HOTEL_SEO_MARKETS')


@lru_cache(maxsize=1)
def load():
    return json.loads(data_file().read_text(encoding='utf-8'))


def _fold(s):
    s = unicodedata.normalize('NFKD', str(s or '').lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return re.sub(r'[\s\-_,./]+', ' ', s).strip()


def country_code(country):
    """'United Arab Emirates' / 'UAE' / 'ae' -> 'AE'; '' when unknown."""
    c = str(country or '').strip()
    if not c:
        return ''
    if re.fullmatch(r'[A-Za-z]{2}', c):
        return c.upper()
    f = _fold(c)
    for code, row in load()['countries'].items():
        if f in {_fold(n) for n in row['names']}:
            return code
    return ''


def destination(city, extra=''):
    """The destination key for a hotel's city ('Al Ghardaqa' -> 'hurghada'), or ''. The longest alias found as a whole
    word wins, so 'Sheikh Zayed Road' is Dubai, not Sharm el Sheikh."""
    hay = ' ' + _fold(' '.join(x for x in (city, extra) if x)) + ' '
    if not hay.strip():
        return ''
    best, best_len = '', 0
    for dest, aliases in load()['aliases'].items():
        for a in [dest.replace('-', ' ')] + aliases:
            fa = _fold(a)
            if fa and len(fa) > best_len and re.search(r'(?<!\w)' + re.escape(fa) + r'(?!\w)', hay):
                best, best_len = dest, len(fa)
    return best


# Countries Google Ads (Keyword Planner) cannot target, and the market used for their language instead.
# Google Ads has not served Russia or Belarus since 2022: Russian-language demand is read from Kazakhstan. Adding
# RU/ru to a hotel (edit_site) reads Russia itself from Yandex Wordstat (wordstat.py).
ADS_BLOCKED = {'RU': 'KZ', 'BY': 'KZ'}
# The main country of a site language, for a language no destination market covers.
LANG_COUNTRY = {'en': 'GB', 'ru': 'KZ', 'de': 'DE', 'fr': 'FR', 'es': 'ES', 'it': 'IT', 'zh': 'CN', 'pl': 'PL',
                'cs': 'CZ', 'nl': 'NL', 'tr': 'TR', 'uk': 'UA', 'hi': 'IN', 'fa': 'IR', 'pt': 'PT', 'ja': 'JP',
                'ko': 'KR'}
ARAB = {'AE', 'EG', 'SA', 'OM', 'QA', 'KW', 'BH', 'JO', 'LB', 'MA', 'TN', 'DZ', 'IQ'}


def ads_country(country):
    """The country Keyword Planner can target for a market: RU -> KZ, others unchanged."""
    return ADS_BLOCKED.get(str(country or '').upper(), str(country or '').upper())


def defaults(city='', country='', extra='', langs=()):
    """(destination, markets) for a hotel: its destination's defaults, else its own country in its language and
    GB/en; then one market for every site language still uncovered (ru -> KZ, de -> DE, ar -> the hotel's country
    when Arab, else AE). Countries Keyword Planner cannot target are swapped (RU -> KZ). Capped at max_per_hotel,
    site languages first so none is cut."""
    d = load()
    dest = destination(city, extra)
    cap = int(d.get('max_per_hotel', 7))
    cc = country_code(country)
    if dest:
        row = d['destinations'][dest]
        while 'same_as' in row:
            row = d['destinations'][row['same_as']]
        base = [dict(m) for m in row['markets']]
    else:
        base = []
        if cc:
            base.append({'country': cc, 'lang': d['countries'].get(cc, {}).get('lang', 'en')})
        base.append({'country': 'GB', 'lang': 'en'})
    out = []
    for m in base:
        m = {'country': ads_country(m['country']), 'lang': m['lang']}
        if m not in out:
            out.append(m)
    covered = {m['lang'] for m in out}
    extra_m = []
    for l in [str(x).lower().split('-')[0] for x in langs or ()]:
        if not l or l in covered:
            continue
        c = (cc if cc in ARAB else 'AE') if l == 'ar' else LANG_COUNTRY.get(l, '')
        if c:
            extra_m.append({'country': ads_country(c), 'lang': l})
            covered.add(l)
    # keep every site language: drop destination extras from the end before a site language is cut
    keep = out + extra_m
    if len(keep) > cap:
        site = set(str(x).lower().split('-')[0] for x in langs or ())
        need = [m for m in keep if m['lang'] in site]
        first = {}
        for m in need:
            first.setdefault(m['lang'], m)
        must = list(first.values())
        rest = [m for m in keep if m not in must]
        keep = [m for m in keep if m in must or m in rest[:max(0, cap - len(must))]]
    return dest, keep[:cap]


def clean(markets):
    """Validate a market list: [{'country': 'DE', 'lang': 'de'}], de-duplicated, codes upper / lower case."""
    out = []
    for m in markets or []:
        c = str(m.get('country', '')).strip().upper()
        l = str(m.get('lang', '')).strip().lower().split('-')[0]
        if not re.fullmatch(r'[A-Z]{2}', c) or not re.fullmatch(r'[a-z]{2}', l):
            raise ValueError(f'a market needs a 2-letter country and language code, e.g. {{"country": "DE", "lang": '
                             f'"de"}} (got {m!r})')
        if {'country': c, 'lang': l} not in out:
            out.append({'country': c, 'lang': l})
    return out
