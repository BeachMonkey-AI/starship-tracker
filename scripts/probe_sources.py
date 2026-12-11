#!/usr/bin/env python3
"""One-off, read-only probe of candidate data sources, run from GitHub Actions.

Answers three questions before building fully automatic milestone updates:
  1. Starship Desk: reachable from GitHub's runners? Are its per-vehicle pages
     structured enough to parse dated milestones? What do robots.txt and its
     terms say about automated access?
  2. Launch Library 2 events: how many Starship static fires, rollouts and
     tests does it list, and with which vehicle names?
  3. Anthropic API: is an ANTHROPIC_API_KEY secret available to the workflow,
     and does it work? (Lists models only; never prints the key.)

Prints a report to the log. Writes nothing, opens nothing. Makes 2 Launch
Library calls (free tier allows 15 an hour).
"""
import html, json, os, re, sys, urllib.error, urllib.request

UA = "starship-tracker-probe (+https://github.com/BeachMonkey-AI/starship-tracker)"
DESK = "https://starshipdesk.com"
DATA = os.path.join(os.path.dirname(__file__), "..", "data.json")
DATE_RE = re.compile(
    r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+20\d\d"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+20\d\d"
    r"|20\d\d-\d\d-\d\d)\b")


def get(url, accept="text/html,application/json;q=0.9,*/*;q=0.5", headers=None):
    h = {"User-Agent": UA, "Accept": accept}
    h.update(headers or {})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=45) as r:
            return r.status, r.headers.get("content-type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), e.read()
    except Exception as e:
        return None, "", f"{type(e).__name__}: {e}".encode()


def lines_of(raw):
    s = raw.decode("utf-8", "replace")
    s = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</(p|div|li|tr|h\d|section|article|dt|dd)>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return [re.sub(r"\s+", " ", l).strip() for l in s.splitlines() if l.strip()]


def section(t):
    print(f"\n{'=' * 70}\n{t}\n{'=' * 70}")


def pending_vehicles():
    d = json.load(open(DATA))
    return [l["id"] for c in d["cards"] if c.get("pend") for l in c["L"]]


def probe_desk():
    section("1. STARSHIP DESK")
    st, ct, body = get(f"{DESK}/robots.txt", accept="text/plain")
    print(f"robots.txt: HTTP {st}")
    if st == 200:
        print("\n".join("  | " + l for l in body.decode("utf-8", "replace").splitlines()[:40]))

    st, ct, home = get(f"{DESK}/")
    print(f"\nhome: HTTP {st}, {ct}, {len(home):,} bytes")
    if st != 200:
        print("  body: " + home[:300].decode("utf-8", "replace"))
        return
    raw = home.decode("utf-8", "replace")
    feeds = re.findall(r'<link[^>]+(?:rss|atom|json)[^>]*>', raw, re.I)
    print(f"  feed/alternate links: {feeds[:5] or 'none'}")
    hrefs = sorted(set(re.findall(r'href="([^"#]+)"', raw)))
    print(f"  data-ish links (.json/api/feed/export/csv): "
          f"{[h for h in hrefs if re.search(r'json|/api|feed|export|csv|rss', h, re.I)][:15] or 'none'}")
    legal = [h for h in hrefs if re.search(r'terms|about|licen|legal|copyright|privacy|use', h, re.I)]
    print(f"  terms/about links: {legal[:10] or 'none'}")
    for script in re.findall(r'<script[^>]+application/(?:ld\+)?json[^>]*>(.*?)</script>', raw, re.S)[:2]:
        print(f"  embedded JSON script, {len(script):,} chars: {script[:200]!r}")

    for h in legal[:4]:
        url = h if h.startswith("http") else DESK + "/" + h.lstrip("/")
        if "starshipdesk.com" not in url:
            continue
        st, ct, b = get(url)
        hits = [l for l in lines_of(b) if re.search(
            r"scrap|automat|bot|crawl|licen|copyright|reuse|reproduc|attribut|api|commercial|permission", l, re.I)]
        print(f"\n  {url}: HTTP {st}; lines about reuse/automation ({len(hits)}):")
        for l in hits[:12]:
            print(f"    > {l[:240]}")

    for vid in pending_vehicles()[:4] + ["flights/F16"]:
        path = f"/{vid}/" if vid.startswith("flights") else f"/v/{vid}/"
        st, ct, b = get(DESK + path)
        print(f"\n{path}: HTTP {st}, {ct}, {len(b):,} bytes")
        if st != 200:
            continue
        raw = b.decode("utf-8", "replace")
        print(f"  <table>: {raw.count('<table')}, <tr>: {raw.count('<tr')}, <li>: {raw.count('<li')}, "
              f"<time>: {raw.count('<time')}, data-* attrs: {len(re.findall(r' data-[a-z-]+=', raw))}, "
              f"JSON scripts: {len(re.findall(r'application/(?:ld[+])?json', raw))}")
        times = re.findall(r'<time[^>]*datetime="([^"]+)"', raw)
        if times:
            print(f"  <time datetime> samples: {times[:5]}")
        dated = [l for l in lines_of(b) if DATE_RE.search(l)]
        print(f"  text lines with a date: {len(dated)}; newest-looking 12:")
        for l in dated[:12]:
            print(f"    | {l[:200]}")
        # Show the raw HTML around the first dated line, to see the markup pattern.
        m = DATE_RE.search(raw)
        if m:
            snip = re.sub(r"\s+", " ", raw[max(0, m.start() - 400): m.end() + 300])
            print(f"  raw HTML around first date:\n    {snip[:700]}")


def probe_ll2():
    section("2. LAUNCH LIBRARY 2 EVENTS")
    url = "https://ll.thespacedevs.com/2.3.0/events/?search=starship&ordering=-date&limit=60"
    st, ct, b = get(url, accept="application/json")
    print(f"events?search=starship: HTTP {st}, {len(b):,} bytes")
    if st != 200:
        print("  " + b[:300].decode("utf-8", "replace"))
        return
    res = json.loads(b).get("results", [])
    print(f"  {len(res)} events")
    types = {}
    for e in res:
        t = (e.get("type") or {}).get("name", "?")
        types[t] = types.get(t, 0) + 1
    print(f"  by type: {types}")
    for e in res[:40]:
        print(f"  {(e.get('date') or '')[:16]:16}  [{(e.get('type') or {}).get('name', '?'):18}] {e.get('name', '')[:90]}")
    since = [e for e in res if (e.get("date") or "") >= "2026-11-01"]
    print(f"\n  events dated since 2026-11-01: {len(since)}")
    vids = pending_vehicles()
    named = {v: sum(1 for e in res if re.search(
        rf"\b(?:{v[0]}|{'Booster' if v[0] == 'B' else 'Ship'})\s?-?{v[1:]}\b", e.get("name", "") + " " + (e.get("description") or ""), re.I))
        for v in vids}
    print(f"  events naming each pending vehicle: {named}")

    url = ("https://ll.thespacedevs.com/2.3.0/launches/upcoming/?search=starship&limit=3&mode=detailed")
    st, ct, b = get(url, accept="application/json")
    print(f"\nupcoming Starship launches (detailed): HTTP {st}")
    if st == 200:
        for l in json.loads(b).get("results", []):
            ups = l.get("updates") or []
            print(f"  {l.get('name')} NET {l.get('net')} | updates: {len(ups)}")
            for u in ups[:5]:
                print(f"    {(u.get('created_on') or '')[:10]}  {(u.get('comment') or '')[:160]}")
            stg = ((l.get("rocket") or {}).get("launcher_stage") or [])
            print(f"    launcher_stage serials: {[ (s.get('launcher') or {}).get('serial_number') for s in stg ] or 'none'}")


def probe_anthropic():
    section("3. ANTHROPIC API KEY")
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        print("ANTHROPIC_API_KEY secret: NOT SET (add it under Settings > Secrets and variables > Actions)")
        return
    print(f"ANTHROPIC_API_KEY secret: set ({len(key)} chars)")
    st, ct, b = get("https://api.anthropic.com/v1/models?limit=20", accept="application/json",
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    print(f"GET /v1/models: HTTP {st}")
    if st == 200:
        print("  models: " + ", ".join(m.get("id", "?") for m in json.loads(b).get("data", [])))
    else:
        print("  " + b[:200].decode("utf-8", "replace"))


def probe_desk_data():
    section("4. STARSHIP DESK /data.json AND /about/")
    st, ct, b = get(f"{DESK}/data.json", accept="application/json")
    print(f"/data.json: HTTP {st}, {ct}, {len(b):,} bytes")
    if st == 200:
        d = json.loads(b)

        def shape(o, depth=0, key="root"):
            pad = "  " * depth
            if isinstance(o, dict):
                print(f"{pad}{key}: object, {len(o)} keys: {list(o)[:25]}")
                if depth < 3:
                    for k, v in list(o.items())[:25]:
                        if isinstance(v, (dict, list)):
                            shape(v, depth + 1, k)
                        else:
                            print(f"{pad}  {k} = {json.dumps(v)[:140]}")
            elif isinstance(o, list):
                print(f"{pad}{key}: list of {len(o)}")
                if o and depth < 3:
                    shape(o[0], depth + 1, key + "[0]")
        shape(d)
        txt = json.dumps(d)
        for vid in ("S43", "B23", "B24"):
            i = txt.find(f'"{vid}"')
            print(f"\nfirst mention of {vid}: {txt[max(0, i - 200): i + 1200] if i >= 0 else 'none'}")
        for k in ("license", "licence", "terms", "copyright", "attribution", "updated", "generated"):
            for m in re.finditer(rf'"[^"]*{k}[^"]*"\s*:\s*("[^"]{{0,200}}"|[^,}}]{{0,60}})', txt, re.I):
                print(f"  {m.group(0)[:260]}")
                break
    st, ct, b = get(f"{DESK}/about/")
    print(f"\n/about/: HTTP {st}")
    for l in lines_of(b):
        if len(l) > 40:
            print(f"  | {l[:300]}")
    st, ct, b = get(f"{DESK}/feed.xml", accept="application/atom+xml")
    print(f"\n/feed.xml: HTTP {st}, {len(b):,} bytes")
    for t in re.findall(r"<title[^>]*>(.*?)</title>", b.decode("utf-8", "replace"))[:12]:
        print(f"  - {html.unescape(t)[:160]}")


def probe_desk_types():
    section("5. STARSHIP DESK CLAIM TYPES AND REUSE TERMS")
    st, ct, b = get(f"{DESK}/data.json", accept="application/json")
    d = json.loads(b)
    from collections import Counter
    eff = Counter((c.get("effect") or {}).get("type") for c in d["claims"])
    print(f"effect.type counts: {dict(eff.most_common())}")
    conf = Counter(c.get("confidence") for c in d["claims"])
    print(f"confidence counts: {dict(conf)}")
    seen = set()
    for c in d["claims"]:
        e = c.get("effect") or {}
        t = e.get("type")
        if t in seen:
            continue
        seen.add(t)
        print(f"\n[{t}] {c['date']} {c['confidence']}: {c['summary'][:200]}")
        print(f"   effect = {json.dumps(e)[:300]}")
    for v in d["vehicles"]:
        if v["id"] in ("S43", "B23"):
            print(f"\n{v['id']} lastTest = {json.dumps(v.get('lastTest'))[:300]}")
            print(f"{v['id']} claims[0] = {json.dumps(v['claims'][0])[:400] if v['claims'] else None}")
            print(f"{v['id']} bodyHops[-1] = {json.dumps(v['bodyHops'][-1])[:300] if v['bodyHops'] else None}")
    st, ct, home = get(f"{DESK}/about/")
    links = sorted(set(re.findall(r'href="(/[^"#]*(?:data|open|credit|licen)[^"#]*)"', home.decode("utf-8", "replace"))))
    print(f"\ndata/licence pages linked from /about/: {links}")
    for h in links[:4]:
        st, ct, b = get(DESK + h)
        hits = [l for l in lines_of(b) if re.search(r"licen|CC BY|creative commons|reuse|attribut|copyright|free to|permission|commercial|scrap|automat", l, re.I)]
        print(f"\n{h}: HTTP {st}; {len(hits)} reuse lines")
        for l in hits[:10]:
            print(f"  > {l[:300]}")


AGENT_SOURCES = [
 {
  "i": 0,
  "url": "https://x.com/Blobifie/status/2128743124046676437",
  "quote": "Ship 43 has left Megabay 2 and is now moving towards masseys ahead of its static fire test!"
 },
 {
  "i": 0,
  "url": "https://x.com/SpaceGeekUpdate/status/2128902704244166699",
  "quote": "Ship 43 rolled up Highway 4 to Massey's overnight for engine testing ahead of Flight 16."
 },
 {
  "i": 1,
  "url": "https://x.com/NASASpaceflight/status/2129278621407981867",
  "quote": "STATIC FIRE: Ship 43 conducts six engine static fire test at SpaceX Massey's."
 },
 {
  "i": 1,
  "url": "https://x.com/SpaceX/status/2129625872361525345",
  "quote": "Full duration six-engine static fire with Starship 43"
 },
 {
  "i": 1,
  "url": "https://www.space.com/space-exploration/launches-spacecraft/spacex-gets-fired-up-for-its-next-starship-launch-with-full-duration-upper-stage-engine-test-video",
  "quote": "Ship 43, the Starship upper stage slated for the vehicle's Flight 16 test mission, completed a full duration static-fire engine test"
 },
 {
  "i": 2,
  "url": "https://x.com/NASASpaceflight/status/2129703016949219771",
  "quote": "SpaceX Booster 24 departs Gigabay for trip to KSC"
 },
 {
  "i": 2,
  "url": "https://x.com/colleenadastra/status/2129730655693029569",
  "quote": "Booster 24 has completed its breakover and has been moved outside of Gigabay to be horizontally transported to the Port of Brownsville."
 },
 {
  "i": 3,
  "url": "https://x.com/RGVaerialphotos/status/2129824987158868380",
  "quote": "Ship 43 has returned to the production site after completing its pre-flight static fire testing campaign."
 },
 {
  "i": 3,
  "url": "https://x.com/TrackingTheSB/status/2129826224109437184",
  "quote": "Ship 43 has returned to the production site."
 },
 {
  "i": 3,
  "url": "https://x.com/NASASpaceflight/status/2129823209209897348",
  "quote": "Starship Flight 16: Ship 43 returns from Massey's."
 },
 {
  "i": 4,
  "url": "https://x.com/RGVaerialphotos/status/2129825289563947369",
  "quote": "Booster 24 is now on its way to the Port of Brownsville for its journey to Florida!"
 },
 {
  "i": 4,
  "url": "https://x.com/TrackingTheSB/status/2129826376404599269",
  "quote": "Booster 24 has entered Highway 4 and is on its way to the port!"
 },
 {
  "i": 5,
  "url": "https://x.com/RGVaerialphotos/status/2129996427694604715",
  "quote": "Booster 24 is inside You’ll Thank Me Later"
 },
 {
  "i": 5,
  "url": "https://www.spacex.com/updates",
  "quote": "The Super Heavy booster planned to support the first Starship launch from Florida is preparing to depart the Port of Brownsville"
 },
 {
  "i": 6,
  "url": "https://x.com/TrackingTheSB/status/2130129548343656536",
  "quote": "You'll Thank Me Later is departing Brownsville and is now en route to the Cape Canaveral turn basin."
 },
 {
  "i": 7,
  "url": "https://x.com/VickiCocks15/status/2130309633978085596",
  "quote": "an aft section, which was tandem lifted over to the stand to complete the stacking of Ship 46."
 },
 {
  "i": 7,
  "url": "https://starshipdesk.com/v/S46/",
  "quote": "Ship 46 stacking completed in Mega Bay 2 on 8 Dec, the final stacking date listed in the Starship Program Super Spreadsheet."
 },
 {
  "i": 8,
  "url": "https://starshipdesk.com/v/B25/",
  "quote": "Booster 25 stacking completed in Mega Bay 1."
 },
 {
  "i": 9,
  "url": "https://x.com/SpaceNotices/status/2130393966793171120",
  "quote": "The first NOTAM for Starship Flight 16 has been published. It starts on December 16"
 },
 {
  "i": 9,
  "url": "https://x.com/GFLspace/status/2130669995050824035",
  "quote": "Les premiers Notam sont tombés hier et indiquent une première possibilité le 16 décembre, et jusqu'au 22 décembre."
 },
 {
  "i": 10,
  "url": "https://x.com/BMBuildersMARS/status/2130563195924566127",
  "quote": "Booster 23 arrives at the pad!"
 },
 {
  "i": 10,
  "url": "https://x.com/TrackingTheSB/status/2130549786864648648",
  "quote": "Booster 23 is on its way to the Launch Site"
 },
 {
  "i": 10,
  "url": "https://x.com/ENNEPS/status/2130607054176104603",
  "quote": "Booster 23 made the overnight roll to Launch Pad 2 from the Production Site for its static fire testing campaign"
 },
 {
  "i": 11,
  "url": "https://x.com/LabPadre/status/2130651281060417830",
  "quote": "Following an early morning move to the pad, Booster 23 has been lifted up to the launch mount ahead of upcoming static fire tests."
 },
 {
  "i": 11,
  "url": "https://x.com/_Testflight_/status/2130648174092279923",
  "quote": "Teams have lifted Booster 23 onto the Pad-B Orbital Launch Mount!!!"
 },
 {
  "i": 11,
  "url": "https://x.com/ENNEPS/status/2130653096724590639",
  "quote": "Booster 23 got a \"hug\" from the chopsticks and was lifted onto the Orbital Launch Mount"
 },
 {
  "i": 12,
  "url": "https://www.cityofstarbase-texas.com/",
  "quote": "Boca Chica Beach closures. Dec. 10 12:00 PM to Dec. 10 10:00 PM"
 },
 {
  "i": 12,
  "url": "https://x.com/FelixSchlang/status/2130740103119008164",
  "quote": "Highway 4 and Boca Chica Beach closure: December 10, noon to 10 pm local"
 },
 {
  "i": 12,
  "url": "https://x.com/CeaserG33/status/2130559258102243717",
  "quote": "Beach closures start tomorrow (primary Thursday noon–10pm, backup Friday)."
 }
]


def norm(t):
    t = html.unescape(t).replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def probe_agent():
    section("6. VERIFY GROK AGENT SOURCES")
    for src in AGENT_SOURCES:
        url, quote = src["url"], src["quote"]
        if "x.com/" in url:
            st, ct, b = get("https://publish.twitter.com/oembed?omit_script=1&url=" + urllib.request.quote(url, safe=""),
                            accept="application/json")
            text = json.loads(b).get("html", "") if st == 200 else ""
            text = re.sub(r"<[^>]+>", " ", text)
        else:
            st, ct, b = get(url.split("#")[0])
            text = " ".join(lines_of(b)) if st == 200 else ""
        q, t = norm(quote.replace("\u2026", " ")), norm(text)
        parts = [x.strip() for x in re.split(r"\s{2,}|\.\.\.", q) if len(x.strip()) > 8] or [q]
        words = q.split()
        found = sum(1 for w in set(words) if w in t.split()) / max(1, len(set(words)))
        exact = all(part in t for part in parts)
        verdict = "QUOTE FOUND" if exact else ("MOSTLY (%.0f%% of words)" % (found * 100) if found >= .7 else "NOT FOUND")
        print(f"\nevent {src['i']} | HTTP {st} | {verdict}\n  url: {url}\n  claimed: {quote[:160]}")
        if st == 200 and not exact:
            print(f"  actual:  {re.sub(r'\\s+', ' ', text)[:400]}")


def probe_ledger_scope():
    section("7. STARSHIP DESK CLAIMS IN SCOPE SINCE 2026-11-20")
    st, ct, b = get(f"{DESK}/data.json", accept="application/json")
    d = json.loads(b)
    print(f"ledger updated {d['updated']}")
    scope_v = {"B23", "S43", "B24", "S44", "B25", "S45", "S46"}
    scope_f = {"F16", "F17"}
    rows = []
    for c in d["claims"]:
        if c["date"] < "2026-11-20":
            continue
        e = c.get("effect") or {}
        blob = json.dumps(e)
        if not (any(f'"{v}"' in blob for v in scope_v) or any(f'"{f}"' in blob for f in scope_f)):
            continue
        rows.append((c["date"], c["confidence"], e.get("type"), json.dumps({k: v for k, v in e.items() if k not in ("about",)})[:110], c["summary"][:150]))
    for r in sorted(rows):
        if r[2] == "note":
            continue
        print(f"  {r[0]} {r[1][:5]} {r[2]:9} {r[3]}\n             {r[4]}")
    print(f"\n  ({sum(1 for r in rows if r[2]=='note')} 'note' claims omitted; {len(rows)} in scope total)")
    for r in sorted(rows):
        if r[2] == "note" and r[0] >= "2026-12-09":
            print(f"  note {r[0]} {r[1][:5]}: {r[4]}")


if __name__ == "__main__":
    for f in (probe_agent,):
        try:
            f()
        except Exception as e:
            print(f"\n!! {f.__name__} crashed: {type(e).__name__}: {e}")
    sys.exit(0)
