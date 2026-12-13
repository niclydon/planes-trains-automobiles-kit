#!/usr/bin/env python3
"""gtfsrt.py - a GTFS-Realtime provider.

GTFS is the other big transit data family: a static schedule
bundle (a zip of CSVs: stops, trips, stop_times, shapes,
calendar) plus realtime protobuf feeds (TripUpdates and
VehiclePositions). This provider reads the static bundle with
the stdlib (zipfile + csv) and the realtime feeds with the one
optional dependency of the whole kit:

    pip install gtfs-realtime-bindings

The import is lazy and the failure message names the install
command; everything else in Overhead stays stdlib-only.

How departures are built (kept deliberately simple, and stated
here so nobody has to guess):

  * Departures come from the TripUpdates feed. A trip the feed
    does not mention does not appear on the board. That keeps
    the board honest about feed coverage: a feed that only
    publishes deviations will produce a thin board, and the fix
    is a fuller feed, not invented rows.
  * For each stop_time_update at the requested stop, the
    realtime time is the event's absolute `time` when present,
    else scheduled + `delay` when a delay is given, else no
    realtime time (the departure is scheduled-only and flagged
    realtime=False).
  * The scheduled time comes from static stop_times: the trip's
    service date (the feed's start_date, else today in the
    agency timezone) at local midnight plus the stop_time's
    seconds. GTFS stop_times may run past 24:00:00 for trips
    after midnight; the seconds arithmetic handles that
    naturally.
  * Stops a trip_update marks SKIPPED, and trips it marks
    CANCELLED, are omitted: a vehicle that will not stop cannot
    be a departure.

The static zip is cached under data_dir and refreshed when it
is older than a day; if a refresh fails, the stale cache is
used rather than failing the board.
"""
import csv
import io
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, time as dtime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from transit.providers.base import Provider, ProviderError, make_departure  # noqa: E402

TIMEOUT_S = 20
STATIC_MAX_AGE_S = 24 * 3600
PAST_GRACE_S = 60  # departures this far in the past still show


def _pb2():
    """Import the GTFS-Realtime protobuf bindings, lazily."""
    try:
        from google.transit import gtfs_realtime_pb2
    except ImportError as e:
        raise ProviderError(
            "GTFS-Realtime support needs the optional dependency: "
            "pip install gtfs-realtime-bindings") from e
    return gtfs_realtime_pb2


