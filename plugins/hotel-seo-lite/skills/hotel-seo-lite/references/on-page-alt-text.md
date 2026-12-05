# on-page alt-text: image descriptions

```
/hotel-seo-lite on-page alt-text <domain> [check|propose|apply <change-id>|verify [<batch-id>]|undo <batch-id>]
```

The alt text of the images on the hotel's pages, per image and language. The lifecycle, approval rule and files
are the engine's (`references/on-page.md`). This page covers only what alt-text adds.

## What check flags
Check reads the images each page shows, from the crawl (what Google sees). It matches each image to the media
library through the site's WordPress MCP. One image in several sizes (`pool-1024x683.jpg`, `pool-300x200.jpg`)
counts as one image.

- **No description:** no alt attribute, or `alt=""` on a content image.
- **A file name:** "IMG_2231", "DSC0045", "pool-view-2.jpg", or the image's own file name.
- **Starts "image of":** also "photo of", "изображение", "صورة", "Bild von" and so on.
- **The same description on different images** in one language.
- **Another language:** for example English alt text on an Arabic page. This is common when the site shares one
  image across every language.
- **Over 125 characters.**
- **Reads like a keyword list:** a word repeated three or more times, or a list of commas.

Left out as decorative (counted in the document, never flagged):
- SVG icons, and images 48 px or smaller;
- spacers and icons by file name;
- `role="presentation"` and `aria-hidden`;
- tracking pixels and images from other websites.

## Look at every image first
Call `onpage_image(domain, image)` with the key from the worklist, or its file name. It downloads a small copy
(the 300 px size when the site has one) and returns a local file. **Read that file** to see the image. Drafts are
rejected for images nobody looked at this way. It only downloads from the hotel's own site.

## Drafting rules
1. **Say what the image shows,** in the page's language, written natively, in at most 125 characters. Name the
   room, view, food or place, plus the detail that makes it this hotel's: "Deluxe room with a balcony over the
   pool". It is not a caption and not a sales line.
2. **The hotel name** only when it is in the picture (a sign, the facade).
3. **A keyword only when it truly describes the image,** and only one of the keywords of the pages the image is
   on. Put it in `keyword`. Otherwise leave `keyword` out.
4. **No "image of" / "photo of",** no file names, no keyword lists, no prices, dates or "best", no facts that would
   need `[CONFIRM]`.
5. **Every language of an image together,** with the same content.
6. **A decorative image** the check missed: `{"image": ..., "lang": ..., "decorative": true, "why": ...}`. Its alt
   text is left as it is.

## Draft format
One draft per image and language:
```json
{"image": "/wp-content/uploads/2026/01/pool.jpg", "lang": "ru",
 "alt": "Открытый бассейн с шезлонгами и пальмами", "why": "The text was a camera file name."}
```

## Apply: what can be written
- The media library's alt text (`write_media_alt`; on the adapter: `update-media`, 100 at a time). Undo restores it.
- **Shared media.** On most Polylang and WPML sites one image serves every language, so it has one alt text. Only
  the main language is written. Every other language becomes a web-team task with the text ready to paste:
  "turn on media translation (Polylang: Languages > Settings > Media; WPML: Media Translation), then paste this
  into the Arabic copy". If the site translates media, every language is written. Capabilities report
  `media_shared_across_languages`: shared, per-language or unknown. Unknown is handled like shared.
- **Web-team tasks** also cover:
  - images that are not in the media library (theme or page-builder files);
  - images whose alt text the page builder sets on the page itself. The page shows a different alt from the
    library's, so writing the library would change nothing.
- Verify fetches the public page and finds the image (any size). Overridden means the page still prints other alt
  text, usually the page builder or a stale cache.

## Status
`on-page status` adds an **Images to fix** column: each image with an open problem counts once per hotel ×
language, however many pages show it.
