"""Google review replies for a hotel's Business Profile, drafted by Claude and sent only after the user approves.

  pending(group_dir, slug, location, since_days, stars)   reviews that need a reply, written as a drafts file
                                                   (<hotel dir>/gbp/reviews/<date>/review-replies-<date>.json / .md)
                                                   for Claude to fill: one "reply" per review, in the review's language
  propose_replies(file)                            check_drafts, then the gbp_write proposals: one for the replies
                                                   the user can approve together, one apart for those flagged
                                                   needs_manager (never part of an approval of "all")
  check_drafts(file)                               lint every reply (problems block sending) and, when clean, the
                                                   `changes` dict for gbp_propose ({"review_replies": [...]})
  lint_reply(reply, review, ...)                   the checks for one reply

Needs a reply: no reply yet, or the guest edited the review after the hotel replied. since_days > 0 keeps only reviews
written or edited in the last since_days days. Sending is gbp_write's two steps: propose (change id) -> the user
approves that id -> apply. Nothing here sends anything.
"""
import json
import re
from datetime import date, timedelta

from . import copylint, gbp, group as grp, paths
from .gbp_write import DEAL

REPLY_MAX_CHARS = 600            # Google allows 4096; a reply guests read is 2-4 sentences (content-writing.md)
COMPLAINT_MAX_STARS = 2          # 1-2 stars: apology + offline contact required, shown to the user first
MIXED_STARS = 3                  # 3 stars: apology / contact recommended (warning)
NAME_MAX_USES = 1                # the hotel name at most once (keyword stuffing)
ANON_NAMES = {'a google user', 'google user', 'anonymous', ''}

LATIN = re.compile(r'[A-Za-zÀ-ɏ]')
LETTER = re.compile(r'[^\W\d_]')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
PHONE = re.compile(r'(?<![\w/])\+?\d[\d\s().-]{6,}\d(?![\w/])')
URL = re.compile(r'https?://|\bwww\.|(?<![@\w.-])[\w-]+\.(?:com|ae|net|org|info|hotel)\b', re.I)
# gbp_write.DEAL (Google's hotel posts policy) catches offers and deals; this adds codes, vouchers and upgrades
OFFER = re.compile(r'\b(?:coupon|voucher|discount\w*|promo\w*|(?<!dress )code|free (?:night|stay)|'
                   r'(?:free|complimentary|room) upgrades?|upgrade you|special (?:rate|price)|best (?:rate|price))\b|'
                   r'كوبون|قسيمة|رمز|ترقية مجانية', re.I)
MONTH = (r'(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|'
         r'oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)')
BOOKING_DETAIL = re.compile(
    r'\b(?:booking|reservation|confirmation|folio|invoice|res)\s*(?:no\.?|number|#|id|ref(?:erence)?)\s*[:#]?\s*'
    r'[A-Z0-9-]*\d[A-Z0-9-]*|\broom\s*(?:no\.?|number|#)?\s*\d{2,5}\b|\b(?:credit card|card ending|passport|'
    r'emirates id|visa number)\b|\b\d{1,2}(?:st|nd|rd|th)?\s+' + MONTH + r'\b|\b' + MONTH + r'\s+\d{1,2}(?:st|nd|rd|th)?\b|'
    r'رقم الحجز|رقم الغرفة|بطاقة الائتمان|جواز السفر', re.I)
ARGUE = re.compile(r"\b(?:not true|untrue|you are wrong|you're wrong|false (?:claim|review)|you failed to|you should "
                   r"have|you did not (?:read|follow)|contrary to (?:what you|your)|as you were (?:told|informed)|"
                   r"that is incorrect|your claim|fake review|our records show|our records indicate)\b|"
                   r'غير صحيح|ادعاء', re.I)
APOLOGY = re.compile(r'\b(?:sorry|apolog\w*|regret)\b|نعتذر|نأسف|آسف|اعتذار|عذرا|عذراً|'
                     r'извин\w*|сожале\w*|прости\w*|просим прощения|'
                     r'\b(?:bedauer\w*|entschuldig\w*|tut (?:uns|mir) (?:sehr )?leid|leider)\b|'
                     r'\b(?:scus\w*|dispiac\w*|rammaric\w*)\b|\b(?:désolé\w*|excuses|regrett\w*)\b|'
                     r'\b(?:przepr\w*|przykro)\b|\b(?:lo sentimos|disculp\w*|lamentamos)\b', re.I)
REPLY_TELLS = re.compile(r'\bdear (?:valued )?guest\b|\bvalued guest\b|\bwe are (?:thrilled|delighted|elated)\b|'
                         r'\brest assured\b|\byour feedback is (?:invaluable|greatly appreciated|important to us)\b|'
                         r'\bwe strive\b|\bthank you for choosing\b|\bwe take (?:your )?feedback seriously\b|'
                         r'\bplease do not hesitate\b|\bdon\'t hesitate\b|\bat your earliest convenience\b|'
                         r'\bwe pride ourselves\b|\bwonderful (?:experience|stay) with us\b', re.I)
STUFF = re.compile(r'\b(?:best|top|cheap|luxury|affordable|budget)\s+(?:\w+\s+)?hotels?\s+(?:in|near)\b|'
                   r'\bhotels?\s+(?:in|near)\s+\w+', re.I)
RULES = [
    "One reply per review, in the review's language (\"language\"), written natively, not translated from an "
    "English draft. A stars-only review: the profile's language. Arabic follows the guest: Egyptian or Gulf phrasing "
    '("dialect"); German and Russian: formal (Sie / Вы) unless the guest wrote informally ("register").',
    'Hotel voice (references/content-writing.md, <hotel dir>/voice.md): 2-4 plain sentences, no stock openings, '
    'no AI tells ("valued guest", "rest assured", "we strive").',
    'Thank the guest by first name only, and only when the review shows one (first_name); never the surname.',
    'Answer the specific point the guest made (what they liked, what went wrong).',
    'No prices, offers, discounts, upgrades or codes; no links; no personal data or booking details (booking or '
    'room numbers, stay dates, payment).',
    'Never argue or correct the guest. A complaint (1-2 stars) gets an apology and an offline contact: only the '
    'hotel email / phone listed under "contacts" (confirmed facts), nothing else.',
    f'At most {REPLY_MAX_CHARS} characters; the hotel name at most once; no "hotel in <city>" phrases.',
    'Facts only from the site, hotel-facts.json or the booking engine; no [CONFIRM] left in a reply.',
    'Specific to what the guest said: name the room, outlet or staff member they praised. The hotel name at most '
    'once; at most one natural keyword (a room type or a landmark the guest mentioned).',
    "End every reply with the hotel's sign-off (\"signoff\") when there is one.",
    'An edited review (the guest changed it after the hotel replied): a new reply that thanks them for the update.',
    '"needs_manager": safety, health, theft, discrimination, staff misconduct or a legal threat. The hotel manager '
    'sees it first; it is proposed apart and never sent with an approval of "all". Set it yourself when you see one '
    'the check missed.',
    'Set "skip": true on a review the user doesn\'t want answered now.',
]


