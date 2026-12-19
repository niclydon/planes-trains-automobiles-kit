# Changes

Chronological record of what landed and why. The long-form
narratives live in `docs/narrative/`; this file is the index
that points at them.

## 2026-12-19: layered sync - glyph sizes, track-aligned trains, pass-ledger panel

Full story:
`docs/narrative/2026-12-19-layered-sync-port.md`.

- Glyph manifest: trains 46 -> 32 px, ship 48 -> 24,
  motorboat 38 -> 19, sailboat unchanged at 40; the layered
  page honours size_px for train and vessel glyphs.
- Trains orient along their track: the rail snap yields its
  segment's bearing and a snapped train's glyph takes it,
  sign chosen by the train's own motion; the feed-reported
  heading stands beyond the snap radius.
- The layered panel's fallback slot rotates (40 s) between
  the sky context and a new pass-ledger panel (today's
  repeat visitors and closest passes, from
  flights/pass_analysis.day_summary in the home timezone);
  the feed document carries the summary as its ledger field.
- Not ported, on purpose: the estate's Forum re-bake note
  (its basemap builder is estate-shaped; the kit's is a
  different generalized module). Suite 281.

## 2026-12-16: right-rail stacking fix

- The layered page's right rail is one flow column now:
  Next Train, First Train, and the scanner-alert stack stack
  in that order instead of First Train and the scanner stack
  both claiming the same absolute slot, and the label
  collision rect covers the whole rail. The privacy scan no
  longer false-hits the .git pointer file in a linked
  worktree. Suite 277.

## 2026-12-16: the scanner family

Full story: `docs/narrative/2026-12-16-scanner-family.md`.
Contract: `docs/scanner-api.md`.

- New module family `src/scanner/`: the SQLite segment/event
  store, watch-directory ingest of own-receiver per-call
  recordings (transcription is a deployment-supplied
  callable), deterministic triage with the two-tier local
  watch, the ATC phraseology layer, the living jargon
  glossary (accrual sweep, revisit rule, config-supplied seed
  terms), the alert producer, alert-frame capture, and an MCP
  server (`services.scanner_mcp`) exposing scanner_status,
  scanner_feeds, scanner_talkgroups, scanner_recent,
  scanner_events, scanner_search, scanner_context.
- Own-receiver only, stated in the docs and enforced in the
  config adapter: no Broadcastify Calls or OpenMHz client
  exists in the kit, and a feed config naming a hosted kind
  fails at load. Calls content is licensed for the
  subscriber's own use and never shareable.
- The layered page's scanner-alert overlay is ported now
  that its producer exists: `/scanner-alerts.json` serves the
  producer file (invalid output serves a valid empty state),
  the feed carries live high-severity cards as
  `scanner_alerts`, and the page renders them under the train
  cards. Local-watch geography is config
  (`scanner.triage.local_watch`); ASR stem variants ship
  empty. Suite 258.
## 2026-12-16: TFRs, familiarity scoring, the First Train card

Full story:
`docs/narrative/2026-12-16-sky-ports-tfr-familiarity-first-train.md`.

- Context block gains TFRs (`flights/context.py`): the FAA's
  active TFR list, resolved to the sector by place name
  against your configured home state and sector places
  (`context.tfr`), cached and stale-labelled like the other
  sources; the panel's context lines render up to two. The
  locality is opt-in - no `tfr` config, no TFR entry.
- Pass ledger + familiarity (`flights/pass_ledger.py`,
  `flights/pass_analysis.py`): the append-only JSONL pass
  contract, today's repeat visitors / closest passes on your
  home timezone's day, and alert-path familiarity scoring
  (7-day verdict; protected / high / normal / low priority;
  military, own-receiver-only, and low helicopters never
  deprioritized). The poller attaches verdict + priority to
  state alerts when `alerts.familiarity` is enabled.
- First Train card (`display/first_train.py`): a
  self-contained state machine - the day's first train after
  a 90-minute zero stretch fires one card for 30 minutes,
  naming the train nearest home. The layered server owns the
  state file and carries the card as the feed's
  `first_train` field; the page draws it under the
  next-train card. Suite 253.

