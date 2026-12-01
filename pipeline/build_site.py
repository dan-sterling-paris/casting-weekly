"""Build the indexable website for castingweekly.com as plain HTML pages, one per production, person and venue.

Called by extract.py with the credits it has already filtered (takedowns removed, spellings merged). Writes:
  site/index.html                      home
  site/productions/, people/, casting-directors/, venues/   lists and one page per item
  site/about/, terms/, privacy/, corrections/                  standing pages
  site/assets/site.css, site.js, search.json                  shared files
  site/sitemap.xml, site/404.html (redirects old /site/… links), robots.txt and ads.txt at the repository root
  (push_main.sh copies site/ to the root of main)
The interactive network stays a single-page app at site/network/ (extract.py writes it); it is kept out of search
results because every person and production it shows already has its own page here.

Settings (pipeline/settings.json):
  site_url          absolute URL of the site's home, ending in /   (https://castingweekly.com/; push_main.sh serves site/ there)
  search_indexing   false keeps every page out of search results (noindex) until launch; true lets them in
  adsense_client    AdSense publisher ID, "ca-pub-…". Empty: no ad code anywhere and no ads.txt
  adsense_slot      optional ID of a responsive display ad unit. Empty: Auto ads decide placement on their own
  corrections_endpoint  URL the corrections form posts to (a Supabase Edge Function that stores the request).
                    Empty: the form only writes an email for the visitor to send
"""
import hashlib
import html
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlparse

PIPE = Path(__file__).resolve().parent
REPO = PIPE.parent
SITE = REPO / "site"
ROLES = ["Casting director", "Director", "Writer", "Composer", "Lyricist"]
ROLE_PL = {"Casting director": "Casting directors", "Director": "Directors", "Writer": "Writers",
           "Composer": "Composers", "Lyricist": "Lyricists"}
TYPES = ["London", "Touring", "Regional", "International", "Not stated"]
TYPE_TITLE = {"London": "London and the West End", "Touring": "UK tours", "Regional": "Regional theatre",
              "International": "International", "Not stated": "Venue not stated"}
CONTACT = "privacy@castingweekly.com"
GENERATED = ["productions", "people", "casting-directors", "venues", "about", "terms", "privacy", "corrections"]
TERMS_UPDATED, PRIVACY_UPDATED = "2026-11-17", "2026-11-30"


def esc(s):
    return html.escape(str(s), quote=True)


def slug(s):
    """Same rule as the network app's slug(), so old #person-… and #show-… links map onto these pages."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not 0x300 <= ord(c) <= 0x36F).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "x"


def venue_type(v):
    if not v or re.search(r"not stated", v, re.I):
        return "Not stated"
    if re.search(r"tour", v, re.I):
        return "Touring"
    if re.search(r"london", v, re.I):
        return "London"
    if re.search(r"new york|broadway", v, re.I):
        return "International"
    return "Regional"


def plural(n, one, many=None):
    return "%d %s" % (n, one if n == 1 else (many or one + "s"))


def fmt_date(d):
    y, m, dd = (int(x) for x in d.split("-"))
    return "%d %s %d" % (dd, ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1], y)


def and_list(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def clip(text, n=158):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0].rstrip(",;:·-–")
    return cut + "…"


def domain(u):
    return re.sub(r"^www\.", "", urlparse(u).netloc)


# ---------------------------------------------------------------- model

class Person:
    def __init__(self, name):
        self.name, self.credits, self.roles, self.aka, self.prods = name, [], set(), set(), []
        self.cd = False
        self.slug = ""

    @property
    def path(self):
        return "people/%s/" % self.slug

    def role_list(self):
        return [r for r in ROLES if r in self.roles]


class Prod:
    def __init__(self, label, show, venue):
        self.label, self.show, self.venue, self.type = label, show, venue, venue_type(venue)
        self.credits, self.urls, self.batch = [], [], 0
        self.slug = ""
        self.team = {}

    @property
    def path(self):
        return "productions/%s/" % self.slug

    @property
    def place(self):
        return "Venue not stated" if self.type == "Not stated" else self.venue


class Venue:
    def __init__(self, name):
        self.name, self.prods, self.slug = name, [], ""
        self.type = venue_type(name)

    @property
    def path(self):
        return "venues/%s/" % self.slug


def model(edges):
    people, prods, venues = {}, {}, {}
    for e in edges:
        p = people.setdefault(e["person"], Person(e["person"]))
        r = prods.get(e["production"])
        if not r:
            r = prods[e["production"]] = Prod(e["production"], e["show"], e["venue"])
            if r.type != "Not stated":
                venues.setdefault(e["venue"], Venue(e["venue"])).prods.append(r)
        p.credits.append(e)
        p.roles.add(e["role"])
        if r not in p.prods:
            p.prods.append(r)
        if e.get("credited_as"):
            p.aka.add(e["credited_as"])
        if e["role"] == "Casting director":
            p.cd = True
        r.credits.append(e)
        if e["url"] not in r.urls:
            r.urls.append(e["url"])
        r.batch = max(r.batch, e.get("batch") or 0)
    PEOPLE = sorted(people.values(), key=lambda p: p.name.lower())
    PRODS = sorted(prods.values(), key=lambda r: (r.show.lower(), r.venue.lower()))
    VENUES = sorted(venues.values(), key=lambda v: v.name.lower())
    for group, base in ((PEOPLE, lambda p: p.name), (PRODS, lambda r: r.label), (VENUES, lambda v: v.name)):
        used = set()
        for x in group:
            s = k = slug(base(x))
            i = 2
            while k in used:
                k, i = "%s-%d" % (s, i), i + 1
            used.add(k)
            x.slug = k
    for r in PRODS:
        for role in ROLES:
            names = []
            for c in r.credits:
                if c["role"] == role and c["person"] not in names:
                    names.append(c["person"])
            r.team[role] = [people[n] for n in names]
    return people, prods, PEOPLE, PRODS, VENUES


def collaborators(p, people):
    m = defaultdict(set)
    for r in p.prods:
        for c in r.credits:
            q = people[c["person"]]
            if q is not p:
                m[q].add(r.label)
    rank = lambda q: 0 if q.cd else 1 if "Director" in q.roles else 2
    return sorted(((q, len(s)) for q, s in m.items()), key=lambda x: (rank(x[0]), -x[1], x[0].name.lower()))


# ---------------------------------------------------------------- page shell

class Site:
    def __init__(self, settings, updated):
        self.url = settings.get("site_url", "https://castingweekly.com/site/").rstrip("/") + "/"
        self.base = urlparse(self.url).path              # "/site/"
        self.index = bool(settings.get("search_indexing", False))
        self.client = (settings.get("adsense_client") or "").strip()
        self.slot = (settings.get("adsense_slot") or "").strip()
        self.endpoint = (settings.get("corrections_endpoint") or "").strip()
        self.updated = updated
        self.pages = {}                                  # path -> (html, indexable)
        self.css_v = self.js_v = ""

    def href(self, path=""):
        return self.base + path

    def abs(self, path=""):
        return self.url + path

    def ad(self):
        """One responsive display unit, only when a slot ID is set. Auto ads place their own units otherwise."""
        if not (self.client and self.slot):
            return ""
        return ('<aside class="ad" aria-label="Advertisement"><p class="ad-l">Advertisement</p>'
                '<ins class="adsbygoogle" style="display:block" data-ad-client="%s" data-ad-slot="%s" '
                'data-ad-format="auto" data-full-width-responsive="true"></ins>'
                '<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></aside>' % (esc(self.client), esc(self.slot)))

    def page(self, path, title, desc, body, crumbs=None, ld=None, ads=True, index=True, og_type="website", nav=""):
        """Write one complete document. title is the page's own name; the site name is added once."""
        # the brand goes on only where it still fits in a results page (about 60 characters); the page's own name matters more
        full = title if title.startswith("Casting Weekly") or len(title) > 46 else title + " | Casting Weekly"
        canon = self.abs(path)
        robots = "index, follow, max-image-preview:large, max-snippet:-1" if (self.index and index) else "noindex, follow"
        graphs = []
        if crumbs:
            items = [("Casting Weekly", "")] + crumbs
            graphs.append({"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": n, "item": self.abs(p)} for i, (n, p) in enumerate(items)]})
        graphs += ld or []
        ld_html = ""
        if graphs:
            ld_html = '<script type="application/ld+json">%s</script>\n' % json.dumps(
                {"@context": "https://schema.org", "@graph": graphs}, ensure_ascii=False).replace("</", "<\\/")
        ad_head = ""
        if self.client:
            ad_head = '<meta name="google-adsense-account" content="%s">\n' % esc(self.client)
            if ads:
                ad_head += ('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=%s" '
                            'crossorigin="anonymous"></script>\n' % esc(self.client))
        crumb_html = ""
        if crumbs:
            parts = ['<a href="%s">Home</a>' % self.href()] + [
                ('<a href="%s">%s</a>' % (self.href(p), esc(n)) if i < len(crumbs) - 1 else '<span aria-current="page">%s</span>' % esc(n))
                for i, (n, p) in enumerate(crumbs)]
            crumb_html = '<nav class="crumbs" aria-label="Breadcrumb">%s</nav>\n' % ' <span aria-hidden="true">/</span> '.join(parts)
        navlinks = [("productions/", "Productions"), ("casting-directors/", "Casting directors"), ("people/", "People"),
                    ("venues/", "Venues"), ("network/", "Network"), ("about/", "About")]
        nav_html = "".join('<a href="%s"%s>%s</a>' % (self.href(p), ' aria-current="page"' if nav == p else "", n) for p, n in navlinks)
        doc = f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(full)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{esc(canon)}">