# ---------------------------------------------------------------- reading reviews

def _split_comment(c):
    """(original, google_translation). Google writes "(Translated by Google) ... (Original) ..." or the reverse."""
    c = (c or '').strip()
    if '(Original)' in c:
        before, after = c.split('(Original)', 1)
        return after.strip(), before.replace('(Translated by Google)', '').strip()
    if '(Translated by Google)' in c:
        before, after = c.split('(Translated by Google)', 1)
        return before.strip(), after.strip()
    return c, ''


WORDS = {   # frequent words in reviews, per language (Latin script), for telling the languages apart
    'en': 'the and was were very with for this that but not our we they room staff great good nice clean stay stayed '
          'would will again friendly helpful breakfast pool location is are it of to in had have my thank thanks',
    'de': 'der die das und ist war sehr nicht mit für ein eine wir sie zimmer personal frühstück sauber gut schön '
          'freundlich auch aber leider es zu im am den dem des sind waren uns ich hatten danke',
    'it': 'il lo la gli le e è era molto non con per un una che di del della camera personale colazione pulito bello '
          'gentile anche ma siamo stati ottimo grazie',
    'pl': 'i w na z się jest był była było bardzo nie dla to że do pokój obsługa śniadanie czysto miła polecam jak ale '
          'hotel jest',
    'fr': 'le la les et est était très pas avec pour un une nous chambre personnel propre bien gentil aussi mais séjour '
          'de du des merci accueil',
    'es': 'el la los las y es era muy no con para un una nosotros habitación personal desayuno limpio bueno amable '
          'también pero de del que gracias',
    'nl': 'de het een en is was erg zeer niet met voor wij kamer personeel ontbijt schoon goed vriendelijk ook maar',
    'cs': 'a je byl byla bylo velmi ne s pro na pokoj personál snídaně čisto hezky příjemný také ale jsme',
    'tr': 've bir çok bu otel oda personel kahvaltı temiz güzel ama için ile değil iyi',
    'pt': 'o a os as e é era muito não com para um uma nós quarto pessoal limpo bom simpático também mas do da',
}
WORDS = {k: set(v.split()) for k, v in WORDS.items()}
MARKS = {'de': 'ßäöü', 'pl': 'ąęłśźżń', 'cs': 'řůěč', 'tr': 'ğşı', 'es': 'ñ¿¡', 'pt': 'ãõ', 'fr': 'êœçù', 'it': 'ò'}
SCRIPT_LANG = {'arabic': 'ar', 'greek': 'el', 'hebrew': 'he', 'hangul': 'ko', 'thai': 'th', 'devanagari': 'hi'}


def language(text):
    """The language of a review or reply: 'ar', 'ru', 'uk', 'kk', 'de', 'it', 'pl', 'fr', 'es', 'nl', 'cs', 'tr', 'pt',
    'en' (also the fallback for short Latin text and a stars-only review) or 'other'."""
    from .keyword_research import script_of
    t = text or ''
    letters = LETTER.findall(t)
    if not letters:
        return 'en'
    if len(copylint.ARABIC.findall(t)) / len(letters) >= 0.4:
        return 'ar'
    script = script_of(t)
    if script == 'cyrillic':
        if re.search('[әғқңөұүһ]', t, re.I):
            return 'kk'
        return 'uk' if re.search('[іїєґ]', t, re.I) else 'ru'
    if script in SCRIPT_LANG:
        return SCRIPT_LANG[script]
    if script != 'latin' or len(LATIN.findall(t)) / len(letters) < 0.6:
        return 'other'
    words = re.findall(r"[^\W\d_]+", t.lower())
    score = {k: sum(w in v for w in words) for k, v in WORDS.items()}
    low = t.lower()
    for k, chars in MARKS.items():
        score[k] += 2 * sum(ch in low for ch in chars)
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    (best, a), (_, b) = ranked[0], ranked[1]
    return best if a >= 2 and a > b else 'en'


DIALECT = {
    'egyptian': re.compile(r'(?<!\w)(?:كده|اوي|أوي|قوي|عايز|عايزين|بتاع|بتاعة|ازاي|إزاي|مش|خالص|ده|دي|دول|برضه|كويس|'
                           r'حلو اوي|ماشي|يعني|احنا|حاجه|حاجة|اوى|جميله اوي)(?!\w)'),
    'gulf': re.compile(r'(?<!\w)(?:وايد|زين|شلون|حيل|ابي|أبي|يبي|نبي|مب|هالفندق|عساكم|الحين|شي|واجد|يعطيكم العافية|'
                       r'ترى|ابد|أبد)(?!\w)'),
}
INFORMAL = {'de': re.compile(r'(?<!\w)(?:du|dich|dir|dein\w*|euch|euer\w*)(?!\w)', re.I),
            'ru': re.compile(r'(?<!\w)(?:ты|тебя|тебе|тобой|твой|твоя|твоё|твое|твои)(?!\w)', re.I)}
FORMAL = {'de': re.compile(r'(?<!\w)(?:Sie|Ihnen|Ihr\w*)(?!\w)'),
          'ru': re.compile(r'(?<!\w)(?:Вы|Вас|Вам|Ваш\w*|вы|вас|вам|ваш\w*)(?!\w)')}
