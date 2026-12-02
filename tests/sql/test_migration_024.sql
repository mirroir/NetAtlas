-- ============================================================
-- NETATLAS - AUD039
-- Qualification PostgreSQL de la migration 024
-- Tests T01 a T11
-- ============================================================

BEGIN;

DO $$
BEGIN
    IF current_database() !~
        '^netatlas_migration_check_[0-9a-f]{24}$'
       OR current_user <> 'postgres'
       OR session_user <> 'postgres'
    THEN
        RAISE EXCEPTION 'Base de qualification non autorisee';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'schema_migrations'
          AND column_name = 'checksum_sha256'
          AND data_type = 'text'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'Migration 024 non appliquee';
    END IF;
END;
$$;

-- T01 : empreinte valide.

INSERT INTO public.schema_migrations (
    migration_key,
    file_path,
    checksum_sha256,
    application_mode
)
VALUES (
    '024_lab_aud039',
    'database/024_lab_aud039.sql',
    repeat('d', 64),
    'executed'
);

DO $$
DECLARE
    cas RECORD;
    contrainte TEXT;
    colonne TEXT;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.schema_migrations
        WHERE migration_key = '024_lab_aud039'
          AND checksum_sha256 = repeat('d', 64)
    ) THEN
        RAISE EXCEPTION 'T01 - Empreinte valide non conservee';
    END IF;

    RAISE NOTICE 'OK - T01 - Empreinte valide acceptee';

    FOR cas IN
        SELECT *
        FROM (
            VALUES
                ('T02', repeat('a', 63)),
                ('T03', repeat('a', 65)),
                ('T04', repeat('a', 64) || ' '),
                ('T05', repeat('a', 64) || '  '),
                ('T06', ' ' || repeat('a', 63)),
                ('T07', repeat('A', 64)),
                ('T08', repeat('g', 64)),
                ('T09', NULL::TEXT),
                ('T10', ''::TEXT)
        ) AS scenarios(test, empreinte)
    LOOP
        BEGIN
            INSERT INTO public.schema_migrations (
                migration_key,
                file_path,
                checksum_sha256,
                application_mode
            )
            VALUES (
                '025_lab_aud039',
                'database/025_lab_aud039.sql',
                cas.empreinte,
                'executed'
            );

            RAISE EXCEPTION
                '% - Empreinte invalide acceptee',
                cas.test;

        EXCEPTION
            WHEN check_violation THEN
                GET STACKED DIAGNOSTICS
                    contrainte = CONSTRAINT_NAME;

                IF cas.test = 'T09'
                   OR contrainte IS DISTINCT FROM
                       'schema_migrations_checksum_format'
                THEN
                    RAISE EXCEPTION
                        '% - Contrainte inattendue : %',
                        cas.test,
                        contrainte;
                END IF;

                RAISE NOTICE
                    'OK - % - Empreinte invalide refusee',
                    cas.test;

            WHEN not_null_violation THEN
                GET STACKED DIAGNOSTICS
                    colonne = COLUMN_NAME;

                IF cas.test <> 'T09'
                   OR colonne IS DISTINCT FROM
                       'checksum_sha256'
                THEN
                    RAISE EXCEPTION
                        '% - Colonne inattendue : %',
                        cas.test,
                        colonne;
                END IF;

                RAISE NOTICE
                    'OK - % - Valeur NULL refusee',
                    cas.test;
        END;
    END LOOP;

    -- T11 : modification invalide.

    BEGIN
        UPDATE public.schema_migrations
        SET checksum_sha256 = repeat('d', 64) || ' '
        WHERE migration_key = '024_lab_aud039';

        RAISE EXCEPTION
            'T11 - Modification invalide acceptee';

    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                contrainte = CONSTRAINT_NAME;

            IF contrainte IS DISTINCT FROM
                'schema_migrations_checksum_format'
            THEN
                RAISE EXCEPTION
                    'T11 - Contrainte inattendue : %',
                    contrainte;
            END IF;

            RAISE NOTICE
                'OK - T11 - Modification invalide refusee';
    END;

    IF NOT EXISTS (
        SELECT 1
        FROM public.schema_migrations
        WHERE migration_key = '024_lab_aud039'
          AND checksum_sha256 = repeat('d', 64)
    ) THEN
        RAISE EXCEPTION 'T11 - Empreinte valide alteree';
    END IF;

    IF (
        SELECT count(*)
        FROM public.schema_migrations
    ) <> 4 THEN
        RAISE EXCEPTION 'Nombre de lignes inattendu';
    END IF;

    RAISE NOTICE 'OK - T01 a T11 conformes';
END;
$$;

ROLLBACK;
