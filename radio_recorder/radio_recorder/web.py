"""Weboberflaeche des Add-ons (laeuft hinter dem Home-Assistant-Ingress)."""

import os
from datetime import date, datetime
from urllib.parse import urlencode

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, send_file)

from . import (__version__, aufraeumen, cloud, config, db, directory, library,
               metadata, probe, scheduler, titelfilter, zeit)
from . import recorder as recorder_mod
from .recorder import recorder

# So viele Aufnahmen zeigt die Bibliothek auf einmal. Zu jeder werden die
# Titelmarken beurteilt, das kostet Zeit - an aeltere kommt man ueber die
# Filter und die Sortierung.
BIBLIOTHEK_LIMIT = 200

# Felder des Filters. Stehen hier einmal, weil Formular, Abfrage und die
# Rueckkehr nach dem Loeschen dieselben Namen brauchen.
FILTERFELDER = ("sender", "plan", "monat", "cloud", "datei", "sort", "gruppe")

STATE_LABELS = {
    "running": "laeuft",
    "completed": "fertig",
    "cancelled": "abgebrochen",
    "failed": "fehlgeschlagen",
}

MIME_TYPES = {
    "mp3": "audio/mpeg",
    "aac": "audio/aac",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
    "flac": "audio/flac",
}


def create_app():
    app = Flask(__name__)
    # Wird nur fuer kurzlebige Hinweismeldungen gebraucht.
    app.secret_key = os.urandom(24)

    @app.context_processor
    def _defaults():
        return {
            "base": _ingress_base(),
            "version": __version__,
            "weekdays": scheduler.WEEKDAYS,
            "default_hours": config.DEFAULT_DURATION_HOURS,
            "default_minutes": config.DEFAULT_DURATION_MINUTES,
            "timezone": config.TIMEZONE or "nicht gesetzt",
            "seite": "",
        }

    @app.template_filter("groesse")
    def _size(value):
        return format_size(value)

    @app.template_filter("uhrzeit")
    def _time(value):
        parsed = _parse(value)
        return parsed.strftime("%d.%m.%Y %H:%M") if parsed else "-"

    # --- Aufnahme und Zeitplaene ----------------------------------------

    @app.route("/", methods=["GET"])
    def index():
        stations = db.list_stations()
        namen = {st["key"]: st["name"] for st in stations}
        upcoming = scheduler.next_runs()

        jobs = db.list_jobs()
        for job in jobs:
            job["station_name"] = namen.get(job["station"], job["station"])
            job["duration_text"] = format_duration(job["duration_minutes"])
            job["end_text"] = job["end_time"] or scheduler.end_time_from_duration(
                job["start_time"], job["duration_minutes"])
            job["lead_text"] = _lead_text(job)
            job["weekday_text"] = ", ".join(
                scheduler.WEEKDAY_LABELS.get(d, d) for d in job["weekdays"])
            job["next_run"] = format_next_run(upcoming.get(job["id"]))
            job["vorbei"] = scheduler.vorbei(job)
            if job["datum"]:
                job["weekday_text"] = "einmalig"
                job["datum_text"] = format_datum(job["datum"])

        return render_template(
            "index.html",
            seite="aufnahme",
            stations=stations,
            jobs=jobs,
            heute=zeit.jetzt().date().isoformat(),
            active=recorder.active(),
            speicher=storage_info(),
            cloud=cloud.uebersicht(),
        )

    @app.route("/start", methods=["POST"])
    def neue_aufnahme():
        # Ein Formular fuer alles. Entschieden wird hier und nicht im
        # Browser: mit Haken ein Zeitplan, mit Startzeit eine einmalige
        # Aufnahme, sonst geht es sofort los.
        if request.form.get("wiederholen") == "1":
            return _zeitplan_anlegen(einmalig=False)
        if request.form.get("start_time", "").strip():
            return _zeitplan_anlegen(einmalig=True)
        try:
            # Ohne Startzeit ergeben diese Angaben keinen Sinn. Stillschweigend
            # sofort zu starten waere das Gegenteil des Gewollten.
            if (request.form.get("datum", "").strip()
                    or _number("lead_in", 0, 60, "Vorlauf")):
                raise ValueError("Fuer Datum und Vorlauf bitte auch eine "
                                 "Startzeit angeben.")
            if request.form.get("modus") == "endzeit":
                jetzt = zeit.jetzt()
                ende = zeit.wandzeitpunkt(
                    jetzt, *scheduler.parse_start_time(_endzeit_from_form()))
                duration = max(1, zeit.minuten_zwischen(jetzt, ende))
            else:
                duration = _duration_from_form()
            recorder.start(
                station_key=request.form.get("station", ""),
                duration_minutes=_mit_lauf(
                    duration, _number("lead_out", 0, 60, "Nachlauf")),
                label=request.form.get("name", "").strip() or "Manuell",
            )
        except ValueError as err:
            flash(str(err), "error")
        except Exception as err:
            flash(f"Aufnahme konnte nicht gestartet werden: {err}", "error")
        return redirect(_ingress_base())

    @app.route("/stop/<rid>", methods=["POST"])
    def manual_stop(rid):
        if not recorder.stop(rid):
            flash("Diese Aufnahme laeuft nicht mehr.", "error")
        return redirect(_ingress_base())

    @app.route("/schedule/add", methods=["POST"])
    def add_schedule():
        return _zeitplan_anlegen(einmalig=False)

    def _zeitplan_anlegen(einmalig):
        try:
            name = request.form.get("name", "").strip()
            if not name and einmalig:
                name = "Einmalig"
            if not name:
                raise ValueError("Bitte einen Namen vergeben.")

            station = request.form.get("station", "")
            if db.get_station(station) is None:
                raise ValueError("Bitte einen eingetragenen Sender waehlen.")

            start_time = request.form.get("start_time", "")
            scheduler.parse_start_time(start_time)
            weekdays, datum = [], None
            if einmalig:
                datum = _datum_from_form(start_time)
            else:
                weekdays = scheduler.validate_weekdays(
                    request.form.getlist("weekday"))

            end_time = None
            if request.form.get("modus") == "endzeit":
                end_time = _endzeit_from_form()
                duration = scheduler.duration_from_end(start_time, end_time)
            else:
                duration = _duration_from_form()

            lead_in = _number("lead_in", 0, 60, "Vorlauf")
            lead_out = _number("lead_out", 0, 60, "Nachlauf")
            _mit_lauf(duration, lead_in + lead_out)

            job_id = db.add_job(
                name=name, station=station, start_time=start_time,
                duration_minutes=duration, weekdays=weekdays,
                end_time=end_time, lead_in_minutes=lead_in,
                lead_out_minutes=lead_out,
                cloud_auto=request.form.get("cloud_auto") == "1",
                datum=datum,
            )
            scheduler.schedule(db.get_job(job_id))
            if einmalig:
                flash(f"{name!r} vorgemerkt fuer {format_datum(datum)}, "
                      f"{start_time} Uhr.", "ok")
            else:
                flash(f"Zeitplan {name!r} gespeichert.", "ok")
        except ValueError as err:
            flash(str(err), "error")
        return redirect(_ingress_base())

    @app.route("/schedule/delete/<job_id>", methods=["POST"])
    def delete_schedule(job_id):
        scheduler.unschedule(job_id)
        if db.delete_job(job_id):
            flash("Zeitplan geloescht.", "ok")
        return redirect(_ingress_base())

    @app.route("/schedule/toggle/<job_id>", methods=["POST"])
    def toggle_schedule(job_id):
        job = db.get_job(job_id)
        if job:
            enabled = not job["enabled"]
            db.set_job_enabled(job_id, enabled)
            if enabled:
                try:
                    scheduler.schedule(db.get_job(job_id))
                except ValueError as err:
                    db.set_job_enabled(job_id, False)
                    flash(str(err), "error")
            else:
                scheduler.unschedule(job_id)
        return redirect(_ingress_base())

    @app.route("/schedule/cloud/<job_id>", methods=["POST"])
    def toggle_schedule_cloud(job_id):
        """Schaltet die automatische Cloud-Kopie fuer einen Zeitplan um."""
        job = db.get_job(job_id)
        if job is None:
            flash("Diesen Zeitplan gibt es nicht mehr.", "error")
            return redirect(_ingress_base())
        an = not job["cloud_auto"]
        db.set_job_cloud_auto(job_id, an)
        if an:
            flash(f"{job['name']!r}: Aufnahmen werden nach dem Ende in die "
                  f"Cloud kopiert.", "ok")
        else:
            flash(f"{job['name']!r}: keine automatische Cloud-Kopie mehr.", "ok")
        return redirect(_ingress_base())

    # --- Sender ----------------------------------------------------------

    @app.route("/stations", methods=["GET"])
    def stations_page():
        suchbegriff = (request.args.get("q") or "").strip()
        treffer, suchfehler = None, None
        if suchbegriff:
            try:
                treffer = directory.search(suchbegriff)
            except directory.DirectoryError as err:
                suchfehler = str(err)

        return render_template(
            "stations.html",
            seite="sender",
            stations=db.list_stations(),
            suchbegriff=suchbegriff,
            treffer=treffer,
            suchfehler=suchfehler,
        )

    @app.route("/stations/add", methods=["POST"])
    def add_station():
        url = (request.form.get("url") or "").strip()
        name = (request.form.get("name") or "").strip()
        try:
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError(
                    "Die Stream-Adresse muss mit http:// oder https:// beginnen.")

            befund = probe.probe_stream(url)
            name = name or befund.get("name") or _name_aus_adresse(url)

            db.add_station(
                name=name,
                url=url,
                ext=befund["ext"],
                codec=befund["codec"],
                bitrate_kbps=_bitrate_waehlen(befund),
                country=(request.form.get("country") or "").strip() or None,
                homepage=(request.form.get("homepage") or "").strip() or None,
                source=(request.form.get("source") or "manual").strip(),
            )

            if befund["fehler"]:
                flash(f"Sender {name!r} angelegt, aber der Stream liess sich "
                      f"nicht pruefen: {befund['fehler']} Es gilt vorerst "
                      f"MP3 mit {config.DEFAULT_BITRATE_KBPS} kbit/s.", "error")
            else:
                flash(f"Sender {name!r} angelegt "
                      f"({befund['codec']}, {_bitrate_waehlen(befund)} kbit/s, "
                      f".{befund['ext']}).", "ok")
        except ValueError as err:
            flash(str(err), "error")
        return redirect(_ingress_base() + "stations")

    @app.route("/stations/recheck/<key>", methods=["POST"])
    def recheck_station(key):
        station = db.get_station(key)
        if station is None:
            flash("Diesen Sender gibt es nicht mehr.", "error")
            return redirect(_ingress_base() + "stations")

        befund = probe.probe_stream(station["url"])
        if befund["fehler"]:
            flash(f"{station['name']}: {befund['fehler']}", "error")
        else:
            db.update_station(
                key,
                ext=befund["ext"],
                codec=befund["codec"],
                bitrate_kbps=_bitrate_waehlen(befund),
                checked_at=zeit.text(zeit.jetzt()),
            )
            flash(f"{station['name']}: {befund['codec']}, "
                  f"{_bitrate_waehlen(befund)} kbit/s, .{befund['ext']}", "ok")
        return redirect(_ingress_base() + "stations")

    @app.route("/stations/metadata/<key>", methods=["POST"])
    def check_metadata(key):
        """Hoert kurz in den Sender und meldet, ob Titel ankommen."""
        station = db.get_station(key)
        if station is None:
            flash("Diesen Sender gibt es nicht mehr.", "error")
            return redirect(_ingress_base() + "stations")

        befund = metadata.pruefe_sender(station["url"])
        titel = befund["titel"]

        if befund["fehler"] and not titel:
            zustand, meldung = "fehler", befund["fehler"]
            flash(f"{station['name']}: {meldung}", "error")
        elif titel:
            zustand = "ok"
            meldung = " | ".join(titel[:5])
            flash(f"{station['name']}: Titelerkennung moeglich. "
                  f"In {befund['dauer']} Sekunden erkannt: {meldung}", "ok")
        else:
            zustand = "keine"
            meldung = ""
            flash(f"{station['name']}: Der Sender hat in "
                  f"{befund['dauer']} Sekunden keinen Titel gemeldet. "
                  f"Entweder liefert er keine Metadaten, oder es lief gerade "
                  f"durchgehend dasselbe Stueck.", "error")

        db.update_station(
            key,
            metadata_state=zustand,
            metadata_checked_at=zeit.text(zeit.jetzt()),
            metadata_sample="\n".join(befund["rohzeilen"][:10]) or meldung,
        )
        return redirect(_ingress_base() + "stations")

    @app.route("/stations/filters/<key>", methods=["POST"])
    def station_filters(key):
        """Muster pflegen, mit denen dieser Sender keine Lieder meldet."""
        station = db.get_station(key)
        if station is None:
            flash("Diesen Sender gibt es nicht mehr.", "error")
            return redirect(_ingress_base() + "stations")

        muster = titelfilter.muster_aus_text(request.form.get("muster", ""))
        db.update_station(key, title_filters=titelfilter.text_aus_muster(muster))
        if muster:
            flash(f"{station['name']}: {len(muster)} Muster gespeichert. "
                  f"Sie wirken sofort auch auf schon vorhandene Aufnahmen.", "ok")
        else:
            flash(f"{station['name']}: Muster entfernt.", "ok")
        return redirect(_ingress_base() + "stations")

    @app.route("/stations/delete/<key>", methods=["POST"])
    def delete_station(key):
        try:
            if db.delete_station(key):
                flash("Sender geloescht.", "ok")
        except ValueError as err:
            flash(str(err), "error")
        return redirect(_ingress_base() + "stations")

    # --- Bibliothek ------------------------------------------------------

    @app.route("/recordings", methods=["GET"])
    def recordings_page():
        zustaende = ["completed", "cancelled", "failed"]
        filter_ = {name: (request.args.get(name) or "").strip()
                   for name in FILTERFELDER}
        if filter_["sort"] not in db.SORTIERUNGEN:
            filter_["sort"] = "neu"
        if filter_["gruppe"] not in aufraeumen.GRUPPIERUNGEN:
            filter_["gruppe"] = "aus"

        eintraege = db.list_recordings(
            states=zustaende, limit=BIBLIOTHEK_LIMIT,
            sender=filter_["sender"] or None, plan=filter_["plan"] or None,
            monat=filter_["monat"] or None, cloud=filter_["cloud"] or None,
            sortierung=filter_["sort"])
        gekappt = len(eintraege) >= BIBLIOTHEK_LIMIT
        marken = db.track_marks_for(e["id"] for e in eintraege)
        # Die Muster haengen am Sender, nicht an der Aufnahme - einmal holen
        # statt je Eintrag.
        muster = {s["key"]: titelfilter.muster_aus_text(s.get("title_filters"))
                  for s in db.list_stations()}
        jetzt = zeit.jetzt()
        for item in eintraege:
            roh = [
                dict(m, zeit=_format_position(m["position_s"]))
                for m in marken.get(item["id"], [])
            ]
            item["marks"] = titelfilter.beurteile(
                roh,
                sendername=item["station_name"],
                muster=muster.get(item["station_key"]),
                gesamtdauer=_dauer_sekunden(item))
            item["lieder"] = titelfilter.lieder(item["marks"])
            item["aussortiert"] = len(item["marks"]) - len(item["lieder"])
            pfad = _recording_path(item, still=True)
            item["vorhanden"] = pfad is not None
            item["dateiname"] = pfad.name if pfad else ""
            item["state_label"] = STATE_LABELS.get(item["state"], item["state"])
            item["duration_text"] = _span(item["started_at"], item["ended_at"])
            item["cloud_text"] = cloud.ZUSTAND_TEXT.get(item.get("cloud_state"), "")
            item["tage"] = _alter_in_tagen(item["started_at"], jetzt)

        # Ob die Datei da ist, weiss nur das Dateisystem - dieser Filter
        # greift deshalb erst hier, nicht in der Abfrage.
        if filter_["datei"] == "fehlt":
            eintraege = [e for e in eintraege if not e["vorhanden"]]
        elif filter_["datei"] == "da":
            eintraege = [e for e in eintraege if e["vorhanden"]]

        gesamt = sum(e["size_bytes"] or 0 for e in eintraege if e["vorhanden"])
        plan_namen = {job["id"]: job["name"] for job in db.list_jobs()}
        werte = db.recording_filterwerte(zustaende)

        return render_template(
            "recordings.html", seite="bibliothek",
            recordings=eintraege, gesamt=gesamt, gekappt=gekappt,
            grenze=BIBLIOTHEK_LIMIT,
            gruppen=aufraeumen.gruppen(eintraege, filter_["gruppe"], plan_namen),
            filter=filter_,
            filter_aktiv=any(filter_[name] for name in
                             ("sender", "plan", "monat", "cloud", "datei")),
            auswahl={
                "sender": werte["sender"],
                "plaene": [(kennung, plan_namen.get(kennung, "Geloeschter Zeitplan"))
                           for kennung in werte["plaene"]],
                "ohne_plan": werte["ohne_plan"],
                "monate": [(m, aufraeumen.monatstext(m)) for m in werte["monate"]],
            },
            reste=aufraeumen.reste(),
            urteile=titelfilter.URTEIL_TEXT,
            cloud=cloud.uebersicht())

    @app.route("/recordings/cloud/<rid>", methods=["POST"])
    def cloud_recording(rid):
        """Stellt eine Aufnahme zum Hochladen an - auch fuer einen neuen Versuch."""
        try:
            cloud.einreihen(rid)
            flash("Aufnahme wird in die Cloud kopiert. Der Stand steht hier in "
                  "der Liste, sobald die Seite neu geladen wird.", "ok")
        except ValueError as err:
            flash(str(err), "error")
        return redirect(_ingress_base() + "recordings")

    @app.route("/recordings/scan", methods=["POST"])
    def scan_recordings():
        try:
            gefunden, uebersprungen = library.scan()
        except Exception as err:
            flash(f"Suchlauf fehlgeschlagen: {err}", "error")
            return redirect(_ingress_base() + "recordings")

        if gefunden:
            teile = [f"{gefunden} Aufnahme(n) neu erfasst"]
            if uebersprungen:
                teile.append(f"{uebersprungen} uebersprungen")
            flash(", ".join(teile) + ".", "ok")
        elif uebersprungen:
            flash(f"Nichts Neues gefunden, {uebersprungen} Datei(en) "
                  f"uebersprungen (leer oder gerade erst geschrieben).", "ok")
        else:
            flash("Nichts Neues gefunden - die Bibliothek ist vollstaendig.",
                  "ok")
        return redirect(_ingress_base() + "recordings")

    @app.route("/recordings/play/<rid>", methods=["GET"])
    def play_recording(rid):
        eintrag = db.get_recording(rid) or abort(404)
        pfad = _recording_path(eintrag) or abort(404)
        return send_file(str(pfad), mimetype=_mimetype(eintrag["ext"]),
                         conditional=True)

    @app.route("/recordings/download/<rid>", methods=["GET"])
    def download_recording(rid):
        eintrag = db.get_recording(rid) or abort(404)
        pfad = _recording_path(eintrag) or abort(404)
        return send_file(str(pfad), mimetype=_mimetype(eintrag["ext"]),
                         as_attachment=True, download_name=pfad.name,
                         conditional=True)

    @app.route("/recordings/delete/<rid>", methods=["POST"])
    def delete_recording(rid):
        eintrag = db.get_recording(rid)
        if eintrag is None:
            flash("Diese Aufnahme gibt es nicht mehr.", "error")
            return redirect(_ingress_base() + "recordings")
        if eintrag["state"] == "running":
            flash("Diese Aufnahme laeuft noch. Bitte zuerst stoppen.", "error")
            return redirect(_ingress_base() + "recordings")
        if eintrag.get("cloud_state") == "uploading":
            flash("Diese Aufnahme wird gerade in die Cloud kopiert. Bitte das "
                  "Ende abwarten.", "error")
            return redirect(_ingress_base() + "recordings")

        pfad = _recording_path(eintrag, still=True)
        if pfad is not None:
            try:
                pfad.unlink()
            except OSError as err:
                flash(f"Datei konnte nicht geloescht werden: {err}", "error")
                return redirect(_ingress_base() + "recordings")

        db.delete_recording(rid)
        flash("Aufnahme geloescht.", "ok")
        return redirect(_ingress_base() + "recordings")

    @app.route("/recordings/delete-many", methods=["POST"])
    def delete_recordings():
        """Loescht die angekreuzten Aufnahmen in einem Schwung."""
        kennungen = request.form.getlist("auswahl")
        if not kennungen:
            flash("Es war keine Aufnahme angekreuzt.", "error")
            return redirect(_bibliothek_ziel())

        bericht = aufraeumen.loesche_aufnahmen(kennungen)
        if bericht["geloescht"]:
            flash(f"{bericht['geloescht']} Aufnahme(n) geloescht, "
                  f"{format_size(bericht['bytes'])} wieder frei.", "ok")
        # Jedes uebergangene Stueck wird genannt: wer 20 ankreuzt und 18
        # loeschen kann, soll nicht glauben, alle 20 seien weg.
        for problem in bericht["probleme"]:
            flash(problem, "error")
        return redirect(_bibliothek_ziel())

    @app.route("/recordings/reste", methods=["POST"])
    def clean_reste():
        """Raeumt liegengebliebene Segmente oder Eintraege ohne Datei weg."""
        art = (request.form.get("art") or "").strip()
        bericht = aufraeumen.reste_entfernen(art)
        if bericht["anzahl"] and art == "ordner":
            flash(f"{bericht['anzahl']} Rest(e) im Arbeitsordner geloescht, "
                  f"{format_size(bericht['bytes'])} wieder frei.", "ok")
        elif bericht["anzahl"]:
            flash(f"{bericht['anzahl']} Eintrag/Eintraege ohne Datei entfernt.",
                  "ok")
        elif not bericht["probleme"]:
            flash("Es war nichts aufzuraeumen.", "ok")
        for problem in bericht["probleme"]:
            flash(problem, "error")
        return redirect(_bibliothek_ziel())

    # --- Schnittstellen --------------------------------------------------

    @app.route("/api/status", methods=["GET"])
    def api_status():
        """Wird von der Oberflaeche zum Aktualisieren abgefragt."""
        return jsonify({
            "active": [
                {
                    "id": item["id"],
                    "station": item["station_name"],
                    "elapsed": item["elapsed"],
                    "remaining": item["remaining"],
                    "size": format_size(item["size_bytes"]),
                    "resume_count": item["resume_count"],
                    "retry_count": item["retry_count"],
                }
                for item in recorder.active()
            ],
            "server_time": zeit.jetzt().strftime("%H:%M:%S"),
        })

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({
            "ok": True,
            "version": __version__,
            "timezone": config.TIMEZONE,
            "active_recordings": len(recorder.active()),
            "stations": len(db.list_stations()),
        })

    return app


