"""SQLite-Datenhaltung fuer Zeitplaene und Aufnahmen.

Loest die frueheren ``jobs.json``-Dateien ab. Bestehende Zeitplaene werden
beim ersten Start automatisch uebernommen.
"""

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager

from . import config, zeit

SCHEMA_VERSION = 8

_init_lock = threading.Lock()
_initialised = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stations (
    key          TEXT PRIMARY KEY,   -- Kurzname, z.B. "sunshine_live"
    name         TEXT    NOT NULL,
    url          TEXT    NOT NULL,
    ext          TEXT    NOT NULL DEFAULT 'mp3',
    codec        TEXT,               -- von ffprobe ermittelt
    bitrate_kbps INTEGER NOT NULL DEFAULT 192,
    country      TEXT,
    homepage     TEXT,
    source       TEXT    NOT NULL DEFAULT 'manual',
    created_at   TEXT    NOT NULL,
    checked_at   TEXT,
    -- Ergebnis der Titelerkennung: ok | keine | fehler, NULL = nie geprueft
    metadata_state      TEXT,
    metadata_checked_at TEXT,
    metadata_sample     TEXT,
    -- Eine Zeile je Muster: Sendungsnamen, die der Sender als Titel meldet
    title_filters       TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id               TEXT PRIMARY KEY,
    name             TEXT    NOT NULL,
    station          TEXT    NOT NULL,
    start_time       TEXT    NOT NULL,   -- HH:MM, wie eingegeben
    duration_minutes INTEGER NOT NULL,   -- ohne Vor-/Nachlauf
    end_time         TEXT,               -- gesetzt, wenn per Endzeit erfasst
    lead_in_minutes  INTEGER NOT NULL DEFAULT 0,
    lead_out_minutes INTEGER NOT NULL DEFAULT 0,
    weekdays         TEXT    NOT NULL,   -- z.B. "mon,tue,fri"
    enabled          INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT    NOT NULL,
    -- Nach jeder Aufnahme dieses Plans eine Kopie in die Cloud
    cloud_auto       INTEGER NOT NULL DEFAULT 0,
    -- JJJJ-MM-TT bei einer einmaligen Aufnahme, NULL = woechentlich.
    -- weekdays ist dann leer.
    datum            TEXT
);

CREATE TABLE IF NOT EXISTS recordings (
    id            TEXT PRIMARY KEY,
    job_id        TEXT,                  -- NULL bei manueller Aufnahme
    label         TEXT    NOT NULL DEFAULT '',
    station_key   TEXT    NOT NULL,
    station_name  TEXT    NOT NULL,
    stream_url    TEXT    NOT NULL,
    ext           TEXT    NOT NULL DEFAULT 'mp3',
    state         TEXT    NOT NULL,      -- running|completed|failed|cancelled
    started_at    TEXT    NOT NULL,
    planned_end   TEXT    NOT NULL,
    ended_at      TEXT,
    work_dir      TEXT,
    output_file   TEXT,
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    resume_count  INTEGER NOT NULL DEFAULT 0,
    retry_count   INTEGER NOT NULL DEFAULT 0,
    error         TEXT,
    discovered    INTEGER NOT NULL DEFAULT 0,  -- im Zielordner gefunden
    -- Kopie in der Cloud: NULL = keine, queued|uploading|done|failed
    cloud_state   TEXT,
    cloud_target  TEXT,                  -- wohin, fuer die Anzeige
    cloud_error   TEXT,
    cloud_at      TEXT                   -- Zeitpunkt des letzten Versuchs
);

CREATE TABLE IF NOT EXISTS track_marks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id  TEXT    NOT NULL,
    position_s    REAL    NOT NULL,   -- Sekunden ab Anfang der fertigen Datei
    title         TEXT    NOT NULL,   -- Rohtext, so wie gemeldet
    artist        TEXT,               -- daraus getrennt, falls moeglich
    track_title   TEXT,
    noted_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_marks_recording
    ON track_marks(recording_id, position_s);

