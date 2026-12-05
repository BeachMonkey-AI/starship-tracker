# Starship V3 fleet tracker

A one-page infographic of every SpaceX Starship V3 (Block 3) Super Heavy booster and Ship: one card per booster + ship pairing, newest first, each vehicle's line drawn to scale in days from first stacking through cryo tests, static fires, launch and recovery. Hover or tap a dot for the milestone.

## Files

- `index.html` – the page. No build step and no dependencies beyond Google Fonts; it loads `data.json` from the same folder.
- `data.json` – all the content: the headline, lead and caveats, and every card, vehicle and milestone. Update this file to update the page.

## data.json format

- `asOf` – the date the data was checked (`YYYY-MM-DD`). The page uses it as "today".
- `headline`, `leadBold`, `lead`, `caveats` – top-of-page and footer text.
- `cards[]` – one per pairing, newest first. `t` title, `when`, `st` status chip text, `sc` chip style (`act`, `c`, `s`, `x`), `note`, `launch` (date or null), `net: 1` for a planned date, `pend: 1` for not yet flown.
- `cards[].L[]` – lanes (vehicles): `id` (e.g. `B23`), `stk: 1` if still stacking, and `m[]` milestones as `[date, type, label]`, plus a 4th field on outcomes.
- Milestone types: `a` stacking, `c` cryo test, `s` static fire, `p` pad, move or other, `l` launch, `o` outcome (4th field `c` caught, `s` splashdown, `x` lost).

## Run locally

The page fetches `data.json`, so open it through a local server rather than as a file:

```bash
python3 -m http.server 8000   # then open http://localhost:8000
```

## Sources

Data as of Dec 5, 2026, from Starship Desk, Next Spaceflight, NASASpaceflight, Spaceflight Now, Space.com and Wikipedia. Day counts run from the first section stacked in a Mega Bay.