# --- Hilfsfunktionen -----------------------------------------------------

def _ingress_base():
    base = request.headers.get("X-Ingress-Path", "") or "/"
    if not base.endswith("/"):
        base += "/"
    return base


def _number(field, minimum, maximum, bezeichnung, default=0):
    """Liest eine Zahl aus dem Formular.

    Werte ausserhalb des Bereichs werden abgelehnt und nicht etwa
    zurechtgebogen - sonst nimmt das Add-on bei "25 Stunden" stillschweigend
    nur 24 auf.
    """
    raw = (request.form.get(field) or "").strip()
    try:
        wert = int(raw or default)
    except ValueError:
        raise ValueError(f"{bezeichnung}: {raw!r} ist keine Zahl.") from None
    if wert < minimum or wert > maximum:
        raise ValueError(f"{bezeichnung}: bitte einen Wert zwischen "
                         f"{minimum} und {maximum} angeben.")
    return wert


def _duration_from_form():
    duration = (_number("hours", 0, 24, "Stunden") * 60
                + _number("minutes", 0, 59, "Minuten"))
    if duration < 1 or duration > config.MAX_DURATION_MINUTES:
        raise ValueError("Bitte eine Dauer zwischen 1 Minute und 24 Stunden waehlen.")
    return duration


def _endzeit_from_form():
    end_time = (request.form.get("end_time") or "").strip()
    if not end_time:
        raise ValueError("Bitte eine Endzeit angeben.")
    return end_time


