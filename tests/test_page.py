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


if __name__ == "__main__":
    unittest.main()
