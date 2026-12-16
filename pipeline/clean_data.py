# clean_data.py
# Step 1 of the project: clean the raw NYC taxi data.
#
# What it does, in order:
#   1. Reads data/raw/train.csv one row at a time
#   2. Checks each row against 12 cleaning rules. A row that breaks one is EXCLUDED.
#   3. Normalises the values (timestamps, coordinates, numbers, flags)
#   4. Calculates the derived features (distance, speed, hour, weekday, area, ...)
#   5. Writes the clean trips to   data/processed/cleaned_trips.csv
#      the totals per rule to      data/processed/cleaning_summary.csv
#      every excluded row and
#      every suspicious kept row to pipeline/excluded_records.log
#
# The next step (database/load_data.py) loads these files into SQLite.
#
# How to run (from the main project folder):
#     python pipeline/clean_data.py
# or with another raw file:
#     python pipeline/clean_data.py path/to/train.csv
#
# It only uses Python's standard library, so nothing needs installing.

import csv
import math
import os
import sys
import time
from datetime import datetime

# ---------------------------------------------------------------
# Settings: file paths and cleaning limits (change them here)
# ---------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_FILE = os.path.join(BASE_DIR, "data", "raw", "train.csv")
CLEAN_FILE = os.path.join(BASE_DIR, "data", "processed", "cleaned_trips.csv")
SUMMARY_FILE = os.path.join(BASE_DIR, "data", "processed", "cleaning_summary.csv")
LOG_FILE = os.path.join(BASE_DIR, "pipeline", "excluded_records.log")

# A box around New York City. Points outside it are GPS errors.
MIN_LON, MAX_LON = -74.30, -73.65
MIN_LAT, MAX_LAT = 40.48, 40.95

MIN_DURATION = 60          # seconds: shorter trips are cancelled or test rides
MAX_DURATION = 6 * 3600    # seconds: longer trips are meters left running
MIN_DISTANCE = 0.05        # km: shorter means the taxi did not move
MAX_SPEED = 100            # km/h: faster is impossible on city streets
SLOW_SPEED = 3             # km/h: slower than walking, flagged as suspicious

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Columns of the cleaned file. database/load_data.py expects exactly these.
COLUMNS = [
    "trip_id", "vendor_id", "pickup_datetime", "dropoff_datetime", "passenger_count",
    "pickup_longitude", "pickup_latitude", "dropoff_longitude", "dropoff_latitude",
    "pickup_zone_id", "dropoff_zone_id", "store_and_fwd_flag", "trip_duration_s",
    "distance_km", "speed_kmh", "pickup_hour", "pickup_weekday", "pickup_month",
    "is_weekend", "time_of_day",
]

# Every reason a row can be excluded, with a plain description
RULES = {
    "missing_value": "A required field is empty",
    "duplicate_id": "The same trip id appears more than once",
    "duplicate_trip": "Same vendor, pickup time, dropoff time and pickup point as an earlier trip",
    "bad_datetime": "A timestamp or number cannot be read",
    "dropoff_before_pickup": "The dropoff time is before the pickup time",
    "duration_mismatch": "trip_duration differs from dropoff minus pickup by more than 60 seconds",
    "invalid_passengers": "Passenger count is 0, above 6, or not a number",
    "outside_nyc": "Pickup or dropoff coordinates are outside the New York City area",
    "too_short": "Trip lasted under 60 seconds",
    "too_long": "Trip lasted over 6 hours",
    "no_movement": "Pickup and dropoff are less than 50 metres apart",
    "impossible_speed": "Average speed above 100 km/h",
}

# ---------------------------------------------------------------
# Areas of New York
# The dataset only gives coordinates, so each point is put in one of 8 areas.
# The outlines are drawn by hand from a map: approximate, but good enough
# to compare areas (for example "Manhattan to JFK Airport").
# Area ids: 1 Manhattan, 2 Brooklyn, 3 Queens, 4 Bronx, 5 Staten Island,
#           6 JFK Airport, 7 LaGuardia Airport, 8 Outside NYC areas
# ---------------------------------------------------------------
MANHATTAN = [
    (-74.022, 40.698), (-74.020, 40.712), (-74.016, 40.730), (-74.014, 40.745),
    (-74.010, 40.758), (-74.003, 40.770), (-73.993, 40.785), (-73.978, 40.805),
    (-73.962, 40.828), (-73.945, 40.855), (-73.928, 40.880), (-73.910, 40.876),
    (-73.922, 40.860), (-73.930, 40.835), (-73.934, 40.810), (-73.928, 40.798),
    (-73.940, 40.780), (-73.952, 40.766), (-73.958, 40.754), (-73.966, 40.742),
    (-73.969, 40.728), (-73.972, 40.712), (-73.995, 40.705), (-74.010, 40.698),
]

