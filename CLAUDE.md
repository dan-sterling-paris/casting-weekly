# Casting Weekly

## Looking up productions (pipeline/)

`pipeline/productions.txt` is a queue. Each show is researched once. When asked to run the lookup, or when the
scheduled "Casting Weekly lookup" message arrives:

1. `git pull --no-edit origin claude/adoring-babbage-p2ckfa` so Dan's GitHub edits to the queue are included.
2. Run `python3 pipeline/todo.py`. Look up **only** the show lines it prints (lines starting `#` are notes).
   If it prints "Nothing new to look up", stop: no lookup, no publish, no notification.
   How many it prints is `shows_per_run` in `pipeline/settings.json`.
3. Run the `production-credits-lookup` skill on those lines. Save its JSON unchanged as `pipeline/lookups/<YYYY-MM-DD>-<n>.json`.
4. Run `python3 pipeline/todo.py done <that json file name> "<line>" ...` with the lines exactly as printed.
   This moves them from the queue to `pipeline/lookups/done.txt`.
5. Run `pip install -q -r pipeline/requirements.txt` (Splink; once per container), then
   `python3 pipeline/check_lookups.py && python3 pipeline/match_names.py && python3 pipeline/extract.py`.
   `check_lookups.py` keeps only credits their cited page confirms (the rest go to `pipeline/out/unconfirmed.json`);
   `match_names.py` uses Splink to merge spellings of one person (`pipeline/out/names.json`; Dan's
   `pipeline/name_rules.txt` with `same:` / `different:` lines overrides it); `extract.py` builds `site/artifact.html`
   (the artifact), the interactive network at `site/network/`, and (through `build_site.py`) the website: one page per
   production, person and venue under `site/`, `site/sitemap.xml`, and `robots.txt` / `ads.txt` at the repository root.
6. Commit and push to `claude/adoring-babbage-p2ckfa`. If the push is rejected, `git pull --no-edit` and push again. Never force-push.
   Then run `bash pipeline/push_main.sh` to copy the build onto `main`, which updates castingweekly.com (GitHub Pages).
   It copies `site/` to the root of `main`, so the site is served at castingweekly.com/ (old /site/… links are redirected
   by `404.html`). It never changes `proto.html` or `CNAME` on `main`, and never force-pushes.
7. Publish `site/artifact.html` with the Artifact tool to https://claude.ai/artifact/VeDkFx2Y9h3ykZVb2c8quL
   (same URL; read it first if this conversation hasn't published it). The site's own text must not mention
   crawling, scraping or AI.
8. On a scheduled run, send one PushNotification (under 200 characters): shows looked up, credits kept/rejected,
   casting director(s) found or "casting not stated", any credit resting on a single page, and any new name merge or review; say so if the push to `main` failed.

## Website, search and advertising (castingweekly.com)

`pipeline/build_site.py` writes plain HTML pages with their own URLs (`/productions/<slug>/`, `/people/<slug>/`,
`/venues/<slug>/`, list pages, about, terms, privacy, corrections), each with a unique title and description, a
canonical URL, Open Graph tags and schema.org data. Page URLs come from names and must stay stable: don't change `slug()`.
Settings in `pipeline/settings.json`:
- `site_url`: `https://castingweekly.com/` (the site moved from /site/ to the root on 1 Dec 2026).
- `search_indexing`: `true` since 1 Dec 2026 (launched). `false` keeps every page `noindex`. With `true`, pages become
  indexable and `robots.txt` points to the sitemap. Then submit `https://castingweekly.com/sitemap.xml` in Google
  Search Console.
- `adsense_client`: the AdSense publisher ID (`ca-pub-…`). When set, content pages load AdSense (Auto ads), `ads.txt` is
  written at the root and the privacy policy gains its advertising and cookies section. Ads are never loaded on the
  terms, privacy, corrections or network pages.
- `adsense_slot`: optional display ad unit ID; adds one labelled ad slot per content page.
UK/EEA visitors must get a consent message before ad cookies: that is Google's own "Privacy & messaging" GDPR message,
switched on in the AdSense account, not code here. The site's own text must not mention crawling, scraping or AI.

## Corrections and takedowns

Requests sent from castingweekly.com/corrections/ go to the `castingweekly-corrections` Supabase Edge Function,
which stores them in `public.castingweekly_corrections` in the Supabase project "dan-sterling-paris's Project"
(`oaltkxblacpjjecpauya`; columns include `status`: new, in progress, granted, declined, closed). The table has RLS on and
no browser access; read it with SQL or the Supabase dashboard. The site holds no Supabase key. If the function fails,
the form falls back to an email to privacy@castingweekly.com. The artifact's own takedown page stores requests from
signed-in visitors in the artifact's database (collection `takedowns`, one document per sender with a `requests`
subcollection). When Dan grants one,
add `remove: <name>` or `remove: <name> | <show>` to `pipeline/name_rules.txt`, run `python3 pipeline/extract.py`,
commit, push, run `bash pipeline/push_main.sh` (so the castingweekly.com copy updates too) and republish. The person or credit stays off the site on every later run.

Never research a line already in `done.txt`. To redo a show, Dan deletes its line from `done.txt` and adds it to the queue.
