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


def defaults(city='', country='', extra=''):
    """(destination, markets) for a hotel: its destination's defaults, else its own country in its language and
    GB/en. Capped at max_per_hotel."""
    d = load()
    dest = destination(city, extra)
    cap = int(d.get('max_per_hotel', 7))
    if dest:
        row = d['destinations'][dest]
        while 'same_as' in row:
            row = d['destinations'][row['same_as']]
        return dest, [dict(m) for m in row['markets']][:cap]
    cc = country_code(country)
    out = []
    if cc:
        out.append({'country': cc, 'lang': d['countries'].get(cc, {}).get('lang', 'en')})
    if {'country': 'GB', 'lang': 'en'} not in out:
        out.append({'country': 'GB', 'lang': 'en'})
    return '', out[:cap]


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
