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
BATCH_SIZE = 50000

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
    for old in (DB_FILE, DB_FILE + "-journal"):
        if os.path.exists(old):
            os.remove(old)
    db = sqlite3.connect(DB_FILE)

    # Fast loading: the file is rebuilt from scratch every time, so SQLite can skip
    # its crash-safety journal and write in big blocks
    db.execute("PRAGMA journal_mode = OFF")
    db.execute("PRAGMA synchronous = OFF")
    db.execute("PRAGMA cache_size = -200000")
    db.execute("PRAGMA temp_store = MEMORY")

    # Tables first, indexes after the data is in: building an index once at the end
    # is much faster than updating 10 indexes for every single row
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        schema = f.read()
    statements = [s.strip() for s in schema.split(";") if s.strip()]
    index_statements = []
    for statement in statements:
        lines = [line for line in statement.splitlines() if not line.strip().startswith("--")]
        if " ".join(lines).strip().upper().startswith("CREATE INDEX"):
            index_statements.append(statement)
        else:
            db.execute(statement)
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
        headers = reader.fieldnames or []
        missing = [c for c in COLUMNS if c not in headers]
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

    # Build the indexes now that every row is in
    print("Building indexes...")
    for statement in index_statements:
        db.execute(statement)
    db.commit()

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