def _mit_lauf(duration, lauf):
    if duration + lauf > config.MAX_DURATION_MINUTES:
        raise ValueError(
            "Dauer samt Vor- und Nachlauf ueberschreitet 24 Stunden.")
    return duration + lauf


def _datum_from_form(start_time):
    """Tag einer einmaligen Aufnahme als JJJJ-MM-TT.

    Ohne Angabe ist das naechste Mal gemeint, dass die Uhr die Startzeit
    zeigt - also heute oder, wenn sie schon vorbei ist, morgen.
    """
    stunde, minute = scheduler.parse_start_time(start_time)
    raw = (request.form.get("datum") or "").strip()
    if not raw:
        return zeit.wandzeitpunkt(zeit.jetzt(), stunde, minute).date().isoformat()
    try:
        tag = datetime.strptime(raw, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"Ungueltiges Datum: {raw!r}") from None
    if zeit.sekunden_bis(tag.replace(hour=stunde, minute=minute)) <= 0:
        raise ValueError("Dieser Zeitpunkt ist schon vorbei.")
    return tag.date().isoformat()


def _lead_text(job):
    teile = []
    if job.get("lead_in_minutes"):
        teile.append(f"{job['lead_in_minutes']} Min. Vorlauf")
    if job.get("lead_out_minutes"):
        teile.append(f"{job['lead_out_minutes']} Min. Nachlauf")
    return ", ".join(teile)


