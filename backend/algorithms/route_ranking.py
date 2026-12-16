# route_ranking.py
# Ranks the busiest routes between areas (for example "Manhattan to JFK Airport").
#
# Written by hand, without sort(), sorted(), Counter, heapq or similar helpers.
#
# Two steps:
#   1. group_routes: go through every trip once and add it to the totals of its
#      route (a hash map from (pickup area, dropoff area) to running totals)
#   2. merge_sort:   order the routes by number of trips, busiest first
#
# Time:  grouping is O(n) for n trips. Sorting is O(r log r) for r routes.
#        With 8 areas there are at most 64 routes, so grouping does almost all the work.
# Space: O(r) for the totals, plus O(r) extra while merge sort merges.


def group_routes(trips):
    """trips: a list of (pickup_area, dropoff_area, duration_s, distance_km, speed_kmh).
    Returns one dictionary per route with its trip count and averages."""
    totals = {}   # (pickup, dropoff) -> [trips, total duration, total distance, total speed]

    for pickup, dropoff, duration_s, distance_km, speed_kmh in trips:
        key = (pickup, dropoff)
        if key not in totals:
            totals[key] = [0, 0.0, 0.0, 0.0]
        route = totals[key]
        route[0] = route[0] + 1
        route[1] = route[1] + duration_s
        route[2] = route[2] + distance_km
        route[3] = route[3] + speed_kmh

    routes = []
    for key in totals:
        count, duration, distance, speed = totals[key]
        routes.append({
            "pickup_zone": key[0],
            "dropoff_zone": key[1],
            "trips": count,
            "avg_duration_min": round(duration / count / 60, 1),
            "avg_distance_km": round(distance / count, 1),
            "avg_speed_kmh": round(speed / count, 1),
        })
    return routes


def merge_sort(items, field):
    """Return a new list ordered by items[i][field], largest first.
    Split the list in half, sort each half, then merge the two sorted halves."""
    if len(items) <= 1:
        return items

    middle = len(items) // 2
    left = merge_sort(items[:middle], field)
    right = merge_sort(items[middle:], field)

    merged = []
    i = 0
    j = 0
    while i < len(left) and j < len(right):
        # ">=" keeps equal items in their original order (a stable sort)
        if left[i][field] >= right[j][field]:
            merged.append(left[i])
            i = i + 1
        else:
            merged.append(right[j])
            j = j + 1
    while i < len(left):
        merged.append(left[i])
        i = i + 1
    while j < len(right):
        merged.append(right[j])
        j = j + 1
    return merged


def rank_routes(trips, limit=12):
    """The busiest routes, busiest first."""
    routes = group_routes(trips)
    ranked = merge_sort(routes, "trips")
    return ranked[:limit]


# Quick check: python backend/algorithms/route_ranking.py
if __name__ == "__main__":
    sample = [
        ("Manhattan", "Manhattan", 600, 2.0, 12.0),
        ("Manhattan", "JFK Airport", 3000, 20.0, 24.0),
        ("Manhattan", "Manhattan", 900, 3.0, 12.0),
        ("Brooklyn", "Manhattan", 1200, 6.0, 18.0),
        ("Manhattan", "Manhattan", 300, 1.0, 12.0),
        ("Brooklyn", "Manhattan", 1500, 7.0, 16.8),
    ]
    for route in rank_routes(sample):
        print(route)
    # Expected order: Manhattan to Manhattan (3), Brooklyn to Manhattan (2), Manhattan to JFK Airport (1)
