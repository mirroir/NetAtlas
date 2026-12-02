import hashlib
import os
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from migration_manager import (
    EntreeBaseline,
    InventaireMigrations,
    ManifesteMigrations,
    Migration,
    PlanBaseline,
    _lire_fichier_depuis_repertoire,
    _valider_structure_plan_baseline,
    _valider_structure_registre_baseline,
    calculer_checksum,
    capturer_manifeste_migrations,
    classer_migrations,
    comparer_migrations,
    construire_plan_baseline,
    decouvrir_migrations,
    lire_fichier_securise,
    lire_manifeste_migrations,
    lire_migrations_enregistrees,
    ouvrir_repertoire_securise,
    revalider_inventaire_migrations,
    revalider_manifeste_migrations,
    revalider_plan_baseline,
    valider_manifeste_migrations,
    valider_perimetre_baseline,
    valider_perimetre_evolutif,
)


def test_calculer_checksum(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    contenu = b"SELECT 1;\n"
    chemin.write_bytes(contenu)

    resultat = calculer_checksum(chemin)

    assert resultat == hashlib.sha256(contenu).hexdigest()


def test_decouvrir_migrations_triees(tmp_path):
    (tmp_path / "002_seconde.sql").write_text("SELECT 2;")
    (tmp_path / "001_premiere.sql").write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)

    assert [migration.numero for migration in migrations] == [1, 2]
    assert migrations[0].nom == "001_premiere.sql"
    assert migrations[0].chemin == tmp_path / "001_premiere.sql"
    assert len(migrations[0].checksum_sha256) == 64
    assert isinstance(migrations[0], Migration)


def test_decouvrir_migrations_ignore_fichiers_non_conformes(tmp_path):
    (tmp_path / "diagnostic.sql").write_text("SELECT 1;")
    (tmp_path / "001_invalide.txt").write_text("SELECT 1;")
    (tmp_path / "001_nom-invalide.sql").write_text("SELECT 1;")

    sous_repertoire = tmp_path / "migrations"
    sous_repertoire.mkdir()
    (sous_repertoire / "001_autre.sql").write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)

    assert migrations == []


def test_decouvrir_migrations_ignore_repertoire_avec_nom_sql(tmp_path):
    (tmp_path / "001_faux.sql").mkdir()

    assert decouvrir_migrations(tmp_path) == []


def test_decouvrir_migrations_repertoire_absent(tmp_path):
    repertoire = tmp_path / "inexistant"

    with pytest.raises(
        ValueError,
        match="Répertoire de migrations introuvable",
    ):
        decouvrir_migrations(repertoire)


def test_decouvrir_migrations_numero_duplique(tmp_path):
    (tmp_path / "001_premiere.sql").write_text("SELECT 1;")
    (tmp_path / "001_seconde.sql").write_text("SELECT 2;")

    with pytest.raises(
        ValueError,
        match="Numéro de migration dupliqué : 001",
    ):
        decouvrir_migrations(tmp_path)


def test_decouvrir_migrations_repertoire_vide(tmp_path):
    assert decouvrir_migrations(tmp_path) == []

def test_decouvrir_migrations_ignore_permissions_test(tmp_path):
    (tmp_path / "002_create_webauthn_challenges.sql").write_text(
        "CREATE TABLE exemple (id INTEGER);"
    )

    (tmp_path / "002_webauthn_challenges_test_grants.sql").write_text(
        "GRANT SELECT ON exemple TO utilisateur_test;"
    )

    migrations = decouvrir_migrations(tmp_path)

    assert len(migrations) == 1
    assert migrations[0].nom == "002_create_webauthn_challenges.sql"

def test_lire_migrations_enregistrees():
    connexion = MagicMock()
    curseur = connexion.cursor.return_value.__enter__.return_value

    curseur.fetchall.return_value = [
        (
            "022_create_schema_migrations",
            "database/022_create_schema_migrations.sql",
            "a" * 64,
            "executed",
            None,
        )
    ]

    resultat = lire_migrations_enregistrees(connexion)

    assert len(resultat) == 1
    assert resultat[0]["migration_key"] == (
        "022_create_schema_migrations"
    )
    assert resultat[0]["checksum_sha256"] == "a" * 64

    requete = curseur.execute.call_args.args[0]
    assert "FROM public.schema_migrations" in requete
    assert "ORDER BY migration_key" in requete


def test_lire_migrations_enregistrees_registre_vide():
    connexion = MagicMock()
    curseur = connexion.cursor.return_value.__enter__.return_value

    curseur.fetchall.return_value = []

    assert lire_migrations_enregistrees(connexion) == []

def test_comparer_migrations_conforme(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]

    enregistrements = [
        {
            "migration_key": "001_exemple",
            "file_path": "database/001_exemple.sql",
            "checksum_sha256": migration.checksum_sha256,
            "application_mode": "baseline",
        }
    ]

    resultat = comparer_migrations([migration], enregistrements)

    assert resultat == [
        {
            "migration_key": "001_exemple",
            "statut": "conforme",
        }
    ]


def test_comparer_migrations_non_enregistree(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]

    resultat = comparer_migrations([migration], [])

    assert resultat[0]["statut"] == "non_enregistree"




def test_comparer_migrations_inconnue():
    enregistrements = [
        {
            "migration_key": "999_inconnue",
            "file_path": "database/999_inconnue.sql",
            "checksum_sha256": "a" * 64,
            "application_mode": "executed",
        }
    ]

    resultat = comparer_migrations([], enregistrements)

    assert resultat == [
        {
            "migration_key": "999_inconnue",
            "statut": "inconnue",
        }
    ]

def test_comparer_migrations_refuse_doublons():
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": "baseline",
    }

    with pytest.raises(
        ValueError,
        match="Migration enregistrée en double : 001_exemple",
    ):
        comparer_migrations(
            [],
            [enregistrement, enregistrement.copy()],
        )

def test_comparer_migrations_integrite_invalide(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]

    enregistrements = [
        {
            "migration_key": "001_exemple",
            "file_path": "database/001_exemple.sql",
            "checksum_sha256": "b" * 64,
            "application_mode": "baseline",
        }
    ]

    resultat = comparer_migrations([migration], enregistrements)

    assert resultat[0]["statut"] == "integrite_invalide"


@pytest.mark.parametrize(
    "cle",
    [
        "../001_exemple",
        "001_exemple.sql",
        "migration_invalide",
        "",
        None,
    ],
)
def test_comparer_migrations_refuse_identifiant_invalide(cle):
    enregistrement = {
        "migration_key": cle,
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": "baseline",
    }

    with pytest.raises(
        ValueError,
        match="Identifiant de migration invalide",
    ):
        comparer_migrations([], [enregistrement])


@pytest.mark.parametrize(
    "chemin",
    [
        "../001_exemple.sql",
        "/tmp/001_exemple.sql",
        "database/../001_exemple.sql",
        "database/autre_migration.sql",
        "",
        None,
    ],
)
def test_comparer_migrations_refuse_chemin_invalide(chemin):
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": chemin,
        "checksum_sha256": "a" * 64,
        "application_mode": "baseline",
    }

    with pytest.raises(
        ValueError,
        match="Chemin de migration invalide : 001_exemple",
    ):
        comparer_migrations([], [enregistrement])

@pytest.mark.parametrize(
    "mode",
    ["inconnu", "", None],
)
def test_comparer_migrations_refuse_mode_invalide(mode):
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": mode,
    }

    with pytest.raises(
        ValueError,
        match="Mode de migration invalide : 001_exemple",
    ):
        comparer_migrations([], [enregistrement])

@pytest.mark.parametrize(
    "checksum",
    [
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "A" * 64,
        "",
        None,
        123,
        "a" * 64 + "\n",
    ],
)
def test_comparer_migrations_refuse_checksum_invalide(checksum):
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": checksum,
        "application_mode": "baseline",
    }

    with pytest.raises(
        ValueError,
        match="Empreinte SHA-256 invalide : 001_exemple",
    ):
        comparer_migrations([], [enregistrement])

def test_comparer_migrations_refuse_doublons_inventaire(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]

    with pytest.raises(
        ValueError,
        match="Migration présente en double : 001_exemple",
    ):
        comparer_migrations([migration, migration], [])

def test_comparer_migrations_refuse_numeros_dupliques(tmp_path):
    repertoire_a = tmp_path / "a"
    repertoire_b = tmp_path / "b"

    repertoire_a.mkdir()
    repertoire_b.mkdir()

    (repertoire_a / "001_exemple.sql").write_text("SELECT 1;")
    (repertoire_b / "001_autre.sql").write_text("SELECT 2;")

    migrations = (
        decouvrir_migrations(repertoire_a)
        + decouvrir_migrations(repertoire_b)
    )

    with pytest.raises(
        ValueError,
        match="Numéro de migration dupliqué : 001",
    ):
        comparer_migrations(migrations, [])

@pytest.mark.parametrize(
    "nom",
    [
        "../001_exemple.sql",
        "001_exemple.txt",
        "migration_invalide.sql",
        "",
    ],
)
def test_comparer_migrations_refuse_nom_invalide(tmp_path, nom):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]
    migration = replace(migration, nom=nom)

    with pytest.raises(
        ValueError,
        match="Nom de migration invalide",
    ):
        comparer_migrations([migration], [])


def test_comparer_migrations_refuse_numero_incoherent(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]
    migration = replace(migration, numero=2)

    with pytest.raises(
        ValueError,
        match="Numéro de migration incohérent : 001_exemple.sql",
    ):
        comparer_migrations([migration], [])

@pytest.mark.parametrize(
    "checksum",
    [
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "A" * 64,
        "",
        None,
        123,
        "a" * 64 + "\n",
    ],
)
def test_comparer_migrations_refuse_checksum_inventaire_invalide(
    tmp_path,
    checksum,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]
    migration = replace(migration, checksum_sha256=checksum)

    with pytest.raises(
        ValueError,
        match="Empreinte SHA-256 de migration invalide",
    ):
        comparer_migrations([migration], [])

@pytest.mark.parametrize("nom", [None, 123, [], True])
def test_comparer_migrations_refuse_type_nom_invalide(tmp_path, nom):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]
    migration = replace(migration, nom=nom)

    with pytest.raises(
        ValueError,
        match="Nom de migration invalide",
    ):
        comparer_migrations([migration], [])


@pytest.mark.parametrize("numero", [True, 1.0, "1", None])
def test_comparer_migrations_refuse_type_numero_invalide(
    tmp_path,
    numero,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]
    migration = replace(migration, numero=numero)

    with pytest.raises(
        ValueError,
        match="Numéro de migration incohérent",
    ):
        comparer_migrations([migration], [])


@pytest.mark.parametrize("mode", [[], {}, 123, True])
def test_comparer_migrations_refuse_type_mode_invalide(mode):
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": mode,
    }

    with pytest.raises(
        ValueError,
        match="Mode de migration invalide : 001_exemple",
    ):
        comparer_migrations([], [enregistrement])


@pytest.mark.parametrize(
    ("champ", "message"),
    [
        ("migration_key", "Identifiant de migration invalide"),
        ("file_path", "Chemin de migration invalide"),
        ("checksum_sha256", "Empreinte SHA-256 invalide"),
        ("application_mode", "Mode de migration invalide"),
    ],
)
def test_comparer_migrations_refuse_champ_absent(champ, message):
    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": "baseline",
    }

    del enregistrement[champ]

    with pytest.raises(ValueError, match=message):
        comparer_migrations([], [enregistrement])


