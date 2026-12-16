# speed_outliers.py
# Finds trips with an unusual average speed, using the interquartile range (IQR).
#
# Written by hand, without sort(), sorted(), statistics, numpy or similar helpers.
#
# How it works:
#   1. Count the speeds into buckets 0.1 km/h wide (a counting sort, so no comparisons)
#   2. Walk through the buckets to find the 25th percentile (Q1) and 75th percentile (Q3)
#   3. IQR = Q3 - Q1. A speed below Q1 - 1.5 x IQR or above Q3 + 1.5 x IQR is an outlier.
#   4. Go through the trips once more to count the outliers and keep the most extreme ones
#
# Time:  O(n + b) for n trips and b buckets (1,001 buckets for 0 to 100 km/h).
#        Keeping the k most extreme trips adds O(n x k) in the worst case, with k = 10.
# Space: O(b) for the buckets and O(k) for the extreme trips.
# Precision: the quartiles are exact to the nearest 0.1 km/h.

BUCKET_WIDTH = 0.1     # km/h
MAX_SPEED = 100        # the cleaning step removes faster trips


def bucket_of(speed):
    index = int(speed / BUCKET_WIDTH)
    last = int(MAX_SPEED / BUCKET_WIDTH)
    if index > last:
        index = last
    if index < 0:
        index = 0
    return index


def percentile(buckets, total, share):
    """Walk through the buckets until 'share' of all trips has been counted."""
    target = share * total
    running = 0
    for index in range(len(buckets)):
        running = running + buckets[index]
        if running >= target:
            return round(index * BUCKET_WIDTH, 1)
    return MAX_SPEED


def keep_most_extreme(best, trip, distance, limit):
    """Insert a trip into 'best' (kept in order, most extreme first) and keep only 'limit' items.
    'best' is a short list, so a simple insertion is fast enough."""
    position = len(best)
    while position > 0 and best[position - 1][0] < distance:
        position = position - 1
    if position < limit:
        best.insert(position, (distance, trip))
        if len(best) > limit:
            best.pop()


def find_speed_outliers(trips, limit=10):
    """trips: a list of (trip_id, speed_kmh, pickup_datetime, pickup_area, dropoff_area)."""
    total = len(trips)
    if total == 0:
        return {"trips": 0, "q1": None, "q3": None, "iqr": None, "lower_fence": None,
                "upper_fence": None, "slow_outliers": 0, "fast_outliers": 0,
                "slowest": [], "fastest": []}

    # 1. Count the speeds into buckets
    buckets = [0] * (int(MAX_SPEED / BUCKET_WIDTH) + 1)
    for trip in trips:
        buckets[bucket_of(trip[1])] += 1

    # 2. Quartiles and fences
    q1 = percentile(buckets, total, 0.25)
    q3 = percentile(buckets, total, 0.75)
    iqr = round(q3 - q1, 1)
    lower = round(q1 - 1.5 * iqr, 1)
    upper = round(q3 + 1.5 * iqr, 1)

    # 3. One more pass: count outliers and keep the most extreme ones
    slow_count = 0
    fast_count = 0
    slowest = []
    fastest = []
    for trip in trips:
        speed = trip[1]
        if speed < lower:
            slow_count = slow_count + 1
            keep_most_extreme(slowest, trip, lower - speed, limit)
        elif speed > upper:
            fast_count = fast_count + 1
            keep_most_extreme(fastest, trip, speed - upper, limit)

    def as_dict(item):
        trip = item[1]
        return {"trip_id": trip[0], "speed_kmh": trip[1], "pickup_datetime": trip[2],
                "pickup_zone": trip[3], "dropoff_zone": trip[4]}

    return {
        "trips": total,
        "q1": q1,
        "q3": q3,
        "iqr": iqr,
        "lower_fence": lower,
        "upper_fence": upper,
        "slow_outliers": slow_count,
        "fast_outliers": fast_count,
        "slowest": [as_dict(item) for item in slowest],
        "fastest": [as_dict(item) for item in fastest],
    }


# Quick check: python backend/algorithms/speed_outliers.py
if __name__ == "__main__":
    sample = [("t" + str(i), speed, "2016-01-01 08:00:00", "Manhattan", "Manhattan")
              for i, speed in enumerate([10, 11, 12, 12, 13, 14, 15, 16, 18, 20, 45, 60])]
    result = find_speed_outliers(sample, limit=3)
    for key in result:
        print(key, result[key])
    # Expected: Q1 12.0, Q3 18.0, upper fence 27.0, so 45 and 60 km/h are fast outliers
