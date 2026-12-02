-- ============================================================
-- NETATLAS - AUD039
-- Capture des protections structurelles et des permissions
-- Qualification T14 et T15
-- ============================================================

WITH registre AS (
    SELECT 'public.schema_migrations'::regclass AS oid
),
objets AS (
    SELECT c.oid, c.relname, c.relkind, c.relowner, c.relacl
    FROM pg_catalog.pg_class AS c
    WHERE c.oid = (SELECT oid FROM registre)
       OR c.oid = pg_get_serial_sequence(
           'public.schema_migrations', 'id'
       )::regclass
       OR c.oid IN (
           SELECT indexrelid
           FROM pg_catalog.pg_index
           WHERE indrelid = (SELECT oid FROM registre)
       )
),
structure AS (
    SELECT
        'colonne:' || attname AS cle,
        jsonb_build_object(
            'type', format_type(atttypid, atttypmod),
            'position', attnum,
            'not_null', attnotnull,
            'identity', attidentity,
            'generated', attgenerated,
            'collation', attcollation,
            'default', (
                SELECT pg_get_expr(d.adbin, d.adrelid)
                FROM pg_catalog.pg_attrdef AS d
                WHERE d.adrelid = a.attrelid
                  AND d.adnum = a.attnum
            )
        ) AS valeur
    FROM pg_catalog.pg_attribute AS a
    WHERE attrelid = (SELECT oid FROM registre)
      AND attnum > 0
      AND NOT attisdropped
      AND attname <> 'checksum_sha256'

    UNION ALL

    SELECT
        'contrainte:' || conname,
        jsonb_build_object(
            'definition', pg_get_constraintdef(oid),
            'validee', convalidated,
            'type', contype,
            'deferrable', condeferrable,
            'deferred', condeferred
        )
    FROM pg_catalog.pg_constraint
    WHERE conrelid = (SELECT oid FROM registre)
      AND conname <> 'schema_migrations_checksum_format'

    UNION ALL

    SELECT
        'index:' || indexrelid::regclass::TEXT,
        jsonb_build_object(
            'definition', pg_get_indexdef(indexrelid),
            'valide', indisvalid,
            'unique', indisunique,
            'ready', indisready,
            'primary', indisprimary
        )
    FROM pg_catalog.pg_index
    WHERE indrelid = (SELECT oid FROM registre)

    UNION ALL

    SELECT
        'sequence',
        to_jsonb(s) - 'seqrelid'
    FROM pg_catalog.pg_sequence AS s
    WHERE seqrelid = pg_get_serial_sequence(
        'public.schema_migrations', 'id'
    )::regclass
),
permissions AS (
    SELECT
        'objet:' || relname AS cle,
        jsonb_build_object(
            'type', relkind,
            'proprietaire', relowner,
            'acl', relacl
        ) AS valeur
    FROM objets

    UNION ALL

    SELECT
        'colonne:' || attname,
        jsonb_build_object('acl', attacl)
    FROM pg_catalog.pg_attribute
    WHERE attrelid = (SELECT oid FROM registre)
      AND attnum > 0
      AND NOT attisdropped
)
SELECT
    (
        SELECT encode(
            sha256(
                convert_to(
                    jsonb_object_agg(cle, valeur)::TEXT,
                    'UTF8'
                )
            ),
            'hex'
        )
        FROM structure
    )
    || '|' ||
    (
        SELECT encode(
            sha256(
                convert_to(
                    jsonb_object_agg(cle, valeur)::TEXT,
                    'UTF8'
                )
            ),
            'hex'
        )
        FROM permissions
    );
