"""Inventaire et contrôle d'intégrité des migrations NetAtlas."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

MIGRATION_PATTERN = re.compile(r"^([0-9]{3})_[a-zA-Z0-9_]+\.sql$")

BASELINE_PREMIERE_MIGRATION = 1
BASELINE_DERNIERE_MIGRATION = 22

MIGRATION_PREMIERE_EVOLUTIVE = 23
MIGRATION_DERNIERE_AUTORISEE = 999


@dataclass(frozen=True)
class Migration:
    """Description d'une migration SQL versionnée."""

    numero: int
    nom: str
    chemin: Path
    checksum_sha256: str


@dataclass(frozen=True)
class InventaireMigrations:
    """Classification immuable des migrations SQL."""

    historiques: tuple[Migration, ...]
    evolutives: tuple[Migration, ...]


@dataclass(frozen=True)
class ManifesteMigrations:
    """Description immuable d'un manifeste de migrations."""

    chemin: Path
    checksum_sha256: str
    entrees: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class EntreeBaseline:
    """Description immuable d'une inscription historique."""

    migration_key: str
    file_path: str
    checksum_sha256: str
    application_mode: str


@dataclass(frozen=True)
class PlanBaseline:
    """Description immuable d'un plan de baseline historique."""

    repertoire: Path
    manifeste: ManifesteMigrations
    migrations: tuple[Migration, ...]
    statut: str
    inscriptions: tuple[EntreeBaseline, ...]
    migrations_evolutives: tuple[Migration, ...] = ()
    manifeste_evolutif: ManifesteMigrations | None = None
    registre_evolutif: tuple[EntreeBaseline, ...] = ()


def ouvrir_repertoire_securise(repertoire: Path) -> int:
    """Ouvre un répertoire sans suivre de liens symboliques."""

    repertoire = Path(repertoire).absolute()

    if ".." in repertoire.parts:
        raise ValueError(
            f"Chemin contenant une remontée interdite : {repertoire}"
        )

    options = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | os.O_CLOEXEC
    )

    descripteur = os.open(
        repertoire.anchor,
        options,
    )

    try:
        for composant in repertoire.parts[1:]:
            suivant = os.open(
                composant,
                options,
                dir_fd=descripteur,
            )

            os.close(descripteur)
            descripteur = suivant

        return descripteur

    except BaseException:
        os.close(descripteur)
        raise


def _identite_fichier(informations: os.stat_result) -> tuple:
    """Retourne les caractéristiques physiques contrôlées."""

    return (
        informations.st_dev,
        informations.st_ino,
        informations.st_mode,
        informations.st_nlink,
        informations.st_size,
        informations.st_mtime_ns,
        informations.st_ctime_ns,
    )


def _verifier_identite_repertoire(
    repertoire: Path,
    descripteur_initial: int,
    informations_initiales: os.stat_result,
) -> None:
    """Vérifie la stabilité physique du répertoire inventorié."""

    descripteur_final = ouvrir_repertoire_securise(
        repertoire,
    )

    try:
        informations_finales = os.fstat(
            descripteur_final,
        )

        informations_actuelles = os.fstat(
            descripteur_initial,
        )

        if (
            _identite_fichier(informations_initiales)
            != _identite_fichier(informations_actuelles)
            or _identite_fichier(informations_actuelles)
            != _identite_fichier(informations_finales)
        ):
            raise ValueError(
                f"Répertoire modifié pendant l'inventaire : "
                f"{repertoire}"
            )

    finally:
        os.close(descripteur_final)