BROOKLYN = [
    (-74.042, 40.570), (-73.890, 40.570), (-73.860, 40.640), (-73.860, 40.680),
    (-73.900, 40.690), (-73.920, 40.700), (-73.962, 40.740), (-73.990, 40.705),
    (-74.030, 40.680),
]


def inside(lon, lat, shape):
    """Ray casting: count how many edges a line going right from the point crosses.
    An odd number of crossings means the point is inside the shape."""
    crossings = 0
    count = len(shape)
    for i in range(count):
        lon1, lat1 = shape[i]
        lon2, lat2 = shape[(i + 1) % count]
        if (lat1 > lat) != (lat2 > lat):
            cross_lon = lon1 + (lat - lat1) * (lon2 - lon1) / (lat2 - lat1)
            if lon < cross_lon:
                crossings = crossings + 1
    return crossings % 2 == 1


def find_zone(lon, lat):
    """Return the area id for one point. The airports are checked first
    because they sit inside Queens."""
    if -73.83 <= lon <= -73.74 and 40.62 <= lat <= 40.67:
        return 6  # JFK Airport
    if -73.89 <= lon <= -73.855 and 40.765 <= lat <= 40.785:
        return 7  # LaGuardia Airport
    if inside(lon, lat, MANHATTAN):
        return 1
    if lon < -74.05 and lat < 40.65:
        return 5  # Staten Island
    if inside(lon, lat, BROOKLYN):
        return 2
    if lat > 40.80 and lon > -73.935:
        return 4  # Bronx: north of Manhattan's east side
    if lon > -73.962 and lat < 40.80:
        return 3  # Queens: east of the East River, south of the Bronx
    return 8  # New Jersey side or edges of the city


# ---------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------

def haversine_km(lon1, lat1, lon2, lat2):
    """Straight-line distance between two points on Earth, in kilometres."""
    earth_radius = 6371.0
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(d_lon / 2) ** 2
    return 2 * earth_radius * math.asin(math.sqrt(a))


def time_of_day(hour):
    """Group the 24 hours into 5 parts of the day."""
    if hour <= 5:
        return "Night"
    if hour <= 9:
        return "Morning rush"
    if hour <= 15:
        return "Midday"
    if hour <= 19:
        return "Evening rush"
    return "Late evening"


def inside_nyc(lon, lat):
    return MIN_LON <= lon <= MAX_LON and MIN_LAT <= lat <= MAX_LAT


def clean_row(row, seen_ids, seen_trips):
    """Check one raw row. Returns (trip, None) if it is clean,
    or (None, reason) if it must be excluded."""

    # Rule 1: no empty fields
    for value in row.values():
        if value is None or value.strip() == "":
            return None, "missing_value"

    # Rule 2: the id must be new
    trip_id = row["id"].strip()
    if trip_id in seen_ids:
        return None, "duplicate_id"

    # Rule 4: timestamps and numbers must be readable
    try:
        pickup = datetime.strptime(row["pickup_datetime"].strip(), DATE_FORMAT)
        dropoff = datetime.strptime(row["dropoff_datetime"].strip(), DATE_FORMAT)
        duration = int(row["trip_duration"])
        vendor_id = int(row["vendor_id"])
        lon1 = float(row["pickup_longitude"])
        lat1 = float(row["pickup_latitude"])
        lon2 = float(row["dropoff_longitude"])
        lat2 = float(row["dropoff_latitude"])
    except ValueError:
        return None, "bad_datetime"

    # Rule 3: the same trip recorded twice under different ids
    trip_key = (vendor_id, row["pickup_datetime"], row["dropoff_datetime"],
                round(lon1, 5), round(lat1, 5))
    if trip_key in seen_trips:
        return None, "duplicate_trip"

    # Rules 5 and 6: times must make sense together
    seconds_between = (dropoff - pickup).total_seconds()
    if seconds_between < 0:
        return None, "dropoff_before_pickup"
    if abs(seconds_between - duration) > 60:
        return None, "duration_mismatch"

    # Rule 7: passengers
    try:
        passengers = int(row["passenger_count"])
    except ValueError:
        return None, "invalid_passengers"
    if passengers < 1 or passengers > 6:
        return None, "invalid_passengers"

    # Rule 8: coordinates inside New York
    if not inside_nyc(lon1, lat1) or not inside_nyc(lon2, lat2):
        return None, "outside_nyc"

    # Rules 9 and 10: duration
    if duration < MIN_DURATION:
        return None, "too_short"
    if duration > MAX_DURATION:
        return None, "too_long"

    # Derived feature 1: distance (the dataset has no distance column)
    distance = haversine_km(lon1, lat1, lon2, lat2)
    if distance < MIN_DISTANCE:
        return None, "no_movement"

    # Derived feature 2: average speed, a direct measure of traffic
    speed = distance / (duration / 3600)
    if speed > MAX_SPEED:
        return None, "impossible_speed"

    # The row is clean: remember it so later duplicates are caught
    seen_ids.add(trip_id)
    seen_trips.add(trip_key)

    # Derived features 3 to 6: when the trip happened, for time patterns
    hour = pickup.hour
    weekday = pickup.weekday()  # 0 = Monday ... 6 = Sunday

    # Normalised values: one date format, 6 decimals for coordinates,
    # Y or N for the flag, rounded distance and speed
    trip = {
        "trip_id": trip_id,
        "vendor_id": vendor_id,
        "pickup_datetime": pickup.strftime(DATE_FORMAT),
        "dropoff_datetime": dropoff.strftime(DATE_FORMAT),
        "passenger_count": passengers,
        "pickup_longitude": round(lon1, 6),
        "pickup_latitude": round(lat1, 6),
        "dropoff_longitude": round(lon2, 6),
        "dropoff_latitude": round(lat2, 6),
        "pickup_zone_id": find_zone(lon1, lat1),    # derived feature 7: area
        "dropoff_zone_id": find_zone(lon2, lat2),
        "store_and_fwd_flag": row["store_and_fwd_flag"].strip().upper(),
        "trip_duration_s": duration,
        "distance_km": round(distance, 3),
        "speed_kmh": round(speed, 2),
        "pickup_hour": hour,
        "pickup_weekday": weekday,
        "pickup_month": pickup.month,
        "is_weekend": 1 if weekday >= 5 else 0,
        "time_of_day": time_of_day(hour),
    }
    return trip, None


