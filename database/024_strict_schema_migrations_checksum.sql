-- ============================================================
-- NETATLAS - MIGRATION 024
-- Validation stricte des empreintes SHA-256
-- ============================================================
--
-- AUD039 : suppression de la normalisation implicite CHAR(64).
-- Alignement des validations PostgreSQL et Python.
-- Conservation des empreintes historiques existantes.
-- Conservation de la contrainte NOT NULL.
-- Aucune inscription automatique dans le registre.
--
-- Execution reservee au role d'administration.
-- ============================================================

BEGIN;

ALTER TABLE public.schema_migrations
    DROP CONSTRAINT schema_migrations_checksum_format;

ALTER TABLE public.schema_migrations
    ALTER COLUMN checksum_sha256 TYPE TEXT
    USING checksum_sha256::TEXT;

ALTER TABLE public.schema_migrations
    ADD CONSTRAINT schema_migrations_checksum_format
        CHECK (
            LENGTH(checksum_sha256) = 64
            AND checksum_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'
        );

COMMIT;
