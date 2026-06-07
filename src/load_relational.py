"""
load_relational.py — Stage 1 of the pipeline (FAST / CAPPED version).

Loads the Yelp JSON files into PostgreSQL, but designed for the FULL real
dataset: it streams the huge files instead of reading them into memory, inserts
in large pages, commits as it goes, and supports row limits so the demo loads in
a couple of minutes.

  * Businesses + categories: loaded fully (~150k, small file).
  * Users: first --limit-users rows (default 200,000).
  * Reviews: first --limit-reviews rows (default 500,000). Reviews whose
    user/business isn't loaded, or that fail the 1–5 CHECK, are skipped + counted.
  * Idempotent (ON CONFLICT). Commits per batch so progress is visible.

Usage:
    python src/load_relational.py --data data
    python src/load_relational.py --data data --limit-users 300000 --limit-reviews 800000
"""
import argparse
import json
import os
import sys

import psycopg2
from psycopg2.extras import execute_values

sys.path.insert(0, os.path.dirname(__file__))
import config  # noqa: E402

PAGE = 1000        # rows per server round-trip (much faster than the default 100)
BATCH = 20000      # rows buffered in Python before a flush+commit


def stream_jsonl(path, limit=None):
    """Yield parsed objects one line at a time; stop after `limit` lines."""
    if not os.path.exists(path):
        print(f"  ! {path} not found, skipping")
        return
    n = 0
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                yield json.loads(ln)
            except json.JSONDecodeError:
                print(f"  ! skipping malformed line in {os.path.basename(path)}")
                continue
            n += 1
            if limit and n >= limit:
                break


def load_businesses(conn, cur, data_dir):
    rows, cat_links, cat_names = [], [], set()
    for b in stream_jsonl(os.path.join(data_dir, "business.json")):
        rows.append((
            b["business_id"], b.get("name") or "(unknown)", b.get("address"),
            b.get("city"), b.get("state"), b.get("postal_code"),
            b.get("latitude"), b.get("longitude"), b.get("stars"),
            b.get("review_count", 0), b.get("is_open", 1),
        ))
        for c in [x.strip() for x in (b.get("categories") or "").split(",") if x.strip()]:
            cat_names.add(c)
            cat_links.append((b["business_id"], c))

    execute_values(cur, """
        INSERT INTO businesses
            (business_id,name,address,city,state,postal_code,
             latitude,longitude,stars,review_count,is_open)
        VALUES %s
        ON CONFLICT (business_id) DO UPDATE SET
            name=EXCLUDED.name, stars=EXCLUDED.stars,
            review_count=EXCLUDED.review_count, is_open=EXCLUDED.is_open
    """, rows, page_size=PAGE)
    conn.commit()

    execute_values(cur,
        "INSERT INTO categories (name) VALUES %s ON CONFLICT (name) DO NOTHING",
        [(n,) for n in cat_names], page_size=PAGE)
    conn.commit()
    cur.execute("SELECT category_id, name FROM categories")
    cat_id = {name: cid for cid, name in cur.fetchall()}

    execute_values(cur, """
        INSERT INTO business_categories (business_id, category_id)
        VALUES %s ON CONFLICT DO NOTHING
    """, [(bid, cat_id[name]) for bid, name in cat_links], page_size=PAGE)
    conn.commit()
    print(f"  businesses={len(rows)} categories={len(cat_names)} links={len(cat_links)}")
    return len(rows)


def load_users(conn, cur, data_dir, limit):
    buf, total = [], 0

    def flush():
        nonlocal buf
        if buf:
            execute_values(cur, """
                INSERT INTO users
                    (user_id,name,yelping_since,review_count,fans,average_stars)
                VALUES %s
                ON CONFLICT (user_id) DO UPDATE SET name=EXCLUDED.name
            """, buf, page_size=PAGE)
            conn.commit()
            buf = []

    for u in stream_jsonl(os.path.join(data_dir, "user.json"), limit=limit):
        buf.append((
            u["user_id"], u.get("name") or "(unknown)",
            (u.get("yelping_since") or None),
            u.get("review_count", 0), u.get("fans", 0), u.get("average_stars"),
        ))
        total += 1
        if len(buf) >= BATCH:
            flush()
            print(f"  users loaded: {total}", end="\r")
    flush()
    print(f"  users={total}            ")
    return total


def load_reviews(conn, cur, data_dir, limit):
    cur.execute("SELECT business_id FROM businesses"); biz = {r[0] for r in cur.fetchall()}
    cur.execute("SELECT user_id FROM users");          usr = {r[0] for r in cur.fetchall()}
    buf, total, skipped = [], 0, 0

    def flush():
        nonlocal buf
        if buf:
            execute_values(cur, """
                INSERT INTO reviews
                    (review_id,business_id,user_id,stars,useful,funny,cool,review_date,body)
                VALUES %s ON CONFLICT (review_id) DO NOTHING
            """, buf, page_size=PAGE)
            conn.commit()
            buf = []

    for r in stream_jsonl(os.path.join(data_dir, "review.json"), limit=limit):
        if r.get("business_id") not in biz or r.get("user_id") not in usr:
            skipped += 1
            continue
        stars = r.get("stars")
        if stars is None or not (1 <= stars <= 5):
            skipped += 1
            continue
        buf.append((
            r["review_id"], r["business_id"], r["user_id"], int(stars),
            r.get("useful", 0), r.get("funny", 0), r.get("cool", 0),
            (r.get("date") or None), r.get("text"),
        ))
        total += 1
        if len(buf) >= BATCH:
            flush()
            print(f"  reviews kept: {total} (skipped {skipped})", end="\r")
    flush()
    print(f"  reviews={total} (skipped {skipped} for missing user/business or bad stars)")
    return total


def load_checkins(conn, cur, data_dir):
    cur.execute("SELECT business_id FROM businesses"); biz = {r[0] for r in cur.fetchall()}
    cur.execute("TRUNCATE checkins"); conn.commit()
    buf, total = [], 0

    def flush():
        nonlocal buf
        if buf:
            execute_values(cur,
                "INSERT INTO checkins (business_id, checkin_ts) VALUES %s",
                buf, page_size=PAGE)
            conn.commit()
            buf = []

    for c in stream_jsonl(os.path.join(data_dir, "checkin.json")):
        bid = c.get("business_id")
        if bid not in biz:
            continue
        for ts in [x.strip() for x in (c.get("date") or "").split(",") if x.strip()]:
            buf.append((bid, ts)); total += 1
            if len(buf) >= BATCH:
                flush()
    flush()
    print(f"  checkins={total}")
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--limit-users", type=int, default=200000)
    ap.add_argument("--limit-reviews", type=int, default=500000)
    args = ap.parse_args()

    conn = psycopg2.connect(**config.pg_params())
    cur = conn.cursor()
    try:
        print("Loading businesses + categories ...");  load_businesses(conn, cur, args.data)
        print("Loading users ...");                    load_users(conn, cur, args.data, args.limit_users)
        print("Loading reviews ...");                  nr = load_reviews(conn, cur, args.data, args.limit_reviews)
        print("Loading checkins ...");                 load_checkins(conn, cur, args.data)
        print("\nDone.")
        if nr < 10000:
            print(f"  WARNING: only {nr} reviews loaded — raise --limit-reviews.")
    finally:
        cur.close(); conn.close()


if __name__ == "__main__":
    main()