<meta name="theme-color" content="#07090c">
<meta name="color-scheme" content="dark">
<meta property="og:site_name" content="Casting Weekly">
<meta property="og:locale" content="en_GB">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canon)}">
<meta property="og:image" content="{esc(self.abs('assets/og.png'))}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Casting Weekly: who casts what in UK theatre">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{self.href('assets/favicon.svg')}" type="image/svg+xml">
<link rel="icon" href="{self.href('assets/favicon-48.png')}" type="image/png" sizes="48x48">
<link rel="apple-touch-icon" href="{self.href('assets/apple-touch-icon.png')}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap">
<link rel="stylesheet" href="{self.href('assets/site.css')}?v={self.css_v}">
{ad_head}{ld_html}</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap top-in">
<a class="brand" href="{self.href()}" aria-label="Casting Weekly home"><b>Casting Weekly<span>.</span></b></a>
<nav class="nav" id="nav" aria-label="Sections">{nav_html}</nav>
<div class="find" role="search"><label class="sr" for="q">Search people and productions</label>
<input id="q" type="search" autocomplete="off" placeholder="Search people or productions" aria-controls="hits" aria-autocomplete="list" aria-expanded="false">
<div class="hits" id="hits" role="listbox" hidden></div></div>
<button type="button" class="menu" id="menu" aria-expanded="false" aria-controls="nav">Menu</button>
</div></header>
<main id="main" class="wrap">
{crumb_html}{body}
</main>
<footer class="foot"><div class="wrap">
<p class="foot-note">Our best attempt from public sources. Credits may be incomplete, out of date or wrong: check the linked source before you rely on one.</p>
<nav class="foot-links" aria-label="Site">
<a href="{self.href('productions/')}">Productions</a><a href="{self.href('casting-directors/')}">Casting directors</a><a href="{self.href('people/')}">People</a><a href="{self.href('venues/')}">Venues</a>
<a href="{self.href('about/')}">About</a><a href="{self.href('terms/')}">Terms</a><a href="{self.href('privacy/')}">Privacy</a><a href="{self.href('corrections/')}">Corrections &amp; takedowns</a>
</nav>
<p class="foot-meta">&copy; 2026 Casting Weekly · Updated <time datetime="{self.updated}">{fmt_date(self.updated)}</time></p>
</div></footer>
<script src="{self.href('assets/site.js')}?v={self.js_v}" defer></script>
</body>
</html>
"""
        self.pages[path] = (doc, index)


# ---------------------------------------------------------------- fragments

def build(edges, queue, updated, settings):
    people, prods, PEOPLE, PRODS, VENUES = model(edges)
    S = Site(settings, updated)
    CDS = sorted([p for p in PEOPLE if p.cd], key=lambda p: (-len(p.prods), p.name.lower()))
    NOCD = [r for r in PRODS if not r.team["Casting director"]]
    SOURCES = {e["url"] for e in edges}
    venue_of = {v.name: v for v in VENUES}
    org = {"@type": "Organization", "@id": S.abs() + "#org", "name": "Casting Weekly", "url": S.abs(),
           "logo": S.abs("assets/logo.png"), "email": CONTACT}
    site_ld = {"@type": "WebSite", "@id": S.abs() + "#site", "name": "Casting Weekly", "url": S.abs(),
               "inLanguage": "en-GB", "publisher": {"@id": S.abs() + "#org"}}

    def plink(p, cls=""):
        return '<a class="lnk%s%s" href="%s">%s</a>' % (" cd" if p.cd else "", cls, S.href(p.path), esc(p.name))

    def rlink(r, label=None):
        return '<a class="lnk" href="%s">%s</a>' % (S.href(r.path), esc(label or r.show))

    def vlink(r):
        v = venue_of.get(r.venue)
        return '<a href="%s">%s</a>' % (S.href(v.path), esc(r.venue)) if v else '<span class="muted">%s</span>' % esc(r.place)

    def names(ps):
        return ", ".join(plink(p) for p in ps) if ps else ""

    def cast_cell(r):
        return names(r.team["Casting director"]) or '<span class="pill warn">Not stated</span>'

    def writers(r):
        seen = []
        for k in ("Writer", "Composer", "Lyricist"):
            for p in r.team[k]:
                if p not in seen:
                    seen.append(p)
        return seen

    def table(cols, rows, cls=""):
        num = lambda c: ' class="num"' if c.endswith("#") else ""
        head = "".join("<th scope=\"col\"%s>%s</th>" % (num(c), esc(c.rstrip("#"))) for c in cols)
        body = "".join("<tr>%s</tr>" % "".join('<td%s data-label="%s">%s</td>' % (num(cols[i]), esc(cols[i].rstrip("#")), cell)
                                                for i, cell in enumerate(row)) for row in rows)
        return '<div class="tbl%s"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, head, body)

    def src(url):
        return '<a class="src" href="%s" rel="noopener nofollow" target="_blank">%s<span class="sr"> (opens the source in a new tab)</span></a>' % (esc(url), esc(domain(url)))

    def person_ld(p, with_url=True):
        d = {"@type": "Person", "name": p.name}
        if with_url:
            d["url"] = S.abs(p.path)
        return d

    disclaimer = ('<aside class="disc"><p class="disc-h">Our best attempt, not the final word</p><p>Casting Weekly is compiled from '
                  'public sources: show and venue websites, producers\' announcements and the trade press. We publish a credit only '
                  'when its source states it, but sources can be wrong, change after we read them, or leave people out. Check the '
                  'linked source before you rely on a credit, and <a href="%s">tell us if something is wrong</a>.</p></aside>' % S.href("corrections/"))

    # ------------------------------------------------ production pages
    for r in PRODS:
        others = [x for x in PRODS if x is not r and x.show == r.show]
        cds = r.team["Casting director"]
        place = r.place
        where = (" on its " + r.venue) if r.type == "Touring" else (" at " + r.venue.split(",")[0]) if r.type != "Not stated" else ""
        title = "%s%s: casting director and creative team" % (r.show, " (%s)" % r.venue.split(",")[0] if r.type != "Not stated" else "")
        if len(title) > 60:
            title = "%s%s: casting and creatives" % (r.show, " (%s)" % r.venue.split(",")[0] if r.type != "Not stated" else "")
        if cds:
            lead = "%s cast %s%s." % (and_list([p.name for p in cds]), r.show, where)
        else:
            lead = "No casting director is named for %s%s in the sources so far." % (r.show, where)
        who = {}
        for k in ROLES[1:]:
            for p in r.team[k]:
                who.setdefault(p.name, []).append(k.lower())
        team = "; ".join("%s (%s)" % (n, and_list(rs)) for n, rs in who.items())
        lead2 = ("Creative team: %s." % team) if team else ""
        desc = clip("%s %s Every credit linked to its source." % (lead, lead2))
        team_rows = []
        for role in ROLES:
            cell = names(r.team[role]) or ('<span class="pill warn">Not stated</span>' if role == "Casting director" else '<span class="muted">—</span>')
            team_rows.append([esc(role), cell])
        creds = sorted(r.credits, key=lambda c: (ROLES.index(c["role"]), c["person"].lower()))
        cred_html = "".join(
            '<li class="cred"><span class="role%s">%s</span> %s <span class="prov">%s%s</span></li>' % (
                " cd" if c["role"] == "Casting director" else "", esc(c["role"]), plink(people[c["person"]]), src(c["url"]),
                ' <span class="muted">· credited as %s</span>' % esc(c["credited_as"]) if c.get("credited_as") else "")
            for c in creds)
        related = []
        for p in cds:
            more = [x for x in p.prods if x is not r]
            if more:
                related.append('<li>%s also cast %s</li>' % (plink(p), ", ".join(rlink(x, x.show + (" (%s)" % x.venue.split(",")[0] if x.type != "Not stated" else "")) for x in sorted(more, key=lambda x: x.show.lower())[:6])))
        body = f"""<header class="ph"><p class="eyebrow">{esc(TYPE_TITLE[r.type] if r.type != "Not stated" else "Production")}</p>
