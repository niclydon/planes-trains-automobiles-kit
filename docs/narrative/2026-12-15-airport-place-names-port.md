# Airport place names: the breadth layer

The kit has always known what to do with an airport code it
recognised: `flights/airports.py` holds a small built-in table
of major airports with names, cities, and the coordinates the
route resolver's sanity gate needs. What it could not do was
say anything about the long tail. A real sky is mostly smaller
fields the table never carried, and every one of them rendered
as a bare code with no city, so the panel's "(city to city)"
line silently vanished on exactly the routes a human is most
likely to ask about. The reference system fixed this with
breadth, and this port brings the breadth over, generalised
the way the earlier ports were.

## What landed

- New `src/flights/airport_index.py` plus the generated
  `src/flights/airport_index.json`: an index of 28,282 codes
  distilled from the OurAirports dataset (public domain;
  86,530 source rows) by the new
  `scripts/build_airport_index.py`. ICAO keys are written
  before IATA keys so a three-letter IATA code never shadows
  another airport's ICAO record. The builder refuses a
  truncated download (a 50,000-row floor and spot checks) and
  writes atomically, so a bad fetch can never replace a good
  index. Rebuild it whenever the dataset refreshes; the kit's
  runtime lookup is local-file only.
- The display rule is the dataset's municipality: Boston,
  Charlotte, Seattle. With no municipality on record, the
  airport name serves, with generic suffix words trimmed and
  only when something meaningful remains. An unknown code
  returns None and renders as the raw code. That rule is the
  kit's honesty doctrine applied to geography: no name is ever
  invented for an airport the data does not know.
- `opensky.airport_ref`, the one seam every route consumer
  reads, now falls back to the index when the built-in table
  misses. The table still wins where it has an entry, because
  its names are curated and its coordinates feed the resolver
  gate; the index carries no coordinates and never feeds the
  gate. It answers display questions only.

## What was deliberately not ported

The reference deployment carries one curated override in its
copy of this code: a code whose dataset municipality is a
parish, overridden to the name everyone uses. That curation is
a fact about one home's sky, so the kit ships the *mechanism*
(`OVERRIDES` in `airport_index.py`) empty, with the example
shape documented and TXKF left answering "Hamilton" under the
general rule. A deployment whose sky keeps showing a
technically-true-but-wrong place adds its own override locally
and notes why in its build log. The estate's refresh cron and
its home-specific spot checks likewise stayed home; the
builder's spot checks here are KSEA, KBOS, and KJFK.

## One scan exception, taken in the open

The kit's privacy scan greps the tree for identifier patterns,
and a dataset of the world's airports trips two of them on
public geography alone: a handful of OurAirports rows carry
place names that are string-identical to forbidden tokens (a
city shared by airports in Illinois and California, a lake in
Saskatchewan, a creek in Death Valley) without being this
project's identifiers in any case; the specific rows are named
in the scan script's own header, where the exception is
recorded. Nothing else in the file matches any pattern (no
names or handles, no addresses, no networks, no credentials).
The scan's own doctrine says an override means editing its
list in the open, never ignoring output, so
`scripts/privacy_scan.sh` now excludes the generated data file
by name, with the reason written into the script's header as
its third deliberate exception. Review for that file happens
at the builder and the source data. Every hand-written file,
including the builder and this narrative, is scanned in full,
and the scan passes clean on the merged checkout.

## Proof

Thirteen new tests in `tests/test_airport_index.py`, pinned to
values read off the generated data rather than assumed:
municipality resolution, IATA-to-ICAO record sharing, the
IATA-only case, the trimmed-name fallback, the override
mechanism winning when set locally (and the shipped map being
empty), unknown codes returning None, `airport_ref` resolving
a non-table airport with a city for the first time, and the
builder refusing a truncated CSV. The full kit suite and the
privacy scan pass on the merged result.
