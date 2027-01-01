"""Pull-to-refresh and resume refresh (pwa-refresh.js) and how index.html loads data.json.

The behaviour tests run tests/pwa_refresh_harness.js under Node against a fake window and document;
they are skipped when Node isn't installed. Run: python3 -m unittest discover -s tests"""
import json, os, re, shutil, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node not installed")
class PullToRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run([NODE, os.path.join(ROOT, "tests", "pwa_refresh_harness.js")],
                             capture_output=True, text=True, timeout=60, check=True)
        cls.r = json.loads(out.stdout)

    def s(self, name):
        res = self.r[name]
        self.assertNotIn("error", res, res.get("error"))
        return res

    # --- Scope: installed app only ---
    def test_browser_tab_gets_nothing(self):
        r = self.s("browser_tab")
        self.assertTrue(r["ctl"], "install() returns null in a browser tab")
        self.assertEqual(r["listeners"], 0)
        self.assertEqual((r["head"], r["body"]), (0, 0), "no style, no indicator")

    def test_standalone_display_mode_and_ios_standalone_both_install(self):
        for name in ("display_mode_standalone", "ios_standalone"):
            r = self.s(name)
            self.assertTrue(r["ctl"], name)
            self.assertEqual(r["indicator"]["state"], "idle", name)

    def test_listeners_are_passive_except_touchmove(self):
        r = self.s("display_mode_standalone")
        got = {(l["target"], l["type"]): l.get("passive") for l in r["listeners"]}
        self.assertEqual(got[("document", "touchstart")], True)
        self.assertEqual(got[("document", "touchend")], True)
        self.assertEqual(got[("document", "touchcancel")], True)
        self.assertEqual(got[("document", "touchmove")], False)
        self.assertIn(("document", "visibilitychange"), got)
        self.assertIn(("window", "pageshow"), got)
        self.assertTrue(r["same"], "a second install() returns the same controller")
        self.assertEqual(r["after_destroy"], {"listeners": 0, "body": 0, "head": 0})

    def test_indicator_css_respects_safe_area_and_reduced_motion(self):
        css = self.s("display_mode_standalone")["css"]
        self.assertIn("env(safe-area-inset-top, 0px)", css)
        rm = re.search(r"@media \(prefers-reduced-motion: reduce\)\{(.*)\}$", css)
        self.assertTrue(rm)
        self.assertIn("animation:none", rm.group(1))
        self.assertIn("transition:none", rm.group(1))

    # --- Resume refresh ---
    def test_resume_refresh_is_throttled_to_once_a_minute(self):
        r = self.s("resume_throttle")
        self.assertEqual(r["at30s"], 0, "30 s after the initial load: too soon")
        self.assertEqual(r["hidden_at59s"], 0, "hiding never refreshes")
        self.assertEqual(r["pageshow_not_persisted_at61s"], 0, "only a pageshow from the back/forward cache counts")
        self.assertEqual(r["visible_at61s"], 1)
        self.assertEqual(r["visible_1s_after_refresh"], 1, "throttle restarts from the last refresh")
        self.assertEqual(r["pageshow_persisted_60s_later"], 2)

    def test_resume_retries_when_the_last_load_failed(self):
        self.assertEqual(self.s("resume_after_failed_initial_load")["calls"], 1)
        self.assertEqual(self.s("failed_resume_retries")["calls"], 2)

    def test_concurrent_refreshes_share_one_fetch(self):
        r = self.s("dedupe")
        self.assertEqual(r["calls_while_pending"], 1, "resume, pageshow, two refresh() calls and a pull: one fetch")
        self.assertTrue(r["same_promise"])
        self.assertEqual(r["results"], [True, True])
        self.assertEqual(r["calls_after"], 2, "a new refresh after the first settles fetches again")

    # --- Pull gesture ---
    def test_pull_follows_finger_with_resistance_and_refreshes_past_threshold(self):
        r = self.s("pull_past_threshold")
        self.assertFalse(r["start_prevented"])
        self.assertTrue(all(r["prevented"]), "a downward pull at the top stops the rubber band")
        self.assertEqual([t["state"] for t in r["trace"]], ["pulling", "pulling", "pulling", "armed", "armed"])
        ys = [int(t["y"][:-2]) for t in r["trace"]]
        self.assertEqual(ys[:4], [2, 30, 59, 60], "0.6 px of indicator per px of finger up to the 100 px threshold")
        self.assertEqual(ys[4], 70, "then 0.25 px per px")
        self.assertEqual(r["on_release"], {"state": "refreshing", "y": "60px", "result": None})
        self.assertEqual(r["calls"], 1)
        self.assertEqual(r["after_refresh"], {"state": "idle", "y": "0px", "result": "ok"})

    def test_release_before_threshold_retracts_without_refreshing(self):
        r = self.s("pull_below_threshold")
        self.assertEqual(r["mid"]["state"], "pulling")
        self.assertEqual(r["calls"], 0)
        self.assertEqual(r["after"]["state"], "idle")
        r = self.s("pull_back_up_before_release")
        self.assertEqual((r["calls"], r["after"]["state"]), (0, "idle"))

    def test_touchcancel_and_hiding_retract(self):
        for name in ("touchcancel_while_armed", "hidden_mid_pull"):
            r = self.s(name)
            self.assertEqual(r["after"], {"state": "idle", "y": "0px", "result": None}, name)
            self.assertEqual(r["calls"], 0, name)

    def test_normal_scrolling_and_gestures_are_left_alone(self):
        for name in ("scrolled_down", "upward_swipe", "horizontal_swipe", "zoomed_in"):
            r = self.s(name)
            self.assertFalse(any(r["prevented"]), name)
            self.assertEqual(r["calls"], 0, name)
        r = self.s("multi_touch")
        self.assertFalse(r["pinch_prevented"])
        self.assertEqual(r["armed"]["state"], "armed")
        self.assertEqual(r["after_second_finger"]["state"], "idle")
        self.assertFalse(r["second_prevented"])
        self.assertEqual(r["calls"], 0)

    def test_inner_scroller_and_form_fields(self):
        r = self.s("inner_scroller")
        self.assertFalse(r["scrolled_prevented"], "an inner scroller that isn't at its top scrolls normally")
        self.assertTrue(r["at_top_prevented"])
        self.assertFalse(r["field_prevented"])
        self.assertEqual(r["calls"], 1)

    def test_failed_refresh_resets_indicator(self):
        r = self.s("refresh_fails")
        self.assertEqual(r["spinning"]["state"], "refreshing")
        self.assertEqual(r["after"], {"state": "idle", "y": "0px", "result": "failed"})
        self.assertEqual(r["calls_after_fail_then_ok"], 2)
        self.assertEqual(r["throttled_after_ok"], 2)

    def test_without_a_refresh_function_a_pull_reloads(self):
        r = self.s("reload_fallback")
        self.assertEqual(r["reloads"], 1)
        self.assertEqual(r["indicator"]["state"], "refreshing", "spinner stays up until the page unloads")


class PageWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(os.path.join(ROOT, "pwa-refresh.js"), encoding="utf-8") as fh:
            cls.js = fh.read()

    def test_module_loads_before_the_page_script_and_installs_with_the_data_loader(self):
        self.assertLess(self.html.index('<script src="pwa-refresh.js"></script>'), self.html.index("function init(D)"))
        self.assertIn("PwaRefresh.install({refresh:load,initial:first})", self.html)

    def test_standalone_checks(self):
        self.assertIn("matchMedia('(display-mode: standalone)')", self.js)
        self.assertIn("navigator.standalone === true", self.js)
        self.assertNotIn("overscroll", self.html, "browser-tab overscroll is untouched; only the module sets it")

    def test_data_json_bypasses_browser_and_cdn_caches(self):
        m = re.search(r"const load=\(\)=>fetch\('data\.json\?t='\+Date\.now\(\),\{cache:'no-store'\}\)", self.html)
        self.assertTrue(m)
        self.assertEqual(self.html.count("fetch("), 1)

    def test_failed_refresh_keeps_the_page(self):
        # The error text replaces the cards only when nothing has loaded yet.
        self.assertIn("if(!loaded)document.getElementById('cards').textContent='Could not load data.json", self.html)
        self.assertIn(".then(D=>{init(D);loaded=true})", self.html)

    def test_init_can_run_again(self):
        init = self.html[self.html.index("function init(D){"):self.html.index("// Support popover")]
        self.assertIn("if(init.ac)init.ac.abort();if(init.ro)init.ro.disconnect();", init)
        adds = re.findall(r"\.addEventListener\([^\n]*", init)
        self.assertTrue(adds)
        for a in adds:
            self.assertRegex(a, r"signal\}\);$", a)
        self.assertIn("(init.ro=new ResizeObserver(draw)).observe(box)", init)
        # The "Latest" list is rebuilt, not appended to.
        self.assertLess(init.index("ul.replaceChildren()"), init.index("ul.append(li)"))

    @unittest.skipUnless(NODE, "node not installed")
    def test_page_scripts_parse(self):
        js = ("const h=require('fs').readFileSync(process.argv[1],'utf8');let n=0;"
              "for(const m of h.matchAll(/<script>([\\s\\S]*?)<\\/script>/g)){new Function(m[1]);n++}"
              "if(!n)throw new Error('no inline script');")
        subprocess.run([NODE, "-e", js, os.path.join(ROOT, "index.html")], check=True, timeout=60)
        subprocess.run([NODE, "--check", os.path.join(ROOT, "pwa-refresh.js")], check=True, timeout=60)

    def test_indicator_is_themed(self):
        self.assertIn(".pwa-ptr{--ptr-bg:", self.html)
        self.assertIn("--ptr-accent:var(--fir)", self.html)


if __name__ == "__main__":
    unittest.main()
