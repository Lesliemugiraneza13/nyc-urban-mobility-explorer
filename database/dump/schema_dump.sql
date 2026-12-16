-- Schema exported from mobility.db

CREATE TABLE cleaning_log (
    reason        TEXT PRIMARY KEY,
    records       INTEGER NOT NULL,
    description   TEXT NOT NULL
);

CREATE TABLE trips (
    trip_id            TEXT PRIMARY KEY,                       -- e.g. id2875421
    vendor_id          INTEGER NOT NULL REFERENCES vendors (vendor_id),
    pickup_datetime    TEXT NOT NULL,                          -- 'YYYY-MM-DD HH:MM:SS'
    dropoff_datetime   TEXT NOT NULL,
    passenger_count    INTEGER NOT NULL CHECK (passenger_count BETWEEN 1 AND 6),
    pickup_longitude   REAL NOT NULL,
    pickup_latitude    REAL NOT NULL,
    dropoff_longitude  REAL NOT NULL,
    dropoff_latitude   REAL NOT NULL,
    pickup_zone_id     INTEGER NOT NULL REFERENCES zones (zone_id),
    dropoff_zone_id    INTEGER NOT NULL REFERENCES zones (zone_id),
    store_and_fwd_flag TEXT NOT NULL CHECK (store_and_fwd_flag IN ('Y', 'N')),
    trip_duration_s    INTEGER NOT NULL CHECK (trip_duration_s > 0),

    -- derived features (calculated by process_data.py)
    distance_km        REAL NOT NULL CHECK (distance_km >= 0),  -- straight-line distance
    speed_kmh          REAL NOT NULL CHECK (speed_kmh >= 0),    -- distance / time
    pickup_hour        INTEGER NOT NULL CHECK (pickup_hour BETWEEN 0 AND 23),
    pickup_weekday     INTEGER NOT NULL CHECK (pickup_weekday BETWEEN 0 AND 6),  -- 0 = Monday
    pickup_month       INTEGER NOT NULL CHECK (pickup_month BETWEEN 1 AND 12),
    is_weekend         INTEGER NOT NULL CHECK (is_weekend IN (0, 1)),
    time_of_day        TEXT NOT NULL                            -- Morning rush, Midday, ...
);

CREATE TABLE vendors (
    vendor_id   INTEGER PRIMARY KEY,
    vendor_name TEXT NOT NULL
);

CREATE TABLE zones (
    zone_id    INTEGER PRIMARY KEY,
    zone_name  TEXT NOT NULL UNIQUE,
    is_airport INTEGER NOT NULL DEFAULT 0 CHECK (is_airport IN (0, 1))
);

CREATE INDEX idx_trips_distance        ON trips (distance_km);

CREATE INDEX idx_trips_dropoff_zone    ON trips (dropoff_zone_id);

CREATE INDEX idx_trips_duration        ON trips (trip_duration_s);

CREATE INDEX idx_trips_pickup_datetime ON trips (pickup_datetime);

CREATE INDEX idx_trips_pickup_hour     ON trips (pickup_hour, speed_kmh, trip_duration_s);

CREATE INDEX idx_trips_pickup_point    ON trips (pickup_longitude, pickup_latitude);

CREATE INDEX idx_trips_pickup_zone     ON trips (pickup_zone_id);

CREATE INDEX idx_trips_vendor          ON trips (vendor_id);

CREATE INDEX idx_trips_weekday_hour    ON trips (pickup_weekday, pickup_hour, speed_kmh, trip_duration_s);

