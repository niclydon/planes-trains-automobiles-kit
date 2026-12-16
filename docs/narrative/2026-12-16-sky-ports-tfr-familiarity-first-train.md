# Sky ports: TFRs, familiarity scoring, and the First Train card

2026-12-16. Three features the reference deployment grew after
the layered-display port, ported the same week they landed
there.

## TFRs in the context block

The sky context block (weather, derived runway flow, NAS
status, weather alerts) gains a fifth member: temporary flight
restrictions. The FAA's TFR list is a strange feed - a full
national list of summary rows with no geometry and no detail
endpoint - so relevance cannot be computed from coordinates.
It is resolved by place name instead: a row counts when its
state matches your configured home state and its description
names one of your configured sector places
(`context.tfr.state` / `context.tfr.places`). The block is
honest about the blind spots that method carries: a TFR
centred just outside the named places with a radius reaching
in is invisible to it, and statewide or nationwide notices
are excluded by design, because the standing nationwide
notices would make the panel line permanent noise. An empty
`tfrs` list is a real "no TFRs over the sector", distinct from
a failed fetch, which leaves the block null and a note in
`errors`. The panel's context lines render up to two TFRs
beside the weather, labelled stale when the cache is stale.

The TFR locality is opt-in: leave the `tfr` block out of your
config and the context block simply has no TFR entry.

## Familiarity-aware alert scoring

The kit's blurb engine already knew how to talk about repeat
visitors, but nothing kept the ledger those figures come
from. `flights/pass_ledger.py` now defines that contract: an
append-only JSONL file of closed passes (one record per
visit, with the fields listed in the module), an incremental
reader, and an idempotent append keyed on hex + start epoch
so a restart can never write the same visit twice.

On top of it, `flights/pass_analysis.py` ports the day
summary (today's repeat visitors and closest passes, read on
your home timezone's calendar day) and the alert-path
familiarity scoring: a 7-day window verdict per aircraft
(first_seen / known / regular at 5+ passes), and a surfacing
priority derived from the verdict and the alert's reasons.
The protected classes are hard rules, not tuning: military
traffic, traffic only your own receiver hears, and
helicopters on a low pass are never deprioritized, whatever
the ledger says. A regular with no protected reason is
`low` - recorded in full, but the frame capture and any
audible ding may stand down for it. First-seen traffic is
`high`. With `alerts.familiarity.enabled` set, the poller
attaches the verdict and priority to each alert in the state
file; with it off, alerts carry neither field.

## The First Train card

The estate's baked renderer grew a small ceremony: when the
first train of the service day appears after the overnight
zero-train stretch, a card marks it once (line, destination,
time) and stays up for half an hour. The kit lacked it in
both renderers. It is ported as a self-contained state
machine, `display/first_train.py`, with no agency in it: the
tracker is fed whatever vehicles a surface is about to draw,
fires once per local date only on a zero-to-moving transition
whose observed zero stretch lasted at least 90 minutes, and
names the train nearest home when several appear at once.
The state is one small JSON file, and the module's read-only
half lets another surface show the fired card without owning
the machine.

In this port the layered server owns the machine: each feed
cycle runs the tracker over the same vehicles the feed rows
are built from and carries the card as the feed's
`first_train` field, which the page draws under the
next-train card. A baked-renderer deployment can own the
state file instead and have the feed surface it read-only;
the contract is the state file, not the owner.

Tests: 19 new (TFR parsing and bundle isolation, ledger and
familiarity rules, the First Train machine and its feed
field). Suite 253; smoke green.
