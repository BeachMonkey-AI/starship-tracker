#!/usr/bin/env python3
"""Add build milestones, flight dates, pairings and outcomes to data.json.

Run by .github/workflows/update-launches.yml after update_launches.py (Launch
Library 2). Two sources, in this order:

1. Starship Desk (https://starshipdesk.com/data.json), an open ledger of
   sourced community tracking. Only claims it marks "confirmed" are used:
   - test claims        -> static fire (s) or cryo (c) milestones
   - whole-vehicle moves -> p milestones (ring yard shuffles are skipped)
   - notes that say stacking completed, lifted onto the launch mount, stacked
     on a booster, or arrived in Florida -> a or p milestones
   - the first stack claim of a vehicle with no lane -> a new lane in the
     "In the factory" card ("Stacking began")
   - flights[]: confirmed NET date and site, confirmed pairings (moves lanes
     out of the factory card or adds a Flight card), confirmed outcomes
     (adds launch and outcome milestones and marks the card flown)
2. Scanning agents, which drop files in incoming/*.json following
   SCANNING_AGENT.md. Their events are
   only used when the quotes it gives are found verbatim at the source URLs
   (X posts via X's public oEmbed endpoint, other pages by fetching them),
   and either a verified source is official (SpaceX, Elon Musk, City of
   Starbase, FAA) or two independent verified sources agree. Events that
   Starship Desk or the existing data already have (same vehicle and type,
   within a day) are skipped, so Starship Desk wins. Events short of the bar
   are held in state/ingest.json and checked again each run for up to 14 days.
   A "stack began" event for a vehicle with no lane (and not a non-Block 3
   vehicle on Starship Desk) adds a lane to "In the factory" by the same rules.
   Processed files move to incoming/processed/ with a .report.json beside them.

Dates are local: Starbase is Central time, Florida is Eastern. Starship Desk
dates its claims in UK time, so times given in a claim's summary (for
example "21:25 UK" or "00:09 GMT") are converted.

A vehicle's lane never gets a Starship Desk claim older than its last
milestone from before the run, so hand-written history isn't back-filled,
and a claim already applied once is never applied again (state/ingest.json),
so a milestone deleted by hand stays deleted.

Env:
  DESK_FILE     read Starship Desk data from a file instead of the web
  INCOMING      folder of scanning-agent files (default incoming/)
  DRY_RUN=1     print what would change and write nothing
  NO_VERIFY=1   skip quote fetching (tests); every quote counts as verified
  CHANGES_OUT   write the list of changes here (used for the commit message)
  TODAY         override today's date (tests), YYYY-MM-DD
  DATA_FILE, STATE_FILE  other paths for data.json and state/ingest.json (tests)

Exit codes: 0 ok, 1 data.json would fail its schema check (nothing written),
3 Starship Desk data is missing or more than 48 hours old (other sources
still applied).
"""
import html, json, os, re, shutil, sys, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.environ.get("DATA_FILE") or os.path.join(ROOT, "data.json")
STATE = os.environ.get("STATE_FILE") or os.path.join(ROOT, "state", "ingest.json")
DESK_URL = "https://starshipdesk.com/data.json"
UA = "starship-tracker-updater (+https://github.com/BeachMonkey-AI/starship-tracker)"
CT, ET, UK = ZoneInfo("America/Chicago"), ZoneInfo("America/New_York"), ZoneInfo("Europe/London")
MN = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
WORDS = {"single": 1, "one": 1, "two": 2, "three": 3, "four": 4, "six": 6, "nine": 9}
SKIP_TO = {"ringyard"}
BAYS = {"mb1", "mb2", "high-bay", "gigabay-tx", "gigabay-fl"}
TEST_SITES = {"masseys", "pad1", "pad2", "lc39a", "slc37", "suborbital-a", "suborbital-b"}
OFFICIAL_HANDLES = {"spacex", "elonmusk", "starbase", "cityofstarbase", "faanews"}
OFFICIAL_DOMAINS = ("spacex.com", "starbase.texas.gov", "faa.gov")
AGENT_TYPES = {"stack", "cryo", "static_fire", "move", "schedule", "launch", "outcome", "assign", "other"}
TYPE_OF = {"stack": "a", "cryo": "c", "static_fire": "s", "move": "p", "other": "p"}
HOLD_DAYS, LOOKBACK_DAYS, STALE_HOURS = 14, 45, 48
NAMES = {"B": "Booster", "S": "Ship"}

DRY = os.environ.get("DRY_RUN") == "1"
NO_VERIFY = os.environ.get("NO_VERIFY") == "1"


def today():
    t = os.environ.get("TODAY")
    return date.fromisoformat(t) if t else datetime.now(CT).date()


