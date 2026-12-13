#!/usr/bin/env python3
"""base.py - the transit provider interface.

Every transit backend in Overhead implements the same small
interface, so the MCP service (transit/server.py) and the
geometry builder (transit/geometry.py) never care which agency
feed is underneath. A provider is built from the `transit`
section of config.yaml; see factory.py for the dispatch.

The normalized shapes every provider returns:

departures(stop_id, route_ids=None) -> list of dicts:
    {route, direction_id, headsign, scheduled, predicted,
     status, trip_id, realtime}
    Times are epoch seconds (float) or None. `predicted` is the
    best estimate of when the vehicle actually leaves; when no
    realtime prediction exists it falls back to `scheduled` and
    `realtime` is False, so renderers can style scheduled-only
    times differently (a common choice: dimmer, or followed by
    the agency's "scheduled" marker). A departure with neither a
    scheduled nor a predicted time is omitted entirely: the
    display never invents a time.

vehicles(route_ids=None) -> list of dicts:
    {id, route, lat, lon, bearing, label, updated_at}
    Only real reported positions. A vehicle whose feed entry has
    no position is omitted, never placed at a guessed location.

shapes(route_id) -> list of polylines, each a list of
    (lat, lon) tuples in travel order. Multiple polylines per
    route are normal: branches and direction variants each get
    their own.

stops_info(ids) -> list of dicts:
    {id, name, lat, lon}
"""


class ProviderError(Exception):
    """A feed could not be fetched or parsed.

    Raised instead of returning partial or guessed data: callers
    surface the error and the display shows the feed as down,
    which is the honest state.
    """


def make_departure(route, direction_id, headsign, scheduled,
                   predicted, status, trip_id):
    """Build one normalized departure dict.

    Returns None when both times are missing (the caller drops
    the departure). Sets `realtime` from whether a genuine
    realtime prediction was supplied, and falls `predicted` back
    to `scheduled` so consumers always have a single time to
    sort and display.
    """
    if scheduled is None and predicted is None:
        return None
    realtime = predicted is not None
    if predicted is None:
        predicted = scheduled
    return {
        "route": route,
        "direction_id": direction_id,
        "headsign": headsign,
        "scheduled": scheduled,
        "predicted": predicted,
        "status": status or "",
        "trip_id": trip_id,
        "realtime": realtime,
    }


class Provider:
    """Base class: providers override every method they support.

    The default implementations raise ProviderError so a backend
    that cannot answer a question says so, rather than returning
    an empty list that looks like "no service".
    """

    name = "base"

    def departures(self, stop_id, route_ids=None):
        raise ProviderError("%s does not provide departures" % self.name)

    def vehicles(self, route_ids=None):
        raise ProviderError("%s does not provide vehicles" % self.name)

    def shapes(self, route_id):
        raise ProviderError("%s does not provide shapes" % self.name)

    def stops_info(self, ids):
        raise ProviderError("%s does not provide stop info" % self.name)
