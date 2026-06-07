"""
generate_sample.py — create a small Yelp-shaped dataset for testing.

The real Yelp Open Dataset is ~10 GB. This generator writes line-delimited
JSON files in the EXACT same shape as the real files (business.json,
user.json, review.json, checkin.json), so the loader/migration/validation
code is identical whether you point it at this sample or at the real download.

By default it produces > 10,000 reviews so the "one table with 10k+ rows"
requirement is satisfied even in the demo.

Usage:
    python src/generate_sample.py --out data/ --businesses 200 --users 500 --reviews 12000
"""
import argparse
import json
import os
import random
from datetime import datetime, timedelta

from faker import Faker

fake = Faker()
Faker.seed(42)
random.seed(42)

CATEGORY_POOL = [
    "Restaurants", "Food", "Coffee & Tea", "Bars", "Nightlife", "Mexican",
    "Italian", "Burgers", "Pizza", "Sushi", "Cafes", "Bakeries", "Breakfast & Brunch",
    "Shopping", "Beauty & Spas", "Hair Salons", "Gyms", "Hotels", "Automotive",
    "Health & Medical", "Grocery", "Fast Food", "Seafood", "Steakhouses", "Vegan",
]

CITIES = [
    ("Philadelphia", "PA"), ("Tampa", "FL"), ("Indianapolis", "IN"),
    ("Nashville", "TN"), ("New Orleans", "LA"), ("Tucson", "AZ"),
    ("Santa Barbara", "CA"), ("Reno", "NV"), ("Boise", "ID"), ("Edmonton", "AB"),
]


def write_jsonl(path, rows):
    """Write rows as line-delimited JSON (one object per line) — Yelp's format."""
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data")
    ap.add_argument("--businesses", type=int, default=200)
    ap.add_argument("--users", type=int, default=500)
    ap.add_argument("--reviews", type=int, default=12000)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    # ---- businesses ----
    businesses = []
    for _ in range(args.businesses):
        city, state = random.choice(CITIES)
        cats = random.sample(CATEGORY_POOL, k=random.randint(1, 4))
        businesses.append({
            "business_id": fake.unique.bothify("biz_##########"),
            "name":        fake.company(),
            "address":     fake.street_address(),
            "city":        city,
            "state":       state,
            "postal_code": fake.postcode(),
            "latitude":    float(fake.latitude()),
            "longitude":   float(fake.longitude()),
            "stars":       round(random.uniform(1.0, 5.0) * 2) / 2,  # 1.0..5.0 step .5
            "review_count": 0,                       # filled implicitly by reviews
            "is_open":     random.choice([0, 1, 1, 1]),
            "categories":  ", ".join(cats),          # Yelp stores this as a string
        })

    # ---- users ----
    users = []
    for _ in range(args.users):
        since = fake.date_between(start_date="-10y", end_date="-1y")
        users.append({
            "user_id":       fake.unique.bothify("usr_##########"),
            "name":          fake.first_name(),
            "yelping_since": since.strftime("%Y-%m-%d %H:%M:%S"),
            "review_count":  0,
            "fans":          random.randint(0, 200),
            "average_stars": round(random.uniform(1.0, 5.0), 2),
        })

    biz_ids  = [b["business_id"] for b in businesses]
    user_ids = [u["user_id"] for u in users]

    # ---- reviews (the large table) ----
    reviews = []
    for _ in range(args.reviews):
        d = fake.date_between(start_date="-5y", end_date="today")
        reviews.append({
            "review_id":   fake.unique.bothify("rev_############"),
            "business_id": random.choice(biz_ids),
            "user_id":     random.choice(user_ids),
            "stars":       random.randint(1, 5),
            "useful":      random.randint(0, 20),
            "funny":       random.randint(0, 10),
            "cool":        random.randint(0, 10),
            "date":        d.strftime("%Y-%m-%d %H:%M:%S"),
            "text":        fake.paragraph(nb_sentences=3),
        })

    # ---- checkins (Yelp packs many timestamps into one comma-separated string) ----
    checkins = []
    for bid in biz_ids:
        n = random.randint(0, 30)
        if n == 0:
            continue
        stamps = []
        for _ in range(n):
            dt = datetime.now() - timedelta(days=random.randint(0, 1500),
                                            hours=random.randint(0, 23))
            stamps.append(dt.strftime("%Y-%m-%d %H:%M:%S"))
        checkins.append({"business_id": bid, "date": ", ".join(sorted(stamps))})

    write_jsonl(os.path.join(args.out, "business.json"), businesses)
    write_jsonl(os.path.join(args.out, "user.json"),     users)
    write_jsonl(os.path.join(args.out, "review.json"),   reviews)
    write_jsonl(os.path.join(args.out, "checkin.json"),  checkins)

    print(f"Wrote {len(businesses)} businesses, {len(users)} users, "
          f"{len(reviews)} reviews, {len(checkins)} checkin records to {args.out}/")


if __name__ == "__main__":
    main()