def clean(s, n=90):
    """Text from outside goes into the page's HTML: drop markup characters."""
    s = re.sub(r"[<>\x00-\x1f]", "", str(s or "")).replace("&", "and")
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def nice(d, year=True):
    y, m, dd = map(int, d.split("-"))
    return f"{MN[m-1]} {dd}" + (f", {y}" if year else "")


def vname(vid):
    return f"{NAMES.get(vid[0], '')} {vid[1:]}".strip()


def lead_bold_update(d, allow_dated=True):
    """Return a replacement leadBold, or None to leave the current one.

    A next pending flight that already has a launch date keeps the existing
    "no earlier than" sentence (skipped when allow_dated is false, so a run
    with no launch changes does not rewrite it). When that next flight has
    no date, and the most recent flown flight is the one leadBold still calls
    next or a later one, say the next flight is next with its date TBD.
    That line does not name vehicles: a pairing can be reported rather than
    announced.
    """
    lead = d.get("leadBold") or ""
    if not lead.startswith("Flight "):
        return None
    pend = [c for c in d.get("cards") or [] if c.get("pend")]
    numbered = []
    for c in pend:
        m = re.fullmatch(r"Flight (\d+)", c.get("t") or "")
        if m:
            numbered.append((int(m.group(1)), c))
    if not numbered:
        return None
    nxt = min(numbered)[1]
    if nxt.get("launch"):
        if not allow_dated:
            return None
        c = sorted((c for c in pend if c.get("launch")), key=lambda c: c["launch"])[0]
        return (f"{c['t']} ({' + '.join(vname(l['id']) for l in c['L'])}) "
                f"is next, no earlier than {nice(c['launch'], False)}.")
    described = re.match(r"Flight (\d+)\b", lead)
    if not described:
        return None
    flown = []
    for c in d.get("cards") or []:
        m = re.fullmatch(r"Flight (\d+)", c.get("t") or "")
        if m and not c.get("pend") and c.get("launch"):
            flown.append((c["launch"], int(m.group(1))))
    if not flown or max(flown)[1] < int(described.group(1)):
        return None
    return f"{nxt['t']} is next, date TBD."


def num(vid):
    m = re.match(r"([BS])(\d+)", vid)
    return (m.group(1), int(m.group(2))) if m else ("Z", 0)


# ---------------------------------------------------------------- Starship Desk

