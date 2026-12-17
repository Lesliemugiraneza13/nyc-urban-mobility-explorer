# app.py
# Step 2 of the project: the backend API.
#
# A small Flask server that reads the cleaned trips from SQLite and sends them
# to the dashboard as JSON. It also serves the dashboard itself (the frontend folder),
# so one command starts the whole app.
#
# How to run (from the main project folder, after pipeline/clean_data.py
# and database/load_data.py):
#     python backend/app.py
# Then open http://127.0.0.1:5000 in a browser.
# Other devices on the same Wi-Fi can use the address the server prints when it starts.
#
# Every endpoint accepts the same filters in the URL, for example:
#     /api/summary?start_date=2016-03-01&end_date=2016-03-31&pickup_zone=6
#
#   start_date, end_date    YYYY-MM-DD
#   hour_from, hour_to      0 to 23
#   weekday                 0 (Monday) to 6 (Sunday)
#   pickup_zone, dropoff_zone  zone id (see /api/options)
#   min_distance, max_distance kilometres
#   min_duration, max_duration minutes
#   passengers              1 to 6
#   vendor                  1 or 2

import gzip
import os
import sqlite3
import threading

from flask import Flask, jsonify, request, send_from_directory

# Deborah's hand-written algorithms (backend/algorithms/)
from algorithms.route_ranking import rank_routes
from algorithms.speed_outliers import find_speed_outliers

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.path.join(BASE_DIR, "database", "mobility.db")
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

app = Flask(__name__, static_folder=None)

