#!/usr/bin/env bash

set -Eeuo pipefail

# ============================================================
# NETATLAS - QUALIFICATION DES MIGRATIONS POSTGRESQL
# ============================================================

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname -- "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

MODE="${1:-local}"
SCENARIO="${2:-normal}"
BASE_CREEE=0
BASE_TEMPORAIRE=""
BASE_OID=""
CLUSTER_ID=""

if (( $# > 2 )); then
    echo "[ERREUR] Nombre d'arguments invalide."
    exit 1
fi

case "$SCENARIO" in
    normal|simulation-echec)
        ;;
    *)
        echo "[ERREUR] Scenario inconnu."
        exit 1
        ;;
esac

case "$MODE" in
    local)
        COMMANDE_ADMIN=(
            sudo -u postgres -- env -i
            PATH=/usr/bin:/bin
            LC_ALL=C
            PGCONNECT_TIMEOUT=5
            PGAPPNAME=netatlas_migration_qualification
            PGPASSFILE=/dev/null/netatlas.pgpass
            'PGOPTIONS=-c search_path=pg_catalog,public'
        )
        PARAMETRES_CONNEXION=(
            --host=/var/run/postgresql
            --port=5432
            --username=postgres
        )
        ;;
    ci)
        if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
            echo "[ERREUR] Mode CI hors GitHub Actions."
            exit 1
        fi

        COMMANDE_ADMIN=()
        PARAMETRES_CONNEXION=(
            --host=localhost
            --port=5432
            --username=postgres
        )
        ;;
    *)
        echo "[ERREUR] Mode inconnu : $MODE"
        exit 1
        ;;
esac

# Neutralisation des variables libpq heritees.
# Seul PGPASSWORD est conserve en mode CI.

while IFS= read -r variable; do
    if [[ "$MODE" == "ci" && "$variable" == "PGPASSWORD" ]]; then
        continue
    fi

    unset "$variable"
done < <(compgen -e PG || true)

export LC_ALL=C
export PGCONNECT_TIMEOUT=5
export PGAPPNAME=netatlas_migration_qualification
export PGPASSFILE=/dev/null/netatlas.pgpass
export PGOPTIONS="-c search_path=pg_catalog,public"

psql_admin() {
    "${COMMANDE_ADMIN[@]}" psql \
        "${PARAMETRES_CONNEXION[@]}" \
        -X \
        -w \
        -P pager=off \
        -v ON_ERROR_STOP=1 \
        "$@"
}

identifier_cluster() {
    psql_admin -d postgres -Atc "
        SELECT system_identifier
        FROM pg_control_system();
    "
}

identifier_base() {
    if [[ ! "$BASE_TEMPORAIRE" =~ ^netatlas_migration_check_[0-9a-f]{24}$ ]]; then
        return 1
    fi

    psql_admin -d postgres -Atc "
        SELECT oid
        FROM pg_database
        WHERE datname = '$BASE_TEMPORAIRE'
          AND datdba = (
              SELECT oid
              FROM pg_roles
              WHERE rolname = 'postgres'
          )
          AND NOT datistemplate
          AND datallowconn;
    "
}

verifier_identite_base() {
    local cluster_actuel
    local oid_actuel

    if [[ ! "$CLUSTER_ID" =~ ^[0-9]+$ ]]; then
        return 1
    fi

    if [[ ! "$BASE_OID" =~ ^[0-9]+$ ]]; then
        return 1
    fi

    cluster_actuel="$(identifier_cluster)" || return 1
    oid_actuel="$(identifier_base)" || return 1

    [[ "$cluster_actuel" == "$CLUSTER_ID" &&
       "$oid_actuel" == "$BASE_OID" ]]
}

nettoyer() {
    local statut=$?

    trap - EXIT

    if [[ "$BASE_CREEE" == "1" ]]; then
        if verifier_identite_base; then
            echo "[OK] Identite de nettoyage confirmee."
            echo "[INFO] Nettoyage : $BASE_TEMPORAIRE"

            if "${COMMANDE_ADMIN[@]}" dropdb \
                "${PARAMETRES_CONNEXION[@]}" \
                --no-password \
                --maintenance-db=postgres \
                "$BASE_TEMPORAIRE"; then

                echo "[OK] Base temporaire supprimee."
            else
                echo "[ERREUR] Nettoyage PostgreSQL."
                statut=1
            fi
        else
            echo "[ERREUR] Identite de nettoyage non conforme."
            echo "[INFO] Base conservee : $BASE_TEMPORAIRE"
            statut=1
        fi
    fi

    if [[ "$statut" != "0" ]]; then
        echo "[ERREUR] Qualification interrompue."
    fi

    exit "$statut"
}

