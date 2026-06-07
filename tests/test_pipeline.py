"""
test_pipeline.py — end-to-end test of migration + validation + visualization
using a real PostgreSQL connection and an in-memory mongomock database
(so it runs without a Mongo daemon).

Run:
    python tests/test_pipeline.py
"""
import os
import sys

import mongomock
import psycopg2

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "validation"))
sys.path.insert(0, os.path.join(ROOT, "viz"))

import config            # noqa: E402
from migrate import migrate   # noqa: E402
import validate          # noqa: E402
import visualize         # noqa: E402


def main():
    pg = psycopg2.connect(**config.pg_params())
    db = mongomock.MongoClient()["yelp"]

    print("Migrating (run 1)...")
    r1 = migrate(pg, db)
    print("Migrating (run 2, idempotency)...")
    r2 = migrate(pg, db)
    assert db.businesses.count_documents({}) == r1["businesses"] == r2["businesses"], \
        "migration is not idempotent for businesses"
    assert db.users.count_documents({}) == r1["users"] == r2["users"], \
        "migration is not idempotent for users"
    print("  idempotency OK")

    print("Validating...")
    ok = validate.main(pg, db)
    assert ok, "validation reported failures"
    print("  validation OK")

    print("Building charts...")
    visualize.main(db)
    print("\nALL TESTS PASSED")
    pg.close()


if __name__ == "__main__":
    main()