def suspicious_reason(trip):
    """A clean trip can still look odd. It is kept, but logged."""
    if trip["store_and_fwd_flag"] == "Y":
        return "stored_and_sent_later"
    if trip["speed_kmh"] < SLOW_SPEED and trip["trip_duration_s"] > 600:
        return "slower_than_walking"
    return None


# ---------------------------------------------------------------
# Main program
# ---------------------------------------------------------------

def main():
    start = time.time()

    raw_file = RAW_FILE
    if len(sys.argv) > 1:
        raw_file = os.path.abspath(sys.argv[1])
    if not os.path.exists(raw_file):
        print("Raw file not found:", raw_file)
        print("Unzip train.zip and put train.csv in data/raw/")
        return

    os.makedirs(os.path.dirname(CLEAN_FILE), exist_ok=True)

    seen_ids = set()
    seen_trips = set()
    counts = {reason: 0 for reason in RULES}
    total = 0
    kept = 0
    suspicious = 0

    raw = open(raw_file, encoding="utf-8", newline="")
    clean = open(CLEAN_FILE, "w", encoding="utf-8", newline="")
    log = open(LOG_FILE, "w", encoding="utf-8", newline="")

    reader = csv.DictReader(raw)
    clean_writer = csv.writer(clean)
    log_writer = csv.writer(log)

    clean_writer.writerow(COLUMNS)
    # status is EXCLUDED (removed) or SUSPICIOUS (kept, but worth checking)
    log_writer.writerow(["status", "reason"] + reader.fieldnames)

    for row in reader:
        total = total + 1
        trip, reason = clean_row(row, seen_ids, seen_trips)

        if trip is None:
            counts[reason] = counts[reason] + 1
            log_writer.writerow(["EXCLUDED", reason] + [row[name] for name in reader.fieldnames])
            continue

        note = suspicious_reason(trip)
        if note:
            suspicious = suspicious + 1
            log_writer.writerow(["SUSPICIOUS", note] + [row[name] for name in reader.fieldnames])

        clean_writer.writerow([trip[name] for name in COLUMNS])
        kept = kept + 1
        if total % 100000 == 0:
            print("  processed " + format(total, ",") + " rows")

    raw.close()
    clean.close()
    log.close()

    # Totals per rule, loaded into the cleaning_log table by database/load_data.py
    with open(SUMMARY_FILE, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["reason", "records", "description"])
        for reason in RULES:
            writer.writerow([reason, counts[reason], RULES[reason]])

    excluded = total - kept
    print()
    print("Raw rows read:       " + format(total, ","))
    print("Clean trips kept:    " + format(kept, ","))
    print("Rows excluded:       " + format(excluded, ",") + " (" + str(round(excluded / total * 100, 2)) + "%)")
    print("Kept but suspicious: " + format(suspicious, ","))
    print()
    print("Excluded by reason:")
    for reason in RULES:
        print("  " + reason.ljust(24) + format(counts[reason], ",").rjust(8))
    print()
    print("Finished in " + str(round(time.time() - start)) + " seconds")


if __name__ == "__main__":
    main()
