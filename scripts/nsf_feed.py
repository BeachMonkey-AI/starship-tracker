#!/usr/bin/env python3
"""Find NASASpaceflight articles about vehicles that haven't flown yet.

Build milestones (stacking, cryo tests, static fires, rollouts) aren't in
Launch Library, so update_launches.py can't keep them current. This reads the
NASASpaceflight RSS feed and lists, in issues.json, each recent article that
names a pending vehicle (B23, Ship 43, ...) or pending flight, so a person or
agent can add the milestones by hand. It never edits data.json.

Modes:
  python3 scripts/nsf_feed.py             Leads (daily workflow). Appends one
                                          issue per matching article to
                                          ISSUES_OUT. Never fails the job: if the
                                          feed is down it prints a warning.
  python3 scripts/nsf_feed.py --validate  Strict check (validate-nsf-feed.yml).
                                          Exits 1 unless the feed is reachable,
                                          parses as RSS, and is fresh. Prints
                                          what leads mode would open.

Env: NSF_FILE reads a saved feed instead of fetching it (tests).
     ISSUES_OUT issues file to append to (default issues.json).
     NSF_LOOKBACK_DAYS how far back to look for leads (default 21).
"""
import html, json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

FEED = "https://www.nasaspaceflight.com/feed/"
DATA = os.path.join(os.path.dirname(__file__), "..", "data.json")
ISSUES = os.environ.get("ISSUES_OUT", "issues.json")
LOOKBACK = int(os.environ.get("NSF_LOOKBACK_DAYS", "21"))
CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"
STARSHIP = re.compile(r"Starship|Super Heavy|Starbase", re.I)
MIN_ITEMS = 5     # the feed normally carries 10+
MAX_AGE_DAYS = 7  # NSF publishes most days; a week of silence means a stale or wrong feed


def fetch():
    if os.environ.get("NSF_FILE"):
        return open(os.environ["NSF_FILE"], "rb").read()
    req = urllib.request.Request(FEED, headers={
        "User-Agent": "starship-tracker-updater (+https://github.com/BeachMonkey-AI/starship-tracker)",
        "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def text(s):
    """Plain text from an RSS HTML fragment."""
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse(raw):
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ValueError(f"not an RSS 2.0 feed (root <{root.tag}>)")
    items = []
    for it in channel.findall("item"):
        pub = it.findtext("pubDate")
        try:
            when = parsedate_to_datetime(pub) if pub else None
        except (TypeError, ValueError):
            when = None
        items.append({
            "title": text(it.findtext("title")),
            "link": (it.findtext("link") or "").strip(),
            "published": when,
            "body": text(it.findtext("description")) + " " + text(it.findtext(CONTENT_NS)),
        })
    return items


def targets(d):
    """Regexes for each pending vehicle and flight on the page."""
    out = {}
    for c in d["cards"]:
        if not c.get("pend"):
            continue
        m = re.fullmatch(r"Flight (\d+)", c["t"])
        if m:
            out[c["t"]] = re.compile(rf"\bFlight\s*{m.group(1)}\b", re.I)
        for lane in c["L"]:
            vid = lane["id"]
            word = {"B": "Booster", "S": "Ship"}.get(vid[0])
            if word and vid[1:].isdigit():
                out[vid] = re.compile(rf"\b(?:{vid[0]}|{word})\s?-?{vid[1:]}\b", re.I)
    return out


def snippets(body, pats, limit=3):
    """Up to `limit` sentences naming a target, for the issue body."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+", body):
        if any(p.search(s) for p in pats):
            s = s.strip()
            out.append(s if len(s) <= 300 else s[:297] + "...")
            if len(out) == limit:
                break
    return out


def leads(items, d, today=None):
    today = today or datetime.now(timezone.utc).date()
    since = max(date.fromisoformat(d["asOf"]) if d.get("asOf") else date.min,
                today - timedelta(days=LOOKBACK))
    tg = targets(d)
    found = []
    for it in items:
        if not it["published"] or it["published"].date() < since:
            continue
        hay = it["title"] + " " + it["body"]
        if not STARSHIP.search(hay):
            continue
        hits = [name for name, p in tg.items() if p.search(hay)]
        if not hits:
            continue
        pats = [tg[h] for h in hits]
        day = it["published"].date().isoformat()
        quotes = "\n".join(f"> {s}" for s in snippets(it["body"], pats))
        # The workflow finds existing issues with a quoted title search, so a
        # double quote in the title would break it and reopen the issue daily.
        title = re.sub(r'["“”]', "'", it["title"])
        found.append({
            "title": f"NSF: {title}"[:200],
            "body": (f"NASASpaceflight published **[{it['title']}]({it['link']})** on {day}. "
                     f"It mentions **{', '.join(hits)}**, which the tracker shows as not yet flown.\n\n"
                     + (quotes + "\n\n" if quotes else "")
                     + "To do by hand in `data.json`, from the article (not this summary):\n"
                       "- add any new dated milestones to those vehicles' lanes\n"
                       "- update the card's `st`, `note` and `when` if they changed\n"
                       "- bump `asOf`\n\n"
                       "Close this issue if the article has nothing new.\n"),
        })
    return found


def validate(items, now=None):
    now = now or datetime.now(timezone.utc)
    problems = []
    if len(items) < MIN_ITEMS:
        problems.append(f"only {len(items)} item(s), expected at least {MIN_ITEMS}")
    for i, it in enumerate(items):
        if not it["title"]:
            problems.append(f"item {i} has no title")
        if not it["link"].startswith("https://www.nasaspaceflight.com/"):
            problems.append(f"item {i} link is not a nasaspaceflight.com URL: {it['link']!r}")
        if not it["published"]:
            problems.append(f"item {i} has no parseable pubDate")
    dated = [it["published"] for it in items if it["published"]]
    if dated:
        age = now - max(dated)
        if age > timedelta(days=MAX_AGE_DAYS):
            problems.append(f"newest item is {age.days} days old (limit {MAX_AGE_DAYS})")
    return problems


def main():
    strict = "--validate" in sys.argv[1:]
    d = json.load(open(DATA))
    try:
        raw = fetch()
        items = parse(raw)
    except Exception as e:  # network, HTTP or XML errors
        msg = f"NASASpaceflight feed unavailable: {type(e).__name__}: {e}"
        if strict:
            print(f"FAIL: {msg}")
            return 1
        print(f"warning: {msg}; no NSF leads this run")
        return 0

    found = leads(items, d)
    if strict:
        print(f"Fetched {len(raw):,} bytes, {len(items)} items")
        for it in items:
            p = it["published"].strftime("%Y-%m-%d %H:%MZ") if it["published"] else "????"
            star = "*" if STARSHIP.search(it["title"] + " " + it["body"]) else " "
            print(f" {star} {p}  {it['title']}")
        print(f"(* = mentions Starship/Super Heavy/Starbase)\n")
        print(f"Pending targets: {', '.join(targets(d))}")
        print(f"Leads since {d.get('asOf')} (max {LOOKBACK} days): {len(found)}")
        for f in found:
            print(f"  - {f['title']}")
        problems = validate(items)
        if problems:
            print("\nFAIL:\n  " + "\n  ".join(problems))
            return 1
        print("\nPASS: feed reachable, valid RSS, fresh")
        return 0

    existing = json.load(open(ISSUES)) if os.path.exists(ISSUES) else []
    json.dump(existing + found, open(ISSUES, "w"), indent=1)
    print(f"{len(found)} NSF lead(s) about pending vehicles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