def load_desk():
    if os.environ.get("DESK_FILE"):
        return json.load(open(os.environ["DESK_FILE"], encoding="utf-8"))
    req = urllib.request.Request(DESK_URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def site_info(desk):
    names, florida = {}, set()
    for area in desk.get("yard") or []:
        for s in area.get("sites") or []:
            names[s["id"]] = s.get("name") or s["id"]
            if "florida" in (area.get("area") or "").lower() or "florida" in (area.get("name") or "").lower():
                florida.add(s["id"])
    names.setdefault("sea", "sea")
    return names, florida


def place(name):
    name = re.sub(r"\s*\((Florida)\)", r" in \1", name or "")  # keep which Gigabay
    name = re.sub(r"\s*\(.*?\)", "", name).strip()
    if re.match(r"(Port|Rocket|Gigabay|Sanchez|High|Danger|Starfactory|ring)", name):
        return "the " + name
    return name


def local_day(claim, tz):
    """Starship Desk dates claims in UK time; use a time in the summary if there is one."""
    s = claim.get("summary", "")
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(?:UK|GMT|UTC|Z)\b", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if h < 24 and mi < 60:
            d = date.fromisoformat(claim["date"])
            t = datetime(d.year, d.month, d.day, h, mi, tzinfo=UK)
            return t.astimezone(tz).date().isoformat()
    return claim["date"]


def fire_label(summary, result):
    s = summary.lower()
    n = None
    m = re.search(r"all (\d+) engines", s) or re.search(r"\b(\d+|single|one|two|three|four|six|nine)[- ]engines?\b", s)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else WORDS[m.group(1)]
    lab = f"{n}-engine static fire" if n else "Static fire"
    m = re.search(r"(?:about|~|for|roughly) (\d+) ?(?:seconds|second|s\b)", s)
    if m:
        lab += f", ~{m.group(1)} s"
    elif "full duration" in s or "full-duration" in s:
        lab += ", full duration"
    if result and result not in ("nominal", "success", "complete"):
        lab += f" ({clean(result, 20)})"
    return lab


NOTE_RULES = [
    (re.compile(r"stacking (?:was |is )?complete", re.I), "a", lambda m, c, n: "Stacking complete"),
    (re.compile(r"was (?:lifted|set|placed) (?:onto|on) the (?:[\w ]{0,20})?launch mount", re.I), "p",
     lambda m, c, n: "Lifted onto the launch mount" + (f" at {place(n.get(c['effect'].get('at')))}" if c["effect"].get("at") in n else "")),
    (re.compile(r"Ship (\d+) (?:was|has been) stacked (?:on|onto) Booster (\d+)", re.I), "p", None),
    (re.compile(r"arrived (?:at|in) (Port Canaveral|Cape Canaveral|Florida|the Kennedy Space Center)", re.I), "p",
     lambda m, c, n: f"Arrived at {m.group(1)}"),
]


def desk_events(desk, lanes, since):
    """Milestone candidates from confirmed Starship Desk claims: (vid, [date, type, label], claim id)."""
    names, florida = site_info(desk)
    out = []
    for v in desk.get("vehicles") or []:
        for c in v.get("claims") or []:
            if c.get("confidence") != "confirmed" or c.get("date", "") < since:
                continue
            e = c.get("effect") or {}
            t = e.get("type")
            where = e.get("at") or e.get("to")
            tz = ET if where in florida else CT
            day = local_day(c, tz)
            if t == "test" and e.get("vehicle") == v["id"]:
                if e.get("test") == "static-fire":
                    out.append((v["id"], [day, "s", fire_label(c["summary"], e.get("result"))], c["id"]))
                elif e.get("test") == "cryo":
                    out.append((v["id"], [day, "c", "Cryo proof test"], c["id"]))
            elif t == "move":
                pieces = e.get("pieces") or []
                whole = [p["vehicle"] for p in pieces if p.get("type") == "vehicle"]
                if v["id"] not in whole or e.get("to") in SKIP_TO or e.get("to") == e.get("from"):
                    continue
                to, frm = e.get("to"), e.get("from")
                if to == "sea":
                    lab = "Left port by barge" if frm and frm.startswith("port") else "Out at sea"
                elif to in BAYS and frm in TEST_SITES:
                    lab = f"Rolled back to {place(names.get(to, to))}"
                else:
                    lab = f"{'Rolled' if e.get('how') == 'roll' else 'Moved'} to {place(names.get(to, to))}"
                out.append((v["id"], [day, "p", clean(lab)], c["id"]))
            elif t == "note" and (e.get("about") or {}).get("vehicle") in (v["id"], None):
                for rx, typ, lab in NOTE_RULES:
                    m = rx.search(c["summary"])
                    if not m:
                        continue
                    if lab is None:  # ship stacked on booster: label both
                        s, b = f"S{m.group(1)}", f"B{m.group(2)}"
                        if v["id"] == s:
                            out.append((s, [day, "p", f"Stacked on Booster {m.group(2)}"], c["id"]))
                        elif v["id"] == b:
                            out.append((b, [day, "p", f"Ship {m.group(1)} stacked on top"], c["id"]))
                    else:
                        out.append((v["id"], [day, typ, clean(lab(m, c, names))], c["id"]))
                    break
            elif t == "stack" and v["id"] not in lanes:
                at = names.get(e.get("at"), "")
                out.append((v["id"], [day, "a", clean(f"Stacking began in {at}" if at else "Stacking began")], c["id"]))
    return out


# ------------------------------------------------------------- scanning agents

def norm(s):
    s = html.unescape(s or "").lower()
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                   "–": "-", "—": "-", " ": " ", "…": "..."}))
    s = re.sub(r"https?://\S+", " ", s)
    return re.sub(r"[^a-z0-9'\". -]+", " ", re.sub(r"\s+", " ", s)).strip()


def http_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def source_text(url, cache, fetch=http_text):
    if url in cache:
        return cache[url]
    host = urllib.parse.urlparse(url).hostname or ""
    try:
        if host.endswith(("x.com", "twitter.com")):
            o = json.loads(fetch("https://publish.twitter.com/oembed?omit_script=1&url=" + urllib.parse.quote(url, safe="")))
            text = re.sub(r"<[^>]+>", " ", o.get("html", ""))
        else:
            raw = fetch(url)
            text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
            text = re.sub(r"<[^>]+>", " ", text)
    except Exception as ex:  # unreachable, 404, not JSON: unverifiable, not fabricated
        text = None
        print(f"  could not fetch {url}: {ex.__class__.__name__}")
    cache[url] = norm(text) if text is not None else None
    return cache[url]


def verified(src, cache, fetch=http_text):
    q = norm(src.get("quote"))
    if len(q) < 12:
        return False
    if NO_VERIFY:
        return True
    text = source_text(src["url"], cache, fetch)
    return bool(text) and q in text


def publisher(src):
    p = (src.get("publisher") or "").split("(")[0].strip().lower().lstrip("@")
    host = (urllib.parse.urlparse(src["url"]).hostname or "").removeprefix("www.")
    if host.endswith(("x.com", "twitter.com")):
        parts = urllib.parse.urlparse(src["url"]).path.strip("/").split("/")
        return parts[0].lower() if parts and parts[0] else p
    return host or p