def _lire_fichier_depuis_repertoire(
    descripteur_repertoire: int,
    nom: str,
    chemin: Path,
    informations_attendues: os.stat_result | None = None,
) -> bytes:
    """Lit un fichier depuis un répertoire physique déjà ouvert."""

    if not nom or nom in {".", ".."} or "/" in nom:
        raise ValueError(
            f"Nom de fichier invalide : {nom}"
        )

    options_fichier = (
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_CLOEXEC
        | os.O_NONBLOCK
    )

    descripteur_fichier = os.open(
        nom,
        options_fichier,
        dir_fd=descripteur_repertoire,
    )

    try:
        avant = os.fstat(descripteur_fichier)

        if not stat.S_ISREG(avant.st_mode):
            raise ValueError(
                f"Fichier non régulier interdit : {chemin}"
            )

        if avant.st_nlink != 1:
            raise ValueError(
                f"Nombre de liens physiques invalide : {chemin}"
            )

        if (
            informations_attendues is not None
            and _identite_fichier(informations_attendues)
            != _identite_fichier(avant)
        ):
            raise ValueError(
                f"Fichier modifié avant la lecture : {chemin}"
            )

        blocs = []

        while True:
            bloc = os.read(
                descripteur_fichier,
                65536,
            )

            if not bloc:
                break

            blocs.append(bloc)

        contenu = b"".join(blocs)

        apres = os.fstat(descripteur_fichier)

        if (
            _identite_fichier(avant)
            != _identite_fichier(apres)
            or len(contenu) != apres.st_size
        ):
            raise ValueError(
                f"Fichier modifié pendant la lecture : {chemin}"
            )

        return contenu

    finally:
        os.close(descripteur_fichier)

def lire_fichier_securise(chemin: Path) -> bytes:
    """Lit un fichier régulier sans suivre de liens symboliques."""

    chemin = Path(chemin).absolute()

    if ".." in chemin.parts:
        raise ValueError(
            f"Chemin contenant une remontée interdite : {chemin}"
        )

    if not chemin.name:
        raise ValueError(
            f"Chemin de fichier invalide : {chemin}"
        )

    descripteur_repertoire = ouvrir_repertoire_securise(
        chemin.parent,
    )

    try:
        return _lire_fichier_depuis_repertoire(
            descripteur_repertoire,
            chemin.name,
            chemin,
        )

    finally:
        os.close(descripteur_repertoire)



def calculer_checksum(chemin: Path) -> str:
    """Calcule l'empreinte SHA-256 du contenu exact d'un fichier."""

    chemin = Path(chemin)

    if chemin.is_symlink():
        raise ValueError(
            f"Lien symbolique interdit : {chemin}"
        )

    contenu = lire_fichier_securise(chemin)

    return hashlib.sha256(contenu).hexdigest()


def _valider_numero_migration(numero: int) -> None:
    """Contrôle le type et les limites d'un numéro de migration."""

    if type(numero) is not int:
        raise TypeError(
            "Type de numéro de migration invalide"
        )

    if not (
        BASELINE_PREMIERE_MIGRATION
        <= numero
        <= MIGRATION_DERNIERE_AUTORISEE
    ):
        raise ValueError(
            f"Numéro de migration hors limites : {numero}"
        )


def decouvrir_migrations(repertoire: Path) -> list[Migration]:
    """Découvre les migrations SQL officielles sans les exécuter."""

    repertoire = Path(repertoire)

    if repertoire.is_symlink():
        raise ValueError(
            f"Répertoire symbolique interdit : {repertoire}"
        )

    if not repertoire.is_dir():
        raise ValueError(
            f"Répertoire de migrations introuvable : {repertoire}"
        )

    migrations = []
    numeros_vus = set()

    descripteur = ouvrir_repertoire_securise(repertoire)

    try:
        informations_initiales = os.fstat(descripteur)

        for nom in sorted(os.listdir(descripteur)):
            correspondance = MIGRATION_PATTERN.fullmatch(nom)

            if correspondance is None:
                continue

            if nom.endswith("_test_grants.sql"):
                continue

            chemin = repertoire / nom

            informations = os.stat(
                nom,
                dir_fd=descripteur,
                follow_symlinks=False,
            )

            if stat.S_ISLNK(informations.st_mode):
                raise ValueError(
                    f"Lien symbolique interdit : {chemin}"
                )

            if not stat.S_ISREG(informations.st_mode):
                continue

            numero = int(correspondance.group(1))

            _valider_numero_migration(numero)

            if numero in numeros_vus:
                raise ValueError(
                    f"Numéro de migration dupliqué : {numero:03d}"
                )

            numeros_vus.add(numero)

            contenu = _lire_fichier_depuis_repertoire(
                descripteur,
                nom,
                chemin,
                informations_attendues=informations,
            )

            migrations.append(
                Migration(
                    numero=numero,
                    nom=nom,
                    chemin=chemin,
                    checksum_sha256=hashlib.sha256(
                        contenu,
                    ).hexdigest(),
                )
            )

        _verifier_identite_repertoire(
            repertoire,
            descripteur,
            informations_initiales,
        )

    finally:
        os.close(descripteur)

    return sorted(
        migrations,
        key=lambda migration: migration.numero,
    )