UPDATE_WORDS = {
    'en': re.compile(r'\b(?:updat\w*|edit\w*|follow(?:ing)?[- ]up|second look|revis\w*|changed your review|again)\b', re.I),
    'ar': re.compile(r'تحديث|تعديل|حدّثت|حدثت|عدّلت|عدلت|مراجعتك الجديدة|تقييمك الجديد|مرة أخرى'),
    'ru': re.compile(r'обнов\w*|измен\w*|дополн\w*|снова|ещё раз|еще раз', re.I),
    'de': re.compile(r'aktualisier\w*|überarbeit\w*|geändert\w*|ergänz\w*|erneut|nochmals', re.I),
    'it': re.compile(r'aggiorn\w*|modific\w*|di nuovo', re.I),
    'fr': re.compile(r'mis(?:e)? à jour|modifi\w*|à nouveau', re.I),
}
# 1-2 star reviews the hotel's manager must see before anything is posted
MANAGER = [
    ('safety', re.compile(r'\b(?:unsafe|danger\w*|fire|injur\w*|accident|slipped|fell (?:down|over)|assault\w*|attack\w*|'
                          r'electric shock)\b|خطر|حريق|إصابة|اعتداء|опасн\w*|пожар\w*|травм\w*|нападен\w*|'
                          r'gefährlich|verletz\w*|unfall|überfall\w*', re.I)),
    ('health', re.compile(r'\b(?:food poisoning|poison\w*|sick|ill(?:ness)?|vomit\w*|diarrh\w*|bed ?bugs?|cockroach\w*|'
                          r'mou?ld|allergic|hospital|doctor)\b|تسمم|مريض|صراصير|صرصور|بق الفراش|مستشفى|'
                          r'отравл\w*|клоп\w*|тарака\w*|больниц\w*|плесен\w*|врач\w*|'
                          r'lebensmittelvergiftung|krank\w*|bettwanze\w*|kakerlake\w*|schimmel|krankenhaus|arzt', re.I)),
    ('theft', re.compile(r'\b(?:stole|stolen|theft|thief|robbed|missing (?:money|cash|jewel\w*|wallet|phone|items?))\b|'
                         r'سرق|سرقة|مسروق|украл\w*|краж\w*|пропал\w*|gestohlen|diebstahl|bestohlen', re.I)),
    ('discrimination', re.compile(r'\b(?:racis\w*|discriminat\w*|sexis\w*|homophob\w*)\b|عنصري\w*|تمييز|'
                                  r'расизм\w*|расист\w*|дискриминац\w*|rassis\w*|diskriminier\w*', re.I)),
    ('staff misconduct', re.compile(r'\b(?:harass\w*|sexual\w*|touched me|abusive|aggressive|shouted at|threaten\w*|'
                                    r'insult\w*|drunk)\b|تحرش|إهانة|شتم|هددني|домогал\w*|оскорб\w*|угрож\w*|'
                                    r'belästig\w*|beleidig\w*|bedroht\w*', re.I)),
    ('legal threat', re.compile(r'\b(?:lawyer|attorney|sue|suing|legal action|court|police|consumer protection)\b|'
                                r'محامي|قضية|شرطة|محكمة|حماية المستهلك|адвокат\w*|суд\b|полици\w*|роспотребнадзор|'
                                r'anwalt|polizei|gericht|verklagen', re.I)),
]


def dialect(text):
    """'egyptian', 'gulf' or '' (Modern Standard / unclear) for an Arabic review."""
    hits = {k: len(rx.findall(text or '')) for k, rx in DIALECT.items()}
    best = max(hits, key=hits.get)
    return best if hits[best] and hits[best] > min(hits.values()) else ''


def register(text, lang):
    """'informal' when a German or Russian guest wrote with du / ты, else 'formal' ('' for other languages)."""
    if lang not in INFORMAL:
        return ''
    return 'informal' if INFORMAL[lang].search(text or '') else 'formal'


# Phrases that read like a manager topic but aren't: a tennis court is not a court case.
NOT_MANAGER = re.compile(r'\b(?:tennis|basketball|volleyball|padel|squash|badminton|food|sports?|football)\s+courts?\b|'
                         r'\bcourtyard|\b(?:sick|ill) of\b|\bfire ?(?:place|pit|show|works?)\b|\bpolice station nearby\b',
                         re.I)


def manager_reasons(*texts):
    """Why a review needs the hotel manager (safety, health, theft, discrimination, staff misconduct, legal threats).
    Reads Google's translation too, so a review in any language is covered."""
    t = NOT_MANAGER.sub(' ', ' '.join(x or '' for x in texts))
    return [name for name, rx in MANAGER if rx.search(t)]


def _first_name(reviewer):
    name = str((reviewer or {}).get('displayName') or '').strip()
    if (reviewer or {}).get('isAnonymous') or name.lower() in ANON_NAMES:
        return '', name
    first = name.split()[0] if name.split() else ''
    # initials ("J.") or a handle with digits is not a name to thank someone by
    return ('' if len(first.rstrip('.')) < 2 or re.search(r'\d', first) else first.title()), name


def _row(r, profile_lang='en'):
    reply = r.get('reviewReply') or {}
    original, translated = _split_comment(r.get('comment'))
    first, display = _first_name(r.get('reviewer'))
    stars = gbp.STARS.get(r.get('starRating'))
    lang = language(original) if LETTER.search(original) else (profile_lang or 'en')
    low = bool(stars and stars <= COMPLAINT_MAX_STARS)
    why_manager = manager_reasons(original, translated)
    return {'review_id': r.get('reviewId', ''), 'stars': stars, 'date': (r.get('createTime') or '')[:10],
            'updated': (r.get('updateTime') or '')[:10], 'reviewer': display, 'first_name': first,
            'language': lang, 'stars_only': not LETTER.search(original),
            'dialect': dialect(original) if lang == 'ar' else '', 'register': register(original, lang),
            'comment': original[:2000], 'comment_translated': translated[:2000],
            'existing_reply': (reply.get('comment') or '')[:2000], 'existing_reply_date': (reply.get('updateTime') or '')[:10],
            'check_with_user_first': low or bool(why_manager),
            'needs_manager': bool(why_manager), 'manager_reasons': why_manager, 'reply': ''}


def parse_stars(stars):
    """"1-2", "5", "1,2", [1, 2] or "" -> a set of star counts (empty = all)."""
    if not stars:
        return set()
    if isinstance(stars, (list, tuple, set)):
        return {int(x) for x in stars}
    out = set()
    for part in str(stars).replace(' ', '').split(','):
        a, _, b = part.partition('-')
        out |= set(range(int(a), int(b or a) + 1))
    if not out <= {1, 2, 3, 4, 5}:
        raise ValueError('stars are 1 to 5, e.g. "1-2" or "5"')
    return out


