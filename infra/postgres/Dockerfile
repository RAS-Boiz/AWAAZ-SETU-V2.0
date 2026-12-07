# Postgres 16 with PostGIS and pgvector from day 1, so the database image never changes later.
# Based on the official pgvector image (current Debian) + PostGIS from the PGDG apt repo.
# (postgis/postgis:16-3.x images are on Debian bullseye, whose PGDG repo has been archived.)
# The extensions themselves are created by the first Alembic migration.
FROM pgvector/pgvector:pg16
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-16-postgis-3 \
    && rm -rf /var/lib/apt/lists/*
