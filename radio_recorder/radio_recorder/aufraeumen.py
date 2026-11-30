"""Aufraeumen von Hand: ausgewaehlte Aufnahmen und liegengebliebene Reste.

Dieses Modul loescht nie etwas von selbst. Es gibt bewusst keine Regel nach
Alter, Anzahl oder freiem Platz - welche Aufnahme bleibt, entscheidet der
Mensch vor dem Bildschirm. Es liefert nur die Werkzeuge dazu:

* mehrere Aufnahmen in einem Schwung loeschen, statt eine nach der anderen,
* Gruppen mit Anzahl und Summe, damit zu sehen ist, wo der Platz steckt,
* die Reste, die von Hand niemand findet.

Reste sind zweierlei:

* Segmente im Arbeitsordner. Scheitert das Zusammenfuegen, bleiben sie
  absichtlich liegen (siehe ``recorder._finalize``) - abgeholt hat sie
  bisher nie jemand. Das trifft den lokalen Datentraeger, also meist den
  knapperen von beiden.
* Eintraege, deren Datei verschwunden ist. Der Zielordner ist ueber die
  Netzwerkfreigabe offen; wer dort eine Aufnahme loescht, hinterlaesst eine
  Zeile, die auf nichts mehr zeigt. Der Suchlauf in ``library`` traegt nur
  nach, er nimmt nie etwas weg.

Die Cloud bleibt unberuehrt. Dort loescht das Add-on nichts, auch nicht auf
Knopfdruck: ein Loeschbefehl gegen fremden Speicher waere eine eigene
Entscheidung.
"""

import shutil
from pathlib import Path

from . import config, db, library, zeit

GRUPPIERUNGEN = ("aus", "sender", "plan", "monat")

# strftime waere hier englisch, wie beim Wochentag im Scheduler.
MONATSNAMEN = ("Januar", "Februar", "Maerz", "April", "Mai", "Juni", "Juli",
               "August", "September", "Oktober", "November", "Dezember")


# --- Mehrere Aufnahmen loeschen ------------------------------------------

def loesche_aufnahmen(kennungen):
    """Loescht die ausgewaehlten Aufnahmen samt Datei.

    Geprueft wird jede einzeln, und was nicht geht, bleibt liegen: eine
    laufende Aufnahme, eine, die gerade in die Cloud kopiert wird, und eine
    Datei, die sich nicht loeschen laesst. Der Bericht sagt, was geschah -
    stillschweigend uebergehen darf das Add-on nichts, sonst glaubt die
    Benutzerin, 20 Aufnahmen seien weg, und es waren 18.
    """
    bericht = {"geloescht": 0, "bytes": 0, "probleme": []}
    for rid in kennungen:
        eintrag = db.get_recording(rid)
        if eintrag is None:
            bericht["probleme"].append(f"{rid}: gibt es nicht mehr")
            continue

        name = bezeichnung(eintrag)
        if eintrag["state"] == "running":
            bericht["probleme"].append(f"{name}: laeuft noch, bitte zuerst "
                                       f"stoppen")
            continue
        if eintrag.get("cloud_state") == "uploading":
            bericht["probleme"].append(f"{name}: wird gerade in die Cloud "
                                       f"kopiert")
            continue

        pfad = library.aufnahme_pfad(eintrag, still=True)
        groesse = 0
        if pfad is not None:
            try:
                groesse = pfad.stat().st_size
            except OSError:
                groesse = 0
            try:
                pfad.unlink()
            except OSError as err:
                bericht["probleme"].append(f"{name}: Datei nicht geloescht "
                                           f"({err})")
                continue
        elif _liegt_daneben(eintrag):
            # Die Datei ist da, aber ausserhalb des Zielordners. Angefasst
            # wird sie nicht; der Eintrag verschwindet trotzdem, sonst
            # liesse er sich gar nicht loswerden.
            bericht["probleme"].append(
                f"{name}: Datei liegt ausserhalb des Zielordners und bleibt "
                f"liegen, nur der Eintrag ist weg")

        db.delete_recording(rid)
        bericht["geloescht"] += 1
        bericht["bytes"] += groesse
    return bericht


