# Starship fleet tracker

A one-page infographic of SpaceX Starship V1 (Flights 1 to 6), V2 (Block 2) and V3 (Block 3): one card per booster + ship pairing, grouped by version and newest first, each vehicle's line drawn to scale in days from first stacking through cryo tests, static fires, launch and recovery. In each flight card the ship comes first, in the header (e.g. "S43 + B23") and in the rows, where the ship's row sits above the booster's as the ship stacks on top of the booster; the "In the factory" card lists its vehicles newest-started first. Hover or tap a dot for the milestone.

Above the cards, three Cadence gauges (booster build, ship build, time between launches) show one ring per version on a shared square-root scale, V1 outside and V3 inside, each band running from that version's fastest to slowest. A crimson needle from the centre points at the current value, across every ring, and the legend under each gauge lists V3, V2, V1 from left to right.

## Files

- `index.html` – the page. No build step and no dependencies beyond Google Fonts; it loads `data.json` from the same folder.
- `data.json` – all the content: the headline, lead and caveats, and every card, vehicle and milestone. Update this file to update the page.
- `pwa-refresh.js` – pull down to refresh and a quiet refresh on resume when the page runs as a home-screen app (see below). Self-contained, so other apps can copy it.
- `favicon.svg` – the Starship silhouette used as the page icon.

## Home-screen app

Opened from the home screen (`display-mode: standalone`, or `navigator.standalone` on iOS), the page:

- refreshes quietly when it comes back to the foreground, at most once a minute since the last successful load;
- refreshes when you pull down from the very top and let go past 100 px of finger travel. A small ring follows your finger, spins while `data.json` is re-fetched and the page redrawn in place, then retracts. Let go sooner, or add a second finger, and it retracts without refreshing. There is no refresh button.

If a refresh fails (offline), the page keeps what it was showing. In a normal browser tab none of this is active, and the browser's own pull-to-refresh and scrolling are unchanged.

Every load of `data.json` bypasses caching: GitHub Pages serves files with a 10-minute `max-age`, so the page fetches with `cache: 'no-store'` and a unique query string, getting past both the browser's cache and the CDN's copy. There is no service worker. "Updated" at the top is `refreshed` from `data.json`, the time of the workflow's last check, not the time the page was loaded, so a refresh only changes it after the workflow has run.

## data.json format

- `refreshed` – UTC time of the last automatic check (`YYYY-MM-DDTHH:MMZ`), shown at the top of the page. Set by the workflow.
- `asOf` – the date the build milestones were last checked (`YYYY-MM-DD`), shown in the footer. The page uses the viewer's own date as "today".
- `headline`, `leadBold`, `lead`, `caveats` – top-of-page and footer text.
- `eras[]` – group headings: `v` (e.g. `V3`), `t` heading, `sub` subheading.
- `cards[]` – one per pairing, newest first within each version. `v` version (matches an `eras` entry), `t` title, `when`, `st` status chip text, `sc` chip style (`act`, `c`, `s`, `x`), `note`, `launch` (date or null), `net: 1` for a planned date, `pend: 1` for not yet flown, `endTxt` for how a vehicle that never flew ended (default `loss`).
- `cards[].L[]` – lanes (vehicles): `id` (e.g. `B23`, or `B14-2` for a reflight; the first letter picks the booster or ship icon), `stk: 1` if still stacking, `skipBuild: 1` when the lane has no stacking-start date (it is drawn from full stack and left out of the fastest and slowest build records), and `m[]` milestones as `[date, type, label]`, plus a 4th field on outcomes.
- Milestone types: `a` stacking, `c` cryo test, `s` static fire, `p` pad, move or other, `l` launch, `o` outcome (4th field `c` caught, `s` splashdown, `x` lost).

## Automatic updates

`.github/workflows/update-launches.yml` runs twice a day (06:17 and 18:17 UTC, each with a backup try an hour later), whenever a scanning agent commits a file to `incoming/`, and on demand from the Actions tab (Run workflow, with an optional dry run). Each run:

1. Runs the tests.
2. `scripts/update_launches.py` makes one call to the free [Launch Library 2](https://thespacedevs.com/llapi) API, sets day-precise launch dates, marks flights that have flown, opens issues for new flights, and stamps `refreshed`.
3. `scripts/ingest.py` reads [Starship Desk](https://starshipdesk.com/)'s open data (`/data.json`), an open ledger of sourced community tracking, and uses only claims it marks confirmed:
   - static fires and cryo tests, whole-vehicle moves (not ring yard shuffles), stacking complete, lifts onto the launch mount, ship-on-booster stacking and arrivals in Florida, as milestones on unflown cards
   - new Block 3 vehicles, added to "In the factory" when they begin stacking
   - confirmed launch dates and pads (these win over Launch Library 2), pairings (lanes move to their Flight card, adding it if needed) and outcomes (launch and outcome milestones; the card is marked flown)
   - then the scanning agents' files in `incoming/` (see [SCANNING_AGENT.md](SCANNING_AGENT.md)). An event is plotted only if its quotes are found word for word at their URLs and it has one official source or two independent ones. One that falls short is held in `state/ingest.json` and checked again each run for 14 days.
4. Rewrites the status chip and note of changed flight cards, `leadBold` and `lead`, and sets `asOf`.
5. Commits `data.json`, `state/` and processed agent files (moved to `incoming/processed/` with a `.report.json` each), which redeploys the page.

Safeguards:
- `data.json` is checked against its format before it is written.
- Dates are local: Starbase is Central time, Florida is Eastern. Starship Desk's UK times are converted.
- A lane never gets a Starship Desk claim older than its last milestone from before the run, so hand-written history isn't back-filled. Flown cards only receive launch and outcome milestones, so the hand-entered V1 flights are not rewritten. New lanes are added only for Block 3 vehicles.
- A claim applied once is never applied again, so a milestone you delete by hand stays deleted.
- The run fails, after committing whatever did work, if Launch Library 2 or Starship Desk can't be read or Starship Desk's data is more than 48 hours old. It warns when there have been no new milestones for 7 days.

Still by hand: the `headline` and `caveats` text, and the outcome wording on flown cards if you want more than the generated sentence.

Run the tests with `python3 -m unittest discover -s tests` (the pull-to-refresh tests need Node and are skipped without it). To see what a run would do without writing anything: `DRY_RUN=1 python3 scripts/ingest.py`.

## Run locally

The page fetches `data.json`, so open it through a local server rather than as a file:

```bash
python3 -m http.server 8000   # then open http://localhost:8000
```

## Corrections and ideas

Spot a wrong date or a missing vehicle? [Report a correction](https://github.com/BeachMonkey-AI/starship-tracker/issues/new?template=correction.yml) with a source link, or [suggest an idea](https://github.com/BeachMonkey-AI/starship-tracker/issues/new?template=idea.yml). Questions and general Starship talk go in [Discussions](https://github.com/BeachMonkey-AI/starship-tracker/discussions), so issues stay a fix list.

Labels: `data-correction` for reader reports, `idea` for suggestions, `auto` for issues the update workflow opens.

## Sources

Build data from Starship Desk (automatically since Dec 12, 2026), Next Spaceflight, NASASpaceflight, Spaceflight Now, Space.com and Wikipedia. Day counts run from the first section stacked in a Mega Bay.

## License

Code: [MIT](LICENSE). Data (`data.json`): [CC BY 4.0](LICENSE-DATA.md), reuse it with credit to Starship Tracker by Beach Monkey AI. Not affiliated with SpaceX.