def classer_migrations(
    migrations: list[Migration],
) -> InventaireMigrations:
    """Sépare les migrations historiques et évolutives."""

    if type(migrations) is not list:
        raise TypeError(
            "L'inventaire des migrations doit être une liste"
        )

    historiques = []
    evolutives = []
    numeros_vus = set()

    for migration in migrations:
        if type(migration) is not Migration:
            raise TypeError(
                "Type de migration invalide dans l'inventaire"
            )

        numero = migration.numero

        _valider_numero_migration(numero)

        if numero in numeros_vus:
            raise ValueError(
                f"Numéro de migration dupliqué : {numero:03d}"
            )

        numeros_vus.add(numero)

        if numero < MIGRATION_PREMIERE_EVOLUTIVE:
            historiques.append(migration)

        else:
            evolutives.append(migration)

    return InventaireMigrations(
        historiques=tuple(
            sorted(
                historiques,
                key=lambda migration: migration.numero,
            )
        ),
        evolutives=tuple(
            sorted(
                evolutives,
                key=lambda migration: migration.numero,
            )
        ),
    )


def _analyser_manifeste_migrations(
    contenu: bytes,
) -> dict[str, str]:
    """Analyse les octets d'un manifeste au format ASCII LF strict."""

    texte = contenu.decode("ascii")

    if not texte:
        raise ValueError("Manifeste de migrations vide")

    if not texte.endswith("\n"):
        raise ValueError(
            "Manifeste sans LF final"
        )

    manifeste = {}
    numeros_vus = set()

    for numero_ligne, ligne in enumerate(
        texte.removesuffix("\n").split("\n"),
        start=1,
    ):
        correspondance = re.fullmatch(
            r"([0-9a-f]{64})  database/([0-9]{3}_[a-zA-Z0-9_]+\.sql)",
            ligne,
        )

        if correspondance is None:
            raise ValueError(
                f"Ligne de manifeste invalide : {numero_ligne}"
            )

        checksum, nom = correspondance.groups()
        numero = int(nom[:3])

        _valider_numero_migration(numero)

        if nom.endswith("_test_grants.sql"):
            raise ValueError(
                f"Migration auxiliaire interdite : {nom}"
            )

        if nom in manifeste:
            raise ValueError(
                f"Migration dupliquée dans le manifeste : {nom}"
            )

        if numero in numeros_vus:
            raise ValueError(
                f"Numéro dupliqué dans le manifeste : {numero:03d}"
            )

        numeros_vus.add(numero)
        manifeste[nom] = checksum

    return manifeste


def capturer_manifeste_migrations(
    chemin: Path,
) -> ManifesteMigrations:
    """Capture une référence immuable du manifeste historique."""

    chemin = Path(chemin).absolute()

    if chemin.is_symlink():
        raise ValueError(
            f"Manifeste symbolique interdit : {chemin}"
        )

    if not chemin.is_file():
        raise ValueError(
            f"Manifeste de migrations introuvable : {chemin}"
        )

    contenu = lire_fichier_securise(chemin)

    manifeste = _analyser_manifeste_migrations(
        contenu,
    )

    return ManifesteMigrations(
        chemin=chemin,
        checksum_sha256=hashlib.sha256(
            contenu,
        ).hexdigest(),
        entrees=tuple(manifeste.items()),
    )


def lire_manifeste_migrations(
    chemin: Path,
) -> dict[str, str]:
    """Lit et valide le manifeste SHA-256 des migrations historiques."""

    manifeste = capturer_manifeste_migrations(
        chemin,
    )

    return dict(manifeste.entrees)


def revalider_manifeste_migrations(
    chemin: Path,
    reference: ManifesteMigrations,
) -> ManifesteMigrations:
    """Revalide le contenu exact d'un manifeste historique."""

    chemin = Path(chemin).absolute()

    if not isinstance(reference, ManifesteMigrations):
        raise TypeError(
            "Référence de manifeste invalide"
        )

    if (
        not isinstance(reference.chemin, Path)
        or reference.chemin != chemin
    ):
        raise ValueError(
            f"Chemin de manifeste incohérent : {chemin}"
        )

    actuel = capturer_manifeste_migrations(
        chemin,
    )

    if (
        actuel.checksum_sha256
        != reference.checksum_sha256
    ):
        raise ValueError(
            f"Manifeste modifié depuis sa capture : {chemin}"
        )

    if actuel.entrees != reference.entrees:
        raise ValueError(
            f"Entrées du manifeste incohérentes : {chemin}"
        )

    return actuel


