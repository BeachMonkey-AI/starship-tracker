"""Tests for scripts/ingest.py. Run: python3 -m unittest discover tests"""
import json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "ingest.py")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import ingest  # noqa: E402
import update_launches  # noqa: E402


class Helpers(unittest.TestCase):
    def test_uk_time_becomes_local_date(self):
        c = {"date": "2026-12-05", "summary": "fired at about 00:09 GMT on 5 Dec"}
        self.assertEqual(ingest.local_day(c, ingest.CT), "2026-12-04")
        self.assertEqual(ingest.local_day(dict(c, summary="at 18:14 GMT"), ingest.CT), "2026-12-05")
        self.assertEqual(ingest.local_day(dict(c, summary="no time given"), ingest.CT), "2026-12-05")

    def test_fire_labels(self):
        self.assertEqual(ingest.fire_label("all six engines fired for about 60 seconds, six-engine test", "nominal"), "6-engine static fire, ~60 s")
        self.assertEqual(ingest.fire_label("fired all 33 engines in a full duration static fire", None), "33-engine static fire, full duration")
        self.assertEqual(ingest.fire_label("completed a single-engine static fire", None), "1-engine static fire")

    def test_clean_strips_markup(self):
        self.assertEqual(ingest.clean("a <b>x</b> & y."), "a bx/b and y")

    def test_quote_check(self):
        page = {"https://x.com/NASASpaceflight/status/1": json.dumps({"html": "<p>Ship 43 has left Megabay&nbsp;2 — now rolling</p>"})}
        fetch = lambda u: page[next(k for k in page if k in __import__("urllib.parse").parse.unquote(u))]
        ok = {"url": "https://x.com/NASASpaceflight/status/1", "quote": "Ship 43 has left Megabay 2 - now rolling"}
        bad = dict(ok, quote="Ship 43 has left Megabay 2 and is at Massey's")
        self.assertTrue(ingest.verified(ok, {}, fetch))
        self.assertFalse(ingest.verified(bad, {}, fetch))

    def test_place_names(self):
        self.assertEqual(ingest.place("Gigabay (Florida)"), "the Gigabay in Florida")
        self.assertEqual(ingest.place("Gigabay (Starbase)"), "the Gigabay")

    def test_publishers_and_official(self):
        self.assertEqual(ingest.publisher({"url": "https://x.com/SpaceX/status/9", "publisher": "@SpaceX"}), "spacex")
        self.assertTrue(ingest.official({"url": "https://x.com/SpaceX/status/9"}))
        self.assertTrue(ingest.official({"url": "https://www.starbase.texas.gov/beach-road-access"}))
        self.assertFalse(ingest.official({"url": "https://x.com/NASASpaceflight/status/9"}))

    def test_agent_file_check(self):
        self.assertIsNone(ingest.check_agent_file(json.load(open(os.path.join(FIX, "incoming", "scan-20261209T1911Z.json")))))
        self.assertIn("unknown type", ingest.check_agent_file({"events": [{"type": "rumour", "date": "2026-12-01", "sources": []}]}))
        self.assertIn("https", ingest.check_agent_file({"events": [{"type": "move", "date": "2026-12-01", "sources": [{"url": "javascript:x"}]}]}))

    def test_schema(self):
        d = json.load(open(os.path.join(FIX, "data.json")))
        self.assertEqual(ingest.check_schema(d), [])
        d["cards"][0]["L"][0]["m"].append(["2026-13-01", "s", "x"])
        self.assertTrue(ingest.check_schema(d))

    def flight_data(self, lead, f17_launch=None, f16_pending=False):
        cards = [
            {"t": "Flight 17", "pend": 1, "launch": f17_launch, "L": [{"id": "B24"}, {"id": "S44"}]},
            {"t": "Flight 16", "launch": "2026-12-21", "L": [{"id": "B23"}, {"id": "S43"}]},
            {"t": "Flight 15", "launch": "2026-11-13", "L": [{"id": "B18"}, {"id": "S37"}]},
        ]
        if f16_pending:
            cards[1]["pend"] = 1
        return {"leadBold": lead, "cards": cards}

    def test_lead_bold_names_undated_next_after_a_flown_flight(self):
        lead = "Flight 16 (Booster 23 + Ship 43) is next, no earlier than Dec 21."
        d = self.flight_data(lead)
        self.assertEqual(ingest.lead_bold_update(d), "Flight 17 is next, date TBD.")
        update_launches.sync_lead_bold(d, [])
        self.assertEqual(d["leadBold"], "Flight 17 is next, date TBD.")

    def test_lead_bold_keeps_dated_wording_and_skips_it_without_changes(self):
        lead = "Flight 16 (Booster 23 + Ship 43) is next, no earlier than Dec 21."
        d = self.flight_data(lead, f17_launch="2027-01-15")
        self.assertEqual(
            ingest.lead_bold_update(d),
            "Flight 17 (Booster 24 + Ship 44) is next, no earlier than Jan 15.")
        update_launches.sync_lead_bold(d, [])
        self.assertEqual(d["leadBold"], lead)
        update_launches.sync_lead_bold(d, ["Flight 17 NET TBD -> 2027-01-15"])
        self.assertEqual(d["leadBold"], "Flight 17 (Booster 24 + Ship 44) is next, no earlier than Jan 15.")

    def test_lead_bold_stays_when_it_already_names_a_later_flight(self):
        d = self.flight_data("Flight 17 is next, date TBD.")
        self.assertIsNone(ingest.lead_bold_update(d))
        # Flight 16 has not flown, and it is the next flight, with no date yet.
        d = self.flight_data("Flight 16 is next, no earlier than Dec 21.", f16_pending=True)
        d["cards"][1]["launch"] = None
        self.assertIsNone(ingest.lead_bold_update(d))
        d = self.flight_data("Stacking continues.")
        self.assertIsNone(ingest.lead_bold_update(d))


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copy(os.path.join(FIX, "data.json"), os.path.join(self.tmp, "data.json"))
        self.inc = os.path.join(self.tmp, "incoming")
        os.makedirs(self.inc)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_ingest(self, **env):
        e = dict(os.environ, DESK_FILE=os.path.join(FIX, "desk.json"), INCOMING=self.inc, TODAY="2026-12-12",
                 NO_VERIFY="1", DATA_FILE=os.path.join(self.tmp, "data.json"),
                 STATE_FILE=os.path.join(self.tmp, "state.json"))
        for k in ("DRY_RUN", "INCOMING_DIR", "CHANGES_OUT", "DESK_STALE_CHECK"):
            e.pop(k, None)
        e.update(env)
        r = subprocess.run([sys.executable, "-I", SCRIPT], env=e, capture_output=True, text=True)
        return r, json.load(open(os.path.join(self.tmp, "data.json")))

    def lane(self, d, vid):
        return next(l for c in d["cards"] for l in c["L"] if l["id"] == vid)

    def card(self, d, t):
        return next(c for c in d["cards"] if c["t"] == t)

    def test_desk_milestones(self):
        r, d = self.run_ingest()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        s43 = self.lane(d, "S43")["m"]
        self.assertIn(["2026-12-05", "s", "6-engine static fire, ~60 s"], s43)
        self.assertEqual(sum(1 for x in s43 if x[0] == "2026-12-04" and x[1] == "s"), 1, "1-engine fire must not duplicate the hand entry")
        b23 = self.lane(d, "B23")["m"]
        self.assertIn(["2026-12-11", "s", "33-engine static fire, full duration"], b23)
        self.assertIn(["2026-12-09", "p", "Lifted onto the launch mount at Starbase Pad 2"], b23)
        self.assertFalse(any("ring" in x[2].lower() for x in b23), "ring yard moves are skipped")
        b24 = self.lane(d, "B24")["m"]
        self.assertIn(["2026-12-07", "p", "Left port by barge"], b24, "01:15 UK on 8 Dec is Dec 7 in Texas")
        self.assertIn(["2026-12-12", "p", "Arrived at Port Canaveral"], b24)
        self.assertFalse(any(x[0] == "2026-11-01" for x in b24), "claims older than the lane are not back-filled")
        self.assertFalse(any("<" in x[2] for c in d["cards"] for l in c["L"] for x in l["m"]))
        s46 = self.lane(d, "S46")
        self.assertNotIn("stk", s46)
        self.assertEqual(s46["m"][-1], ["2026-12-08", "a", "Stacking complete"])
        b26 = self.lane(d, "B26")
        self.assertEqual(b26, {"id": "B26", "stk": 1, "m": [["2026-12-05", "a", "Stacking began in Mega Bay 1"]]})
        self.assertIn(b26, self.card(d, "In the factory")["L"])
        self.assertNotIn("S47", json.dumps(d), "vehicles with no stack claim are not added")
        f16 = self.card(d, "Flight 16")
        self.assertEqual((f16["launch"], f16["when"], f16["st"]), ("2026-12-20", "NET Dec 20, 2026 · Starbase", "Static fires done"))
        self.assertTrue(f16["note"].startswith("Latest: "))
        self.assertEqual(self.card(d, "Flight 17")["st"], "Booster 24 in Florida")
        self.assertIn("no earlier than Dec 20", d["leadBold"])
        self.assertIn("Booster 23 + Ship 43", d["leadBold"])
        self.assertEqual(d["asOf"], "2026-12-12")
        self.assertEqual(ingest.check_schema(d), [])

    def test_flown_flight_with_undated_next_updates_lead(self):
        p = os.path.join(self.tmp, "data.json")
        d = json.load(open(p))
        c = self.card(d, "Flight 16")
        c.pop("pend", None)
        c.pop("net", None)
        c["launch"] = "2026-12-21"
        c["st"] = "Booster caught, ship caught"
        d["leadBold"] = "Flight 16 (Booster 23 + Ship 43) is next, no earlier than Dec 21."
        json.dump(d, open(p, "w"))
        r, d = self.run_ingest()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(d["leadBold"], "Flight 17 is next, date TBD.")
        self.assertIsNone(self.card(d, "Flight 17").get("launch"))

    def test_second_run_changes_nothing(self):
        self.run_ingest()
        before = open(os.path.join(self.tmp, "data.json")).read()
        r, _ = self.run_ingest()
        self.assertIn("No milestone changes", r.stdout)
        self.assertEqual(before, open(os.path.join(self.tmp, "data.json")).read())

    def test_deleted_milestone_stays_deleted(self):
        self.run_ingest()
        p = os.path.join(self.tmp, "data.json")
        d = json.load(open(p))
        lane = self.lane(d, "B24")
        lane["m"] = [x for x in lane["m"] if "Port Canaveral" not in x[2]]
        json.dump(d, open(p, "w"))
        _, d = self.run_ingest()
        self.assertFalse(any("Port Canaveral" in x[2] for x in self.lane(d, "B24")["m"]))

    def test_dry_run_writes_nothing(self):
        before = open(os.path.join(self.tmp, "data.json")).read()
        r, _ = self.run_ingest(DRY_RUN="1")
        self.assertIn("DRY_RUN", r.stdout)
        self.assertEqual(before, open(os.path.join(self.tmp, "data.json")).read())

    def test_agent_dec9_file_fills_gaps_desk_lacks(self):
        # The fixture's Starship Desk data lacks S43's Dec 4 roll and B25's stacking, so the agent's
        # two-source report of the roll is plotted and its one-source B25 report is held.
        shutil.copy(os.path.join(FIX, "incoming", "scan-20261209T1911Z.json"), self.inc)
        r, d = self.run_ingest()
        rep = json.load(open(os.path.join(self.inc, "processed", "scan-20261209T1911Z.report.json")))
        by = {(e["vehicle"], e["type"], e["date"]): e["result"] for e in rep["events"]}
        self.assertEqual(by[("S43", "move", "2026-12-04")], "applied", r.stdout)
        self.assertEqual(by[("B25", "stack", "2026-12-04")], "held")
        self.assertEqual(by[("S43", "static_fire", "2026-12-05")], "duplicate")
        self.assertEqual(by[("B23", "static_fire", "2026-12-10")], "ignored")
        self.assertIn(["2026-12-04", "p", "Rolled from Mega Bay 2 to Massey's for static fire campaign"], self.lane(d, "S43")["m"])
        self.assertTrue(os.path.exists(os.path.join(self.inc, "processed", "scan-20261209T1911Z.json")))
        self.assertFalse(os.path.exists(os.path.join(self.inc, "scan-20261209T1911Z.json")))

    def outcome_desk(self):
        desk = json.load(open(os.path.join(FIX, "desk.json")))
        desk["flights"][0]["outcome"] = {"booster": "caught", "ship": "splashdown", "date": "2026-12-20", "confidence": "confirmed"}
        p = os.path.join(self.tmp, "flown.json")
        json.dump(desk, open(p, "w"))
        return p

    def test_outcome_marks_flight_flown(self):
        _, d = self.run_ingest(DESK_FILE=self.outcome_desk())
        c = self.card(d, "Flight 16")
        self.assertNotIn("pend", c)
        self.assertEqual((c["launch"], c["sc"], c["st"]), ("2026-12-20", "c", "Booster caught, ship splashed down"))
        self.assertIn(["2026-12-20", "o", "Caught by the tower", "c"], self.lane(d, "B23")["m"])
        self.assertIn(["2026-12-20", "o", "Splashdown", "s"], self.lane(d, "S43")["m"])
        self.assertEqual(ingest.check_schema(d), [])

    def test_outcome_after_launch_library_marked_it_flown(self):
        p = os.path.join(self.tmp, "data.json")
        d = json.load(open(p))
        c = self.card(d, "Flight 16")
        for l in c["L"]:
            l["m"].append(["2026-12-21", "l", "Launch, Flight 16"])
        c.pop("pend"); c.pop("net"); c["launch"] = "2026-12-21"; c["st"] = "Flown, outcome to add"
        json.dump(d, open(p, "w"))
        _, d = self.run_ingest(DESK_FILE=self.outcome_desk())
        b23 = self.lane(d, "B23")["m"]
        self.assertEqual(sum(1 for x in b23 if x[1] == "l"), 1)
        self.assertEqual(self.card(d, "Flight 16")["launch"], "2026-12-21")
        self.assertIn("o", [x[1] for x in b23])

    def scan(self, name, events):
        json.dump({"agent": "scout", "events": events}, open(os.path.join(self.inc, name), "w"))

    def ev(self, url, quote, **kw):
        e = {"vehicle": "S44", "type": "move", "status": "happened", "date": "2026-12-11",
             "time_utc": "2026-12-11T15:00Z", "summary": "Rolled to Massey's for static fire",
             "sources": [{"url": url, "publisher": "x", "quote": quote}]}
        e.update(kw)
        return e

    def test_agent_one_source_is_held_then_second_source_applies(self):
        self.scan("scout-a.json", [self.ev("https://x.com/RGVaerialphotos/status/1", "Ship 44 is rolling to Massey's now")])
        _, d = self.run_ingest()
        self.assertFalse(any("Massey's for static" in x[2] for x in self.lane(d, "S44")["m"]))
        state = json.load(open(os.path.join(self.tmp, "state.json")))
        self.assertEqual(len(state["held"]), 1)
        self.scan("scout-b.json", [self.ev("https://x.com/NASASpaceflight/status/2", "Ship 44 rolling out to Massey's this morning")])
        r, d = self.run_ingest()
        self.assertIn(["2026-12-11", "p", "Rolled to Massey's for static fire"], self.lane(d, "S44")["m"], r.stdout)
        self.assertEqual(json.load(open(os.path.join(self.tmp, "state.json")))["held"], [])

    def test_agent_official_source_applies_alone(self):
        self.scan("scout-c.json", [self.ev("https://x.com/SpaceX/status/3", "Ship 44 is headed to the test site", type="static_fire",
                                          details={"engines": 6, "duration_s": 60}, summary="6-engine static fire")])
        _, d = self.run_ingest()
        self.assertIn(["2026-12-11", "s", "6-engine static fire, ~60 s"], self.lane(d, "S44")["m"])

    def test_agent_planned_and_future_are_not_plotted(self):
        self.scan("scout-d.json", [self.ev("https://x.com/SpaceX/status/4", "Ship 44 static fire planned", status="planned"),
                                  self.ev("https://x.com/SpaceX/status/5", "Ship 44 rolled out tomorrow", date="2026-12-20", time_utc=None)])
        _, d = self.run_ingest()
        rep = json.load(open(os.path.join(self.inc, "processed", "scout-d.report.json")))
        self.assertEqual([e["result"] for e in rep["events"]], ["ignored", "rejected"])

    # New vehicles from scanning agents: S47 is in the fixture's Starship Desk data (Block 3, no claims), not in data.json.
    def s47(self, url, quote, stage="began", **kw):
        e = self.ev(url, quote, vehicle="S47", type="stack", date="2026-12-12", time_utc=None,
                    summary="Ship 47 stacking began in Mega Bay 2", details={"stage": stage, "site": "Mega Bay 2"})
        e.update(kw)
        return e

    def report(self, name):
        return json.load(open(os.path.join(self.inc, "processed", name[:-5] + ".report.json")))["events"]

    def has(self, d, vid):
        return any(l["id"] == vid for c in d["cards"] for l in c["L"])

    def test_agent_new_vehicle_two_sources_adds_factory_lane(self):
        self.scan("flux-a.json", [dict(self.s47("https://x.com/lewisknaggs42/status/1", "S47 Nose cone has rolled out to Mega Bay 2."),
                                       sources=[{"url": "https://x.com/lewisknaggs42/status/1", "quote": "S47 Nose cone has rolled out to Mega Bay 2."},
                                                {"url": "https://x.com/5thv3superheavy/status/2", "quote": "Ship 47's pez dispenser was moved into Mega Bay 2."}])])
        r, d = self.run_ingest()
        self.assertEqual(self.report("flux-a.json")[0]["result"], "applied", r.stdout)
        self.assertIn({"id": "S47", "stk": 1, "m": [["2026-12-12", "a", "Stacking began in Mega Bay 2"]]}, self.card(d, "In the factory")["L"])
        ids = [l["id"] for l in self.card(d, "In the factory")["L"]]
        self.assertEqual(ids, sorted(ids, key=ingest.num))
        self.assertIn("S47 added to In the factory (stacking began 2026-12-12)", r.stdout)
        self.assertEqual(ingest.check_schema(d), [])

    def test_agent_new_vehicle_one_source_is_held_then_second_source_adds_lane(self):
        self.scan("flux-b.json", [self.s47("https://x.com/lewisknaggs42/status/1", "S47 Nose cone has rolled out to Mega Bay 2.")])
        _, d = self.run_ingest()
        self.assertEqual(self.report("flux-b.json")[0]["result"], "held")
        self.assertFalse(self.has(d, "S47"))
        self.assertEqual(len(json.load(open(os.path.join(self.tmp, "state.json")))["held"]), 1)
        self.scan("flux-c.json", [self.s47("https://x.com/5thv3superheavy/status/2", "Ship 47's pez dispenser was moved into Mega Bay 2.")])
        r, d = self.run_ingest()
        self.assertEqual(self.report("flux-c.json")[0]["result"], "applied", r.stdout)
        self.assertEqual(self.lane(d, "S47"), {"id": "S47", "stk": 1, "m": [["2026-12-12", "a", "Stacking began in Mega Bay 2"]]})
        self.assertEqual(json.load(open(os.path.join(self.tmp, "state.json")))["held"], [])

    def test_agent_new_vehicle_held_then_expires(self):
        self.scan("flux-h.json", [self.s47("https://x.com/lewisknaggs42/status/1", "S47 Nose cone has rolled out to Mega Bay 2.")])
        self.run_ingest()
        r, d = self.run_ingest(TODAY="2026-12-26")
        self.assertIn("dropped", r.stdout)
        self.assertFalse(self.has(d, "S47"))
        self.assertEqual(json.load(open(os.path.join(self.tmp, "state.json")))["held"], [])

    def test_agent_new_vehicle_unverified_is_rejected(self):
        self.scan("flux-d.json", [self.s47("https://x.com/lewisknaggs42/status/1", "too short")])
        _, d = self.run_ingest()
        self.assertEqual(self.report("flux-d.json")[0]["result"], "rejected")
        self.assertFalse(self.has(d, "S47"))

    def test_agent_new_vehicle_other_events_still_ignored(self):
        two = [{"url": "https://x.com/SpaceX/status/7", "quote": "Ship 47 is on the move tonight"},
               {"url": "https://x.com/NASASpaceflight/status/8", "quote": "Ship 47 is on the move tonight"}]
        self.scan("flux-e.json", [self.ev("u", "q", vehicle="S47", sources=two),
                                  self.s47("u", "q", stage="complete", sources=two),
                                  self.s47("u", "q", vehicle=None, sources=two)])
        _, d = self.run_ingest()
        rep = self.report("flux-e.json")
        self.assertEqual([e["result"] for e in rep], ["ignored"] * 3)
        self.assertTrue(all(e["why"] == "vehicle has no lane on an unflown card" for e in rep), rep)
        self.assertFalse(self.has(d, "S47"))

    def test_agent_new_vehicle_flown_card_ignored(self):
        _, d0 = self.run_ingest()
        flown = next(l["id"] for c in d0["cards"] if not c.get("pend") for l in c["L"])
        self.scan("flux-f.json", [self.s47("https://x.com/SpaceX/status/9", "Ship stacking began today in the bay", vehicle=flown)])
        _, d = self.run_ingest()
        self.assertEqual(self.report("flux-f.json")[0]["result"], "ignored")

    def test_flown_v1_card_is_not_rewritten_and_block_1_is_not_added(self):
        p = os.path.join(self.tmp, "data.json")
        d = json.load(open(p))
        d["eras"].append({"v": "V1", "t": "V1", "sub": "Flights 1 to 6"})
        lane = {"id": "B7", "skipBuild": 1, "m": [
            ["2022-03-10", "a", "Fully stacked"],
            ["2023-04-20", "l", "Launch, Flight 1"],
            ["2023-04-20", "o", "Terminated", "x"]]}
        d["cards"].append({"t": "Flight 1", "v": "V1", "when": "Apr 20, 2023 · Starbase",
                           "st": "Both terminated", "sc": "x", "launch": "2023-04-20",
                           "note": "No stacking-start date.", "L": [lane]})
        json.dump(d, open(p, "w"))
        desk = json.load(open(os.path.join(FIX, "desk.json")))
        desk["vehicles"].append({"id": "B99", "block": 1, "identityConfidence": "confirmed", "claims": [
            {"id": "c-b99", "confidence": "confirmed", "date": "2026-12-01",
             "summary": "Stacking of Booster 99 started.",
             "effect": {"type": "stack", "at": "mb1"}}]})
        desk["vehicles"].append({"id": "B7", "block": None, "identityConfidence": "confirmed", "claims": [
            {"id": "c-b7", "confidence": "confirmed", "date": "2026-12-10",
             "summary": "Booster 7 completed a static fire at Starbase Pad 1.",
             "effect": {"type": "test", "vehicle": "B7", "test": "static-fire", "at": "pad1"}}]})
        dp = os.path.join(self.tmp, "desk-v1.json")
        json.dump(desk, open(dp, "w"))
        self.scan("flux-v1.json", [self.s47(
            "https://x.com/SpaceX/status/9", "Booster 99 stacking began today in Mega Bay 1",
            vehicle="B99", summary="Booster 99 stacking began in Mega Bay 1")])
        r, out = self.run_ingest(DESK_FILE=dp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.lane(out, "B7"), lane)
        self.assertFalse(self.has(out, "B99"))
        self.assertEqual(self.report("flux-v1.json")[0]["result"], "ignored")
        self.assertIn("Block 1", self.report("flux-v1.json")[0]["why"])
        self.assertEqual(ingest.check_schema(out), [])

    def test_agent_new_vehicle_not_block_3_or_no_factory_card(self):
        desk = json.load(open(os.path.join(FIX, "desk.json")))
        next(v for v in desk["vehicles"] if v["id"] == "S47")["block"] = 2
        p = os.path.join(self.tmp, "b2.json")
        json.dump(desk, open(p, "w"))
        self.scan("flux-g.json", [self.s47("https://x.com/SpaceX/status/9", "Ship 47 stacking began today in Mega Bay 2")])
        _, d = self.run_ingest(DESK_FILE=p)
        rep = self.report("flux-g.json")[0]
        self.assertEqual(rep["result"], "ignored")
        self.assertIn("Block 2", rep["why"])
        self.assertFalse(self.has(d, "S47"))
        # No factory card: ignored, no crash. Desk down too, so the new-vehicle path is the only one.
        p = os.path.join(self.tmp, "data.json")
        d = json.load(open(p))
        d["cards"] = [c for c in d["cards"] if c["t"] != "In the factory"]
        json.dump(d, open(p, "w"))
        self.scan("flux-i.json", [self.s47("https://x.com/SpaceX/status/9", "Ship 47 stacking began today in Mega Bay 2")])
        r, d = self.run_ingest(DESK_FILE=os.path.join(self.tmp, "missing.json"))
        rep = self.report("flux-i.json")[0]
        self.assertEqual((rep["result"], "In the factory" in rep["why"]), ("ignored", True), r.stdout + r.stderr)
        self.assertFalse(self.has(d, "S47"))

    def test_bad_agent_file_gets_a_report(self):
        open(os.path.join(self.inc, "scout-bad.json"), "w").write("{not json")
        r, _ = self.run_ingest()
        rep = json.load(open(os.path.join(self.inc, "processed", "scout-bad.report.json")))
        self.assertIn("not valid JSON", rep["error"])
        self.assertIn("::warning::", r.stdout)

    def test_stale_desk_fails_but_writes_other_changes(self):
        desk = json.load(open(os.path.join(FIX, "desk.json")))
        desk["updated"] = "2026-01-01T00:00:00+00:00"
        p = os.path.join(self.tmp, "stale.json")
        json.dump(desk, open(p, "w"))
        r, d = self.run_ingest(DESK_FILE=p, DESK_STALE_CHECK="1")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertEqual(d["asOf"], "2026-12-05", "asOf only moves when Starship Desk was read")


if __name__ == "__main__":
    unittest.main()
