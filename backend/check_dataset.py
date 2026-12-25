import json
from collections import Counter
from pathlib import Path

DATA = Path("data/twiggy")

restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))

dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))

intents = json.loads((DATA / "intents.json").read_text(encoding="utf-8"))

print("\n===== TWIGGY GENIE DATASET REPORT =====")

print("Restaurants:", len(restaurants))
print("Dishes:", len(dishes))
print("Sample intents:", len(intents))

print("\n===== CITY DISTRIBUTION =====")
for city, count in Counter(r["city"] for r in restaurants).items():
    print(city, count)

print("\n===== FOOD DISTRIBUTION =====")
for category, count in Counter(d["veg_type"] for d in dishes).items():
    print(category, count)

print("\n===== DATA VALIDATION =====")

restaurant_ids = {r["id"] for r in restaurants}
dish_ids = [d["id"] for d in dishes]

print("Duplicate restaurant IDs:", len(restaurants) - len(restaurant_ids))

print("Duplicate dish IDs:", len(dish_ids) - len(set(dish_ids)))

invalid_restaurant_refs = [d["id"] for d in dishes if d["restaurant_id"] not in restaurant_ids]

print("Invalid restaurant references:", len(invalid_restaurant_refs))

dish_counts = Counter(d["restaurant_id"] for d in dishes)

wrong_counts = {rid: count for rid, count in dish_counts.items() if count != 25}

print("Restaurants without 25 dishes:", wrong_counts)

print("Spice level distribution:", dict(Counter(d["spice_level"] for d in dishes)))

print("\n===== INTENT VALIDATION =====")

print("Intent IDs:", len(set(i["id"] for i in intents)))
print("First intent:", intents[0]["text"])
print("Expected outcome:", intents[0]["expect"])

print("\n===== REPORT COMPLETE =====")
