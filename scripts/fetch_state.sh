#!/bin/sh
# One state for build_backbone.sh: download from Geofabrik, keep only major roads, junctions and towns.
set -e
s=$1
[ -s "$SRC/$s-major.osm.pbf" ] && exit 0
for try in 1 2 3 4 5; do
  curl -4 -sSfL --retry 3 -A "navigator-maps-build" -o "$SRC/$s.osm.pbf" "https://download.geofabrik.de/north-america/us/$s-latest.osm.pbf" && break
  sleep $((try * 30))
done
osmium tags-filter -O -o "$SRC/$s-major.osm.pbf" "$SRC/$s.osm.pbf" \
  w/highway=motorway,motorway_link,trunk,trunk_link,primary,primary_link n/place=city,town
rm -f "$SRC/$s.osm.pbf"
echo "$s: $(du -h "$SRC/$s-major.osm.pbf" | cut -f1) ($(date -u +%H:%M))"
