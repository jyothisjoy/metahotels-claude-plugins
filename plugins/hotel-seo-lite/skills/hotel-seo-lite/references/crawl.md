# /hotel-seo-lite crawl <domain>

1. Normalise the domain (no scheme, no `www.`).
2. `crawl_site("https://<domain>/", "<domain>/crawl-<YYYY-MM-DD>")`. Crawls take 10–30 min: while `state` is
   `running`, call `job_status(job_id)`. If the MCP server restarted, `list_crawls` + `export_crawl` recover it.
   Use `js=true` only if the plain crawl misses content.
3. Report: URL count, status codes, and the path to `overview.md`. Read details with `read_crawl_file`.