<h1>{esc(r.show)}{(' <span class="soft">' + esc(r.venue.split(",")[0] if r.type != "Touring" else r.venue) + '</span>') if r.type != "Not stated" else ""}</h1>
<p class="lede">{esc(lead)}{(" " + esc(lead2)) if lead2 else ""}</p>
<p class="chips"><span class="pill venue">{vlink(r)}</span><span class="pill">{esc(r.type)}</span><span class="pill">{esc(plural(len(r.urls), "source"))}</span></p>
</header>
<div class="cols">
<section class="card" aria-labelledby="team"><h2 id="team">Creative team</h2>{table(["Role", "Name"], team_rows, " kv")}
{"" if cds else '<p class="note">No casting director is credited for this production in the sources so far. It will appear here once a source names them.</p>'}</section>
<section class="card" aria-labelledby="src"><h2 id="src">Credits and sources</h2><ul class="creds">{cred_html}</ul>
<p class="report">Something wrong here? <a href="{S.href('corrections/')}?about={quote(r.show + ' (' + place + ')')}">Request a correction</a></p></section>
</div>
{S.ad()}
{('<section class="card" aria-labelledby="rel"><h2 id="rel">More from this casting team</h2><ul class="plain">' + "".join(related) + '</ul></section>') if related else ""}
{('<section class="card" aria-labelledby="oth"><h2 id="oth">Other productions of ' + esc(r.show) + '</h2><ul class="plain">' + "".join('<li>%s <span class="muted">· %s</span></li>' % (rlink(o, o.show + " (" + o.place + ")"), esc(o.type)) for o in others) + '</ul></section>') if others else ""}
{disclaimer}"""
        work = {"@type": "CreativeWork", "@id": S.abs(r.path) + "#work", "name": r.show, "url": S.abs(r.path),
                "inLanguage": "en-GB", "genre": "Theatre"}
        if r.type != "Not stated" and r.type != "Touring":
            work["locationCreated"] = {"@type": "Place", "name": r.venue.split(",")[0],
                                       "address": r.venue.split(",", 1)[1].strip() if "," in r.venue else r.venue}
        if r.team["Director"]:
            work["director"] = [person_ld(p) for p in r.team["Director"]]
        if r.team["Writer"]:
            work["author"] = [person_ld(p) for p in r.team["Writer"]]
        contrib = [{"@type": "Role", "roleName": role, "contributor": person_ld(p)}
                   for role in ("Casting director", "Composer", "Lyricist") for p in r.team[role]]
        if contrib:
            work["contributor"] = contrib
        work["citation"] = r.urls[:10]
        page_ld = {"@type": "WebPage", "@id": S.abs(r.path), "url": S.abs(r.path), "name": title, "description": desc,
                   "inLanguage": "en-GB", "isPartOf": {"@id": S.abs() + "#site"}, "mainEntity": {"@id": S.abs(r.path) + "#work"},
                   "dateModified": updated}
        S.page(r.path, title, desc, body, crumbs=[("Productions", "productions/"), (r.show, r.path)],
               ld=[page_ld, work, site_ld, org], og_type="article", nav="productions/")

    # ------------------------------------------------ person pages
    for p in PEOPLE:
        coll = collaborators(p, people)
        roles = p.role_list()
        creds = sorted(p.credits, key=lambda c: (ROLES.index(c["role"]), prods[c["production"]].show.lower()))
        prods_sorted = sorted(p.prods, key=lambda r: r.show.lower())
        main_role = roles[0]
        shows = (", ".join(r.show for r in prods_sorted[:3]) + " and more") if len(prods_sorted) > 3 else and_list([r.show for r in prods_sorted])
        if p.cd:
            lead = "%s is credited as casting director on %s on file, including %s." % (
                p.name, plural(len([r for r in p.prods if any(c["role"] == "Casting director" and c["person"] == p.name for c in r.credits)]), "production"), shows)
        else:
            lead = "%s is credited as %s on %s on file: %s." % (p.name, and_list([x.lower() for x in roles]), plural(len(p.prods), "production"), shows)
        title = "%s: %s credits" % (p.name, " and ".join(r.lower() for r in roles[:2]).capitalize())
        desc = clip(lead + " With the directors, writers and casting teams they work with, and a source for every credit.")
        cred_html = "".join(
            '<li class="cred"><span class="role%s">%s</span> %s <span class="muted">· %s</span> <span class="prov">%s%s</span></li>' % (
                " cd" if c["role"] == "Casting director" else "", esc(c["role"]), rlink(prods[c["production"]]),
                esc(prods[c["production"]].place), src(c["url"]),
                ' <span class="muted">· credited as %s</span>' % esc(c["credited_as"]) if c.get("credited_as") else "")
            for c in creds)
        coll_html = "".join('<li>%s%s</li>' % (plink(q), ' <small class="muted">×%d</small>' % n if n > 1 else "") for q, n in coll)
        vens = {r.venue for r in p.prods if r.type != "Not stated"}
        body = f"""<header class="ph"><p class="eyebrow">{esc(" · ".join(roles))}</p>
<h1>{esc(p.name)}</h1>
<p class="lede">{esc(lead)}</p>
{('<p class="muted">Also credited as ' + esc(", ".join(sorted(p.aka))) + '.</p>') if p.aka else ""}
<dl class="stats"><div><dt>Productions</dt><dd>{len(p.prods)}</dd></div><div><dt>Collaborators</dt><dd>{len(coll)}</dd></div><div><dt>Venues and tours</dt><dd>{len(vens)}</dd></div></dl>
</header>
<div class="cols">
<section class="card" aria-labelledby="creds"><h2 id="creds">Credits</h2><ul class="creds">{cred_html}</ul>
<p class="report">Is this you, and is something wrong? <a href="{S.href('corrections/')}?about={quote(p.name)}">Request a correction or removal</a></p></section>
<section class="card" aria-labelledby="with"><h2 id="with">Worked with</h2>{('<ul class="assoc">' + coll_html + '</ul>') if coll else '<p class="muted">No collaborators on file yet.</p>'}</section>
</div>
{S.ad()}
{disclaimer}"""
        person = {"@type": "Person", "@id": S.abs(p.path) + "#person", "name": p.name, "url": S.abs(p.path),
                  "jobTitle": roles[0] if len(roles) == 1 else roles,
                  "hasOccupation": [{"@type": "Occupation", "name": "Theatre " + r.lower()} for r in roles]}
        if p.aka:
            person["alternateName"] = sorted(p.aka)
        page_ld = {"@type": "ProfilePage", "@id": S.abs(p.path), "url": S.abs(p.path), "name": title, "description": desc,
                   "inLanguage": "en-GB", "isPartOf": {"@id": S.abs() + "#site"}, "mainEntity": {"@id": S.abs(p.path) + "#person"},
                   "dateModified": updated}
        section = ("Casting directors", "casting-directors/") if p.cd else ("People", "people/")
        S.page(p.path, title, desc, body, crumbs=[section, (p.name, p.path)], ld=[page_ld, person, site_ld, org],
               og_type="profile", nav=section[1])

    # ------------------------------------------------ venue pages
    for v in VENUES:
        rows = sorted(v.prods, key=lambda r: r.show.lower())
        cds = []
        for r in rows:
            for p in r.team["Casting director"]:
                if p not in cds:
                    cds.append(p)
        touring = v.type == "Touring"
        title = "%s: productions and casting directors" % (v.name.capitalize() if touring else v.name)
        if len(title) > 60:
            title = "%s: productions and casting" % (v.name.capitalize() if touring else v.name)
        lead = ("%s on file %s, with their casting directors and creative teams." % (
            plural(len(rows), "production"), "touring as " + v.name if touring else "at " + v.name))
        if cds:
            lead += " Casting by " + and_list([p.name for p in cds[:4]]) + (" and others." if len(cds) > 4 else ".")
        body = f"""<header class="ph"><p class="eyebrow">{esc(TYPE_TITLE[v.type])}</p><h1>{esc(v.name if touring else v.name.split(",")[0])}</h1>