trap nettoyer EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "========================================"
echo " NETATLAS - QUALIFICATION POSTGRESQL"
echo "========================================"
echo "[INFO] Mode : $MODE"

echo "[INFO] Verification des manifestes..."

sha256sum --check --strict \
    docs/audit/migrations_sha256.txt

sha256sum --check --strict \
    docs/audit/migrations_evolutives_sha256.txt

echo "[OK] Integrite des migrations."

IDENTITE="$(psql_admin -d postgres -Atc "
    SELECT current_database() || '|' ||
           current_user || '|' ||
           session_user || '|' ||
           rolcreatedb || '|' ||
           rolsuper
    FROM pg_roles
    WHERE rolname = current_user;
")"

if [[ "$IDENTITE" != "postgres|postgres|postgres|true|true" ]]; then
    echo "[ERREUR] Identite PostgreSQL inattendue."
    exit 1
fi

VERSION="$(psql_admin -d postgres -Atc \
    "SHOW server_version_num;")"

if [[ ! "$VERSION" =~ ^[0-9]+$ ]]; then
    echo "[ERREUR] Version PostgreSQL invalide."
    exit 1
fi

if (( VERSION < 180000 || VERSION >= 190000 )); then
    echo "[ERREUR] PostgreSQL 18 requis."
    exit 1
fi

echo "[OK] Identite et version PostgreSQL."

CLUSTER_ID="$(identifier_cluster)"

if [[ ! "$CLUSTER_ID" =~ ^[0-9]+$ ]]; then
    echo "[ERREUR] Identifiant du cluster invalide."
    exit 1
fi

echo "[OK] Identite du cluster capturee."

BASE_TEMPORAIRE="netatlas_migration_check_$(python -c \
    'import secrets; print(secrets.token_hex(12))')"

if [[ ! "$BASE_TEMPORAIRE" =~ ^netatlas_migration_check_[0-9a-f]{24}$ ]]; then
    echo "[ERREUR] Nom de base temporaire invalide."
    exit 1
fi

echo "[INFO] Creation : $BASE_TEMPORAIRE"

"${COMMANDE_ADMIN[@]}" createdb \
    "${PARAMETRES_CONNEXION[@]}" \
    --no-password \
    --maintenance-db=postgres \
    --template=template0 \
    --owner=postgres \
    "$BASE_TEMPORAIRE"

BASE_CREEE=1

BASE_OID="$(identifier_base)"

if ! verifier_identite_base; then
    echo "[ERREUR] Identite de la base non conforme."
    exit 1
fi

echo "[OK] OID de la base temporaire capture."

CIBLE="$(psql_admin -d "$BASE_TEMPORAIRE" -Atc \
    "SELECT current_database();")"

if [[ "$CIBLE" != "$BASE_TEMPORAIRE" ]]; then
    echo "[ERREUR] Base cible inattendue."
    exit 1
fi

echo "[OK] Base temporaire creee et identifiee."

REGISTRE="$(psql_admin -d "$BASE_TEMPORAIRE" -Atc "
    SELECT to_regclass('public.schema_migrations') IS NULL;
")"

if [[ "$REGISTRE" != "t" ]]; then
    echo "[ERREUR] Registre deja present."
    exit 1
fi

echo "[OK] Base temporaire vierge."

if [[ "$SCENARIO" == "simulation-echec" ]]; then
    echo "[INFO] Simulation volontaire d'un echec."
    exit 42
fi

echo "[OK] Socle de qualification valide."

# ============================================================
# PREPARATION DU REGISTRE DE QUALIFICATION
# ============================================================

# ============================================================
# AUD039 - COMPTABILISATION DES SCENARIOS
# ============================================================

declare -A SCENARIOS_VALIDES=()

valider_scenario() {
    local scenario="$1"

    if [[ ! "$scenario" =~ ^(T(0[1-9]|1[0-5])|S0[1-6])$ ]]; then
        echo "[ERREUR] Scenario inconnu : $scenario"
        return 1
    fi

    if [[ -n "${SCENARIOS_VALIDES[$scenario]:-}" ]]; then
        echo "[ERREUR] Scenario deja valide : $scenario"
        return 1
    fi

    SCENARIOS_VALIDES["$scenario"]=1

    echo "[OK] Scenario comptabilise : $scenario"
}