def select_pending(raw, since_days=0, today=None, stars=None, profile_lang='en'):
    """Reviews (raw v4 review objects) that need a reply, newest first. stars: e.g. "1-2" keeps only those."""
    today = today or date.today()
    cutoff = (today - timedelta(days=int(since_days))).isoformat() if since_days else ''
    want = parse_stars(stars)
    out = []
    for r in raw:
        reply = r.get('reviewReply') or {}
        if not (reply.get('comment') or '').strip():
            why = 'no reply'
        elif (r.get('updateTime') or '')[:10] > (reply.get('updateTime') or '~')[:10]:   # a later day, not the reply's own bump
            why = 'the guest edited the review after the reply'
        else:
            continue
        if cutoff and max((r.get('createTime') or '')[:10], (r.get('updateTime') or '')[:10]) < cutoff:
            continue
        if want and gbp.STARS.get(r.get('starRating')) not in want:
            continue
        out.append(dict(_row(r, profile_lang), reason=why, edited=why.startswith('the guest edited')))
    out.sort(key=lambda x: max(x['date'], x['updated']), reverse=True)
    return out


def _fetch(account, location, limit=200):
    """Raw reviews from the Google My Business API (v4), newest first."""
    url = f'{gbp.V4}/{account}/{location}/reviews'
    params, out = {'pageSize': 50, 'orderBy': 'updateTime desc'}, []
    while len(out) < limit:
        data = gbp._get(url, params)
        out += data.get('reviews', [])
        if not data.get('nextPageToken'):
            break
        params['pageToken'] = data['nextPageToken']
    return out[:limit]


# ---------------------------------------------------------------- hotel context

def contacts(facts_file, extra=''):
    """Email addresses and phone numbers in confirmed facts (hotel-facts.json), plus the hotel's review_contact from
    site.json (extra): the only contacts a reply may give."""
    f = paths.resolve(facts_file) if facts_file else None
    ex_emails = EMAIL.findall(extra or '')
    ex_phones = [p.strip() for p in PHONE.findall(extra or '')]
    if not f or not f.exists():
        return {'email': ex_emails, 'phone': ex_phones}
    from .facts import is_confirmed_source
    try:
        rows = json.loads(f.read_text(encoding='utf-8')).get('facts', [])
    except ValueError:
        rows = []
    emails, phones = [], []
    for x in rows:
        if x.get('superseded') or not is_confirmed_source(x.get('source', '')):
            continue
        text = str(x.get('fact', ''))
        emails += [e for e in EMAIL.findall(text) if e not in emails]
        if re.search(r'phone|tel\b|telephone|call|whatsapp|mobile|هاتف|واتساب', text, re.I):
            phones += [p.strip() for p in PHONE.findall(text) if p.strip() not in phones]
    return {'email': ex_emails + [e for e in emails if e not in ex_emails],
            'phone': ex_phones + [p for p in phones if p not in ex_phones]}


def _digits(s):
    d = re.sub(r'\D', '', s or '')
    return d[-9:]


def _hotel(group_dir, slug):
    reg = grp.load(group_dir)
    if not reg:
        raise FileNotFoundError(f'no site.json in {group_dir}')
    h = next((x for x in reg['hotels'] if x['slug'] == slug), None)
    if not h:
        raise LookupError(f'no hotel "{slug}" in {group_dir}')
    return reg, h, grp.hotel_dir(group_dir, slug, reg)


# ---------------------------------------------------------------- lint

