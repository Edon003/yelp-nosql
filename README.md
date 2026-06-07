Yelp Relational to NoSQL Migration


This project migrates the Yelp Open Dataset from a normalised PostgreSQL schema
into a denormalised MongoDB document model, validates the result against the
source, and visualises it.

It is deliberately not a "load JSON straight into Mongo" import. The data is
first modelled relationally in PostgreSQL, then migrated into MongoDB with real
transformations along the way - aggregations, embedding, and a tags array built
from a many-to-many join table - and finally checked for any drift against the
source before it is visualised.

The flow is: Yelp JSON files are loaded into PostgreSQL (6 tables), migrated into
MongoDB (2 collections) with computed fields, validated with 6 automated checks,
and then a dashboard with four charts reads exclusively from MongoDB.


What's in the repository


The relational schema lives in sql/schema.sql (six tables with all the
constraints). The ER diagram is in the docs folder (er-diagram.drawio.png).

The Python code is split by pipeline stage. src/load_relational.py loads the
Yelp JSON into PostgreSQL. src/migrate.py migrates PostgreSQL into MongoDB with
the transformations. validation/validate.py compares source against target. And
viz/visualize.py builds the charts and the interactive dashboard. There is also
src/generate_sample.py, which creates a small Yelp-shaped test dataset (over
10,000 reviews) so the whole pipeline can be tested without the full download.

docker-compose.yml brings up both PostgreSQL and MongoDB with one command.


Getting started


First, start the two databases:

    docker compose up -d

This runs PostgreSQL on port 5432 and MongoDB on port 27017.

Next, install the Python dependencies:

    pip install -r requirements.txt

Then get the data. For a quick test without downloading anything, generate a
Yelp-shaped sample:

    python src/generate_sample.py --out data --reviews 12000

For the real thing, download the Yelp Open Dataset from
https://business.yelp.com/data/resources/open-dataset/, unzip it, and place
business.json, user.json, review.json and checkin.json into the data folder.
The code is identical either way, since the file format is the same. (The real
review and user files are several gigabytes; the loader accepts --limit-users
and --limit-reviews so you can load a manageable subset for a demo.)


Running the pipeline

You can run everything at once:

    bash run_pipeline.sh data

This applies the schema, loads the relational data, migrates to MongoDB, runs the
validation checks, and builds the charts. The results land in the output folder.

Or you can run each stage on its own, which is handy for a live walkthrough:

    python src/load_relational.py --data data
    python src/migrate.py
    python validation/validate.py
    python viz/visualize.py


What the migration computes


The migration does more than copy rows across. For each business it builds a
categories array (assembled from the business_categories join table) and a
derived section holding the review count, the average review stars (recomputed,
not the source column), and the check-in count. It also embeds the newest few
reviews directly inside the business document, with each reviewer's name copied
in so reading a business needs no extra lookup. For each user it computes how
many reviews they wrote and the average stars they gave.


Idempotency

Both the loader and the migration use upserts (ON CONFLICT in PostgreSQL,
replace_one with upsert in MongoDB). Running either of them twice in a row does
not duplicate anything and does not crash - the counts stay the same.


Validation

After the migration, the validation script compares the two databases and prints
a pass or fail line for each check. It compares record counts per entity, an MD5
checksum over each business's (review_count, average stars) signature computed
independently on both sides, and two spot-checks that run the equivalent query on
both databases - average rating per city, and the top categories by business
count. The results print to the console and are saved to validation_report.txt.


Troubleshooting

If port 5432 or 27017 is already in use by a PostgreSQL or MongoDB already
installed on your machine, you have two options: stop that local service, or
change the port mapping in docker-compose.yml (for example "5544:5432") and tell
the scripts about the new port before running them, e.g. PG_PORT=5544. Connection
settings are read from environment variables with sensible defaults in
src/config.py, so nothing in the code is hard-wired to a particular machine.