verifier_marqueur_sql() {
    local scenario="$1"
    local journal="$2"
    local nombre

    nombre="$(
        grep -cE "NOTICE: +OK - ${scenario} - " \
            <<< "$journal" || true
    )"

    if [[ "$nombre" != "1" ]]; then
        echo "[ERREUR] Scenario $scenario absent ou duplique."
        return 1
    fi

    valider_scenario "$scenario"
}


garde_sql() {
    verifier_identite_base || return 1

    cat <<SQL
SET search_path = pg_catalog, public;
SET lc_messages = 'C';
SET client_min_messages = 'notice';
DO \$\$
BEGIN
    IF current_database() <> '$BASE_TEMPORAIRE'
       OR current_user <> 'postgres'
       OR session_user <> 'postgres'
       OR NOT EXISTS (
           SELECT 1
           FROM pg_catalog.pg_database
           WHERE datname = current_database()
             AND oid = $BASE_OID
       )
       OR NOT EXISTS (
           SELECT 1
           FROM pg_catalog.pg_control_system()
           WHERE system_identifier = $CLUSTER_ID
       )
    THEN
        RAISE EXCEPTION 'Identite PostgreSQL non conforme';
    END IF;
END;
\$\$;

SET lock_timeout = '5s';
SET statement_timeout = '30s';
SET TIME ZONE 'UTC';
SQL
}

appliquer_migration() {
    local fichier="$1"

    echo "[INFO] Application : $fichier"

    {
        garde_sql || exit 1
        cat -- "$fichier"
    } | psql_admin -d "$BASE_TEMPORAIRE" -f -

    echo "[OK] Migration appliquee : $fichier"
}

appliquer_migration \
    database/022_create_schema_migrations.sql

appliquer_migration \
    database/023_secure_schema_migrations.sql

echo "[INFO] Verification du registre initial..."

{
    garde_sql || exit 1

    cat <<'SQL'
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'schema_migrations'
          AND column_name = 'checksum_sha256'
          AND data_type = 'character'
          AND character_maximum_length = 64
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'Type initial du checksum non conforme';
    END IF;

    IF to_regclass(
        'public.schema_migrations_number_uidx'
    ) IS NULL THEN
        RAISE EXCEPTION 'Index de migration 023 absent';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.schema_migrations
    ) THEN
        RAISE EXCEPTION 'Registre initial non vide';
    END IF;

    RAISE NOTICE 'OK - Registre initial conforme';
END;
$$;

BEGIN;

INSERT INTO public.schema_migrations (
    migration_key,
    file_path,
    checksum_sha256,
    application_mode
)
VALUES
    (
        '001_lab_aud039',
        'database/001_lab_aud039.sql',
        repeat('a', 64),
        'baseline'
    ),
    (
        '022_lab_aud039',
        'database/022_lab_aud039.sql',
        repeat('b', 64),
        'baseline'
    ),
    (
        '023_lab_aud039',
        'database/023_lab_aud039.sql',
        repeat('c', 64),
        'executed'
    );

DO $$
BEGIN
    IF (
        SELECT count(*)
        FROM public.schema_migrations
    ) <> 3 THEN
        RAISE EXCEPTION 'Nombre de lignes inattendu';
    END IF;

    IF (
        SELECT count(*)
        FROM public.schema_migrations
        WHERE application_mode = 'baseline'
    ) <> 2 THEN
        RAISE EXCEPTION 'Nombre de baselines inattendu';
    END IF;

    IF (
        SELECT count(*)
        FROM public.schema_migrations
        WHERE application_mode = 'executed'
    ) <> 1 THEN
        RAISE EXCEPTION 'Nombre de migrations executees inattendu';
    END IF;

    RAISE NOTICE 'OK - Trois donnees synthetiques conformes';
END;
$$;

COMMIT;

SELECT
    migration_key,
    file_path,
    checksum_sha256,
    application_mode
FROM public.schema_migrations
ORDER BY migration_key;

SELECT
    count(*) AS total,
    encode(
        sha256(
            convert_to(
                jsonb_agg(
                    to_jsonb(s)
                    ORDER BY s.migration_key
                )::TEXT,
                'UTF8'
            )
        ),
        'hex'
    ) AS empreinte_registre
