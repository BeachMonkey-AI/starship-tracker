# Starship fleet tracker

A one-page infographic of every SpaceX Starship V2 (Block 2) and V3 (Block 3) Super Heavy booster and Ship: one card per booster + ship pairing, grouped by version and newest first, each vehicle's line drawn to scale in days from first stacking through cryo tests, static fires, launch and recovery. Hover or tap a dot for the milestone.

## Files

- `index.html` – the page. No build step and no dependencies beyond Google Fonts; it loads `data.json` from the same folder.
- `data.json` – all the content: the headline, lead and caveats, and every card, vehicle and milestone. Update this file to update the page.
- `favicon.svg` – the Starship silhouette used as the page icon.

## data.json format

- `refreshed` – UTC time of the last automatic check (`YYYY-MM-DDTHH:MMZ`), shown at the top of the page. Set by the workflow.
- `asOf` – the date the build milestones were last checked (`YYYY-MM-DD`), shown in the footer. The page uses the viewer's own date as "today".
- `headline`, `leadBold`, `lead`, `caveats` – top-of-page and footer text.
- `eras[]` – group headings: `v` (e.g. `V3`), `t` heading, `sub` subheading.
- `cards[]` – one per pairing, newest first within each version. `v` version (matches an `eras` entry), `t` title, `when`, `st` status chip text, `sc` chip style (`act`, `c`, `s`, `x`), `note`, `launch` (date or null), `net: 1` for a planned date, `pend: 1` for not yet flown, `endTxt` for how a vehicle that never flew ended (default `loss`).
- `cards[].L[]` – lanes (vehicles): `id` (e.g. `B23`, or `B14-2` for a reflight; the first letter picks the booster or ship icon), `stk: 1` if still stacking, and `m[]` milestones as `[date, type, label]`, plus a 4th field on outcomes.
- Milestone types: `a` stacking, `c` cryo test, `s` static fire, `p` pad, move or other, `l` launch, `o` outcome (4th field `c` caught, `s` splashdown, `x` lost).

## Automatic updates

`.github/workflows/update-launches.yml` runs `scripts/update_launches.py` every day at 13:47 UTC (5:47 AM Pacific, 6:47 AM in summer) with a backup try at 15:47 UTC, and on demand from the Actions tab (Run workflow). It makes one call to the free [Launch Library 2](https://thespacedevs.com/llapi) API (no key), stamps `refreshed` with the time of the check, and commits `data.json`, which redeploys the page. The page shows that stamp at the top as "As of".

What it does on its own:
- Sets the date of a pending numbered flight once Launch Library 2 gives one to the day (`launch`, `net`, `when`), and rewrites `leadBold` for the next flight.
- When a pending flight has flown, adds an `l` launch milestone to each vehicle, marks the card flown (`st` "Flown, outcome to add") and opens an issue to add the outcomes.
- Opens an issue when Launch Library 2 lists a numbered flight that has no card yet.
- Reads the [NASASpaceflight](https://www.nasaspaceflight.com/) RSS feed (`scripts/nsf_feed.py`) and opens an issue, titled `NSF: <article title>`, for each Starship article since `asOf` (at most 21 days back) that names a pending vehicle or flight, with the sentences that name them. It doesn't edit `data.json`: the issue is a lead for adding build milestones by hand. If the feed is down, the run just skips it.

It never replaces a sourced date with a vaguer one, and never touches build milestones. The issues it opens carry the `auto` label.

`.github/workflows/validate-nsf-feed.yml` checks the feed from GitHub's runners (reachable, valid RSS, fresh) and lists the leads it would open, without opening them. It runs on demand and when the feed code changes.

Still done by hand or by an agent: build milestones (stacking, cryo tests, static fires, rollouts), flight outcomes, new cards and pairings, and the `headline`, `lead` and `caveats` text. Bump `asOf` when you update build milestones. The issues the workflow opens are the to-do list.

## Run locally

The page fetches `data.json`, so open it through a local server rather than as a file:

```bash
python3 -m http.server 8000   # then open http://localhost:8000
```

## Corrections and ideas

Spot a wrong date or a missing vehicle? [Report a correction](https://github.com/BeachMonkey-AI/starship-tracker/issues/new?template=correction.yml) with a source link, or [suggest an idea](https://github.com/BeachMonkey-AI/starship-tracker/issues/new?template=idea.yml). Questions and general Starship talk go in [Discussions](https://github.com/BeachMonkey-AI/starship-tracker/discussions), so issues stay a fix list.

Labels: `data-correction` for reader reports, `idea` for suggestions, `auto` for issues the daily workflow opens.

## Sources

Build data as of Dec 5, 2026, from Starship Desk, Next Spaceflight, NASASpaceflight, Spaceflight Now, Space.com and Wikipedia. Day counts run from the first section stacked in a Mega Bay.

## License

Code: [MIT](LICENSE). Data (`data.json`): [CC BY 4.0](LICENSE-DATA.md), reuse it with credit to Starship Tracker by Beach Monkey AI. Not affiliated with SpaceX.
