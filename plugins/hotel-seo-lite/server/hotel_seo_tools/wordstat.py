"""Yandex Wordstat for the Russian market (ru-RU): Google's Keyword Planner cannot target Russia.

The user needs no keyword knowledge. Claude picks 5-15 short Russian phrases; plan() saves them with a direct link
each and writes a click-by-click HTML guide. The results arrive in keywords/ru-RU/wordstat/ in one of two ways:
  - Claude reads each results page in the user's signed-in Chrome and saves its text as a .txt file;
  - the user follows the guide and downloads a file per phrase.
import_results() reads them and says what is missing; keyword_expand then uses them in place of Keyword Planner.

A Wordstat count is every search in the last month CONTAINING the words, in any order or ending, so counts overlap:
"отель хургада" includes "отель хургада 5 звезд". Never add them up (net_total) or add them to Google's numbers.
"""
import csv
import hashlib
import html
import io
import json
import re
import shutil
import time
from pathlib import Path
from urllib.parse import quote

RUSSIA = 225                             # Yandex region id
MIN_PHRASES, MAX_PHRASES = 5, 15
SUFFIXES = ('.csv', '.tsv', '.txt', '.xlsx')
OLD_DAYS = 45
# A line of the results page: "35 734 отели в хургаде". Thousands come in groups of three, so "1 7 морей отель" is
# 1 search for "7 морей отель".
PAGE_LINE = re.compile(r'(\d{1,3}(?:\s\d{3})+|\d+)\s+(\S.*)')


def used_for(market):
    """Markets whose searches come from Wordstat: Russian in Russia."""
    return market.get('country') == 'RU' and market.get('lang') == 'ru'


def folder(kdir):
    return Path(kdir) / 'wordstat'


def link(phrase):
    """Opens the results for a phrase with Russia already chosen (checked on the site 2026-12-18)."""
    return f'https://wordstat.yandex.ru/?pageType=top-queries&view=table&regions={RUSSIA}&query={quote(phrase)}'


# ---------------------------------------------------------------- reading the results

def _decode(raw):
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16')
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('cp1251')


