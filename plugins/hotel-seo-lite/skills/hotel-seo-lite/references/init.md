# /hotel-seo-lite init

Needs a shell (CLI or Code tab). In desktop chat run `health_check` and tell the user to run init from Claude Code.
The plugin root is two folders above the skill (`<plugin>/skills/hotel-seo-lite` → `<plugin>`).

1. **uv.** If `uv --version` fails: Windows `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`,
   macOS `curl -LsSf https://astral.sh/uv/install.sh | sh`; then use the full path it prints.
2. **Install:** `uv run --quiet --project "<plugin>/server" python "<plugin>/setup/init.py" --skip-google` (timeout 10 min;
   `PYTHONUTF8=1` on Windows): LibreCrawl (127.0.0.1:5057), Chromium, the desktop-app copy and the skill zip. If it
   says files are in use, ask the user to quit the Claude desktop app completely (tray icon → Quit) and run it again.
3. **Google sign-in** (GA4, Search Console read-only, Keyword Planner, Business Profile): `uv run --quiet
   --project "<plugin>/server" hotel-seo-ads-login --manager 437-179-3247`, then start `uv run --quiet --project
   "<plugin>/server" hotel-seo-auth` in the background. The user signs in as **metahotels.m@gmail.com** and allows
   everything (unverified app: Advanced → Go to MetaHotels SEO). If the tab opens in the wrong browser or in a
   profile without that account, stop it and start it again with `--no-browser`: it prints an `AUTH_URL: ...` line
   at once; give the user that link to open in the right browser **on this computer** (Google sends the answer back
   to 127.0.0.1:8085, which only works on this machine). Relay any
   `MISSING PERMISSIONS` line (run again, tick every box) and each `BUSINESS PROFILE <API>: not working` line with
   the enable link it prints. `gbp_api_check` repeats that test any time.
4. **API keys** go in the work folder's `.env`; the user adds them. Never read, print or type a key.
   - `MOZ_API=` — moz.com API, free plan.
   - `GEOAPIFY_KEY=` — myprojects.geoapify.com, free (`nearby_places`).
   - `SERPER_API=` — serper.dev (`serp_check`).
   - Per machine instead: `! uv run --quiet --project "<plugin>/server" hotel-seo-key-login moz|geoapify|serper`.
5. **Optional:** Bing Webmaster (links, sitemaps, extra keyword ideas): `BING_WEBMASTER_API_KEY=` in `.env`, from Bing
   Webmaster Tools → Settings → API access; or save it for every work folder (`! uv run --quiet --project "<plugin>/server" hotel-seo-bing-login`).
6. **sites.csv:** the exported site sheet saved as `sites.csv` in the work folder root (columns Website Name, App name,
   User name, App Password, Content endpoint). `sites_csv_status` shows incomplete rows by name.
7. **Check:** step 2's command with `--check`, then `health_check`. Tell the user what was set up; `/mcp` reconnects
   hotel-seo-lite-gsc / -ga4 after the sign-in.

Init never touches a website. Never commit, print or paste token files, keys or passwords.