## 2026-12-16: route source naming

Full story:
`docs/narrative/2026-12-16-route-source-naming-port.md`.

- Every route the chain returns now carries `source` - the
  step that produced it (`fr24`, `adsbdb`, or `opensky`;
  None when unknown) - and the stamp survives the chain
  caches instead of degrading to a generic cache hit.
- Poller state files gain `route_sources_used` (per-source
  counts for the aircraft in that state) and a `route_source`
  summary built from those counts, replacing any fixed
  chain label. Suite 234.

## 2026-12-15: the layered display, the glyph library, line-coloured trains

Full story:
`docs/narrative/2026-12-15-layered-display-glyph-port.md`.

- Glyph library ported (`src/render/glyphs/`): 16 generated
  top-down glyphs in day/night variants, the manifest, raw
  sheets, and the `build_glyph.py` pipeline that cuts new
  ones (two-threshold key, centroid registration, measured
  heading corrections).
- `render/build_line_glyphs.py`: train glyphs tinted in any
  agency's line colours from a JSON colour map; config
  `transit.line_styles` resolves each train to its tinted
  glyph + colour on the layered page (worked example: the
  shipped agency set, plus the example config's 1 Line).
- The layered page (`display/layered_server.py`,
  `layered_feed.py`, `layered.html`): a living page for
  browser surfaces - basemap once, glyphs interpolated
  between real fixes (3 s render delay, capped coast),
  trains interpolated along their own line and snapped to
  their own track, spotlight/context panel, next-train card,
  ticker, legend, radar sweep with a slim phosphor trail,
  faint line-coloured tracks, and a static layer that redraws
  itself every five seconds (self-heal against composited
  canvases losing a once-drawn layer). Served on
  `services.layered` (default 127.0.0.1:8079).
- Night ground decision: the graded OpenStreetMap bake, one
  geography in two treatments. A dark-native second tile
  source was tried in the reference deployment and retired
  the same day; `tests/test_basemap_alignment.py` pins the
  bake to its projection end to end instead.
- Not ported: the estate's scanner-alert overlay (no kit
  producer); vessels ride the feed as an empty list with the
  page layer ready. Suite 231; smoke covers the layered
  server's routes.

## 2026-12-15: airport place names

Route display gains breadth. Full story:
`docs/narrative/2026-12-15-airport-place-names-port.md`.

- New `src/flights/airport_index.py` +
  `src/flights/airport_index.json`: a generated index of
  28,282 airport codes from the OurAirports dataset (public
  domain), built by `scripts/build_airport_index.py`.
  Display is the municipality, with a trimmed-airport-name
  fallback; unknown codes still render bare, never guessed.
- `opensky.airport_ref` falls back to the index when the
  built-in major-airport table misses; the table still wins
  where it has an entry, and its coordinates remain the only
  ones feeding the resolver's sanity gate.
- The display-override mechanism (`OVERRIDES`) ships empty:
  curation is a local decision, documented in the module.
- `scripts/privacy_scan.sh` gains a documented third
  exception: the generated data file is excluded by name
  (public-domain world geography trips two identifier
  patterns on its own; see the narrative).

## 2026-12-15: the info panel, hi-res, and themes port

The big screen's reading layer, ported and generalized under
the same standing rule as the ports below. Full story:
`docs/narrative/2026-12-15-info-panel-hires-themes-port.md`.

- New `src/flights/blurbs.py`: per-cool-aircraft dossiers and
  deterministic, facts-only blurbs for the info panel, with the
  individual-owner privacy rule, an optional validator-gated
  LLM polish layer (off by default, no endpoint shipped), the
  spotlight rotation, and the context-block panel lines.
- New `src/flights/operator_stories.py` +
  `operator_stories.example.json`: tier-2 operator pre-research
  as a governed data file - verified, provenanced, fresh, or
  not served. The shipped file is example data.
- New `src/render/panel.py`: the spotlight/context info panel,
  drawn at the surface's native size on surfaces carrying the
  `info-panel` layer, 1100x550 and up.
- New `src/render/themes.py`: day/night palettes, the sun +
  fresh-weather theme decision with a diagnosable why string,
  and Pillow-only basemap grading. Wired by the player under
  `display.theme` (`night` default, `day`, `auto`).