def _fetch(url, what):
    req = urllib.request.Request(
        url, headers={"Accept": "application/x-protobuf"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProviderError("fetching %s failed: %s" % (what, e)) from e


def _parse_gtfs_time(value):
    """'HH:MM:SS' (HH may exceed 23) -> seconds past service
    midnight, or None."""
    if not value:
        return None
    try:
        h, m, s = (int(p) for p in value.strip().split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


class _StaticGtfs:
    """Parsed static GTFS bundle, loaded once per provider."""

    def __init__(self, zip_path):
        self.stops = {}       # stop_id -> {id, name, lat, lon}
        self.routes = {}      # route_id -> display label
        self.shapes = {}      # shape_id -> [(lat, lon), ...]
        self.trips = {}       # trip_id -> {route_id, direction_id,
                              #             headsign, service_id, shape_id}
        self.stop_times = {}  # (trip_id, stop_id) -> seconds
        self.calendar = {}    # service_id -> (weekday flags set,
                              #                start date, end date)
        self.calendar_dates = {}  # (service_id, date) -> exception type
        self._load(zip_path)

    def _open(self, zf, name):
        # GTFS files normally sit at the zip root, but some
        # agencies nest them one folder deep.
        for info in zf.namelist():
            if info == name or info.endswith("/" + name):
                return io.TextIOWrapper(zf.open(info),
                                        encoding="utf-8-sig")
        return None

    def _rows(self, zf, name):
        fh = self._open(zf, name)
        if fh is None:
            return []
        with fh:
            return list(csv.DictReader(fh))

    def _load(self, zip_path):
        try:
            zf = zipfile.ZipFile(zip_path)
        except (zipfile.BadZipFile, OSError) as e:
            raise ProviderError(
                "static GTFS zip unreadable: %s" % e) from e
        with zf:
            for row in self._rows(zf, "stops.txt"):
                try:
                    self.stops[row["stop_id"]] = {
                        "id": row["stop_id"],
                        "name": row.get("stop_name"),
                        "lat": float(row["stop_lat"]),
                        "lon": float(row["stop_lon"]),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
            shape_pts = {}
            for row in self._rows(zf, "shapes.txt"):
                try:
                    shape_pts.setdefault(row["shape_id"], []).append(
                        (int(row["shape_pt_sequence"]),
                         float(row["shape_pt_lat"]),
                         float(row["shape_pt_lon"])))
                except (KeyError, TypeError, ValueError):
                    continue
            for shape_id, pts in shape_pts.items():
                pts.sort()
                self.shapes[shape_id] = [(lat, lon) for _s, lat, lon
                                         in pts]
            for row in self._rows(zf, "routes.txt"):
                # What a rider calls the route ("1 Line"), as
                # opposed to its feed id ("100479"). Renderers
                # prefer this label; the id stays the key.
                label = (row.get("route_short_name")
                         or row.get("route_long_name"))
                if row.get("route_id") and label:
                    self.routes[row["route_id"]] = label.strip()
            for row in self._rows(zf, "trips.txt"):
                direction = row.get("direction_id")
                self.trips[row["trip_id"]] = {
                    "route_id": row.get("route_id"),
                    "direction_id": (int(direction)
                                     if direction not in (None, "")
                                     else None),
                    "headsign": row.get("trip_headsign"),
                    "service_id": row.get("service_id"),
                    "shape_id": row.get("shape_id"),
                }
            for row in self._rows(zf, "stop_times.txt"):
                secs = _parse_gtfs_time(row.get("departure_time")
                                        or row.get("arrival_time"))
                if secs is not None:
                    self.stop_times[(row["trip_id"],
                                     row["stop_id"])] = secs
            for row in self._rows(zf, "calendar.txt"):
                days = set()
                for i, col in enumerate((
                        "monday", "tuesday", "wednesday", "thursday",
                        "friday", "saturday", "sunday")):
                    if row.get(col) == "1":
                        days.add(i)  # date.weekday(): Mon=0..Sun=6
                try:
                    start = datetime.strptime(
                        row["start_date"], "%Y%m%d").date()
                    end = datetime.strptime(
                        row["end_date"], "%Y%m%d").date()
                except (KeyError, ValueError):
                    continue
                self.calendar[row["service_id"]] = (days, start, end)
            for row in self._rows(zf, "calendar_dates.txt"):
                try:
                    d = datetime.strptime(
                        row["date"], "%Y%m%d").date()
                    self.calendar_dates[(row["service_id"], d)] = \
                        int(row["exception_type"])
                except (KeyError, TypeError, ValueError):
                    continue

    def service_active(self, service_id, day):
        """True if service_id runs on `day` per calendar data.

        With no calendar data at all, assume the service runs:
        the calendar check exists to catch the fallback path in
        departures(), not to second-guess the feed.
        """
        if not self.calendar and not self.calendar_dates:
            return True
        exc = self.calendar_dates.get((service_id, day))
        if exc == 1:
            return True
        if exc == 2:
            return False
        entry = self.calendar.get(service_id)
        if entry is None:
            return False
        days, start, end = entry
        return start <= day <= end and day.weekday() in days


class GtfsRtProvider(Provider):
    name = "gtfsrt"

    def __init__(self, transit_cfg, data_dir, tz_name=None):
        self.cfg = transit_cfg or {}
        self.data_dir = data_dir
        self.trip_updates_url = self.cfg.get("gtfsrt_trip_updates_url")
        self.vehicle_positions_url = self.cfg.get(
            "gtfsrt_vehicle_positions_url")
        self.static_url = self.cfg.get("gtfs_static_url")
        self.configured_routes = list(self.cfg.get("routes") or [])
        self._static = None
        self.tz = None
        if tz_name:
            try:
                from zoneinfo import ZoneInfo
                self.tz = ZoneInfo(tz_name)
            except Exception:
                self.tz = None  # fall back to UTC, documented above

    # -- static bundle ----------------------------------------------

    def _static_zip_path(self):
        return os.path.join(self.data_dir, "gtfs-static.zip")

    def _load_static(self):
        if self._static is not None:
            return self._static
        if not self.static_url:
            raise ProviderError(
                "transit.gtfs_static_url is required for the "
                "gtfsrt provider")
        os.makedirs(self.data_dir, exist_ok=True)
        path = self._static_zip_path()
        stale = (not os.path.exists(path)
                 or time.time() - os.path.getmtime(path)
                 > STATIC_MAX_AGE_S)
        if stale:
            try:
                data = _fetch(self.static_url, "static GTFS")
                tmp = path + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
            except ProviderError:
                if not os.path.exists(path):
                    raise
                # Stale cache beats no cache; the data is dated
                # but real.
        self._static = _StaticGtfs(path)
        return self._static

    def _midnight_epoch(self, day):
        dt = datetime.combine(day, dtime(0, 0), tzinfo=self.tz)
        return dt.timestamp()

    def _today(self):
        return datetime.now(self.tz).date()

    # -- departures ---------------------------------------------------

    def departures(self, stop_id, route_ids=None):
        pb2 = _pb2()
        if not self.trip_updates_url:
            raise ProviderError(
                "transit.gtfsrt_trip_updates_url is not configured")
        static = self._load_static()
        feed = pb2.FeedMessage()
        feed.ParseFromString(
            _fetch(self.trip_updates_url, "TripUpdates feed"))
        now = time.time()
        out = []
        for entity in feed.entity:
            if not entity.HasField("trip_update"):
                continue
            tu = entity.trip_update
            tdesc = tu.trip
            if (tdesc.HasField("schedule_relationship")
                    and tdesc.schedule_relationship
                    == tdesc.CANCELED):
                continue
            trip_id = tdesc.trip_id or None
            static_trip = static.trips.get(trip_id) or {}
            route = (tdesc.route_id if tdesc.HasField("route_id")
                     else None) or static_trip.get("route_id")
            if route_ids and route not in route_ids:
                continue
            if self.configured_routes and not route_ids \
                    and route not in self.configured_routes:
                continue
            service_day = self._service_day(tdesc, static_trip)
            if service_day is None:
                continue
            midnight = self._midnight_epoch(service_day)
            for stu in tu.stop_time_update:
                if stu.stop_id != stop_id:
                    continue
                if (stu.HasField("schedule_relationship")
                        and stu.schedule_relationship
                        == stu.SKIPPED):
                    continue  # the vehicle will not stop here
                secs = static.stop_times.get((trip_id, stop_id))
                scheduled = (midnight + secs
                             if secs is not None else None)
                predicted_rt = self._realtime_time(stu, scheduled)
                dep = make_departure(
                    route=route,
                    direction_id=(tdesc.direction_id
                                  if tdesc.HasField("direction_id")
                                  else static_trip.get("direction_id")),
                    headsign=static_trip.get("headsign"),
                    scheduled=scheduled,
                    predicted=predicted_rt,
                    status="",
                    trip_id=trip_id,
                )
                if dep is not None and dep["predicted"] >= now - PAST_GRACE_S:
                    label = static.routes.get(route)
                    if label:
                        dep["route_label"] = label
                    out.append(dep)
        out.sort(key=lambda d: d["predicted"])
        return out

    def _service_day(self, tdesc, static_trip):
        """The service date a trip_update belongs to.

        The feed's start_date wins. Without one, assume today in
        the agency timezone, but only when the trip's static
        service actually runs today (when calendar data exists
        to check against).
        """
        if tdesc.HasField("start_date") and tdesc.start_date:
            try:
                return datetime.strptime(
                    tdesc.start_date, "%Y%m%d").date()
            except ValueError:
                return None
        today = self._today()
        service_id = static_trip.get("service_id")
        if service_id and not self._static.service_active(
                service_id, today):
            return None
        return today

    @staticmethod
    def _realtime_time(stu, scheduled):
        """Absolute realtime epoch from a stop_time_update, or
        None when the update carries no realtime information."""
        evt = None
        if stu.HasField("departure"):
            evt = stu.departure
        elif stu.HasField("arrival"):
            evt = stu.arrival
        if evt is None:
            return None
        if evt.HasField("time") and evt.time > 0:
            return float(evt.time)
        if evt.HasField("delay") and scheduled is not None:
            return scheduled + evt.delay
        return None

    # -- vehicles -------------------------------------------------------

    def vehicles(self, route_ids=None):
        pb2 = _pb2()
        if not self.vehicle_positions_url:
            raise ProviderError(
                "transit.gtfsrt_vehicle_positions_url is not "
                "configured")
        static = self._load_static()
        feed = pb2.FeedMessage()
        feed.ParseFromString(
            _fetch(self.vehicle_positions_url, "VehiclePositions feed"))
        wanted = (set(route_ids) if route_ids
                  else set(self.configured_routes) or None)
        out = []
        for entity in feed.entity:
            if not entity.HasField("vehicle"):
                continue
            vp = entity.vehicle
            if not vp.HasField("position"):
                continue
            pos = vp.position
            if pos.latitude == 0 and pos.longitude == 0:
                continue  # a null-island report is a broken report
            trip_id = vp.trip.trip_id if vp.HasField("trip") else None
            route = None
            if vp.HasField("trip") and vp.trip.HasField("route_id"):
                route = vp.trip.route_id
            if not route and trip_id:
                route = (static.trips.get(trip_id) or {}).get("route_id")
            if wanted and route not in wanted:
                continue
            veh = vp.vehicle if vp.HasField("vehicle") else None
            feed_label = (veh.label
                          if veh is not None and veh.HasField("label")
                          else None)
            if not feed_label and trip_id:
                # Riders know a train by where it is going, not
                # by its fleet number: fall back to the trip's
                # headsign from the static schedule.
                feed_label = (static.trips.get(trip_id) or {}).get(
                    "headsign")
            out.append({
                "id": (veh.id if veh is not None and veh.HasField("id")
                       else None) or entity.id,
                "route": route,
                "lat": float(pos.latitude),
                "lon": float(pos.longitude),
                "bearing": (float(pos.bearing)
                            if pos.HasField("bearing") else None),
                "label": feed_label,
                "updated_at": (float(vp.timestamp)
                               if vp.HasField("timestamp") else None),
            })
        return out

    # -- shapes and stops (static) ---------------------------------------

    def shapes(self, route_id):
        static = self._load_static()
        shape_ids = []
        for trip in static.trips.values():
            sid = trip.get("shape_id")
            if (trip.get("route_id") == route_id and sid
                    and sid not in shape_ids):
                shape_ids.append(sid)
        return [static.shapes[sid] for sid in shape_ids
                if sid in static.shapes]

    def stops_info(self, ids):
        static = self._load_static()
        return [static.stops[i] for i in ids if i in static.stops]
