# Urban Mobility Data Explorer

A full-stack web application for exploring New York City taxi trips from January to June 2016. A Python pipeline cleans the raw `train.csv` file, a loader stores the clean trips in a SQLite database, a Flask API serves the data, and an HTML, CSS and JavaScript dashboard lets you filter, sort and explore it.

**Video walkthrough:** [add the video link here]

**Team participation sheet:** [add the sheet link here]

## Team (Group C)

| Name | Student ID | Part |
|---|---|---|
| Leslie Mugiraneza | 1202245943 | Database design and loading |
| Thierry Muhire | 1700877045 | Data cleaning pipeline |
| Bright Angel Kalungi | 2077191546 | Backend API |
| Ansong Fortunate | 6514974801 | Frontend dashboard |
| Deborah Russell-Abia | 4754554131 | Custom algorithms |

## What it does

- Cleans 1,458,644 raw trip records with 12 rules and keeps 1,441,032. Every excluded row is logged with its reason.
- Adds derived features: distance, average speed, pickup hour, weekday, month, weekend flag, time of day, and pickup and dropoff area.
- Stores the trips in a normalised SQLite database with constraints and indexes.
- Serves the data through a Flask API with filtering, sorting and paging.
- Ranks the busiest routes and finds trips with unusual speeds using hand-written algorithms.
- Shows a dashboard with a pickup density map, hourly charts, a week heatmap, route rankings, a sortable trips table and a data quality report, in light and dark mode.

## Project structure

```
nyc-urban-mobility-explorer/
  pipeline/
    clean_data.py            Cleans train.csv and calculates the derived features
    excluded_records.log     Every excluded or suspicious row, with its reason
  data/
    raw/                     Put train.csv here (not in the repository)
    processed/
      cleaned_trips.csv      Created by clean_data.py (not in the repository)
      cleaning_summary.csv   Rows removed by each rule
  database/
    schema.sql               Tables, keys, constraints and indexes
    load_data.py             Loads the cleaned files into mobility.db
    dump/
      schema_dump.sql        Schema exported from the built database
      sample_data.sql        Lookup tables, cleaning log and 2,000 sample trips
  backend/
    app.py                   Flask API, also serves the dashboard
    algorithms/
      route_ranking.py       Hand-written grouping and merge sort
      speed_outliers.py      Hand-written IQR outlier detection
  frontend/
    index.html               Dashboard page
    style.css                Styles, light and dark themes
    app.js                   Calls the API and draws the dashboard
    vendor/                  Chart.js, stored locally so the app works offline
    fonts/                   Barlow Condensed and Public Sans
  requirements.txt
```

## Requirements

- Python 3.9 or newer
- About 1 GB of free disk space
- A modern browser (Chrome, Edge, Firefox or Safari)

Only one package is needed: Flask. Everything else uses the Python standard library.

## Setup

### 1. Get the code

```
git clone https://github.com/Lesliemugiraneza13/nyc-urban-mobility-explorer.git
cd nyc-urban-mobility-explorer
```

### 2. Create a virtual environment and install Flask

Windows (PowerShell):

```
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS or Linux:

```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and try again.

### 3. Add the dataset

Unzip `train.zip` (the NYC Taxi Trip dataset given with the assignment) and put `train.csv` in `data/raw/`:

```
data/raw/train.csv
```

Create the `raw` folder if it does not exist.

### 4. Clean the data

```
python pipeline/clean_data.py
```

This takes about one minute. It creates `data/processed/cleaned_trips.csv`, `data/processed/cleaning_summary.csv` and `pipeline/excluded_records.log`.

### 5. Build the database

```
python database/load_data.py
```

This takes about one to two minutes. It creates `database/mobility.db` and checks that every clean trip was loaded.

### 6. Start the server

```
python backend/app.py
```

### 7. Open the dashboard

Go to **http://127.0.0.1:5000** in your browser. Flask serves the dashboard and the API from the same address, so nothing else needs to be started. Stop the server with `Ctrl + C`.

## Using the dashboard

- **Filter trips** (left column): choose dates, pickup hours, a day of the week, pickup and dropoff areas, distance, duration, passengers or vendor, then press **Apply filters**. Every tab updates. **Clear all** resets them.
- **Overview:** key findings, pickups by area and the pickup density map. Hover the map to read a count.
- **Time patterns:** trips and speed by hour, and a week heatmap you can switch between trips and speed.
- **Routes:** the busiest routes between areas. Click a route to filter the dashboard to it and open its trips.
- **Trips:** click a column heading to sort, use the buttons to change page, and click a trip to see its details.
- **Data quality:** how many rows each cleaning rule removed, and the trips with unusual speeds.
- **Dark or light:** use the button in the top right corner.

## API

All endpoints accept the same filters as query parameters: `start_date`, `end_date` (YYYY-MM-DD), `hour_from`, `hour_to` (0 to 23), `weekday` (0 = Monday), `pickup_zone`, `dropoff_zone` (1 to 8), `min_distance`, `max_distance` (km), `min_duration`, `max_duration` (minutes), `passengers` (1 to 6) and `vendor` (1 or 2).

| Endpoint | Returns |
|---|---|
| `GET /api/options` | Areas, vendors and the date range, for the filter lists |
| `GET /api/summary` | Trip count and averages |
| `GET /api/trips` | One page of trips. Extra parameters: `sort`, `order` (asc or desc), `page`, `limit` (max 100) |
| `GET /api/trips/<trip_id>` | One trip, or 404 |
| `GET /api/charts/hourly` | Trips, average duration and speed for each hour |
| `GET /api/charts/heatmap` | Trips and speed for each weekday and hour |
| `GET /api/charts/zones` | Pickups in each area |
| `GET /api/charts/distance` | Trips in each distance band |
| `GET /api/charts/map` | Pickup counts on a grid of small cells |
| `GET /api/rankings/routes` | The 12 busiest routes, ranked by `route_ranking.py` |
| `GET /api/outliers/speed` | Quartiles, fences and the most unusual speeds, from `speed_outliers.py` |
| `GET /api/cleaning` | Rows removed by each cleaning rule |

Example: `http://127.0.0.1:5000/api/trips?pickup_zone=6&hour_from=7&hour_to=9&sort=distance_km&order=desc`

## Database

The schema is in `database/schema.sql`. It has four tables:

- `vendors`: the two taxi technology vendors
- `zones`: the eight areas trips are grouped into
- `trips`: one row per clean trip, with foreign keys to `vendors` and `zones`, CHECK constraints and the derived columns
- `cleaning_log`: how many rows each cleaning rule removed

The full database is about 400 MB, so it is not in the repository; steps 4 and 5 rebuild it. To load the sample instead:

```
sqlite3 sample.db < database/dump/sample_data.sql
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `Raw file not found` | Check that `train.csv` is in `data/raw/` |
| `Cleaned file not found` | Run `python pipeline/clean_data.py` first |
| `Database not found` when starting the server | Run steps 4 and 5 first |
| `ModuleNotFoundError: No module named 'flask'` | Activate the virtual environment and run `pip install -r requirements.txt` |
| Port 5000 already in use | Close the other program using it, or change the port at the bottom of `backend/app.py` |
| The page is empty | Open the dashboard through http://127.0.0.1:5000, not by double-clicking `index.html` |