def official(src):
    host = (urllib.parse.urlparse(src["url"]).hostname or "").removeprefix("www.")
    return publisher(src) in OFFICIAL_HANDLES or any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS)


def check_agent_file(d):
    if not isinstance(d, dict) or not isinstance(d.get("events"), list):
        return "not a scanning-agent file: needs an object with an events list"
    for i, e in enumerate(d["events"]):
        if not isinstance(e, dict):
            return f"event {i} is not an object"
        if e.get("type") not in AGENT_TYPES:
            return f"event {i}: unknown type {e.get('type')!r}"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("date", ""))):
            return f"event {i}: date must be YYYY-MM-DD"
        if e.get("vehicle") is not None and not re.fullmatch(r"[BS]\d{1,3}", str(e["vehicle"])):
            return f"event {i}: vehicle must look like B23 or S43"
        srcs = e.get("sources")
        if not isinstance(srcs, list) or not all(isinstance(s, dict) and str(s.get("url", "")).startswith("https://") for s in srcs):
            return f"event {i}: sources must be a list of objects with https URLs"
    return None


def agent_day(e):
    t = e.get("time_utc")
    if t:
        try:
            u = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            if u.tzinfo is None:
                u = u.replace(tzinfo=timezone.utc)
            fl = re.search(r"florida|canaveral|kennedy|39a|roberts road", json.dumps(e).lower())
            return u.astimezone(ET if fl else CT).date().isoformat()
        except ValueError:
            pass
    return e["date"]


def agent_milestone(e):
    t, s, det = e["type"], e.get("summary") or "", e.get("details") or {}
    if t == "static_fire":
        n, dur = det.get("engines"), det.get("duration_s")
        lab = (f"{n}-engine static fire" if isinstance(n, int) else fire_label(s, None))
        if isinstance(dur, (int, float)) and "~" not in lab:
            lab += f", ~{int(dur)} s"
        return "s", lab
    if t == "cryo":
        return "c", "Cryo proof test"
    if t == "stack":
        done = det.get("stage") == "complete" or re.search(r"\bcomplete", s, re.I)
        return "a", "Stacking complete" if done else "Stacking began"
    return TYPE_OF[t], clean(s, 70)


# ------------------------------------------------------------------- the data

def all_lanes(d):
    return {l["id"]: (c, l) for c in d["cards"] for l in c.get("L", [])}


def near(m, typ, day, days=1):
    a = date.fromisoformat(day)
    return any(x[1] == typ and abs((date.fromisoformat(x[0]) - a).days) <= days for x in m)


def check_schema(d):
    errs = []
    for k in ("asOf", "headline", "cards", "eras"):
        if k not in d:
            errs.append(f"missing {k}")
    eras = {e["v"] for e in d.get("eras", [])}
    seen = set()
    for c in d.get("cards", []):
        for k in ("t", "when", "st", "sc", "note", "L"):
            if k not in c:
                errs.append(f"{c.get('t')}: missing {k}")
        if c.get("sc") not in ("act", "c", "s", "x"):
            errs.append(f"{c.get('t')}: bad sc")
        if c.get("v") not in eras:
            errs.append(f"{c.get('t')}: unknown era")
        if not c.get("L"):
            errs.append(f"{c.get('t')}: no lanes")
        for l in c.get("L", []):
            if l["id"] in seen:
                errs.append(f"{l['id']} is in two cards")
            seen.add(l["id"])
            if not l.get("m"):
                errs.append(f"{l['id']}: no milestones")
            for x in l.get("m", []):
                try:
                    date.fromisoformat(x[0])
                except (ValueError, TypeError):
                    errs.append(f"{l['id']}: bad date {x[0]!r}")
                if x[1] not in "acsplo" or len(x[1]) != 1 or not isinstance(x[2], str):
                    errs.append(f"{l['id']}: bad milestone {x}")
                if x[1] == "o" and (len(x) < 4 or x[3] not in "csx"):
                    errs.append(f"{l['id']}: outcome needs c, s or x")
            if [x[0] for x in l.get("m", [])] != sorted(x[0] for x in l.get("m", [])):
                errs.append(f"{l['id']}: milestones out of order")
    return errs


def card_status(c):
    """Status chip for a pending flight card, from its milestones."""
    if not re.fullmatch(r"Flight \d+", c["t"]):
        return None
    last = {l["id"]: l["m"][-1] for l in c["L"]}
    if any("stacked on" in x[2].lower() or "stacked on top" in x[2].lower() for x in last.values()):
        return "Stacked for launch"
    fired = [any(x[1] == "s" for x in l["m"]) for l in c["L"]]
    if fired and all(fired):
        return "Static fires done"
    if any(fired):
        return "Static fires under way"
    fl = [vname(l["id"]) for l in c["L"]
          if any(re.search(r"florida|canaveral|kennedy|KSC|LC-39A|Roberts Road", x[2], re.I) for x in l["m"])]
    if fl:
        return f"{fl[0]} in Florida"
    return None


