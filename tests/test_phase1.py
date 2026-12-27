"""Rauchtest Phase 1: Sender, Codec-Erkennung, Endzeit, Bibliothek.

Braucht weder ffmpeg noch Internet - beides wird ersetzt.
Aufruf aus dem Projektordner:  python tests/test_phase1.py
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "radio_recorder"      # der Add-on-Ordner

WORK = Path(tempfile.mkdtemp(prefix="rr_p1_"))
os.environ["DATA_DIR"] = str(WORK / "data")
os.environ["OUTPUT_DIR"] = str(WORK / "out")
os.environ["TZ"] = "Europe/Berlin"
(WORK / "data").mkdir(parents=True, exist_ok=True)
(WORK / "out").mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(PROJECT))

from radio_recorder import (config, db, directory, probe, scheduler,  # noqa: E402
                            web, zeit)

config.FFMPEG = [sys.executable, str(HERE / "fake_ffmpeg.py")]

bestanden, fehlgeschlagen = [], []


def pruefe(bedingung, beschreibung, detail=""):
    if bedingung:
        bestanden.append(beschreibung)
        print(f"  OK   {beschreibung}")
    else:
        fehlgeschlagen.append(f"{beschreibung} {detail}".strip())
        print(f"  FEHL {beschreibung} {detail}")


# --------------------------------------------------------------------------
print("\n=== 1. Datenbank von Stand 1 auf Stand 2 heben ===")

# Eine Datenbank im alten Zustand nachbauen, so wie sie beim Anwender liegt.
alt = WORK / "data" / "alt.db"
verbindung = sqlite3.connect(str(alt))
verbindung.executescript("""
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, station TEXT NOT NULL,
    start_time TEXT NOT NULL, duration_minutes INTEGER NOT NULL,
    weekdays TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL);
CREATE TABLE recordings (
    id TEXT PRIMARY KEY, job_id TEXT, label TEXT NOT NULL DEFAULT '',
    station_key TEXT NOT NULL, station_name TEXT NOT NULL,
    stream_url TEXT NOT NULL, ext TEXT NOT NULL DEFAULT 'mp3',
    state TEXT NOT NULL, started_at TEXT NOT NULL, planned_end TEXT NOT NULL,
    ended_at TEXT, work_dir TEXT, output_file TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    resume_count INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0, error TEXT);
INSERT INTO meta VALUES ('schema_version', '1');
INSERT INTO jobs VALUES
  ('job_alt', 'Freitag Nacht', 'sunshine_live', '22:00', 300,
   'fri,sat', 1, '2026-09-01T10:00:00');