CREATE INDEX IF NOT EXISTS idx_recordings_state   ON recordings(state);
CREATE INDEX IF NOT EXISTS idx_recordings_started ON recordings(started_at DESC);
"""

# Spalten, die ueber update_recording() geschrieben werden duerfen.
_RECORDING_FIELDS = {
    "state", "ended_at", "output_file", "size_bytes",
    "resume_count", "retry_count", "error", "work_dir", "planned_end",
    "cloud_state", "cloud_target", "cloud_error", "cloud_at",
}

# Spalten der Cloud-Kopie. Stehen einzeln, weil _upgrade sie nachzieht.
_CLOUD_SPALTEN = ("cloud_state", "cloud_target", "cloud_error", "cloud_at")


@contextmanager
def connect():
    """Eine Verbindung pro Vorgang - SQLite regelt den Rest ueber WAL."""
    conn = sqlite3.connect(str(config.DB_FILE), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init():
    """Legt die Datenbank an und uebernimmt alte Zeitplaene. Idempotent."""
    global _initialised
    with _init_lock:
        if _initialised:
            return
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            vorher = _stored_version(conn)
            conn.executescript(SCHEMA)
            _upgrade(conn, vorher)
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
        _seed_stations()
        _import_legacy_jobs()
        _initialised = True


def _stored_version(conn):
    """Schema-Stand einer bestehenden Datenbank, 0 bei einer neuen."""
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError:
        return 0
    try:
        return int(row["value"]) if row else 0
    except (TypeError, ValueError):
        return 0


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _upgrade(conn, vorher):
    """Ergaenzt fehlende Spalten in einer bereits vorhandenen Datenbank.

    ``CREATE TABLE IF NOT EXISTS`` legt neue Tabellen an, aendert aber nichts
    an bestehenden. Darum werden die Spalten hier einzeln nachgezogen.
    """
    if vorher == 0 or vorher >= SCHEMA_VERSION:
        return

    vorhanden = _columns(conn, "jobs")
    nachzuziehen = [
        ("end_time", "TEXT"),
        ("lead_in_minutes", "INTEGER NOT NULL DEFAULT 0"),
        ("lead_out_minutes", "INTEGER NOT NULL DEFAULT 0"),
        ("cloud_auto", "INTEGER NOT NULL DEFAULT 0"),
        ("datum", "TEXT"),
    ]
    for spalte, definition in nachzuziehen:
        if spalte not in vorhanden:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {spalte} {definition}")

    vorhandene_aufnahmen = _columns(conn, "recordings")
    if "discovered" not in vorhandene_aufnahmen:
        conn.execute("ALTER TABLE recordings ADD COLUMN discovered "
                     "INTEGER NOT NULL DEFAULT 0")
    for spalte in _CLOUD_SPALTEN:
        if spalte not in vorhandene_aufnahmen:
            conn.execute(f"ALTER TABLE recordings ADD COLUMN {spalte} TEXT")

    vorhandene_sender = _columns(conn, "stations")
    for spalte in ("metadata_state", "metadata_checked_at", "metadata_sample",
                   "title_filters"):
        if spalte not in vorhandene_sender:
            conn.execute(f"ALTER TABLE stations ADD COLUMN {spalte} TEXT")

    print(f"[db] Datenbank von Stand {vorher} auf {SCHEMA_VERSION} gehoben",
          flush=True)


def _seed_stations():
    """Legt die fest eingebauten Sender an, solange noch keine da sind."""
    with connect() as conn:
        anzahl = conn.execute("SELECT COUNT(*) AS n FROM stations").fetchone()["n"]
    if anzahl:
        return
    for key, eintrag in config.STATIONS.items():
        add_station(
            name=eintrag["name"],
            url=eintrag["url"],
            ext=eintrag.get("ext", "mp3"),
            bitrate_kbps=eintrag.get("bitrate_kbps", config.DEFAULT_BITRATE_KBPS),
            source="builtin",
            key=key,
        )
    print(f"[db] {len(config.STATIONS)} Sender voreingetragen", flush=True)


def _import_legacy_jobs():
    """Uebernimmt ``/data/jobs.json`` der Version 0.2.0 einmalig."""
    path = config.LEGACY_JOBS_FILE
    if not path.exists():
        return
    try:
        legacy = json.loads(path.read_text(encoding="utf-8"))
    except Exception as err:
        print(f"[db] jobs.json konnte nicht gelesen werden: {err}", flush=True)
        return
    if not isinstance(legacy, list):
        legacy = []

    imported = 0
    for entry in legacy:
        if not isinstance(entry, dict):
            continue
        try:
            add_job(
                name=entry.get("name") or "Uebernommen",
                station=entry.get("station") or "sunshine_live",
                start_time=entry["start_time"],
                duration_minutes=int(entry.get("duration_minutes", 0)),
                weekdays=entry.get("weekdays") or [],
                enabled=bool(entry.get("enabled", True)),
                job_id=entry.get("id"),
            )
            imported += 1
        except Exception as err:
            print(f"[db] Zeitplan uebersprungen ({entry!r}): {err}", flush=True)

    try:
        path.replace(path.with_name("jobs.json.uebernommen"))
    except Exception:
        pass
    print(f"[db] {imported} Zeitplan/-plaene aus jobs.json uebernommen", flush=True)


# --- Sender --------------------------------------------------------------

def make_station_key(name, vorhandene=None):
    """Erzeugt aus dem Namen einen eindeutigen Kurznamen."""
    grund = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    grund = grund[:40] or "sender"
    if vorhandene is None:
        vorhandene = {s["key"] for s in list_stations()}
    key, zaehler = grund, 2
    while key in vorhandene:
        key = f"{grund}_{zaehler}"
        zaehler += 1
    return key


def list_stations():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM stations ORDER BY name").fetchall()
    return [dict(r) for r in rows]


def get_station(key):
    with connect() as conn:
        row = conn.execute("SELECT * FROM stations WHERE key = ?", (key,)).fetchone()
    return dict(row) if row else None


def add_station(name, url, ext="mp3", bitrate_kbps=None, codec=None,
                country=None, homepage=None, source="manual", key=None):
    name = (name or "").strip()
    url = (url or "").strip()
    if not name:
        raise ValueError("Der Sender braucht einen Namen.")
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("Die Stream-Adresse muss mit http:// oder https:// beginnen.")

    with connect() as conn:
        doppelt = conn.execute(
            "SELECT name FROM stations WHERE url = ?", (url,)).fetchone()
    if doppelt:
        raise ValueError(f"Diese Stream-Adresse ist bereits als "
                         f"{doppelt['name']!r} eingetragen.")

    key = key or make_station_key(name)
    with connect() as conn:
        conn.execute(
            """INSERT INTO stations
               (key, name, url, ext, codec, bitrate_kbps, country, homepage,
                source, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (key, name, url, ext, codec,
             int(bitrate_kbps or config.DEFAULT_BITRATE_KBPS),
             country, homepage, source,
             zeit.text(zeit.jetzt())),
        )
    return key