<p class="lede">{esc(lead)}</p>{"" if touring or "," not in v.name else '<p class="muted">' + esc(v.name) + '</p>'}</header>
<section class="card" aria-labelledby="pl"><h2 id="pl">Productions</h2>{table(["Production", "Casting", "Director", "Writers"], [[rlink(r), cast_cell(r), names(r.team["Director"]) or '<span class="muted">—</span>', names(writers(r)) or '<span class="muted">—</span>'] for r in rows])}</section>
{S.ad()}
{disclaimer}"""
        place = {"@type": "Place" if touring else "PerformingArtsTheater", "name": v.name.split(",")[0], "url": S.abs(v.path)}
        if not touring and "," in v.name:
            place["address"] = v.name.split(",", 1)[1].strip()
        page_ld = {"@type": "CollectionPage", "@id": S.abs(v.path), "url": S.abs(v.path), "name": title, "description": clip(lead),
                   "inLanguage": "en-GB", "isPartOf": {"@id": S.abs() + "#site"}, "about": place,
                   "mainEntity": {"@type": "ItemList", "numberOfItems": len(rows), "itemListElement": [
                       {"@type": "ListItem", "position": i + 1, "url": S.abs(r.path), "name": r.show} for i, r in enumerate(rows)]}}
        S.page(v.path, title, clip(lead), body, crumbs=[("Venues", "venues/"), (v.name.split(",")[0] if not touring else v.name, v.path)],
               ld=[page_ld, site_ld, org], nav="venues/")

    # ------------------------------------------------ lists
    def list_ld(path, name, desc, items):
        return {"@type": "CollectionPage", "@id": S.abs(path), "url": S.abs(path), "name": name, "description": desc,
                "inLanguage": "en-GB", "isPartOf": {"@id": S.abs() + "#site"},
                "mainEntity": {"@type": "ItemList", "numberOfItems": len(items), "itemListElement": [
                    {"@type": "ListItem", "position": i + 1, "url": S.abs(p), "name": n} for i, (n, p) in enumerate(items)]}}

    counts = {t: len([r for r in PRODS if r.type == t]) for t in TYPES}
    sections = []
    for t in TYPES:
        rows = [r for r in PRODS if r.type == t]
        if not rows:
            continue
        sections.append('<section class="card" id="%s" aria-labelledby="h-%s"><h2 id="h-%s">%s <small class="muted">%d</small></h2>%s</section>' % (
            slug(t), slug(t), slug(t), esc(TYPE_TITLE[t]), len(rows),
            table(["Production", "Venue", "Casting", "Director"],
                  [[rlink(r), vlink(r), cast_cell(r), names(r.team["Director"]) or '<span class="muted">—</span>'] for r in rows])))
    jump = " · ".join('<a href="#%s">%s (%d)</a>' % (slug(t), esc(TYPE_TITLE[t]), counts[t]) for t in TYPES if counts[t])
    desc = clip("Casting directors, directors and writers for %d UK theatre productions in the West End, on tour and in regional theatre. Every credit linked to its source." % len(PRODS))
    S.page("productions/", "UK theatre productions and their casting directors", desc,
           '<header class="ph"><h1>Productions</h1><p class="lede">%s productions on file with their casting directors and creative teams. %d have no casting credit in the sources yet, and are marked.</p><p class="jump">%s</p></header>%s%s%s' % (
               len(PRODS), len(NOCD), jump, sections[0] if sections else "", S.ad(), "".join(sections[1:])),
           crumbs=[("Productions", "productions/")], ld=[list_ld("productions/", "Productions", desc, [(r.show, r.path) for r in PRODS]), site_ld, org],
           nav="productions/")

    rows = []
    for p in CDS:
        dirs = [q for q, _ in collaborators(p, people) if "Director" in q.roles and not q.cd]
        rows.append([plink(p), str(len(p.prods)),
                     "<br>".join("%s <span class=\"muted\">· %s</span>" % (rlink(r), esc(r.place)) for r in sorted(p.prods, key=lambda r: r.show.lower())),
                     names(dirs[:6]) or '<span class="muted">—</span>'])
    desc = clip("%d casting directors working in UK theatre, ranked by productions on file, with the shows they cast and the directors they work with." % len(CDS))
    S.page("casting-directors/", "UK theatre casting directors and the shows they cast", desc,
           '<header class="ph"><h1>Casting directors</h1><p class="lede">%d casting directors credited across %d productions, busiest first, with the directors they work with.</p></header>%s%s%s' % (
               len(CDS), len(PRODS) - len(NOCD), table(["Casting director", "Productions#", "Credits", "Directors worked with"], rows), S.ad(), disclaimer),
           crumbs=[("Casting directors", "casting-directors/")],
           ld=[list_ld("casting-directors/", "Casting directors", desc, [(p.name, p.path) for p in CDS]), site_ld, org], nav="casting-directors/")

    letters = defaultdict(list)
    for p in PEOPLE:
        k = unicodedata.normalize("NFKD", p.name)[0].upper()
        letters[k if k.isalpha() else "#"].append(p)
    blocks = "".join('<section class="card letter" id="l-%s" aria-labelledby="h-l-%s"><h2 id="h-l-%s">%s</h2><ul class="people">%s</ul></section>' % (
        slug(L) or "other", slug(L) or "other", slug(L) or "other", esc(L),
        "".join('<li>%s <span class="muted">%s</span></li>' % (plink(p), esc(" · ".join(p.role_list()))) for p in letters[L]))
        for L in sorted(letters))
    jump = " ".join('<a href="#l-%s">%s</a>' % (slug(L) or "other", esc(L)) for L in sorted(letters))
    desc = clip("%d casting directors, directors, writers, composers and lyricists credited on UK theatre productions, with a source for every credit." % len(PEOPLE))
    S.page("people/", "People in UK theatre: casting directors, directors and writers", desc,
           '<header class="ph"><h1>People</h1><p class="lede">Everyone credited on a production on file, A to Z.</p><p class="jump az">%s</p></header>%s' % (jump, blocks),
           crumbs=[("People", "people/")], ld=[list_ld("people/", "People", desc, [(p.name, p.path) for p in PEOPLE]), site_ld, org], nav="people/")

    vt = defaultdict(list)
    for v in VENUES:
        vt[v.type].append(v)
    vblocks = "".join('<section class="card" aria-labelledby="v-%s"><h2 id="v-%s">%s</h2>%s</section>' % (
        slug(t), slug(t), esc(TYPE_TITLE[t]), table(["Venue or tour", "Productions#", "Casting directors"], [
            ['<a class="lnk" href="%s">%s</a>' % (S.href(v.path), esc(v.name)), str(len(v.prods)),
             names(list(dict.fromkeys(p for r in v.prods for p in r.team["Casting director"]))[:5]) or '<span class="muted">—</span>']
            for v in sorted(vt[t], key=lambda v: (-len(v.prods), v.name.lower()))])) for t in TYPES if vt[t])
    desc = clip("%d UK theatres and tours, with the productions on file at each and the casting directors behind them." % len(VENUES))
    S.page("venues/", "UK theatres and tours: who casts there", desc,
           '<header class="ph"><h1>Venues and tours</h1><p class="lede">Where the productions on file play, and who casts them.</p></header>%s' % vblocks,
           crumbs=[("Venues", "venues/")], ld=[list_ld("venues/", "Venues", desc, [(v.name, v.path) for v in VENUES]), site_ld, org], nav="venues/")

    # ------------------------------------------------ home
    latest_batch = max([r.batch for r in PRODS] or [0])
    latest = sorted(PRODS, key=lambda r: (-r.batch, r.show.lower()))[:8]
    top = CDS[:8]
    figs = [(len(PRODS), "Productions"), (len(CDS), "Casting directors"), (len(PEOPLE) - len(CDS), "Creatives"),
            (len(edges), "Sourced credits"), (len(SOURCES), "Public sources")]
    queue_html = "".join("<li>%s</li>" % esc(q) for q in queue[:8]) + ("<li class=\"muted\">and %d more</li>" % (len(queue) - 8) if len(queue) > 8 else "")
    cd_html = "".join('<li>%s <span class="muted">%s</span><span class="chips">%s</span></li>' % (
        plink(p), esc(plural(len(p.prods), "production")),
        "".join('<a class="pill prod" href="%s">%s</a>' % (S.href(r.path), esc(r.show + (" (tour)" if r.type == "Touring" and [x.show for x in p.prods].count(r.show) > 1 else "")))
                for r in sorted(p.prods, key=lambda r: r.show.lower())[:5]))
        for p in top)
    desc = clip("Who casts what in UK theatre. The casting directors behind West End, touring and regional productions, and the directors, writers and composers they work with, every credit linked to its source.")
    body = f"""<section class="hero">
