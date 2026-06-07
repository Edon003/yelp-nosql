"""
visualize.py - Stage 4 of the pipeline.

Reads EXCLUSIVELY from MongoDB and produces four charts, each driven by a field
that was DERIVED or DENORMALISED during migration:

   1. Top 10 cities by total review volume      -> derived.review_count
   2. Avg review stars for the MOST COMMON       -> categories[] tags array
      categories (businesses with reviews only)     + derived.avg_review_stars
   3. Distribution of business average ratings  -> derived.avg_review_stars
   4. Check-ins vs reviews (engagement)         -> derived.checkin_count vs
                                                   derived.review_count

Outputs: output/*.png (for the report) and output/dashboard.html (interactive).

Usage:
    python viz/visualize.py
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from pymongo import MongoClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import config  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "output")
os.makedirs(OUT, exist_ok=True)


def cities_by_reviews(db, limit=10):
    pipe = [
        {"$group": {"_id": "$city", "reviews": {"$sum": "$derived.review_count"}}},
        {"$sort": {"reviews": -1}}, {"$limit": limit},
    ]
    rows = list(db.businesses.aggregate(pipe))
    return [r["_id"] for r in rows], [r["reviews"] for r in rows]


def rating_by_common_category(db, limit=12):
    """Avg stars for the most COMMON categories.

    Only businesses that actually have reviews (review_count > 0) are counted.
    Many businesses have 0 reviews (avg_review_stars = 0); including them would
    drag the average toward 0. We $match review_count > 0 first so averages are
    real (~3.5-4.0).
    """
    pipe = [
        {"$match": {"derived.review_count": {"$gt": 0}}},
        {"$unwind": "$categories"},
        {"$group": {"_id": "$categories",
                    "n": {"$sum": 1},
                    "avg": {"$avg": "$derived.avg_review_stars"}}},
        {"$sort": {"n": -1}},
        {"$limit": limit},
    ]
    rows = list(db.businesses.aggregate(pipe))
    return [r["_id"] for r in rows], [round(r["avg"], 2) for r in rows]


def rating_distribution(db):
    return [d["derived"]["avg_review_stars"]
            for d in db.businesses.find({}, {"derived": 1})
            if d["derived"]["review_count"] > 0]


def engagement(db):
    xs, ys = [], []
    for d in db.businesses.find({}, {"derived": 1}):
        xs.append(d["derived"]["review_count"])
        ys.append(d["derived"]["checkin_count"])
    return xs, ys


def make_pngs(db):
    c_lbl, c_val = cities_by_reviews(db)
    plt.figure(figsize=(9, 5))
    plt.barh(c_lbl[::-1], c_val[::-1], color="#c41200")
    plt.title("Top 10 Cities by Total Review Volume (derived.review_count)")
    plt.xlabel("Total reviews"); plt.tight_layout()
    plt.savefig(f"{OUT}/01_cities_by_reviews.png", dpi=120); plt.close()

    k_lbl, k_val = rating_by_common_category(db)
    plt.figure(figsize=(9, 5))
    plt.bar(k_lbl, k_val, color="#1f77b4")
    plt.title("Avg Review Stars for Most Common Categories (categories[] + derived avg)")
    plt.ylabel("Avg stars"); plt.xticks(rotation=45, ha="right"); plt.ylim(0, 5)
    plt.tight_layout(); plt.savefig(f"{OUT}/02_rating_by_category.png", dpi=120); plt.close()

    dist = rating_distribution(db)
    plt.figure(figsize=(9, 5))
    plt.hist(dist, bins=20, color="#2ca02c", edgecolor="white")
    plt.title("Distribution of Business Average Ratings (derived.avg_review_stars)")
    plt.xlabel("Average review stars"); plt.ylabel("Number of businesses")
    plt.tight_layout(); plt.savefig(f"{OUT}/03_rating_distribution.png", dpi=120); plt.close()

    xs, ys = engagement(db)
    plt.figure(figsize=(9, 5))
    plt.scatter(xs, ys, alpha=0.6, color="#9467bd")
    plt.title("Check-ins vs Reviews per Business (both derived)")
    plt.xlabel("derived.review_count"); plt.ylabel("derived.checkin_count")
    plt.tight_layout(); plt.savefig(f"{OUT}/04_engagement.png", dpi=120); plt.close()
    print(f"Wrote 4 PNG charts to {OUT}/")


def make_dashboard(db):
    c_lbl, c_val = cities_by_reviews(db)
    k_lbl, k_val = rating_by_common_category(db)
    dist = rating_distribution(db)
    xs, ys = engagement(db)

    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=("Top Cities by Review Volume", "Avg Stars by Common Category",
                        "Rating Distribution", "Check-ins vs Reviews"))
    fig.add_trace(go.Bar(x=c_val, y=c_lbl, orientation="h", marker_color="#c41200"), 1, 1)
    fig.add_trace(go.Bar(x=k_lbl, y=k_val, marker_color="#1f77b4"), 1, 2)
    fig.update_yaxes(range=[0, 5], row=1, col=2)
    fig.add_trace(go.Histogram(x=dist, nbinsx=20, marker_color="#2ca02c"), 2, 1)
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="markers",
                             marker=dict(color="#9467bd", opacity=0.6)), 2, 2)
    fig.update_layout(height=800, showlegend=False,
                      title_text="Yelp NoSQL Dashboard - built from migrated MongoDB data")
    path = f"{OUT}/dashboard.html"
    fig.write_html(path)
    print(f"Wrote interactive dashboard to {path}")


def main(db=None):
    if db is None:
        db = MongoClient(config.mongo_uri())[config.mongo_db_name()]
    make_pngs(db)
    make_dashboard(db)


if __name__ == "__main__":
    main()
