#!/usr/bin/env python3
"""Refresh launch dates in data.json from Launch Library 2 (thespacedevs.com).

Run twice a day by .github/workflows/update-launches.yml, before ingest.py. Uses one unauthenticated
API call (free tier: 15 calls an hour). Only touches cards titled "Flight N":

- A pending flight whose Launch Library date is precise to the day or better
  gets that date as its no-earlier-than (NET) date and launch site.
  Month- or year-only placeholders are ignored, so a sourced date is never
  replaced by a vaguer one.
- A pending flight that Launch Library shows as flown (success, failure or
  partial failure) gets a launch milestone on each vehicle, loses its
  pending flag, and is listed in issues.json so a person or agent can add the
  booster and ship outcomes, which Launch Library doesn't track.
- A numbered flight in Launch Library with no card is listed in issues.json.

Build milestones, pairings, outcomes and Starship Desk's confirmed dates
(which win over these) are added afterwards by scripts/ingest.py.

Every successful run also stamps "refreshed" (UTC) so the page can show when
the data was last checked.

Env: LL2_FILE reads a saved API response instead of calling the API (tests).
"""
import json, os, re, sys, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

API = ("https://ll.thespacedevs.com/2.3.0/launches/"
       "?search=starship&ordering=-net&limit=40&mode=normal")
DATA = os.path.join(os.path.dirname(__file__), "..", "data.json")
ISSUES = os.environ.get("ISSUES_OUT", "issues.json")
FINE = {"SEC", "MIN", "HR", "DAY", "Second", "Minute", "Hour", "Day"}
FLOWN = {3, 4, 7}  # Success, Failure, Partial Failure
MN = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def fetch():
    if os.environ.get("LL2_FILE"):
        return json.load(open(os.environ["LL2_FILE"]))
    req = urllib.request.Request(API, headers={"User-Agent": "starship-tracker-updater"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def site(l):
    pad = l.get("pad") or {}
    loc = ((pad.get("location") or {}).get("name") or "")
    name = pad.get("name") or ""
    if "Kennedy" in loc or "39A" in name:
        return "LC-39A, Florida"
    if "Starbase" in loc or "Boca Chica" in loc:
        return "Starbase"
    return name or loc or None


def local_date(l):
    tz = ZoneInfo("America/New_York" if site(l) == "LC-39A, Florida" else "America/Chicago")
    t = datetime.fromisoformat(l["net"].replace("Z", "+00:00")).astimezone(tz)
    return t.date().isoformat()


def nice(d, year=True):
    y, m, dd = map(int, d.split("-"))
    return f"{MN[m-1]} {dd}" + (f", {y}" if year else "")


def pair(c):
    names = {"B": "Booster", "S": "Ship"}
    return " + ".join(f"{names.get(l['id'][0], '')} {l['id'][1:]}".strip() for l in c["L"])


def main():
    d = json.load(open(DATA))
    res = fetch()["results"]
    ll = {}
    for l in res:
        m = re.search(r"Flight (\d+)", l["name"])
        if m:
            ll.setdefault(int(m.group(1)), l)
    cards = {int(m.group(1)): c for c in d["cards"]
             if (m := re.fullmatch(r"Flight (\d+)", c["t"]))}
    changes, issues = [], []
    for n, c in sorted(cards.items()):
        l = ll.get(n)
        if not l or not c.get("pend"):
            continue
        st = (l.get("status") or {}).get("id")
        prec = (l.get("net_precision") or {})
        when = site(l)
        if st in FLOWN:
            day = local_date(l)
            for lane in c["L"]:
                if not any(e[1] == "l" for e in lane["m"]):
                    lane["m"].append([day, "l", f"Launch, Flight {n}"])
                lane.pop("stk", None)
            c.pop("pend", None); c.pop("net", None)
            c["launch"] = day
            c["when"] = nice(day) + (f" · {when}" if when else "")
            c["st"] = "Flown, outcome to add"
            c["sc"] = "act"
            changes.append(f"Flight {n} flew on {day}")
            issues.append({"title": f"Flight {n} flew on {nice(day)}: add outcomes",
                           "body": f"Launch Library 2 lists **{l['name']}** as "
                                   f"**{l['status'].get('name', 'flown')}** on {day}.\n\n"
                                   "The updater added the launch milestone. Still to do by hand in `data.json`:\n"
                                   f"- an `o` outcome milestone for each of {', '.join(x['id'] for x in c['L'])} (caught `c`, splashdown `s` or lost `x`)\n"
                                   "- the card's `st`, `sc` and `note`\n"
                                   "- `headline`, `leadBold`, `lead` and `caveats` if they mention this flight\n"})
        elif prec.get("abbrev") in FINE or prec.get("name") in FINE:
            day = local_date(l)
            new_when = "NET " + nice(day) + (f" · {when}" if when else "")
            if c.get("launch") != day or c.get("when") != new_when:
                old = c.get("launch")
                c["launch"], c["net"], c["when"] = day, 1, new_when
                changes.append(f"Flight {n} NET {old or 'TBD'} -> {day}")
    for n, l in sorted(ll.items()):
        if n not in cards and (l.get("status") or {}).get("id") not in FLOWN and n > max(cards):
            issues.append({"title": f"Flight {n} is in Launch Library: add a card",
                           "body": f"Launch Library 2 lists **{l['name']}** (NET {l['net']}). "
                                   "`data.json` has no `Flight " + str(n) + "` card yet."})
    if changes:
        nxt = sorted((c for c in d["cards"] if c.get("pend") and c.get("launch")),
                     key=lambda c: c["launch"])
        if nxt and d.get("leadBold", "").startswith("Flight "):
            c = nxt[0]
            d["leadBold"] = f"{c['t']} ({pair(c)}) is next, no earlier than {nice(c['launch'], False)}."
    # Stamp every successful check, changed or not, so the page shows when it was last refreshed.
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    d = {k: v for k, v in d.items() if k != "refreshed"}
    d = dict(list(d.items())[:1] + [("refreshed", stamp)] + list(d.items())[1:])
    json.dump(d, open(DATA, "w"), ensure_ascii=False, indent=1)
    open(DATA, "a").write("\n")
    json.dump(issues, open(ISSUES, "w"), indent=1)
    print("\n".join(changes) or "No launch changes")
    print(f"{len(issues)} issue(s) to open")


if __name__ == "__main__":
    sys.exit(main())