_STATION_FIELDS = {"name", "url", "ext", "codec", "bitrate_kbps",
                   "country", "homepage", "checked_at",
                   "metadata_state", "metadata_checked_at", "metadata_sample",
                   "title_filters"}


def update_station(key, **fields):
    unknown = set(fields) - _STATION_FIELDS
    if unknown:
        raise ValueError(f"Unbekannte Felder: {sorted(unknown)}")
    if not fields:
        return
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with connect() as conn:
        conn.execute(f"UPDATE stations SET {assignments} WHERE key = ?",
                     (*fields.values(), key))


def delete_station(key):
    """Entfernt einen Sender, sofern kein Zeitplan ihn noch verwendet."""
    belegt = [job["name"] for job in list_jobs() if job["station"] == key]
    if belegt:
        raise ValueError(
            "Dieser Sender wird noch von folgenden Zeitplaenen verwendet: "
            + ", ".join(belegt))
    with connect() as conn:
        cur = conn.execute("DELETE FROM stations WHERE key = ?", (key,))
        return cur.rowcount > 0


# --- Zeitplaene ----------------------------------------------------------

def list_jobs():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY start_time, name").fetchall()
    return [_job_from_row(r) for r in rows]


def get_job(job_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job_from_row(row) if row else None


def add_job(name, station, start_time, duration_minutes, weekdays,
            enabled=True, job_id=None, end_time=None,
            lead_in_minutes=0, lead_out_minutes=0, cloud_auto=False,
            datum=None):
    job_id = job_id or "job_" + uuid.uuid4().hex[:10]
    with connect() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO jobs
               (id, name, station, start_time, duration_minutes, end_time,
                lead_in_minutes, lead_out_minutes, weekdays, enabled,
                created_at, cloud_auto, datum)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (job_id, name, station, start_time, int(duration_minutes),
             end_time, int(lead_in_minutes), int(lead_out_minutes),
             ",".join(weekdays), 1 if enabled else 0,
             zeit.text(zeit.jetzt()), 1 if cloud_auto else 0, datum),
        )
    return job_id