# Columns the trips table may be sorted by (anything else is refused)
SORTABLE = ["pickup_datetime", "trip_duration_s", "distance_km", "speed_kmh", "passenger_count"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------

# ---- Speed 1: remember answers ----
# The data never changes while the app runs, so every API answer is kept here,
# keyed by its full URL (endpoint + filters). Asking again is instant.
CACHE = {}
CACHE_LIMIT = 500          # oldest answers are dropped after this many
cache_lock = threading.Lock()


# ---- Speed 2: one reusable, tuned connection per worker thread ----
local = threading.local()


def get_db():
    """Open the database once per thread and keep it open."""
    if not hasattr(local, "db"):
        db = sqlite3.connect(DB_FILE, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only = ON")          # the API only reads
        db.execute("PRAGMA cache_size = -64000")      # 64 MB of page cache
        db.execute("PRAGMA mmap_size = 268435456")    # read the file through memory (256 MB)
        db.execute("PRAGMA temp_store = MEMORY")      # GROUP BY work stays in memory
        local.db = db
    return local.db


def query(sql, params=()):
    """Run a SELECT and return a list of dictionaries."""
    rows = get_db().execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def raw_rows(sql, params=()):
    """Run a SELECT and return plain tuples (faster for the algorithms)."""
    cursor = get_db().execute(sql, params)
    rows = cursor.fetchall()
    return [tuple(row) for row in rows]


def number(name, kind=float):
    """Read one number from the URL, or None if it is missing or not a number."""
    value = request.args.get(name, "").strip()
    if value == "":
        return None
    try:
        return kind(value)
    except ValueError:
        return None


def build_filters():
    """Turn the URL filters into a SQL WHERE clause.
    Values are passed as ? parameters, never pasted into the SQL,
    which protects the database from SQL injection."""
    conditions = []
    params = []

    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()
    if start_date:
        conditions.append("t.pickup_datetime >= ?")
        params.append(start_date + " 00:00:00")
    if end_date:
        conditions.append("t.pickup_datetime <= ?")
        params.append(end_date + " 23:59:59")

    simple = [
        ("hour_from", "t.pickup_hour >= ?", int),
        ("hour_to", "t.pickup_hour <= ?", int),
        ("weekday", "t.pickup_weekday = ?", int),
        ("pickup_zone", "t.pickup_zone_id = ?", int),
        ("dropoff_zone", "t.dropoff_zone_id = ?", int),
        ("min_distance", "t.distance_km >= ?", float),
        ("max_distance", "t.distance_km <= ?", float),
        ("passengers", "t.passenger_count = ?", int),
        ("vendor", "t.vendor_id = ?", int),
    ]
    for name, condition, kind in simple:
        value = number(name, kind)
        if value is not None:
            conditions.append(condition)
            params.append(value)

    # duration filters arrive in minutes, the table stores seconds
    min_duration = number("min_duration")
    max_duration = number("max_duration")
    if min_duration is not None:
        conditions.append("t.trip_duration_s >= ?")
        params.append(min_duration * 60)
    if max_duration is not None:
        conditions.append("t.trip_duration_s <= ?")
        params.append(max_duration * 60)

    where = ""
    if conditions:
        where = "WHERE " + " AND ".join(conditions)
    return where, params


# ---------------------------------------------------------------
# Speed 3: answer from the cache, and compress big answers
# ---------------------------------------------------------------

@app.before_request
def answer_from_cache():
    if request.path.startswith("/api/"):
        with cache_lock:
            saved = CACHE.get(request.full_path)
        if saved is not None:
            response = app.response_class(saved, mimetype="application/json")
            response.headers["X-Cache"] = "HIT"
            return response
    return None


@app.after_request
def save_and_compress(response):
    if request.path.startswith("/api/") and response.status_code == 200 \
            and response.headers.get("X-Cache") != "HIT":
        body = response.get_data()
        with cache_lock:
            CACHE[request.full_path] = body
            if len(CACHE) > CACHE_LIMIT:
                CACHE.pop(next(iter(CACHE)))      # drop the oldest answer

    # gzip JSON bigger than 1 KB when the browser accepts it (the map is 157 KB)
    if response.mimetype == "application/json" \
            and "gzip" in request.headers.get("Accept-Encoding", "") \
            and not response.direct_passthrough:
        body = response.get_data()
        if len(body) > 1024:
            response.set_data(gzip.compress(body, compresslevel=5))
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Vary"] = "Accept-Encoding"
    return response


# ---------------------------------------------------------------
# Frontend: serve the dashboard files
# ---------------------------------------------------------------

@app.route("/")
def home():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:filename>")
def frontend_file(filename):
    return send_from_directory(FRONTEND_DIR, filename)


# ---------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------

@app.route("/api/options")
def options():
    """Everything the filter drop-downs need."""
    zones = query("SELECT zone_id, zone_name, is_airport FROM zones ORDER BY zone_id")
    vendors = query("SELECT vendor_id, vendor_name FROM vendors ORDER BY vendor_id")
    # MIN and MAX in two separate queries: each one uses the index and is instant,
    # while asking for both in one query makes SQLite read the whole table
    first = query("SELECT MIN(pickup_datetime) AS d FROM trips")[0]["d"]
    last = query("SELECT MAX(pickup_datetime) AS d FROM trips")[0]["d"]
    return jsonify({
        "zones": zones,
        "vendors": vendors,
        "first_date": first[:10],
        "last_date": last[:10],
        "weekdays": WEEKDAYS,
    })


@app.route("/api/summary")
def summary():
    """The headline numbers for the current filters."""
    where, params = build_filters()
    sql = f"""
        SELECT COUNT(*)                          AS trips,
               ROUND(AVG(t.trip_duration_s) / 60.0, 1) AS avg_duration_min,
               ROUND(AVG(t.distance_km), 2)      AS avg_distance_km,
               ROUND(AVG(t.speed_kmh), 1)        AS avg_speed_kmh,
               ROUND(AVG(t.passenger_count), 2)  AS avg_passengers,
               ROUND(SUM(t.distance_km))         AS total_distance_km
        FROM trips t {where}
    """
    return jsonify(query(sql, params)[0])


@app.route("/api/trips")
def trips():
    """A page of trips, sorted and filtered. Used by the table."""
    where, params = build_filters()

    sort = request.args.get("sort", "pickup_datetime")
    if sort not in SORTABLE:
        sort = "pickup_datetime"
    order = "ASC" if request.args.get("order", "desc").lower() == "asc" else "DESC"

    page = number("page", int) or 1
    limit = number("limit", int) or 25
    limit = max(1, min(limit, 100))
    offset = (max(page, 1) - 1) * limit

    sql = f"""
        SELECT t.trip_id, t.pickup_datetime, t.dropoff_datetime, t.passenger_count,
               t.trip_duration_s, t.distance_km, t.speed_kmh, t.time_of_day,
               pz.zone_name AS pickup_zone, dz.zone_name AS dropoff_zone
        FROM trips t
        JOIN zones pz ON pz.zone_id = t.pickup_zone_id
        JOIN zones dz ON dz.zone_id = t.dropoff_zone_id
        {where}
        ORDER BY t.{sort} {order}
        LIMIT ? OFFSET ?
    """
    rows = query(sql, params + [limit, offset])
    total = query(f"SELECT COUNT(*) AS n FROM trips t {where}", params)[0]["n"]
    return jsonify({"page": page, "limit": limit, "total": total, "trips": rows})


@app.route("/api/trips/<trip_id>")
def trip_detail(trip_id):
    """Every field of one trip, for the detail view."""
    sql = """
        SELECT t.*, v.vendor_name, pz.zone_name AS pickup_zone, dz.zone_name AS dropoff_zone
        FROM trips t
        JOIN vendors v ON v.vendor_id = t.vendor_id
        JOIN zones pz ON pz.zone_id = t.pickup_zone_id
        JOIN zones dz ON dz.zone_id = t.dropoff_zone_id
        WHERE t.trip_id = ?
    """
    rows = query(sql, (trip_id,))
    if not rows:
        return jsonify({"error": "Trip not found"}), 404
    return jsonify(rows[0])


@app.route("/api/charts/hourly")
def chart_hourly():
    """Trips and average speed for each hour of the day."""
    where, params = build_filters()
    sql = f"""
        SELECT t.pickup_hour AS hour, COUNT(*) AS trips,
               ROUND(AVG(t.speed_kmh), 1) AS avg_speed_kmh,
               ROUND(AVG(t.trip_duration_s) / 60.0, 1) AS avg_duration_min
        FROM trips t {where}
        GROUP BY t.pickup_hour ORDER BY t.pickup_hour
    """
    return jsonify(query(sql, params))


@app.route("/api/charts/heatmap")
def chart_heatmap():
    """Trips for every weekday and hour: 7 x 24 cells."""
    where, params = build_filters()
    sql = f"""
        SELECT t.pickup_weekday AS weekday, t.pickup_hour AS hour, COUNT(*) AS trips,
               ROUND(AVG(t.speed_kmh), 1) AS avg_speed_kmh
        FROM trips t {where}
        GROUP BY t.pickup_weekday, t.pickup_hour
    """
    return jsonify(query(sql, params))


@app.route("/api/rankings/routes")
def ranking_routes():
    """The busiest routes between areas, ranked by Deborah's route_ranking algorithm."""
    where, params = build_filters()
    zone_names = {z["zone_id"]: z["zone_name"] for z in query("SELECT zone_id, zone_name FROM zones")}
    rows = raw_rows(f"""
        SELECT t.pickup_zone_id, t.dropoff_zone_id, t.trip_duration_s, t.distance_km, t.speed_kmh
        FROM trips t {where}
    """, params)
    trips = [(zone_names[r[0]], zone_names[r[1]], r[2], r[3], r[4]) for r in rows]
    return jsonify(rank_routes(trips, limit=12))


@app.route("/api/outliers/speed")
def outliers_speed():
    """Trips with an unusual speed, found by Deborah's speed_outliers algorithm (IQR)."""
    where, params = build_filters()
    rows = raw_rows(f"""
        SELECT t.trip_id, t.speed_kmh, t.pickup_datetime, pz.zone_name, dz.zone_name
        FROM trips t
        JOIN zones pz ON pz.zone_id = t.pickup_zone_id
        JOIN zones dz ON dz.zone_id = t.dropoff_zone_id
        {where}
    """, params)
    return jsonify(find_speed_outliers(rows, limit=10))


@app.route("/api/charts/zones")
def chart_zones():
    """Pickups in each area."""
    where, params = build_filters()
    sql = f"""
        SELECT z.zone_id, z.zone_name, COUNT(*) AS trips
        FROM trips t
        JOIN zones z ON z.zone_id = t.pickup_zone_id
        {where}
        GROUP BY t.pickup_zone_id
        ORDER BY trips DESC
    """
    return jsonify(query(sql, params))


@app.route("/api/charts/distance")
def chart_distance():
    """How many trips fall into each distance band."""
    where, params = build_filters()
    sql = f"""
        SELECT CASE
                 WHEN t.distance_km < 1 THEN 'Under 1 km'
                 WHEN t.distance_km < 2 THEN '1 to 2'
                 WHEN t.distance_km < 3 THEN '2 to 3'
                 WHEN t.distance_km < 5 THEN '3 to 5'
                 WHEN t.distance_km < 10 THEN '5 to 10'
                 WHEN t.distance_km < 20 THEN '10 to 20'
                 ELSE '20 or more'
               END AS band,
               MIN(t.distance_km) AS sort_key,
               COUNT(*) AS trips,
               ROUND(AVG(t.trip_duration_s) / 60.0, 1) AS avg_duration_min
        FROM trips t {where}
        GROUP BY band ORDER BY sort_key
    """
    return jsonify(query(sql, params))


@app.route("/api/charts/map")
def chart_map():
    """Pickup points grouped into small squares (about 200 m wide) for the density map."""
    where, params = build_filters()
    sql = f"""
        SELECT ROUND(ROUND(t.pickup_longitude / 0.0025) * 0.0025, 4) AS lon,
               ROUND(ROUND(t.pickup_latitude / 0.0025) * 0.0025, 4) AS lat,
               COUNT(*) AS trips
        FROM trips t {where}
        GROUP BY 1, 2
    """
    return jsonify(query(sql, params))


@app.route("/api/cleaning")
def cleaning():
    """What the cleaning step removed, for transparency."""
    rows = query("SELECT reason, records, description FROM cleaning_log ORDER BY records DESC")
    kept = query("SELECT COUNT(*) AS n FROM trips")[0]["n"]
    return jsonify({"kept": kept, "excluded": rows})


@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "Not found"}), 404


