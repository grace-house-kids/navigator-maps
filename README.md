# navigator-maps

Monthly offline map data (Kentucky plus about 60 miles into each neighbouring state) for **Navigator**, a turn-by-turn GPS app on a Nokia 2780 (KaiOS 3.1).

A GitHub Actions job (`.github/workflows/build-maps.yml`) runs on the 4th of each month (or by hand)
and publishes a release with everything the phone needs: road graph and shapes, drawing tiles, street
and house-number search, speed limits, lane layouts, businesses, and the voice index. Navigator checks
for a newer release when it's on Wi-Fi and downloads it straight to the SD card.

| Step | Script |
|---|---|
| Download sources | `scripts/fetch_sources.py` |
| Region outline (Kentucky + ~100 km of its 7 neighbours) | `build/region.py`, `region/` |
| Roads, routing graph, tiles, towns | `build/build_data.py`, `build/build_graph_pages.py` (graph in blocks the phone loads on demand). Only roads a car may use: `car_allowed` / `barrier_blocks`, tested by `build/test_rules.py` |
| Streets + house numbers (OSM + Census ranges) | `build/build_addresses.py`, `build/tiger.py` |
| Speed limits (KYTC + OSM) | `build/build_speeds.py` |
| Lanes (OSM `turn:lanes`) | `build/build_lanes.py` |
| Businesses and places | `build/build_pois.py` |
| Voice index (links names to recordings already on the phone) | `build/voice/remap_voice.py` |
| Manifest (sizes + sha256) | `scripts/make_manifest.py` |

The voice recordings themselves are made on a Mac (`build/voice/build_voice.py`, `speak.swift`) and are
not in this repository; `voice/voice-clips.json.gz` lists their text and offsets so the index can be
rebuilt for new map data.

## Keeping it running

Nobody has to do anything for the maps to stay current. GitHub pauses scheduled workflows in public repositories
after 60 days without activity, so `.github/workflows/keepalive.yml` runs on the 15th of each month: it commits the
date to `.github/last-active.txt` (activity) and switches the three build workflows back on if GitHub paused them.
Before pushing from a local copy, `git pull` first (that monthly commit lands on `main`).

## Data sources and licences

The scripts in this repository are MIT-licensed ([LICENSE-CODE](LICENSE-CODE)). The released map files are a database made from OpenStreetMap data, available under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); see [LICENSE.md](LICENSE.md), which every release includes.

- Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, ODbL.
- Address ranges: [US Census TIGER/Line](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html) (public domain).
- Towns and state boundaries: US Census Bureau Gazetteer and cartographic boundary files (public domain).
- Speed limits: [Kentucky Transportation Cabinet](https://transportation.ky.gov/Planning/Pages/HIS-Extracts.aspx) State Road Speed Limits (CC0).