def lire_migrations_enregistrees(connexion):
    """Lit le registre des migrations sans le modifier."""

    with connexion.cursor() as curseur:
        curseur.execute(
            """
            SELECT
                migration_key,
                file_path,
                checksum_sha256,
                application_mode,
                applied_at
            FROM public.schema_migrations
            ORDER BY migration_key
            """
        )

        lignes = curseur.fetchall()

    return [
        {
            "migration_key": ligne[0],
            "file_path": ligne[1],
            "checksum_sha256": ligne[2],
            "application_mode": ligne[3],
            "applied_at": ligne[4],
        }
        for ligne in lignes
    ]


def _determiner_mode_migration(numero: int) -> str:
    """Détermine le mode autorisé selon le numéro de migration."""

    _valider_numero_migration(numero)

    if numero <= BASELINE_DERNIERE_MIGRATION:
        return "baseline"

    return "executed"


def comparer_migrations(migrations, enregistrements):
    """Compare les migrations SQL avec leur historique enregistré."""

    fichiers = {}
    numeros_vus = set()

    for migration in migrations:
        correspondance = (
            MIGRATION_PATTERN.fullmatch(migration.nom)
            if isinstance(migration.nom, str)
            else None
        )

        if correspondance is None:
            raise ValueError(
                f"Nom de migration invalide : {migration.nom}"
            )

        if migration.nom.endswith("_test_grants.sql"):
            raise ValueError(
                f"Migration auxiliaire interdite : {migration.nom}"
            )

        numero_attendu = int(correspondance.group(1))

        _valider_numero_migration(numero_attendu)

        if (
            type(migration.numero) is not int
            or migration.numero != numero_attendu
        ):
            raise ValueError(
                f"Numéro de migration incohérent : {migration.nom}"
            )

        checksum = migration.checksum_sha256

        if not isinstance(checksum, str) or not re.fullmatch(
            r"[0-9a-f]{64}", checksum
        ):
            raise ValueError(
                f"Empreinte SHA-256 de migration invalide : {migration.nom}"
            )

        cle = migration.nom.removesuffix(".sql")

        if cle in fichiers:
            raise ValueError(
                f"Migration présente en double : {cle}"
            )

        if migration.numero in numeros_vus:
            raise ValueError(
                f"Numéro de migration dupliqué : {migration.numero:03d}"
            )

        numeros_vus.add(migration.numero)
        fichiers[cle] = migration

    historiques = {}
    numeros_registre_vus = set()

    for ligne in enregistrements:
        cle = ligne.get("migration_key")
        chemin = ligne.get("file_path")
        mode = ligne.get("application_mode")

        if not isinstance(cle, str) or not MIGRATION_PATTERN.fullmatch(
            f"{cle}.sql"
        ):
            raise ValueError(
                f"Identifiant de migration invalide : {cle}"
            )

        if cle.endswith("_test_grants"):
            raise ValueError(
                f"Migration auxiliaire interdite : {cle}"
            )

        numero = int(cle[:3])

        _valider_numero_migration(numero)

        chemin_attendu = f"database/{cle}.sql"

        if chemin != chemin_attendu:
            raise ValueError(
                f"Chemin de migration invalide : {cle}"
            )

        if not isinstance(mode, str) or mode not in {
            "executed",
            "baseline",
        }:
            raise ValueError(
                f"Mode de migration invalide : {cle}"
            )

        mode_attendu = _determiner_mode_migration(numero)

        if mode != mode_attendu:
            if mode_attendu == "baseline":
                raise ValueError(
                    f"Mode incompatible avec la baseline : {cle}"
                )

            raise ValueError(
                f"Mode incompatible avec le registre évolutif : {cle}"
            )

        checksum = ligne.get("checksum_sha256")

        if not isinstance(checksum, str) or not re.fullmatch(
            r"[0-9a-f]{64}", checksum
        ):
            raise ValueError(
                f"Empreinte SHA-256 invalide : {cle}"
            )

        if cle in historiques:
            raise ValueError(
                f"Migration enregistrée en double : {cle}"
            )

        if numero in numeros_registre_vus:
            raise ValueError(
                f"Numéro de migration enregistré en double : {numero:03d}"
            )

        numeros_registre_vus.add(numero)
        historiques[cle] = ligne

    resultats = []

    for cle, migration in fichiers.items():
        historique = historiques.get(cle)

        if historique is None:
            statut = "non_enregistree"
        elif historique["checksum_sha256"] != migration.checksum_sha256:
            statut = "integrite_invalide"
        else:
            statut = "conforme"

        resultats.append(
            {
                "migration_key": cle,
                "statut": statut,
            }
        )

    for cle in historiques.keys() - fichiers.keys():
        resultats.append(
            {
                "migration_key": cle,
                "statut": "inconnue",
            }
        )

    return sorted(
        resultats,
        key=lambda resultat: resultat["migration_key"],
    )