""")
verbindung.commit()
verbindung.close()

config.DB_FILE = alt
db._initialised = False
db.init()

jobs = db.list_jobs()
pruefe(len(jobs) == 1 and jobs[0]["name"] == "Freitag Nacht",
       "Vorhandener Zeitplan bleibt erhalten", f"-> {jobs}")
pruefe(jobs[0]["lead_in_minutes"] == 0 and jobs[0]["lead_out_minutes"] == 0,
       "Neue Spalten sind vorbelegt")
pruefe(jobs[0]["end_time"] is None, "Endzeit ist zunaechst leer")
pruefe(len(db.list_stations()) == 1,
       "Fest eingebauter Sender wurde angelegt", f"-> {db.list_stations()}")
with db.connect() as conn:
    stand = conn.execute(
        "SELECT value FROM meta WHERE key='schema_version'").fetchone()["value"]
    spalten = {row["name"] for row in conn.execute("PRAGMA table_info(recordings)")}
pruefe(stand == str(db.SCHEMA_VERSION),
       f"Schema-Stand ist jetzt {db.SCHEMA_VERSION}", f"-> {stand}")
pruefe("discovered" in spalten,
       "Spalte fuer gefundene Aufnahmen wurde nachgezogen", f"-> {spalten}")

db._initialised = False
db.init()
pruefe(len(db.list_jobs()) == 1 and len(db.list_stations()) == 1,
       "Zweiter Durchlauf verdoppelt nichts")

# Ab hier mit einer frischen Datenbank weiterarbeiten.
config.DB_FILE = WORK / "data" / "test.db"
db._initialised = False
db.init()


# --------------------------------------------------------------------------
print("\n=== 2. Sender verwalten ===")

key = db.add_station(name="Deutschlandfunk", url="https://example.invalid/dlf")
pruefe(key == "deutschlandfunk", "Kurzname wird aus dem Namen gebildet",
       f"-> {key}")

zweiter = db.add_station(name="Deutschlandfunk", url="https://example.invalid/dlf2")
pruefe(zweiter == "deutschlandfunk_2", "Gleicher Name bekommt eigenen Kurznamen",
       f"-> {zweiter}")

try:
    db.add_station(name="Noch mal", url="https://example.invalid/dlf")
    pruefe(False, "Gleiche Adresse wird abgelehnt")
except ValueError as err:
    pruefe("bereits" in str(err), "Gleiche Adresse wird abgelehnt", f"-> {err}")

for falsch in ("", "  ", "ftp://example.invalid/x", "example.invalid/x"):
    try:
        db.add_station(name="Falsch", url=falsch)
        pruefe(False, f"Adresse {falsch!r} wird abgelehnt")
    except ValueError:
        pruefe(True, f"Adresse {falsch!r} wird abgelehnt")

try:
    db.add_station(name="", url="https://example.invalid/ohne-namen")
    pruefe(False, "Sender ohne Namen wird abgelehnt")
except ValueError:
    pruefe(True, "Sender ohne Namen wird abgelehnt")

db.add_job(name="Nutzt DLF", station=key, start_time="06:00",
           duration_minutes=60, weekdays=["mon"])
try:
    db.delete_station(key)
    pruefe(False, "Benutzter Sender wird nicht geloescht")
except ValueError as err:
    pruefe("Nutzt DLF" in str(err), "Benutzter Sender wird nicht geloescht",
           f"-> {err}")

pruefe(db.delete_station(zweiter), "Unbenutzter Sender laesst sich loeschen")
pruefe(db.get_station(zweiter) is None, "Sender ist danach weg")


# --------------------------------------------------------------------------
print("\n=== 3. Codec und Dateiendung erkennen ===")

pruefe(probe.extension_for("mp3") == "mp3", "mp3 -> .mp3")
pruefe(probe.extension_for("aac") == "aac", "aac -> .aac")
pruefe(probe.extension_for("aac_latm") == "aac", "aac_latm -> .aac")
pruefe(probe.extension_for("opus") == "opus", "opus -> .opus")
pruefe(probe.extension_for("unbekannt") == "mp3", "Unbekanntes faellt auf mp3 zurueck")
pruefe(probe.segment_format_for("aac") == "adts",
       "Segmentformat fuer aac ist adts", f"-> {probe.segment_format_for('aac')}")

for modus, erwartet_ext, erwartet_rate in (("mp3", "mp3", 128),
                                           ("aac", "aac", 96),
                                           ("opus", "opus", 64)):
    os.environ["RR_FAKE_PROBE"] = modus
    befund = probe.probe_stream("https://example.invalid/stream")
    pruefe(befund["ext"] == erwartet_ext and befund["bitrate_kbps"] == erwartet_rate
           and befund["fehler"] is None,
           f"Stream mit {modus} wird richtig erkannt", f"-> {befund}")

os.environ["RR_FAKE_PROBE"] = "mp3"
befund = probe.probe_stream("https://example.invalid/stream")
pruefe(befund["name"] == "Test-Sender FM", "Sendername wird aus dem Stream gelesen",
       f"-> {befund['name']}")

os.environ["RR_FAKE_PROBE"] = "fehler"
befund = probe.probe_stream("https://example.invalid/kaputt")
pruefe(befund["fehler"] and "404" in befund["fehler"],
       "Nicht erreichbarer Stream meldet den Grund", f"-> {befund['fehler']}")
pruefe(befund["ext"] == "mp3" and befund["bitrate_kbps"] == 192,
       "Trotz Fehler gibt es brauchbare Vorgaben")

os.environ["RR_FAKE_PROBE"] = "leer"
befund = probe.probe_stream("https://example.invalid/stumm")
pruefe("keine Tonspur" in (befund["fehler"] or ""),
       "Stream ohne Tonspur wird gemeldet", f"-> {befund['fehler']}")
os.environ["RR_FAKE_PROBE"] = "mp3"


# --------------------------------------------------------------------------
print("\n=== 4. Endzeit, Vorlauf und Nachlauf ===")

pruefe(scheduler.duration_from_end("22:00", "23:30") == 90,
       "Endzeit am selben Tag")
pruefe(scheduler.duration_from_end("22:00", "02:00") == 240,
       "Endzeit nach Mitternacht",
       f"-> {scheduler.duration_from_end('22:00', '02:00')}")
pruefe(scheduler.duration_from_end("06:00", "06:00") == 1440,
       "Gleiche Zeit bedeutet volle 24 Stunden")
pruefe(scheduler.end_time_from_duration("22:00", 300) == "03:00",
       "Endzeit aus Dauer, ueber Mitternacht",
       f"-> {scheduler.end_time_from_duration('22:00', 300)}")

# Das Ergebnis steht in Wochenreihenfolge, beginnend mit Montag.
pruefe(scheduler.shift_weekdays(["mon", "tue"], -1) == ["mon", "sun"],
       "Wochentage lassen sich zurueckschieben",
       f"-> {scheduler.shift_weekdays(['mon','tue'], -1)}")
pruefe(scheduler.shift_weekdays(["fri"], -1) == ["thu"],
       "Freitag minus ein Tag ist Donnerstag")

einfach = {"start_time": "22:00", "duration_minutes": 300,
           "weekdays": ["fri"], "lead_in_minutes": 0, "lead_out_minutes": 0}
pruefe(scheduler.effective_schedule(einfach) == (22, 0, ["fri"], 300),
       "Ohne Vor-/Nachlauf bleibt alles unveraendert",
       f"-> {scheduler.effective_schedule(einfach)}")

mit_lauf = dict(einfach, lead_in_minutes=2, lead_out_minutes=3)
pruefe(scheduler.effective_schedule(mit_lauf) == (21, 58, ["fri"], 305),
       "Vorlauf zieht den Start vor, Nachlauf verlaengert",
       f"-> {scheduler.effective_schedule(mit_lauf)}")

ueber_mitternacht = {"start_time": "00:01", "duration_minutes": 60,
                     "weekdays": ["mon"], "lead_in_minutes": 5,
                     "lead_out_minutes": 0}
ergebnis = scheduler.effective_schedule(ueber_mitternacht)
pruefe(ergebnis == (23, 56, ["sun"], 65),
       "Vorlauf ueber Mitternacht verschiebt auch den Wochentag",
       f"-> {ergebnis}")


# --------------------------------------------------------------------------
print("\n=== 4b. Nacht der Zeitumstellung ===")

# Feste Termine, damit die Pruefung nicht vom Kalender abhaengt:
# 29.03.2026 springt die Uhr um 02:00 auf 03:00 (die Nacht hat 23 Stunden),
# 25.10.2026 um 03:00 zurueck auf 02:00 (25 Stunden). Beides Sonntage.
BERLIN = ZoneInfo("Europe/Berlin")
okt = datetime(2026, 10, 25, 1, 30, tzinfo=BERLIN)   # 01:30 MESZ
mrz = datetime(2026, 3, 29, 1, 30, tzinfo=BERLIN)    # 01:30 MEZ
sommer = datetime(2026, 7, 5, 1, 30, tzinfo=BERLIN)  # gewoehnliche Nacht

# Zwei Stunden spaeter heisst zwei wirkliche Stunden, nicht zwei auf dem
# Zifferblatt: Ende Oktober zeigt die Uhr dann 02:30, Ende Maerz 04:30.
pruefe(zeit.plus_minuten(okt, 120).strftime("%H:%M %z") == "02:30 +0100",
       "Zwei Stunden nach 01:30 MESZ ist 02:30 MEZ",
       f"-> {zeit.plus_minuten(okt, 120).strftime('%H:%M %z')}")
pruefe(zeit.plus_minuten(mrz, 120).strftime("%H:%M %z") == "04:30 +0200",
       "Zwei Stunden nach 01:30 MEZ ist 04:30 MESZ",
       f"-> {zeit.plus_minuten(mrz, 120).strftime('%H:%M %z')}")

# Die doppelte Stunde: 02:30 gibt es Ende Oktober zweimal, eine Stunde
# auseinander. Ohne den Umweg ueber UTC hielte Python beides fuer denselben
# Zeitpunkt, weil dieselbe Zone dasselbe tzinfo-Objekt liefert.
zweimal = [zeit.ortszeit(datetime(2026, 10, 25, 2, 30, fold=f)) for f in (0, 1)]
pruefe(zeit.minuten_zwischen(*zweimal) == 60,
       "02:30 MESZ und 02:30 MEZ liegen eine Stunde auseinander",
       f"-> {zeit.minuten_zwischen(*zweimal)}")

# In der fehlenden Stunde Ende Maerz gibt es 02:30 nicht. Die Uhr zeigt dann
# 03:30 - so, wie APScheduler auch eine Startzeit in dieser Luecke behandelt.
luecke = zeit.wandzeitpunkt(datetime(2026, 3, 29, 1, 0, tzinfo=BERLIN), 2, 30)
pruefe(luecke.strftime("%H:%M") == "03:30",
       "Endzeit in der fehlenden Stunde wandert nach hinten",
       f"-> {luecke.isoformat()}")
doppelt = zeit.wandzeitpunkt(datetime(2026, 10, 25, 1, 0, tzinfo=BERLIN), 2, 30)
pruefe(doppelt.strftime("%H:%M %z") == "02:30 +0200",
       "Endzeit in der doppelten Stunde meint das erste Mal",
       f"-> {doppelt.isoformat()}")

# Der eigentliche Punkt: ein Zeitplan 01:30 bis 03:30 dauert je nach Nacht
# 60, 120 oder 180 Minuten. Fruehere Fassungen nahmen immer 120 - damit
# fehlte Ende Oktober die letzte Stunde.
nachtplan = {"start_time": "01:30", "end_time": "03:30",
             "duration_minutes": 120, "weekdays": ["sun"],
             "lead_in_minutes": 0, "lead_out_minutes": 0}
for moment, erwartet, nacht in ((okt, 180, "Oktober"), (mrz, 60, "Maerz"),
                                (sommer, 120, "gewoehnlich")):
    ergebnis = scheduler.laufzeit_minuten(nachtplan, moment)
    pruefe(ergebnis == erwartet,
           f"01:30 bis 03:30 dauert im {nacht} {erwartet} Minuten",
           f"-> {ergebnis}")

mit_lauf = dict(nachtplan, lead_in_minutes=2, lead_out_minutes=3)
ergebnis = scheduler.laufzeit_minuten(mit_lauf, zeit.plus_minuten(okt, -2))
pruefe(ergebnis == 185, "Vor- und Nachlauf kommen auf die echte Dauer",
       f"-> {ergebnis}")

# Start- und Endzeit gleich bedeutet volle 24 Stunden - in der
# Umstellungsnacht also 23 oder 25.
ganztags = {"start_time": "20:00", "end_time": "20:00",
            "duration_minutes": 1440, "weekdays": ["sat"],
            "lead_in_minutes": 0, "lead_out_minutes": 0}
for tag, erwartet in ((datetime(2026, 10, 24, 20, 0, tzinfo=BERLIN), 1500),
                      (datetime(2026, 3, 28, 20, 0, tzinfo=BERLIN), 1380)):
    ergebnis = scheduler.laufzeit_minuten(ganztags, tag)
    pruefe(ergebnis == erwartet,
           f"Ganztagsplan ab {tag:%d.%m.} dauert {erwartet} Minuten",
           f"-> {ergebnis}")

# Wer eine Dauer eingetragen hat, meint auch die Dauer: zwei Stunden
# Aufnahme bleiben zwei Stunden, egal was die Uhr tut.
nur_dauer = dict(nachtplan, end_time=None)
pruefe(scheduler.laufzeit_minuten(nur_dauer, okt) == 120,
       "Ueber die Dauer erfasster Plan bleibt unberuehrt",
       f"-> {scheduler.laufzeit_minuten(nur_dauer, okt)}")


# --------------------------------------------------------------------------
print("\n=== 5. Sendersuche im Verzeichnis ===")

ANTWORT = [
    {"name": "Sunshine Live", "url": "http://alt.example/x",
     "url_resolved": "https://example.invalid/sunshine", "codec": "MP3",
     "bitrate": 192, "country": "Germany", "homepage": "https://example.invalid"},
    {"name": "Ohne Adresse", "url": "", "url_resolved": ""},
    {"name": "", "url_resolved": "https://example.invalid/namenlos"},
    {"name": "Falsches Schema", "url_resolved": "ftp://example.invalid/x"},
    "kein Woerterbuch",
]

original = directory._hole
directory._hole = lambda adresse: ANTWORT
try:
    treffer = directory.search("sunshine")
    pruefe(len(treffer) == 1, "Unbrauchbare Eintraege werden aussortiert",
           f"-> {len(treffer)}")
    pruefe(treffer[0]["url"] == "https://example.invalid/sunshine",
           "Die aufgeloeste Adresse wird bevorzugt", f"-> {treffer[0]['url']}")
    pruefe(treffer[0]["codec"] == "mp3", "Codec wird kleingeschrieben")
    pruefe(treffer[0]["bitrate_kbps"] == 192, "Bitrate wird uebernommen")

    for zu_kurz in ("", "a", "  "):
        try:
            directory.search(zu_kurz)
            pruefe(False, f"Suche nach {zu_kurz!r} wird abgelehnt")
        except directory.DirectoryError:
            pruefe(True, f"Suche nach {zu_kurz!r} wird abgelehnt")

    def platzt(adresse):
        raise TimeoutError("Zeitueberschreitung")

    directory._hole = platzt
    try:
        directory.search("sunshine")
        pruefe(False, "Netzfehler wird als DirectoryError gemeldet")
    except directory.DirectoryError as err:
        pruefe("erreichbar" in str(err),
               "Netzfehler wird als DirectoryError gemeldet", f"-> {err}")
finally:
    directory._hole = original


# --------------------------------------------------------------------------
print("\n=== 6. Weboberflaeche: Sender, Zeitplan, Bibliothek ===")

app = web.create_app()
app.config["TESTING"] = True
client = app.test_client()

for pfad, kennzeichen in (("/", "Neue Aufnahme"),
                          ("/stations", "Sender suchen"),
                          ("/recordings", "Aufnahmen")):
    antwort = client.get(pfad)
    inhalt = antwort.get_data(as_text=True)
    pruefe(antwort.status_code == 200 and kennzeichen in inhalt,
           f"Seite {pfad} laedt", f"-> {antwort.status_code}")

vorher = len(db.list_stations())
client.post("/stations/add", data={"url": "https://example.invalid/neu"})
stations = db.list_stations()
pruefe(len(stations) == vorher + 1, "Sender ueber das Web angelegt")
neuer = [s for s in stations if s["url"] == "https://example.invalid/neu"][0]
pruefe(neuer["name"] == "Test-Sender FM",
       "Fehlender Name wird aus dem Stream ergaenzt", f"-> {neuer['name']}")
pruefe(neuer["codec"] == "mp3" and neuer["bitrate_kbps"] == 128,
       "Codec und Bitrate wurden ermittelt", f"-> {neuer}")

client.post("/stations/add", data={"name": "Krumm", "url": "nicht-mal-eine-url"})
pruefe(len(db.list_stations()) == vorher + 1, "Unsinnige Adresse wird abgelehnt")

os.environ["RR_FAKE_PROBE"] = "aac"
client.post(f"/stations/recheck/{neuer['key']}")
geprueft = db.get_station(neuer["key"])
pruefe(geprueft["ext"] == "aac" and geprueft["codec"] == "aac",
       "Erneute Pruefung aktualisiert das Format", f"-> {geprueft['ext']}")
pruefe(geprueft["checked_at"], "Zeitpunkt der Pruefung wird vermerkt")
os.environ["RR_FAKE_PROBE"] = "mp3"

zeitplaene_vorher = len(db.list_jobs())
client.post("/schedule/add", data={
    "name": "Per Endzeit", "station": neuer["key"], "start_time": "22:00",
    "modus": "endzeit", "end_time": "02:00", "weekday": ["fri"],
    "lead_in": "2", "lead_out": "3"})
plan = [j for j in db.list_jobs() if j["name"] == "Per Endzeit"]
pruefe(len(plan) == 1, "Zeitplan mit Endzeit angelegt")
pruefe(plan and plan[0]["duration_minutes"] == 240,
       "Dauer wurde aus der Endzeit errechnet",
       f"-> {plan[0]['duration_minutes'] if plan else None}")
pruefe(plan and plan[0]["lead_in_minutes"] == 2 and plan[0]["lead_out_minutes"] == 3,
       "Vor- und Nachlauf wurden gespeichert")

client.post("/schedule/add", data={
    "name": "Ohne Endzeit", "station": neuer["key"], "start_time": "22:00",
    "modus": "endzeit", "weekday": ["fri"]})
pruefe(len(db.list_jobs()) == zeitplaene_vorher + 1,
       "Endzeit-Modus ohne Endzeit wird abgelehnt")

client.post("/schedule/add", data={
    "name": "Zu viel", "station": neuer["key"], "start_time": "22:00",
    "hours": "25", "minutes": "0", "weekday": ["fri"]})
pruefe(len(db.list_jobs()) == zeitplaene_vorher + 1,
       "25 Stunden werden abgelehnt statt gekuerzt")

client.post("/schedule/add", data={
    "name": "Unsinniger Vorlauf", "station": neuer["key"], "start_time": "22:00",
    "hours": "1", "minutes": "0", "weekday": ["fri"], "lead_in": "999"})
pruefe(len(db.list_jobs()) == zeitplaene_vorher + 1,
       "Unsinniger Vorlauf wird abgelehnt")

print("\n--- Ein Formular fuer sofort und Zeitplan ---")
seite = client.get("/").get_data(as_text=True)
pruefe(seite.count('name="station"') == 1 and 'name="wiederholen"' in seite,
       "Es gibt nur noch ein Formular, mit Haken zum Wiederholen")

gestartet = []
echter_start = web.recorder.start
web.recorder.start = lambda **angaben: gestartet.append(angaben)
try:
    formular = {"name": "Mit Haken", "station": neuer["key"],
                "start_time": "20:00", "hours": "2", "minutes": "0",
                "weekday": ["sat"]}
    client.post("/start", data=dict(formular, wiederholen="1"))
    plan = [j for j in db.list_jobs() if j["name"] == "Mit Haken"]
    pruefe(len(plan) == 1 and plan[0]["weekdays"] == ["sat"]
           and plan[0]["duration_minutes"] == 120,
           "Mit Haken entsteht ein Zeitplan", f"-> {plan}")
    pruefe(not gestartet, "Mit Haken startet nichts sofort", f"-> {gestartet}")

    client.post("/start", data={"name": "Ohne Tag", "station": neuer["key"],
                                "start_time": "20:00", "hours": "2",
                                "wiederholen": "1"})
    pruefe(not gestartet and len(db.list_jobs()) == zeitplaene_vorher + 2,
           "Haken ohne Wochentag wird abgelehnt, nicht sofort gestartet")

    client.post("/start", data={"name": "Ohne Haken", "station": neuer["key"],
                                "hours": "1", "minutes": "30"})
    pruefe(len(gestartet) == 1 and gestartet[0]["label"] == "Ohne Haken"
           and gestartet[0]["duration_minutes"] == 90,
           "Ohne Haken startet die Aufnahme sofort", f"-> {gestartet}")
    pruefe(len(db.list_jobs()) == zeitplaene_vorher + 2,
           "Ohne Haken entsteht kein Zeitplan")

    # Einmalig: Startzeit ohne Haken
    gestartet.clear()
    spaeter = zeit.plus_minuten(zeit.jetzt(), 3 * 24 * 60)
    einmal = {"name": "Einmal", "station": neuer["key"], "start_time": "20:00",
              "datum": spaeter.date().isoformat(), "hours": "2", "minutes": "0",
              "lead_in": "5", "lead_out": "10"}
    scheduler.start()
    client.post("/start", data=einmal)
    plan = [j for j in db.list_jobs() if j["name"] == "Einmal"]
    pruefe(len(plan) == 1 and plan[0]["datum"] == einmal["datum"]
           and plan[0]["weekdays"] == [] and not gestartet,
           "Startzeit ohne Haken wird einmalig vorgemerkt", f"-> {plan}")
    lauf = scheduler.next_runs().get(plan[0]["id"])
    pruefe(lauf and lauf.strftime("%Y-%m-%d %H:%M") == einmal["datum"] + " 19:55",
           "Einmalige Aufnahme steht mit Vorlauf im Scheduler", f"-> {lauf}")
    pruefe("einmalig" in client.get("/").get_data(as_text=True),
           "Einmalige Aufnahme ist in der Liste gekennzeichnet")

    anzahl = len(db.list_jobs())
    client.post("/start", data=dict(einmal, datum="2020-01-01"))
    client.post("/start", data=dict(einmal, datum="quatsch"))
    client.post("/start", data=dict(einmal, start_time=""))
    client.post("/start", data=dict(einmal, start_time="", datum=""))
    pruefe(len(db.list_jobs()) == anzahl and not gestartet,
           "Vergangenes Datum, Unsinn und Datum oder Vorlauf ohne Startzeit "
           "werden abgelehnt", f"-> {gestartet}")

    # Ohne Datum: das naechste Mal, dass die Uhr diese Zeit zeigt
    vorhin = zeit.plus_minuten(zeit.jetzt(), -5)
    client.post("/start", data={"name": "Naechstes Mal", "hours": "1",
                                "station": neuer["key"],
                                "start_time": vorhin.strftime("%H:%M")})
    plan = [j for j in db.list_jobs() if j["name"] == "Naechstes Mal"]
    erwartet = (vorhin.date() + timedelta(days=1)).isoformat()
    pruefe(plan and plan[0]["datum"] == erwartet,
           "Ohne Datum gilt die naechste passende Uhrzeit", f"-> {plan}")

    # Verpasster Beginn: der Rest wird aufgenommen, danach ist Schluss
    def einmal_plan(name, beginn, **angaben):
        beginn = zeit.ortszeit(beginn)
        return db.add_job(name=name, station=neuer["key"], weekdays=[],
                          start_time=beginn.strftime("%H:%M"),
                          datum=beginn.date().isoformat(), **angaben)

    halb = einmal_plan("Halb", zeit.plus_minuten(zeit.jetzt(), -30),
                       duration_minutes=60)
    scheduler.schedule(db.get_job(halb))
    for _ in range(100):
        if gestartet:
            break
        time.sleep(0.05)
    pruefe(len(gestartet) == 1 and 28 <= gestartet[0]["duration_minutes"] <= 31,
           "Nach verpasstem Beginn wird der Rest aufgenommen", f"-> {gestartet}")
    pruefe(db.get_job(halb)["enabled"] is False,
           "Danach ist die einmalige Aufnahme abgehakt")

    alt_plan = einmal_plan("Alt", zeit.plus_minuten(zeit.jetzt(), -180),
                           duration_minutes=60)
    db.set_job_enabled(alt_plan, False)
    client.post(f"/schedule/toggle/{alt_plan}")
    pruefe(db.get_job(alt_plan)["enabled"] is False
           and alt_plan not in scheduler.next_runs(),
           "Eine vergangene einmalige Aufnahme laesst sich nicht einschalten")

    herbst = {"start_time": "01:30", "end_time": "03:30", "datum": "2026-10-25",
              "duration_minutes": 120}
    pruefe(zeit.minuten_zwischen(*scheduler.einmal_zeitraum(herbst)) == 180,
           "Einmalige Aufnahme in der Umstellungsnacht dauert drei Stunden")

    # Sofort, aber bis zu einer Uhrzeit
    gestartet.clear()
    bis = zeit.plus_minuten(zeit.jetzt(), 90)
    client.post("/start", data={"station": neuer["key"], "modus": "endzeit",
                                "end_time": bis.strftime("%H:%M"),
                                "lead_out": "10"})
    pruefe(len(gestartet) == 1 and 98 <= gestartet[0]["duration_minutes"] <= 101,
           "Sofort starten geht auch bis zu einer Endzeit", f"-> {gestartet}")
finally:
    scheduler.shutdown()
    web.recorder.start = echter_start


print("\n--- Bibliothek: Dateien ausliefern und loeschen ---")
datei = config.OUTPUT_DIR / "Testaufnahme.mp3"
datei.write_bytes(b"\xff\xfb" + b"\x00" * 5000)
jetzt = datetime.now()
db.create_recording(
    recording_id="bib1", station_key=neuer["key"], station_name="Test-Sender FM",
    stream_url="https://example.invalid/neu", ext="mp3", label="Bibliothek",
    started_at=(jetzt - timedelta(hours=1)).isoformat(timespec="seconds"),
    planned_end=jetzt.isoformat(timespec="seconds"), work_dir="")
db.update_recording("bib1", state="completed",
                    ended_at=jetzt.isoformat(timespec="seconds"),
                    output_file=str(datei), size_bytes=datei.stat().st_size)

seite = client.get("/recordings").get_data(as_text=True)
pruefe("Testaufnahme.mp3" in seite, "Aufnahme erscheint in der Bibliothek")

antwort = client.get("/recordings/download/bib1")
pruefe(antwort.status_code == 200 and len(antwort.data) == 5002,
       "Herunterladen liefert die Datei", f"-> {antwort.status_code}")
pruefe("attachment" in antwort.headers.get("Content-Disposition", ""),
       "Herunterladen wird als Anhang ausgeliefert")

antwort = client.get("/recordings/play/bib1")
pruefe(antwort.status_code == 200
       and antwort.headers.get("Content-Type", "").startswith("audio/mpeg"),
       "Abspielen liefert Ton", f"-> {antwort.headers.get('Content-Type')}")

antwort = client.get("/recordings/play/bib1", headers={"Range": "bytes=0-99"})
pruefe(antwort.status_code == 206, "Springen im Stueck wird unterstuetzt",
       f"-> {antwort.status_code}")

# Eine Aufnahme, deren Datei ausserhalb des Zielordners liegt, darf nicht
# ausgeliefert werden - egal was in der Datenbank steht.
fremd = WORK / "geheim.mp3"
fremd.write_bytes(b"geheim")
db.create_recording(
    recording_id="fremd", station_key=neuer["key"], station_name="X",
    stream_url="https://example.invalid/x", ext="mp3",
    started_at=jetzt.isoformat(timespec="seconds"),
    planned_end=jetzt.isoformat(timespec="seconds"), work_dir="")
db.update_recording("fremd", state="completed", output_file=str(fremd))
antwort = client.get("/recordings/download/fremd")
pruefe(antwort.status_code == 404,
       "Datei ausserhalb des Zielordners wird nicht ausgeliefert",
       f"-> {antwort.status_code}")
pruefe(fremd.exists(), "Fremde Datei bleibt unangetastet")

db.create_recording(
    recording_id="laeuft", station_key=neuer["key"], station_name="X",
    stream_url="https://example.invalid/x", ext="mp3",
    started_at=jetzt.isoformat(timespec="seconds"),
    planned_end=(jetzt + timedelta(hours=1)).isoformat(timespec="seconds"),
    work_dir="")
client.post("/recordings/delete/laeuft")
pruefe(db.get_recording("laeuft") is not None,
       "Laufende Aufnahme wird nicht geloescht")

client.post("/recordings/delete/bib1")
pruefe(db.get_recording("bib1") is None and not datei.exists(),
       "Loeschen entfernt Eintrag und Datei")

antwort = client.get("/recordings/download/gibtesnicht")
pruefe(antwort.status_code == 404, "Unbekannte Aufnahme liefert 404",
       f"-> {antwort.status_code}")

gesundheit = client.get("/health").get_json()
pruefe(gesundheit["stations"] == len(db.list_stations()),
       "health meldet die Zahl der Sender", f"-> {gesundheit}")


# --------------------------------------------------------------------------
print("\n=== 7. Vorhandene Aufnahmen im Zielordner aufspueren ===")

from radio_recorder import library                              # noqa: E402

ALT = time.time() - 7200          # zwei Stunden alt, also nicht "frisch"


def datei_anlegen(name, inhalt=b"\xff\xfb" + b"\x00" * 3000, alter=ALT):
    pfad = config.OUTPUT_DIR / name
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_bytes(inhalt)
    os.utime(pfad, (alter, alter))
    return pfad


# Aufraeumen, damit der Suchlauf auf einem bekannten Stand aufsetzt.
for uebrig in config.OUTPUT_DIR.rglob("*"):
    if uebrig.is_file():
        uebrig.unlink()
for eintrag in db.list_recordings(limit=500):
    db.delete_recording(eintrag["id"])

db.add_station(name="SUNSHINE LIVE", url="https://example.invalid/ssl",
               key="ssl_test")
db.add_station(name="SUNSHINE LIVE Classics",
               url="https://example.invalid/sslc", key="sslc_test")

eigene = datei_anlegen("SUNSHINE_LIVE_Clubnacht_2026-09-19_22-00-00.mp3")
classics = datei_anlegen("SUNSHINE_LIVE_Classics_2026-09-18_20-30-00.mp3")
fremd = datei_anlegen("Irgendwas anderes.mp3")
leer = datei_anlegen("Leer.mp3", inhalt=b"")
frisch = datei_anlegen("Gerade_erst_2026-09-20_10-00-00.mp3", alter=time.time())
kein_ton = datei_anlegen("Notiz.txt", inhalt=b"kein Ton")

gefunden, uebersprungen = library.scan()
pruefe(gefunden == 3, "Drei Aufnahmen neu erfasst", f"-> {gefunden}")
pruefe(uebersprungen == 2, "Leere und frische Datei uebersprungen",
       f"-> {uebersprungen}")

eintraege = {Path(e["output_file"]).name: e
             for e in db.list_recordings(limit=50) if e["output_file"]}
pruefe(kein_ton.name not in eintraege, "Nicht-Audiodatei wird ignoriert")
pruefe(frisch.name not in eintraege, "Gerade geschriebene Datei bleibt aussen vor")

a = eintraege.get(eigene.name)
pruefe(a and a["station_name"] == "SUNSHINE LIVE" and a["label"] == "Clubnacht",
       "Sender und Bezeichnung aus dem Dateinamen gelesen",
       f"-> {a['station_name']!r} / {a['label']!r}" if a else "-> fehlt")
pruefe(a and a["started_at"].startswith("2026-09-19T22:00"),
       "Beginn aus dem Zeitstempel gelesen",
       f"-> {a['started_at'] if a else None}")
pruefe(a and a["discovered"] == 1, "Eintrag ist als gefunden gekennzeichnet")
pruefe(a and a["state"] == "completed", "Gefundene Aufnahme gilt als fertig")
pruefe(a and a["size_bytes"] == eigene.stat().st_size, "Groesse stimmt")

# 5400 Sekunden aus dem ffprobe-Platzhalter = 90 Minuten.
dauer = None
if a and a["ended_at"]:
    dauer = (datetime.fromisoformat(a["ended_at"])
             - datetime.fromisoformat(a["started_at"])).total_seconds()
pruefe(dauer == 5400, "Spieldauer kommt aus ffprobe", f"-> {dauer}")

c = eintraege.get(classics.name)
pruefe(c and c["station_name"] == "SUNSHINE LIVE Classics" and c["label"] == "",
       "Laengster Sendername gewinnt, nicht der kuerzere Anfang",
       f"-> {c['station_name']!r} / {c['label']!r}" if c else "-> fehlt")

f = eintraege.get(fremd.name)
pruefe(f and f["station_name"] == "Irgendwas anderes",
       "Fremde Benennung wird als Name uebernommen",
       f"-> {f['station_name']!r}" if f else "-> fehlt")
pruefe(f and f["started_at"][:4] == "2026",
       "Fremde Datei bekommt den Zeitpunkt der Datei")

nochmal = library.scan()
pruefe(nochmal[0] == 0, "Zweiter Suchlauf erfasst nichts doppelt",
       f"-> {nochmal}")

client.post("/recordings/scan")
pruefe(len(db.list_recordings(limit=50)) == 3,
       "Suchlauf ueber das Web verdoppelt nichts")

datei_anlegen("SUNSHINE_LIVE_Spaeter_2026-09-21_08-00-00.mp3")
client.post("/recordings/scan")
pruefe(len(db.list_recordings(limit=50)) == 4,
       "Neu hinzugekommene Datei wird nachtraeglich erfasst")

seite = client.get("/recordings").get_data(as_text=True)
pruefe("gefunden" in seite, "Gefundene Aufnahmen sind gekennzeichnet")
pruefe("Zielordner durchsuchen" in seite, "Knopf fuer den Suchlauf ist da")

leeres = library.scan(verzeichnis=WORK / "gibtesnicht")
pruefe(leeres == (0, 0), "Fehlender Zielordner fuehrt nicht zum Absturz",
       f"-> {leeres}")


print("\n" + "=" * 62)
print(f"Bestanden: {len(bestanden)}   Fehlgeschlagen: {len(fehlgeschlagen)}")
for eintrag in fehlgeschlagen:
    print(f"  - {eintrag}")
print("=" * 62)
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(1 if fehlgeschlagen else 0)
