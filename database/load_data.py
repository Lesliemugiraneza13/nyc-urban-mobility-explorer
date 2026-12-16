# load_data.py
# Loads the cleaned trips file into the SQLite database.
#
# Steps:
#   1. Create a fresh database from schema.sql
#   2. Insert the two lookup tables (vendors and zones)
#   3. Read the cleaned CSV and insert the trips in batches
#   4. Load the cleaning summary (rows removed per rule) into cleaning_log
#   5. Check that the number of rows in the table matches the file
#
# Run from the project root:
#   python database/load_data.py
# or give another cleaned file:
#   python database/load_data.py path/to/cleaned_trips.csv

import csv
import os
import sqlite3
import sys
import time

# ---------------------------------------------------------------
# Settings (change them here)
# ---------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEAN_FILE = os.path.join(BASE_DIR, "data", "processed", "cleaned_trips.csv")
SUMMARY_FILE = os.path.join(BASE_DIR, "data", "processed", "cleaning_summary.csv")
DB_FILE = os.path.join(BASE_DIR, "database", "mobility.db")
SCHEMA_FILE = os.path.join(BASE_DIR, "database", "schema.sql")
BATCH_SIZE = 10000

VENDORS = [
    (1, "Creative Mobile Technologies"),
    (2, "VeriFone Inc."),
]

# zone_id, zone_name, is_airport
ZONES = [
    (1, "Manhattan", 0),
    (2, "Brooklyn", 0),
    (3, "Queens", 0),
    (4, "Bronx", 0),
    (5, "Staten Island", 0),
    (6, "JFK Airport", 1),
    (7, "LaGuardia Airport", 1),
    (8, "Outside NYC areas", 0),
]

# Columns of the trips table, in order. The cleaned CSV must have these headers.
COLUMNS = [
    "trip_id", "vendor_id", "pickup_datetime", "dropoff_datetime", "passenger_count",
    "pickup_longitude", "pickup_latitude", "dropoff_longitude", "dropoff_latitude",
    "pickup_zone_id", "dropoff_zone_id", "store_and_fwd_flag", "trip_duration_s",
    "distance_km", "speed_kmh", "pickup_hour", "pickup_weekday", "pickup_month",
    "is_weekend", "time_of_day",
]

# How to convert each column from text
INTEGERS = ["vendor_id", "passenger_count", "pickup_zone_id", "dropoff_zone_id", "trip_duration_s",
            "pickup_hour", "pickup_weekday", "pickup_month", "is_weekend"]
DECIMALS = ["pickup_longitude", "pickup_latitude", "dropoff_longitude", "dropoff_latitude",
            "distance_km", "speed_kmh"]


def convert(row):
    """Turn one CSV row (all text) into a tuple with the right types."""
    values = []
    for name in COLUMNS:
        value = row[name]
        if name in INTEGERS:
            value = int(float(value))
        elif name in DECIMALS:
            value = float(value)
        values.append(value)
    return tuple(values)


def main():
    start = time.time()

    clean_file = CLEAN_FILE
    if len(sys.argv) > 1:
        clean_file = os.path.abspath(sys.argv[1])
    if not os.path.exists(clean_file):
        print("Cleaned file not found:", clean_file)
        print("Run the cleaning script first.")
        return

    # 1. Fresh database
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    db = sqlite3.connect(DB_FILE)
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        db.executescript(f.read())
    db.execute("PRAGMA foreign_keys = ON")

    # 2. Lookup tables
    db.executemany("INSERT INTO vendors VALUES (?, ?)", VENDORS)
    db.executemany("INSERT INTO zones VALUES (?, ?, ?)", ZONES)

    # 3. Trips, in batches
    placeholders = ", ".join(["?"] * len(COLUMNS))
    sql = "INSERT INTO trips (" + ", ".join(COLUMNS) + ") VALUES (" + placeholders + ")"

    rows_in_file = 0
    rejected = 0
    batch = []
    with open(clean_file, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in reader.fieldnames]
        if missing:
            print("The cleaned file is missing these columns:", ", ".join(missing))
            db.close()
            return

        for row in reader:
            rows_in_file += 1
            try:
                batch.append(convert(row))
            except ValueError:
                rejected += 1
                continue
            if len(batch) == BATCH_SIZE:
                db.executemany(sql, batch)
                db.commit()
                batch = []
            if rows_in_file % 100000 == 0:
                print("  " + format(rows_in_file, ",") + " rows loaded")

    if batch:
        db.executemany(sql, batch)
    db.commit()

    # 4. Cleaning summary, written by pipeline/clean_data.py
    if os.path.exists(SUMMARY_FILE):
        with open(SUMMARY_FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                db.execute("INSERT INTO cleaning_log VALUES (?, ?, ?)",
                           (row["reason"], int(row["records"]), row["description"]))
        db.commit()
    else:
        print("No cleaning summary found, so the cleaning_log table is left empty.")

    # Help SQLite choose the right index for each query
    db.execute("ANALYZE")
    db.commit()

    # 5. Check the row count
    rows_in_table = db.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
    db.close()

    print()
    print("Rows in cleaned file:", format(rows_in_file, ","))
    print("Rows not loaded:     ", format(rejected, ","))
    print("Rows in trips table: ", format(rows_in_table, ","))
    if rows_in_table == rows_in_file - rejected:
        print("Check passed: every valid row was loaded.")
    else:
        print("Check failed: the counts do not match.")
    print("Finished in", round(time.time() - start), "seconds")


if __name__ == "__main__":
    main()