<p class="eyebrow">West End · UK tours · Regional</p>
<h1>Who casts what in UK theatre, <span class="soft">and who they cast it with.</span></h1>
<p class="lede">Casting Weekly maps the casting directors behind UK productions and the directors, writers and composers they work alongside. Every credit is traced to the public page that states it.</p>
<p class="ctas"><a class="btn primary" href="{S.href('casting-directors/')}">Browse casting directors</a><a class="btn" href="{S.href('productions/')}">Browse productions</a><a class="btn" href="{S.href('network/')}">Explore the network</a></p>
</section>
<dl class="figs">{"".join('<div><dt>%s</dt><dd>%d</dd></div>' % (l, v) for v, l in figs)}</dl>
<div class="cols">
<section class="card" aria-labelledby="h-cd"><h2 id="h-cd">Most active casting directors</h2><ol class="cds">{cd_html}</ol><p><a class="more" href="{S.href('casting-directors/')}">All casting directors</a></p></section>
<section class="card" aria-labelledby="h-new"><h2 id="h-new">Latest productions</h2>{table(["Production", "Venue", "Casting"], [[rlink(r), esc(r.place), cast_cell(r)] for r in latest])}<p><a class="more" href="{S.href('productions/')}">All productions</a></p></section>
</div>
{S.ad()}
<div class="cols">
<section class="card" aria-labelledby="h-cov"><h2 id="h-cov">From the West End to the regions</h2><ul class="tiles">{"".join('<li><a href="%s#%s"><b>%d</b><span>%s</span></a></li>' % (S.href('productions/'), slug(t), counts[t], esc(TYPE_TITLE[t])) for t in ("London", "Touring", "Regional"))}</ul>
<h3 class="lbl">Coming next · {len(queue)}</h3>{('<ul class="queue">' + queue_html + '</ul>') if queue else '<p class="muted">Nothing queued.</p>'}</section>
<section class="card" aria-labelledby="h-how"><h2 id="h-how">How a credit gets here</h2><ol class="steps">
<li>A production is added by title and venue or tour.</li>
<li>Its casting director, director and writers are found in public sources: the show's own site, the venue, producers' announcements and the trade press.</li>
<li>A credit is published only when the cited page names that person in that role for that production. Anything less is left out.</li>
<li>Different spellings of one person's name are matched, so each person has one page. The original spelling stays on every credit.</li></ol>
<p class="muted">Named here and something's wrong? <a href="{S.href('corrections/')}">Request a correction or removal</a>.</p></section>
</div>
{disclaimer}
<script>/* links shared before the site had its own pages: /site/#person-… and /site/#show-… */
(function(){{var h=decodeURIComponent(location.hash.slice(1)),b="{S.base}",m={{overview:"",network:"network/",productions:"productions/",people:"people/","casting-directors":"casting-directors/",about:"about/",terms:"terms/",privacy:"privacy/",takedown:"corrections/"}};
var t=h in m?m[h]:/^person-/.test(h)?"people/"+h.slice(7)+"/":/^show-/.test(h)?"productions/"+h.slice(5)+"/":null;if(t!==null&&h)location.replace(b+t);}})();
addEventListener("hashchange",function(){{location.reload();}});</script>"""
    S.page("", "Casting Weekly: who casts what in UK theatre", desc, body, ld=[
        {"@type": "WebPage", "@id": S.abs(), "url": S.abs(), "name": "Casting Weekly", "description": desc, "inLanguage": "en-GB",
         "isPartOf": {"@id": S.abs() + "#site"}, "about": {"@id": S.abs() + "#org"}, "dateModified": updated}, site_ld, org])

    # ------------------------------------------------ standing pages
    sections_html = lambda secs: "".join('<section><h2>%s</h2>%s</section>' % (esc(h), b) for h, b in secs)
    P = lambda t: "<p>%s</p>" % t
    UL = lambda items: "<ul>%s</ul>" % "".join("<li>%s</li>" % i for i in items)
    about = f"""<header class="ph"><h1>About Casting Weekly</h1><p class="lede">Casting Weekly maps who casts what in UK theatre, and who they work with.</p></header>
{disclaimer}
<div class="prose">
<h2>How a credit gets here</h2><ol class="steps">
<li>A production is added to the research queue by title and venue or tour.</li>
<li>Its casting director, director and writers are found in public sources: the show's own site, the venue's page, producers' announcements and the trade press.</li>
<li>A credit is published only when the cited page names that person in that role for that production. Anything less is left out.</li>
<li>Different spellings of one person's name are matched and shown under one name. The original spelling stays on each credit.</li></ol>
<h2>Reading a credit</h2>
<p>Each credit links to the public page it comes from. Productions of the same show at different venues, or on different tours, are kept separate, because each has its own team.</p>
<p>A casting director marked “Not stated” means no source read so far names one. It does not mean the production has none.</p>
<h2>Corrections and removal</h2>
<p>If you're named here and something is wrong, or you'd rather not be listed, <a href="{S.href('corrections/')}">send a correction or takedown request</a>. See also our <a href="{S.href('terms/')}">terms</a> and <a href="{S.href('privacy/')}">privacy policy</a>.</p>
<h2>Contact</h2><p>Email <a href="mailto:{CONTACT}">{CONTACT}</a>.</p>
<p class="muted">Data updated {fmt_date(updated)} · {plural(len(SOURCES), "public source")}.</p>
</div>"""
    S.page("about/", "About Casting Weekly", "How Casting Weekly compiles UK theatre casting credits from public sources, how to read a credit, and how to ask for a correction.",
           about, crumbs=[("About", "about/")], ld=[{"@type": "AboutPage", "@id": S.abs("about/"), "url": S.abs("about/"),
                                                      "name": "About Casting Weekly", "isPartOf": {"@id": S.abs() + "#site"}}, site_ld, org],
           nav="about/")

    terms = [
        ("Who we are", P("Casting Weekly (“we”, “us”) runs this site. You can contact us at <a href=\"mailto:%s\">%s</a>." % (CONTACT, CONTACT))),
        ("What the site is", P("Casting Weekly is a reference of professional credits in UK theatre: who cast, directed and wrote which productions, and where. It is compiled from publicly available sources, and every credit links to the page it comes from.")),
        ("Our best attempt, not a guarantee", P("We take care to publish a credit only when its source states it, but we cannot promise the information is complete, accurate or current. Sources can contain mistakes, change after we read them, or leave people out, and we can make mistakes too.")
         + P("The site is provided “as is” for general information. It is not professional advice. Check the linked source, or the production itself, before you rely on a credit for anything that matters, such as a submission, a contract or a public statement.")),
        ("Using the site", UL(["Use it for your own professional research and reference.",
                               "Don't copy or republish the site's content in bulk, or build a competing database from it, without our written permission.",
                               "Don't use it to harass, discriminate against or contact people in ways they haven't invited.",
                               "Don't try to break, overload or get around how the site works."])),
        ("Content and links", P("The way the site is designed and organised belongs to us. The credits themselves are facts reported by others; the pages we link to belong to their owners, and we are not responsible for their content or availability.")),
        ("Advertising", P("The site is funded by advertising. Adverts are chosen and served by Google and are not endorsements by us.")) if S.client else None,
        ("Corrections and takedowns", P("If you're named here and think something is wrong, or you want a credit or your profile removed, use the <a href=\"%s\">corrections and takedowns page</a>. We review every request." % S.href("corrections/"))),
        ("Our liability", P("To the extent the law allows, we are not liable for any loss arising from your use of, or reliance on, the site or the sources it links to. Nothing in these terms limits liability that cannot be limited by law, including for death or personal injury caused by negligence, or for fraud.")),
        ("Changes", P("We may update these terms. The date at the top shows when they last changed. Continuing to use the site after a change means you accept the updated terms.")),
        ("Law", P("These terms are governed by the law of England and Wales, and the courts of England and Wales have jurisdiction.")),
    ]
    S.page("terms/", "Terms of use", "The terms for using Casting Weekly, a reference of UK theatre casting and creative credits.",
           '<header class="ph"><h1>Terms of use</h1><p class="lede">The rules for using Casting Weekly. By using the site you agree to them.</p><p class="muted">Last updated <time datetime="%s">%s</time></p></header><div class="prose legal">%s</div>' % (
               TERMS_UPDATED, fmt_date(TERMS_UPDATED), sections_html([s for s in terms if s])),
           crumbs=[("Terms", "terms/")], ads=False, ld=[site_ld, org])

    visiting = P("The site is hosted by GitHub, Inc. on GitHub Pages, which processes technical information such as your IP address to serve each page, under its own privacy policy.") + \
        P("Fonts load from Google Fonts, and the interactive network loads one code library from jsDelivr; both receive your IP address when your browser fetches them. We do not set our own cookies or use analytics. Your browser stores one preference on your device: the order you choose for the network's rows.")
    ads_secs = []
    if S.client:
        ads_secs = [
            ("Advertising and cookies",
             P("We show adverts through Google AdSense to pay for the site. Google and its partners use cookies and similar technologies to show adverts, to limit how often you see one, to measure how adverts perform and, if you agree, to show adverts based on your interests and your earlier visits to this and other websites.")
             + P("If you're in the UK, the European Economic Area or Switzerland, a consent message from Google asks for your choice before any of this happens, and you can change it at any time from the privacy link it adds to the page. If you say no, Google may still show non-personalised adverts, which use cookies only for purposes such as frequency capping, fraud prevention and measurement.")
             + P("Google's use of advertising cookies is described in <a href=\"https://policies.google.com/technologies/ads\" rel=\"noopener\">How Google uses cookies in advertising</a> and <a href=\"https://policies.google.com/technologies/partner-sites\" rel=\"noopener\">How Google uses information from sites or apps that use its services</a>. You can turn off personalised adverts in <a href=\"https://adssettings.google.com\" rel=\"noopener\">Google's ad settings</a>, and opt out of some other companies' interest-based adverts at <a href=\"https://www.youronlinechoices.eu\" rel=\"noopener\">youronlinechoices.eu</a>.")
             + P("We rely on your consent for these cookies where the law requires it (the Privacy and Electronic Communications Regulations and UK GDPR Article 6(1)(a)). Google acts as an independent controller for the information it collects.")),
        ]
        visiting = P("The site is hosted by GitHub, Inc. on GitHub Pages, which processes technical information such as your IP address to serve each page, under its own privacy policy.") + \
            P("Fonts load from Google Fonts, and the interactive network loads one code library from jsDelivr; both receive your IP address when your browser fetches them. We do not set our own cookies or use our own analytics. Your browser stores one preference on your device: the order you choose for the network's rows. Advertising cookies are described below.")
    privacy = [
        ("Who we are", P("Casting Weekly is the controller of the personal information described here. Contact us about privacy at <a href=\"mailto:%s\">%s</a>." % (CONTACT, CONTACT))),
        ("People named on the site", P("The site lists people who work in theatre, such as casting directors, directors, writers, composers and lyricists. For each person we hold only:")
         + UL(["their name as credited, and other spellings sources have used", "their professional role on each production",
               "the production, venue or tour", "a link to the public page that states the credit"])
         + P("We take this from publicly available sources: production and venue websites, producers' announcements and the trade press. We do not collect contact details, photographs or private information about the people listed.")),
        ("Why we hold it", P("We rely on legitimate interests (UK GDPR Article 6(1)(f)): providing the theatre industry with a reference of professional credits that have already been made public. We limit what we hold to professional credits, link every credit to its source, and remove information when asked where the balance favours the person named.")),
        ("How long we keep it", P("We keep a credit while it is useful as a reference. We remove or correct it when its source changes, when it turns out to be wrong, or when we accept a request to remove it.")),
        ("Your rights", P("If you're named on the site you can ask us to tell you what we hold, correct it, remove it, restrict how we use it, or object to our using it. Use the <a href=\"%s\">corrections and takedowns page</a> or email us. We will reply within one month." % S.href("corrections/"))
         + P("If you're unhappy with how we handle your information you can complain to the Information Commissioner's Office at <a href=\"https://ico.org.uk\" rel=\"noopener\">ico.org.uk</a>.")),
        ("Requests you send us", P("If you send a correction or takedown request we keep what you give us (your name, email address and the request) so we can deal with it and keep a record. We keep requests for up to two years after we close them.")
         + (P("Requests sent through the form are stored for us by Supabase, Inc., our database provider, on servers in London. Supabase processes them only on our instructions.") if S.endpoint else "")),
        ("Visiting the site", visiting),
    ] + ads_secs + [
        ("Sharing", P("We do not sell personal information or share it with anyone except the hosting, %sfont, code-library%s providers named above, or where the law requires it." % (
            "database, " if S.endpoint else "", " and advertising" if S.client else ""))),
        ("Changes", P("We will update this policy if what we do changes. The date at the top shows when it last changed.")),
    ]
    S.page("privacy/", "Privacy policy", "What personal information Casting Weekly holds, why, how %sand the choices you have." % ("advertising cookies are used, " if S.client else ""),
           '<header class="ph"><h1>Privacy policy</h1><p class="lede">What personal information Casting Weekly holds, why, and the choices you have.</p><p class="muted">Last updated <time datetime="%s">%s</time></p></header><div class="prose legal">%s</div>' % (
               PRIVACY_UPDATED, fmt_date(PRIVACY_UPDATED), sections_html(privacy)),
           crumbs=[("Privacy", "privacy/")], ads=False, ld=[site_ld, org])

    opts = "".join('<option value="%s"></option>' % esc(x) for x in [p.name for p in PEOPLE] + ["%s (%s)" % (r.show, r.place) for r in PRODS])
    corrections = f"""<header class="ph"><h1>Corrections and takedowns</h1><p class="lede">If you're named on Casting Weekly, you can ask us to correct a credit, remove a credit or remove your profile.</p></header>
