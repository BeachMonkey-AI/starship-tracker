"""Static checks on index.html's Cadence gauges. Run: python3 -m unittest discover -s tests"""
import os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Gauges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
            cls.html = fh.read()
        m = re.search(r"const tile=\(.*?\n \};\n", cls.html, re.S)
        assert m, "tile() not found in index.html"
        cls.tile = m.group(0)

    def test_current_value_is_a_needle_not_a_filled_arc(self):
        # The pale filled arc is gone; a tapered needle with a hub is drawn from the dial centre.
        self.assertNotIn("'fl'", self.tile)
        self.assertNotIn(".gz .fl", self.html)
        self.assertIn('<g class="nd"', self.tile)
        self.assertIn('class="hb" cx="${X}" cy="${Y}"', self.tile)
        # It reaches the outer ring's outer edge, so it crosses every ring.
        self.assertRegex(self.tile, r"L=RR\[0\]\+W/2\b")

    def test_needle_does_not_block_band_hovers(self):
        self.assertRegex(self.html, r"\.gz \.nd\{pointer-events:none\}")
        # Current-value tooltip target is the open centre, inside the inner ring's hover band.
        self.assertIn('class="gm gc" cx="${X}" cy="${Y}" r="${(RI-ST/2-1)', self.tile)
        self.assertIn("${cur} ${unit}</b> · ${curTxt}", self.tile)

    def test_needle_is_drawn_over_the_rings(self):
        rings = self.tile.index("arc(r,x.lo.d,x.hi.d,'rg'")
        ticks = self.tile.index("g+=tk;")
        needle = self.tile.index('<g class="nd"')
        self.assertLess(rings, needle)
        self.assertLess(ticks, needle)

    def test_legend_lists_newest_version_first_but_rings_keep_oldest_outside(self):
        self.assertIn('<div class="gk" aria-hidden="true">${vs.slice().reverse().map(', self.tile)
        # Rings: sorted oldest first, outer radius first.
        self.assertIn("sort((a,b)=>vn(a)-vn(b))", self.tile)
        self.assertIn("RR=vs.map((x,i)=>86-ST*i)", self.tile)

    def test_accessible_summary_still_lists_each_version(self):
        self.assertIn('role="img" aria-label="${sum.replace(', self.tile)
        self.assertIn("fastest ${x.lo.d} ${unit} (${x.lo.id}), slowest ${x.hi.d} ${unit} (${x.hi.id})", self.tile)


class CardRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
            cls.html = fh.read()
        m = re.search(r"C\.forEach\(\(c,ci\)=>\{\n.*?\n\}\);\n", cls.html, re.S)
        assert m, "card loop not found in index.html"
        cls.loop = m.group(0)

    def test_ship_row_renders_above_booster_row_in_flight_cards(self):
        # Ships sort ahead of boosters in the DOM, so reading order matches the visual order.
        self.assertIn("rows.sort((a,b)=>(a[0].id[0]==='S'?0:1)-(b[0].id[0]==='S'?0:1))", self.loop)
        self.assertIn("${rows.map(([l,li])=>`<div class=\"row\">", self.loop)
        self.assertNotIn("${c.L.map((l,li)=>`<div class=\"row\">", self.loop)

    def test_factory_card_keeps_its_own_order(self):
        self.assertIn("if(c.t!=='In the factory')rows.sort(", self.loop)

    def test_rows_keep_their_lane_index_for_drawing_and_hovers(self):
        # lane() reads c.L[data-l], so a reordered row must still carry its original index.
        self.assertIn("const rows=c.L.map((l,li)=>[l,li]);", self.loop)
        self.assertIn('data-c="${ci}" data-l="${li}"', self.loop)
        self.assertIn("l=c.L[+el.dataset.l]", self.html)

    def test_pair_label_lists_ship_first(self):
        # The header label follows the sorted rows, so flight cards read "S43 + B23"; the factory card's
        # rows aren't re-sorted, so its label keeps its own order.
        self.assertIn("<span class=\"pair\">${rows.map(([l])=>l.id).join(rows.length>2?', ':' + ')}</span>", self.loop)
        self.assertNotIn("${c.L.map(l=>l.id).join(", self.loop)
        self.assertLess(self.loop.index("rows.sort("), self.loop.index("<span class=\"pair\">"))


if __name__ == "__main__":
    unittest.main()
