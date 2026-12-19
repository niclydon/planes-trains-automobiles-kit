# Layered sync: smaller surface glyphs, track-aligned trains, the pass-ledger panel

2026-12-19. Ported from the reference deployment's layered
page work of December 15 (its BUILD-NOTES items (z) and (ad),
plus the bake note from item (ab)), closing the sync gap left
by the December 16 consolidation: the estate layered page had
moved three times since the glyph port, and none of the three
had crossed over.

## Trains and boats at marker scale (item (z))

Side by side on the glass, the boats were bigger than the
trains, and the trains were big enough to shout over the
aircraft. The manifest now carries the reference sizes:
trains 46 -> 32 px, the ship 48 -> 24, the motorboat 38 -> 19,
and the sailboat deliberately unchanged at 40, which makes it
the largest boat glyph - a sail reads at a distance in a way a
motorboat's blob does not. The layered page now honours
size_px when it draws train and vessel glyphs (other kinds
keep the page's fixed marker size), so the manifest is the
truth about how big things are, not a comment about it.

## Trains point along their track (item (z))

The commuter-rail feed reports no bearing, so trains drew
nose-north between fixes, and a train dwelling at a platform
sat on its stale approach vector instead of aligned with the
track it stood on. The page's rail snap already computed the
nearest point on the train's own segments; it now also yields
that segment's bearing. A snapped train's glyph takes the
segment bearing, with the direction sign chosen closest to
the train's own motion (its newest reported heading, else the
displacement between its two newest fixes) so an inbound
train is never drawn flipped outbound. Beyond the snap radius
the motion-model heading stands unchanged.

## The pass-ledger panel (item (ad))

The feed's no-spotlight panel slot used to be the sky context
or nothing. It now rotates on a 40-second cadence between the
context lines and a pass-ledger picture: today's repeat
visitors (tail, type, pass count, their closest approach) and
the day's closest passes with their times, shaped from
flights/pass_analysis.day_summary over the same ledger file
the familiarity scoring reads (alerts.familiarity.ledger_file
under the data directory), in the configured home timezone.
The layered server memoizes the summary on the ledger's
(size, mtime) stamp and the local date, and the feed document
carries the summary itself as its ledger field. When only one
of the two panels exists, the slot shows that one; a missing
or empty ledger is simply no second panel, never an error.

## Not ported, on purpose

The bake change in the same estate range (item (ab)) is a
docstring in the reference tree's bake_basemap_osm.py
recording that its Forum renderer shares the frame geometry
and was re-based with the same bake. The kit's basemap module
is a different, generalized builder with no second renderer
sharing its frame, so there is nothing to port; the note is
recorded here so the gap reads as a decision, not an
oversight.