<div class="cols">
<section class="card" aria-labelledby="h-form"><h2 id="h-form">Send a request</h2>
<form class="td" id="td" novalidate>
<div class="field"><label for="td-name">Your name</label><input id="td-name" name="name" required autocomplete="name"></div>
<div class="field"><label for="td-email">Your email</label><input id="td-email" name="email" type="email" required autocomplete="email"><p class="hint">We'll only use it to reply to this request.</p></div>
<div class="field"><label for="td-who">You are</label><select id="td-who" name="who"><option>The person named</option><option>Their agent or representative</option><option>Someone else</option></select></div>
<fieldset class="field"><legend>What would you like us to do?</legend>
<label class="radio"><input type="radio" name="action" value="Correct a credit" checked> Correct a credit</label>
<label class="radio"><input type="radio" name="action" value="Remove a credit"> Remove a credit</label>
<label class="radio"><input type="radio" name="action" value="Remove my profile"> Remove my profile</label></fieldset>
<div class="field"><label for="td-subject">Which person or production?</label><input id="td-subject" name="subject" list="td-list" required><p class="hint">Start typing a name or a show.</p></div>
<div class="field"><label for="td-details">Details</label><textarea id="td-details" name="details" rows="5"></textarea><p class="hint">What's wrong, and what it should say. A link to a source helps.</p></div>
<label class="check"><input type="checkbox" id="td-ok" name="ok" required> The information I've given is accurate.</label>
<div class="hp" aria-hidden="true"><label for="td-website">Leave this empty</label><input id="td-website" name="website" tabindex="-1" autocomplete="off"></div>
<p class="form-err" role="alert" hidden></p>
<button type="submit" class="btn primary">{"Send request" if S.endpoint else "Write the email"}</button>
<datalist id="td-list">{opts}</datalist>
</form>
<div class="td-result" id="td-result" aria-live="polite"></div>
</section>
<div class="stack">
<section class="card" aria-labelledby="h-next"><h2 id="h-next">What happens next</h2><ol class="steps">
<li>We check the request against the credit and its source.</li>
<li>We reply within one month, and sooner where we can.</li>
<li>If we remove a credit or a profile, we also stop it coming back when the site is updated.</li></ol></section>
<section class="card" aria-labelledby="h-mail"><h2 id="h-mail">Prefer email?</h2><p>Write to <a href="mailto:{CONTACT}">{CONTACT}</a> with your name, the person or production, and what you'd like changed.</p></section>
</div></div>"""
    S.page("corrections/", "Corrections and takedowns", "Ask Casting Weekly to correct a credit, remove a credit or remove your profile. We reply within one month.",
           corrections, crumbs=[("Corrections and takedowns", "corrections/")], ads=False, ld=[site_ld, org])

    # ------------------------------------------------ write
    write(S, PEOPLE, PRODS)
    return {"pages": len(S.pages), "people": {p.name: p.slug for p in PEOPLE}, "prods": {r.label: r.slug for r in PRODS}}


def write(S, PEOPLE, PRODS):
    assets = SITE / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "site.css").write_text(CSS)
    js = JS % {"base": S.base, "contact": CONTACT, "endpoint": S.endpoint}
    (assets / "site.js").write_text(js)
    S.css_v = hashlib.sha1(CSS.encode()).hexdigest()[:8]
    S.js_v = hashlib.sha1(js.encode()).hexdigest()[:8]
    search = [{"n": p.name, "k": "Casting director" if p.cd else " · ".join(p.role_list()), "u": S.href(p.path), "x": " ".join(sorted(p.aka)), "w": 0 if p.cd else 1}
              for p in PEOPLE] + [{"n": r.show, "k": r.place, "u": S.href(r.path), "x": r.venue, "w": 2} for r in PRODS]
    (assets / "search.json").write_text(json.dumps(search, ensure_ascii=False, separators=(",", ":")))
    # the versions are only known now, so the pages are rendered last: re-render each document's asset links
    for d in GENERATED:
        tgt = SITE / d
        if tgt.exists():
            for f in sorted(tgt.rglob("index.html"), reverse=True):
                f.unlink()
            for f in sorted(tgt.rglob("*"), reverse=True):
                if f.is_dir() and not any(f.iterdir()):
                    f.rmdir()
            if tgt.exists() and not any(tgt.iterdir()):
                tgt.rmdir()
    dates_file = PIPE / "out" / "page_dates.json"
    dates = json.loads(dates_file.read_text()) if dates_file.exists() else {}
    today = S.updated
    urls = []
    for path, (doc, index) in sorted(S.pages.items()):
        doc = re.sub(r"site\.css\?v=[0-9a-f]*", "site.css?v=" + S.css_v, doc)
        doc = re.sub(r"site\.js\?v=[0-9a-f]*", "site.js?v=" + S.js_v, doc)
        f = SITE / path / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(doc)
        # lastmod moves only when what the page says changes (the footer date and asset versions do not count)
        body = re.sub(r'<p class="foot-meta">.*?</p>|\?v=[0-9a-f]+|"dateModified": "[^"]*"', "", doc)
        h = hashlib.sha1(body.encode()).hexdigest()
        if dates.get(path, [None])[0] != h:
            dates[path] = [h, today]
        if index:
            urls.append((S.abs(path), dates[path][1]))
    for gone in [p for p in dates if p not in S.pages]:
        del dates[gone]
    dates_file.write_text(json.dumps(dates, indent=0, sort_keys=True))
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += ["<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (esc(u), d) for u, d in urls]
    sm.append("</urlset>")
    (SITE / "sitemap.xml").write_text("\n".join(sm) + "\n")
    # GitHub Pages serves 404.html for any missing path: send the old castingweekly.com/site/… addresses to their new home
    legacy = "" if S.base == "/site/" else (
        '<script>(function(){var p=location.pathname,o="/site";'
        'if(p===o||p.indexOf(o+"/")===0)location.replace(%s+p.slice(o.length+1)+location.search+location.hash);})();</script>\n'
        % json.dumps(S.base))
    (SITE / "404.html").write_text(
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>Page not found · Casting Weekly</title>\n<meta name="robots" content="noindex">\n' + legacy +
        '<link rel="stylesheet" href="%s?v=%s">\n</head>\n<body>\n<main class="wrap" style="padding:4rem 0">\n'
        '<h1>Page not found</h1>\n<p><a href="%s">Go to the Casting Weekly home page</a></p>\n</main>\n</body>\n</html>\n'
        % (esc(S.href("assets/site.css")), S.css_v, esc(S.base)))
    robots =["# castingweekly.com", "User-agent: *", "Allow: /", ""]
    if S.index:
        robots.append("Sitemap: %s" % S.abs("sitemap.xml"))
    (REPO / "robots.txt").write_text("\n".join(robots).rstrip() + "\n")
    ads = REPO / "ads.txt"
    if S.client:
        ads.write_text("google.com, %s, DIRECT, f08c47fec0942fa0\n" % S.client.replace("ca-pub-", "pub-"))
    elif ads.exists():
        ads.unlink()


# ---------------------------------------------------------------- shared assets

CSS = r"""/* Casting Weekly: the dark look of the holding page and the network app, for plain pages */
:root{--bg:#07090c;--bg2:#0a0d12;--panel:#0d1117;--panel2:#121821;--line:#1a212b;--line2:#27313d;--text:#eef1f4;--dim:#9aa3ad;--faint:#6b7580;
--accent:#5eead4;--accent-soft:rgba(94,234,212,.12);--cd:#c4b5fd;--cd-soft:rgba(167,139,250,.14);--warn:#fdba74;--warn-soft:rgba(253,186,116,.12);
--mono:"JetBrains Mono",ui-monospace,Menlo,Consolas,monospace;--sans:Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color-scheme:dark}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-underline-offset:3px}
a:hover{color:#99f6e4}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
[hidden]{display:none!important}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip{position:absolute;left:12px;top:-60px;background:var(--accent);color:var(--bg);padding:8px 12px;border-radius:6px;z-index:50;font-weight:600}
.skip:focus{top:12px}
.wrap{max-width:1180px;margin:0 auto;padding-left:max(16px,env(safe-area-inset-left));padding-right:max(16px,env(safe-area-inset-right))}
.muted{color:var(--dim)}
small{font-size:.85em}

/* header */
.top{position:sticky;top:0;z-index:20;background:rgba(10,13,18,.94);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.top-in{display:flex;align-items:center;gap:18px;min-height:58px;flex-wrap:wrap}
.brand{text-decoration:none;color:var(--text);white-space:nowrap}
.brand b{font:600 16px var(--sans);letter-spacing:.02em}
.brand b span{color:var(--accent)}
.nav{display:flex;gap:2px;flex-wrap:wrap}
.nav a{padding:6px 10px;border-radius:6px;color:var(--dim);text-decoration:none;font-weight:500;font-size:14px}
.nav a:hover{color:var(--text)}
.nav a[aria-current="page"]{color:var(--text);background:var(--panel2);box-shadow:inset 0 -2px 0 var(--accent)}
.find{position:relative;margin-left:auto;width:min(280px,100%)}
.find input{width:100%;background:var(--panel);border:1px solid var(--line2);border-radius:6px;padding:8px 10px;font:13px var(--mono);color:var(--text)}
.hits{position:absolute;top:calc(100% + 6px);left:0;right:0;background:var(--panel);border:1px solid var(--line2);border-radius:8px;box-shadow:0 20px 50px rgba(0,0,0,.6);overflow:hidden;z-index:30}
.hits a{display:flex;justify-content:space-between;gap:10px;padding:9px 12px;color:var(--text);text-decoration:none;border-top:1px solid var(--line)}
.hits a:first-child{border-top:0}
.hits a[aria-selected="true"],.hits a:hover{background:var(--panel2)}
.hits small{color:var(--faint);font-family:var(--mono);font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:45%}
.menu{display:none;margin-left:auto;background:none;border:1px solid var(--line2);border-radius:6px;padding:6px 12px;color:var(--text);font:inherit}
@media (max-width:880px){
  .menu{display:inline-block}
  .nav{display:none;order:9;width:100%;flex-direction:column;padding-bottom:10px}
  .nav.open{display:flex}
  .find{order:10;width:100%;margin:0 0 10px}
}

/* page */
main{padding-top:20px;padding-bottom:64px;display:flex;flex-direction:column;gap:26px;min-height:60vh}
.crumbs{font:12px var(--mono);color:var(--faint);display:flex;flex-wrap:wrap;gap:6px}
.crumbs a{color:var(--dim);text-decoration:none}
.crumbs a:hover{color:var(--text)}
.ph h1 .soft{color:var(--dim);font-weight:500;display:block;font-size:.55em;letter-spacing:-.01em;margin-top:6px}
.ph h1{font-size:clamp(28px,4.4vw,42px);line-height:1.12;letter-spacing:-.02em;margin:4px 0 10px;font-weight:600}
.eyebrow{font:500 12px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--accent);margin:0}
.lede{font-size:17px;color:#cfd5db;max-width:70ch;margin:0 0 10px}
h2{font-size:18px;margin:0 0 14px;font-weight:600}
h3.lbl,.lbl{font:500 11.5px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--faint);margin:20px 0 8px}
.jump{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:14px}
.jump.az{font-family:var(--mono);gap:4px 12px}
.cols{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:20px;align-items:start}
.stack{display:flex;flex-direction:column;gap:20px;min-width:0}
@media (max-width:880px){.cols{grid-template-columns:minmax(0,1fr)}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px;min-width:0}
.card>p:last-child{margin-bottom:0}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 0}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;border:1px solid var(--line2);font:12px var(--mono);color:var(--dim);text-decoration:none}
.pill a{color:inherit}
.pill.venue{color:var(--text)}
.pill.prod{color:var(--accent);border-color:rgba(94,234,212,.3)}
.pill.warn{color:var(--warn);background:var(--warn-soft);border-color:rgba(253,186,116,.35)}
.lnk{color:var(--text);text-decoration:none;font-weight:500;border-bottom:1px solid var(--line2)}
.lnk:hover{color:var(--accent);border-color:var(--accent)}
.lnk.cd{color:var(--cd)}
.more{font-weight:500;text-decoration:none}
.more::after{content:" →"}
.stats,.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px;margin:14px 0 0}
.stats div,.figs div{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;display:flex;flex-direction:column-reverse}
.stats dd,.figs dd{margin:0;font:600 24px var(--sans)}
.stats dt,.figs dt{font:12px var(--mono);color:var(--faint);text-transform:uppercase;letter-spacing:.06em}
.note{background:var(--warn-soft);border:1px solid rgba(253,186,116,.35);border-radius:8px;padding:10px 14px;color:#fde2c8;margin:14px 0 0}
.report{font-size:14px;color:var(--dim);margin:14px 0 0}

/* tables */
.tbl{overflow-x:auto;border:1px solid var(--line);border-radius:10px}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font:500 11.5px var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--faint);padding:10px 12px;border-bottom:1px solid var(--line);background:var(--bg2)}
td{padding:10px 12px;border-top:1px solid var(--line);vertical-align:top}
tr:first-child td{border-top:0}
.num{text-align:right;font-family:var(--mono)}
.tbl.kv td:first-child{color:var(--dim);width:40%}
@media (max-width:640px){
  .tbl:not(.kv) thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
  .tbl:not(.kv) tr{display:block;padding:10px 12px;border-top:1px solid var(--line)}
  .tbl:not(.kv) tr:first-child{border-top:0}
  .tbl:not(.kv) td{display:flex;gap:12px;padding:3px 0;border:0;text-align:left}
  .tbl:not(.kv) td::before{content:attr(data-label);flex:0 0 38%;font:11px var(--mono);text-transform:uppercase;letter-spacing:.05em;color:var(--faint);padding-top:3px}
}