def lint_reply(reply, review, hotel_name='', city='', contact=None, signoff='', keywords=()):
    """{'problems': [...], 'warnings': [...]} for one reply. Problems block sending. signoff: the hotel's
    review_signoff (site.json), which the reply must end with; keywords: the hotel's keywords (at most one used)."""
    contact = contact or {'email': [], 'phone': []}
    rid = review.get('review_id', '?')
    who = f"review {rid} ({review.get('stars') or '?'}★)"
    text = (reply or '').strip()
    probs, warns = [], []
    if not text:
        return {'problems': [f'{who}: no reply written (write one, or set "skip": true)'], 'warnings': []}
    if len(text) > REPLY_MAX_CHARS:
        probs.append(f'{who}: reply is {len(text)} characters (max {REPLY_MAX_CHARS}): cut it to 2-4 sentences')
    if '[CONFIRM' in text:
        probs.append(f'{who}: [CONFIRM] left in the reply: only confirmed facts go to Google')
    # language: the review's own (a stars-only review: the profile's language)
    from .languages import NAMES
    want = review.get('language') or 'en'
    body = text[:-len(signoff.strip())].strip() if signoff and text.rstrip().endswith(signoff.strip()) else text
    got = language(body)
    name = lambda c: NAMES.get(c, c)
    if want == 'other':
        warns.append(f"{who}: the review's language could not be told; the reply is in {name(got)}: check with the "
                     'user')
    elif got != want:
        probs.append(f'{who}: the review is in {name(want)}; write the reply in {name(want)} (natively, not a '
                     f'translation); it reads as {name(got)}')
    if want == 'ar' and review.get('dialect'):
        other = 'gulf' if review['dialect'] == 'egyptian' else 'egyptian'
        if DIALECT[other].search(body) and not DIALECT[review['dialect']].search(body):
            warns.append(f"{who}: the guest wrote {review['dialect'].title()} Arabic; the reply reads {other.title()}")
    if want in INFORMAL and (review.get('register') or 'formal') == 'formal':
        m = INFORMAL[want].search(body)
        if m:
            probs.append(f'{who}: "{m.group(0)}" is informal; the guest wrote formally: use '
                         + ('Sie / Ihnen' if want == 'de' else 'Вы / Вас'))
        elif not FORMAL[want].search(body):
            warns.append(f'{who}: address the guest formally (' + ('Sie / Ihnen' if want == 'de' else 'Вы / Вас') + ')')
    if signoff and not text.rstrip().endswith(signoff.strip()):
        probs.append(f"{who}: end the reply with the hotel's sign-off \"{signoff}\"")
    if review.get('edited') or str(review.get('reason', '')).startswith('the guest edited'):
        rx = UPDATE_WORDS.get(want)
        if rx and not rx.search(body):
            probs.append(f'{who}: the guest updated the review after the hotel replied: acknowledge the update '
                         '(e.g. "thank you for updating your review")')
    # prices, offers, links
    for rx, what in ((copylint.PRICE, 'a price'), (DEAL, 'an offer / deal'), (OFFER, 'a discount / code / upgrade'),
                     (URL, 'a link')):
        m = rx.search(text)
        if m:
            probs.append(f'{who}: {what} in the reply "{m.group(0).strip()}": replies never carry prices, offers or '
                         'links')
    # personal data and booking details
    m = BOOKING_DETAIL.search(text)
    if m:
        probs.append(f'{who}: booking or personal detail "{m.group(0).strip()}" in the reply (no booking / room '
                     'numbers, stay dates or payment details in public)')
    first = (review.get('first_name') or '').strip()
    display = (review.get('reviewer') or '').strip()
    for tok in display.split()[1:]:
        tok = tok.strip('.,')
        if len(tok) >= 2 and re.search(r'(?<![\w])' + re.escape(tok) + r'(?![\w])', text, re.I):
            probs.append(f'{who}: the guest\'s surname "{tok}" in the reply: first name only')
    if not first and display and display.split() and display.lower() not in ANON_NAMES:
        tok = display.split()[0]
        if len(tok) >= 2 and re.search(r'(?<![\w])' + re.escape(tok) + r'(?![\w])', text, re.I) and \
                tok.lower() not in (hotel_name or '').lower():
            warns.append(f'{who}: "{tok}" is not a usable first name (initials / handle): thank without a name')
    allowed_emails = {e.lower() for e in contact.get('email', [])}
    allowed_phones = {_digits(p) for p in contact.get('phone', [])}
    used_contact = False
    for e in EMAIL.findall(text):
        if e.lower() in allowed_emails:
            used_contact = True
        else:
            probs.append(f'{who}: email "{e}" is not a confirmed hotel contact (hotel-facts.json): use a confirmed '
                         'one or none')
    for p in PHONE.findall(text):
        if _digits(p) in allowed_phones:
            used_contact = True
        else:
            probs.append(f'{who}: phone "{p.strip()}" is not a confirmed hotel contact (hotel-facts.json)')
    # tone
    m = ARGUE.search(text)
    if m:
        probs.append(f'{who}: "{m.group(0)}" argues with the guest: acknowledge, apologise, take it offline')
    stars = review.get('stars') or 5
    if stars <= COMPLAINT_MAX_STARS:
        if not APOLOGY.search(text):
            probs.append(f'{who}: a complaint needs an apology')
        if not (contact.get('email') or contact.get('phone')):
            probs.append(f'{who}: a complaint needs an offline contact, and hotel-facts.json has no confirmed hotel '
                         'email or phone: add one (add_facts) first')
        elif not used_contact:
            probs.append(f'{who}: a complaint needs an offline contact: give the confirmed '
                         + ' or '.join((contact.get('email') or [])[:1] + (contact.get('phone') or [])[:1]))
    elif stars == MIXED_STARS and not (APOLOGY.search(text) or used_contact):
        warns.append(f'{who}: a 3-star review usually names a problem: apologise for it or offer a contact')
    # keyword stuffing
    if hotel_name and len(hotel_name) > 3:
        uses = len(re.findall(re.escape(hotel_name), text, re.I))
        if uses > NAME_MAX_USES:
            probs.append(f'{who}: the hotel name is used {uses} times (once at most: keyword stuffing)')
    m = STUFF.search(text)
    if m:
        probs.append(f'{who}: "{m.group(0)}" reads as keyword stuffing: write to the guest, not to Google')
    if city and len(city) > 2 and len(re.findall(r'(?<![\w])' + re.escape(city) + r'(?![\w])', text, re.I)) > 1:
        probs.append(f'{who}: "{city}" is used more than once (keyword stuffing)')
    # house style: our copy lint (stock openings, em dashes, superlatives, AI tells, invisible characters)
    rep = copylint.report_units([{'kind': 'copy', 'text': text, 'where': who}], hotel_name)
    probs += rep['problems']
    warns += [w for w in rep['warnings'] if 'will date' not in w]
    for m in REPLY_TELLS.finditer(text):
        probs.append(f'{who}: canned phrase "{m.group(0)}" (an AI / template tell): say it the way the hotel would')
    if first and not re.search(re.escape(first), text, re.I) and stars > COMPLAINT_MAX_STARS:
        warns.append(f'{who}: the guest signed as {first}: thank them by first name')
    used = sorted({k for k in (str(x).strip() for x in keywords) if len(k) > 3 and
                   (not hotel_name or k.lower() != hotel_name.lower()) and
                   re.search(r'(?<!\w)' + re.escape(k) + r'(?!\w)', body, re.I)})
    if len(used) > 1:
        probs.append(f'{who}: {len(used)} keywords ({", ".join(used[:4])}): one natural keyword at most')
    return {'problems': probs, 'warnings': warns}


# ---------------------------------------------------------------- the two calls

def _profile_lang(location_obj, reg):
    code = (location_obj or {}).get('languageCode') or ''
    return code.split('-')[0].lower() or (reg.get('languages') or {}).get('default') or 'en'


def _hotel_keywords(hdir, lang, limit=12):
    """The hotel's keywords in one language (keyword-map.csv), for the "one keyword at most" rule."""
    try:
        from .onpage.context import _map_rows
        rows = [r for r in _map_rows(hdir) if r.get('lang') == lang]
    except Exception:  # noqa: BLE001 - no keyword map yet
        return []
    rows.sort(key=lambda r: -float(r.get('score') or 0))
    return list(dict.fromkeys(r['keyword'] for r in rows))[:limit]


def drafts_dir(hdir, today=None):
    return hdir / 'gbp' / 'reviews' / (today or date.today()).isoformat()


def write_drafts(hdir, hotel, location, account, rows, facts_file, since_days=0, today=None, profile_lang='en',
                 stars=''):
    today = today or date.today()
    out = drafts_dir(hdir, today)
    out.mkdir(parents=True, exist_ok=True)
    f = out / f'review-replies-{today.isoformat()}.json'
    voice = hdir / 'voice.md'
    signoff = (hotel.get('review_signoff') or '').strip()
    doc = {'hotel': hotel.get('name', ''), 'slug': hotel.get('slug', ''), 'city': hotel.get('city', ''),
           'hotel_dir': str(hdir), 'location': location, 'account': account, 'created': today.isoformat(),
           'since_days': since_days, 'stars': stars, 'profile_language': profile_lang,
           'facts_file': str(facts_file), 'voice_file': str(voice) if voice.exists() else '',
           'signoff': signoff, 'review_contact': hotel.get('review_contact', ''),
           'contacts': contacts(facts_file, hotel.get('review_contact', '')),
           'keywords': _hotel_keywords(hdir, profile_lang), 'max_chars': REPLY_MAX_CHARS, 'rules': RULES,
           'how_to_fill': 'Write each "reply" (or set "skip": true), then gbp_review_drafts_check(<this file>).',
           'replies': rows}
    f.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding='utf-8')
    L = [f"# Review replies to write: {doc['hotel']} ({today.isoformat()})", '',
         f"{len(rows)} review(s) need a reply. Write each reply in the JSON file ({f.name}); this page is for reading.",
         '', f"Confirmed contacts for complaints: {', '.join(doc['contacts']['email'] + doc['contacts']['phone']) or 'none (add one with add_facts)'}",
         f"Sign-off: {signoff or 'none set (site.json review_signoff)'}",
         '', '## Rules', *[f'- {r}' for r in RULES], '']
    for r in sorted(rows, key=lambda r: (not r['needs_manager'], not r['check_with_user_first'])):
        L += [f"## {r['stars'] or '?'}★ · {r['date']} · {r['reviewer'] or 'anonymous'} · {r['language'].upper()}"
              + (f" ({r['dialect']})" if r.get('dialect') else '')
              + (' · NEEDS THE MANAGER: ' + ', '.join(r['manager_reasons']) if r['needs_manager'] else '')
              + (' · SHOW THE USER FIRST' if r['check_with_user_first'] else ''), '',
              f"Review {r['review_id']} ({r['reason']})", '', f"> {r['comment'] or '(stars only, no text)'}"]
        if r['comment_translated']:
            L += ['', f"Google's translation: {r['comment_translated']}"]
        if r['existing_reply']:
            L += ['', f"Current reply ({r['existing_reply_date']}): {r['existing_reply']}"]
        L.append('')
    f.with_suffix('.md').write_text('\n'.join(L), encoding='utf-8')
    return f


