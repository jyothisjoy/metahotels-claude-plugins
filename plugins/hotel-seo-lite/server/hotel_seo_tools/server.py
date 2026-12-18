"""hotel-seo-lite-tools: the MCP server behind the hotel-seo-lite skill.

Setup and health, LibreCrawl crawls, and the API handlers: Search Console URL inspection, Keyword Planner,
Bing Webmaster, Serper, OpenStreetMap / Geoapify places, Google Business Profile, and site WordPress MCP reads.
(Search Console and GA4 queries run as their own MCP servers: hotel-seo-lite-gsc / -ga4.)

Long tasks (crawls take 10-30 min) run as background jobs: the tool waits up to `wait_seconds`, then returns a
job id that job_status picks up. That keeps every call inside client timeouts, including the desktop app's.
"""
import csv
import json
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import traceback
import uuid

from mcp.server.fastmcp import FastMCP

from . import bing, gbp, geo, group, health, indexing, keywords, librecrawl, librecrawl_proc, paths, serp, sites

mcp = FastMCP('hotel-seo-lite-tools')

_jobs = {}
_lock = threading.Lock()
MAX_WAIT = 50


def _off_loop(fn, *args, **kwargs):
    """Run fn on a worker thread. Playwright's sync API refuses to run on the
    thread that owns the MCP server's asyncio loop."""
    with ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(fn, *args, **kwargs).result()


def _start_job(kind, fn, *args, **kwargs):
    job_id = f'{kind}-{uuid.uuid4().hex[:8]}'
    job = {'id': job_id, 'kind': kind, 'state': 'running', 'started': time.time(),
           'progress': '', 'result': None, 'error': None}

    def progress(done, total):
        job['progress'] = f'{done} crawled / {total} discovered'

    if kind == 'crawl':
        kwargs['progress'] = progress
    elif kind in ('serp', 'index_status', 'snapshot', 'keywords', 'keyword_serp', 'onpage_apply', 'onpage_undo',
                  'onpage_verify'):
        kwargs['progress'] = lambda msg: job.__setitem__('progress', msg)

    def run():
        try:
            job['result'] = fn(*args, **kwargs)
            job['state'] = 'done'
        except Exception as e:  # noqa: BLE001 - surface any failure to Claude
            job['error'] = f'{e}\n{traceback.format_exc(limit=3)}'
            job['state'] = 'failed'

    with _lock:
        _jobs[job_id] = job
    threading.Thread(target=run, daemon=True).start()
    return job


def _wait(job, wait_seconds):
    deadline = time.time() + max(0, min(wait_seconds, MAX_WAIT))
    while job['state'] == 'running' and time.time() < deadline:
        time.sleep(1)
    out = {'job_id': job['id'], 'kind': job['kind'], 'state': job['state'],
           'elapsed_s': round(time.time() - job['started'])}
    if job['state'] == 'running':
        out['progress'] = job['progress']
        out['next'] = f'Call job_status("{job["id"]}") to keep waiting.'
        if wait_seconds > MAX_WAIT:
            out['note'] = f'Each call waits at most {MAX_WAIT} s (to stay inside the client\'s tool timeout).'
    elif job['state'] == 'done':
        out['result'] = job['result']
    else:
        out['error'] = job['error']
    return out


# ---------------- setup and crawl

@mcp.tool()
def health_check(google: bool = True) -> str:
    """Check this machine's hotel-seo-lite setup: uv, LibreCrawl, Chromium, Google sign-in
    (GA4 + Search Console). Returns a table with a fix for every failing row."""
    return health.as_table(_off_loop(health.run, google=google))


@mcp.tool()
def crawl_site(url: str, out_dir: str, js: bool = False, max_urls: int = 0, wait_seconds: int = 45) -> dict:
    """Crawl a hotel website with LibreCrawl (starts LibreCrawl if needed) and write the crawl
    files: internal_all, canonicals, directives, structured_data, hreflang, inlinks_4xx,
    inlinks_3xx, images_missing_alt, issues CSVs, overview.md and crawl.json.

    url: the homepage, e.g. https://hotel.com/
    out_dir: folder for the files, e.g. "hotel.com/crawl-2026-10-14" (relative paths resolve
      against the working folder). Crawls take 10-30 min: if state is "running", call job_status.
    js: render JavaScript (slower; only if the plain crawl misses content)."""
    job = _start_job('crawl', librecrawl.crawl, url, out_dir, js=js, max_urls=max_urls or None)
    return _wait(job, wait_seconds)


@mcp.tool()
def job_status(job_id: str, wait_seconds: int = 45) -> dict:
    """Wait for a background job (crawl, custom search, redirect test) and return its result. Each call waits at
    most 50 s, whatever wait_seconds says (client tool timeouts): call again while state is running."""
    job = _jobs.get(job_id)
    if not job:
        return {'error': f'unknown job {job_id}. Jobs are lost if the MCP server restarted; '
                         'for crawls use list_crawls + export_crawl.'}
    return _wait(job, wait_seconds)


@mcp.tool()
def list_crawls(limit: int = 20) -> list:
    """Saved LibreCrawl crawls on this machine (newest first)."""
    return librecrawl.list_saved(limit)


@mcp.tool()
def export_crawl(crawl_id: int, out_dir: str) -> dict:
    """Write the crawl files for a saved crawl (e.g. after the MCP server restarted mid-crawl)."""
    return librecrawl.export_saved(crawl_id, out_dir)