def _count(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = re.sub(r'\s', '', str(v))
    return int(s) if re.fullmatch(r'\d+', s) else None


def _is_text(v):
    return isinstance(v, str) and re.search(r'[^\W\d_]', v) is not None


def _table(rows):
    """Searches and counts from a table, whichever column comes first. Headers have no number and drop out."""
    rows = [list(r) for r in rows]
    text_first = sum(1 for r in rows for a, b in zip(r, r[1:]) if _is_text(a) and _count(b) is not None)
    number_first = sum(1 for r in rows for a, b in zip(r, r[1:]) if _count(a) is not None and _is_text(b))
    out = []
    for r in rows:
        for a, b in zip(r, r[1:]):
            kw, n = (a, b) if text_first >= number_first else (b, a)
            if _is_text(kw) and _count(n) is not None:
                out.append((re.sub(r'\s+', ' ', kw).strip(), _count(n)))
    return out


def read_file(path):
    """[(search, count)] from a download (CSV, XLSX) or the text of a results page."""
    path = Path(path)
    if path.suffix.lower() == '.xlsx':
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            return _table([r for ws in wb.worksheets for r in ws.iter_rows(values_only=True)])
        finally:
            wb.close()
    text = _decode(path.read_bytes())
    region = re.search(r'wordstat\.yandex\.\S*[?&]regions=([\d,%C]*)', text)
    if region and region.group(1) != str(RUSSIA):
        raise ValueError('the region was not Russia')
    delim = max('\t;,', key=text.count)
    got = _table(csv.reader(io.StringIO(text), delimiter=delim)) if delim in text else []
    page = [(m.group(2).strip(), _count(m.group(1))) for m in map(PAGE_LINE.fullmatch, map(str.strip,
                                                                                          text.splitlines()))
            if m and _is_text(m.group(2))]
    return page if len(page) > len(got) else got


def result_files(kdir):
    """Oldest first: a newer file's count replaces an older one."""
    d = folder(kdir)
    return sorted((p for p in d.glob('*') if p.suffix.lower() in SUFFIXES), key=lambda p: p.stat().st_mtime) \
        if d.exists() else []


def load(kdir, norm):
    """(searches, files): {norm: {'keyword', 'avg_monthly_searches'}} and per file its rows or the problem."""
    rows, files = {}, []
    for p in result_files(kdir):
        info = {'file': p.name, 'searches': 0, 'age_days': int((time.time() - p.stat().st_mtime) / 86400)}
        try:
            got = read_file(p)
        except Exception as e:  # noqa: BLE001 - one broken file must not stop the others
            got, info['problem'] = [], f'not used: {e}' if type(e) is ValueError else \
                f'could not be read ({type(e).__name__})'
        if not got and 'problem' not in info:
            info['problem'] = 'no searches with numbers in it: take it again from the Top queries tab'
        info['searches'] = len(got)
        for kw, n in got:
            if norm(kw):
                rows[norm(kw)] = {'keyword': kw, 'avg_monthly_searches': n}
        files.append(info)
    return rows, files


# ---------------------------------------------------------------- overlap

def _key(text, norm):
    """Word beginnings, so endings and word order do not matter; one- and two-letter words (в, на) are left out."""
    words = norm(text).split()
    return frozenset(w[:4] for w in words if len(w) > 2 or w.isdigit()) or frozenset(words)


def net_total(rows, norm):
    """Searches a month without counting one search twice: a search already inside a shorter kept one is skipped."""
    best = {}
    for r in rows:
        k = _key(r['keyword'], norm)
        best[k] = max(best.get(k, 0), int(float(r['volume'] or 0)))
    return sum(n for k, n in best.items() if not any(o < k and best[o] for o in best))


# ---------------------------------------------------------------- plan and import

def _context(domain, slug, market):
    from . import keyword_research as kr
    ctx = kr.context(domain, slug, market)
    if not used_for(ctx['market']):
        raise ValueError(f'{ctx["mid"]} uses Keyword Planner; Wordstat is for ru-RU only')
    folder(ctx['kdir']).mkdir(parents=True, exist_ok=True)
    return ctx


def plan(domain, slug, market, phrases):
    from . import keyword_research as kr
    ctx = _context(domain, slug, market)
    clean, seen = [], set()
    for p in phrases or []:
        text = re.sub(r'\s+', ' ', str(p.get('phrase', ''))).strip()
        if not text or kr.norm(text) in seen:
            continue
        if len(text.split()) > 5:
            raise ValueError(f'"{text}" is too long: use 1 to 5 words, Wordstat finds the longer searches itself')
        if not str(p.get('english') or '').strip():
            raise ValueError(f'"{text}": give its English meaning, the user may not read Russian')
        seen.add(kr.norm(text))
        clean.append({'phrase': text, 'english': str(p['english']).strip(), 'why': str(p.get('why') or '').strip()})
    if not MIN_PHRASES <= len(clean) <= MAX_PHRASES:
        raise ValueError(f'give {MIN_PHRASES} to {MAX_PHRASES} different phrases (got {len(clean)})')
    d = folder(ctx['kdir'])
    (d / 'plan.json').write_text(json.dumps({'market': ctx['mid'], 'generated_on': kr.today(), 'phrases': clean},
                                            indent=1, ensure_ascii=False), encoding='utf-8')
    f = d / 'wordstat-guide.html'
    f.write_text(_html(ctx['hotel']['name'], clean, d), encoding='utf-8')
    return {'phrases': [{**p, 'link': link(p['phrase']), 'save_page_as': str(d / f'page-{i:02d}.txt')}
                        for i, p in enumerate(clean, 1)],
            'guide': str(f), 'folder': str(d),
            'next': 'Show the phrases and ask: read them in Chrome, or the user downloads with the guide '
                    '(references/keywords.md, Russia). Then wordstat_import.'}


def _missing(kdir, norm, rows):
    f = folder(kdir) / 'plan.json'
    phrases = json.loads(f.read_text(encoding='utf-8')).get('phrases') or [] if f.exists() else []
    have = [_key(r['keyword'], norm) for r in rows.values()]
    return [p for p in phrases if not any(_key(p['phrase'], norm) <= h for h in have)]


def import_results(domain, slug, market, files=None):
    from . import keyword_research as kr
    ctx = _context(domain, slug, market)
    d = folder(ctx['kdir'])
    for f in files or []:
        p = Path(f).expanduser()
        if not p.is_file():
            raise ValueError(f'file not found: {p}')
        if p.suffix.lower() not in SUFFIXES:
            raise ValueError(f'{p.name}: a Wordstat file is one of {", ".join(SUFFIXES)}')
        if p.resolve().parent == d.resolve():
            continue
        # the content in the name: two downloads with one name are both kept, the same file is copied once
        tag = hashlib.sha1(p.read_bytes()).hexdigest()[:8]
        shutil.copy2(p, d / f'{p.stem}-{tag}{p.suffix.lower()}')
    rows, info = load(ctx['kdir'], kr.norm)
    if not info:
        raise kr.Skip(f'no Wordstat results yet: they go in {d}')
    left = _missing(ctx['kdir'], kr.norm, rows)
    return {'market': ctx['mid'], 'files': info, 'searches': len(rows),
            'top': sorted(rows.values(), key=lambda r: -r['avg_monthly_searches'])[:10],
            'phrases_missing': left, 'old_files': [i['file'] for i in info if i['age_days'] > OLD_DAYS],
            'next': 'Get the missing phrases (or go on without them if Wordstat had no results), then '
                    'keyword_expand.' if left else 'keyword_expand'}


def _html(hotel, phrases, d):
    e = html.escape
    rows = ''.join(
        f'<tr><td><input type="checkbox" aria-label="Done: {e(p["english"])}"></td>'
        f'<td><b lang="ru">{e(p["phrase"])}</b><br>{e(p["english"])}'
        + (f'<br><small>{e(p["why"])}</small>' if p['why'] else '') +
        f'</td><td><a href="{e(link(p["phrase"]))}" target="_blank" rel="noopener">Open in Wordstat</a></td></tr>'
        for p in phrases)
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wordstat guide: {e(hotel)}</title><style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;color:#1c2530;background:#fff}}
h1{{font-size:1.5rem;color:#12355b}}li{{margin:.4rem 0}}table{{width:100%;border-collapse:collapse;margin:1rem 0}}
td{{padding:.6rem;border-top:1px solid #d5dce4;vertical-align:top}}small{{color:#526070}}
code{{background:#eef2f6;padding:.1rem .3rem;overflow-wrap:anywhere}}
</style></head><body>
<h1>Russian keyword downloads for {e(hotel)}</h1>
<p>Wordstat is Yandex's free tool that shows what people in Russia search for. You do not need to read Russian or
choose any words: download one file for each of the {len(phrases)} phrases below.</p>
<ol>
<li>Sign in at <a href="https://wordstat.yandex.ru/" target="_blank" rel="noopener">wordstat.yandex.ru</a> with a
Yandex account (free). For English, press <b>EN</b> at the bottom of the page.</li>
<li>Press <b>Open in Wordstat</b> on the first phrase.</li>
<li>Check that the box above the list says <b>Russia</b> (<span lang="ru">Россия</span>).</li>
<li>Press the red <b>Download</b> button (<span lang="ru">Скачать</span>) and choose CSV or XLSX.</li>
<li>Do the same for every phrase. File names do not matter.</li>
<li>Move the files to this folder, then tell Claude "the Wordstat files are ready":<br><code>{e(str(d))}</code></li>
</ol>
<table>{rows}</table>
<p><b>No results for a phrase?</b> Skip it and tell Claude which one.<br>
<b>Download does not work?</b> Copy the list of searches, paste it into a text file and save it in the same folder.</p>
</body></html>'''
