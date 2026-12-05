# /hotel-seo-lite site <domain>

Show or correct the saved site: `<domain>/site.json`, which initiate-seo wrote and every later step reads.

1. **Show.** `edit_site("<domain>")` returns the registry as a table: hotel | city | country | paths by language |
   markets, with the site's languages above it. Show it as it is.
2. **Edit.** Turn what the user asks for into `edit_site("<domain>", changes)`. `hotel` can be the slug or the name.
   - `add_market` / `remove_market`: `[{hotel, country, lang}]`, e.g. `{"hotel": "rose-park", "country": "PL",
     "lang": "pl"}`. Codes are ISO 3166-1 alpha-2 and ISO 639-1.
   - `rename_hotel`: `[{hotel, name}]`.
   - `set_paths`: `[{hotel, lang, paths}]`, e.g. `{"hotel": "rose-park", "lang": "ru", "paths":
     ["/ru/oteli/rose-park/"]}`. Empty `paths` leaves that language out for the hotel.
   - `add_language`: `[{code, prefix}]`, e.g. `{"code": "de", "prefix": "/de/"}`.
   - `set_field`: `[{hotel, field, value}]`, for city, country, destination, mirai_id, booking_com_url,
     gbp_location, gsc_property, ga4_property, review_signoff (the name and role that end every Google review
     reply, e.g. "Ahmed, Guest Relations Manager") or review_contact (the email or phone offered to unhappy guests).
3. **Report.** Show what changed and the new table. When paths or languages changed, `edit_site` re-runs
   `partition_crawl` on the latest crawl by itself. Report its pages per hotel and language. If there is no crawl
   yet, say that the pages will be assigned after the next crawl.

Snapshots already taken are not changed. Suggest running initiate-seo again only when paths or languages changed
and the user needs fresh Search Console / GA4 slices.

Markets are a draft per destination (`data/markets.json`, "draft — review with MetaHotels"). Change them per hotel
here, not in that file, unless MetaHotels changes the defaults for every hotel.
