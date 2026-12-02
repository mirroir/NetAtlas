-- ============================================================
-- NETATLAS - AUD039
-- Qualification des permissions PostgreSQL
-- Controles S01 a S06
-- ============================================================

BEGIN READ ONLY;

DO $$
DECLARE
    registre OID;
    sequence_id OID;
    administrateur OID;
    role_audite RECORD;
    role_cible RECORD;
    privilege TEXT;
    nombre_roles INTEGER := 0;
BEGIN
    IF current_database() !~
        '^netatlas_migration_check_[0-9a-f]{24}$'
       OR current_user <> 'postgres'
       OR session_user <> 'postgres'
    THEN
        RAISE EXCEPTION 'Base de qualification non autorisee';
    END IF;

    registre := 'public.schema_migrations'::regclass;

    sequence_id := pg_get_serial_sequence(
        'public.schema_migrations', 'id'
    )::regclass;

    SELECT oid INTO STRICT administrateur
    FROM pg_catalog.pg_roles
    WHERE rolname = 'postgres';

    -- S01 : proprietaires des objets.

    IF sequence_id IS NULL THEN
        RAISE EXCEPTION 'S01 - Sequence absente';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_catalog.pg_class
        WHERE oid IN (registre, sequence_id)
           OR oid IN (
               SELECT indexrelid
               FROM pg_catalog.pg_index
               WHERE indrelid = registre
           )
    ) <> 5 THEN
        RAISE EXCEPTION 'S01 - Nombre objets inattendu';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class
        WHERE (
            oid IN (registre, sequence_id)
            OR oid IN (
                SELECT indexrelid
                FROM pg_catalog.pg_index
                WHERE indrelid = registre
            )
        )
        AND relowner <> administrateur
    ) THEN
        RAISE EXCEPTION 'S01 - Proprietaire non autorise';
    END IF;

    RAISE NOTICE 'OK - S01 - Proprietaires conformes';

    -- Verification des roles communs LOCAL et CI.

    IF (
        SELECT count(*)
        FROM pg_catalog.pg_roles
        WHERE rolname IN (
            'netatlas_ci_user',
            'netatlas_test_user',
            'netatlas-recovery'
        )
    ) <> 3 THEN
        RAISE EXCEPTION 'Roles obligatoires absents';
    END IF;

    -- S02 et S03 : privileges effectifs.

    FOR role_audite IN
        SELECT oid, rolname
        FROM pg_catalog.pg_roles
        WHERE starts_with(rolname, 'netatlas')
        ORDER BY rolname
    LOOP
        nombre_roles := nombre_roles + 1;

        FOREACH privilege IN ARRAY ARRAY[
            'SELECT',
            'INSERT',
            'UPDATE',
            'DELETE',
            'TRUNCATE',
            'REFERENCES',
            'TRIGGER',
            'MAINTAIN'
        ]
        LOOP
            IF has_table_privilege(
                role_audite.oid,
                registre,
                privilege
            ) THEN
                RAISE EXCEPTION
                    'S02 - Role % : privilege table %',
                    role_audite.rolname,
                    privilege;
            END IF;
        END LOOP;

        FOREACH privilege IN ARRAY ARRAY[
            'USAGE',
            'SELECT',
            'UPDATE'
        ]
        LOOP
            IF has_sequence_privilege(
                role_audite.oid,
                sequence_id,
                privilege
            ) THEN
                RAISE EXCEPTION
                    'S03 - Role % : privilege sequence %',
                    role_audite.rolname,
                    privilege;
            END IF;
        END LOOP;
    END LOOP;

    RAISE NOTICE
        'OK - S02 - Privileges table refuses pour % roles',
        nombre_roles;

    RAISE NOTICE
        'OK - S03 - Privileges sequence refuses pour % roles',
        nombre_roles;

    -- S04 : absence de privileges PUBLIC.

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class AS c
        CROSS JOIN LATERAL aclexplode(
            COALESCE(
                c.relacl,
                acldefault(
                    CASE
                        WHEN c.relkind = 'S' THEN 's'
                        ELSE 'r'
                    END::"char",
                    c.relowner
                )
            )
        ) AS acl
        WHERE c.oid IN (registre, sequence_id)
          AND acl.grantee = 0
    ) THEN
        RAISE EXCEPTION 'S04 - Privilege PUBLIC detecte';
    END IF;

    RAISE NOTICE 'OK - S04 - Aucun privilege PUBLIC';

    -- S05 : absence de privileges sur les colonnes.

    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_attribute AS a
        CROSS JOIN LATERAL aclexplode(a.attacl) AS acl
        WHERE a.attrelid = registre
          AND a.attnum > 0
          AND NOT a.attisdropped
          AND acl.grantee <> administrateur
    ) THEN
        RAISE EXCEPTION 'S05 - Privilege colonne detecte';
    END IF;

    RAISE NOTICE 'OK - S05 - Colonnes protegees';

    -- S06 : privileges directs et indirects.

    FOR role_audite IN
        SELECT *
        FROM pg_catalog.pg_roles
        WHERE starts_with(rolname, 'netatlas')
        ORDER BY rolname
    LOOP
        IF role_audite.rolsuper
           OR role_audite.rolcreaterole
           OR role_audite.rolcreatedb
           OR role_audite.rolreplication
           OR role_audite.rolbypassrls
        THEN
            RAISE EXCEPTION
                'S06 - Role directement privilegie : %',
                role_audite.rolname;
        END IF;

        FOR role_cible IN
            SELECT oid, rolname
            FROM pg_catalog.pg_roles
            WHERE rolsuper
               OR rolcreaterole
               OR rolcreatedb
               OR rolreplication
               OR rolbypassrls
               OR rolname IN (
                   'pg_read_all_data',
                   'pg_write_all_data',
                   'pg_read_server_files',
                   'pg_write_server_files',
                   'pg_execute_server_program',
                   'pg_maintain'
               )
        LOOP
            IF pg_has_role(
                role_audite.oid, role_cible.oid, 'MEMBER'
            )
            OR pg_has_role(
                role_audite.oid, role_cible.oid, 'USAGE'
            )
            OR pg_has_role(
                role_audite.oid, role_cible.oid, 'SET'
            )
            THEN
                RAISE EXCEPTION
                    'S06 - Acces indirect : % vers %',
                    role_audite.rolname,
                    role_cible.rolname;
            END IF;
        END LOOP;

        -- Controle des privileges accessibles par SET ROLE,
        -- y compris vers des roles non administrateurs.

        FOR role_cible IN
            SELECT oid, rolname
            FROM pg_catalog.pg_roles
            WHERE oid <> role_audite.oid
              AND pg_has_role(
                  role_audite.oid, oid, 'SET'
              )
        LOOP
            IF has_table_privilege(
                role_cible.oid,
                registre,
                'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'
            )
            OR has_any_column_privilege(
                role_cible.oid,
                registre,
                'SELECT,INSERT,UPDATE,REFERENCES'
            )
            OR has_sequence_privilege(
                role_cible.oid,
                sequence_id,
                'USAGE,SELECT,UPDATE'
            )
            THEN
                RAISE EXCEPTION
                    'S06 - Contournement SET ROLE : % vers %',
                    role_audite.rolname,
                    role_cible.rolname;
            END IF;
        END LOOP;
    END LOOP;

    RAISE NOTICE 'OK - S06 - Acces indirects refuses';
    RAISE NOTICE 'OK - S01 a S06 conformes';
END;
$$;

ROLLBACK;