def revalider_inventaire_migrations(
    repertoire: Path,
    migrations: list[Migration],
) -> list[Migration]:
    """Revalide physiquement un inventaire de migrations SQL."""

    repertoire = Path(repertoire)

    if not migrations:
        raise ValueError("Inventaire de migrations vide")

    comparer_migrations(migrations, [])

    inventaire_initial = {}

    for migration in migrations:
        chemin_attendu = repertoire / migration.nom

        if (
            not isinstance(migration.chemin, Path)
            or migration.chemin.absolute()
            != chemin_attendu.absolute()
        ):
            raise ValueError(
                f"Chemin de migration incohérent : {migration.nom}"
            )

        inventaire_initial[migration.nom] = migration

    migrations_actuelles = decouvrir_migrations(repertoire)

    inventaire_actuel = {
        migration.nom: migration
        for migration in migrations_actuelles
    }

    migrations_manquantes = sorted(
        inventaire_initial.keys() - inventaire_actuel.keys()
    )

    migrations_supplementaires = sorted(
        inventaire_actuel.keys() - inventaire_initial.keys()
    )

    if migrations_manquantes:
        raise ValueError(
            "Migrations disparues depuis l'inventaire : "
            + ", ".join(migrations_manquantes)
        )

    if migrations_supplementaires:
        raise ValueError(
            "Migrations ajoutées depuis l'inventaire : "
            + ", ".join(migrations_supplementaires)
        )

    for nom, migration_initiale in inventaire_initial.items():
        migration_actuelle = inventaire_actuel[nom]

        if (
            migration_initiale.checksum_sha256
            != migration_actuelle.checksum_sha256
        ):
            raise ValueError(
                f"Migration modifiée depuis l'inventaire : {nom}"
            )

    return migrations_actuelles


def valider_manifeste_migrations(
    migrations: list[Migration],
    manifeste: dict[str, str],
) -> None:
    """Vérifie la conformité de l'inventaire au manifeste historique."""

    if not manifeste:
        raise ValueError("Manifeste de migrations vide")

    if not migrations:
        raise ValueError("Inventaire de migrations vide")

    enregistrements = []

    for nom, checksum in manifeste.items():
        if not isinstance(nom, str) or not MIGRATION_PATTERN.fullmatch(
            nom
        ):
            raise ValueError(
                f"Nom de migration invalide dans le manifeste : {nom}"
            )

        if nom.endswith("_test_grants.sql"):
            raise ValueError(
                f"Migration auxiliaire interdite : {nom}"
            )

        cle = nom.removesuffix(".sql")

        enregistrements.append(
            {
                "migration_key": cle,
                "file_path": f"database/{nom}",
                "checksum_sha256": checksum,
                "application_mode": _determiner_mode_migration(
                    int(cle[:3]),
                ),
            }
        )

    resultats = comparer_migrations(
        migrations,
        enregistrements,
    )

    for resultat in resultats:
        cle = resultat["migration_key"]
        statut = resultat["statut"]

        if statut != "conforme":
            raise ValueError(
                f"Manifeste non conforme : {cle} ({statut})"
            )

