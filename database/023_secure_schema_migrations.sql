-- ============================================================
-- NETATLAS - MIGRATION 023
-- Securisation du registre des migrations PostgreSQL
-- ============================================================
--
-- AUD036 : coherence des identifiants, chemins et modes.
-- AUD037 : unicite du numero de migration.
--
-- Conservation des contraintes historiques.
-- Aucune inscription automatique dans le registre.
-- Execution reservee au role d'administration.
-- ============================================================

BEGIN;

ALTER TABLE public.schema_migrations

    ADD CONSTRAINT schema_migrations_key_format
        CHECK (
            migration_key COLLATE "C"
                ~ '^[0-9]{3}_[a-zA-Z0-9_]+$'
        ),

    ADD CONSTRAINT schema_migrations_number_range
        CHECK (
            LEFT(migration_key, 3) COLLATE "C"
                BETWEEN '001' AND '999'
        ),

    ADD CONSTRAINT schema_migrations_no_auxiliary
        CHECK (
            RIGHT(migration_key, 12) COLLATE "C"
                <> '_test_grants'
        ),

    ADD CONSTRAINT schema_migrations_path_consistency
        CHECK (
            file_path COLLATE "C"
                = 'database/' || migration_key || '.sql'
        ),

    ADD CONSTRAINT schema_migrations_mode_consistency
        CHECK (
            (
                LEFT(migration_key, 3) COLLATE "C"
                    BETWEEN '001' AND '022'
                AND application_mode COLLATE "C" = 'baseline'
            )
            OR
            (
                LEFT(migration_key, 3) COLLATE "C"
                    BETWEEN '023' AND '999'
                AND application_mode COLLATE "C" = 'executed'
            )
        );

CREATE UNIQUE INDEX schema_migrations_number_uidx
    ON public.schema_migrations (
        (LEFT(migration_key, 3) COLLATE "C")
    );

COMMIT;