def _bitrate_waehlen(befund):
    return befund.get("bitrate_kbps") or config.DEFAULT_BITRATE_KBPS


def _name_aus_adresse(url):
    """Notnagel, wenn weder Eingabe noch Stream einen Namen liefern."""
    rest = url.split("//", 1)[-1].split("/", 1)[0]
    return rest or "Sender"


def _mimetype(ext):
    return MIME_TYPES.get((ext or "").lower(), "application/octet-stream")


def _recording_path(eintrag, still=False):
    """Pfad einer Aufnahme. Die Regel steht in library, hier nur der Zugang."""
    return library.aufnahme_pfad(eintrag, still=still)


def _bibliothek_ziel():
    """Zurueck zur Bibliothek, mit denselben Filtern wie vorher.

    Nach dem Loeschen soll die Ansicht stehen bleiben - wer drei von zwanzig
    alten Aufnahmen eines Senders wegraeumt, will nicht wieder von vorn
    filtern. Uebernommen werden nur die bekannten Felder.
    """
    paare = [(name, request.form.get(name) or "") for name in FILTERFELDER]
    frage = urlencode([(name, wert) for name, wert in paare if wert])
    return _ingress_base() + "recordings" + (f"?{frage}" if frage else "")


def _alter_in_tagen(start, jetzt):
    """Wie viele Tage die Aufnahme her ist - fuer die Auswahlhilfe.

    Ueber zeit gerechnet, nicht mit einer Subtraktion: sonst zaehlt in der
    Umstellungsnacht eine Stunde doppelt oder gar nicht.
    """
    zeitpunkt = _parse(start)
    if not zeitpunkt:
        return 0
    return max(0, int(zeit.sekunden_zwischen(zeitpunkt, jetzt) // 86400))


def _format_position(sekunden):
    """Stelle in der Aufnahme als HH:MM:SS."""
    gesamt = max(0, int(sekunden or 0))
    stunden, rest = divmod(gesamt, 3600)
    minuten, sekunden = divmod(rest, 60)
    return f"{stunden:02d}:{minuten:02d}:{sekunden:02d}"


def _parse(value):
    return zeit.lese(value)


def _dauer_sekunden(eintrag):
    """Spieldauer der Aufnahme, nur fuer den Abstand der letzten Titelmarke.

    Ueber zeit gerechnet, sonst stimmt es in der Umstellungsnacht nicht.
    """
    start, ende = _parse(eintrag.get("started_at")), _parse(eintrag.get("ended_at"))
    if not start or not ende:
        return None
    return zeit.sekunden_zwischen(start, ende)


def _span(start, end):
    first, second = _parse(start), _parse(end)
    if not first or not second:
        return "-"
    # Ueber zeit gerechnet, sonst stimmt die Dauer einer Aufnahme ueber die
    # Umstellungsnacht hinweg nicht.
    return format_duration(int(zeit.sekunden_zwischen(first, second) // 60))


def storage_info():
    """Platzangaben fuer die Oberflaeche, inklusive grober Reichweite."""
    reserve = config.MIN_FREE_MB * 1024 * 1024
    gemeinsam = recorder_mod.same_volume(config.WORK_DIR, config.OUTPUT_DIR)
    frei_arbeit = recorder_mod.free_bytes(config.WORK_DIR)
    frei_ziel = recorder_mod.free_bytes(config.OUTPUT_DIR)

    # Beim Zusammenfuegen bestehen Segmente und Zieldatei kurz gleichzeitig -
    # auf einem gemeinsamen Datentraeger zaehlt also der doppelte Bedarf.
    nutzbar = None
    if frei_arbeit is not None:
        nutzbar = max(0, frei_arbeit - reserve)
        if gemeinsam:
            nutzbar //= 2
        elif frei_ziel is not None:
            nutzbar = min(nutzbar, max(0, frei_ziel - reserve))

    pro_stunde = config.DEFAULT_BITRATE_KBPS * 1000 / 8 * 3600
    stunden = (nutzbar / pro_stunde) if nutzbar else 0

    return {
        "output_dir": str(config.OUTPUT_DIR),
        "work_dir": str(config.WORK_DIR),
        "gemeinsam": gemeinsam,
        "frei_arbeit": format_size(frei_arbeit) if frei_arbeit is not None else "?",
        "frei_ziel": format_size(frei_ziel) if frei_ziel is not None else "?",
        "reserve": format_size(reserve),
        "reichweite": f"{stunden:.0f}" if stunden >= 1 else "unter 1",
        "bitrate": config.DEFAULT_BITRATE_KBPS,
        "knapp": stunden < 2,
    }


def format_next_run(moment):
    """Naechster Lauf mit deutschem Wochentag - strftime waere hier englisch."""
    if moment is None:
        return "-"
    tag = scheduler.WEEKDAYS[moment.weekday()][1]
    return f"{tag} {moment.strftime('%d.%m. %H:%M')}"


def format_datum(datum):
    """JJJJ-MM-TT als "Sa 02.01.2027"."""
    tag = date.fromisoformat(datum)
    return f"{scheduler.WEEKDAYS[tag.weekday()][1]} {tag.strftime('%d.%m.%Y')}"


def format_duration(minutes):
    minutes = max(0, int(minutes or 0))
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return f"{hours} Std. {rest} Min."
    if hours:
        return f"{hours} Std."
    return f"{rest} Min."


# Die Rechnung steht nur einmal im Recorder - hier wird sie durchgereicht,
# damit die Oberflaeche und die Meldungen nicht auseinanderlaufen koennen.
format_size = recorder_mod.format_size