def test_comparer_migrations_accepte_baseline(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migration = decouvrir_migrations(tmp_path)[0]

    enregistrement = {
        "migration_key": "001_exemple",
        "file_path": "database/001_exemple.sql",
        "checksum_sha256": migration.checksum_sha256,
        "application_mode": "baseline",
    }

    resultat = comparer_migrations(
        [migration],
        [enregistrement],
    )

    assert resultat == [
        {
            "migration_key": "001_exemple",
            "statut": "conforme",
        }
    ]

def test_lire_manifeste_migrations_valide(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_premiere.sql\n"
        f"{'b' * 64}  database/002_seconde.sql\n",
        encoding="ascii",
    )

    resultat = lire_manifeste_migrations(chemin)

    assert resultat == {
        "001_premiere.sql": "a" * 64,
        "002_seconde.sql": "b" * 64,
    }


def test_lire_manifeste_migrations_fichier_absent(tmp_path):
    chemin = tmp_path / "inexistant.txt"

    with pytest.raises(
        ValueError,
        match="Manifeste de migrations introuvable",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_repertoire(tmp_path):
    with pytest.raises(
        ValueError,
        match="Manifeste de migrations introuvable",
    ):
        lire_manifeste_migrations(tmp_path)


def test_lire_manifeste_migrations_vide(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text("", encoding="ascii")

    with pytest.raises(
        ValueError,
        match="Manifeste de migrations vide",
    ):
        lire_manifeste_migrations(chemin)


@pytest.mark.parametrize(
    "ligne",
    [
        f"{'a' * 63}  database/001_exemple.sql",
        f"{'a' * 65}  database/001_exemple.sql",
        f"{'A' * 64}  database/001_exemple.sql",
        f"{'g' * 64}  database/001_exemple.sql",
        f"{'a' * 64} database/001_exemple.sql",
        f"{'a' * 64}   database/001_exemple.sql",
        f"{'a' * 64}\tdatabase/001_exemple.sql",
        f"{'a' * 64}  migrations/001_exemple.sql",
        f"{'a' * 64}  /database/001_exemple.sql",
        f"{'a' * 64}  database/../001_exemple.sql",
        f"{'a' * 64}  database/001_exemple.txt",
        f"{'a' * 64}  database/01_exemple.sql",
        f"{'a' * 64}  database/001_nom-invalide.sql",
        f"{'a' * 64}  database/001_exemple.sql ",
        "",
    ],
)
def test_lire_manifeste_migrations_ligne_invalide(
    tmp_path,
    ligne,
):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(f"{ligne}\n", encoding="ascii")

    with pytest.raises(
        ValueError,
        match="Ligne de manifeste invalide : 1",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_ligne_vide(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n\n",
        encoding="ascii",
    )

    with pytest.raises(
        ValueError,
        match="Ligne de manifeste invalide : 2",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_auxiliaire_interdite(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/002_exemple_test_grants.sql\n",
        encoding="ascii",
    )

    with pytest.raises(
        ValueError,
        match="Migration auxiliaire interdite",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_doublon(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n"
        f"{'a' * 64}  database/001_exemple.sql\n",
        encoding="ascii",
    )

    with pytest.raises(
        ValueError,
        match="Migration dupliquée dans le manifeste",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_numero_duplique(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_premiere.sql\n"
        f"{'b' * 64}  database/001_seconde.sql\n",
        encoding="ascii",
    )

    with pytest.raises(
        ValueError,
        match="Numéro dupliqué dans le manifeste : 001",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_encodage_invalide(tmp_path):
    chemin = tmp_path / "manifeste.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_épreuve.sql\n",
        encoding="utf-8",
    )

    with pytest.raises(UnicodeDecodeError):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_reel():
    racine = Path(__file__).resolve().parents[1]
    chemin = racine / "docs/audit/migrations_sha256.txt"

    manifeste = lire_manifeste_migrations(chemin)

    assert len(manifeste) == 22
    assert next(iter(manifeste)) == (
        "001_create_webauthn_credentials.sql"
    )
    assert next(reversed(manifeste)) == (
        "022_create_schema_migrations.sql"
    )
    assert [int(nom[:3]) for nom in manifeste] == list(
        range(1, 23)
    )

def test_valider_manifeste_migrations_conforme(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {
        chemin.name: calculer_checksum(chemin),
    }

    assert valider_manifeste_migrations(
        migrations,
        manifeste,
    ) is None


def test_valider_manifeste_migrations_manifeste_vide():
    with pytest.raises(
        ValueError,
        match="Manifeste de migrations vide",
    ):
        valider_manifeste_migrations([], {})


def test_valider_manifeste_migrations_inventaire_vide():
    manifeste = {"001_exemple.sql": "a" * 64}

    with pytest.raises(
        ValueError,
        match="Inventaire de migrations vide",
    ):
        valider_manifeste_migrations([], manifeste)


@pytest.mark.parametrize(
    "nom",
    [
        None,
        123,
        True,
        "",
        "exemple.sql",
        "01_exemple.sql",
        "001_exemple.txt",
        "001_nom-invalide.sql",
        "../001_exemple.sql",
        "database/001_exemple.sql",
    ],
)
def test_valider_manifeste_migrations_nom_invalide(
    tmp_path,
    nom,
):
    (tmp_path / "001_exemple.sql").write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {nom: "a" * 64}

    with pytest.raises(
        ValueError,
        match="Nom de migration invalide dans le manifeste",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_auxiliaire_interdite(
    tmp_path,
):
    (tmp_path / "001_exemple.sql").write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {
        "002_exemple_test_grants.sql": "a" * 64,
    }

    with pytest.raises(
        ValueError,
        match="Migration auxiliaire interdite",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_checksum_invalide(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {chemin.name: "invalide"}

    with pytest.raises(
        ValueError,
        match="Empreinte SHA-256 invalide",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_fichier_modifie(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    manifeste = {
        chemin.name: calculer_checksum(chemin),
    }

    chemin.write_text("SELECT 2;")
    migrations = decouvrir_migrations(tmp_path)

    with pytest.raises(
        ValueError,
        match=r"001_exemple \(integrite_invalide\)",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_fichier_manquant(
    tmp_path,
):
    chemin = tmp_path / "001_premiere.sql"
    chemin.write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {
        chemin.name: calculer_checksum(chemin),
        "002_seconde.sql": "b" * 64,
    }

    with pytest.raises(
        ValueError,
        match=r"002_seconde \(inconnue\)",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_fichier_supplementaire(
    tmp_path,
):
    chemin = tmp_path / "001_premiere.sql"
    chemin.write_text("SELECT 1;")

    manifeste = {
        chemin.name: calculer_checksum(chemin),
    }

    (tmp_path / "002_seconde.sql").write_text("SELECT 2;")
    migrations = decouvrir_migrations(tmp_path)

    with pytest.raises(
        ValueError,
        match=r"002_seconde \(non_enregistree\)",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_inventaire_duplique(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {
        chemin.name: calculer_checksum(chemin),
    }

    migrations.append(migrations[0])

    with pytest.raises(
        ValueError,
        match="Migration présente en double",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_numero_incoherent(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_text("SELECT 1;")

    migrations = decouvrir_migrations(tmp_path)
    manifeste = {
        chemin.name: calculer_checksum(chemin),
    }

    migrations[0] = replace(migrations[0], numero=2)

    with pytest.raises(
        ValueError,
        match="Numéro de migration incohérent",
    ):
        valider_manifeste_migrations(
            migrations,
            manifeste,
        )


def test_valider_manifeste_migrations_reel():
    racine = Path(__file__).resolve().parents[1]

    migrations = decouvrir_migrations(
        racine / "database",
    )

    manifeste = lire_manifeste_migrations(
        racine / "docs/audit/migrations_sha256.txt",
    )

    inventaire = classer_migrations(migrations)

    manifeste_evolutif = lire_manifeste_migrations(
        racine / "docs/audit/migrations_evolutives_sha256.txt",
    )

    assert len(migrations) == 24
    assert len(inventaire.historiques) == len(manifeste) == 22
    assert len(inventaire.evolutives) == len(manifeste_evolutif) == 2

    assert valider_manifeste_migrations(
        list(inventaire.historiques),
        manifeste,
    ) is None

    assert valider_manifeste_migrations(
        list(inventaire.evolutives),
        manifeste_evolutif,
    ) is None

def construire_perimetre_baseline(tmp_path, numeros):
    """Construit un inventaire et un manifeste SQL de test."""

    for numero in numeros:
        chemin = tmp_path / f"{numero:03d}_exemple.sql"
        chemin.write_text(
            f"SELECT {numero};",
            encoding="ascii",
        )

    migrations = decouvrir_migrations(tmp_path)

    manifeste = {
        migration.nom: migration.checksum_sha256
        for migration in migrations
    }

    return migrations, manifeste


def test_valider_perimetre_baseline_conforme(tmp_path):
    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        range(1, 23),
    )

    assert valider_perimetre_baseline(
        migrations,
        manifeste,
    ) is None


@pytest.mark.parametrize(
    "numero_manquant",
    [1, 10, 22],
)
def test_valider_perimetre_baseline_migration_manquante(
    tmp_path,
    numero_manquant,
):
    numeros = [
        numero
        for numero in range(1, 23)
        if numero != numero_manquant
    ]

    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        numeros,
    )

    with pytest.raises(
        ValueError,
        match=(
            "Migrations historiques manquantes : "
            f"{numero_manquant:03d}"
        ),
    ):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )


def test_valider_perimetre_baseline_plusieurs_manquantes(
    tmp_path,
):
    numeros = [
        numero
        for numero in range(1, 23)
        if numero not in {1, 10, 22}
    ]

    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        numeros,
    )

    with pytest.raises(
        ValueError,
        match="Migrations historiques manquantes : 001, 010, 022",
    ):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )


@pytest.mark.parametrize(
    "numero_supplementaire",
    [24, 23, 999],
)
def test_valider_perimetre_baseline_hors_perimetre(
    tmp_path,
    numero_supplementaire,
):
    numeros = [
        *range(1, 23),
        numero_supplementaire,
    ]

    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        numeros,
    )

    with pytest.raises(
        ValueError,
        match=(
            "Migrations hors périmètre historique : "
            f"{numero_supplementaire:03d}"
        ),
    ):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )


def test_valider_perimetre_baseline_plusieurs_supplementaires(
    tmp_path,
):
    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        [24, *range(1, 23), 23],
    )

    with pytest.raises(
        ValueError,
        match="Migrations hors périmètre historique : 023, 024",
    ):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )


def test_valider_perimetre_baseline_integrite_invalide(
    tmp_path,
):
    migrations, manifeste = construire_perimetre_baseline(
        tmp_path,
        range(1, 23),
    )

    manifeste["010_exemple.sql"] = "0" * 64

    with pytest.raises(
        ValueError,
        match=r"010_exemple \(integrite_invalide\)",
    ):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )


def test_valider_perimetre_baseline_reel():
    racine = Path(__file__).resolve().parents[1]

    migrations = decouvrir_migrations(
        racine / "database",
    )

    manifeste = lire_manifeste_migrations(
        racine / "docs/audit/migrations_sha256.txt",
    )

    inventaire = classer_migrations(migrations)

    assert len(inventaire.historiques) == 22

    assert valider_perimetre_baseline(
        list(inventaire.historiques),
        manifeste,
    ) is None

    manifeste_evolutif = lire_manifeste_migrations(
        racine / "docs/audit/migrations_evolutives_sha256.txt",
    )

    assert valider_perimetre_evolutif(
        list(inventaire.evolutives),
        manifeste_evolutif,
    ) is None

def test_calculer_checksum_lien_symbolique(tmp_path):
    cible = tmp_path / "cible.sql"
    cible.write_text("SELECT 1;", encoding="ascii")

    lien = tmp_path / "001_exemple.sql"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        calculer_checksum(lien)


def test_calculer_checksum_lien_symbolique_casse(tmp_path):
    cible = tmp_path / "absent.sql"

    lien = tmp_path / "001_exemple.sql"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        calculer_checksum(lien)


def test_decouvrir_migrations_repertoire_symbolique(tmp_path):
    cible = tmp_path / "migrations"
    cible.mkdir()

    (cible / "001_exemple.sql").write_text(
        "SELECT 1;",
        encoding="ascii",
    )

    lien = tmp_path / "database"
    lien.symlink_to(cible, target_is_directory=True)

    with pytest.raises(
        ValueError,
        match="Répertoire symbolique interdit",
    ):
        decouvrir_migrations(lien)


def test_decouvrir_migrations_fichier_symbolique(tmp_path):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    cible = tmp_path / "externe.sql"
    cible.write_text("SELECT 1;", encoding="ascii")

    lien = repertoire / "001_exemple.sql"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        decouvrir_migrations(repertoire)


def test_decouvrir_migrations_lien_symbolique_casse(tmp_path):
    cible = tmp_path / "absent.sql"

    lien = tmp_path / "001_exemple.sql"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        decouvrir_migrations(tmp_path)


def test_decouvrir_migrations_lien_symbolique_repertoire(
    tmp_path,
):
    cible = tmp_path / "repertoire"
    cible.mkdir()

    lien = tmp_path / "001_exemple.sql"
    lien.symlink_to(cible, target_is_directory=True)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        decouvrir_migrations(tmp_path)


def test_lire_manifeste_migrations_lien_symbolique(tmp_path):
    cible = tmp_path / "manifeste_original.txt"
    cible.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n",
        encoding="ascii",
    )

    lien = tmp_path / "migrations_sha256.txt"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Manifeste symbolique interdit",
    ):
        lire_manifeste_migrations(lien)


def test_lire_manifeste_migrations_lien_symbolique_casse(
    tmp_path,
):
    cible = tmp_path / "manifeste_absent.txt"

    lien = tmp_path / "migrations_sha256.txt"
    lien.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Manifeste symbolique interdit",
    ):
        lire_manifeste_migrations(lien)


def test_decouvrir_migrations_lien_symbolique_auxiliaire(
    tmp_path,
):
    migration = tmp_path / "001_exemple.sql"
    migration.write_text("SELECT 1;", encoding="ascii")

    lien = tmp_path / "002_exemple_test_grants.sql"
    lien.symlink_to(migration)

    migrations = decouvrir_migrations(tmp_path)

    assert len(migrations) == 1
    assert migrations[0].nom == migration.name


def test_decouvrir_migrations_lien_symbolique_non_conforme(
    tmp_path,
):
    migration = tmp_path / "001_exemple.sql"
    migration.write_text("SELECT 1;", encoding="ascii")

    lien = tmp_path / "exemple.sql"
    lien.symlink_to(migration)

    migrations = decouvrir_migrations(tmp_path)

    assert len(migrations) == 1
    assert migrations[0].nom == migration.name

@pytest.mark.parametrize(
    "contenu",
    [
        b"",
        b"SELECT 1;",
        b"\x00\x01\xff\xfe",
        b"A" * 65536,
        b"B" * 65537,
        b"C" * 200000,
    ],
)
def test_lire_fichier_securise_contenu(
    tmp_path,
    contenu,
):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(contenu)

    assert lire_fichier_securise(chemin) == contenu


def test_lire_fichier_securise_chemin_relatif(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    monkeypatch.chdir(tmp_path)

    assert lire_fichier_securise(
        Path("exemple.sql"),
    ) == b"SELECT 1;"


def test_lire_fichier_securise_repertoires_imbriques(
    tmp_path,
):
    repertoire = tmp_path / "niveau1" / "niveau2"
    repertoire.mkdir(parents=True)

    chemin = repertoire / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    assert lire_fichier_securise(
        chemin,
    ) == b"SELECT 1;"

def test_lire_fichier_securise_remontee_interdite(
    tmp_path,
):
    repertoire = tmp_path / "niveau1"
    repertoire.mkdir()

    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    chemin_invalide = repertoire / ".." / chemin.name

    with pytest.raises(
        ValueError,
        match="Chemin contenant une remontée interdite",
    ):
        lire_fichier_securise(chemin_invalide)


def test_lire_fichier_securise_racine_interdite():
    with pytest.raises(
        ValueError,
        match="Chemin de fichier invalide",
    ):
        lire_fichier_securise(Path("/"))


def test_lire_fichier_securise_fichier_absent(tmp_path):
    chemin = tmp_path / "absent.sql"

    with pytest.raises(FileNotFoundError):
        lire_fichier_securise(chemin)


def test_lire_fichier_securise_parent_absent(tmp_path):
    chemin = tmp_path / "absent" / "exemple.sql"

    with pytest.raises(FileNotFoundError):
        lire_fichier_securise(chemin)


def test_lire_fichier_securise_parent_non_repertoire(
    tmp_path,
):
    parent = tmp_path / "parent"
    parent.write_bytes(b"SELECT 1;")

    with pytest.raises(NotADirectoryError):
        lire_fichier_securise(
            parent / "exemple.sql",
        )

@pytest.mark.parametrize(
    "cible_existante",
    [True, False],
)
def test_lire_fichier_securise_lien_symbolique(
    tmp_path,
    cible_existante,
):
    cible = tmp_path / "cible.sql"

    if cible_existante:
        cible.write_bytes(b"SELECT 1;")

    lien = tmp_path / "exemple.sql"
    lien.symlink_to(cible)

    with pytest.raises(OSError):
        lire_fichier_securise(lien)


def test_lire_fichier_securise_parent_symbolique(
    tmp_path,
):
    cible = tmp_path / "repertoire"
    cible.mkdir()

    chemin = cible / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    with pytest.raises(OSError):
        lire_fichier_securise(
            lien / chemin.name,
        )


def test_lire_fichier_securise_lien_physique(tmp_path):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lien = tmp_path / "copie.sql"
    os.link(chemin, lien)

    with pytest.raises(
        ValueError,
        match="Nombre de liens physiques invalide",
    ):
        lire_fichier_securise(chemin)


def test_lire_fichier_securise_repertoire(tmp_path):
    chemin = tmp_path / "exemple.sql"
    chemin.mkdir()

    with pytest.raises(
        ValueError,
        match="Fichier non régulier interdit",
    ):
        lire_fichier_securise(chemin)


def test_lire_fichier_securise_fifo(tmp_path):
    chemin = tmp_path / "exemple.sql"
    os.mkfifo(chemin)

    with pytest.raises(
        ValueError,
        match="Fichier non régulier interdit",
    ):
        lire_fichier_securise(chemin)

def test_lire_fichier_securise_modification_concurrente(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lecture_originale = os.read

    def lire_et_modifier(descripteur, taille):
        contenu = lecture_originale(
            descripteur,
            taille,
        )

        if contenu:
            chemin.write_bytes(b"")

        return contenu

    monkeypatch.setattr(
        os,
        "read",
        lire_et_modifier,
    )

    with pytest.raises(
        ValueError,
        match="Fichier modifié pendant la lecture",
    ):
        lire_fichier_securise(chemin)


def test_lire_fichier_securise_erreur_lecture(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    descripteurs = []

    def lecture_en_erreur(descripteur, taille):
        descripteurs.append(descripteur)
        raise OSError("Erreur de lecture simulée")

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "read",
            lecture_en_erreur,
        )

        with pytest.raises(
            OSError,
            match="Erreur de lecture simulée",
        ):
            lire_fichier_securise(chemin)

    assert len(descripteurs) == 1

    with pytest.raises(OSError):
        os.fstat(descripteurs[0])


def test_lire_fichier_securise_fermeture_descripteurs(
    tmp_path,
):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    repertoire_fd = Path("/proc/self/fd")
    avant = len(list(repertoire_fd.iterdir()))

    for _ in range(10):
        assert lire_fichier_securise(
            chemin,
        ) == b"SELECT 1;"

        with pytest.raises(FileNotFoundError):
            lire_fichier_securise(
                tmp_path / "absent.sql",
            )

    apres = len(list(repertoire_fd.iterdir()))

    assert apres == avant

def test_calculer_checksum_parent_symbolique(tmp_path):
    cible = tmp_path / "repertoire"
    cible.mkdir()

    chemin = cible / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    with pytest.raises(OSError):
        calculer_checksum(lien / chemin.name)


def test_calculer_checksum_lien_physique(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    os.link(
        chemin,
        tmp_path / "copie.sql",
    )

    with pytest.raises(
        ValueError,
        match="Nombre de liens physiques invalide",
    ):
        calculer_checksum(chemin)


def test_calculer_checksum_modification_concurrente(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lecture_originale = os.read

    def lire_et_modifier(descripteur, taille):
        contenu = lecture_originale(
            descripteur,
            taille,
        )

        if contenu:
            chemin.write_bytes(b"")

        return contenu

    monkeypatch.setattr(
        os,
        "read",
        lire_et_modifier,
    )

    with pytest.raises(
        ValueError,
        match="Fichier modifié pendant la lecture",
    ):
        calculer_checksum(chemin)

def test_lire_manifeste_migrations_parent_symbolique(
    tmp_path,
):
    cible = tmp_path / "audit"
    cible.mkdir()

    chemin = cible / "migrations_sha256.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n",
        encoding="ascii",
    )

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    with pytest.raises(OSError):
        lire_manifeste_migrations(
            lien / chemin.name,
        )


def test_lire_manifeste_migrations_lien_physique(
    tmp_path,
):
    chemin = tmp_path / "migrations_sha256.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n",
        encoding="ascii",
    )

    os.link(
        chemin,
        tmp_path / "copie.txt",
    )

    with pytest.raises(
        ValueError,
        match="Nombre de liens physiques invalide",
    ):
        lire_manifeste_migrations(chemin)


def test_lire_manifeste_migrations_modification_concurrente(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "migrations_sha256.txt"
    chemin.write_text(
        f"{'a' * 64}  database/001_exemple.sql\n",
        encoding="ascii",
    )

    lecture_originale = os.read

    def lire_et_modifier(descripteur, taille):
        contenu = lecture_originale(
            descripteur,
            taille,
        )

        if contenu:
            chemin.write_bytes(b"")

        return contenu

    monkeypatch.setattr(
        os,
        "read",
        lire_et_modifier,
    )

    with pytest.raises(
        ValueError,
        match="Fichier modifié pendant la lecture",
    ):
        lire_manifeste_migrations(chemin)

def test_decouvrir_migrations_lien_physique(tmp_path):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    os.link(
        chemin,
        tmp_path / "copie.sql",
    )

    with pytest.raises(
        ValueError,
        match="Nombre de liens physiques invalide",
    ):
        decouvrir_migrations(tmp_path)


def test_decouvrir_migrations_parent_symbolique(
    tmp_path,
):
    cible = tmp_path / "projet"
    cible.mkdir()

    repertoire = cible / "database"
    repertoire.mkdir()

    chemin = repertoire / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    with pytest.raises(OSError):
        decouvrir_migrations(
            lien / "database",
        )

def test_ouvrir_repertoire_securise_conforme(tmp_path):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    descripteur = ouvrir_repertoire_securise(repertoire)

    try:
        informations = os.fstat(descripteur)
        attendu = repertoire.stat()

        assert informations.st_ino == attendu.st_ino
        assert informations.st_dev == attendu.st_dev
        assert os.listdir(descripteur) == []
        assert not os.get_inheritable(descripteur)

    finally:
        os.close(descripteur)


def test_ouvrir_repertoire_securise_racine():
    descripteur = ouvrir_repertoire_securise(Path("/"))

    try:
        assert os.fstat(descripteur).st_ino == Path("/").stat().st_ino

    finally:
        os.close(descripteur)


def test_ouvrir_repertoire_securise_relatif(
    tmp_path,
    monkeypatch,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    monkeypatch.chdir(tmp_path)

    descripteur = ouvrir_repertoire_securise(
        Path("database"),
    )

    try:
        assert os.listdir(descripteur) == []

    finally:
        os.close(descripteur)


def test_ouvrir_repertoire_securise_remontee_interdite(
    tmp_path,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    with pytest.raises(
        ValueError,
        match="Chemin contenant une remontée interdite",
    ):
        ouvrir_repertoire_securise(
            repertoire / "..",
        )


def test_ouvrir_repertoire_securise_absent(tmp_path):
    with pytest.raises(FileNotFoundError):
        ouvrir_repertoire_securise(
            tmp_path / "absent",
        )


def test_ouvrir_repertoire_securise_fichier(tmp_path):
    chemin = tmp_path / "exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    with pytest.raises(NotADirectoryError):
        ouvrir_repertoire_securise(chemin)


@pytest.mark.parametrize(
    "cible_existante",
    [True, False],
)
def test_ouvrir_repertoire_securise_lien_symbolique(
    tmp_path,
    cible_existante,
):
    cible = tmp_path / "database"

    if cible_existante:
        cible.mkdir()

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    with pytest.raises(OSError):
        ouvrir_repertoire_securise(lien)


def test_decouvrir_migrations_parent_symbolique_vide(
    tmp_path,
):
    cible = tmp_path / "projet"
    cible.mkdir()

    repertoire = cible / "database"
    repertoire.mkdir()

    lien = tmp_path / "lien"
    lien.symlink_to(
        cible,
        target_is_directory=True,
    )

    assert decouvrir_migrations(repertoire) == []

    with pytest.raises(OSError):
        decouvrir_migrations(
            lien / "database",
        )


def test_decouvrir_migrations_remontee_interdite(
    tmp_path,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    with pytest.raises(
        ValueError,
        match="Chemin contenant une remontée interdite",
    ):
        decouvrir_migrations(
            repertoire / ".." / "database",
        )

def test_decouvrir_migrations_erreur_enumeration(
    tmp_path,
    monkeypatch,
):
    descripteurs = []

    def enumeration_en_erreur(descripteur):
        descripteurs.append(descripteur)
        raise OSError("Erreur enumeration simulee")

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumeration_en_erreur,
        )

        with pytest.raises(
            OSError,
            match="Erreur enumeration simulee",
        ):
            decouvrir_migrations(tmp_path)

    assert len(descripteurs) == 1

    with pytest.raises(OSError):
        os.fstat(descripteurs[0])


def test_ouvrir_repertoire_securise_fermeture_sur_erreur(
    tmp_path,
):
    repertoire_fd = Path("/proc/self/fd")
    avant = len(list(repertoire_fd.iterdir()))

    for _ in range(10):
        with pytest.raises(FileNotFoundError):
            ouvrir_repertoire_securise(
                tmp_path / "absent",
            )

    apres = len(list(repertoire_fd.iterdir()))

    assert apres == avant


def test_decouvrir_migrations_fermeture_descripteurs(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    repertoire_fd = Path("/proc/self/fd")
    avant = len(list(repertoire_fd.iterdir()))

    for _ in range(10):
        migrations = decouvrir_migrations(tmp_path)

        assert len(migrations) == 1
        assert migrations[0].nom == chemin.name

    apres = len(list(repertoire_fd.iterdir()))

    assert apres == avant

@pytest.mark.parametrize(
    "nom",
    [
        "",
        ".",
        "..",
        "../exemple.sql",
        "/exemple.sql",
        "sous_repertoire/exemple.sql",
    ],
)
def test_lire_fichier_depuis_repertoire_nom_invalide(
    tmp_path,
    nom,
):
    descripteur = ouvrir_repertoire_securise(tmp_path)

    try:
        with pytest.raises(
            ValueError,
            match="Nom de fichier invalide",
        ):
            _lire_fichier_depuis_repertoire(
                descripteur,
                nom,
                tmp_path / nom,
            )

        assert os.listdir(descripteur) == []

    finally:
        os.close(descripteur)

@pytest.mark.parametrize(
    "operation",
    ["substitution", "modification"],
)
def test_decouvrir_migrations_modification_avant_lecture(
    tmp_path,
    monkeypatch,
    operation,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    remplacement = tmp_path / "remplacement.tmp"
    remplacement.write_bytes(b"SELECT 999;")

    ouverture_originale = os.open
    descripteurs = []

    def ouvrir_et_modifier(
        nom,
        options,
        *args,
        **kwargs,
    ):
        if (
            nom == chemin.name
            and kwargs.get("dir_fd") is not None
        ):
            if operation == "substitution":
                remplacement.replace(chemin)
            else:
                chemin.write_bytes(b"SELECT 123456;")

            descripteur = ouverture_originale(
                nom,
                options,
                *args,
                **kwargs,
            )

            descripteurs.append(descripteur)

            return descripteur

        return ouverture_originale(
            nom,
            options,
            *args,
            **kwargs,
        )

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "open",
            ouvrir_et_modifier,
        )

        with pytest.raises(
            ValueError,
            match="Fichier modifié avant la lecture",
        ):
            decouvrir_migrations(tmp_path)

    assert len(descripteurs) == 1

    with pytest.raises(OSError):
        os.fstat(descripteurs[0])


def test_decouvrir_migrations_ancrage_physique(
    tmp_path,
    monkeypatch,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    archive = tmp_path / "database_initial"

    nom = "001_exemple.sql"
    contenu_initial = b"SELECT 1;"
    contenu_substitue = b"SELECT 999;"

    (repertoire / nom).write_bytes(contenu_initial)

    enumeration_originale = os.listdir
    lecture_originale = os.read

    contenus_lus = []

    def enumerer_et_substituer(descripteur):
        noms = enumeration_originale(descripteur)

        repertoire.rename(archive)
        repertoire.mkdir()

        (repertoire / nom).write_bytes(
            contenu_substitue,
        )

        return noms

    def lire_et_enregistrer(descripteur, taille):
        contenu = lecture_originale(
            descripteur,
            taille,
        )

        contenus_lus.append(contenu)

        return contenu

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumerer_et_substituer,
        )

        contexte.setattr(
            os,
            "read",
            lire_et_enregistrer,
        )

        with pytest.raises(
            ValueError,
            match="Répertoire modifié pendant l'inventaire",
        ):
            decouvrir_migrations(repertoire)

    assert b"".join(contenus_lus) == contenu_initial
    assert (archive / nom).read_bytes() == contenu_initial
    assert (repertoire / nom).read_bytes() == contenu_substitue


def test_decouvrir_migrations_modification_pendant_lecture(
    tmp_path,
    monkeypatch,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    lecture_originale = os.read

    def lire_et_modifier(descripteur, taille):
        contenu = lecture_originale(
            descripteur,
            taille,
        )

        if contenu:
            chemin.write_bytes(b"")

        return contenu

    monkeypatch.setattr(
        os,
        "read",
        lire_et_modifier,
    )

    with pytest.raises(
        ValueError,
        match="Fichier modifié pendant la lecture",
    ):
        decouvrir_migrations(tmp_path)

@pytest.mark.parametrize(
    "nombre",
    [1, 3, 22],
)
def test_decouvrir_migrations_nombre_ouvertures_repertoire(
    tmp_path,
    monkeypatch,
    nombre,
):
    import migration_manager

    for numero in range(1, nombre + 1):
        chemin = tmp_path / f"{numero:03d}_exemple.sql"
        chemin.write_bytes(
            f"SELECT {numero};".encode("ascii"),
        )

    ouverture_originale = (
        migration_manager.ouvrir_repertoire_securise
    )

    ouvertures = []

    def ouvrir_et_compter(repertoire):
        ouvertures.append(repertoire)

        return ouverture_originale(repertoire)

    monkeypatch.setattr(
        migration_manager,
        "ouvrir_repertoire_securise",
        ouvrir_et_compter,
    )

    migrations = decouvrir_migrations(tmp_path)

    assert len(migrations) == nombre
    assert ouvertures == [tmp_path, tmp_path]

@pytest.mark.parametrize(
    "nombre",
    [1, 3],
)
def test_revalider_inventaire_migrations_conforme(
    tmp_path,
    nombre,
):
    for numero in range(1, nombre + 1):
        chemin = tmp_path / f"{numero:03d}_exemple.sql"
        chemin.write_bytes(
            f"SELECT {numero};".encode("ascii"),
        )

    initial = decouvrir_migrations(tmp_path)

    actuel = revalider_inventaire_migrations(
        tmp_path,
        initial,
    )

    assert actuel == initial
    assert actuel is not initial
    assert len(actuel) == nombre

    for ancienne, nouvelle in zip(
        initial,
        actuel,
        strict=True,
    ):
        assert ancienne is not nouvelle


def test_revalider_inventaire_migrations_ordre(
    tmp_path,
):
    for numero in range(1, 4):
        chemin = tmp_path / f"{numero:03d}_exemple.sql"
        chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)
    inverse = list(reversed(initial))

    actuel = revalider_inventaire_migrations(
        tmp_path,
        inverse,
    )

    assert actuel == initial
    assert inverse == list(reversed(initial))


def test_revalider_inventaire_migrations_chemin_absolu(
    tmp_path,
    monkeypatch,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    chemin = repertoire / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    monkeypatch.chdir(tmp_path)

    initial = decouvrir_migrations(repertoire)

    actuel = revalider_inventaire_migrations(
        Path("database"),
        initial,
    )

    assert len(actuel) == 1
    assert actuel[0].chemin == Path(
        "database/001_exemple.sql",
    )
    assert actuel[0].chemin.absolute() == chemin
    assert (
        actuel[0].checksum_sha256
        == initial[0].checksum_sha256
    )

def test_revalider_inventaire_migrations_vide(
    tmp_path,
):
    with pytest.raises(
        ValueError,
        match="Inventaire de migrations vide",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            [],
        )


def test_revalider_inventaire_migrations_doublon(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    with pytest.raises(
        ValueError,
        match="Migration présente en double",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            initial + initial,
        )


@pytest.mark.parametrize(
    ("champ", "valeur", "message"),
    [
        (
            "numero",
            2,
            "Numéro de migration incohérent",
        ),
        (
            "numero",
            True,
            "Numéro de migration incohérent",
        ),
        (
            "nom",
            "exemple.sql",
            "Nom de migration invalide",
        ),
        (
            "checksum_sha256",
            "invalide",
            "Empreinte SHA-256 de migration invalide",
        ),
    ],
)
def test_revalider_inventaire_migrations_structure(
    tmp_path,
    champ,
    valeur,
    message,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    migration = replace(
        initial[0],
        **{champ: valeur},
    )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_inventaire_migrations(
            tmp_path,
            [migration],
        )

@pytest.mark.parametrize(
    "scenario",
    [
        "autre_repertoire",
        "autre_fichier",
        "type_invalide",
    ],
)
def test_revalider_inventaire_migrations_chemin_incoherent(
    tmp_path,
    scenario,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    if scenario == "autre_repertoire":
        chemin_invalide = (
            tmp_path / "autre" / chemin.name
        )
    elif scenario == "autre_fichier":
        chemin_invalide = (
            tmp_path / "002_exemple.sql"
        )
    else:
        chemin_invalide = str(chemin)

    migration = replace(
        initial[0],
        chemin=chemin_invalide,
    )

    with pytest.raises(
        ValueError,
        match="Chemin de migration incohérent",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            [migration],
        )

@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (
            "suppression",
            "Migrations disparues depuis l'inventaire",
        ),
        (
            "ajout",
            "Migrations ajoutées depuis l'inventaire",
        ),
        (
            "renommage",
            "Migrations disparues depuis l'inventaire",
        ),
        (
            "modification",
            "Migration modifiée depuis l'inventaire",
        ),
        (
            "troncature",
            "Migration modifiée depuis l'inventaire",
        ),
    ],
)
def test_revalider_inventaire_migrations_divergence(
    tmp_path,
    operation,
    message,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    if operation == "suppression":
        chemin.unlink()
    elif operation == "ajout":
        nouveau = tmp_path / "002_exemple.sql"
        nouveau.write_bytes(b"SELECT 2;")
    elif operation == "renommage":
        chemin.rename(
            tmp_path / "001_renommee.sql",
        )
    elif operation == "modification":
        chemin.write_bytes(b"SELECT 2;")
    else:
        chemin.write_bytes(b"")

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_inventaire_migrations(
            tmp_path,
            initial,
        )

@pytest.mark.parametrize(
    "cible_existante",
    [True, False],
)
def test_revalider_inventaire_migrations_lien_symbolique(
    tmp_path,
    cible_existante,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    cible = tmp_path / "cible.tmp"

    if cible_existante:
        cible.write_bytes(b"SELECT 1;")

    chemin.unlink()
    chemin.symlink_to(cible)

    with pytest.raises(
        ValueError,
        match="Lien symbolique interdit",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            initial,
        )


def test_revalider_inventaire_migrations_lien_physique(
    tmp_path,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    os.link(
        chemin,
        tmp_path / "copie.tmp",
    )

    with pytest.raises(
        ValueError,
        match="Nombre de liens physiques invalide",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            initial,
        )


@pytest.mark.parametrize(
    "type_objet",
    ["repertoire", "fifo"],
)
def test_revalider_inventaire_migrations_non_reguliere(
    tmp_path,
    type_objet,
):
    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    initial = decouvrir_migrations(tmp_path)

    chemin.unlink()

    if type_objet == "repertoire":
        chemin.mkdir()
    else:
        os.mkfifo(chemin)

    with pytest.raises(
        ValueError,
        match="Migrations disparues depuis l'inventaire",
    ):
        revalider_inventaire_migrations(
            tmp_path,
            initial,
        )

def test_revalider_inventaire_migrations_repertoire_substitue(
    tmp_path,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    nom = "001_exemple.sql"

    (repertoire / nom).write_bytes(
        b"SELECT 1;",
    )

    initial = decouvrir_migrations(repertoire)

    repertoire.rename(
        tmp_path / "database_initial",
    )

    repertoire.mkdir()

    (repertoire / nom).write_bytes(
        b"SELECT 2;",
    )

    with pytest.raises(
        ValueError,
        match="Migration modifiée depuis l'inventaire",
    ):
        revalider_inventaire_migrations(
            repertoire,
            initial,
        )


def test_revalider_inventaire_migrations_reel():
    racine = Path(__file__).resolve().parents[1]
    repertoire = racine / "database"

    initial = decouvrir_migrations(repertoire)

    actuel = revalider_inventaire_migrations(
        repertoire,
        initial,
    )

    manifeste = lire_manifeste_migrations(
        racine / "docs/audit/migrations_sha256.txt",
    )

    inventaire = classer_migrations(actuel)

    valider_perimetre_baseline(
        list(inventaire.historiques),
        manifeste,
    )

    manifeste_evolutif = lire_manifeste_migrations(
        racine / "docs/audit/migrations_evolutives_sha256.txt",
    )

    valider_perimetre_evolutif(
        list(inventaire.evolutives),
        manifeste_evolutif,
    )

    assert len(inventaire.historiques) == 22
    assert len(inventaire.evolutives) == 2
    assert len(actuel) == 24
    assert actuel == initial
    assert actuel is not initial

@pytest.mark.parametrize(
    "operation",
    ["ajout", "suppression", "renommage"],
)
def test_decouvrir_migrations_identite_entrees(
    tmp_path,
    monkeypatch,
    operation,
):
    migration = tmp_path / "001_exemple.sql"
    migration.write_bytes(b"SELECT 1;")

    auxiliaire = tmp_path / "auxiliaire.tmp"
    auxiliaire.write_bytes(b"Initial")

    enumeration_originale = os.listdir

    def enumerer_et_modifier(descripteur):
        noms = enumeration_originale(descripteur)

        if operation == "ajout":
            nouveau = tmp_path / "nouveau.tmp"
            nouveau.write_bytes(b"Nouveau")
        elif operation == "suppression":
            auxiliaire.unlink()
        else:
            auxiliaire.rename(
                tmp_path / "renomme.tmp",
            )

        return noms

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumerer_et_modifier,
        )

        with pytest.raises(
            ValueError,
            match="Répertoire modifié pendant l'inventaire",
        ):
            decouvrir_migrations(tmp_path)

def test_decouvrir_migrations_identite_permissions(
    tmp_path,
    monkeypatch,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir(mode=0o700)

    chemin = repertoire / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    enumeration_originale = os.listdir

    def enumerer_et_modifier(descripteur):
        noms = enumeration_originale(descripteur)

        repertoire.chmod(0o750)

        return noms

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumerer_et_modifier,
        )

        with pytest.raises(
            ValueError,
            match="Répertoire modifié pendant l'inventaire",
        ):
            decouvrir_migrations(repertoire)

@pytest.mark.parametrize(
    "substitution",
    ["symbolique", "contenu_identique"],
)
def test_decouvrir_migrations_identite_substitution(
    tmp_path,
    monkeypatch,
    substitution,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    archive = tmp_path / "database_initial"

    nom = "001_exemple.sql"
    contenu = b"SELECT 1;"

    (repertoire / nom).write_bytes(contenu)

    enumeration_originale = os.listdir

    def enumerer_et_substituer(descripteur):
        noms = enumeration_originale(descripteur)

        repertoire.rename(archive)

        if substitution == "symbolique":
            repertoire.symlink_to(
                archive,
                target_is_directory=True,
            )
        else:
            repertoire.mkdir()

            (repertoire / nom).write_bytes(
                contenu,
            )

        return noms

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumerer_et_substituer,
        )

        if substitution == "symbolique":
            with pytest.raises(OSError):
                decouvrir_migrations(repertoire)
        else:
            with pytest.raises(
                ValueError,
                match="Répertoire modifié pendant l'inventaire",
            ):
                decouvrir_migrations(repertoire)

def test_revalider_inventaire_migrations_identite_concurrente(
    tmp_path,
    monkeypatch,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    archive = tmp_path / "database_initial"

    nom = "001_exemple.sql"
    contenu = b"SELECT 1;"

    (repertoire / nom).write_bytes(contenu)

    initial = decouvrir_migrations(repertoire)

    enumeration_originale = os.listdir

    def enumerer_et_substituer(descripteur):
        noms = enumeration_originale(descripteur)

        repertoire.rename(archive)
        repertoire.mkdir()

        (repertoire / nom).write_bytes(contenu)

        return noms

    with monkeypatch.context() as contexte:
        contexte.setattr(
            os,
            "listdir",
            enumerer_et_substituer,
        )

        with pytest.raises(
            ValueError,
            match="Répertoire modifié pendant l'inventaire",
        ):
            revalider_inventaire_migrations(
                repertoire,
                initial,
            )

@pytest.mark.parametrize(
    "scenario",
    [
        "ouverture_finale",
        "fstat_final",
        "fstat_initial",
    ],
)
def test_decouvrir_migrations_identite_erreur_systeme(
    tmp_path,
    monkeypatch,
    scenario,
):
    import migration_manager

    chemin = tmp_path / "001_exemple.sql"
    chemin.write_bytes(b"SELECT 1;")

    ouverture_originale = (
        migration_manager.ouvrir_repertoire_securise
    )

    fstat_original = os.fstat

    descripteurs = []
    appels = []

    def ouvrir_et_enregistrer(repertoire):
        appels.append(repertoire)

        if (
            len(appels) == 2
            and scenario == "ouverture_finale"
        ):
            raise OSError(
                "Erreur identite simulee",
            )

        descripteur = ouverture_originale(
            repertoire,
        )

        descripteurs.append(descripteur)

        return descripteur

    def fstat_et_controler(descripteur):
        if len(descripteurs) == 2:
            if (
                scenario == "fstat_final"
                and descripteur == descripteurs[1]
            ):
                raise OSError(
                    "Erreur identite simulee",
                )

            if (
                scenario == "fstat_initial"
                and descripteur == descripteurs[0]
            ):
                raise OSError(
                    "Erreur identite simulee",
                )

        return fstat_original(descripteur)

    repertoire_fd = Path("/proc/self/fd")
    avant = len(list(repertoire_fd.iterdir()))

    with monkeypatch.context() as contexte:
        contexte.setattr(
            migration_manager,
            "ouvrir_repertoire_securise",
            ouvrir_et_enregistrer,
        )

        contexte.setattr(
            os,
            "fstat",
            fstat_et_controler,
        )

        with pytest.raises(
            OSError,
            match="Erreur identite simulee",
        ):
            decouvrir_migrations(tmp_path)

    assert len(appels) == 2

    if scenario == "ouverture_finale":
        assert len(descripteurs) == 1
    else:
        assert len(descripteurs) == 2

    for descripteur in descripteurs:
        with pytest.raises(OSError):
            os.fstat(descripteur)

    apres = len(list(repertoire_fd.iterdir()))

    assert apres == avant

def test_revalider_inventaire_migrations_identite_intermediaire(
    tmp_path,
):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    archive = tmp_path / "database_initial"

    nom = "001_exemple.sql"
    contenu = b"SELECT 1;"

    (repertoire / nom).write_bytes(contenu)

    initial = decouvrir_migrations(repertoire)

    inode_initial = repertoire.stat().st_ino

    repertoire.rename(archive)
    repertoire.mkdir()

    (repertoire / nom).write_bytes(contenu)

    inode_actuel = repertoire.stat().st_ino

    actuel = revalider_inventaire_migrations(
        repertoire,
        initial,
    )

    assert inode_actuel != inode_initial
    assert actuel == initial
    assert actuel is not initial

def test_capturer_manifeste_migrations_structure(
    tmp_path,
):
    chemin = tmp_path / "manifeste.txt"

    checksum = hashlib.sha256(
        b"SELECT 1;",
    ).hexdigest()

    nom = "001_exemple.sql"

    contenu = (
        f"{checksum}  database/{nom}\n"
    ).encode("ascii")

    chemin.write_bytes(contenu)

    reference = capturer_manifeste_migrations(
        chemin,
    )

    assert isinstance(
        reference,
        ManifesteMigrations,
    )

    assert reference.chemin == chemin.absolute()

    assert reference.checksum_sha256 == (
        hashlib.sha256(contenu).hexdigest()
    )

    assert reference.entrees == (
        (nom, checksum),
    )

    assert isinstance(reference.entrees, tuple)
    assert isinstance(reference.entrees[0], tuple)

@pytest.mark.parametrize(
    "attribut",
    ["chemin", "checksum_sha256", "entrees"],
)
def test_capturer_manifeste_migrations_immutabilite(
    tmp_path,
    attribut,
):
    chemin = tmp_path / "manifeste.txt"

    chemin.write_bytes(
        f"{'a' * 64}  database/001_exemple.sql\n"
        .encode("ascii"),
    )

    reference = capturer_manifeste_migrations(
        chemin,
    )

    with pytest.raises(FrozenInstanceError):
        setattr(
            reference,
            attribut,
            None,
        )

@pytest.mark.parametrize(
    "operation",
    ["capture", "lecture", "revalidation"],
)
def test_manifeste_migrations_lecture_unique(
    tmp_path,
    monkeypatch,
    operation,
):
    import migration_manager

    chemin = tmp_path / "manifeste.txt"

    chemin.write_bytes(
        f"{'a' * 64}  database/001_exemple.sql\n"
        .encode("ascii"),
    )

    reference = capturer_manifeste_migrations(
        chemin,
    )

    lecture_originale = (
        migration_manager.lire_fichier_securise
    )

    lectures = []

    def lire_et_compter(chemin_lu):
        lectures.append(chemin_lu)

        return lecture_originale(
            chemin_lu,
        )

    monkeypatch.setattr(
        migration_manager,
        "lire_fichier_securise",
        lire_et_compter,
    )

    if operation == "capture":
        capturer_manifeste_migrations(chemin)

    elif operation == "lecture":
        lire_manifeste_migrations(chemin)

    else:
        revalider_manifeste_migrations(
            chemin,
            reference,
        )

    assert lectures == [chemin.absolute()]

@pytest.mark.parametrize(
    "relatif",
    [True, False],
)
def test_revalider_manifeste_migrations_conforme(
    tmp_path,
    monkeypatch,
    relatif,
):
    chemin = tmp_path / "manifeste.txt"

    chemin.write_bytes(
        f"{'a' * 64}  database/001_exemple.sql\n"
        .encode("ascii"),
    )

    reference = capturer_manifeste_migrations(
        chemin,
    )

    if relatif:
        monkeypatch.chdir(tmp_path)
        chemin = Path("manifeste.txt")

    actuel = revalider_manifeste_migrations(
        chemin,
        reference,
    )

    assert actuel == reference
    assert actuel is not reference
    assert actuel.chemin.is_absolute()

    assert lire_manifeste_migrations(
        chemin,
    ) == dict(reference.entrees)

@pytest.mark.parametrize(
    ("scenario", "exception", "message"),
    [
        (
            "type",
            TypeError,
            "Référence de manifeste invalide",
        ),
        (
            "chemin_type",
            ValueError,
            "Chemin de manifeste incohérent",
        ),
        (
            "chemin_different",
            ValueError,
            "Chemin de manifeste incohérent",
        ),
        (
            "checksum",
            ValueError,
            "Manifeste modifié depuis sa capture",
        ),
        (
            "entrees",
            ValueError,
            "Entrées du manifeste incohérentes",
        ),
    ],
)
def test_revalider_manifeste_migrations_reference_invalide(
    tmp_path,
    scenario,
    exception,
    message,
):
    chemin = tmp_path / "manifeste.txt"

    chemin.write_bytes(
        f"{'a' * 64}  database/001_exemple.sql\n"
        .encode("ascii"),
    )

    reference = capturer_manifeste_migrations(
        chemin,
    )

    if scenario == "type":
        reference = {}

    elif scenario == "chemin_type":
        reference = replace(
            reference,
            chemin=str(chemin),
        )

    elif scenario == "chemin_different":
        reference = replace(
            reference,
            chemin=tmp_path / "autre.txt",
        )

    elif scenario == "checksum":
        reference = replace(
            reference,
            checksum_sha256="0" * 64,
        )

    else:
        reference = replace(
            reference,
            entrees=(),
        )

    with pytest.raises(
        exception,
        match=message,
    ):
        revalider_manifeste_migrations(
            chemin,
            reference,
        )

@pytest.mark.parametrize(
    "operation",
    [
        "checksum",
        "ajout",
        "suppression",
        "ordre",
        "sans_lf_final",
        "crlf",
    ],
)
def test_revalider_manifeste_migrations_divergence_binaire(
    tmp_path,
    operation,
):
    chemin = tmp_path / "manifeste.txt"

    premiere = (
        f"{'a' * 64}  database/001_exemple.sql\n"
    ).encode("ascii")

    seconde = (
        f"{'b' * 64}  database/002_exemple.sql\n"
    ).encode("ascii")

    contenu = premiere + seconde

    chemin.write_bytes(contenu)

    reference = capturer_manifeste_migrations(
        chemin,
    )

    if operation == "checksum":
        nouveau = (
            b"c" * 64
            + premiere[64:]
            + seconde
        )

    elif operation == "ajout":
        nouveau = contenu + (
            f"{'d' * 64}  database/003_exemple.sql\n"
        ).encode("ascii")

    elif operation == "suppression":
        nouveau = premiere

    elif operation == "ordre":
        nouveau = seconde + premiere

    elif operation == "sans_lf_final":
        nouveau = contenu.removesuffix(b"\n")

    else:
        nouveau = contenu.replace(
            b"\n",
            b"\r\n",
        )

    chemin.write_bytes(nouveau)

    if operation == "sans_lf_final":
        message = "Manifeste sans LF final"

    elif operation == "crlf":
        message = "Ligne de manifeste invalide : 1"

    else:
        message = "Manifeste modifié depuis sa capture"

    if operation == "ordre":
        assert lire_manifeste_migrations(
            chemin,
        ) == dict(reference.entrees)

    if operation in {"sans_lf_final", "crlf"}:
        with pytest.raises(
            ValueError,
            match=message,
        ):
            lire_manifeste_migrations(chemin)

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_manifeste_migrations(
            chemin,
            reference,
        )


@pytest.mark.parametrize(
    "scenario",
    [
        "suppression",
        "symbolique",
        "physique",
        "contenu_modifie",
        "contenu_identique",
    ],
)
def test_revalider_manifeste_migrations_substitution(
    tmp_path,
    scenario,
):
    chemin = tmp_path / "manifeste.txt"
    archive = tmp_path / "manifeste_initial.txt"

    contenu = (
        f"{'a' * 64}  database/001_exemple.sql\n"
    ).encode("ascii")

    chemin.write_bytes(contenu)

    reference = capturer_manifeste_migrations(
        chemin,
    )

    inode_initial = chemin.stat().st_ino

    chemin.rename(archive)

    if scenario == "suppression":
        with pytest.raises(
            ValueError,
            match="Manifeste de migrations introuvable",
        ):
            revalider_manifeste_migrations(
                chemin,
                reference,
            )

    elif scenario == "symbolique":
        chemin.symlink_to(archive)

        with pytest.raises(
            ValueError,
            match="Manifeste symbolique interdit",
        ):
            revalider_manifeste_migrations(
                chemin,
                reference,
            )

    elif scenario == "physique":
        os.link(archive, chemin)

        with pytest.raises(
            ValueError,
            match="Nombre de liens physiques invalide",
        ):
            revalider_manifeste_migrations(
                chemin,
                reference,
            )

    elif scenario == "contenu_modifie":
        chemin.write_bytes(
            b"b" * 64 + contenu[64:],
        )

        with pytest.raises(
            ValueError,
            match="Manifeste modifié depuis sa capture",
        ):
            revalider_manifeste_migrations(
                chemin,
                reference,
            )

    else:
        chemin.write_bytes(contenu)

        assert chemin.stat().st_ino != inode_initial

        actuel = revalider_manifeste_migrations(
            chemin,
            reference,
        )

        assert actuel == reference
        assert actuel is not reference

def test_revalider_manifeste_migrations_reel():
    racine = Path(__file__).resolve().parents[1]

    repertoire = racine / "database"

    chemin = (
        racine
        / "docs"
        / "audit"
        / "migrations_sha256.txt"
    )

    inventaire = decouvrir_migrations(
        repertoire,
    )

    reference = capturer_manifeste_migrations(
        chemin,
    )

    migrations = revalider_inventaire_migrations(
        repertoire,
        inventaire,
    )

    actuel = revalider_manifeste_migrations(
        chemin,
        reference,
    )

    classement = classer_migrations(migrations)

    chemin_evolutif = (
        racine / "docs/audit/migrations_evolutives_sha256.txt"
    )

    reference_evolutive = capturer_manifeste_migrations(
        chemin_evolutif,
    )

    actuel_evolutif = revalider_manifeste_migrations(
        chemin_evolutif,
        reference_evolutive,
    )

    valider_perimetre_baseline(
        list(classement.historiques),
        dict(actuel.entrees),
    )

    valider_perimetre_evolutif(
        list(classement.evolutives),
        dict(actuel_evolutif.entrees),
    )

    assert len(migrations) == 24
    assert len(classement.historiques) == 22
    assert len(classement.evolutives) == 2
    assert len(actuel_evolutif.entrees) == 2
    assert actuel_evolutif == reference_evolutive
    assert actuel_evolutif is not reference_evolutive
    assert len(actuel.entrees) == 22
    assert actuel == reference
    assert actuel is not reference

@pytest.mark.parametrize(
    "separateur",
    [
        b"\r\n",
        b"\r",
        b"\x0b",
        b"\x0c",
        b"\x1c",
        b"\x1d",
        b"\x1e",
    ],
)
def test_capturer_manifeste_migrations_separateur_interdit(
    tmp_path,
    separateur,
):
    chemin = tmp_path / "manifeste.txt"

    premiere = (
        f"{'a' * 64}  database/001_exemple.sql"
    ).encode("ascii")

    seconde = (
        f"{'b' * 64}  database/002_exemple.sql"
    ).encode("ascii")

    chemin.write_bytes(
        premiere + separateur + seconde + b"\n",
    )

    with pytest.raises(
        ValueError,
        match="Ligne de manifeste invalide : 1",
    ):
        capturer_manifeste_migrations(chemin)

@pytest.mark.parametrize(
    "octet",
    [
        valeur
        for valeur in range(32)
        if valeur != 10
    ] + [127],
)
def test_capturer_manifeste_migrations_controle_ascii(
    tmp_path,
    octet,
):
    chemin = tmp_path / "manifeste.txt"

    contenu = (
        f"{'a' * 64}  database/001_exemple.sql\n"
    ).encode("ascii")

    contenu = (
        contenu[:32]
        + bytes([octet])
        + contenu[32:]
    )

    chemin.write_bytes(contenu)

    with pytest.raises(
        ValueError,
        match="Ligne de manifeste invalide : 1",
    ):
        capturer_manifeste_migrations(chemin)

@pytest.mark.parametrize(
    ("suffixe", "message"),
    [
        (
            b"",
            "Manifeste sans LF final",
        ),
        (
            b"\r",
            "Manifeste sans LF final",
        ),
        (
            b"\r\n",
            "Ligne de manifeste invalide : 1",
        ),
        (
            b"\n\n",
            "Ligne de manifeste invalide : 2",
        ),
        (
            b"\n\n\n",
            "Ligne de manifeste invalide : 2",
        ),
    ],
)
def test_capturer_manifeste_migrations_terminaison(
    tmp_path,
    suffixe,
    message,
):
    chemin = tmp_path / "manifeste.txt"

    ligne = (
        f"{'a' * 64}  database/001_exemple.sql"
    ).encode("ascii")

    chemin.write_bytes(
        ligne + suffixe,
    )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        capturer_manifeste_migrations(chemin)

@pytest.mark.parametrize(
    "encodage",
    [
        "utf-8-sig",
        "utf-16",
        "utf-32",
        "utf-16-be",
    ],
)
def test_capturer_manifeste_migrations_encodage_interdit(
    tmp_path,
    encodage,
):
    chemin = tmp_path / "manifeste.txt"

    texte = (
        f"{'a' * 64}  database/001_exemple.sql\n"
    )

    chemin.write_bytes(
        texte.encode(encodage),
    )

    with pytest.raises(
        ValueError,
    ):
        capturer_manifeste_migrations(chemin)

def test_capturer_manifeste_migrations_format_historique():
    racine = Path(__file__).resolve().parents[1]

    chemin = (
        racine
        / "docs"
        / "audit"
        / "migrations_sha256.txt"
    )

    contenu = lire_fichier_securise(chemin)

    reference = capturer_manifeste_migrations(
        chemin,
    )

    assert contenu.isascii()
    assert contenu.endswith(b"\n")
    assert contenu.count(b"\n") == 22

    assert all(
        octet == 10 or 32 <= octet <= 126
        for octet in contenu
    )

    assert len(reference.entrees) == 22

    assert reference.checksum_sha256 == (
        hashlib.sha256(contenu).hexdigest()
    )

    assert [
        int(nom[:3])
        for nom, _ in reference.entrees
    ] == list(range(1, 23))

def test_entree_baseline_structure():
    entree = EntreeBaseline(
        migration_key="001_exemple",
        file_path="database/001_exemple.sql",
        checksum_sha256="a" * 64,
        application_mode="baseline",
    )

    assert entree.migration_key == "001_exemple"
    assert entree.file_path == "database/001_exemple.sql"
    assert entree.checksum_sha256 == "a" * 64
    assert entree.application_mode == "baseline"


@pytest.mark.parametrize(
    ("attribut", "valeur"),
    [
        ("migration_key", "002_exemple"),
        ("file_path", "database/002_exemple.sql"),
        ("checksum_sha256", "b" * 64),
        ("application_mode", "executed"),
    ],
)
def test_entree_baseline_immuable(attribut, valeur):
    entree = EntreeBaseline(
        migration_key="001_exemple",
        file_path="database/001_exemple.sql",
        checksum_sha256="a" * 64,
        application_mode="baseline",
    )

    with pytest.raises(FrozenInstanceError):
        setattr(entree, attribut, valeur)

@pytest.fixture
def plan_baseline_exemple(tmp_path):
    repertoire = tmp_path / "database"

    migration = Migration(
        numero=1,
        nom="001_exemple.sql",
        chemin=repertoire / "001_exemple.sql",
        checksum_sha256="a" * 64,
    )

    manifeste = ManifesteMigrations(
        chemin=tmp_path / "migrations_sha256.txt",
        checksum_sha256="b" * 64,
        entrees=(
            ("001_exemple.sql", "a" * 64),
        ),
    )

    entree = EntreeBaseline(
        migration_key="001_exemple",
        file_path="database/001_exemple.sql",
        checksum_sha256="a" * 64,
        application_mode="baseline",
    )

    return PlanBaseline(
        repertoire=repertoire,
        manifeste=manifeste,
        migrations=(migration,),
        statut="a_inscrire",
        inscriptions=(entree,),
    )


def test_plan_baseline_structure(
    plan_baseline_exemple,
    tmp_path,
):
    plan = plan_baseline_exemple

    assert plan.repertoire == tmp_path / "database"
    assert isinstance(plan.manifeste, ManifesteMigrations)
    assert isinstance(plan.migrations, tuple)
    assert isinstance(plan.inscriptions, tuple)

    assert plan.statut == "a_inscrire"

    assert len(plan.migrations) == 1
    assert len(plan.inscriptions) == 1

    assert isinstance(plan.migrations[0], Migration)
    assert isinstance(plan.inscriptions[0], EntreeBaseline)

    assert (
        plan.migrations[0].checksum_sha256
        == plan.inscriptions[0].checksum_sha256
    )

    assert plan.manifeste.entrees == (
        ("001_exemple.sql", "a" * 64),
    )

@pytest.mark.parametrize(
    ("attribut", "valeur"),
    [
        ("repertoire", Path("/autre")),
        ("manifeste", None),
        ("migrations", ()),
        ("statut", "deja_conforme"),
        ("inscriptions", ()),
    ],
)
def test_plan_baseline_immuable(
    plan_baseline_exemple,
    attribut,
    valeur,
):
    with pytest.raises(FrozenInstanceError):
        setattr(
            plan_baseline_exemple,
            attribut,
            valeur,
        )

@pytest.mark.parametrize(
    ("objet", "attribut", "valeur"),
    [
        ("manifeste", "checksum_sha256", "c" * 64),
        ("migration", "checksum_sha256", "c" * 64),
        ("inscription", "application_mode", "executed"),
    ],
)
def test_plan_baseline_objets_imbriques_immuables(
    plan_baseline_exemple,
    objet,
    attribut,
    valeur,
):
    objets = {
        "manifeste": plan_baseline_exemple.manifeste,
        "migration": plan_baseline_exemple.migrations[0],
        "inscription": plan_baseline_exemple.inscriptions[0],
    }

    with pytest.raises(FrozenInstanceError):
        setattr(
            objets[objet],
            attribut,
            valeur,
        )


def test_plan_baseline_deja_conforme(
    plan_baseline_exemple,
):
    plan = replace(
        plan_baseline_exemple,
        statut="deja_conforme",
        inscriptions=(),
    )

    assert plan.statut == "deja_conforme"
    assert plan.inscriptions == ()

    assert plan.repertoire == (
        plan_baseline_exemple.repertoire
    )

    assert plan.manifeste == (
        plan_baseline_exemple.manifeste
    )

    assert plan.migrations == (
        plan_baseline_exemple.migrations
    )

    assert plan_baseline_exemple.statut == "a_inscrire"
    assert len(plan_baseline_exemple.inscriptions) == 1


@pytest.fixture
def environnement_baseline(tmp_path):
    repertoire = tmp_path / "database"
    repertoire.mkdir()

    chemin_manifeste = tmp_path / "migrations_sha256.txt"

    lignes = []
    enregistrements = []

    for numero in range(1, 23):
        nom = f"{numero:03d}_exemple.sql"
        chemin = repertoire / nom

        contenu = f"SELECT {numero};\n".encode("ascii")

        chemin.write_bytes(contenu)

        checksum = hashlib.sha256(contenu).hexdigest()

        lignes.append(
            f"{checksum}  database/{nom}\n"
        )

        enregistrements.append(
            {
                "migration_key": nom.removesuffix(".sql"),
                "file_path": f"database/{nom}",
                "checksum_sha256": checksum,
                "application_mode": "baseline",
            }
        )

    chemin_manifeste.write_bytes(
        "".join(lignes).encode("ascii"),
    )

    return repertoire, chemin_manifeste, enregistrements


def test_construire_plan_baseline_registre_vide(
    environnement_baseline,
):
    repertoire, chemin_manifeste, attendus = (
        environnement_baseline
    )

    plan = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        [],
    )

    assert isinstance(plan, PlanBaseline)
    assert plan.statut == "a_inscrire"
    assert plan.repertoire == repertoire.absolute()
    assert plan.manifeste.chemin == chemin_manifeste.absolute()

    assert isinstance(plan.migrations, tuple)
    assert isinstance(plan.inscriptions, tuple)

    assert len(plan.migrations) == 22
    assert len(plan.inscriptions) == 22

    assert [
        migration.numero
        for migration in plan.migrations
    ] == list(range(1, 23))

    assert plan.inscriptions == tuple(
        EntreeBaseline(**enregistrement)
        for enregistrement in attendus
    )


def test_construire_plan_baseline_registre_conforme(
    environnement_baseline,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    plan = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        enregistrements,
    )

    assert plan.statut == "deja_conforme"
    assert plan.inscriptions == ()
    assert len(plan.migrations) == 22
    assert len(plan.manifeste.entrees) == 22


@pytest.mark.parametrize("nombre", [1, 11, 21])
def test_construire_plan_baseline_registre_partiel(
    environnement_baseline,
    nombre,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    with pytest.raises(
        ValueError,
        match="Registre historique partiellement renseigné",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements[:nombre],
        )


@pytest.mark.parametrize("mode", ["executed", "mixte"])
def test_construire_plan_baseline_mode_incompatible(
    environnement_baseline,
    mode,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    if mode == "executed":
        for enregistrement in enregistrements:
            enregistrement["application_mode"] = "executed"

    else:
        enregistrements[0]["application_mode"] = "executed"

    with pytest.raises(
        ValueError,
        match="Mode incompatible avec la baseline",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements,
        )


@pytest.mark.parametrize("indice", [0, 21])
def test_construire_plan_baseline_empreinte_divergente(
    environnement_baseline,
    indice,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    enregistrements[indice]["checksum_sha256"] = "0" * 64

    with pytest.raises(
        ValueError,
        match="integrite_invalide",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements,
        )


def test_construire_plan_baseline_migration_inconnue(
    environnement_baseline,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    enregistrements = [
        {
            "migration_key": "023_inconnue",
            "file_path": "database/023_inconnue.sql",
            "checksum_sha256": "a" * 64,
            "application_mode": "executed",
        }
    ]

    with pytest.raises(
        ValueError,
        match="023_inconnue.*inconnue",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements,
        )


@pytest.mark.parametrize("nombre", [0, 22])
def test_construire_plan_baseline_sql_modifie(
    environnement_baseline,
    nombre,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    chemin = repertoire / "001_exemple.sql"

    chemin.write_bytes(b"SELECT 999;\n")

    with pytest.raises(
        ValueError,
        match="Manifeste non conforme",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements[:nombre],
        )


@pytest.mark.parametrize("nombre", [0, 22])
def test_construire_plan_baseline_manifeste_invalide(
    environnement_baseline,
    nombre,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    chemin_manifeste.write_bytes(b"manifeste invalide\n")

    with pytest.raises(
        ValueError,
        match="Ligne de manifeste invalide",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            enregistrements[:nombre],
        )


@pytest.mark.parametrize("cible", ["sql", "manifeste"])
def test_construire_plan_baseline_modification_concurrente(
    environnement_baseline,
    monkeypatch,
    cible,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    def valider_puis_modifier(migrations, manifeste):
        valider_perimetre_baseline(
            migrations,
            manifeste,
        )

        if cible == "sql":
            chemin = repertoire / "001_exemple.sql"
            chemin.write_bytes(b"SELECT 999;\n")

        else:
            contenu = chemin_manifeste.read_bytes()

            lignes = contenu.splitlines(keepends=True)

            chemin_manifeste.write_bytes(
                b"".join(reversed(lignes)),
            )

    monkeypatch.setattr(
        "migration_manager.valider_perimetre_baseline",
        valider_puis_modifier,
    )

    if cible == "sql":
        message = "Migration modifiée depuis l'inventaire"

    else:
        message = "Manifeste modifié depuis sa capture"

    with pytest.raises(
        ValueError,
        match=message,
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            [],
        )


def test_construire_plan_baseline_historique_reel():
    racine = Path(__file__).resolve().parents[1]

    repertoire = racine / "database"

    chemin_manifeste = (
        racine
        / "docs"
        / "audit"
        / "migrations_sha256.txt"
    )

    chemin_evolutif = (
        racine / "docs/audit/migrations_evolutives_sha256.txt"
    )

    plan = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        [],
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    assert plan.statut == "a_inscrire"
    assert len(plan.migrations) == 22
    assert len(plan.inscriptions) == 22

    assert plan.inscriptions[0].migration_key == (
        "001_create_webauthn_credentials"
    )

    assert plan.inscriptions[-1].migration_key == (
        "022_create_schema_migrations"
    )

    assert plan.manifeste.checksum_sha256 == (
        hashlib.sha256(
            lire_fichier_securise(chemin_manifeste),
        ).hexdigest()
    )

    assert all(
        entree.application_mode == "baseline"
        for entree in plan.inscriptions
    )

    assert {
        f"{entree.migration_key}.sql": entree.checksum_sha256
        for entree in plan.inscriptions
    } == dict(plan.manifeste.entrees)

    assert len(plan.migrations_evolutives) == 2

    assert [
        migration.numero
        for migration in plan.migrations_evolutives
    ] == [23, 24]

    assert [
        migration.nom
        for migration in plan.migrations_evolutives
    ] == [
        "023_secure_schema_migrations.sql",
        "024_strict_schema_migrations_checksum.sql",
    ]

    assert plan.manifeste_evolutif is not None
    assert plan.manifeste_evolutif.chemin == chemin_evolutif
    assert plan.manifeste_evolutif.checksum_sha256 == (
        calculer_checksum(chemin_evolutif)
    )

    assert dict(plan.manifeste_evolutif.entrees) == {
        migration.nom: migration.checksum_sha256
        for migration in plan.migrations_evolutives
    }

    assert plan.registre_evolutif == ()

    assert all(
        not entree.migration_key.startswith(("023_", "024_"))
        for entree in plan.inscriptions
    )


@pytest.mark.parametrize(
    "registre",
    [
        None,
        {},
        (),
        "",
        "registre",
        False,
        True,
        0,
        22,
        set(),
    ],
)
def test_structure_registre_baseline_type_invalide(
    registre,
):
    with pytest.raises(
        TypeError,
        match="Le registre des migrations doit être une liste",
    ):
        _valider_structure_registre_baseline(
            registre,
        )


@pytest.mark.parametrize(
    "enregistrement",
    [
        None,
        [],
        (),
        "",
        False,
        0,
        set(),
    ],
)
def test_structure_registre_baseline_entree_invalide(
    environnement_baseline,
    enregistrement,
):
    _, _, enregistrements = environnement_baseline

    registre = [
        enregistrements[0],
        enregistrement,
    ]

    with pytest.raises(
        TypeError,
        match="Enregistrement de migration invalide : 2",
    ):
        _valider_structure_registre_baseline(
            registre,
        )


@pytest.mark.parametrize(
    "champ",
    [
        "migration_key",
        "file_path",
        "checksum_sha256",
        "application_mode",
    ],
)
def test_structure_registre_baseline_champ_manquant(
    environnement_baseline,
    champ,
):
    _, _, enregistrements = environnement_baseline

    enregistrement = enregistrements[0].copy()

    del enregistrement[champ]

    with pytest.raises(
        ValueError,
        match="Champs obligatoires manquants",
    ):
        _valider_structure_registre_baseline(
            [enregistrement],
        )


@pytest.mark.parametrize(
    "champ",
    [
        "id",
        "statut",
        "champ_inconnu",
    ],
)
def test_structure_registre_baseline_champ_interdit(
    environnement_baseline,
    champ,
):
    _, _, enregistrements = environnement_baseline

    enregistrement = enregistrements[0].copy()

    enregistrement[champ] = "valeur_inattendue"

    with pytest.raises(
        ValueError,
        match="Champs non autorisés",
    ):
        _valider_structure_registre_baseline(
            [enregistrement],
        )


@pytest.mark.parametrize(
    "champ",
    [
        "migration_key",
        "file_path",
        "checksum_sha256",
        "application_mode",
    ],
)
@pytest.mark.parametrize(
    "valeur",
    [
        None,
        False,
        123,
        [],
        {},
        b"exemple",
    ],
)
def test_structure_registre_baseline_type_champ_invalide(
    environnement_baseline,
    champ,
    valeur,
):
    _, _, enregistrements = environnement_baseline

    enregistrement = enregistrements[0].copy()

    enregistrement[champ] = valeur

    with pytest.raises(
        TypeError,
        match=f"Type de champ invalide : {champ}",
    ):
        _valider_structure_registre_baseline(
            [enregistrement],
        )


def test_structure_registre_baseline_applied_at(
    environnement_baseline,
):
    _, _, enregistrements = environnement_baseline

    enregistrement = enregistrements[0].copy()

    date_application = datetime(
        2026,
        1,
        1,
        12,
        0,
        tzinfo=UTC,
    )

    enregistrement["applied_at"] = date_application

    registre = _valider_structure_registre_baseline(
        [enregistrement],
    )

    assert registre == [enregistrement]
    assert registre[0]["applied_at"] == date_application
    assert registre[0] is not enregistrement


def test_structure_registre_baseline_vide():
    enregistrements = []

    registre = _valider_structure_registre_baseline(
        enregistrements,
    )

    assert registre == []
    assert type(registre) is list
    assert registre is not enregistrements


def test_structure_registre_baseline_copie_independante(
    environnement_baseline,
):
    _, _, enregistrements = environnement_baseline

    attendus = [
        enregistrement.copy()
        for enregistrement in enregistrements
    ]

    registre = _valider_structure_registre_baseline(
        enregistrements,
    )

    assert registre == attendus
    assert registre is not enregistrements

    for original, copie in zip(
        enregistrements,
        registre,
        strict=True,
    ):
        assert copie is not original

    enregistrements[0]["application_mode"] = "executed"
    enregistrements[1]["checksum_sha256"] = "0" * 64

    enregistrements.clear()

    assert len(registre) == 22
    assert registre == attendus

    assert registre[0]["application_mode"] == "baseline"


@pytest.mark.parametrize(
    ("registre", "exception", "message"),
    [
        (
            {},
            TypeError,
            "Le registre des migrations doit être une liste",
        ),
        (
            [None],
            TypeError,
            "Enregistrement de migration invalide",
        ),
        (
            [{}],
            ValueError,
            "Champs obligatoires manquants",
        ),
        (
            [
                {
                    "migration_key": "001_exemple",
                    "file_path": "database/001_exemple.sql",
                    "checksum_sha256": "a" * 64,
                    "application_mode": "baseline",
                    "champ_inconnu": True,
                }
            ],
            ValueError,
            "Champs non autorisés",
        ),
    ],
)
def test_construire_plan_baseline_structure_invalide(
    environnement_baseline,
    registre,
    exception,
    message,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    with pytest.raises(
        exception,
        match=message,
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            registre,
        )


@pytest.mark.parametrize(
    ("cible", "message"),
    [
        (
            "sql",
            "Manifeste non conforme",
        ),
        (
            "manifeste",
            "Ligne de manifeste invalide",
        ),
    ],
)
def test_construire_plan_baseline_integrite_prioritaire(
    environnement_baseline,
    cible,
    message,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    if cible == "sql":
        chemin = repertoire / "001_exemple.sql"
        chemin.write_bytes(b"SELECT 999;\n")

    else:
        chemin_manifeste.write_bytes(
            b"manifeste invalide\n",
        )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            {},
        )

@pytest.fixture
def plan_baseline_revalidation(environnement_baseline):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    return construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        [],
    )


@pytest.mark.parametrize("nombre", [0, 22])
def test_revalider_plan_baseline_nominal(
    environnement_baseline,
    nombre,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    registre = enregistrements[:nombre]

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        registre,
    )

    actuel = revalider_plan_baseline(
        repertoire,
        chemin_manifeste,
        initial,
        registre,
    )

    assert actuel == initial
    assert actuel is not initial
    assert actuel.manifeste is not initial.manifeste
    assert actuel.migrations is not initial.migrations

    if nombre == 0:
        assert actuel.statut == "a_inscrire"
        assert len(actuel.inscriptions) == 22

    else:
        assert actuel.statut == "deja_conforme"
        assert actuel.inscriptions == ()


@pytest.mark.parametrize(
    ("attribut", "valeur", "message"),
    [
        (
            None,
            {},
            "Référence de plan baseline invalide",
        ),
        (
            "repertoire",
            "database",
            "Type de répertoire du plan invalide",
        ),
        (
            "manifeste",
            None,
            "Référence de manifeste du plan invalide",
        ),
        (
            "migrations",
            [],
            "Structure de l'inventaire du plan invalide",
        ),
        (
            "statut",
            True,
            "Type de statut du plan invalide",
        ),
        (
            "inscriptions",
            [],
            "Structure des inscriptions du plan invalide",
        ),
    ],
)
def test_structure_plan_baseline_attribut_invalide(
    plan_baseline_revalidation,
    attribut,
    valeur,
    message,
):
    if attribut is None:
        reference = valeur

    else:
        reference = replace(
            plan_baseline_revalidation,
            **{attribut: valeur},
        )

    with pytest.raises(
        TypeError,
        match=message,
    ):
        _valider_structure_plan_baseline(reference)


@pytest.mark.parametrize(
    ("attribut", "valeur", "exception", "message"),
    [
        (
            "chemin",
            "migrations_sha256.txt",
            TypeError,
            "Type de chemin du manifeste invalide",
        ),
        (
            "checksum_sha256",
            None,
            TypeError,
            "Type d'empreinte du manifeste invalide",
        ),
        (
            "entrees",
            [],
            TypeError,
            "Structure des entrées du manifeste invalide",
        ),
        (
            "entrees",
            ([],),
            TypeError,
            "Type d'entrée du manifeste invalide",
        ),
        (
            "entrees",
            ((),),
            ValueError,
            "Entrée du manifeste incomplète ou excessive",
        ),
        (
            "entrees",
            (("001_exemple.sql",),),
            ValueError,
            "Entrée du manifeste incomplète ou excessive",
        ),
        (
            "entrees",
            (("001_exemple.sql", "a" * 64, "exces"),),
            ValueError,
            "Entrée du manifeste incomplète ou excessive",
        ),
        (
            "entrees",
            ((True, "a" * 64),),
            TypeError,
            "Type de valeur du manifeste invalide",
        ),
        (
            "entrees",
            (("001_exemple.sql", None),),
            TypeError,
            "Type de valeur du manifeste invalide",
        ),
    ],
)
def test_structure_plan_baseline_manifeste_invalide(
    plan_baseline_revalidation,
    attribut,
    valeur,
    exception,
    message,
):
    initial = plan_baseline_revalidation

    manifeste = replace(
        initial.manifeste,
        **{attribut: valeur},
    )

    reference = replace(
        initial,
        manifeste=manifeste,
    )

    with pytest.raises(
        exception,
        match=message,
    ):
        _valider_structure_plan_baseline(reference)


@pytest.mark.parametrize(
    ("attribut", "valeur", "message"),
    [
        (
            None,
            {},
            "Type de migration du plan invalide",
        ),
        (
            "numero",
            True,
            "Type de numéro de migration invalide",
        ),
        (
            "numero",
            1.0,
            "Type de numéro de migration invalide",
        ),
        (
            "numero",
            "001",
            "Type de numéro de migration invalide",
        ),
        (
            "nom",
            None,
            "Type de nom de migration invalide",
        ),
        (
            "chemin",
            "database/001_exemple.sql",
            "Type de chemin de migration invalide",
        ),
        (
            "checksum_sha256",
            b"empreinte",
            "Type d'empreinte de migration invalide",
        ),
    ],
)
def test_structure_plan_baseline_migration_invalide(
    plan_baseline_revalidation,
    attribut,
    valeur,
    message,
):
    initial = plan_baseline_revalidation

    if attribut is None:
        migration = valeur

    else:
        migration = replace(
            initial.migrations[0],
            **{attribut: valeur},
        )

    reference = replace(
        initial,
        migrations=(migration,) + initial.migrations[1:],
    )

    if attribut == "numero" and type(valeur) in (bool, float):
        assert reference == initial

    with pytest.raises(
        TypeError,
        match=message,
    ):
        _valider_structure_plan_baseline(reference)


@pytest.mark.parametrize(
    ("attribut", "valeur", "message"),
    [
        (
            None,
            {},
            "Type d'inscription du plan invalide",
        ),
        (
            "migration_key",
            1,
            "Type de champ d'inscription invalide : migration_key",
        ),
        (
            "file_path",
            Path("database/001_exemple.sql"),
            "Type de champ d'inscription invalide : file_path",
        ),
        (
            "checksum_sha256",
            None,
            "Type de champ d'inscription invalide : checksum_sha256",
        ),
        (
            "application_mode",
            True,
            "Type de champ d'inscription invalide : application_mode",
        ),
    ],
)
def test_structure_plan_baseline_inscription_invalide(
    plan_baseline_revalidation,
    attribut,
    valeur,
    message,
):
    initial = plan_baseline_revalidation

    if attribut is None:
        inscription = valeur

    else:
        inscription = replace(
            initial.inscriptions[0],
            **{attribut: valeur},
        )

    reference = replace(
        initial,
        inscriptions=(
            (inscription,) + initial.inscriptions[1:]
        ),
    )

    with pytest.raises(
        TypeError,
        match=message,
    ):
        _valider_structure_plan_baseline(reference)


@pytest.mark.parametrize(
    ("cible", "message"),
    [
        (
            "repertoire",
            "Répertoire du plan baseline incohérent",
        ),
        (
            "manifeste",
            "Chemin du manifeste du plan incohérent",
        ),
    ],
)
def test_revalider_plan_baseline_chemin_incoherent(
    environnement_baseline,
    plan_baseline_revalidation,
    cible,
    message,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    initial = plan_baseline_revalidation

    if cible == "repertoire":
        reference = replace(
            initial,
            repertoire=repertoire / "autre",
        )

    else:
        manifeste = replace(
            initial.manifeste,
            chemin=chemin_manifeste.with_name("autre.txt"),
        )

        reference = replace(
            initial,
            manifeste=manifeste,
        )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            reference,
            [],
        )


@pytest.mark.parametrize(
    ("cible", "message"),
    [
        (
            "empreinte_manifeste",
            "Manifeste modifié depuis la construction du plan",
        ),
        (
            "entrees_manifeste",
            "Manifeste modifié depuis la construction du plan",
        ),
        (
            "migrations",
            "Inventaire modifié depuis la construction du plan",
        ),
        (
            "statut",
            "État du registre modifié depuis la construction du plan",
        ),
        (
            "inscriptions",
            "Inscriptions du plan baseline incohérentes",
        ),
    ],
)
def test_revalider_plan_baseline_valeur_alteree(
    environnement_baseline,
    plan_baseline_revalidation,
    cible,
    message,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    initial = plan_baseline_revalidation

    if cible == "empreinte_manifeste":
        manifeste = replace(
            initial.manifeste,
            checksum_sha256="0" * 64,
        )

        reference = replace(
            initial,
            manifeste=manifeste,
        )

    elif cible == "entrees_manifeste":
        manifeste = replace(
            initial.manifeste,
            entrees=initial.manifeste.entrees[1:],
        )

        reference = replace(
            initial,
            manifeste=manifeste,
        )

    elif cible == "migrations":
        reference = replace(
            initial,
            migrations=initial.migrations[1:],
        )

    elif cible == "statut":
        reference = replace(
            initial,
            statut="statut_inconnu",
        )

    else:
        reference = replace(
            initial,
            inscriptions=initial.inscriptions[1:],
        )

    _valider_structure_plan_baseline(reference)

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            reference,
            [],
        )


@pytest.mark.parametrize(
    ("nombre_initial", "nombre_actuel"),
    [
        (0, 22),
        (22, 0),
    ],
)
def test_revalider_plan_baseline_registre_modifie(
    environnement_baseline,
    nombre_initial,
    nombre_actuel,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        enregistrements[:nombre_initial],
    )

    with pytest.raises(
        ValueError,
        match="État du registre modifié depuis la construction du plan",
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            enregistrements[:nombre_actuel],
        )


@pytest.mark.parametrize(
    ("cible", "exception", "message"),
    [
        (
            "partiel",
            ValueError,
            "Registre historique partiellement renseigné",
        ),
        (
            "empreinte",
            ValueError,
            "integrite_invalide",
        ),
        (
            "mode",
            ValueError,
            "Mode incompatible avec la baseline",
        ),
        (
            "structure",
            TypeError,
            "Le registre des migrations doit être une liste",
        ),
    ],
)
def test_revalider_plan_baseline_registre_incompatible(
    environnement_baseline,
    plan_baseline_revalidation,
    cible,
    exception,
    message,
):
    repertoire, chemin_manifeste, enregistrements = (
        environnement_baseline
    )

    if cible == "partiel":
        registre = enregistrements[:11]

    elif cible == "empreinte":
        registre = enregistrements
        registre[0]["checksum_sha256"] = "0" * 64

    elif cible == "mode":
        registre = enregistrements
        registre[0]["application_mode"] = "executed"

    else:
        registre = {}

    with pytest.raises(
        exception,
        match=message,
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            plan_baseline_revalidation,
            registre,
        )


@pytest.mark.parametrize(
    ("cible", "message"),
    [
        (
            "sql",
            "Manifeste non conforme",
        ),
        (
            "suppression",
            "Manifeste non conforme",
        ),
        (
            "ajout",
            "Migrations évolutives non autorisées",
        ),
        (
            "manifeste",
            "Manifeste modifié depuis la construction du plan",
        ),
        (
            "sql_et_manifeste",
            "Manifeste modifié depuis la construction du plan",
        ),
    ],
)
def test_revalider_plan_baseline_fichiers_modifies(
    environnement_baseline,
    plan_baseline_revalidation,
    cible,
    message,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    chemin_sql = repertoire / "001_exemple.sql"

    if cible == "sql":
        chemin_sql.write_bytes(b"SELECT 999;\n")

    elif cible == "suppression":
        chemin_sql.unlink()

    elif cible == "ajout":
        chemin = repertoire / "023_exemple.sql"
        chemin.write_bytes(b"SELECT 23;\n")

    elif cible == "manifeste":
        lignes = chemin_manifeste.read_bytes().splitlines(
            keepends=True,
        )

        chemin_manifeste.write_bytes(
            b"".join(reversed(lignes)),
        )

    else:
        ancien_checksum = calculer_checksum(chemin_sql)

        chemin_sql.write_bytes(b"SELECT 999;\n")

        nouveau_checksum = calculer_checksum(chemin_sql)

        contenu = chemin_manifeste.read_bytes()

        chemin_manifeste.write_bytes(
            contenu.replace(
                ancien_checksum.encode("ascii"),
                nouveau_checksum.encode("ascii"),
            ),
        )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            plan_baseline_revalidation,
            [],
        )


def test_revalider_plan_baseline_refus_avant_reconstruction(
    environnement_baseline,
    plan_baseline_revalidation,
    monkeypatch,
):
    repertoire, chemin_manifeste, _ = (
        environnement_baseline
    )

    initial = plan_baseline_revalidation

    migration = replace(
        initial.migrations[0],
        numero=True,
    )

    reference = replace(
        initial,
        migrations=(migration,) + initial.migrations[1:],
    )

    assert reference == initial

    constructeur = MagicMock()

    monkeypatch.setattr(
        "migration_manager.construire_plan_baseline",
        constructeur,
    )

    with pytest.raises(
        TypeError,
        match="Type de numéro de migration invalide",
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            reference,
            [],
        )

    constructeur.assert_not_called()


def test_revalider_plan_baseline_historique_reel():
    racine = Path(__file__).resolve().parents[1]

    repertoire = racine / "database"

    chemin_manifeste = (
        racine
        / "docs"
        / "audit"
        / "migrations_sha256.txt"
    )

    chemin_evolutif = (
        racine / "docs/audit/migrations_evolutives_sha256.txt"
    )

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        [],
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    actuel = revalider_plan_baseline(
        repertoire,
        chemin_manifeste,
        initial,
        [],
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    assert actuel == initial
    assert actuel is not initial
    assert actuel.statut == "a_inscrire"

    assert len(actuel.migrations) == 22
    assert len(actuel.inscriptions) == 22
    assert len(actuel.manifeste.entrees) == 22

    assert actuel.manifeste.checksum_sha256 == (
        calculer_checksum(chemin_manifeste)
    )

    assert all(
        entree.application_mode == "baseline"
        for entree in actuel.inscriptions
    )

    assert len(actuel.migrations_evolutives) == 2

    assert [
        migration.numero
        for migration in actuel.migrations_evolutives
    ] == [23, 24]

    assert actuel.manifeste_evolutif is not None
    assert len(actuel.manifeste_evolutif.entrees) == 2
    assert actuel.manifeste_evolutif.checksum_sha256 == (
        calculer_checksum(chemin_evolutif)
    )

    assert actuel.registre_evolutif == ()

    assert all(
        not entree.migration_key.startswith("023_")
        for entree in actuel.inscriptions
    )


# ============================================================
# CLASSIFICATION DES MIGRATIONS HISTORIQUES ET EVOLUTIVES
# ============================================================


@pytest.fixture
def fabriquer_migration_classification(tmp_path):
    """Construit une migration fictive pour la classification."""

    def fabriquer(numero):
        nom = f"{numero:03d}_exemple.sql"

        return Migration(
            numero=numero,
            nom=nom,
            chemin=tmp_path / nom,
            checksum_sha256="a" * 64,
        )

    return fabriquer


@pytest.mark.parametrize(
    ("numeros", "historiques", "evolutives"),
    [
        ([], [], []),
        ([1], [1], []),
        ([22], [22], []),
        ([23, 999], [], [23, 999]),
        (
            list(range(1, 24)),
            list(range(1, 23)),
            [23],
        ),
    ],
)
def test_classer_migrations_nominal(
    fabriquer_migration_classification,
    numeros,
    historiques,
    evolutives,
):
    migrations = [
        fabriquer_migration_classification(numero)
        for numero in numeros
    ]

    inventaire = classer_migrations(migrations)

    assert type(inventaire) is InventaireMigrations
    assert type(inventaire.historiques) is tuple
    assert type(inventaire.evolutives) is tuple

    assert [
        migration.numero
        for migration in inventaire.historiques
    ] == historiques

    assert [
        migration.numero
        for migration in inventaire.evolutives
    ] == evolutives


def test_classer_migrations_tri(
    fabriquer_migration_classification,
):
    migrations = [
        fabriquer_migration_classification(numero)
        for numero in (999, 22, 23, 1, 12, 25)
    ]

    inventaire = classer_migrations(migrations)

    assert [
        migration.numero
        for migration in inventaire.historiques
    ] == [1, 12, 22]

    assert [
        migration.numero
        for migration in inventaire.evolutives
    ] == [23, 25, 999]


def test_classer_migrations_conservation_donnees(
    fabriquer_migration_classification,
):
    historique = fabriquer_migration_classification(1)
    evolutive = fabriquer_migration_classification(23)

    migrations = [evolutive, historique]
    reference = migrations.copy()

    inventaire = classer_migrations(migrations)

    assert migrations == reference
    assert inventaire.historiques == (historique,)
    assert inventaire.evolutives == (evolutive,)

    assert inventaire.historiques[0] is historique
    assert inventaire.evolutives[0] is evolutive

    migrations.clear()

    assert inventaire.historiques == (historique,)
    assert inventaire.evolutives == (evolutive,)


@pytest.mark.parametrize(
    "numero",
    [-1, 0, 1000],
)
def test_classer_migrations_numero_hors_limites(
    fabriquer_migration_classification,
    numero,
):
    migration = fabriquer_migration_classification(numero)

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites",
    ):
        classer_migrations([migration])


@pytest.mark.parametrize(
    "inventaire",
    [
        None,
        {},
        (),
        "inventaire",
        42,
    ],
)
def test_classer_migrations_type_inventaire_invalide(
    inventaire,
):
    with pytest.raises(
        TypeError,
        match="L'inventaire des migrations doit être une liste",
    ):
        classer_migrations(inventaire)


@pytest.mark.parametrize(
    "migration",
    [
        None,
        {},
        "001_exemple.sql",
        1,
    ],
)
def test_classer_migrations_type_objet_invalide(
    migration,
):
    with pytest.raises(
        TypeError,
        match="Type de migration invalide dans l'inventaire",
    ):
        classer_migrations([migration])


@pytest.mark.parametrize(
    "numero",
    [
        True,
        False,
        1.0,
        "001",
        None,
        [],
    ],
)
def test_classer_migrations_type_numero_invalide(
    fabriquer_migration_classification,
    numero,
):
    migration = fabriquer_migration_classification(1)

    migration = replace(
        migration,
        numero=numero,
    )

    with pytest.raises(
        TypeError,
        match="Type de numéro de migration invalide",
    ):
        classer_migrations([migration])


@pytest.mark.parametrize(
    "numero",
    [1, 22, 23],
)
def test_classer_migrations_numero_duplique(
    fabriquer_migration_classification,
    numero,
):
    premiere = fabriquer_migration_classification(numero)

    seconde = replace(
        premiere,
        nom=f"{numero:03d}_autre.sql",
        chemin=premiere.chemin.with_name(
            f"{numero:03d}_autre.sql",
        ),
    )

    with pytest.raises(
        ValueError,
        match=f"Numéro de migration dupliqué : {numero:03d}",
    ):
        classer_migrations([premiere, seconde])


def test_classer_migrations_immutabilite(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(1)

    inventaire = classer_migrations([migration])

    with pytest.raises(FrozenInstanceError):
        inventaire.historiques = ()

    with pytest.raises(FrozenInstanceError):
        inventaire.evolutives = (migration,)

    with pytest.raises(FrozenInstanceError):
        inventaire.historiques[0].numero = 23


def test_classer_migrations_historique_reel():
    racine = Path(__file__).resolve().parents[1]

    migrations = decouvrir_migrations(
        racine / "database",
    )

    inventaire = classer_migrations(migrations)

    assert len(inventaire.historiques) == 22

    assert [
        migration.numero
        for migration in inventaire.historiques
    ] == list(range(1, 23))

    assert (
        inventaire.historiques + inventaire.evolutives
        == tuple(migrations)
    )

    assert len(migrations) == 24
    assert len(inventaire.evolutives) == 2

    assert [
        migration.numero
        for migration in inventaire.evolutives
    ] == [23, 24]

    assert [
        migration.nom
        for migration in inventaire.evolutives
    ] == [
        "023_secure_schema_migrations.sql",
        "024_strict_schema_migrations_checksum.sql",
    ]


# ============================================================
# VALIDATION DU PERIMETRE EVOLUTIF
# ============================================================


def test_valider_perimetre_evolutif_vide():
    assert valider_perimetre_evolutif([]) is None


@pytest.mark.parametrize(
    "numeros",
    [
        [23],
        [23, 24, 25],
        [23, 999],
    ],
)
def test_valider_perimetre_evolutif_conforme(
    fabriquer_migration_classification,
    numeros,
):
    migrations = [
        fabriquer_migration_classification(numero)
        for numero in numeros
    ]

    manifeste = {
        migration.nom: migration.checksum_sha256
        for migration in migrations
    }

    assert valider_perimetre_evolutif(
        migrations,
        manifeste,
    ) is None


@pytest.mark.parametrize(
    "numeros",
    [
        [1],
        [22],
        [22, 23],
    ],
)
def test_valider_perimetre_evolutif_historique_interdit(
    fabriquer_migration_classification,
    numeros,
):
    migrations = [
        fabriquer_migration_classification(numero)
        for numero in numeros
    ]

    with pytest.raises(
        ValueError,
        match="Migration historique interdite",
    ):
        valider_perimetre_evolutif(migrations)


def test_valider_perimetre_evolutif_manifeste_absent(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    with pytest.raises(
        ValueError,
        match="Migrations évolutives non autorisées",
    ):
        valider_perimetre_evolutif([migration])


@pytest.mark.parametrize(
    "manifeste",
    [
        [],
        (),
        "manifeste",
        42,
        True,
    ],
)
def test_valider_perimetre_evolutif_type_manifeste_invalide(
    manifeste,
):
    with pytest.raises(
        TypeError,
        match="Type de manifeste évolutif invalide",
    ):
        valider_perimetre_evolutif([], manifeste)


def test_valider_perimetre_evolutif_manifeste_vide(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    with pytest.raises(
        ValueError,
        match="Manifeste de migrations vide",
    ):
        valider_perimetre_evolutif([migration], {})


def test_valider_perimetre_evolutif_empreinte_divergente(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    manifeste = {
        migration.nom: "b" * 64,
    }

    with pytest.raises(
        ValueError,
        match="integrite_invalide",
    ):
        valider_perimetre_evolutif(
            [migration],
            manifeste,
        )


def test_valider_perimetre_evolutif_migration_supplementaire(
    fabriquer_migration_classification,
):
    premiere = fabriquer_migration_classification(23)
    seconde = fabriquer_migration_classification(24)

    manifeste = {
        premiere.nom: premiere.checksum_sha256,
    }

    with pytest.raises(
        ValueError,
        match="024_exemple.*non_enregistree",
    ):
        valider_perimetre_evolutif(
            [premiere, seconde],
            manifeste,
        )


def test_valider_perimetre_evolutif_migration_manquante(
    fabriquer_migration_classification,
):
    premiere = fabriquer_migration_classification(23)
    seconde = fabriquer_migration_classification(24)

    manifeste = {
        premiere.nom: premiere.checksum_sha256,
        seconde.nom: seconde.checksum_sha256,
    }

    with pytest.raises(
        ValueError,
        match="024_exemple.*inconnue",
    ):
        valider_perimetre_evolutif(
            [premiere],
            manifeste,
        )


def test_valider_perimetre_evolutif_inventaire_vide(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    manifeste = {
        migration.nom: migration.checksum_sha256,
    }

    with pytest.raises(
        ValueError,
        match="Inventaire de migrations vide",
    ):
        valider_perimetre_evolutif([], manifeste)


@pytest.mark.parametrize(
    "numero",
    [0, 1000],
)
def test_valider_perimetre_evolutif_numero_interdit(
    fabriquer_migration_classification,
    numero,
):
    migration = fabriquer_migration_classification(numero)

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites",
    ):
        valider_perimetre_evolutif([migration])


def test_valider_perimetre_evolutif_numero_duplique(
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    with pytest.raises(
        ValueError,
        match="Numéro de migration dupliqué",
    ):
        valider_perimetre_evolutif(
            [migration, migration],
        )


# ============================================================
# VALIDATION STRUCTURELLE DU PLAN EVOLUTIF
# ============================================================


def test_structure_plan_baseline_evolutif_conforme(
    plan_baseline_revalidation,
    fabriquer_migration_classification,
):
    migration = fabriquer_migration_classification(23)

    manifeste = ManifesteMigrations(
        chemin=migration.chemin.parent / "evolutif.txt",
        checksum_sha256="b" * 64,
        entrees=(
            (migration.nom, migration.checksum_sha256),
        ),
    )

    plan = replace(
        plan_baseline_revalidation,
        migrations_evolutives=(migration,),
        manifeste_evolutif=manifeste,
    )

    assert _valider_structure_plan_baseline(plan) is None


@pytest.mark.parametrize(
    "manifeste",
    [
        {},
        [],
        (),
        "manifeste",
        True,
        42,
    ],
)
def test_structure_plan_baseline_manifeste_evolutif_invalide(
    plan_baseline_revalidation,
    manifeste,
):
    plan = replace(
        plan_baseline_revalidation,
        manifeste_evolutif=manifeste,
    )

    with pytest.raises(
        TypeError,
        match="Référence de manifeste du plan invalide",
    ):
        _valider_structure_plan_baseline(plan)


@pytest.mark.parametrize(
    "migrations",
    [
        None,
        [],
        {},
        "migrations",
        True,
        42,
    ],
)
def test_structure_plan_baseline_inventaire_evolutif_invalide(
    plan_baseline_revalidation,
    migrations,
):
    plan = replace(
        plan_baseline_revalidation,
        migrations_evolutives=migrations,
    )

    with pytest.raises(
        TypeError,
        match="Structure de l'inventaire du plan invalide",
    ):
        _valider_structure_plan_baseline(plan)


@pytest.mark.parametrize(
    "migration",
    [
        None,
        {},
        "migration",
        True,
    ],
)
def test_structure_plan_baseline_objet_evolutif_invalide(
    plan_baseline_revalidation,
    migration,
):
    plan = replace(
        plan_baseline_revalidation,
        migrations_evolutives=(migration,),
    )

    with pytest.raises(
        TypeError,
        match="Type de migration du plan invalide",
    ):
        _valider_structure_plan_baseline(plan)


@pytest.mark.parametrize(
    ("champ", "valeur", "message"),
    [
        ("numero", True, "Type de numéro"),
        ("numero", 23.0, "Type de numéro"),
        ("nom", None, "Type de nom"),
        ("chemin", "database", "Type de chemin"),
        ("checksum_sha256", 42, "Type d'empreinte"),
    ],
)
def test_structure_plan_baseline_champ_evolutif_invalide(
    plan_baseline_revalidation,
    fabriquer_migration_classification,
    champ,
    valeur,
    message,
):
    migration = fabriquer_migration_classification(23)

    migration = replace(
        migration,
        **{champ: valeur},
    )

    plan = replace(
        plan_baseline_revalidation,
        migrations_evolutives=(migration,),
    )

    with pytest.raises(TypeError, match=message):
        _valider_structure_plan_baseline(plan)


# ============================================================
# VALIDATION STRUCTURELLE DU REGISTRE EVOLUTIF
# ============================================================


@pytest.fixture
def entree_registre_evolutif():
    return EntreeBaseline(
        migration_key="023_exemple",
        file_path="database/023_exemple.sql",
        checksum_sha256="a" * 64,
        application_mode="executed",
    )


def test_structure_plan_baseline_registre_evolutif_conforme(
    plan_baseline_revalidation,
    entree_registre_evolutif,
):
    plan = replace(
        plan_baseline_revalidation,
        registre_evolutif=(entree_registre_evolutif,),
    )

    assert _valider_structure_plan_baseline(plan) is None


@pytest.mark.parametrize(
    "registre",
    [
        None,
        [],
        {},
        "registre",
        True,
        42,
    ],
)
def test_structure_plan_baseline_registre_evolutif_invalide(
    plan_baseline_revalidation,
    registre,
):
    plan = replace(
        plan_baseline_revalidation,
        registre_evolutif=registre,
    )

    with pytest.raises(
        TypeError,
        match="Structure des inscriptions du plan invalide",
    ):
        _valider_structure_plan_baseline(plan)


@pytest.mark.parametrize(
    "entree",
    [
        None,
        {},
        "inscription",
        True,
        42,
    ],
)
def test_structure_plan_baseline_entree_registre_evolutif_invalide(
    plan_baseline_revalidation,
    entree,
):
    plan = replace(
        plan_baseline_revalidation,
        registre_evolutif=(entree,),
    )

    with pytest.raises(
        TypeError,
        match="Type d'inscription du plan invalide",
    ):
        _valider_structure_plan_baseline(plan)


@pytest.mark.parametrize(
    ("champ", "valeur"),
    [
        ("migration_key", None),
        ("file_path", 42),
        ("checksum_sha256", True),
        ("application_mode", []),
    ],
)
def test_structure_plan_baseline_champ_registre_evolutif_invalide(
    plan_baseline_revalidation,
    entree_registre_evolutif,
    champ,
    valeur,
):
    entree = replace(
        entree_registre_evolutif,
        **{champ: valeur},
    )

    plan = replace(
        plan_baseline_revalidation,
        registre_evolutif=(entree,),
    )

    with pytest.raises(
        TypeError,
        match=f"Type de champ d'inscription invalide : {champ}",
    ):
        _valider_structure_plan_baseline(plan)


def test_plan_baseline_registre_evolutif_immuable(
    plan_baseline_revalidation,
    entree_registre_evolutif,
):
    plan = replace(
        plan_baseline_revalidation,
        registre_evolutif=(entree_registre_evolutif,),
    )

    with pytest.raises(FrozenInstanceError):
        plan.registre_evolutif = ()

    with pytest.raises(FrozenInstanceError):
        plan.registre_evolutif[0].application_mode = "baseline"

# ============================================================
# INTEGRATION DES MIGRATIONS EVOLUTIVES
# ============================================================


@pytest.fixture
def environnement_baseline_evolutif(environnement_baseline):
    repertoire, chemin_manifeste, historiques = (
        environnement_baseline
    )

    chemin_manifeste_evolutif = (
        chemin_manifeste.parent
        / "migrations_evolutives_sha256.txt"
    )

    lignes = []
    evolutives = []

    for numero in (23, 24):
        nom = f"{numero:03d}_exemple.sql"
        chemin = repertoire / nom

        contenu = f"SELECT {numero};\n".encode("ascii")
        chemin.write_bytes(contenu)

        checksum = hashlib.sha256(contenu).hexdigest()

        lignes.append(
            f"{checksum}  database/{nom}\n"
        )

        evolutives.append(
            {
                "migration_key": nom.removesuffix(".sql"),
                "file_path": f"database/{nom}",
                "checksum_sha256": checksum,
                "application_mode": "executed",
            }
        )

    chemin_manifeste_evolutif.write_bytes(
        "".join(lignes).encode("ascii"),
    )

    return (
        repertoire,
        chemin_manifeste,
        chemin_manifeste_evolutif,
        historiques,
        evolutives,
    )


@pytest.mark.parametrize(
    ("nombre_historique", "nombre_evolutif", "statut"),
    [
        (0, 0, "a_inscrire"),
        (22, 0, "deja_conforme"),
        (22, 1, "deja_conforme"),
        (22, 2, "deja_conforme"),
    ],
)
def test_construire_plan_baseline_coexistence(
    environnement_baseline_evolutif,
    nombre_historique,
    nombre_evolutif,
    statut,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    registre = (
        historiques[:nombre_historique]
        + evolutives[:nombre_evolutif]
    )

    plan = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        registre,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    assert plan.statut == statut
    assert len(plan.migrations) == 22
    assert len(plan.migrations_evolutives) == 2

    assert [
        migration.numero
        for migration in plan.migrations_evolutives
    ] == [23, 24]

    assert plan.manifeste_evolutif.chemin == (
        chemin_evolutif.absolute()
    )

    assert plan.manifeste_evolutif == (
        capturer_manifeste_migrations(chemin_evolutif)
    )

    assert plan.registre_evolutif == tuple(
        EntreeBaseline(**entree)
        for entree in evolutives[:nombre_evolutif]
    )

    if nombre_historique == 0:
        assert plan.inscriptions == tuple(
            EntreeBaseline(**entree)
            for entree in historiques
        )

    else:
        assert plan.inscriptions == ()


@pytest.mark.parametrize(
    ("nombre", "message"),
    [
        (
            0,
            "Registre évolutif présent sans baseline historique",
        ),
        (
            1,
            "Registre historique partiellement renseigné",
        ),
        (
            21,
            "Registre historique partiellement renseigné",
        ),
    ],
)
def test_construire_plan_baseline_evolutif_historique_incomplet(
    environnement_baseline_evolutif,
    nombre,
    message,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    registre = historiques[:nombre] + evolutives

    with pytest.raises(ValueError, match=message):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            registre,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


def test_construire_plan_baseline_mode_evolutif_incompatible(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    evolutives[0]["application_mode"] = "baseline"

    with pytest.raises(
        ValueError,
        match="Mode incompatible avec le registre évolutif",
    ):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            historiques + evolutives,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


def test_construire_plan_baseline_registre_evolutif_trie(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    registre = list(
        reversed(historiques + evolutives),
    )

    plan = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        registre,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    assert plan.registre_evolutif == tuple(
        EntreeBaseline(**entree)
        for entree in evolutives
    )


@pytest.mark.parametrize("nombre", [0, 1, 2])
def test_revalider_plan_baseline_coexistence(
    environnement_baseline_evolutif,
    nombre,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    registre = historiques + evolutives[:nombre]

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        registre,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    actuel = revalider_plan_baseline(
        repertoire,
        chemin_manifeste,
        initial,
        list(reversed(registre)),
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    assert actuel == initial
    assert actuel is not initial

    assert actuel.manifeste_evolutif is not (
        initial.manifeste_evolutif
    )


@pytest.mark.parametrize(
    "cible",
    [
        "absent",
        "different",
    ],
)
def test_revalider_plan_baseline_chemin_evolutif_incoherent(
    environnement_baseline_evolutif,
    cible,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    chemin_actuel = (
        None
        if cible == "absent"
        else chemin_evolutif.with_name("autre.txt")
    )

    with pytest.raises(
        ValueError,
        match="Chemin du manifeste évolutif du plan incohérent",
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques,
            chemin_manifeste_evolutif=chemin_actuel,
        )


def test_revalider_plan_baseline_manifeste_evolutif_modifie(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    lignes = chemin_evolutif.read_bytes().splitlines(
        keepends=True,
    )

    chemin_evolutif.write_bytes(
        b"".join(reversed(lignes)),
    )

    with pytest.raises(
        ValueError,
        match=(
            "Manifeste évolutif modifié "
            "depuis la construction du plan"
        ),
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


def test_revalider_plan_baseline_inventaire_evolutif_altere(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    reference = replace(
        initial,
        migrations_evolutives=(
            initial.migrations_evolutives[0],
        ),
    )

    with pytest.raises(
        ValueError,
        match=(
            "Inventaire évolutif modifié "
            "depuis la construction du plan"
        ),
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            reference,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


@pytest.mark.parametrize(
    ("nombre_initial", "nombre_actuel"),
    [
        (0, 1),
        (1, 0),
        (1, 2),
        (2, 1),
    ],
)
def test_revalider_plan_baseline_registre_evolutif_modifie(
    environnement_baseline_evolutif,
    nombre_initial,
    nombre_actuel,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        evolutives,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques + evolutives[:nombre_initial],
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    with pytest.raises(
        ValueError,
        match=(
            "Registre évolutif modifié "
            "depuis la construction du plan"
        ),
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques + evolutives[:nombre_actuel],
            chemin_manifeste_evolutif=chemin_evolutif,
        )


# ============================================================
# INTEGRITE ET CONCURRENCE DES MIGRATIONS EVOLUTIVES
# ============================================================


@pytest.mark.parametrize(
    ("cible", "message"),
    [
        (
            "sql",
            "Migration modifiée depuis l'inventaire",
        ),
        (
            "manifeste",
            "Manifeste modifié depuis sa capture",
        ),
        (
            "ajout",
            "Migrations ajoutées depuis l'inventaire",
        ),
        (
            "suppression",
            "Migrations disparues depuis l'inventaire",
        ),
    ],
)
def test_construire_plan_baseline_concurrence_evolutive(
    environnement_baseline_evolutif,
    monkeypatch,
    cible,
    message,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    def valider_puis_modifier(migrations, manifeste):
        valider_perimetre_evolutif(
            migrations,
            manifeste,
        )

        if cible == "sql":
            chemin = repertoire / "023_exemple.sql"
            chemin.write_bytes(b"SELECT 999;\n")

        elif cible == "manifeste":
            lignes = chemin_evolutif.read_bytes().splitlines(
                keepends=True,
            )

            chemin_evolutif.write_bytes(
                b"".join(reversed(lignes)),
            )

        elif cible == "ajout":
            chemin = repertoire / "025_exemple.sql"
            chemin.write_bytes(b"SELECT 25;\n")

        else:
            chemin = repertoire / "024_exemple.sql"
            chemin.unlink()

    monkeypatch.setattr(
        "migration_manager.valider_perimetre_evolutif",
        valider_puis_modifier,
    )

    with pytest.raises(ValueError, match=message):
        construire_plan_baseline(
            repertoire,
            chemin_manifeste,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


@pytest.mark.parametrize(
    "cible",
    [
        "sql",
        "suppression",
        "ajout",
    ],
)
def test_revalider_plan_baseline_integrite_evolutive(
    environnement_baseline_evolutif,
    cible,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    chemin_sql = repertoire / "023_exemple.sql"

    if cible == "sql":
        chemin_sql.write_bytes(b"SELECT 999;\n")

    elif cible == "suppression":
        chemin_sql.unlink()

    else:
        chemin = repertoire / "025_exemple.sql"
        chemin.write_bytes(b"SELECT 25;\n")

    with pytest.raises(
        ValueError,
        match="Manifeste non conforme",
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


def test_revalider_plan_baseline_alteration_coordonnee_evolutive(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    chemin_sql = repertoire / "023_exemple.sql"

    ancien_checksum = calculer_checksum(chemin_sql)

    chemin_sql.write_bytes(b"SELECT 999;\n")

    nouveau_checksum = calculer_checksum(chemin_sql)

    contenu = chemin_evolutif.read_bytes()

    chemin_evolutif.write_bytes(
        contenu.replace(
            ancien_checksum.encode("ascii"),
            nouveau_checksum.encode("ascii"),
        ),
    )

    with pytest.raises(
        ValueError,
        match=(
            "Manifeste évolutif modifié "
            "depuis la construction du plan"
        ),
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


def test_revalider_plan_baseline_alteration_des_deux_manifestes(
    environnement_baseline_evolutif,
):
    (
        repertoire,
        chemin_manifeste,
        chemin_evolutif,
        historiques,
        _,
    ) = environnement_baseline_evolutif

    initial = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        historiques,
        chemin_manifeste_evolutif=chemin_evolutif,
    )

    for chemin in (
        chemin_manifeste,
        chemin_evolutif,
    ):
        lignes = chemin.read_bytes().splitlines(
            keepends=True,
        )

        chemin.write_bytes(
            b"".join(reversed(lignes)),
        )

    with pytest.raises(
        ValueError,
        match="Manifeste modifié depuis la construction du plan",
    ):
        revalider_plan_baseline(
            repertoire,
            chemin_manifeste,
            initial,
            historiques,
            chemin_manifeste_evolutif=chemin_evolutif,
        )


# ============================================================
# HARMONISATION DES NUMEROS DE MIGRATION
# ============================================================


def test_decouvrir_migrations_numero_zero_interdit(tmp_path):
    chemin = tmp_path / "000_exemple.sql"

    chemin.write_bytes(b"SELECT 1;\n")

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites : 0",
    ):
        decouvrir_migrations(tmp_path)


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_decouvrir_migrations_numero_autorise(
    tmp_path,
    numero,
):
    nom = f"{numero:03d}_exemple.sql"
    chemin = tmp_path / nom

    chemin.write_bytes(b"SELECT 1;\n")

    migrations = decouvrir_migrations(tmp_path)

    assert len(migrations) == 1
    assert migrations[0].numero == numero
    assert migrations[0].nom == nom


def test_lire_manifeste_migrations_numero_zero_interdit(
    tmp_path,
):
    chemin = tmp_path / "migrations_sha256.txt"
    checksum = "a" * 64

    chemin.write_bytes(
        f"{checksum}  database/000_exemple.sql\n".encode(
            "ascii",
        ),
    )

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites : 0",
    ):
        lire_manifeste_migrations(chemin)


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_lire_manifeste_migrations_numero_autorise(
    tmp_path,
    numero,
):
    chemin = tmp_path / "migrations_sha256.txt"
    nom = f"{numero:03d}_exemple.sql"
    checksum = "a" * 64

    chemin.write_bytes(
        f"{checksum}  database/{nom}\n".encode("ascii"),
    )

    assert lire_manifeste_migrations(chemin) == {
        nom: checksum,
    }


# ============================================================
# HARMONISATION NUMERIQUE DU COMPARATEUR
# ============================================================


def test_comparateur_refuse_numero_zero_inventaire(tmp_path):
    migration = Migration(
        numero=0,
        nom="000_exemple.sql",
        chemin=tmp_path / "000_exemple.sql",
        checksum_sha256="a" * 64,
    )

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites : 0",
    ):
        comparer_migrations([migration], [])


def test_comparateur_refuse_numero_zero_registre():
    enregistrement = {
        "migration_key": "000_exemple",
        "file_path": "database/000_exemple.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": "baseline",
    }

    with pytest.raises(
        ValueError,
        match="Numéro de migration hors limites : 0",
    ):
        comparer_migrations([], [enregistrement])


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_comparateur_accepte_numero_inventaire(
    tmp_path,
    numero,
):
    cle = f"{numero:03d}_exemple"
    nom = f"{cle}.sql"

    migration = Migration(
        numero=numero,
        nom=nom,
        chemin=tmp_path / nom,
        checksum_sha256="a" * 64,
    )

    assert comparer_migrations([migration], []) == [
        {
            "migration_key": cle,
            "statut": "non_enregistree",
        },
    ]


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_comparateur_accepte_numero_registre(numero):
    cle = f"{numero:03d}_exemple"

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{cle}.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": (
            "baseline" if numero <= 22 else "executed"
        ),
    }

    assert comparer_migrations([], [enregistrement]) == [
        {
            "migration_key": cle,
            "statut": "inconnue",
        },
    ]


# ============================================================
# EXCLUSION DES MIGRATIONS AUXILIAIRES DU COMPARATEUR
# ============================================================


@pytest.mark.parametrize("numero", [2, 23])
def test_comparateur_refuse_auxiliaire_inventaire(
    tmp_path,
    numero,
):
    nom = f"{numero:03d}_exemple_test_grants.sql"

    migration = Migration(
        numero=numero,
        nom=nom,
        chemin=tmp_path / nom,
        checksum_sha256="a" * 64,
    )

    with pytest.raises(
        ValueError,
        match="Migration auxiliaire interdite",
    ):
        comparer_migrations([migration], [])


@pytest.mark.parametrize("numero", [2, 23])
def test_comparateur_refuse_auxiliaire_registre(numero):
    cle = f"{numero:03d}_exemple_test_grants"

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{cle}.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": (
            "baseline" if numero <= 22 else "executed"
        ),
    }

    with pytest.raises(
        ValueError,
        match="Migration auxiliaire interdite",
    ):
        comparer_migrations([], [enregistrement])


@pytest.mark.parametrize(
    "suffixe",
    ["test", "grants", "test_grants_final", "test_grants_audit"],
)
def test_comparateur_accepte_suffixe_non_auxiliaire(
    tmp_path,
    suffixe,
):
    cle = f"023_exemple_{suffixe}"
    nom = f"{cle}.sql"

    migration = Migration(
        numero=23,
        nom=nom,
        chemin=tmp_path / nom,
        checksum_sha256="a" * 64,
    )

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{nom}",
        "checksum_sha256": "a" * 64,
        "application_mode": "executed",
    }

    assert comparer_migrations(
        [migration],
        [enregistrement],
    ) == [
        {
            "migration_key": cle,
            "statut": "conforme",
        },
    ]


# ============================================================
# UNICITE NUMERIQUE DU REGISTRE
# ============================================================


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_comparateur_refuse_doublon_numerique_registre(
    numero,
):
    enregistrements = []

    for suffixe in ("creation", "modification"):
        cle = f"{numero:03d}_{suffixe}"

        enregistrements.append(
            {
                "migration_key": cle,
                "file_path": f"database/{cle}.sql",
                "checksum_sha256": "a" * 64,
                "application_mode": (
                    "baseline" if numero <= 22 else "executed"
                ),
            }
        )

    with pytest.raises(
        ValueError,
        match=(
            "Numéro de migration enregistré en double : "
            f"{numero:03d}"
        ),
    ):
        comparer_migrations([], enregistrements)


@pytest.mark.parametrize(
    "numeros",
    [
        (1, 22),
        (22, 23),
        (23, 999),
        (999, 1),
    ],
)
def test_comparateur_accepte_numeros_distincts_registre(
    numeros,
):
    enregistrements = []

    for numero in numeros:
        cle = f"{numero:03d}_exemple"

        enregistrements.append(
            {
                "migration_key": cle,
                "file_path": f"database/{cle}.sql",
                "checksum_sha256": "a" * 64,
                "application_mode": (
                    "baseline" if numero <= 22 else "executed"
                ),
            }
        )

    assert comparer_migrations([], enregistrements) == [
        {
            "migration_key": f"{numero:03d}_exemple",
            "statut": "inconnue",
        }
        for numero in sorted(numeros)
    ]


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_comparateur_priorite_doublon_identifiant_registre(
    numero,
):
    cle = f"{numero:03d}_exemple"

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{cle}.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": (
            "baseline" if numero <= 22 else "executed"
        ),
    }

    with pytest.raises(
        ValueError,
        match=f"Migration enregistrée en double : {cle}",
    ):
        comparer_migrations(
            [],
            [enregistrement, enregistrement.copy()],
        )


# ============================================================
# COHERENCE DES MODES D'APPLICATION
# ============================================================


@pytest.mark.parametrize(
    ("numero", "mode"),
    [
        (1, "baseline"),
        (22, "baseline"),
        (23, "executed"),
        (999, "executed"),
    ],
)
def test_comparateur_accepte_mode_coherent(numero, mode):
    cle = f"{numero:03d}_exemple"

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{cle}.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": mode,
    }

    assert comparer_migrations([], [enregistrement]) == [
        {
            "migration_key": cle,
            "statut": "inconnue",
        },
    ]


@pytest.mark.parametrize(
    ("numero", "mode", "message"),
    [
        (1, "executed", "Mode incompatible avec la baseline"),
        (22, "executed", "Mode incompatible avec la baseline"),
        (
            23,
            "baseline",
            "Mode incompatible avec le registre évolutif",
        ),
        (
            999,
            "baseline",
            "Mode incompatible avec le registre évolutif",
        ),
    ],
)
def test_comparateur_refuse_mode_incoherent(
    numero,
    mode,
    message,
):
    cle = f"{numero:03d}_exemple"

    enregistrement = {
        "migration_key": cle,
        "file_path": f"database/{cle}.sql",
        "checksum_sha256": "a" * 64,
        "application_mode": mode,
    }

    with pytest.raises(
        ValueError,
        match=f"{message} : {cle}",
    ):
        comparer_migrations([], [enregistrement])


@pytest.mark.parametrize("numero", [1, 22, 23, 999])
def test_manifeste_accepte_mode_synthetique(
    tmp_path,
    numero,
):
    nom = f"{numero:03d}_exemple.sql"

    migration = Migration(
        numero=numero,
        nom=nom,
        chemin=tmp_path / nom,
        checksum_sha256="a" * 64,
    )

    manifeste = {
        nom: migration.checksum_sha256,
    }

    assert valider_manifeste_migrations(
        [migration],
        manifeste,
    ) is None


def test_plan_reel_refuse_manifeste_evolutif_absent():
    racine = Path(__file__).resolve().parents[1]

    with pytest.raises(
        ValueError,
        match="Migrations évolutives non autorisées : manifeste absent",
    ):
        construire_plan_baseline(
            racine / "database",
            racine / "docs/audit/migrations_sha256.txt",
            [],
        )
