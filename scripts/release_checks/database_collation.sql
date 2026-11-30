-- Locale fields were renamed between PostgreSQL 16 and 17.
SELECT md5(jsonb_build_array(d.datlocprovider, d.datcollate, d.datctype,
    COALESCE(to_jsonb(d)->>'datlocale', to_jsonb(d)->>'daticulocale'),
    to_jsonb(d)->>'daticurules', d.datcollversion,
    pg_database_collation_actual_version(d.oid))::text)
FROM pg_catalog.pg_database d WHERE d.datname = current_database();