def delete_job(job_id):
    with connect() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0


def set_job_enabled(job_id, enabled):
    with connect() as conn:
        conn.execute("UPDATE jobs SET enabled = ? WHERE id = ?",
                     (1 if enabled else 0, job_id))


def set_job_cloud_auto(job_id, an):
    with connect() as conn:
        conn.execute("UPDATE jobs SET cloud_auto = ? WHERE id = ?",
                     (1 if an else 0, job_id))


def _job_from_row(row):
    job = dict(row)
    job["weekdays"] = [d for d in (job.get("weekdays") or "").split(",") if d]
    job["enabled"] = bool(job["enabled"])
    job["cloud_auto"] = bool(job.get("cloud_auto"))
    return job


# --- Aufnahmen -----------------------------------------------------------

def create_recording(recording_id, station_key, station_name, stream_url, ext,
                     started_at, planned_end, work_dir, label="", job_id=None,
                     state="running", discovered=False):
    with connect() as conn:
        conn.execute(
            """INSERT INTO recordings
               (id, job_id, label, station_key, station_name, stream_url, ext,
                state, started_at, planned_end, work_dir, discovered)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (recording_id, job_id, label, station_key, station_name, stream_url,
             ext, state, started_at, planned_end, work_dir,
             1 if discovered else 0),
        )


def known_output_files():
    """Alle bereits erfassten Zieldateien - fuer den Abgleich beim Suchlauf."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT output_file FROM recordings WHERE output_file IS NOT NULL"
        ).fetchall()
    return {row["output_file"] for row in rows if row["output_file"]}


def update_recording(recording_id, **fields):
    unknown = set(fields) - _RECORDING_FIELDS
    if unknown:
        raise ValueError(f"Unbekannte Felder: {sorted(unknown)}")
    if not fields:
        return
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE recordings SET {assignments} WHERE id = ?",
            (*fields.values(), recording_id),
        )


def get_recording(recording_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM recordings WHERE id = ?",
                           (recording_id,)).fetchone()
    return dict(row) if row else None


SORTIERUNGEN = {
    "neu": "started_at DESC",
    "alt": "started_at ASC",
    "gross": "size_bytes DESC",
}


def list_recordings(states=None, limit=50, sender=None, plan=None, monat=None,
                    cloud=None, sortierung="neu"):
    """Aufnahmen, auf Wunsch eingeschraenkt.

    Die Filter dienen dem Aufraeumen: ohne sie muesste man sich durch alles
    scrollen, um die zwoelf alten Mitschnitte eines Senders zu finden.
    Gefiltert wird in der Abfrage, nicht hinterher - sonst waere immer nur
    das erste Stueck der Liste durchsuchbar.

    * ``sender``  Sendername, wie er in der Aufnahme steht. Nicht der
      Schluessel: bei gefundenen Dateien ist der leer.
    * ``plan``    Kennung des Zeitplans, ``"keiner"`` fuer alles ohne.
    * ``monat``   ``JJJJ-MM``, nach dem Beginn der Aufnahme.
    * ``cloud``   ``done``, ``failed`` oder ``keine``.
    """
    bedingungen, params = [], []
    if states:
        platzhalter = ",".join("?" for _ in states)
        bedingungen.append(f"state IN ({platzhalter})")
        params.extend(states)
    if sender:
        bedingungen.append("station_name = ?")
        params.append(sender)
    if plan == "keiner":
        bedingungen.append("(job_id IS NULL OR job_id = '')")
    elif plan:
        bedingungen.append("job_id = ?")
        params.append(plan)
    if monat:
        bedingungen.append("started_at LIKE ?")
        params.append(f"{monat}%")
    if cloud == "keine":
        bedingungen.append("(cloud_state IS NULL OR cloud_state = '')")
    elif cloud:
        bedingungen.append("cloud_state = ?")
        params.append(cloud)

    query = "SELECT * FROM recordings"
    if bedingungen:
        query += " WHERE " + " AND ".join(bedingungen)
    query += f" ORDER BY {SORTIERUNGEN.get(sortierung, SORTIERUNGEN['neu'])}"
    query += " LIMIT ?"
    params.append(int(limit))
    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def recording_filterwerte(states=None):
    """Welche Sender, Zeitplaene und Monate in den Aufnahmen vorkommen.

    Nur das steht in den Auswahllisten: ein Filter, der nichts findet, ist
    schlimmer als keiner.
    """
    where, params = "", []
    if states:
        platzhalter = ",".join("?" for _ in states)
        where = f" WHERE state IN ({platzhalter})"
        params = list(states)
    with connect() as conn:
        sender = [r["station_name"] for r in conn.execute(
            f"SELECT DISTINCT station_name FROM recordings{where} "
            f"ORDER BY station_name", params).fetchall() if r["station_name"]]
        plaene = [r["job_id"] for r in conn.execute(
            f"SELECT DISTINCT job_id FROM recordings{where}", params
        ).fetchall()]
        monate = [r["monat"] for r in conn.execute(
            f"SELECT DISTINCT substr(started_at, 1, 7) AS monat "
            f"FROM recordings{where} ORDER BY monat DESC", params
        ).fetchall() if r["monat"]]
    return {
        "sender": sender,
        "plaene": [p for p in plaene if p],
        "ohne_plan": any(not p for p in plaene),
        "monate": monate,
    }


