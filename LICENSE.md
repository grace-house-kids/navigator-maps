# Map data licence

The map files published as release assets of this repository (the Kentucky maps, the state map packs and the US
backbone) are a database made from OpenStreetMap data. They are made available under the
**Open Data Commons Open Database License (ODbL) 1.0**: https://opendatacommons.org/licenses/odbl/1-0/

**Map data © OpenStreetMap contributors.** https://www.openstreetmap.org/copyright

Under the ODbL you may copy, share and adapt these files, as long as you credit OpenStreetMap contributors, keep this
notice with them, and offer any adapted database you share publicly under the ODbL too. Maps, routes or directions
made from them must credit OpenStreetMap contributors.

## Other sources included

- Address ranges: U.S. Census Bureau TIGER/Line ADDRFEAT files (public domain).
- Towns OpenStreetMap doesn't have: U.S. Census Bureau Gazetteer place list (public domain).
- Which state a place is in: U.S. Census Bureau cartographic boundary files (public domain).
- Kentucky speed limits: Kentucky Transportation Cabinet, State Road Speed Limits (CC0).
- Region outlines and state extracts: Geofabrik downloads of OpenStreetMap data (ODbL, as above).

## How the files are made

The scripts in this repository (`build/`, `scripts/`) turn those sources into the release files, and the GitHub
Actions workflows in `.github/workflows/` run them every month. Rebuilding from the same sources with these scripts
gives the same database.

## No warranty

The files are provided as is, without warranty of any kind. Roads, closures, turn rules, addresses, businesses and
speed limits may be missing, out of date or wrong. Don't rely on them where a mistake could cause harm; road signs
and the law always come first.
