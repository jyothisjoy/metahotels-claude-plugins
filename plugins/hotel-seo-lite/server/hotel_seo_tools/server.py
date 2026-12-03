"""hotel-seo-lite-tools: the MCP server behind the hotel-seo-lite skill.

Setup and health, LibreCrawl crawls, and the API handlers: Search Console URL inspection, Keyword Planner,
Bing Webmaster, Serper, OpenStreetMap / Geoapify places, Google Business Profile, and site WordPress MCP reads.
(Search Console and GA4 queries run as their own MCP servers: hotel-seo-lite-gsc / -ga4.)

Long tasks (crawls take 10-30 min) run as background jobs: the tool waits up to `wait_seconds`, then returns a
job id that job_status picks up. That keeps every call inside client timeouts, including the desktop app's.
"""
import csv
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
    elif kind in ('serp', 'index_status', 'snapshot'):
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
    """Wait for a background job (crawl, custom search, redirect test) and return its result."""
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
def detect_hotels(crawl_dir: str) -> dict:
    """Tell a hotel group from a single hotel by the site's page structure, and propose the hotels: a group has
    several hotel sections under one parent path (Hotel schema, booking links, sub-pages each); a single hotel covers
    the whole domain (paths ["/"]). Returns type ("group" / "single") and slug, name, paths, city, Mirai ID per
    hotel. Show it to the user to confirm, ask for each hotel's Booking.com URL, then save_group."""
    out = group.detect(crawl_dir)
    hs = out.get('hotels') or []
    out['type'] = 'single' if len(hs) == 1 and hs[0].get('paths') == ['/'] else 'group'
    return out


@mcp.tool()
def save_group(group_dir: str, group_info: dict, hotels: list[dict]) -> dict:
    """Write <domain>/site.json after the user confirmed the hotels. group_info: {name, site, gsc_property,
    ga4_property}. hotels: [{slug, name, paths, city, country, mirai_id, booking_com_url, gsc_property, ga4_property}].
    One hotel with paths ["/"] = single-hotel site: its files go straight into <domain>/ (no group/ or hotels/ folders,
    no Group Summary). A group gets <domain>/group/ for site-wide work and <domain>/hotels/<slug>/ per hotel.
    Returns "folders": use folders[slug] as <hotel dir> and folders["site"] as <site dir> in every later step."""
    try:
        reg = group.save(group_dir, group_info, hotels)
    except ValueError as e:
        return {'error': str(e)}
    folders = {h['slug']: str(group.hotel_dir(group_dir, h['slug'], reg)) for h in reg['hotels']}
    folders['site'] = str(group.site_dir(group_dir, reg))
    return {**reg, 'folders': folders}


@mcp.tool()
def partition_crawl(crawl_dir: str, group_dir: str) -> dict:
    """Assign every crawled page to a hotel (longest path prefix) or to 'group' (shared pages). Writes
    <crawl>/partition.json, which the agents, the keyword map and the report use."""
    return group.partition(crawl_dir, group_dir)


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
def gbp_reviews_pending(domain: str, slug: str, location: str = '', since_days: int = 0) -> dict:
    """Google reviews of one hotel that need a reply (no reply yet, or edited by the guest after the reply);
    since_days > 0 keeps only those written or edited in the last since_days days. Each with stars, date, the
    reviewer's display name and first name, language (en / ar / other), the review text (and Google's translation)
    and any existing reply. Writes <hotel dir>/gbp/review-replies-<date>.json (+ .md) for you to fill: one "reply" per
    review in the review's language, in the hotel's voice (rules in the file), or "skip": true. location defaults to
    the hotel's linked profile (gbp_link). Read-only: nothing is sent."""
    from . import gbp_reviews
    return _off_loop(gbp_reviews.pending, domain, slug, location, since_days)


@mcp.tool()
def gbp_review_drafts_check(file: str) -> dict:
    """Lint every reply in a review-replies drafts file: language matches the review, at most 600 characters, no
    prices / offers / codes / links, no surnames, booking or room numbers or other personal data, no arguing, an
    apology and a confirmed hotel email or phone (hotel-facts.json) for 1-2 star reviews, no AI tells or keyword
    stuffing. Problems block it; when there are none it writes the review sheet (review_sheet: <hotel dir>/Reports/
    <date>/NN - <Hotel> Review Replies (<date>).xlsx): every review with the plugin's reply, a yellow "Final reply"
    and "Send? (Yes / No)" the user or hotel edits (1-2 star reviews start as No). Show the user the 1-2 star ones
    first (show_user_first). Replies are posted only from that sheet: gbp_review_sheet_import."""
    from . import gbp_reviews
    try:
        return gbp_reviews.check_drafts(file)
    except (FileNotFoundError, ValueError) as e:
        return {'ready': False, 'error': str(e)}


@mcp.tool()
def gbp_review_sheet_import(xlsx: str) -> dict:
    """Read the edited review sheet (from gbp_review_drafts_check): the rows marked "Send? = Yes" that are not proposed
    yet, each "Final reply" linted again (problems block it). When clean, makes one gbp_write proposal of those
    replies (sends nothing) and writes "Proposed, change <id>" in the sheet's Status. Show the preview word for word;
    gbp_apply(change_file, confirm=change_id) only after the user approves that id in a later message."""
    from . import gbp_reviews
    try:
        return gbp_reviews.import_sheet(xlsx)
    except (FileNotFoundError, KeyError, ValueError) as e:
        return {'replies': 0, 'error': f'{type(e).__name__}: {e}'}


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
    """initiate-seo step 2: after crawl_site, save_group and partition_crawl, pull and save every free data source
    for each hotel of <domain>/site.json: Search Console (16 months by query, page, query+page, day, country, device),
    GA4 (12 months: totals, organic, AI assistants, by month, channel, source, landing page, device, country),
    Business Profile (links the profile by website if needed: report, photos, amenities), coordinates and nearby
    places, Keyword Planner volumes for the top Search Console queries; site-wide: URL inspection of every crawled URL and Bing Webmaster. Never calls Serper.
    Writes <domain>/snapshot-<date>/ and its manifest.json (each source ok / skipped with reason / error).
    Background job: 5-20 min; call job_status while state is "running"."""
    from . import snapshot
    job = _start_job('snapshot', snapshot.collect, domain, crawl_dir)
    return _wait(job, wait_seconds)


def main():
    mcp.run()


if __name__ == '__main__':
    main()