def _locate(group_dir, slug, location=''):
    """(account, "locations/<id>", location object) of a hotel's linked profile."""
    reg = grp.load(group_dir)
    h = next((x for x in (reg or {}).get('hotels', []) if x['slug'] == slug), {})
    loc = location or h.get('gbp_location') or ''
    loc = gbp.resolve_hotel(group_dir, slug, loc)
    linked = gbp.hotel_location(group_dir, slug)
    account = linked.get('account') if linked.get('location') == loc and linked.get('account') else ''
    if account:
        obj = gbp._get(f'{gbp.INFO}/{loc}', {'readMask': 'name,title,languageCode'})
        return account, loc, obj
    account, found = gbp._find(loc)
    return account, found['name'], found


def pending(group_dir, slug, location='', since_days=0, limit=200, stars=''):
    """Reviews that need a reply, as a drafts file for Claude to fill. Read-only on Google's side.
    stars: "1-2", "5"... to keep only those reviews."""
    ok, why = gbp.configured()
    if not ok:
        return {'checked': False, 'reason': why}
    try:
        reg, hotel, hdir = _hotel(group_dir, slug)
        account, loc, obj = _locate(group_dir, slug, location)
        raw = _fetch(account, loc, limit)
        want = parse_stars(stars)
    except (gbp.GbpError, FileNotFoundError, LookupError, ValueError) as e:
        return {'checked': False, 'reason': str(e)}
    except Exception as e:  # noqa: BLE001 - sign-in failures etc. as a readable reason
        return {'checked': False, 'reason': f'{type(e).__name__}: {str(e)[:400]}'}
    plang = _profile_lang(obj, reg)
    rows = select_pending(raw, since_days, stars=want, profile_lang=plang)
    facts_file = hdir / 'hotel-facts.json'
    f = write_drafts(hdir, hotel, loc, account, rows, facts_file, since_days, profile_lang=plang, stars=stars)
    low = [r for r in rows if r['check_with_user_first']]
    from collections import Counter
    return {'checked': True, 'location': loc, 'fetched': len(raw), 'pending': len(rows), 'low_star': len(low),
            'needs_manager': [{'review_id': r['review_id'], 'stars': r['stars'], 'why': r['manager_reasons']}
                              for r in rows if r['needs_manager']],
            'by_language': dict(Counter(r['language'] for r in rows)), 'profile_language': plang,
            'signoff': hotel.get('review_signoff', ''),
            'drafts_file': str(f), 'md_file': str(f.with_suffix('.md')),
            'contacts': contacts(facts_file, hotel.get('review_contact', '')),
            'reviews': [{k: (v[:200] if isinstance(v, str) else v) for k, v in r.items()
                         if k in ('review_id', 'stars', 'date', 'first_name', 'language', 'dialect', 'register',
                                  'comment', 'reason', 'check_with_user_first', 'needs_manager')} for r in rows[:40]],
            'next': ('Show the user the 1-2 star reviews first, and any needs_manager ones (the hotel manager must see '
                     'those). Write each "reply" in the drafts file in the review\'s own language, signed off with '
                     'the hotel\'s sign-off, then gbp_review_drafts_check(drafts_file).') if rows
            else 'No review needs a reply.'}


# ---------------------------------------------------------------- the review sheet (Excel)
#
# The replies the plugin wrote, in a sheet the user or the hotel can read and edit before anything is posted:
# <hotel dir>/gbp/reviews/<date>/NN - <Hotel> Review Replies (<d Mon>).xlsx. Grey cells are the review; yellow cells
# ("Final reply", "Send?", "Notes") are theirs. read_sheet() / import_sheet() take the rows marked "Yes", lint the
# final reply again and give the gbp_propose changes; that is what gets posted (after the user approves the change id).

SHEET_TITLE = 'Review Replies'
COLS = [('review_id', 'Review ID', 14), ('date', 'Date', 11), ('stars', 'Stars', 7), ('reviewer', 'Reviewer', 18),
        ('language', 'Language', 9), ('comment', 'Review', 60), ('comment_translated', "Google's translation", 40),
        ('existing_reply', 'Current reply', 36), ('reason', 'Why it needs a reply', 22),
        ('reply', 'Reply written by the plugin', 55), ('final', 'Final reply (edit here)', 55),
        ('send', 'Send? (Yes / No)', 11), ('notes', 'Notes', 28), ('status', 'Status', 22)]
EDITABLE = {'final', 'send', 'notes'}
YES_RX = re.compile(r'^\s*(?:y|yes|ok|send|نعم|ايوه|أيوه|да|ja|oui|sì|si|sí|tak|evet)\s*\.?\s*$', re.I)


def _sheet_name(hotel_name, today):
    name = f"{hotel_name} {SHEET_TITLE} ({today.day} {today.strftime('%b')}).xlsx"
    return re.sub(r'[<>:"/\\|?*]', '-', name)