def valider_perimetre_baseline(
    migrations: list[Migration],
    manifeste: dict[str, str],
) -> None:
    """Vérifie le périmètre de la baseline historique initiale."""

    valider_manifeste_migrations(
        migrations,
        manifeste,
    )

    numeros_attendus = set(
        range(
            BASELINE_PREMIERE_MIGRATION,
            BASELINE_DERNIERE_MIGRATION + 1,
        )
    )

    numeros_presents = {
        migration.numero
        for migration in migrations
    }

    numeros_manquants = sorted(
        numeros_attendus - numeros_presents
    )

    numeros_supplementaires = sorted(
        numeros_presents - numeros_attendus
    )

    if numeros_manquants:
        raise ValueError(
            "Migrations historiques manquantes : "
            + ", ".join(
                f"{numero:03d}"
                for numero in numeros_manquants
            )
        )

    if numeros_supplementaires:
        raise ValueError(
            "Migrations hors périmètre historique : "
            + ", ".join(
                f"{numero:03d}"
                for numero in numeros_supplementaires
            )
        )


def valider_perimetre_evolutif(
    migrations: list[Migration],
    manifeste: dict[str, str] | None = None,
) -> None:
    """Vérifie le périmètre autorisé des migrations évolutives."""

    inventaire = classer_migrations(migrations)

    if inventaire.historiques:
        raise ValueError(
            "Migration historique interdite "
            "dans le périmètre évolutif"
        )

    if manifeste is None:
        if inventaire.evolutives:
            raise ValueError(
                "Migrations évolutives non autorisées : "
                "manifeste absent"
            )

        return

    if type(manifeste) is not dict:
        raise TypeError(
            "Type de manifeste évolutif invalide"
        )

    valider_manifeste_migrations(
        list(inventaire.evolutives),
        manifeste,
    )


def _valider_structure_registre_baseline(
    enregistrements: list[dict],
) -> list[dict]:
    """Valide et copie les données du registre historique."""

    if type(enregistrements) is not list:
        raise TypeError(
            "Le registre des migrations doit être une liste"
        )

    champs_obligatoires = {
        "migration_key",
        "file_path",
        "checksum_sha256",
        "application_mode",
    }

    champs_autorises = champs_obligatoires | {
        "applied_at",
    }

    registre = []

    for indice, enregistrement in enumerate(
        enregistrements,
        start=1,
    ):
        if type(enregistrement) is not dict:
            raise TypeError(
                f"Enregistrement de migration invalide : {indice}"
            )

        copie = enregistrement.copy()

        champs = set(copie)

        if not champs_obligatoires.issubset(champs):
            raise ValueError(
                f"Champs obligatoires manquants : "
                f"enregistrement {indice}"
            )

        if not champs.issubset(champs_autorises):
            raise ValueError(
                f"Champs non autorisés : "
                f"enregistrement {indice}"
            )

        for champ in sorted(champs_obligatoires):
            if type(copie[champ]) is not str:
                raise TypeError(
                    f"Type de champ invalide : {champ} "
                    f"(enregistrement {indice})"
                )

        registre.append(copie)

    return registre