@mcp.tool()
def read_crawl_file(path: str, columns: list[str] | None = None, where: dict | None = None,
                    contains: str = '', offset: int = 0, limit: int = 100) -> dict:
    """Read rows from a crawl CSV (or the text of overview.md / any .md/.json file).

    columns: keep only these columns. where: exact matches, e.g. {"status_code": "404"}.
    contains: case-insensitive text that must appear somewhere in the row.
    Use offset/limit to page through large files (for non-CSV files, offset is a character offset
    and up to 60,000 characters come back)."""
    p = paths.resolve(path)
    if p.suffix.lower() != '.csv':
        text = p.read_text(encoding='utf-8')
        return {'file': str(p), 'length': len(text), 'offset': offset, 'text': text[offset:offset + 60000]}
    with open(p, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    if where:
        rows = [r for r in rows if all(str(r.get(k, '')) == str(v) for k, v in where.items())]
    if contains:
        c = contains.lower()
        rows = [r for r in rows if any(c in str(v).lower() for v in r.values())]
    total = len(rows)
    rows = rows[offset:offset + limit]
    if columns:
        rows = [{k: r.get(k, '') for k in columns} for r in rows]
    return {'file': str(p), 'total_matching': total, 'offset': offset, 'returned': len(rows), 'rows': rows}


@mcp.tool()
def custom_search(crawl_dir: str, terms: list[str], case_sensitive: bool = False,
                  text_only: bool = False, wait_seconds: int = 45) -> dict:
    """Custom Search: fetch every 200 page from a crawl and count each term (old-operator names,
    other hotels' names, false claims). Writes custom_search.csv in crawl_dir.
    Use case_sensitive for names that are also ordinary words."""
    job = _start_job('search', librecrawl.custom_search, crawl_dir, terms,
                     case_sensitive=case_sensitive, text_only=text_only)
    return _wait(job, wait_seconds)


@mcp.tool()
def librecrawl_control(action: str = 'status') -> str:
    """Start, stop or check the local LibreCrawl (action: status | start | stop).
    Crawls start it automatically; this is for troubleshooting or opening the browser GUI."""
    if action == 'start':
        return librecrawl_proc.start() + f' at {paths.LIBRECRAWL_URL}'
    if action == 'stop':
        return librecrawl_proc.stop()
    return ('running' if librecrawl_proc.is_running() else 'not running') + f' at {paths.LIBRECRAWL_URL}'


# ---------------- hotels on a site

@mcp.tool()
def detect_languages(crawl_dir: str, fetch_home: bool = True) -> dict:
    """The site's languages from a crawl: mode (subfolder | subdomain | cctld | js | none), translation plugin
    (wpml | polylang | translatepress | weglot | gtranslate | unknown), the default language (the one served at "/"),
    each language with its folder, page count and hreflang value (a language needs at least 3 pages), x-default and
    plain-English warnings (JavaScript translation Google may not see, translations on other domains, missing
    hreflang). Also groups pages that are translations of each other. Writes <crawl>/languages.json and
    translations.json. fetch_home: fetch the homepage once (kept as <crawl>/home.html) to recognise the plugin."""
    from . import languages
    info = _off_loop(languages.detect, crawl_dir, fetch=fetch_home)
    # the site's own WordPress MCP is the source of truth for the translation plugin when it can be reached
    try:
        from .onpage import capabilities as _caps
        host = languages.host_of(info.get('site') or languages.load_crawl(crawl_dir)[1])
        st = _off_loop(_caps._status_info, host, [t['short'] for t in _off_loop(sites.tools, host)])
        if st.get('language_plugin') == 'Polylang' and info.get('plugin') != 'polylang':
            info['warnings'] = [w for w in info.get('warnings') or [] if 'JavaScript translation tool' not in w]
            info['plugin_from_crawl'], info['plugin'] = info.get('plugin'), 'polylang'
            info['plugin_source'] = 'site MCP (content-integrations-status)'
            (paths.resolve(crawl_dir) / 'languages.json').write_text(
                json.dumps(info, indent=1, ensure_ascii=False), encoding='utf-8')
    except Exception:  # noqa: BLE001 - no sites.csv row or no MCP: the crawl's answer stands
        pass
    cl = languages.clusters(crawl_dir, info)
    return {**info, 'translations': {'file': str(paths.resolve(crawl_dir) / 'translations.json'), **cl['counts']}}


@mcp.tool()
def detect_hotels(crawl_dir: str) -> dict:
    """Tell a hotel group from a single hotel by the site's page structure (on the default-language pages), and
    propose the hotels: a group has several hotel sections under one parent path (Hotel schema, booking links,
    sub-pages each); a single hotel covers the whole domain. Run detect_languages first. Per hotel: slug, name, city,
    country, paths per language ({"en": ["/hotels/x/"], "ar": ["/ar/hotels/x/"]}, through hreflang so translated slugs
    work), pages_by_lang, missing_languages, destination and proposed source markets, Mirai ID. Show the user ONE
    confirmation table (hotel | city | country | languages with page counts | markets) plus the warnings, then
    save_group with the languages block."""
    return group.detect(crawl_dir)


@mcp.tool()
def save_group(group_dir: str, group_info: dict, hotels: list[dict], languages: dict | None = None) -> dict:
    """Write <domain>/site.json (version 2) after the user confirmed the hotels. group_info: {name, site,
    gsc_property, ga4_property}. hotels: [{slug, name, paths: {lang: [paths]}, city, country, markets: [{country,
    lang}], mirai_id, booking_com_url, gsc_property, ga4_property}] (a plain paths list still means the default
    language; markets default to the destination's). languages: the "languages" block from detect_hotels (or the
    detect_languages result). One hotel at "/" = single-hotel site: its files go straight into <domain>/ (no group/
    or hotels/ folders, no Group Summary). A group gets <domain>/group/ and <domain>/hotels/<slug>/ per hotel.
    Returns "folders": use folders[slug] as <hotel dir> and folders["site"] as <site dir> in every later step."""
    try:
        reg = group.save(group_dir, group_info, hotels, languages)
    except ValueError as e:
        return {'error': str(e)}
    folders = {h['slug']: str(group.hotel_dir(group_dir, h['slug'], reg)) for h in reg['hotels']}
    folders['site'] = str(group.site_dir(group_dir, reg))
    return {**reg, 'folders': folders}


@mcp.tool()
def partition_crawl(crawl_dir: str, group_dir: str) -> dict:
    """Give every crawled page its hotel (or 'group' for shared pages), language, translation cluster and page type
    (home, rooms, room, dining, offers, offer, meetings-events, weddings, spa-wellness, facilities, gallery, location,
    contact, about, faq, blog-list, blog-post, legal, careers, booking, other). Writes <crawl>/pages.csv,
    translations.json, partition.json {slug: [urls]} and partition-lang.json {slug: {lang: [urls]}}."""
    return group.partition(crawl_dir, group_dir)


@mcp.tool()
def edit_site(domain: str, changes: dict | None = None) -> dict:
    """Show or edit <domain>/site.json. No changes: returns the current registry as a readable table. changes (all
    optional): add_market / remove_market [{hotel, country, lang}], rename_hotel [{hotel, name}], set_paths [{hotel,
    lang, paths}] (empty paths = leave that language out for the hotel), add_language [{code, prefix}], set_field
    [{hotel, field, value}] (city, country, destination, mirai_id, booking_com_url, gbp_location, gsc_property,
    ga4_property, review_signoff (how Google review replies are signed, e.g. "Ahmed, Guest Relations Manager"),
    review_contact (the email or phone a complaint reply may give)), review_required [lang codes] (on-page changes in these languages need the language named in the
    approval), media_translation "off" | "on" | "" ("off" when the owner keeps one shared image for every language:
    alt-text then checks and writes the main language only). hotel = slug or name. When paths or languages change, partition_crawl runs again on the latest
    crawl."""
    if not changes:
        reg = group.load(domain)
        if not reg:
            return {'error': f'no site.json in {paths.resolve(domain)}: run initiate-seo first'}
        return {'table': group.table(reg), 'site_json': str(group.file_for(domain))}
    try:
        reg, done, again = group.edit(domain, changes)
    except (ValueError, FileNotFoundError) as e:
        return {'error': str(e)}
    out = {'changed': done, 'table': group.table(reg), 'site_json': str(group.file_for(domain))}
    if again:
        crawl = group.latest_crawl(domain)
        out['partition'] = group.partition(crawl, domain) if crawl else \
            'no crawl in this folder yet: partition_crawl runs after the next crawl'
    return out


# ---------------- Google Search Console, Keyword Planner, Bing, Serper, places

@mcp.tool()
def index_status(gsc_property: str, site: str, out_dir: str, crawl_dir: str = '', extra_urls: list[str] | None = None,
                 daily_budget: int = 1900, wait_seconds: int = 45) -> dict:
    """Search Console page indexing for every crawled and sitemap URL, through the URL Inspection API:
    groups URLs the way the Page indexing report does (Submitted and indexed, Crawled - currently not
    indexed, Discovered - currently not indexed, Soft 404, Page with redirect, Alternate page with
    proper canonical, Google chose different canonical, ...) and lists where Google's canonical
    differs from the declared one. Google allows 2,000 inspections a day per property: results are
    cached, URLs inspected in the last 7 days are skipped, and a run stops at daily_budget, so run it
    again on later days for big sites. extra_urls: e.g. old URLs from a 404 export. Background job."""
    job = _start_job('index_status', indexing.inspect_all, gsc_property, site, out_dir, crawl_dir=crawl_dir,
                     extra_urls=extra_urls, daily_budget=daily_budget)
    return _wait(job, wait_seconds)


@mcp.tool()
def keyword_ideas(out_dir: str, seeds: list[str] | None = None, url: str = '', countries: list[str] | None = None,
                  language: str = 'en', limit: int = 300) -> dict:
    """Google Ads Keyword Planner: new keyword ideas with average monthly searches, competition, top-of-page
    bid range and monthly volumes. Seeds: up to 20 words (area + "hotel", room types, the non-brand
    Search Console queries); url: the hotel's site. countries: ISO codes (default ["AE"]; feeder markets
    such as GB, SA, IN, RU, DE); language: en, ar, ru... Run once per language you need. Writes
    keywords-ideas-<date>.csv/.json in out_dir. Says so if Google Ads isn't set up on this machine."""
    return _off_loop(keywords.ideas, seeds, url, out_dir, tuple(countries or ['AE']), language, limit)


@mcp.tool()
def keyword_volumes(keywords_list: list[str], out_dir: str, countries: list[str] | None = None,
                    language: str = 'en') -> dict:
    """Google Ads Keyword Planner numbers for keywords we already have (e.g. the money searches from
    Search Console, the titles we plan to write): average monthly searches, competition, bid range,
    monthly volumes, close variants. Writes keywords-volumes-<date>.csv/.json in out_dir."""
    return _off_loop(keywords.volumes, keywords_list, out_dir, tuple(countries or ['AE']), language)


@mcp.tool()
def bing_report(site: str, out_dir: str = '') -> dict:
    """Bing Webmaster Tools: pages with incoming links and their link counts, who links to the top
    pages (with anchor text), and Bing's sitemap status (replaces the Search Console Links export and
    the Bing sitemap screenshot). Says so if the Bing API key isn't set up on this machine."""
    return _off_loop(bing.report, site, out_dir)


@mcp.tool()
def serp_check(keywords_list: list[str], site: str, hotel_name: str, city: str, out_file: str,
               country: str = 'United Arab Emirates', prefixes: list[str] | None = None,
               confirm: bool = False, wait_seconds: int = 45) -> dict:
    """Exact Google positions (Serper, from the hotel's city, top 30) and the map pack for a list of keywords.
    site: the hotel's domain; prefixes: the hotel's path prefixes on a group site (default ["/"]).
    out_file: JSON cache (e.g. "<domain>/serp-<date>.json"): a re-run only checks keywords not in it.
    confirm=false returns the most Serper credits the run can use; confirm=true runs it (background job)."""
    if not confirm:
        return {'max_credits': serp.estimate(keywords_list), 'keywords': len(keywords_list),
                'next': 'Show the credit count to the user; call again with confirm=true once they agree.'}
    job = _start_job('serp', serp.run, out_file, keywords_list, site, prefixes or ['/'], hotel_name, city, country)
    return _wait(job, wait_seconds)


@mcp.tool()
def geo_lookup(query: str) -> dict:
    """Geocode an address or place (OpenStreetMap Nominatim): lat, lon, display name, address parts."""
    return _off_loop(geo.geocode, query)


@mcp.tool()
def nearby_places(lat: float, lon: float, radius_m: int = 5000, kinds: list[str] | None = None) -> dict:
    """Places near a hotel, nearest first: hotel (competitors), airport, metro_station, mall, beach, attraction, venue,
    hospital, university, marina. OpenStreetMap Overpass, plus Geoapify when its key is set (key never returned)."""
    return _off_loop(geo.nearby, lat, lon, radius_m, kinds)


# ---------------- Google Business Profile

@mcp.tool()
def gbp_locations(query: str = '') -> dict:
    """Google Business Profile: every hotel profile the signed-in account manages (name, address, phone,
    website link, primary category, Maps link, location id). query filters by text in any of those,
    e.g. the hotel name or domain. Read-only. Says so if Business Profile isn't set up on this machine."""
    return _off_loop(gbp.locations, query)


@mcp.tool()
def gbp_link(domain: str, slug: str, location: str) -> dict:
    """domain: the site folder (as for monthly_collect). Link one hotel to its Google Business Profile once: location is "locations/<id>" from gbp_locations, or the
    hotel's website / name if it matches exactly one profile. Saved in the hotel's hotel.json under "gbp"; every
    Business Profile step for that hotel (report, monthly, amenities, reviews, photos, execute) then uses it."""
    try:
        return gbp.link_hotel(domain, slug, location)
    except gbp.GbpError as e:
        return {'linked': False, 'reason': str(e)}


@mcp.tool()
def gbp_api_check() -> dict:
    """Try every Google Business Profile API the plugin uses (Account Management, Business Information,
    Performance, reviews/posts/photos, Lodging for hotel amenities) once and say which work, with the link to enable
    any that is switched off on the Cloud project. Read-only."""
    return _off_loop(gbp.api_check)


@mcp.tool()
def gbp_report(location: str, out_dir: str = '', crawl_dir: str = '', site: str = '', months: int = 12,
               reviews_limit: int = 200) -> dict:
    """Google Business Profile report for one hotel. location: "locations/<id>" from gbp_locations, or the
    hotel's domain / name if it matches exactly one profile. Returns:
    - listing: name, address, phone, categories, description, attributes, Maps link; notes on a non-hotel
      primary category, missing description, pending edits, duplicates, and fields Google changed itself
    - performance by month (months back): views on Search and Maps, mobile share, website clicks, calls,
      direction requests, messages, bookings, website click rate
    - search terms that showed the profile (last 3 complete months; small counts come as "below N")
    - reviews: average, total, stars, last 90 days, reply rate and median reply time, unanswered 1-3 star
      reviews (no reviewer names kept)
    - listing vs website: whether the profile's website link answers 200 without redirects, sits on the
      hotel's domain and carries UTM tags; with crawl_dir (a crawl audit_site has run on), the schema
      name, phone, city and coordinates against the profile, the profile phone in the site's tel: links,
      and whether the schema links to the profile (sameAs / hasMap)
    Writes gbp-<date>.json / .md in out_dir (e.g. "<domain>/gbp"). Read-only; changes go through gbp_propose."""
    return _off_loop(gbp.report, location, out_dir=out_dir, crawl_dir=crawl_dir, site=site, months=months,
                     reviews_limit=reviews_limit)


@mcp.tool()
def gbp_propose(location: str, changes: dict, out_dir: str = '', allow_risky: bool = False) -> dict:
    """Step 1 of a Google Business Profile change: validate it and write a change file. SENDS NOTHING.
    Reads the live profile, checks every change (listing fields with Google's own validate-only call)
    and returns a preview of each field now -> after plus a change id.
    changes (all optional): website, phone, description (750 chars, no links), regular_hours
    [{"day","open","close"}], special_hours [{"date","closed"} | {"date","open","close"}],
    additional_categories ["Spa", ...] (replaces the list), attributes {"has_wifi": true, "url_x": "https://...",
    "y": null to unset}, review_replies [{"review_id","reply"}] (review ids from gbp_report),
    delete_review_replies ["review_id"], posts [{"type": "STANDARD|OFFER|EVENT", "summary", "button": "BOOK",
    "url", "photo_url", "title", "start", "end", "coupon", "terms"}], delete_posts ["post id"],
    photos [{"url": "<public https image>", "category": "ROOMS|EXTERIOR|..."}],
    lodging {"policies.checkinTime": "15:00", "parking.freeParking": true, ...} (hotel amenities and policies; the
    ready dict comes from gbp_amenities, confirmed facts only).
    Locked: title, address, primary_category; allow_risky=true only when the user asked for exactly that
    change (it can send the profile back to verification).
    out_dir: e.g. "<domain>/gbp/changes". Show the preview to the user word for word; apply only after
    they approve it in a later message."""
    from . import gbp_write
    return _off_loop(gbp_write.propose, location, changes, out_dir=out_dir, allow_risky=allow_risky)


@mcp.tool()
def gbp_apply(change_file: str, confirm: str) -> dict:
    """Step 2: send a proposed Business Profile change to Google. ONLY after the user has seen the
    gbp_propose preview and approved it in a later message; confirm = that change id. Never call it in the
    same turn as gbp_propose. Fields that changed on the live profile since the proposal are skipped.
    Proposals expire after 24 hours and can be applied once. Logs to ~/.metahotels-seo/gbp-changes.jsonl
    and reads listing fields back (Google reviews most edits first, so "not live yet" is normal)."""
    from . import gbp_write
    return _off_loop(gbp_write.apply, change_file, confirm)


@mcp.tool()
def gbp_history(location: str = '', limit: int = 20) -> dict:
    """Business Profile changes applied from this machine (newest first), with before / after and results."""
    from . import gbp_write
    return gbp_write.history(location, limit)


@mcp.tool()
def gbp_amenities(domain: str, slug: str, location: str = '') -> dict:
    """Hotel amenities and policies on the Business Profile (Google's Lodging API), read-only. domain: the site folder;
    slug: the hotel; location: "locations/<id>" to override the hotel's linked profile (gbp_link). Returns the table
    (field -> "yes" / "no" / "15:00" / a number, "exception: <reason>" or "not set"), fields Google changed itself,
    and the comparison with the hotel's confirmed facts (<hotel dir>/hotel-facts.json; Booking.com alone never counts):
    mismatches, gaps (fact known, profile unset), matches, conflicting facts, and "unconfirmed" profile values no fact
    backs (left alone). `changes` is ready for gbp_propose (confirmed facts only); propose only when the user asks.
    Saved as <hotel dir>/gbp/amenities-<date>.json: hotel_questions turns what only the hotel can settle (unconfirmed
    values, unconfirmed gaps / mismatches, conflicting facts) into its Business Profile sheet."""
    from . import gbp_lodging
    try:
        loc = gbp.resolve_hotel(domain, slug, location)
    except gbp.GbpError as e:
        return {'checked': False, 'reason': str(e)}
    return _off_loop(gbp_lodging.amenities, loc, facts_file=gbp_lodging._facts_file(domain, slug),
                     out_dir=str(group.hotel_dir(domain, slug) / 'gbp'))


@mcp.tool()
def gbp_photos(domain: str, slug: str, location: str = '') -> dict:
    """Business Profile photo check, read-only: owner and guest photos by category (EXTERIOR, INTERIOR, ROOMS,
    COMMON_AREA, FOOD_AND_DRINK, ...), newest / oldest owner photo per category, owner vs guest share, total views
    when Google returns them, and flags (no owner photo of rooms / exterior / pool and common areas / food and drink /
    cover / logo, newest owner photo in a category over 12 months old, too few photos). Uses the hotel's linked
    profile (gbp_link) unless location is given. Adding photos: gbp_propose's "photos" key."""
    from . import gbp_media
    try:
        loc = gbp.resolve_hotel(domain, slug, location)
    except gbp.GbpError as e:
        return {'checked': False, 'reason': str(e)}
    account = '' if location else gbp.hotel_location(domain, slug).get('account', '')
    return _off_loop(gbp_media.photos, loc, account=account)


@mcp.tool()
def gbp_reviews_pending(domain: str, slug: str, location: str = '', since_days: int = 0, stars: str = '') -> dict:
    """/hotel-seo-lite gbp reviews draft: Google reviews of one hotel that need a reply (no reply yet, or edited by the
    guest after the reply). since_days > 0 keeps only those written or edited in the last since_days days; stars
    ("1-2", "5") keeps only those. Each with stars, date, first name, language (en, ar, ru, de, it, pl...; a stars-only
    review takes the profile's language), Arabic dialect (egyptian / gulf), German / Russian register (formal /
    informal), needs_manager (safety, health, theft, discrimination, staff misconduct, legal threat) and any existing
    reply. Writes <hotel dir>/gbp/reviews/<date>/review-replies-<date>.json (+ .md) for you to fill: one "reply" per
    review in the review's language, ending with the hotel's sign-off (site.json review_signoff), or "skip": true.
    Read-only: nothing is sent."""
    from . import gbp_reviews
    return _off_loop(gbp_reviews.pending, domain, slug, location, since_days, 200, stars)


@mcp.tool()
def gbp_review_drafts_check(file: str) -> dict:
    """Lint every reply in a review-replies drafts file: the review's language (and formal German / Russian, the
    guest's Arabic dialect), at most 600 characters, the hotel's sign-off, no prices / offers / codes / links, no
    surnames, booking or room numbers, no arguing, an apology and a confirmed contact (hotel-facts.json or
    review_contact) for 1-2 star reviews, an edited review's update acknowledged, the hotel name once, one keyword at
    most, no AI tells. Problems block it; when there are none it also writes the review sheet (gbp review sheet).
    Show the 1-2 star and needs_manager ones first (show_user_first)."""
    from . import gbp_reviews
    try:
        return gbp_reviews.check_drafts(file)
    except (FileNotFoundError, ValueError) as e:
        return {'ready': False, 'error': str(e)}


@mcp.tool()
def gbp_review_sheet(file: str) -> dict:
    """/hotel-seo-lite gbp reviews sheet: the editable review sheet for a checked drafts file (beside it in
    gbp/reviews/<date>/): every review with the plugin's reply, a yellow "Final reply", "Send? (Yes / No)" and "Notes"
    the hotel team edits (1-2 star and needs-manager reviews start as No)."""
    from . import gbp_reviews
    try:
        return {'review_sheet': str(gbp_reviews.write_sheet(file))}
    except (FileNotFoundError, ValueError) as e:
        return {'error': str(e)}


@mcp.tool()
def gbp_review_sheet_import(xlsx: str) -> dict:
    """/hotel-seo-lite gbp reviews import: read the edited review sheet: the rows marked "Send? = Yes" not proposed
    yet, each "Final reply" linted again (problems block it). When clean, makes the gbp_write proposals (sends
    nothing): one of the replies, and apart from it one of the needs-manager replies. Writes "Proposed, change <id>"
    in the sheet's Status. Show each preview word for word; gbp_apply only after the user approves in a later
    message."""
    from . import gbp_reviews
    try:
        return gbp_reviews.import_sheet(xlsx)
    except (FileNotFoundError, KeyError, ValueError) as e:
        return {'replies': 0, 'error': f'{type(e).__name__}: {e}'}


@mcp.tool()
def gbp_reviews_propose(file: str) -> dict:
    """/hotel-seo-lite gbp reviews propose: check the drafts file, then propose (nothing sent): one change of the
    replies, and apart from it one change of the needs-manager replies (never part of an approval of "all"). Show
    every reply (1-2 star and needs-manager first) and each preview word for word. After the user approves in a later
    message: gbp_apply(change_file, confirm=change_id) for all of a change, or gbp_change_subset first for part of
    it (by stars, by language, excluding ids)."""
    from . import gbp_reviews
    try:
        return _off_loop(gbp_reviews.propose_replies, file)
    except (FileNotFoundError, ValueError) as e:
        return {'proposed': False, 'error': str(e)}


@mcp.tool()
def gbp_change_subset(change_file: str, scope: dict | str, note: str) -> dict:
    """After the user approved PART of a Business Profile change (only in a turn after their approval message; note
    quotes their words): a new signed change file with just those items, the original marked "split". scope: "all" |
    {"items": [ids]} | {"stars": [4, 5]} | {"langs": ["ar"]} | {"kinds": ["photo"]}, optionally "exclude": [ids].
    Item ids: listing:websiteUri, listing:profile, attribute:<key>, lodging:<path>, photo:<n>, post:<n>,
    review:<review id>. A needs-manager reply is approved only by naming its id in "items". Then gbp_apply on the new
    file (confirm = its id or the approved id)."""
    from . import gbp_write
    return gbp_write.subset(change_file, scope, note)


# ---------------- gbp optimize

@mcp.tool()
def gbp_optimize_check(domain: str, hotel: str = '', wait_seconds: int = 45) -> dict:
    """/hotel-seo-lite gbp optimize check: one scorecard per hotel with a linked Business Profile (hotel: one slug),
    10 areas (core info, categories, description, amenities, attributes, photos, posts, reviews, performance,
    consistency) each ok / improve / problem / not checked with the reason. Hotels without a profile come back in
    not_linked with the fix. Writes <hotel dir>/gbp/optimize/<date>/check.json + scorecard.md, and for a group a
    Business Profile Summary PDF / XLSX in <domain>/gbp/<date>/. Read only. Background job."""
    from . import gbp_optimize
    job = _start_job('gbp_optimize_check', _op, gbp_optimize.check, domain, hotel or None)
    return _wait(job, wait_seconds)


@mcp.tool()
def gbp_optimize_worklist(domain: str, slug: str) -> dict:
    """What you need to draft a hotel's Business Profile proposal: the scorecard, current values, the UTM-tagged
    website link, the booking engine, top keywords of the profile's language, confirmed facts, ready amenity changes,
    suggested categories, photo candidates from the hotel's own pages, pages for the 4-week post plan, and the rules."""
    from . import gbp_optimize
    return _op(gbp_optimize.worklist, domain, slug)


@mcp.tool()
def gbp_optimize_photo(domain: str, slug: str, url: str) -> dict:
    """Download one photo from the hotel's own site (never another site) and return the local file: Read it to look
    at the photo before proposing it. Also checks Google's limits (JPG / PNG, 10 KB to 5 MB, 250 px+). Only looked-at
    photos are accepted in the draft."""
    from . import gbp_optimize
    return _op(_off_loop, gbp_optimize.photo, domain, slug, url)


@mcp.tool()
def gbp_optimize_save_draft(domain: str, slug: str, draft: dict) -> dict:
    """Save the drafted proposal for one hotel: {description, description_why, website, attributes,
    additional_categories, lodging: true, special_hours, photos: [{url, category, why}], posts: [{week 1-4, topic,
    type STANDARD|EVENT, summary, button LEARN_MORE|BOOK, url, photo_url, language}], why: {key: reason}, manual:
    [{what, why}]}. Validated (description rules, own-site photos looked at, post policy, UTM added); the business
    name, address and primary category are turned into manual tasks, never changes. Errors come back: fix and save
    again."""
    from . import gbp_optimize
    return _op(gbp_optimize.save_draft, domain, slug, draft)


@mcp.tool()
def gbp_optimize_propose(domain: str, slug: str) -> dict:
    """/hotel-seo-lite gbp optimize propose: build the signed change file from the saved draft (Google's validate-only
    check, nothing sent), store the post plan, and render "Business Profile Proposal - <Hotel> - <date>" (PDF +
    XLSX). Show the document and the preview; approval must come in a later user message."""
    from . import gbp_optimize
    return _op(_off_loop, gbp_optimize.propose, domain, slug)


@mcp.tool()
def gbp_optimize_propose_post(domain: str, slug: str, week: int) -> dict:
    """Propose one week's post from the stored post plan (the API can't schedule posts). Nothing is sent; gbp_apply
    after the user approves that change id in a later message."""
    from . import gbp_optimize
    return _op(_off_loop, gbp_optimize.propose_post, domain, slug, week)


@mcp.tool()
def gbp_optimize_verify(domain: str, slug: str, change_id: str) -> dict:
    """/hotel-seo-lite gbp optimize verify: read an applied change back from the live profile (the day after, then
    after 7 days): each item live, waiting for Google's review, overridden by Google (getGoogleUpdated) or not live.
    Saved as verify-<id>-<date>.json; next_check says when to look again."""
    from . import gbp_optimize
    return _op(_off_loop, gbp_optimize.verify, domain, slug, change_id)


# ---------------- gbp reviews insights

@mcp.tool()
def gbp_review_insights(domain: str, slug: str, months: int = 12) -> dict:
    """/hotel-seo-lite gbp reviews insights, step 1: read the hotel's reviews (read only) and count rating, volume,
    reply rate and time per month and reviewer language, praised / criticised topics, topics by market and hand-off
    candidates. Returns short snippets per topic for you to paraphrase (never quote)."""
    from . import gbp_insights
    return _op(_off_loop, gbp_insights.data, domain, slug, months)


@mcp.tool()
def gbp_review_insights_save(domain: str, slug: str, notes: dict) -> dict:
    """Step 2: {summary, examples: {topic: {praised: [..], criticised: [..]}} (2-3 short paraphrases, never quotes),
    handoffs: {onpage: [..], gbp: [..], hotel: [..]}}. Paraphrases that copy a review are rejected."""
    from . import gbp_insights
    return _op(gbp_insights.save_notes, domain, slug, notes)


@mcp.tool()
def gbp_review_insights_render(domain: str, slug: str) -> dict:
    """Step 3: "Review Insights - <Hotel> - <date>" PDF + XLSX in <hotel dir>/gbp/reviews/<date>/. Operational
    issues are in a section and sheet for the hotel team only, never published."""
    from . import gbp_insights
    return _op(lambda: {'files': _off_loop(gbp_insights.render, domain, slug)})


# ---------------- site WordPress MCP (read-only)

@mcp.tool()
def sites_csv_status() -> dict:
    """sites.csv in the work folder: rows, complete / incomplete rows by name, duplicate hosts. Never shows a password."""
    return sites.summary()


@mcp.tool()
def site_mcp_status(site: str) -> dict:
    """Connect to a site's WordPress MCP endpoint with its sites.csv login: tools (read / write) and what the site
    supports (Rank Math, Redirection, Elementor, cache plugin, Polylang, the user's capabilities)."""
    return _off_loop(sites.status, site)


@mcp.tool()
def site_mcp_read(site: str, tool: str, args: dict | None = None) -> dict:
    """Call a READ tool on a site's MCP server (get-*, list-*, seo-get-*, elementor-get-*, redirects-list,
    content-integrations-status...). Write tools are refused: this plugin only reads sites."""
    try:
        return _off_loop(sites.call, site, tool, args or {})
    except (PermissionError, LookupError, RuntimeError, ValueError, FileNotFoundError) as e:
        return {'error': str(e)}


# ---------------- initiate-seo snapshot

@mcp.tool()
def collect_snapshot(domain: str, crawl_dir: str, wait_seconds: int = 45) -> dict:
    """initiate-seo, last step: after crawl_site, save_group and partition_crawl, pull and save every free data source
    for each hotel x language of <domain>/site.json: Search Console (16 months by query, page, query+page, day,
    country, device) and GA4 (12 months: totals, organic, AI assistants, by month, channel, source, landing page,
    device, country) per language with exact folder filters plus the hotel's all-languages total, URL Inspection on a
    sample per language; per hotel Business Profile (links the profile by website if needed: report, photos,
    amenities), coordinates and nearby places; site-wide URL inspection of every crawled URL and Bing Webmaster. No
    Keyword Planner (the keywords command) and never Serper. Writes <domain>/snapshot-<date>/ and its manifest.json
    (each hotel x language x source ok / skipped with reason / error; totals_not_adding_up flags slices that don't
    sum to the hotel total). Background job: 5-20 min; call job_status while state is "running"."""
    from . import snapshot
    job = _start_job('snapshot', snapshot.collect, domain, crawl_dir)
    return _wait(job, wait_seconds)


# ---------------- keywords (per hotel x market)

def _kw(fn, *a, **k):
    """Run a keyword_research step; a missing set-up step or a bad input comes back as plain words."""
    from . import keyword_research as kr
    try:
        return fn(*a, **k)
    except kr.Skip as e:
        return {'error': str(e)}
    except (ValueError, FileNotFoundError) as e:
        return {'error': str(e)}


@mcp.tool()
def keyword_markets(domain: str) -> dict:
    """The hotels x markets keyword research will run for (from site.json v2), each with whether it already has
    sources, seeds, candidates, labels and scores. Use it to show the plan and resume a run."""
    from . import keyword_research as kr
    reg = group.load(domain)
    if not reg:
        return {'error': f'no site.json in {paths.resolve(domain)}: run /hotel-seo-lite initiate-seo first'}
    out = []
    for h in reg['hotels']:
        hdir = group.hotel_dir(domain, h['slug'], reg)
        for mid in kr.hotel_markets(domain, h['slug']):
            k = hdir / 'keywords' / mid
            out.append({'hotel': h['slug'], 'market': mid,
                        'done': [f for f in ('sources.json', 'seeds.json', 'candidates.csv', 'labels.json',
                                             'serp.json', 'scored.csv') if (k / f).exists()]})
    return {'runs': out, 'estimate_minutes': round(len(out) * 6)}


@mcp.tool()
def keyword_sources(domain: str, slug: str, market: str) -> dict:
    """Seed material for one hotel x market (market like "de-DE"): Search Console queries in the market's language
    and from its country, the hotel's page titles / H1s in that language by page type, Business Profile categories
    and amenities, landmarks and rival hotels nearby, name spellings, place names. Writes keywords/<market>/sources.json."""
    from . import keyword_research as kr
    return _kw(_off_loop, kr.keyword_sources, domain, slug, market)


@mcp.tool()
def save_keyword_seeds(domain: str, slug: str, market: str, seeds: list[dict]) -> dict:
    """Save 30-80 seeds as locals in the market type them (not word-for-word translations): [{keyword, type,
    variant_of?}], type one of brand, brand-intent, landmark, feature, room-offer, seasonal, question, generic,
    competitor. Duplicates dropped; a script that doesn't fit the market is a warning."""
    from . import keyword_research as kr
    return _kw(kr.save_keyword_seeds, domain, slug, market, seeds)


@mcp.tool()
def keyword_expand(domain: str, slug: str, market: str, refresh: bool = False, wait_seconds: int = 45) -> dict:
    """Keyword Planner for one hotel x market, in the market's country and language: ideas from the seeds and the
    hotel's main page, volumes for seeds + ideas + Search Console queries. Writes ideas.csv, volumes.csv,
    candidates.csv (spelling variants merged, at most 1,500). Cached per market for 30 days (refresh=true ignores
    the cache). ru-RU uses the Yandex Wordstat results instead (wordstat_plan, wordstat_import). With a Bing
    key, Bing adds ideas and its own impressions and positions (never added to Google's). Background job."""
    from . import keyword_research as kr
    job = _start_job('keywords', _kw, kr.keyword_expand, domain, slug, market, refresh=refresh)
    return _wait(job, wait_seconds)


@mcp.tool()
def wordstat_plan(domain: str, slug: str, phrases: list[dict], market: str = 'ru-RU') -> dict:
    """ru-RU only (Keyword Planner cannot target Russia). Saves the 5-15 short Russian phrases you chose [{phrase,
    english, why?}] and returns a Yandex Wordstat link and a file name per phrase, to read in the user's Chrome, plus
    a click-by-click HTML guide for a user who downloads the files by hand instead."""
    from . import wordstat
    return _kw(wordstat.plan, domain, slug, market, phrases)


@mcp.tool()
def wordstat_import(domain: str, slug: str, market: str = 'ru-RU', files: list[str] = []) -> dict:
    """Read the Wordstat results in keywords/ru-RU/wordstat/ (saved page text, CSV or XLSX downloads), after copying
    in any file paths given. Returns searches per file, files with a problem (wrong region, unreadable), old files
    and phrases still missing. Then keyword_expand uses them."""
    from . import wordstat
    return _kw(wordstat.import_results, domain, slug, market, files)


@mcp.tool()
def keyword_candidates(domain: str, slug: str, market: str, offset: int = 0, limit: int = 150) -> dict:
    """A page of candidates to label (keyword, searches, sources, Search Console impressions / position / page)."""
    from . import keyword_research as kr
    return _kw(kr.keyword_candidates, domain, slug, market, offset, limit)


@mcp.tool()
def save_keyword_labels(domain: str, slug: str, market: str, labels: list[dict]) -> dict:
    """Save labels: [{keyword, keep, type, intent (book | research | info | navigational), relevance 0-3,
    variant_group, english (meaning, for non-English keywords), note?}]. Rules: references/keywords.md."""
    from . import keyword_research as kr
    return _kw(kr.save_keyword_labels, domain, slug, market, labels)


@mcp.tool()
def keyword_serp_check(domain: str, slug: str, market: str, top_n: int = 20, confirm: bool = False,
                       wait_seconds: int = 45) -> dict:
    """Only with --serp. Page one for the top keywords from the market's country and language (brand terms also from
    the hotel's city): our position, booking sites' share of page one, map pack. confirm=false returns the most
    Serper credits it can use; confirm=true only after the user agreed in a later message (background job)."""
    from . import keyword_research as kr
    if not confirm:
        return _kw(kr.keyword_serp_check, domain, slug, market, top_n, False)
    job = _start_job('keyword_serp', _kw, kr.keyword_serp_check, domain, slug, market, top_n, True)
    return _wait(job, wait_seconds)


@mcp.tool()
def keyword_score(domain: str, slug: str, market: str) -> dict:
    """Score the kept keywords of one hotel x market (weights in data/keyword-scoring.json), with priority and a
    one-line reason each. Writes scored.csv."""
    from . import keyword_research as kr
    return _kw(kr.keyword_score, domain, slug, market)


@mcp.tool()
def build_keyword_map(domain: str, slug: str) -> dict:
    """keyword-map.csv for one hotel across its scored markets: the page in the market's language that should own
    each keyword, the action (keep / optimise / create page / translate page / merge) and flags (gap,
    missing-language, conflict, ambiguous). Returns the rows to resolve."""
    from . import keyword_research as kr
    return _kw(kr.build_keyword_map, domain, slug)


@mcp.tool()
def save_keyword_map_edits(domain: str, slug: str, edits: list[dict]) -> dict:
    """Resolve ambiguous / conflict rows: [{market, keyword, target_page, action, reason}]. Kept and re-applied
    whenever the map is rebuilt."""
    from . import keyword_research as kr
    return _kw(kr.save_keyword_map_edits, domain, slug, edits)


@mcp.tool()
def save_tracked_keywords(domain: str, slug: str, market: str, keywords_list: list[str]) -> dict:
    """15-30 keywords to follow in one market: every main brand term plus the best non-brand terms per type. Saved
    in tracked.json with today's Search Console position as the baseline."""
    from . import keyword_research as kr
    return _kw(kr.save_tracked_keywords, domain, slug, market, keywords_list)


@mcp.tool()
def build_keyword_document(domain: str, slug: str = '', narrative: dict | None = None) -> dict:
    """The keyword research deliverables in <domain>/keyword-research-<date>/. First call without narrative: saves
    the numbers and says what to write. Second call with narrative {"hotels": {slug: {"summary": [5-7 bullets],
    "briefs": {page key: one line}, "meanings": {keyword: English}}}, "group": {"summary": [...]}}: lints the words
    (fix every problem), then renders a PDF per hotel (+ a group summary), the XLSX and keyword-research.json."""
    from . import keyword_research as kr
    return _kw(_off_loop, kr.build_keyword_document, domain, slug or None, narrative)


# ---------------- on-page (shared engine + activities)

def _op(fn, *a, **k):
    """Run an on-page step; a missing set-up step or a bad input comes back as plain words. Afterwards the site's
    checklist (todo.json, shown in the side panel) is rebuilt."""
    try:
        out = fn(*a, **k)
    except (ValueError, FileNotFoundError, LookupError, PermissionError) as e:
        return {'error': str(e)}
    dom = next((x for x in a if isinstance(x, str) and '.' in x and '/' not in x and ' ' not in x), None)
    if dom:
        try:
            from . import todo
            todo.sync(dom)
        except Exception:  # noqa: BLE001 - the checklist never breaks a step
            pass
    return out


@mcp.tool()
def todo_list(domain: str, include_done: bool = False) -> dict:
    """The site's checklist (also in the hotel-seo-lite side panel): what is still to do, grouped by activity, each
    task with an id and a kind (approve, apply, chrome, verify, hotel, run). Rebuilt from the saved results first.
    Read only."""
    from . import todo
    return _op(todo.listing, domain, not include_done)


@mcp.tool()
def todo_tick(domain: str, task_id: str, done: bool = True, note: str = '') -> dict:
    """Tick (or untick) one checklist task, e.g. a Chrome task Claude has done in wp-admin and checked on the page.
    Tasks the results show done are ticked by the code; this is for the others."""
    from . import todo
    return _op(todo.tick, domain, task_id, done, note)


@mcp.tool()
def onpage_capabilities(domain: str, refresh: bool = False) -> dict:
    """What the site's WordPress MCP can do for on-page work: SEO plugin, language plugin, page builder, cache, title
    templates, and each operation (read/write SEO meta, media alt, schema, content, translations, redirects, status,
    cache purge) with the tool it maps to or why it is unsupported (those changes become manual tasks). Cached 7 days."""
    from .onpage import capabilities
    return _op(lambda: capabilities.summary(capabilities.detect(domain, refresh)))


@mcp.tool()
def onpage_check(domain: str, activity: str, hotel: str = '', lang: str = '', pages: str = '',
                 wait_seconds: int = 45) -> dict:
    """Step check of /hotel-seo-lite on-page <activity>: find problems per hotel x language (default: every hotel and
    language; hotel / lang / pages (a path prefix such as /rooms/) narrow it). Writes check.json; never writes to the
    site. Background job: reads current values through the site's MCP."""
    from .onpage import engine
    job = _start_job('onpage_check', _op, engine.check, domain, activity, hotel or None, lang or None, pages or None)
    return _wait(job, wait_seconds)


@mcp.tool()
def onpage_worklist(domain: str, activity: str, offset: int = 0, limit: int = 40) -> dict:
    """Pages to draft, one entry per translation cluster with every language: current values, problems, keywords
    (from the keyword map, else Search Console), brand and hotel facts, plus the activity's drafting rules."""
    from .onpage import engine
    return _op(engine.worklist, domain, activity, offset, limit)


@mcp.tool()
def save_onpage_drafts(domain: str, activity: str, drafts: list[dict]) -> dict:
    """Save drafts for the current check. titles: [{url, title?, description?, keyword, why}] or {url, keep: true,
    reason}. Each is validated (width, script, keyword, brand, one keyword one page, uniqueness, stuffing, claims,
    copylint); rejected drafts come back with their errors: fix and send again."""
    from .onpage import engine
    return _op(engine.save_drafts, domain, activity, drafts)


@mcp.tool()
def onpage_propose(domain: str, activity: str) -> dict:
    """Build the change file from the saved drafts and the check (change-<id>.json), and render the proposal PDF and
    XLSX. Writes nothing to the site. Show the document; approval must come in a later user message."""
    from .onpage import engine
    return _op(_off_loop, engine.propose, domain, activity)


@mcp.tool()
def onpage_approve(domain: str, change_id: str, scope: dict | str, note: str) -> dict:
    """Record the user's approval of a change. Call ONLY in a turn that follows the user's explicit approval message,
    never in the same turn as onpage_propose; note quotes their words. scope: "all" | {"langs": [...]} |
    {"hotels": [...]} | {"items": [...]}, optionally with "exclude": [item ids]. Languages listed in site.json
    review_required must be named ({"langs": ["ar"]}); "all" does not cover them."""
    from .onpage import changes
    return _op(changes.approve, domain, change_id, scope, note)


@mcp.tool()
def onpage_apply(domain: str, change_id: str, confirm: str, wait_seconds: int = 45) -> dict:
    """Write an approved change to the site. confirm must equal the change id. Re-reads each live value first and
    skips anything changed on the site since the proposal; batches of 10 with before values saved; stops at the first
    error; purges the cache when the site can. Background job."""
    from .onpage import apply
    job = _start_job('onpage_apply', _op, apply.apply, domain, change_id, confirm)
    return _wait(job, wait_seconds)


@mcp.tool()
def onpage_undo(domain: str, batch_id: str, confirm: str, wait_seconds: int = 45) -> dict:
    """Restore the before values of one applied batch, only after the user confirms. confirm must equal the batch id.
    Items changed on the site since we wrote them are left alone and reported. Background job."""
    from .onpage import apply
    job = _start_job('onpage_undo', _op, apply.undo, domain, batch_id, confirm)
    return _wait(job, wait_seconds)


@mcp.tool()
def onpage_verify(domain: str, activity: str, ref: str, wait_seconds: int = 45) -> dict:
    """Check applied items (ref: change id or batch id): re-read through the site's MCP and fetch the public page.
    Each item is live, not-live or overridden (stored, but the public page shows something else). Background job."""
    from .onpage import verify
    job = _start_job('onpage_verify', _op, verify.verify, domain, activity, ref)
    return _wait(job, wait_seconds)


@mcp.tool()
def onpage_document(domain: str, change_id: str) -> dict:
    """Render (again) the PDF and XLSX for a change: every language of a page side by side."""
    from .onpage import document
    return _op(lambda: {'files': _off_loop(document.render_change, domain, change_id)})


@mcp.tool()
def onpage_image(domain: str, image: str) -> dict:
    """on-page alt-text: download a small copy of an image from the current check (image = the key from
    onpage_worklist, or its file name) and return the local file. Read that file to look at the image before writing
    its alt text; drafts are only accepted for images looked at this way. Only images on the hotel's own site."""
    from .onpage.activities import alt_text
    return _op(_off_loop, alt_text.fetch_image, domain, image)


@mcp.tool()
def onpage_status(domain: str) -> dict:
    """/hotel-seo-lite on-page status: per hotel x language, the last check per activity, open problems, changes
    proposed / applied / verified, and keyword coverage (high-priority searches whose target page has them in its
    title). One table plus PDF and XLSX."""
    from .onpage import engine
    return _op(_off_loop, engine.status, domain)


@mcp.tool()
def site_report(domain: str, hotel: str = '') -> dict:
    """/hotel-seo-lite report: the final report for the hotel (or the group, or one hotel with hotel=<slug>) from the
    results the other commands saved: changes made and seen live, problems still open and who fixes them, keywords,
    Business Profile scorecard, reviews, proposals waiting for approval, what was not checked. PDF + XLSX in
    <domain>/report/. Reads only saved files: no Google, Serper or WordPress calls."""
    from . import final_report
    return _op(_off_loop, final_report.build, domain, hotel or None)


def main():
    mcp.run()


if __name__ == '__main__':
    main()