FROM public.schema_migrations AS s;
SQL
} | psql_admin -d "$BASE_TEMPORAIRE" -f -

echo "[OK] Preparation du registre de qualification terminee."

# ============================================================
# AUD039 - T13 - ATOMICITE DE LA MIGRATION 024
# ============================================================

empreinte_donnees() {
    local garde

    garde="$(garde_sql)" || return 1

    {
        printf '%s\n' "$garde"

        cat <<'SQL'
SELECT encode(
    sha256(
        convert_to(
            COALESCE(
                jsonb_agg(
                    to_jsonb(s)
                    ORDER BY s.migration_key
                )::TEXT,
                '[]'
            ),
            'UTF8'
        )
    ),
    'hex'
)
FROM public.schema_migrations AS s;
SQL
    } | psql_admin -d "$BASE_TEMPORAIRE" -qAt -f -
}

empreinte_structure() {
    local garde

    garde="$(garde_sql)" || return 1

    {
        printf '%s\n' "$garde"

        cat <<'SQL'
WITH objets AS (
    SELECT oid, relname, relkind, relowner, relacl
    FROM pg_catalog.pg_class
    WHERE oid = 'public.schema_migrations'::regclass
       OR oid = pg_get_serial_sequence(
           'public.schema_migrations', 'id'
       )::regclass
       OR oid IN (
           SELECT indexrelid
           FROM pg_catalog.pg_index
           WHERE indrelid =
               'public.schema_migrations'::regclass
       )
),
elements AS (
    SELECT
        'objet:' || relname AS cle,
        to_jsonb(o) AS valeur
    FROM objets AS o

    UNION ALL

    SELECT
        'colonne:' || attname,
        jsonb_build_object(
            'type', format_type(atttypid, atttypmod),
            'position', attnum,
            'not_null', attnotnull,
            'identity', attidentity,
            'generated', attgenerated,
            'collation', attcollation,
            'acl', attacl,
            'default', (
                SELECT pg_get_expr(d.adbin, d.adrelid)
                FROM pg_catalog.pg_attrdef AS d
                WHERE d.adrelid = a.attrelid
                  AND d.adnum = a.attnum
            )
        )
    FROM pg_catalog.pg_attribute AS a
    WHERE attrelid = 'public.schema_migrations'::regclass
      AND attnum > 0
      AND NOT attisdropped

    UNION ALL

    SELECT
        'contrainte:' || conname,
        jsonb_build_object(
            'definition', pg_get_constraintdef(oid),
            'validee', convalidated
        )
    FROM pg_catalog.pg_constraint
    WHERE conrelid = 'public.schema_migrations'::regclass

    UNION ALL

    SELECT
        'index:' || indexrelid::regclass::TEXT,
        jsonb_build_object(
            'definition', pg_get_indexdef(indexrelid),
            'valide', indisvalid,
            'unique', indisunique,
            'ready', indisready
        )
    FROM pg_catalog.pg_index
    WHERE indrelid = 'public.schema_migrations'::regclass

    UNION ALL

    SELECT
        'sequence',
        to_jsonb(s)
    FROM pg_catalog.pg_sequence AS s
    WHERE seqrelid = pg_get_serial_sequence(
        'public.schema_migrations', 'id'
    )::regclass
)
SELECT encode(
    sha256(
        convert_to(
            jsonb_object_agg(cle, valeur)::TEXT,
            'UTF8'
        )
    ),
    'hex'
)
FROM elements;
SQL
    } | psql_admin -d "$BASE_TEMPORAIRE" -qAt -f -
}

echo "[INFO] T13 - Capture de l'etat initial."

DONNEES_AVANT="$(empreinte_donnees)"
STRUCTURE_AVANT="$(empreinte_structure)"

if [[ ! "$DONNEES_AVANT" =~ ^[0-9a-f]{64}$ ||
      ! "$STRUCTURE_AVANT" =~ ^[0-9a-f]{64}$ ]]; then
    echo "[ERREUR] T13 - Empreintes initiales invalides."
    exit 1
fi

echo "[OK] T13 - Donnees initiales : $DONNEES_AVANT"
echo "[OK] T13 - Structure initiale : $STRUCTURE_AVANT"

SQL_T13="$(python - <<'PYTHON'
import hashlib
from pathlib import Path


