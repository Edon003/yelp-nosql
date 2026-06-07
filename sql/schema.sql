-- ============================================================================
-- schema.sql  —  Relational source schema for the Yelp -> NoSQL migration
-- Target RDBMS: PostgreSQL 14+
--
-- Design notes
-- ------------
-- The Yelp Open Dataset ships as denormalised JSON. Here we normalise it into
-- 6 joinable tables so the project actually performs a relational -> NoSQL
-- migration (not a JSON-straight-into-Mongo import).
--
-- Relationships / cardinalities:
--   users      1 ---- *  reviews   *  ---- 1 businesses   (a review belongs to
--                                                          one user + one business)
--   businesses *  ---- *  categories  (many-to-many via business_categories)
--   businesses 1 ---- *  checkins
--
-- Integrity constraints required by the brief are all present:
--   PRIMARY KEY      -> every table
--   FOREIGN KEY      -> reviews, business_categories, checkins
--   NOT NULL         -> business names, category names, review/business links
--   UNIQUE           -> categories.name
--   CHECK            -> stars must be between 1 and 5 (reviews) / 0 and 5 (avg)
-- ============================================================================

-- Run twice safely: drop in dependency order first.
DROP TABLE IF EXISTS checkins            CASCADE;
DROP TABLE IF EXISTS business_categories CASCADE;
DROP TABLE IF EXISTS reviews             CASCADE;
DROP TABLE IF EXISTS categories          CASCADE;
DROP TABLE IF EXISTS users               CASCADE;
DROP TABLE IF EXISTS businesses          CASCADE;

-- ---------------------------------------------------------------------------
-- businesses : one row per Yelp business
-- ---------------------------------------------------------------------------
CREATE TABLE businesses (
    business_id   VARCHAR(32)  PRIMARY KEY,
    name          TEXT         NOT NULL,
    address       TEXT,
    city          VARCHAR(120),
    state         VARCHAR(10),
    postal_code   VARCHAR(20),
    latitude      DOUBLE PRECISION,
    longitude     DOUBLE PRECISION,
    stars         NUMERIC(2,1) CHECK (stars >= 0 AND stars <= 5),  -- source avg rating
    review_count  INTEGER      DEFAULT 0 CHECK (review_count >= 0),
    is_open       SMALLINT     DEFAULT 1 CHECK (is_open IN (0, 1))
);

-- ---------------------------------------------------------------------------
-- users : one row per Yelp user
-- ---------------------------------------------------------------------------
CREATE TABLE users (
    user_id        VARCHAR(32) PRIMARY KEY,
    name           TEXT        NOT NULL,
    yelping_since  DATE,
    review_count   INTEGER     DEFAULT 0 CHECK (review_count >= 0),
    fans           INTEGER     DEFAULT 0 CHECK (fans >= 0),
    average_stars  NUMERIC(3,2) CHECK (average_stars >= 0 AND average_stars <= 5)
);

-- ---------------------------------------------------------------------------
-- categories : the deduplicated set of category labels (e.g. "Mexican")
-- Yelp stores these as a comma-separated string on each business; we split
-- them out so we get a real many-to-many relationship to migrate later.
-- ---------------------------------------------------------------------------
CREATE TABLE categories (
    category_id  SERIAL PRIMARY KEY,
    name         VARCHAR(120) NOT NULL UNIQUE          -- UNIQUE constraint
);

-- ---------------------------------------------------------------------------
-- reviews : the large fact table (>= 10,000 rows in the real dataset)
-- ---------------------------------------------------------------------------
CREATE TABLE reviews (
    review_id    VARCHAR(32) PRIMARY KEY,
    business_id  VARCHAR(32) NOT NULL REFERENCES businesses(business_id),
    user_id      VARCHAR(32) NOT NULL REFERENCES users(user_id),
    stars        SMALLINT    NOT NULL CHECK (stars BETWEEN 1 AND 5),  -- CHECK constraint
    useful       INTEGER     DEFAULT 0,
    funny        INTEGER     DEFAULT 0,
    cool         INTEGER     DEFAULT 0,
    review_date  DATE,
    body         TEXT
);

-- ---------------------------------------------------------------------------
-- business_categories : junction table resolving the M:N relationship
-- ---------------------------------------------------------------------------
CREATE TABLE business_categories (
    business_id  VARCHAR(32) NOT NULL REFERENCES businesses(business_id),
    category_id  INTEGER     NOT NULL REFERENCES categories(category_id),
    PRIMARY KEY (business_id, category_id)            -- composite PK
);

-- ---------------------------------------------------------------------------
-- checkins : one row per individual check-in timestamp for a business
-- ---------------------------------------------------------------------------
CREATE TABLE checkins (
    checkin_id   BIGSERIAL PRIMARY KEY,
    business_id  VARCHAR(32) NOT NULL REFERENCES businesses(business_id),
    checkin_ts   TIMESTAMP
);

-- Indexes that speed up the joins the migration performs.
CREATE INDEX idx_reviews_business   ON reviews(business_id);
CREATE INDEX idx_reviews_user       ON reviews(user_id);
CREATE INDEX idx_bizcat_business    ON business_categories(business_id);
CREATE INDEX idx_checkins_business  ON checkins(business_id);