def construire_plan_baseline(
    repertoire: Path,
    chemin_manifeste: Path,
    enregistrements: list[dict],
    *,
    chemin_manifeste_evolutif: Path | None = None,
) -> PlanBaseline:
    """Construit un plan historique sans effectuer d'écriture SQL."""

    repertoire = Path(repertoire).absolute()
    chemin_manifeste = Path(chemin_manifeste).absolute()

    migrations = decouvrir_migrations(repertoire)
    inventaire = classer_migrations(migrations)

    migrations_historiques = list(inventaire.historiques)
    migrations_evolutives = list(inventaire.evolutives)

    manifeste = capturer_manifeste_migrations(
        chemin_manifeste,
    )

    valider_perimetre_baseline(
        migrations_historiques,
        dict(manifeste.entrees),
    )

    manifeste_evolutif = None

    if chemin_manifeste_evolutif is not None:
        chemin_manifeste_evolutif = Path(
            chemin_manifeste_evolutif,
        ).absolute()

        manifeste_evolutif = capturer_manifeste_migrations(
            chemin_manifeste_evolutif,
        )

    valider_perimetre_evolutif(
        migrations_evolutives,
        (
            dict(manifeste_evolutif.entrees)
            if manifeste_evolutif is not None
            else None
        ),
    )

    enregistrements = _valider_structure_registre_baseline(
        enregistrements,
    )

    resultats = comparer_migrations(
        migrations,
        enregistrements,
    )

    for resultat in resultats:
        cle = resultat["migration_key"]
        statut = resultat["statut"]

        if statut not in {
            "conforme",
            "non_enregistree",
        }:
            raise ValueError(
                f"Registre incompatible avec la baseline : "
                f"{cle} ({statut})"
            )

    cles_historiques = {
        migration.nom.removesuffix(".sql")
        for migration in migrations_historiques
    }

    registre_historique = []
    registre_evolutif = []

    for enregistrement in enregistrements:
        cle = enregistrement["migration_key"]

        if cle in cles_historiques:
            registre_historique.append(enregistrement)

        else:
            registre_evolutif.append(enregistrement)

    if not registre_historique:
        if registre_evolutif:
            raise ValueError(
                "Registre évolutif présent sans baseline historique"
            )

        statut_plan = "a_inscrire"

        inscriptions = tuple(
            EntreeBaseline(
                migration_key=migration.nom.removesuffix(".sql"),
                file_path=f"database/{migration.nom}",
                checksum_sha256=migration.checksum_sha256,
                application_mode="baseline",
            )
            for migration in migrations_historiques
        )

    else:
        if len(registre_historique) != len(migrations_historiques):
            raise ValueError(
                "Registre historique partiellement renseigné"
            )

        statut_plan = "deja_conforme"
        inscriptions = ()

    reference_registre_evolutif = tuple(
        EntreeBaseline(
            migration_key=enregistrement["migration_key"],
            file_path=enregistrement["file_path"],
            checksum_sha256=enregistrement["checksum_sha256"],
            application_mode=enregistrement["application_mode"],
        )
        for enregistrement in sorted(
            registre_evolutif,
            key=lambda entree: entree["migration_key"],
        )
    )

    revalider_inventaire_migrations(
        repertoire,
        migrations,
    )

    revalider_manifeste_migrations(
        chemin_manifeste,
        manifeste,
    )

    if manifeste_evolutif is not None:
        revalider_manifeste_migrations(
            chemin_manifeste_evolutif,
            manifeste_evolutif,
        )

    return PlanBaseline(
        repertoire=repertoire,
        manifeste=manifeste,
        migrations=tuple(migrations_historiques),
        statut=statut_plan,
        inscriptions=inscriptions,
        migrations_evolutives=tuple(migrations_evolutives),
        manifeste_evolutif=manifeste_evolutif,
        registre_evolutif=reference_registre_evolutif,
    )