chemin = Path(
    "database/024_strict_schema_migrations_checksum.sql"
)
original = chemin.read_bytes()

attendu = (
    "8edd946501ffb94691e0386f318e78aff"
    "32d3933d8b77cd6362570e6f09cfa96"
)

if hashlib.sha256(original).hexdigest() != attendu:
    raise SystemExit("ERREUR - Migration 024 alteree")

sql = original.decode("utf-8")

if sql.count("COMMIT;") != 1:
    raise SystemExit("ERREUR - COMMIT absent ou non unique")

if not sql.rstrip().endswith("COMMIT;"):
    raise SystemExit("ERREUR - COMMIT final attendu")

injection = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'schema_migrations'
          AND column_name = 'checksum_sha256'
          AND data_type = 'text'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'AUD039_T13_TYPE_INATTENDU';
    END IF;

    RAISE NOTICE 'AUD039_T13_DDL_APPLIQUE';

    RAISE EXCEPTION USING
        ERRCODE = 'P0039',
        MESSAGE = 'AUD039_T13_ECHEC_VOLONTAIRE';
END;
$$;

COMMIT;
"""

print(sql.replace("COMMIT;", injection, 1))
PYTHON
)"

GARDE_T13="$(garde_sql)"

echo "[INFO] T13 - Injection volontaire avant COMMIT."

STATUT_T13=0

SORTIE_T13="$(
    printf '%s\n%s\n' "$GARDE_T13" "$SQL_T13" |
        psql_admin \
            -d "$BASE_TEMPORAIRE" \
            -v VERBOSITY=verbose \
            -f - 2>&1
)" || STATUT_T13=$?

printf '%s\n' "$SORTIE_T13"

if [[ "$STATUT_T13" != "3" ]]; then
    echo "[ERREUR] T13 - Code inattendu : $STATUT_T13"
    exit 1
fi

if ! grep -Eq \
    'ERROR:.*P0039:.*AUD039_T13_ECHEC_VOLONTAIRE' \
    <<< "$SORTIE_T13"; then
    echo "[ERREUR] T13 - Exception attendue absente."
    exit 1
fi

if ! grep -Fq 'AUD039_T13_DDL_APPLIQUE' \
    <<< "$SORTIE_T13"; then
    echo "[ERREUR] T13 - DDL non confirme."
    exit 1
fi

NOMBRE_DDL="$(grep -c '^ALTER TABLE$' <<< "$SORTIE_T13" || true)"

if [[ "$NOMBRE_DDL" != "3" ]]; then
    echo "[ERREUR] T13 - Nombre de DDL inattendu."
    exit 1
fi

if grep -qx 'COMMIT' <<< "$SORTIE_T13"; then
    echo "[ERREUR] T13 - COMMIT inattendu."
    exit 1
fi

echo "[OK] T13 - Echec volontaire confirme."

DONNEES_APRES="$(empreinte_donnees)"
STRUCTURE_APRES="$(empreinte_structure)"

if [[ "$DONNEES_AVANT" != "$DONNEES_APRES" ]]; then
    echo "[ERREUR] T13 - Donnees modifiees."
    exit 1
fi

if [[ "$STRUCTURE_AVANT" != "$STRUCTURE_APRES" ]]; then
    echo "[ERREUR] T13 - Structure modifiee."
    exit 1
fi

echo "[OK] T13 - Donnees conservees."
echo "[OK] T13 - Structure conservee."

sha256sum --check --strict \
    docs/audit/migrations_evolutives_sha256.txt

echo "[OK] T13 - Migrations originales intactes."
echo "[OK] T13 - Atomicite PostgreSQL validee."
valider_scenario "T13"

# ============================================================
# AUD039 - APPLICATION REELLE DE LA MIGRATION 024
# ============================================================

# ============================================================
# AUD039 - CAPTURES STRUCTURELLES T14 ET T15
# ============================================================

capturer_protections() {
    local garde

    garde="$(garde_sql)" || return 1

    {
        printf '%s\n' "$garde"
        cat -- tests/sql/snapshot_schema_migrations.sql
    } | psql_admin -d "$BASE_TEMPORAIRE" -qAt -f -
}

echo "[INFO] T14 T15 - Capture avant migration 024."

PROTECTIONS_AVANT="$(capturer_protections)"

if [[ ! "$PROTECTIONS_AVANT" =~ ^[0-9a-f]{64}\|[0-9a-f]{64}$ ]]; then
    echo "[ERREUR] T14 T15 - Capture initiale invalide."
    exit 1
fi

STRUCTURE_023_AVANT="${PROTECTIONS_AVANT%%|*}"
ACL_AVANT="${PROTECTIONS_AVANT#*|}"

echo "[OK] T14 - Structure initiale : $STRUCTURE_023_AVANT"
echo "[OK] T15 - Permissions initiales : $ACL_AVANT"

appliquer_migration \
    database/024_strict_schema_migrations_checksum.sql

echo "[INFO] T14 T15 - Capture apres migration 024."

PROTECTIONS_APRES="$(capturer_protections)"

if [[ ! "$PROTECTIONS_APRES" =~ ^[0-9a-f]{64}\|[0-9a-f]{64}$ ]]; then
    echo "[ERREUR] T14 T15 - Capture finale invalide."
    exit 1
fi

STRUCTURE_023_APRES="${PROTECTIONS_APRES%%|*}"
ACL_APRES="${PROTECTIONS_APRES#*|}"

echo "[INFO] T14 - Structure finale : $STRUCTURE_023_APRES"
echo "[INFO] T15 - Permissions finales : $ACL_APRES"

if [[ "$STRUCTURE_023_AVANT" != "$STRUCTURE_023_APRES" ]]; then
    echo "[ERREUR] T14 - Protections structurelles modifiees."
    exit 1
fi

if [[ "$ACL_AVANT" != "$ACL_APRES" ]]; then
    echo "[ERREUR] T15 - Proprietaires ou ACL modifies."
    exit 1
fi

GARDE_STRUCTURE_024="$(garde_sql)"

{
    printf '%s\n' "$GARDE_STRUCTURE_024"

    cat <<'SQL'
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'schema_migrations'
          AND column_name = 'checksum_sha256'
          AND data_type = 'text'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'T14 - Colonne SHA256 non conforme';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint
        WHERE conrelid =
            'public.schema_migrations'::regclass
          AND conname =
            'schema_migrations_checksum_format'
          AND contype = 'c'
          AND convalidated
          AND conenforced
    ) THEN
        RAISE EXCEPTION 'T14 - Contrainte SHA256 non conforme';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_catalog.pg_index
        WHERE indrelid =
            'public.schema_migrations'::regclass
    ) <> 3 THEN
        RAISE EXCEPTION 'T14 - Nombre index inattendu';
    END IF;

    RAISE NOTICE 'OK - T14 - Structure SHA256 conforme';
END;
$$;
SQL
} | psql_admin -d "$BASE_TEMPORAIRE" -f -

echo "[OK] T14 - Protections structurelles conservees."
valider_scenario "T14"
echo "[OK] T15 - Proprietaires et ACL conserves."
valider_scenario "T15"

DONNEES_APRES_024="$(empreinte_donnees)"

if [[ "$DONNEES_AVANT" != "$DONNEES_APRES_024" ]]; then
    echo "[ERREUR] Migration 024 - Donnees modifiees."
    exit 1
fi

echo "[OK] Migration 024 - Donnees initiales conservees."

# ============================================================
# AUD039 - QUALIFICATION T01 A T11
# ============================================================

echo "[INFO] Qualification SQL T01 a T11."

GARDE_QUALIFICATION="$(garde_sql)"

JOURNAL_QUALIFICATION="$(
    {
        printf '%s\n' "$GARDE_QUALIFICATION"
        cat -- tests/sql/test_migration_024.sql
    } | psql_admin -d "$BASE_TEMPORAIRE" -f - 2>&1
)" || {
    printf '%s\n' "$JOURNAL_QUALIFICATION"
    echo "[ERREUR] Qualification SQL T01 a T11."
    exit 1
}

printf '%s\n' "$JOURNAL_QUALIFICATION"

for numero in {01..11}; do
    verifier_marqueur_sql \
        "T${numero}" "$JOURNAL_QUALIFICATION"
done

echo "[OK] T01 a T11 - Qualification SQL validee."

# ============================================================
# AUD039 - T12 - CONSERVATION DES DONNEES
# ============================================================

DONNEES_FINALES="$(empreinte_donnees)"

if [[ "$DONNEES_AVANT" != "$DONNEES_FINALES" ]]; then
    echo "[ERREUR] T12 - Donnees initiales modifiees."
    exit 1
fi

GARDE_T12="$(garde_sql)"

{
    printf '%s\n' "$GARDE_T12"

    cat <<'SQL'
DO $$
BEGIN
    IF (
        SELECT count(*)
        FROM public.schema_migrations
    ) <> 3 THEN
        RAISE EXCEPTION 'T12 - Nombre de lignes inattendu';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.schema_migrations
        WHERE migration_key IN (
            '024_lab_aud039',
            '025_lab_aud039'
        )
    ) THEN
        RAISE EXCEPTION 'T12 - Donnees de test residuelles';
    END IF;

    RAISE NOTICE 'OK - T12 - Trois lignes initiales conservees';
END;
$$;
SQL
} | psql_admin -d "$BASE_TEMPORAIRE" -f -

echo "[OK] T12 - Empreinte initiale : $DONNEES_AVANT"
echo "[OK] T12 - Empreinte finale : $DONNEES_FINALES"
echo "[OK] T12 - Conservation des donnees validee."
valider_scenario "T12"
echo "[OK] AUD039 - Qualification T01 a T13 validee."

PROTECTIONS_FINALES="$(capturer_protections)"

if [[ "$PROTECTIONS_AVANT" != "$PROTECTIONS_FINALES" ]]; then
    echo "[ERREUR] T14 T15 - Protections finales modifiees."
    exit 1
fi

echo "[OK] T14 T15 - Protections finales confirmees."
echo "[OK] AUD039 - Qualification T01 a T15 validee."

# ============================================================
# AUD039 - QUALIFICATION DES PERMISSIONS S01 A S06
# ============================================================

echo "[INFO] Qualification des permissions PostgreSQL."

GARDE_SECURITE="$(garde_sql)"

if [[ "$MODE" == "local" ]]; then
    {
        printf '%s\n' "$GARDE_SECURITE"

        cat <<'SQL'
DO $$
BEGIN
    IF (
        SELECT count(*)
        FROM pg_catalog.pg_roles
        WHERE rolname IN (
            'netatlas_user',
            'netatlas_migration_audit'
        )
    ) <> 2 THEN
        RAISE EXCEPTION 'Roles LOCAL obligatoires absents';
    END IF;

    RAISE NOTICE 'OK - Roles LOCAL obligatoires presents';
END;
$$;
SQL
    } | psql_admin -d "$BASE_TEMPORAIRE" -f -
fi

JOURNAL_SECURITE="$(
    {
        printf '%s\n' "$GARDE_SECURITE"
        cat -- tests/sql/test_schema_migrations_security.sql
    } | psql_admin -d "$BASE_TEMPORAIRE" -f - 2>&1
)" || {
    printf '%s\n' "$JOURNAL_SECURITE"
    echo "[ERREUR] Qualification des permissions PostgreSQL."
    exit 1
}

printf '%s\n' "$JOURNAL_SECURITE"

for numero in {01..06}; do
    verifier_marqueur_sql \
        "S${numero}" "$JOURNAL_SECURITE"
done

PROTECTIONS_APRES_SECURITE="$(capturer_protections)"

if [[ "$PROTECTIONS_AVANT" != "$PROTECTIONS_APRES_SECURITE" ]]; then
    echo "[ERREUR] Protections modifiees apres audit securite."
    exit 1
fi

DONNEES_APRES_SECURITE="$(empreinte_donnees)"

if [[ "$DONNEES_AVANT" != "$DONNEES_APRES_SECURITE" ]]; then
    echo "[ERREUR] Donnees modifiees apres audit securite."
    exit 1
fi

echo "[OK] S01 a S06 - Six scenarios verifies."
echo "[OK] Securite - Protections et donnees conservees."
# ============================================================
# AUD039 - VALIDATION FINALE DES 21 SCENARIOS
# ============================================================

for scenario in T{01..15} S{01..06}; do
    if [[ "${SCENARIOS_VALIDES[$scenario]:-0}" != "1" ]]; then
        echo "[ERREUR] Scenario final manquant : $scenario"
        exit 1
    fi
done

if [[ "${#SCENARIOS_VALIDES[@]}" != "21" ]]; then
    echo "[ERREUR] Nombre final de scenarios incorrect."
    exit 1
fi

echo "[OK] Qualification interne : 21/21 scenarios."

echo "[OK] AUD039 - Qualification T01 a T15 et S01 a S06 validee."