def delete_recording(recording_id):
    with connect() as conn:
        conn.execute("DELETE FROM track_marks WHERE recording_id = ?",
                     (recording_id,))
        cur = conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))
        return cur.rowcount > 0


# --- Titelmarken ---------------------------------------------------------

def add_track_mark(recording_id, position_s, title, artist=None,
                   track_title=None):
    """Haelt einen gemeldeten Titelwechsel samt Position fest."""
    with connect() as conn:
        conn.execute(
            """INSERT INTO track_marks
               (recording_id, position_s, title, artist, track_title, noted_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (recording_id, float(position_s), title, artist, track_title,
             zeit.text(zeit.jetzt())),
        )


def list_track_marks(recording_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM track_marks WHERE recording_id = ? "
            "ORDER BY position_s", (recording_id,)).fetchall()
    return [dict(r) for r in rows]


def last_track_mark(recording_id):
    """Zuletzt vermerkter Titel - um Wiederholungen zu erkennen."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM track_marks WHERE recording_id = ? "
            "ORDER BY position_s DESC, id DESC LIMIT 1",
            (recording_id,)).fetchone()
    return dict(row) if row else None


def track_marks_for(recording_ids):
    """Alle Marken zu mehreren Aufnahmen auf einmal, nach Aufnahme sortiert.

    Eine einzelne Abfrage statt einer je Aufnahme - die Bibliothek zeigt
    bis zu zweihundert Eintraege.
    """
    kennungen = list(recording_ids)
    if not kennungen:
        return {}
    platzhalter = ",".join("?" for _ in kennungen)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM track_marks WHERE recording_id IN ({platzhalter}) "
            f"ORDER BY recording_id, position_s", kennungen).fetchall()
    gruppen = {}
    for row in rows:
        gruppen.setdefault(row["recording_id"], []).append(dict(row))
    return gruppen


def count_track_marks(recording_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM track_marks WHERE recording_id = ?",
            (recording_id,)).fetchone()
    return row["n"]


def cloud_warteschlange():
    """Aufnahmen, die auf ihren Upload warten - die aelteste zuerst."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM recordings WHERE cloud_state = 'queued' "
            "ORDER BY cloud_at, started_at").fetchall()
    return [dict(r) for r in rows]


def cloud_unterbrochene_freigeben():
    """Setzt Uploads, die beim Beenden noch liefen, zurueck in die Warteschlange.

    Ein Upload, der mitten im Senden abgebrochen wurde, hat in der Cloud
    hoechstens eine halbe Datei hinterlassen. rclone ueberschreibt sie beim
    naechsten Versuch.
    """
    with connect() as conn:
        cur = conn.execute("UPDATE recordings SET cloud_state = 'queued' "
                           "WHERE cloud_state = 'uploading'")
        return cur.rowcount


def list_running():
    """Aufnahmen, die laut Datenbank noch laufen - auch nach einem Neustart."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM recordings WHERE state = 'running' ORDER BY started_at"
        ).fetchall()
    return [dict(r) for r in rows]