def latest_line(c, limit=2):
    items = sorted(((l["m"][-1], l["id"]) for l in c["L"]), key=lambda t: t[0][0], reverse=True)[:limit]
    return " ".join(f"{vname(v)}: {x[2][0].lower() + x[2][1:] if x[2][:2].istitle() else x[2]} ({nice(x[0], False)})."
                    for x, v in items)


def main():
    t0 = today()
    since = (t0 - timedelta(days=LOOKBACK_DAYS)).isoformat()
    d = json.load(open(DATA))
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    applied = state.setdefault("applied", {})
    held = state.setdefault("held", [])
    changes, warnings, exit_code = [], [], 0
    lanes = all_lanes(d)
    before = {vid: l["m"][-1][0] for vid, (c, l) in lanes.items()}
    pre = {vid: [list(x) for x in l["m"]] for vid, (c, l) in lanes.items()}
    touched = set()
    factory = next((c for c in d["cards"] if c["t"] == "In the factory"), None)

    def add(vid, ms, why, src_id=None, gate_old=True):
        if vid not in lanes:
            return "no lane"
        card, lane = lanes[vid]
        if not card.get("pend") and ms[1] not in ("l", "o"):  # flown cards only get launch and outcome
            return "flown card"
        if gate_old and vid in before and ms[0] < before[vid]:
            return "older than the lane"
        if any(x[1] == ms[1] and x[0] == ms[0] for x in pre.get(vid, [])):
            return "already there"
        if any(x[:3] == ms[:3] for x in lane["m"]):
            return "already there"
        lane["m"].append(ms)
        lane["m"].sort(key=lambda x: x[0])
        if ms[1] == "a" and ms[2].startswith("Stacking complete"):
            lane.pop("stk", None)
        touched.add(id(card))
        changes.append(f"{vid} {ms[0]} {ms[2]} ({why})")
        return "applied"

    # ---- Starship Desk
    desk = None
    try:
        desk = load_desk()
        upd = datetime.fromisoformat(desk["updated"].replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - upd).total_seconds() / 3600
        if age > STALE_HOURS and (not os.environ.get("DESK_FILE") or os.environ.get("DESK_STALE_CHECK")):
            warnings.append(f"Starship Desk data is {age:.0f} hours old (updated {desk['updated']}); not used")
            desk, exit_code = None, 3
    except Exception as ex:
        warnings.append(f"Starship Desk unavailable: {ex.__class__.__name__}: {ex}")
        exit_code = 3

    if desk:
        names, florida = site_info(desk)
        vehicles = {v["id"]: v for v in desk.get("vehicles") or []}
        flights = {f["id"]: f for f in desk.get("flights") or []}

        # New vehicles: a lane in the factory card from the first stack claim.
        if factory:
            for vid, v in sorted(vehicles.items(), key=lambda kv: num(kv[0])):
                if vid in lanes or v.get("block") != 3 or v.get("identityConfidence") not in (None, "confirmed"):
                    continue
                stacks = sorted((c for c in v.get("claims") or [] if c.get("confidence") == "confirmed"
                                 and (c.get("effect") or {}).get("type") == "stack"), key=lambda c: c["date"])
                if not stacks:
                    continue
                c = stacks[0]
                at = names.get(c["effect"].get("at"), "")
                lane = {"id": vid, "stk": 1, "m": [[local_day(c, CT), "a", clean(f"Stacking began in {at}" if at else "Stacking began")]]}
                factory["L"].append(lane)
                factory["L"].sort(key=lambda l: num(l["id"]))
                applied[c["id"]] = vid
                lanes = all_lanes(d)
                touched.add(id(factory))
                changes.append(f"{vid} added to In the factory (stacking began {lane['m'][0][0]})")

        # Pairings: confirmed assignments move lanes into their Flight card.
        for fid, f in sorted(flights.items(), key=lambda kv: int(re.sub(r"\D", "", kv[0]) or 0)):
            n = int(re.sub(r"\D", "", fid) or 0)
            asg = [a for a in f.get("assigned") or [] if a.get("confidence") == "confirmed"]
            if not asg or f.get("outcome"):
                continue
            card = next((c for c in d["cards"] if c["t"] == f"Flight {n}"), None)
            if card and not card.get("pend"):
                continue
            if not card:
                if not all(a["vehicle"] in lanes and lanes[a["vehicle"]][0].get("pend") for a in asg):
                    continue
                card = {"t": f"Flight {n}", "when": "Date TBD", "st": "Paired", "sc": "act", "pend": 1,
                        "launch": None, "note": "", "v": lanes[asg[0]["vehicle"]][0].get("v", "V3"), "L": []}
                first = next(i for i, c in enumerate(d["cards"]) if c is not factory)
                d["cards"].insert(first, card)
                changes.append(f"Flight {n} card added")
            for a in sorted(asg, key=lambda a: a.get("role") != "booster"):
                vid = a["vehicle"]
                if vid in lanes and lanes[vid][0] is not card and lanes[vid][0].get("pend"):
                    old, lane = lanes[vid]
                    old["L"].remove(lane)
                    card["L"].append(lane)
                    changes.append(f"{vid} paired to Flight {n} (from {old['t']})")
                    touched.update({id(card), id(old)})
            card["L"].sort(key=lambda l: num(l["id"]))
            d["cards"] = [c for c in d["cards"] if c.get("L")]
            lanes = all_lanes(d)

        # Milestones from claims.
        for vid, ms, cid in desk_events(desk, lanes, since):
            if cid in applied and applied[cid] == vid:
                continue
            if vid not in lanes:
                continue
            if lanes[vid][0] is factory and ms[1] == "p" and re.search(r"to (the )?(Mega Bay|High Bay|Gigabay)", ms[2]):
                continue  # sections arriving at the bay while a vehicle is still being stacked
            r = add(vid, ms, "Starship Desk " + cid)
            if r in ("applied", "already there"):
                applied[cid] = vid

        # Flight dates and outcomes.
        for c in d["cards"]:
            m = re.fullmatch(r"Flight (\d+)", c["t"])
            flown_by_ll2 = c.get("st") == "Flown, outcome to add"
            if not m or not (c.get("pend") or flown_by_ll2):
                continue
            f = flights.get(f"F{m.group(1)}")
            if not f:
                continue
            out = f.get("outcome")
            if out and out.get("confidence") == "confirmed":
                day = out.get("date") or c.get("launch")
                launch = c["launch"] if flown_by_ll2 and c.get("launch") else ((f.get("display") or {}).get("net") or day)
                code = {"caught": "c", "splashdown": "s"}
                txt = {"caught": "Caught by the tower", "splashdown": "Splashdown"}
                for lane in c["L"]:
                    role = "booster" if lane["id"].startswith("B") else "ship"
                    res = out.get(role)
                    if not res:
                        continue
                    if not any(x[1] == "l" for x in lane["m"]):
                        add(lane["id"], [launch, "l", f"Launch, {c['t']}"], "Starship Desk outcome", gate_old=False)
                    add(lane["id"], [out.get("date") if role == "ship" else launch, "o",
                                     clean(txt.get(res, str(res).capitalize())), code.get(res, "x")],
                        "Starship Desk outcome", gate_old=False)
                    lane.pop("stk", None)
                b, s = out.get("booster"), out.get("ship")
                c.pop("pend", None); c.pop("net", None)
                c["launch"] = launch
                c["when"] = nice(launch) + (" · " + c["when"].split(" · ", 1)[1] if " · " in c["when"] else "")
                c["sc"] = "c" if "caught" in (b, s) else ("s" if b and s and "x" not in (code.get(b, "x"), code.get(s, "x")) else "x")
                c["st"] = clean(f"Booster {b or 'unknown'}, ship {s or 'unknown'}", 40).replace("Booster splashdown", "Booster splashed down").replace("ship splashdown", "ship splashed down")
                c["note"] = f"Flown {nice(launch)}. Outcome from Starship Desk: booster {b or 'unknown'}, ship {s or 'unknown'}."
                touched.add(id(c))
                changes.append(f"{c['t']} flown {launch}: booster {b}, ship {s}")
                continue
            if flown_by_ll2:
                continue
            disp = f.get("display") or {}
            if disp.get("confidence") == "confirmed" and disp.get("net"):
                site = disp.get("site")
                where = "LC-39A, Florida" if site == "lc39a" else ("Starbase" if (site or "").startswith("pad") else disp.get("siteName"))
                when = "NET " + nice(disp["net"]) + (f" · {clean(where, 40)}" if where else "")
                if c.get("launch") != disp["net"] or c.get("when") != when:
                    changes.append(f"{c['t']} NET {c.get('launch') or 'TBD'} -> {disp['net']} (Starship Desk)")
                    c["launch"], c["net"], c["when"] = disp["net"], 1, when
                    touched.add(id(c))

    # ---- scanning agents
    inc = os.environ.get("INCOMING") or os.path.join(ROOT, "incoming")
    files = sorted(p for p in (os.listdir(inc) if os.path.isdir(inc) else []) if p.endswith(".json"))
    cache, fresh, reports = {}, [], []
    for name in files:
        path = os.path.join(inc, name)
        report = {"file": name, "checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "events": []}
        try:
            if os.path.getsize(path) > 1_000_000:
                raise ValueError("file over 1 MB")
            fx = json.load(open(path, encoding="utf-8"))
            err = check_agent_file(fx)
        except (ValueError, UnicodeDecodeError) as ex:
            fx, err = None, f"not valid JSON: {ex}"
        if err:
            report["error"] = err
            warnings.append(f"{name}: {err}")
        else:
            for i, e in enumerate(fx["events"]):
                fresh.append({"file": name, "i": i, "event": e, "first_seen": t0.isoformat(), "report": report})
        report_path = os.path.join(inc, "processed", name[:-5] + ".report.json")
        reports.append((path, report_path, report))

    pool = fresh + [dict(h, report=None) for h in held]
    still_held = []
    for item in pool:
        e = item["event"]
        vid, typ = e.get("vehicle"), e["type"]
        res = {"i": item["i"], "vehicle": vid, "type": typ, "date": e.get("date"), "summary": clean(e.get("summary"), 120)}
        srcs = e.get("sources") or []
        ok = [s for s in srcs if verified(s, cache)]
        res["verified"] = [s["url"] for s in ok]
        res["unverified"] = [s["url"] for s in srcs if s not in ok]
        day = agent_day(e)
        res["local_date"] = day
        status = e.get("status")
        det = e.get("details") if isinstance(e.get("details"), dict) else {}
        # A vehicle with no lane anywhere that has begun stacking: a new "In the factory" lane.
        new = bool(vid) and vid not in lanes and typ == "stack" and det.get("stage") == "began" \
            and agent_milestone(e)[1] == "Stacking began"
        desk_v = next((v for v in (desk or {}).get("vehicles") or [] if v.get("id") == vid), None) if new else None
        if typ in ("launch", "outcome", "assign"):
            res["result"], res["why"] = "ignored", "launches, outcomes and pairings come from Starship Desk and Launch Library 2"
        elif typ == "schedule":
            if status in ("happened", "planned") and any(official(s) for s in ok) and e.get("flight"):
                n = re.sub(r"\D", "", str(e["flight"]))
                c = next((c for c in d["cards"] if c["t"] == f"Flight {n}" and c.get("pend")), None)
                net = (e.get("details") or {}).get("net")
                if c and net and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(net)) and c.get("launch") != net and not desk:
                    c["launch"], c["net"] = net, 1
                    c["when"] = "NET " + nice(net) + (" · " + c["when"].split(" · ", 1)[1] if " · " in c["when"] else "")
                    changes.append(f"{c['t']} NET -> {net} (scanning agent, official source)")
                    touched.add(id(c))
                    res["result"] = "applied"
                else:
                    res["result"], res["why"] = "ignored", "dates come from Starship Desk while it is up"
            else:
                res["result"], res["why"] = "ignored", "a schedule needs a verified official source"
        elif status != "happened":
            res["result"], res["why"] = "ignored", "only events that have happened are plotted"
        elif not new and (not vid or vid not in lanes or not lanes[vid][0].get("pend")):
            res["result"], res["why"] = "ignored", "vehicle has no lane on an unflown card"
        elif new and not factory:
            res["result"], res["why"] = "ignored", 'new vehicle, but there is no "In the factory" card to add it to'
        elif new and desk_v and desk_v.get("block") is not None and desk_v.get("block") != 3:
            res["result"], res["why"] = "ignored", f"Starship Desk lists {vid} as Block {clean(desk_v.get('block'), 10)}; only new Block 3 vehicles get a lane"
        elif date.fromisoformat(day) > t0 or date.fromisoformat(day) < t0 - timedelta(days=21):
            res["result"], res["why"] = "rejected", "date is in the future or more than 21 days ago"
        else:
            mt, label = agent_milestone(e)
            if new:
                site = clean(det.get("site"), 40)
                label = clean(f"Stacking began in {site}" if site else "Stacking began")
            if not new and near(lanes[vid][1]["m"], mt, day):
                res["result"], res["why"] = "duplicate", "already plotted (Starship Desk or by hand) within a day"
            else:
                # Corroboration: verified sources from all agent reports of the same event,
                # plus any unconfirmed Starship Desk claim of the same type within a day.
                pubs = set()
                for o in pool:
                    oe = o["event"]
                    if oe.get("vehicle") == vid and oe["type"] == typ and abs((date.fromisoformat(agent_day(oe)) - date.fromisoformat(day)).days) <= 1:
                        pubs.update(publisher(s) for s in (oe.get("sources") or []) if verified(s, cache))
                if desk:
                    for x, ms, cid in desk_events({**desk, "vehicles": [dict(v, claims=[dict(c, confidence="confirmed") for c in v.get("claims") or [] if c.get("confidence") != "confirmed"])
                                                                      for v in desk.get("vehicles") or [] if v["id"] == vid]}, lanes, since):
                        if ms[1] == mt and abs((date.fromisoformat(ms[0]) - date.fromisoformat(day)).days) <= 1:
                            pubs.add("starshipdesk:" + cid)
                if (any(official(s) for s in ok) or len(pubs) >= 2) and new:
                    factory["L"].append({"id": vid, "stk": 1, "m": [[day, "a", label]]})
                    factory["L"].sort(key=lambda l: num(l["id"]))
                    lanes = all_lanes(d)
                    touched.add(id(factory))
                    changes.append(f"{vid} added to In the factory (stacking began {day})")
                    res["result"] = "applied"
                    res["why"] = "official source" if any(official(s) for s in ok) else f"{len(pubs)} independent verified sources"
                elif any(official(s) for s in ok) or len(pubs) >= 2:
                    r = add(vid, [day, mt, label], f"agent file {item['file']}#{item['i']}", gate_old=False)
                    res["result"] = "applied" if r == "applied" else "duplicate"
                    res["why"] = "official source" if any(official(s) for s in ok) else f"{len(pubs)} independent verified sources"
                    if r != "applied":
                        res["why"] = r
                elif not ok:
                    res["result"], res["why"] = "rejected", "no quote was found at its source"
                elif (t0 - date.fromisoformat(item["first_seen"])).days >= HOLD_DAYS:
                    res["result"], res["why"] = "expired", f"held {HOLD_DAYS} days without a second source"
                else:
                    res["result"], res["why"] = "held", "one verified source; waiting for a second or for Starship Desk"
                    still_held.append({k: item[k] for k in ("file", "i", "event", "first_seen")})
        if item.get("report") is not None:
            item["report"]["events"].append(res)
        elif res["result"] in ("expired", "rejected"):
            print(f"  held agent event {item['file']}#{item['i']} dropped: {res.get('why')}")
        print(f"  agent {item['file']}#{item['i']} {vid} {typ} {day}: {res['result']} ({res.get('why', '')})")
    state["held"] = still_held

    # ---- text that follows the data
    for c in d["cards"]:
        if id(c) not in touched or not c.get("pend"):
            continue
        st = card_status(c)
        if st and st != c.get("st"):
            changes.append(f"{c['t']} status: {c.get('st')} -> {st}")
            c["st"] = st
        if re.fullmatch(r"Flight \d+", c["t"]):
            c["note"] = "Latest: " + latest_line(c)
    pend = [c for c in d["cards"] if c.get("pend")]
    updated = lead_bold_update(d)
    if updated:
        d["leadBold"] = updated
    recent = sorted(((l["m"][-1], l["id"]) for c in pend for l in c["L"] if l["m"][-1][1] != "a" or "complete" in l["m"][-1][2]),
                    key=lambda t: t[0][0], reverse=True)[:3]
    if recent and touched:
        d["lead"] = "Latest: " + "; ".join(
            f"{vname(v)}, {x[2][0].lower() + x[2][1:] if x[2][:2].istitle() else x[2]} ({nice(x[0], False)})" for x, v in recent) + "."
    if changes:
        state["lastNew"] = t0.isoformat()
    if desk:
        d["asOf"] = t0.isoformat()
    last = state.get("lastNew")
    if last and (t0 - date.fromisoformat(last)).days >= 7:
        warnings.append(f"no new milestones since {last}")

    errs = check_schema(d)
    for w in warnings:
        print(f"::warning::{w}")
    if errs:
        for e in errs:
            print(f"::error::data.json schema: {e}")
        return 1
    print("\n".join(changes) or "No milestone changes")
    if os.environ.get("CHANGES_OUT"):
        open(os.environ["CHANGES_OUT"], "w").write("\n".join(changes))
    for path, rp, rep in reports:
        counts = {}
        for ev in rep["events"]:
            counts[ev["result"]] = counts.get(ev["result"], 0) + 1
        print(f"  {rep['file']}: {counts or rep.get('error')}")
    if DRY:
        print("DRY_RUN: nothing written")
        print(json.dumps([r[2] for r in reports], indent=1))
        return exit_code
    json.dump(d, open(DATA, "w"), ensure_ascii=False, indent=1)
    open(DATA, "a").write("\n")
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(state, open(STATE, "w"), ensure_ascii=False, indent=1, sort_keys=True)
    open(STATE, "a").write("\n")
    for path, rp, rep in reports:
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        json.dump(rep, open(rp, "w"), ensure_ascii=False, indent=1)
        shutil.move(path, os.path.join(os.path.dirname(rp), os.path.basename(path)))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