# ---------------------------------------------------------------
# Speed 4: prepare the default dashboard while the server starts
# ---------------------------------------------------------------
WARM_UP = [
    "/api/options", "/api/summary", "/api/charts/hourly", "/api/charts/heatmap",
    "/api/charts/map", "/api/charts/distance", "/api/charts/zones",
    "/api/rankings/routes", "/api/cleaning",
    "/api/trips?sort=pickup_datetime&order=desc&page=1&limit=25",
    "/api/outliers/speed",
]


def network_address():
    """This computer's address on the local network, so other devices can open the dashboard."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))      # nothing is sent; this only picks the Wi-Fi address
        address = s.getsockname()[0]
        s.close()
        return address
    except OSError:
        return "your-ip-address"


def warm_up():
    client = app.test_client()
    for url in WARM_UP:
        client.get(url)
    print("Dashboard data is ready.")


if __name__ == "__main__":
    if not os.path.exists(DB_FILE):
        print("Database not found. Run these first:")
        print("    python pipeline/clean_data.py")
        print("    python database/load_data.py")
    else:
        threading.Thread(target=warm_up, daemon=True).start()
        print("Open http://127.0.0.1:5000 in your browser (press Ctrl + C to stop)")
        print("Other devices on the same Wi-Fi: http://" + network_address() + ":5000")
        # ---- Speed 5: Waitress, a real server that handles many requests at once ----
        try:
            from waitress import serve
            serve(app, host="0.0.0.0", port=5000, threads=8)
        except ImportError:
            print("Waitress is not installed, using the Flask test server instead.")
            app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