def _valider_structure_plan_baseline(
    reference: PlanBaseline,
) -> None:
    """Contrôle strictement la structure d'un plan historique."""

    if type(reference) is not PlanBaseline:
        raise TypeError(
            "Référence de plan baseline invalide"
        )

    type_chemin = type(Path())

    if type(reference.repertoire) is not type_chemin:
        raise TypeError(
            "Type de répertoire du plan invalide"
        )

    manifestes = [reference.manifeste]

    if reference.manifeste_evolutif is not None:
        manifestes.append(reference.manifeste_evolutif)

    for manifeste in manifestes:
        if type(manifeste) is not ManifesteMigrations:
            raise TypeError(
                "Référence de manifeste du plan invalide"
            )

        if type(manifeste.chemin) is not type_chemin:
            raise TypeError(
                "Type de chemin du manifeste invalide"
            )

        if type(manifeste.checksum_sha256) is not str:
            raise TypeError(
                "Type d'empreinte du manifeste invalide"
            )

        if type(manifeste.entrees) is not tuple:
            raise TypeError(
                "Structure des entrées du manifeste invalide"
            )

        for indice, entree in enumerate(
            manifeste.entrees,
            start=1,
        ):
            if type(entree) is not tuple:
                raise TypeError(
                    f"Type d'entrée du manifeste invalide : {indice}"
                )

            if len(entree) != 2:
                raise ValueError(
                    f"Entrée du manifeste incomplète ou excessive : "
                    f"{indice}"
                )

            for valeur in entree:
                if type(valeur) is not str:
                    raise TypeError(
                        f"Type de valeur du manifeste invalide : "
                        f"{indice}"
                    )

    inventaires = (
        reference.migrations,
        reference.migrations_evolutives,
    )

    for migrations in inventaires:
        if type(migrations) is not tuple:
            raise TypeError(
                "Structure de l'inventaire du plan invalide"
            )

        for indice, migration in enumerate(
            migrations,
            start=1,
        ):
            if type(migration) is not Migration:
                raise TypeError(
                    f"Type de migration du plan invalide : {indice}"
                )

            if type(migration.numero) is not int:
                raise TypeError(
                    f"Type de numéro de migration invalide : {indice}"
                )

            if type(migration.nom) is not str:
                raise TypeError(
                    f"Type de nom de migration invalide : {indice}"
                )

            if type(migration.chemin) is not type_chemin:
                raise TypeError(
                    f"Type de chemin de migration invalide : {indice}"
                )

            if type(migration.checksum_sha256) is not str:
                raise TypeError(
                    f"Type d'empreinte de migration invalide : {indice}"
                )

    if type(reference.statut) is not str:
        raise TypeError(
            "Type de statut du plan invalide"
        )

    ensembles_inscriptions = (
        reference.inscriptions,
        reference.registre_evolutif,
    )

    champs_inscription = (
        "migration_key",
        "file_path",
        "checksum_sha256",
        "application_mode",
    )

    for inscriptions in ensembles_inscriptions:
        if type(inscriptions) is not tuple:
            raise TypeError(
                "Structure des inscriptions du plan invalide"
            )

        for indice, inscription in enumerate(
            inscriptions,
            start=1,
        ):
            if type(inscription) is not EntreeBaseline:
                raise TypeError(
                    f"Type d'inscription du plan invalide : {indice}"
                )

            for champ in champs_inscription:
                if type(getattr(inscription, champ)) is not str:
                    raise TypeError(
                        f"Type de champ d'inscription invalide : "
                        f"{champ} (inscription {indice})"
                    )


def revalider_plan_baseline(
    repertoire: Path,
    chemin_manifeste: Path,
    reference: PlanBaseline,
    enregistrements: list[dict],
    *,
    chemin_manifeste_evolutif: Path | None = None,
) -> PlanBaseline:
    """Revalide un plan historique à partir de données actualisées."""

    _valider_structure_plan_baseline(reference)

    repertoire = Path(repertoire).absolute()
    chemin_manifeste = Path(chemin_manifeste).absolute()

    if reference.repertoire != repertoire:
        raise ValueError(
            "Répertoire du plan baseline incohérent"
        )

    if reference.manifeste.chemin != chemin_manifeste:
        raise ValueError(
            "Chemin du manifeste du plan incohérent"
        )

    chemin_evolutif_reference = (
        reference.manifeste_evolutif.chemin
        if reference.manifeste_evolutif is not None
        else None
    )

    if chemin_manifeste_evolutif is not None:
        chemin_manifeste_evolutif = Path(
            chemin_manifeste_evolutif,
        ).absolute()

    if chemin_evolutif_reference != chemin_manifeste_evolutif:
        raise ValueError(
            "Chemin du manifeste évolutif du plan incohérent"
        )

    plan_actuel = construire_plan_baseline(
        repertoire,
        chemin_manifeste,
        enregistrements,
        chemin_manifeste_evolutif=chemin_manifeste_evolutif,
    )

    if plan_actuel.manifeste != reference.manifeste:
        raise ValueError(
            "Manifeste modifié depuis la construction du plan"
        )

    if plan_actuel.manifeste_evolutif != reference.manifeste_evolutif:
        raise ValueError(
            "Manifeste évolutif modifié depuis la construction du plan"
        )

    if plan_actuel.migrations != reference.migrations:
        raise ValueError(
            "Inventaire modifié depuis la construction du plan"
        )

    if plan_actuel.migrations_evolutives != reference.migrations_evolutives:
        raise ValueError(
            "Inventaire évolutif modifié depuis la construction du plan"
        )

    if plan_actuel.statut != reference.statut:
        raise ValueError(
            "État du registre modifié depuis la construction du plan"
        )

    if plan_actuel.registre_evolutif != reference.registre_evolutif:
        raise ValueError(
            "Registre évolutif modifié depuis la construction du plan"
        )

    if plan_actuel.inscriptions != reference.inscriptions:
        raise ValueError(
            "Inscriptions du plan baseline incohérentes"
        )

    return plan_actuel
