"""
migrate.py — Stage 2 of the pipeline (FAST / BULK version).

PostgreSQL -> MongoDB. Same transformations as before (categories tags array,
derived counts/averages, embedded recent reviews with denormalised user name),
but writes documents in BULK batches instead of one-at-a-time, so 150k+
businesses migrate in well under a minute instead of doing 150k round-trips.

  DERIVED / AGGREGATED FIELDS (unchanged)
    business.categories            -> tags array from the M:N junction table
    business.derived.review_count  -> COUNT of reviews
    business.derived.avg_review_stars -> AVG of review stars
    business.derived.checkin_count -> COUNT of check-ins
    business.recent_reviews        -> newest N reviews embedded (with user_name)
    user.derived.reviews_written / avg_stars_given

  IDEMPOTENT: bulk ReplaceOne(upsert=True) keyed on _id — re-running overwrites,
  never duplicates.
  ERROR HANDLING: per-row transform errors are logged + skipped; bulk write
  errors are caught and logged.

Usage:
    python src/migrate.py
"""
import logging
import os
import sys
from datetime import datetime, date
from decimal import Decimal

import psycopg2
import psycopg2.extras
from pymongo import MongoClient, ReplaceOne
from pymongo.errors import PyMongoError

sys.path.insert(0, os.path.dirname(__file__))
import config  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("migration.log"), logging.StreamHandler()],
)
log = logging.getLogger("migrate")

MONGO_BATCH = 2000          # documents per bulk write
EMBED = config.EMBED_RECENT_REVIEWS


def _safe(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def _flush(coll, ops):
    """Execute a batch of bulk write ops, logging any failure."""
    if not ops:
        return 0
    try:
        coll.bulk_write(ops, ordered=False)
        return len(ops)
    except PyMongoError as e:
        log.error("Bulk write failed for %d ops: %s", len(ops), e)
        return 0


def migrate(pg_conn, mongo_db):
    cur = pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    sscur = pg_conn.cursor(name="stream", cursor_factory=psycopg2.extras.RealDictCursor)
    sscur.itersize = 5000

    log.info("Aggregating reviews per business ...")
    cur.execute("""
        SELECT business_id, COUNT(*) AS n, AVG(stars)::numeric(3,2) AS avg_stars
        FROM reviews GROUP BY business_id
    """)
    rev_agg = {r["business_id"]: (r["n"], float(r["avg_stars"])) for r in cur.fetchall()}

    log.info("Aggregating checkins per business ...")
    cur.execute("SELECT business_id, COUNT(*) AS n FROM checkins GROUP BY business_id")
    chk_agg = {r["business_id"]: r["n"] for r in cur.fetchall()}

    log.info("Building category arrays ...")
    cur.execute("""
        SELECT bc.business_id, array_agg(c.name ORDER BY c.name) AS cats
        FROM business_categories bc JOIN categories c USING (category_id)
        GROUP BY bc.business_id
    """)
    cat_agg = {r["business_id"]: r["cats"] for r in cur.fetchall()}

    log.info("Collecting recent reviews per business ...")
    cur.execute(f"""
        SELECT business_id, user_id, user_name, stars, review_date, body FROM (
            SELECT r.business_id, r.user_id, u.name AS user_name, r.stars,
                   r.review_date, r.body,
                   ROW_NUMBER() OVER (PARTITION BY r.business_id
                                      ORDER BY r.review_date DESC NULLS LAST) AS rn
            FROM reviews r JOIN users u USING (user_id)
        ) s WHERE rn <= {EMBED}
    """)
    recent = {}
    for r in cur.fetchall():
        recent.setdefault(r["business_id"], []).append({
            "user_id": r["user_id"], "user_name": r["user_name"],
            "stars": r["stars"], "date": _safe(r["review_date"]),
            "text_excerpt": (r["body"] or "")[:200],
        })

    log.info("Writing business documents (bulk) ...")
    sscur.execute("SELECT * FROM businesses")
    ops, n_biz, fail = [], 0, 0
    for b in sscur:
        try:
            bid = b["business_id"]
            n, avg = rev_agg.get(bid, (0, 0.0))
            doc = {
                "_id": bid, "name": b["name"], "address": b["address"],
                "city": b["city"], "state": b["state"], "postal_code": b["postal_code"],
                "location": {"lat": _safe(b["latitude"]), "lng": _safe(b["longitude"])},
                "stars_source": _safe(b["stars"]), "is_open": bool(b["is_open"]),
                "categories": cat_agg.get(bid, []),
                "derived": {"review_count": n, "avg_review_stars": avg,
                            "checkin_count": chk_agg.get(bid, 0)},
                "recent_reviews": recent.get(bid, []),
            }
            ops.append(ReplaceOne({"_id": bid}, doc, upsert=True))
            if len(ops) >= MONGO_BATCH:
                n_biz += _flush(mongo_db.businesses, ops); ops = []
                print(f"  businesses written: {n_biz}", end="\r")
        except Exception as e:
            fail += 1; log.error("business %s failed: %s", b.get("business_id"), e)
    n_biz += _flush(mongo_db.businesses, ops); ops = []
    print(f"  businesses written: {n_biz}        ")

    log.info("Writing user documents (bulk) ...")
    cur.execute("""
        SELECT u.user_id, u.name, u.yelping_since, u.fans, u.average_stars,
               COUNT(r.review_id) AS written, AVG(r.stars)::numeric(3,2) AS avg_given
        FROM users u LEFT JOIN reviews r USING (user_id)
        GROUP BY u.user_id
    """)
    n_usr = 0
    for u in cur:
        doc = {
            "_id": u["user_id"], "name": u["name"],
            "yelping_since": _safe(u["yelping_since"]), "fans": u["fans"],
            "average_stars_source": _safe(u["average_stars"]),
            "derived": {"reviews_written": u["written"],
                        "avg_stars_given": float(u["avg_given"]) if u["avg_given"] else 0.0},
        }
        ops.append(ReplaceOne({"_id": u["user_id"]}, doc, upsert=True))
        if len(ops) >= MONGO_BATCH:
            n_usr += _flush(mongo_db.users, ops); ops = []
            print(f"  users written: {n_usr}", end="\r")
    n_usr += _flush(mongo_db.users, ops); ops = []
    print(f"  users written: {n_usr}        ")

    mongo_db.businesses.create_index("city")
    mongo_db.businesses.create_index("categories")
    log.info("Migration complete: businesses=%d (fail=%d) users=%d", n_biz, fail, n_usr)
    return {"businesses": n_biz, "users": n_usr}


def main():
    pg = psycopg2.connect(**config.pg_params())
    mc = MongoClient(config.mongo_uri())
    try:
        migrate(pg, mc[config.mongo_db_name()])
    finally:
        pg.close(); mc.close()


if __name__ == "__main__":
    main()