def bezeichnung(eintrag):
    """Kurzer Name einer Aufnahme fuer Meldungen."""
    teile = [eintrag.get("station_name") or "Aufnahme"]
    if eintrag.get("label"):
        teile.append(str(eintrag["label"]))
    zeitpunkt = zeit.lese(eintrag.get("started_at"))
    if zeitpunkt:
        teile.append(zeitpunkt.strftime("%d.%m.%Y %H:%M"))
    return " · ".join(teile)


def _liegt_daneben(eintrag):
    """Ob die Datei existiert, aber nicht im Zielordner liegt."""
    roh = eintrag.get("output_file")
    if not roh:
        return False
    try:
        return Path(roh).is_file()
    except OSError:
        return False


# --- Gruppen -------------------------------------------------------------

def gruppen(eintraege, art, plan_namen=None):
    """Teilt die Liste in Gruppen mit Anzahl und Summe.

    Damit sieht man auf einen Blick, wo der Platz steckt, und kann eine
    ganze Gruppe ankreuzen. Die Reihenfolge innerhalb der Gruppen bleibt die
    der uebergebenen Liste - sortiert wird schon in der Abfrage.
    """
    if art not in ("sender", "plan", "monat"):
        return []

    plan_namen = plan_namen or {}
    geordnet = []
    nach_schluessel = {}
    for item in eintraege:
        schluessel, titel = _gruppe_von(item, art, plan_namen)
        gruppe = nach_schluessel.get(schluessel)
        if gruppe is None:
            gruppe = {"schluessel": schluessel, "titel": titel,
                      "eintraege": [], "bytes": 0}
            nach_schluessel[schluessel] = gruppe
            geordnet.append(gruppe)
        gruppe["eintraege"].append(item)
        if item.get("vorhanden"):
            gruppe["bytes"] += item.get("size_bytes") or 0

    for gruppe in geordnet:
        gruppe["anzahl"] = len(gruppe["eintraege"])
    return geordnet


def _gruppe_von(item, art, plan_namen):
    if art == "sender":
        name = item.get("station_name") or "Ohne Sender"
        return name, name
    if art == "plan":
        job_id = item.get("job_id")
        if not job_id:
            return "", "Ohne Zeitplan (von Hand oder gefunden)"
        return job_id, plan_namen.get(job_id, "Geloeschter Zeitplan")
    schluessel = monatsschluessel(item.get("started_at"))
    return schluessel, monatstext(schluessel)


def monatsschluessel(zeitpunkt_text):
    """Monat eines Zeitpunkts als ``JJJJ-MM``.

    Die Zeitpunkte stehen als Ortszeit mit Versatz in der Datenbank - die
    ersten sieben Zeichen sind daher schon der Monat, in dem die Aufnahme
    begann. Umrechnen wuerde hier nichts verbessern und koennte in der
    Umstellungsnacht nur schaden.
    """
    text = (zeitpunkt_text or "").strip()
    return text[:7] if len(text) >= 7 else ""


def monatstext(schluessel):
    """``2026-11`` als „November 2026"."""
    try:
        jahr, monat = schluessel.split("-")
        return f"{MONATSNAMEN[int(monat) - 1]} {jahr}"
    except (ValueError, IndexError):
        return "Ohne Datum"


# --- Reste ---------------------------------------------------------------

def reste():
    """Was liegengeblieben ist. Findet, loescht aber nichts."""
    ordner = _arbeitsreste()
    eintraege = _eintraege_ohne_datei()
    return {
        "ordner": ordner,
        "ordner_bytes": sum(o["bytes"] for o in ordner),
        "eintraege": eintraege,
        "arbeitsordner": str(config.WORK_DIR),
        "leer": not ordner and not eintraege,
    }