/* credits */
.creds,.plain,.assoc,.people,.queue,.cds{list-style:none;margin:0;padding:0}
.cred{padding:10px 0;border-top:1px solid var(--line);display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}
.cred:first-child{border-top:0;padding-top:0}
.role{font:500 11px var(--mono);text-transform:uppercase;letter-spacing:.06em;color:var(--dim);background:var(--panel2);border-radius:4px;padding:2px 6px}
.role.cd{color:var(--cd);background:var(--cd-soft)}
.prov{flex-basis:100%;font-size:13px}
.src{font:12px var(--mono);color:var(--dim)}
.src::before{content:"↗ ";color:var(--accent)}
.plain li{padding:6px 0;border-top:1px solid var(--line)}
.plain li:first-child{border-top:0}
.assoc{display:flex;flex-wrap:wrap;gap:8px}
.assoc li{background:var(--panel2);border-radius:999px;padding:3px 10px;font-size:14px}
.assoc .lnk{border:0}
.people{columns:3 220px;column-gap:24px}
.people li{break-inside:avoid;padding:4px 0;font-size:14px}
.people .muted{font-size:12px}
.letter{scroll-margin-top:80px}
section[id]{scroll-margin-top:80px}
.cds li{padding:10px 0;border-top:1px solid var(--line);display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}
.cds li:first-child{border-top:0;padding-top:0}
.cds .chips{flex-basis:100%;margin:2px 0 0}
.queue li{font:13px var(--mono);color:var(--dim);padding:3px 0}
.tiles{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.tiles a{display:flex;flex-direction:column;background:var(--panel2);border-radius:10px;padding:12px;text-decoration:none;color:var(--text)}
.tiles b{font-size:24px}
.tiles span{font-size:12.5px;color:var(--dim)}
.steps{margin:0;padding-left:20px}
.steps li{margin:0 0 8px}

/* home */
.hero{padding:clamp(20px,5vw,56px) 0 0;max-width:820px}
.hero h1{font-size:clamp(32px,5.6vw,56px);line-height:1.05;letter-spacing:-.03em;margin:10px 0 16px;font-weight:600}
.hero .soft{color:var(--dim)}
.ctas{display:flex;flex-wrap:wrap;gap:10px;margin:18px 0 0}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:10px 16px;border-radius:8px;border:1px solid var(--line2);background:var(--panel2);color:var(--text);text-decoration:none;font-weight:500;cursor:pointer;font:inherit}
.btn:hover{border-color:var(--accent);color:var(--text)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--bg)}
.btn.primary:hover{background:#99f6e4;color:var(--bg)}

/* text pages */
.prose{max-width:72ch}
.prose h2,.legal h2{margin-top:26px}
.legal section:first-child h2{margin-top:0}
.disc{border:1px solid var(--line2);border-left:3px solid var(--warn);border-radius:10px;padding:14px 18px;background:var(--bg2);font-size:14px;color:var(--dim)}
.disc p{margin:0}
.disc .disc-h{color:var(--text);font-weight:600;margin-bottom:4px}

/* form */
.td{display:flex;flex-direction:column;gap:16px}
.field{display:flex;flex-direction:column;gap:6px;border:0;padding:0;margin:0}
.field label,.field legend{font-weight:500}
.field input,.field select,.field textarea,.td-copy{background:var(--bg);border:1px solid var(--line2);border-radius:8px;padding:10px 12px;font:15px var(--sans);color:var(--text);width:100%}
.hint{margin:0;font-size:12.5px;color:var(--faint)}
.radio,.check{display:flex;align-items:center;gap:10px;min-height:34px;cursor:pointer}
.radio input,.check input{accent-color:var(--accent)}
.form-err{margin:0;color:var(--warn)}
.td-result:empty{display:none}
.td-result{margin-top:16px}
.note.ok{background:rgba(134,239,172,.12);border-color:rgba(134,239,172,.4);color:#d9fbe5}
.hp{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}

/* adverts: room is reserved so the page does not jump when one loads; an unfilled slot takes no space */
.ad{margin:0;text-align:center}
.ad-l{margin:0 0 4px;font:11px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--faint)}
.ad ins{min-height:250px}
.ad:has(ins[data-ad-status="unfilled"]){display:none}

/* footer */
.foot{border-top:1px solid var(--line);background:var(--bg2);padding:26px 0 36px;font-size:13.5px;color:var(--dim)}
.foot-note{margin:0 0 12px;max-width:80ch}
.foot-links{display:flex;flex-wrap:wrap;gap:6px 18px;margin-bottom:12px}
.foot-links a{color:var(--dim);text-decoration:none}
.foot-links a:hover{color:var(--text)}
.foot-meta{margin:0;font:12px var(--mono);color:var(--faint)}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
"""

JS = r"""/* Casting Weekly: menu, site search, and the corrections form */
(function(){
"use strict";
var BASE = "%(base)s", CONTACT = "%(contact)s", ENDPOINT = "%(endpoint)s";
var menu = document.getElementById("menu"), nav = document.getElementById("nav");
if(menu) menu.addEventListener("click", function(){ var o = nav.classList.toggle("open"); menu.setAttribute("aria-expanded", String(o)); });

var q = document.getElementById("q"), box = document.getElementById("hits"), data = null, hits = [], active = 0;
function load(){ if(data) return Promise.resolve(data);
  return fetch(BASE + "assets/search.json").then(function(r){ return r.json(); }).then(function(d){ data = d; return d; }); }
function render(){
  var t = q.value.toLowerCase().trim();
  if(!t || !data){ box.hidden = true; q.setAttribute("aria-expanded", "false"); return; }
  hits = data.filter(function(s){ return (s.n + " " + s.x + " " + s.k).toLowerCase().indexOf(t) >= 0; })
    .sort(function(a, b){ return a.w - b.w || a.n.localeCompare(b.n); }).slice(0, 8);
  box.innerHTML = "";
  hits.forEach(function(s, i){
    var a = document.createElement("a"); a.href = s.u; a.setAttribute("role", "option"); a.setAttribute("aria-selected", String(i === 0));
    a.textContent = s.n; var k = document.createElement("small"); k.textContent = s.k; a.appendChild(k); box.appendChild(a);
  });
  active = 0; box.hidden = !hits.length; q.setAttribute("aria-expanded", String(!!hits.length));
}
if(q){
  q.addEventListener("focus", load, {once:true});
  q.addEventListener("input", function(){ load().then(render); });
  q.addEventListener("keydown", function(e){
    if(e.key === "ArrowDown" || e.key === "ArrowUp"){ e.preventDefault(); if(!hits.length) return;
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) %% hits.length;
      [].forEach.call(box.children, function(c, i){ c.setAttribute("aria-selected", String(i === active)); }); }
    else if(e.key === "Enter" && hits[active]){ e.preventDefault(); location.href = hits[active].u; }
    else if(e.key === "Escape"){ q.value = ""; render(); }
  });
  q.addEventListener("blur", function(){ setTimeout(function(){ box.hidden = true; q.setAttribute("aria-expanded", "false"); }, 150); });
  document.addEventListener("keydown", function(e){ if(e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)){ e.preventDefault(); q.focus(); } });
}

var form = document.getElementById("td");
if(form){
  var about = new URLSearchParams(location.search).get("about");
  if(about) form.subject.value = about;
  form.addEventListener("submit", function(e){
    e.preventDefault();
    var err = form.querySelector(".form-err"), d = new FormData(form), get = function(k){ return (d.get(k) || "").toString().trim(); };
    var missing = !get("name") ? "your name" : !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(get("email")) ? "a valid email address"
      : !get("subject") ? "which person or production" : !d.get("ok") ? "your confirmation that the information is accurate" : "";
    if(missing){ err.textContent = "Please add " + missing + "."; err.hidden = false; return; }
    err.hidden = true;
    var out = document.getElementById("td-result"), btn = form.querySelector("button[type=submit]");
    var rec = {name:get("name"), email:get("email"), who:get("who"), action:get("action"), subject:get("subject"), details:get("details"),
               page:location.pathname, website:get("website")};
    if(ENDPOINT){
      btn.disabled = true; btn.textContent = "Sending…";
      fetch(ENDPOINT, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(rec)})
        .then(function(r){ return r.json().then(function(j){ if(!r.ok || !j.ok) throw new Error(j.error || r.status); }); })
        .then(function(){
          form.reset(); out.innerHTML = "";
          var ok = document.createElement("div"); ok.className = "note ok";
          ok.innerHTML = "<b>Request received.</b> We'll reply to <span></span> within one month.";
          ok.querySelector("span").textContent = rec.email; out.appendChild(ok); out.scrollIntoView({block:"nearest"});
        }, function(){ emailFallback(rec, "We couldn't send it from this page just now."); })
        .then(function(){ btn.disabled = false; btn.textContent = "Send request"; });
    } else emailFallback(rec, "");
  });
  function emailFallback(rec, why){
    var get = function(k){ return rec[k] || ""; };
    var body = "Request: " + get("action") + "\nAbout: " + get("subject") + "\nFrom: " + get("name") + " (" + get("who") + ")\nReply to: " + get("email") + "\n\n" + get("details");
    var out = document.getElementById("td-result"); out.innerHTML = "";
    var note = document.createElement("div"); note.className = "note";
    note.innerHTML = "<p style=\"margin:0 0 10px\"><b>One more step.</b> " + (why ? why + " " : "") + "Send this to " + CONTACT + " from your email and we'll reply within one month.</p>";
    var ta = document.createElement("textarea"); ta.className = "td-copy"; ta.rows = 7; ta.readOnly = true; ta.value = body; ta.setAttribute("aria-label", "Your request");
    var row = document.createElement("p"); row.style.cssText = "display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 0";
    var mail = document.createElement("a"); mail.className = "btn primary"; mail.textContent = "Open in email app";
    mail.href = "mailto:" + CONTACT + "?subject=" + encodeURIComponent(get("action") + ": " + get("subject")) + "&body=" + encodeURIComponent(body);
    var copy = document.createElement("button"); copy.type = "button"; copy.className = "btn"; copy.textContent = "Copy request";
    copy.onclick = function(){ (navigator.clipboard ? navigator.clipboard.writeText(body) : Promise.reject()).then(function(){ copy.textContent = "Copied"; }, function(){ ta.select(); copy.textContent = "Selected: press copy"; }); };
    row.appendChild(mail); row.appendChild(copy); note.appendChild(ta); note.appendChild(row); out.appendChild(note);
    out.scrollIntoView({block:"nearest"});
  }
}
})();
"""