- Hi-res: chip icon tiles now scale with the frame (44 px at
  the 600-line reference, 79 px at 1080 lines, never upscaled
  past the 140 px source art). The audit found the rest of the
  hi-res discipline - native-size frames, scaled type, exact-
  size basemaps - already in the renderer's architecture.
- Config: `display.theme`, `display.polish`, and
  `enrichment.stories_file` documented in config.example.yaml.
- Tests: 158 -> 202, including the privacy rule, the polish
  validator's gates, the stale-weather theme guard, and a
  themed 1920x1080 panel frame.

## 2026-12-14: the kiosk display port

The whole-machine display mode, ported and generalized under
the same standing rule as the enrichment port below. Full
story: `docs/narrative/2026-12-14-kiosk-display-port.md`.

- New module `modules/kiosk-display/`: a read-only map server
  (two routes: the viewer page and the latest frame; 503
  before the first frame; everything else 404), a systemd
  user unit for the server, a kiosk Chromium launcher, and a
  cage session unit that makes the display machine's whole
  graphical session one browser showing the map and nothing
  else.
- `examples/surfaces/` gains the `big-screen` profile it was
  planned with: 1920x1080, role `shared`, `alerts: none`, its
  own framing, file sink, with a rendered frame and basemap.
  The surfaces example is now four profiles.
- Guide ch. 7 gains the kiosk class; `docs/display-targets.md`
  gains the kiosk delivery form (pull, not push).

## 2026-12-14: the enrichment port (9b8542e..d7cdae1)

The reference system's enrichment layer, ported and
generalized under the project's standing rule (estate-proven
first, public port second, privacy scan before every push).
Full story:
`docs/narrative/2026-12-14-first-release-and-enrichment-port.md`.

- Route chain rebuilt as its own module: FR24 (real client,
  the user's own token via environment variable), then the
  free adsbdb schedule step, then credit-guarded OpenSky.
  adsbdb routes are stamped with their source; a schedule
  table can return a leg the aircraft is not flying, and the
  stamp is how the display stays honest about that.
- Operator enrichment: curated operators file, hex-block
  labels, an index built from the FAA's public releasable
  registry (`scripts/build_faa_index.py` in the tree),
  placeholder rows suppressed, roles never guessed. Chip
  line 2 is now a fallback chain: route, else operator and
  role, else ROUTE UNKNOWN.
- Sky context block in the state file: METAR weather, a
  runway-in-use line derived from the METAR wind and labelled
  DERIVED, FAA NAS status, NWS alerts. Each source caches and
  fails independently.
- Type icons: a shipped silhouette set (eleven categories)
  mapped from ICAO designators, drawn in the chip icon slot.
- Big-screen cards: option, render, and proof cards pushed to
  a shared big display against a documented card contract.
- Guide, example configs, and feed-terms docs updated for
  all of the above. 104 files, 154 tests.

## 2026-12-13: framework framing, surfaces, modules (53145e2)

The three-layer shape (data in, data available, visuals out)
named a framework in the README and guide ch. 0 and 8.
`examples/surfaces/` runs three surface profiles (7-inch
panel, Pi companion, LED matrix) from one config in one
player run. `modules/` opens with pi-viewer and
esp32-led-matrix receiver firmware and the module contract;
the 15-inch panel module is listed as planned.

## 2026-12-13: agent entry points (50f83dd)

`MUSE.md` and `AGENTS.md` at the root for assistants
arriving in a fresh clone; guide ch. 0 rewritten explain-first
with the mandatory sketch-their-version step; README gains
the assistant-addressed note and the six-step walkthrough
preview.

## 2026-12-13: first public release (0c597d5)

The kit itself: flights and transit pollers, the state file
contract, the flights (8077) and transit (8078) MCP services,
surface-profile rendering with a basemap pipeline, the player
and its sinks, the fictional Seattle worked example run live
end to end, the agent guide, and the privacy scan that gates
every publish. 62 files, 88 tests. Design record in
`docs/narrative/2026-12-14-first-release-and-enrichment-port.md`.