def _arbeitsreste():
    """Ordner und Dateien im Arbeitsordner, die zu keiner Aufnahme mehr gehoeren."""
    wurzel = config.WORK_DIR
    try:
        inhalt = sorted(wurzel.iterdir())
    except OSError:
        return []

    tabu = _belegte_arbeitsordner()
    gefunden = []
    for pfad in inhalt:
        if _vergleichbar(pfad) in tabu:
            continue
        eintrag = db.get_recording(pfad.name) if pfad.is_dir() else None
        gefunden.append({
            "name": pfad.name,
            "pfad": str(pfad),
            "bytes": _groesse(pfad),
            "grund": _grund(pfad, eintrag),
        })
    return gefunden


def _grund(pfad, eintrag):
    if not pfad.is_dir():
        return "Einzelne Datei im Arbeitsordner"
    if eintrag is None:
        return "Keine Aufnahme dazu in der Datenbank"
    if eintrag["state"] == "failed":
        return "Aufnahme fehlgeschlagen, Segmente blieben liegen"
    return f"Aufnahme ist {eintrag['state']}, Segmente nicht mehr gebraucht"


def _belegte_arbeitsordner():
    """Arbeitsordner laufender Aufnahmen - die bleiben unangetastet.

    Sowohl der Pfad aus der Datenbank als auch der ueblicherweise benutzte:
    die Option ``work_dir`` kann sich zwischen zwei Starts geaendert haben.
    """
    tabu = set()
    for eintrag in db.list_recordings(states=["running"], limit=100):
        roh = eintrag.get("work_dir")
        if roh:
            tabu.add(_vergleichbar(roh))
        tabu.add(_vergleichbar(config.WORK_DIR / eintrag["id"]))
    return tabu


def _eintraege_ohne_datei():
    """Aufnahmen, deren Datei nicht mehr da ist.

    Laufende bleiben aussen vor: deren Datei entsteht erst beim
    Zusammenfuegen am Ende.
    """
    ohne = []
    for eintrag in db.list_recordings(
            states=["completed", "cancelled", "failed"], limit=5000):
        if not eintrag.get("output_file"):
            continue
        if library.aufnahme_pfad(eintrag, still=True) is not None:
            continue
        if _liegt_daneben(eintrag):
            # Datei vorhanden, nur ausserhalb des Zielordners - kein Rest.
            continue
        ohne.append({
            "id": eintrag["id"],
            "bezeichnung": bezeichnung(eintrag),
            "datei": eintrag["output_file"],
        })
    return ohne


def reste_entfernen(art):
    """Loescht die Reste einer Art: ``ordner`` oder ``eintraege``.

    Gesucht wird hier noch einmal selbst. Aus dem Formular kommt nur, *was*
    weg soll, nie *welcher Pfad* - sonst liesse sich dem Add-on ein
    beliebiger Ordner zum Loeschen unterschieben.
    """
    bericht = {"anzahl": 0, "bytes": 0, "probleme": []}
    befund = reste()

    if art == "ordner":
        for rest in befund["ordner"]:
            pfad = Path(rest["pfad"])
            try:
                if pfad.is_dir():
                    shutil.rmtree(pfad)
                else:
                    pfad.unlink()
            except OSError as err:
                bericht["probleme"].append(f"{rest['name']}: {err}")
                continue
            bericht["anzahl"] += 1
            bericht["bytes"] += rest["bytes"]
    elif art == "eintraege":
        for rest in befund["eintraege"]:
            if db.delete_recording(rest["id"]):
                bericht["anzahl"] += 1
    else:
        bericht["probleme"].append(f"Unbekannte Art: {art!r}")
    return bericht


# --- Kleinigkeiten -------------------------------------------------------

def _groesse(pfad):
    if pfad.is_file():
        try:
            return pfad.stat().st_size
        except OSError:
            return 0
    gesamt = 0
    try:
        for kind in pfad.rglob("*"):
            if kind.is_file():
                try:
                    gesamt += kind.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return gesamt


def _vergleichbar(pfad):
    try:
        return str(Path(pfad).resolve()).lower()
    except OSError:
        return str(pfad).lower()
