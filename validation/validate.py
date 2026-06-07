"""
validate.py — Stage 3 of the pipeline.

Runs automated checks AFTER migration and reports any drift between the
PostgreSQL source and the MongoDB target. Three classes of check, as required:

  1. RECORD COUNTS per entity (businesses, users, total reviews).
  2. HASH / CHECKSUM comparison on key fields of the large table: a per-business
     signature (id, review_count, avg_stars) is hashed on both sides and the
     two MD5 digests must match.
  3. SPOT-CHECK queries that run the equivalent aggregation on both databases
     and compare results (avg rating per city; business count per category).

Output: a pass/fail table on the console plus validation_report.txt.

Usage:
    python validation/validate.py
"""
import hashlib
import os
import sys

import psycopg2
import psycopg2.extras
from pymongo import MongoClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import config  # noqa: E402

RESULTS = []


def record(name, passed, detail=""):
    RESULTS.append((name, passed, detail))
    print(f"[{'PASS' if passed else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


# ---------- 1. counts ----------
def check_counts(pg, db):
    cur = pg.cursor()
    cur.execute("SELECT count(*) FROM businesses"); pg_biz = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM users");      pg_usr = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM reviews");    pg_rev = cur.fetchone()[0]

    m_biz = db.businesses.count_documents({})
    m_usr = db.users.count_documents({})
    # reviews live as an aggregate inside each business document
    m_rev = sum(d["derived"]["review_count"] for d in
                db.businesses.find({}, {"derived.review_count": 1}))

    record("count.businesses", pg_biz == m_biz, f"pg={pg_biz} mongo={m_biz}")
    record("count.users",      pg_usr == m_usr, f"pg={pg_usr} mongo={m_usr}")
    record("count.reviews",    pg_rev == m_rev, f"pg={pg_rev} mongo(sum)={m_rev}")


# ---------- 2. hash / checksum on the large table ----------
def _digest(pairs):
    """MD5 over 'id:count:avg' lines sorted by id."""
    h = hashlib.md5()
    for bid, cnt, avg in sorted(pairs):
        h.update(f"{bid}:{cnt}:{avg:.2f}\n".encode())
    return h.hexdigest()

def check_review_hash(pg, db):
    cur = pg.cursor()
    # Cast AVG to numeric(3,2) exactly as migrate.py does, so the checksum
    # validates faithful transfer rather than flagging a rounding artefact.
    cur.execute("""
        SELECT b.business_id, COUNT(r.review_id),
               COALESCE(AVG(r.stars)::numeric(3,2), 0)::float
        FROM businesses b LEFT JOIN reviews r USING (business_id)
        GROUP BY b.business_id
    """)
    pg_pairs = [(r[0], r[1], r[2]) for r in cur.fetchall()]

    m_pairs = [(d["_id"], d["derived"]["review_count"], d["derived"]["avg_review_stars"])
               for d in db.businesses.find(
                   {}, {"derived.review_count": 1, "derived.avg_review_stars": 1})]

    pg_h, m_h = _digest(pg_pairs), _digest(m_pairs)
    record("hash.reviews_per_business", pg_h == m_h, f"{pg_h[:8]} vs {m_h[:8]}")


# ---------- 3. spot checks ----------
def check_avg_rating_per_city(pg, db):
    cur = pg.cursor()
    cur.execute("""
        SELECT b.city, ROUND(AVG(r.stars)::numeric, 3) avg_stars
        FROM businesses b JOIN reviews r USING (business_id)
        GROUP BY b.city ORDER BY b.city
    """)
    pg_map = {c: float(a) for c, a in cur.fetchall()}

    # Mongo equivalent: weight each business' avg by its review_count per city.
    m_map = {}
    for d in db.businesses.find({}, {"city": 1, "derived": 1}):
        n = d["derived"]["review_count"]
        if n == 0:
            continue
        city = d["city"]
        s, c = m_map.get(city, (0.0, 0))
        m_map[city] = (s + d["derived"]["avg_review_stars"] * n, c + n)
    m_map = {city: round(s / c, 3) for city, (s, c) in m_map.items()}

    mism = [city for city in pg_map
            if abs(pg_map[city] - m_map.get(city, -1)) > 0.01]
    record("spotcheck.avg_rating_per_city", not mism,
           "all cities match" if not mism else f"mismatch: {mism[:3]}")


def check_top_categories(pg, db):
    cur = pg.cursor()
    cur.execute("""
        SELECT c.name, COUNT(*) n
        FROM business_categories bc JOIN categories c USING (category_id)
        GROUP BY c.name ORDER BY n DESC, c.name LIMIT 5
    """)
    pg_top = [(n, cnt) for n, cnt in cur.fetchall()]

    pipeline = [
        {"$unwind": "$categories"},
        {"$group": {"_id": "$categories", "n": {"$sum": 1}}},
        {"$sort": {"n": -1, "_id": 1}},
        {"$limit": 5},
    ]
    m_top = [(r["_id"], r["n"]) for r in db.businesses.aggregate(pipeline)]
    record("spotcheck.top_categories", pg_top == m_top,
           f"pg={pg_top[:2]} mongo={m_top[:2]}")


def main(pg=None, db=None):
    own = pg is None
    if own:
        pg = psycopg2.connect(**config.pg_params())
        db = MongoClient(config.mongo_uri())[config.mongo_db_name()]
    try:
        print("Running validation checks...\n")
        check_counts(pg, db)
        check_review_hash(pg, db)
        check_avg_rating_per_city(pg, db)
        check_top_categories(pg, db)

        passed = sum(1 for _, p, _ in RESULTS if p)
        summary = f"\n{passed}/{len(RESULTS)} checks passed"
        print(summary)
        with open("validation_report.txt", "w") as f:
            for name, p, detail in RESULTS:
                f.write(f"[{'PASS' if p else 'FAIL'}] {name}  {detail}\n")
            f.write(summary.strip() + "\n")
        return passed == len(RESULTS)
    finally:
        if own:
            pg.close()


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