def write_sheet(drafts_file, today=None):
    """The review sheet for a drafts file (after check_drafts): one row per review, the plugin's reply copied into
    "Final reply". 1-2 star reviews start as "Send? = No" (the user sees them first); a skipped review is "No"."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from . import pdf
    today = today or date.today()
    f = paths.resolve(drafts_file)
    d = json.loads(f.read_text(encoding='utf-8'))
    out = f.parent                      # gbp/reviews/<date>/, beside the drafts file
    out.mkdir(parents=True, exist_ok=True)
    navy, yellow, grey, red = (PatternFill('solid', fgColor=c) for c in ('12355B', 'FFF4C2', 'F2F4F7', 'FDE2E1'))
    thin = Side(style='thin', color='D6DBE1')
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap, rtl = Alignment(wrap_text=True, vertical='top'), Alignment(wrap_text=True, vertical='top',
                                                                      horizontal='right', readingOrder=2)
    wb = Workbook()
    ws = wb.active
    ws.title = 'How to use'
    lines = [(f"{d.get('hotel', '')}: Google review replies", Font(bold=True, size=14, color='12355B')),
             (f"{len(d.get('replies', []))} review(s) that need a reply, read on {d.get('created', '')}.", None), ('', None),
             ('Edit only the yellow cells. "Final reply" is what is posted on Google, exactly as written.', None),
             ('"Send?": Yes to post the reply, No to leave the review unanswered for now.', None),
             ('1-2 star reviews start as No: read them first and say how the hotel wants to answer.', None),
             ('Arabic reviews get an Arabic reply. Keep it to 2-4 sentences; no prices, offers, booking numbers or '
              'room numbers.', None), ('', None),
             ('Nothing is posted until MetaHotels has checked the sheet and you approve the change on screen.',
              Font(bold=True))]
    for r, (text, font) in enumerate(lines, 1):
        ws.cell(row=r, column=1, value=text).font = font or Font()
    ws.column_dimensions['A'].width = 110
    s = wb.create_sheet('Replies')
    s.append([c[1] for c in COLS])
    for c in s[1]:
        c.fill, c.font, c.alignment, c.border = navy, Font(bold=True, color='FFFFFF'), wrap, box
    for r in d.get('replies', []):
        low = bool(r.get('check_with_user_first') or r.get('needs_manager'))
        reply = '' if r.get('skip') else (r.get('reply') or '').strip()
        row = dict(r, final=reply, send='No' if (low or r.get('skip') or not reply) else 'Yes',
                   notes=('Needs the hotel manager: ' + ', '.join(r.get('manager_reasons') or []) if r.get('needs_manager')
                          else 'Complaint: show the user first' if low else ('skipped by the plugin' if r.get('skip') else '')),
                   status='')
        s.append([row.get(k, '') if not isinstance(row.get(k), list) else ', '.join(row[k]) for k, _, _ in COLS])
        n = s.max_row
        for col, (k, _, _) in enumerate(COLS, 1):
            cell = s.cell(row=n, column=col)
            cell.border = box
            cell.fill = yellow if k in EDITABLE else (red if low and k == 'stars' else grey)
            cell.alignment = rtl if r.get('language') == 'ar' and k in ('comment', 'reply', 'final') else wrap
    for col, (_, _, w) in enumerate(COLS, 1):
        s.column_dimensions[chr(64 + col)].width = w
    s.freeze_panes = 'C2'
    info = wb.create_sheet('Info')
    for k, v in (('drafts_file', str(f)), ('location', d.get('location', '')), ('hotel', d.get('hotel', '')),
                 ('created', today.isoformat())):
        info.append([k, v])
    info.sheet_state = 'hidden'
    name = _sheet_name(d.get('hotel', ''), today)
    same = list(out.glob(f'* - {name}'))
    num = re.match(r'(\d+) - ', same[0].name).group(1) if same else pdf.next_file_number()
    x = out / f'{num} - {name}'
    wb.save(x)
    d['review_sheet'] = str(x)
    f.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding='utf-8')
    return x


def latest_sheet(hdir):
    """The newest review sheet of a hotel (gbp/reviews/<date>/ or an older Reports/ folder), or None."""
    root = paths.resolve(hdir)
    found = sorted((p for sub in ('gbp', 'Reports') if (root / sub).exists()
                    for p in (root / sub).rglob(f'* {SHEET_TITLE} (*).xlsx')), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def _lint_args(d):
    contact = contacts(d['facts_file'], d.get('review_contact', '')) if d.get('facts_file') \
        else d.get('contacts') or {}           # re-read: facts change
    return {'hotel_name': d.get('hotel', ''), 'city': d.get('city', ''), 'contact': contact,
            'signoff': d.get('signoff', ''), 'keywords': d.get('keywords') or []}


def read_sheet(xlsx):
    """The rows marked "Send? = Yes" that are not posted or proposed yet, linted again with their final reply.
    Returns {"replies": [{review_id, reply, needs_manager}], "problems", "warnings", "location", "drafts_file",
    "show_user_first"}."""
    from openpyxl import load_workbook
    x = paths.resolve(xlsx)
    wb = load_workbook(x, data_only=True)
    info = {str(r[0]): r[1] for r in wb['Info'].iter_rows(values_only=True) if r and r[0]} if 'Info' in wb.sheetnames \
        else {}
    d = {}
    if info.get('drafts_file') and paths.resolve(info['drafts_file']).exists():
        d = json.loads(paths.resolve(info['drafts_file']).read_text(encoding='utf-8'))
    by_id = {r.get('review_id'): r for r in d.get('replies', [])}
    args = _lint_args(d) if d else {'hotel_name': info.get('hotel', ''), 'city': '', 'contact': {}}
    ws = wb['Replies']
    head = [c.value for c in ws[1]]
    idx = {k: head.index(label) for k, label, _ in COLS if label in head}
    replies, problems, warnings, flagged, rows = [], [], [], [], {}
    for n, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        get = (lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else None)
        rid = str(get('review_id') or '').strip()
        if not rid:
            continue
        status = str(get('status') or '').lower()
        if not YES_RX.match(str(get('send') or '')) or status.startswith(('posted', 'proposed')):
            continue
        final = str(get('final') or '').strip()
        review = by_id.get(rid) or {'review_id': rid, 'stars': get('stars'), 'language': get('language') or '',
                                    'comment': get('comment') or '', 'first_name': ''}
        if not final:
            problems.append(f'row {n} ({rid}): "Send?" is Yes but "Final reply" is empty')
            continue
        res = lint_reply(final, review, **args)
        problems += [f'row {n}: {p}' for p in res['problems']]
        warnings += [f'row {n}: {w}' for w in res['warnings']]
        if review.get('check_with_user_first') or review.get('needs_manager'):
            flagged.append({'review_id': rid, 'stars': review.get('stars'), 'comment': str(review.get('comment'))[:400],
                            'reply': final, 'needs_manager': bool(review.get('needs_manager'))})
        replies.append({'review_id': rid, 'reply': final, 'language': review.get('language') or '',
                        'needs_manager': bool(review.get('needs_manager'))})
        rows[rid] = n
    return {'xlsx': str(x), 'replies': replies, 'problems': problems, 'warnings': warnings,
            'show_user_first': flagged, 'location': info.get('location') or d.get('location', ''),
            'drafts_file': info.get('drafts_file', ''), 'hotel_dir': d.get('hotel_dir', ''), 'rows': rows}


def mark_sheet(xlsx, review_ids, status):
    """Write a status ("Proposed, change <id>", "Posted <date>") on the rows of these reviews."""
    from openpyxl import load_workbook
    x = paths.resolve(xlsx)
    wb = load_workbook(x)
    ws = wb['Replies']
    head = [c.value for c in ws[1]]
    ci, si = head.index('Review ID') + 1, head.index('Status') + 1
    want = set(review_ids)
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(row=r, column=ci).value or '') in want:
            ws.cell(row=r, column=si, value=status)
    wb.save(x)


def propose_split(location, replies, out_dir):
    """The gbp_write proposals for ready replies: one for those the user can approve together, one apart for those
    flagged needs_manager (so an approval of "all" can never send them). Sends nothing."""
    from . import gbp_write
    out = {'proposals': [], 'problems': []}
    for kind, part in (('replies', [r for r in replies if not r.get('needs_manager')]),
                       ('needs the manager', [r for r in replies if r.get('needs_manager')])):
        if not part:
            continue
        res = gbp_write.propose(location, {'review_replies': part}, out_dir=out_dir)
        if not res.get('checked'):
            out['problems'].append(f"{kind}: {res.get('reason') or 'the proposal failed'}")
            continue
        out['proposals'].append({'kind': kind, 'change_id': res['change_id'], 'change_file': res['change_file'],
                                 'replies': len(part), 'review_ids': [r['review_id'] for r in part],
                                 'preview': res.get('preview', '')})
    return out


APPROVE_HOW = ('Show every reply (1-2 star and needs-manager ones first) and each preview word for word. Approval comes '
               'in a later message: all of a change (gbp_apply(change_file, confirm=change_id)), or part of it: '
               'gbp_change_subset(change_file, {"stars": [4, 5]} | {"langs": ["ar"]} | {"exclude": ["review:<id>"]}), '
               'then gbp_apply on the subset. The needs-manager change is approved only reply by reply, by name.')


def import_sheet(xlsx):
    """The edited review sheet -> the gbp_write proposals of the rows marked Yes (sends nothing). Problems block it."""
    r = read_sheet(xlsx)
    out = {k: r[k] for k in ('xlsx', 'problems', 'warnings', 'show_user_first', 'location')}
    out['replies'] = len(r['replies'])
    if r['problems'] or not r['replies']:
        out['next'] = ('Fix the problems in the sheet (or set "Send?" to No) and import it again; nothing was proposed.'
                       if r['problems'] else 'No row is marked "Send? = Yes" (or every one was already proposed).')
        return out
    if not r['location']:
        out['problems'] = ['the sheet has no Business Profile location (Info sheet): link the hotel with gbp_link']
        return out
    folder = paths.resolve(r['drafts_file']).parent if r['drafts_file'] else paths.resolve(xlsx).parent
    res = propose_split(r['location'], r['replies'], str(folder))
    if res['problems']:
        out['problems'] = res['problems']
    for p in res['proposals']:
        mark_sheet(xlsx, p['review_ids'], f"Proposed, change {p['change_id']}")
    out.update(proposals=res['proposals'], next=APPROVE_HOW if res['proposals'] else 'Nothing was proposed.')
    return out


def check_drafts(file):
    """Lint every reply of a drafts file. Returns the ready replies for gbp_propose only when nothing blocks."""
    f = paths.resolve(file)
    d = json.loads(f.read_text(encoding='utf-8'))
    args = _lint_args(d)
    problems, warnings, ready, skipped, flagged = [], [], [], [], []
    for r in d.get('replies', []):
        if r.get('skip'):
            skipped.append(r.get('review_id'))
            continue
        res = lint_reply(r.get('reply', ''), r, **args)
        problems += res['problems']
        warnings += res['warnings']
        if (r.get('reply') or '').strip():
            ready.append({'review_id': r['review_id'], 'reply': r['reply'].strip(), 'language': r.get('language', ''),
                          'needs_manager': bool(r.get('needs_manager'))})
        if r.get('check_with_user_first') or r.get('needs_manager'):
            flagged.append({'review_id': r.get('review_id'), 'stars': r.get('stars'),
                            'comment': (r.get('comment') or '')[:400], 'reply': r.get('reply', ''),
                            'needs_manager': bool(r.get('needs_manager')), 'why': r.get('manager_reasons') or []})
    ok = not problems and bool(ready)
    sheet = str(write_sheet(f)) if ok else ''
    return {'ready': ok, 'replies': len(ready), 'skipped': skipped, 'problems': problems, 'warnings': warnings,
            'show_user_first': flagged, 'needs_manager': [x['review_id'] for x in flagged if x['needs_manager']],
            'by_language': {lg: sum(1 for x in ready if x['language'] == lg) for lg in {x['language'] for x in ready}},
            'location': d.get('location', ''), 'ready_replies': ready if ok else [],
            'review_sheet': sheet, 'out_dir': str(f.parent),
            'next': ('Fix every problem in the drafts file and check again; nothing can be sent yet.' if problems else
                     'Nothing to send.' if not ready else
                     f'Ready. gbp_reviews_propose(drafts_file) makes the proposals; or give the review sheet ({sheet}) '
                     'to the hotel to edit ("Final reply", "Send?") and gbp_review_sheet_import it when it comes back.')}


def propose_replies(file):
    """check_drafts, then the proposals (nothing sent): the replies, and apart from them the needs-manager ones."""
    chk = check_drafts(file)
    if not chk['ready']:
        return {'proposed': False, **{k: chk[k] for k in ('problems', 'warnings', 'next')}}
    res = propose_split(chk['location'], chk['ready_replies'], chk['out_dir'])
    if chk['review_sheet']:
        for p in res['proposals']:
            mark_sheet(chk['review_sheet'], p['review_ids'], f"Proposed, change {p['change_id']}")
    return {'proposed': bool(res['proposals']), 'proposals': res['proposals'], 'problems': res['problems'],
            'show_user_first': chk['show_user_first'], 'warnings': chk['warnings'], 'review_sheet': chk['review_sheet'],
            'next': APPROVE_HOW}
