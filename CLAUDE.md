# Arbeitsgrundlage für dieses Projekt

Kurzfassung dessen, was man wissen muss, bevor man hier etwas ändert.
Besonders der Abschnitt **Fallstricke** — jeder Punkt darin hat in diesem
Projekt schon einmal Schaden angerichtet.

Angaben zur jeweiligen Installation und Entwicklungsumgebung stehen in
`CLAUDE.local.md`. Die Datei liegt bewusst nicht im Repository.

## Was das ist

Home-Assistant-Add-on, das Internetradio zeitgesteuert mit FFmpeg
aufzeichnet. Oberfläche über Ingress, Flask, SQLite.

* Repository: https://github.com/jenser1/ha-radio-recorder-addon
* Aktuelle Fassung: **0.11.0**, Schema-Stand der Datenbank: **8**

## Aufbau

```
repository.yaml              macht das Repo zum Add-on-Repository
radio_recorder/              das Add-on
  config.yaml                Optionen; version: steuert HA-Updates
  CHANGELOG.md               zeigt HA beim Update an
  Dockerfile, run.sh, app.py
  icon.png, logo.png         vom Supervisor aus dem Ordner gelesen
  radio_recorder/            Python-Paket
    config.py    Einstellungen aus Umgebungsvariablen
    db.py        SQLite, Schema-Stand und Migration
    recorder.py  ffmpeg-Steuerung, Segmente, Platzprüfung
    scheduler.py APScheduler, Endzeit, Vor-/Nachlauf
    zeit.py      Zeitpunkte mit Zeitzone, Umstellungsnacht
    probe.py     ffprobe: Codec, Bitrate, Spieldauer
    metadata.py  ICY-Titel auswerten
    titelfilter.py  Lied, Senderkennung, Sendung, Werbung unterscheiden
    directory.py radio-browser.info
    library.py   Zielordner nach Aufnahmen durchsuchen; hier steht auch
                 aufnahme_pfad — die einzige Fassung der Zielordner-Regel
    aufraeumen.py  Loeschen von Hand: Auswahl, Gruppen, Reste
    cloud.py     Kopie in die Cloud per rclone, Warteschlange im Hintergrund;
                 der Recorder laedt es erst in _finalize (sonst Kreisimport)
    web.py       Flask, alle Routen
tests/                       Rauchtests, brauchen kein ffmpeg und kein rclone
legacy/                      alte Fassung, nicht mehr aktiv
```

## Entwickeln und Testen

```bash
python tests/test_phase0.py && python tests/test_phase1.py && python tests/test_phase2.py && python tests/test_phase3.py
```

451 Prüfungen (93 + 121 + 136 + 101). **Immer alle vier laufen lassen**,
auch bei kleinen Änderungen — der Recorder hängt an allem.

ffmpeg, ffprobe und rclone werden durch `tests/fake_ffmpeg.py`,
`tests/fake_ffprobe.py` und `tests/fake_rclone.py` ersetzt, gesteuert über
Umgebungsvariablen (`RR_FAKE_TITEL`, `RR_FAKE_VORLAUF`, `RR_FAKE_PROBE`,
`RR_FAKE_FAIL`, `RR_FAKE_HAENGT`, `RR_FAKE_RCLONE`). Die „Cloud" ist dabei
ein Ordner. Dadurch laufen die Tests ohne diese Programme und ohne
Internet, auch in der CI.

Echtes ffmpeg- und rclone-Verhalten lässt sich damit nicht prüfen. Alles,
was daran hängt — Titelmeldungen, Codecs, Zusammenfügen, die Anmeldung bei
einem echten Cloud-Anbieter —, muss auf einem laufenden
Home-Assistant-System nachgesehen werden. Das Add-on schreibt zu solchen
Dingen ausdrücklich ins Protokoll, weil die Oberfläche es nur kurzlebig
anzeigt.

## Fallstricke

**Zeilenenden müssen LF bleiben.** Mit CRLF wird die erste Zeile von
`run.sh` zu `bashio\r`, und das Add-on startet überhaupt nicht — s6 meldet
nur `exec: fatal: unable to exec bashio`. Das ist schon einmal passiert.
Ursache war `pathlib.write_text()` unter Windows: **immer**
`open(..., newline="")` verwenden. `.gitattributes` erzwingt LF, der
Rauchtest prüft es mit (nur Textdateien, in PNG-Daten kommt `\r\n`
zufällig vor).

**Zeitpunkte nie ohne Zeitzone und nie mit `+`/`-` vergleichen.** Alles
Zeitliche läuft über `zeit.py`. Zwei Gründe: Eine Uhrzeit ohne Zone weiß
nicht, wie lang „zwei Stunden später" ist — in der Umstellungsnacht ist das
falsch (Fehler aus 0.7.2). Und Python ignoriert beim Subtrahieren und
Vergleichen den Versatz, wenn beide Zeitpunkte **dasselbe** `tzinfo`-Objekt
tragen; `ZoneInfo` gibt pro Zone immer dasselbe heraus. `a - b` rechnet dann
wieder auf dem Zifferblatt, und 02:30 MESZ gilt als derselbe Zeitpunkt wie
02:30 MEZ. Deshalb `zeit.sekunden_bis`, `zeit.sekunden_zwischen`,
`zeit.minuten_zwischen`, `zeit.plus_minuten` verwenden — die gehen über UTC.
Aus dem gleichen Grund normalisiert `zeit.ortszeit` über UTC:
`astimezone` in dieselbe Zone gibt den Zeitpunkt unverändert zurück.

**Dauer und Endzeit sind nicht dasselbe.** Ein über die Endzeit erfasster
Zeitplan fragt `scheduler.laufzeit_minuten` beim Start nach der wirklichen
Dauer; über die Dauer erfasste bleiben unberührt. Die Obergrenze im Recorder
liegt deshalb bei 25 Stunden, die der Eingabe bei 24.

**Einmalige Aufnahmen sind Zeitpläne mit `jobs.datum`.** `weekdays` ist
dann leer, `effective_schedule` und `laufzeit_minuten` gelten für sie nicht —
maßgeblich ist `scheduler.einmal_zeitraum`. Nach dem Start wird der Plan
abgeschaltet, nicht gelöscht: die Cloud-Kopie liest am Ende noch
`cloud_auto` daraus.

**ffmpegs `-t` zählt Spielzeit, nicht Uhrzeit.** Server schicken beim
Verbinden einige Sekunden am Stück. ffmpeg ist dadurch vor der Uhr fertig.
Wer das als Abbruch wertet, baut bei jeder Aufnahme überflüssig neu auf
(Fehler aus 0.7.1).

**Positionen in der Datei nie aus der Uhrzeit ableiten.** Derselbe
Pufferstoß und Lücken durch Wiederverbindungen verschieben alles.
Maßgeblich ist ffmpegs `-progress pipe:1` (`out_time_us`). `out_time_ms`
wird bewusst übergangen, etliche Fassungen liefern dort Mikrosekunden.

**Titelmeldungen gibt es nur bei `-loglevel verbose`.** Mit `warning`
erscheinen sie nicht. Dazu `-nostats`, sonst flutet der Fortschritt die
Ausgabe.

**Fehler am Rückgabewert erkennen, nicht am Wortlaut.** „Server returned
404 Not Found" enthält weder „error" noch „failed".

**Eingaben ablehnen statt zurechtbiegen.** Aus „25 Stunden" wurden einmal
stillschweigend 24. Werte außerhalb des Bereichs geben eine Meldung.

**`hidden` wird von eigenen `display`-Angaben überstimmt.** Im CSS steht
deshalb `[hidden]{display:none !important}`.

**Größenangaben nur über `recorder.format_size`.** Eine zweite Fassung in
`web.py` rechnete falsch und zeigte 7,2 TB als „7346,3 TB".

**Windows reicht leere Umgebungsvariablen nicht an Kindprozesse weiter.**
In Tests dafür das Wort `KEINE` verwenden. Außerdem braucht `Popen` dort
rund 17 Sekunden, um einen fehlenden Befehl abzulehnen — unter Linux
geschieht das sofort.

**Datenbank-Migration.** `db.SCHEMA_VERSION` erhöhen und die Spalte in
`_upgrade()` nachziehen. `CREATE TABLE IF NOT EXISTS` ändert bestehende
Tabellen nicht. Es gibt Installationen mit echten Zeitplänen und Aufnahmen
— jede Migration muss diese überleben, nicht nur eine frische Datenbank.

**Der Arbeitsordner liegt bewusst lokal** (`/data/work`), auch wenn das Ziel
ein Netzlaufwerk ist. So übersteht eine laufende Aufnahme einen
Netzwerkausfall; nur das abschließende Zusammenfügen würde scheitern. Über
die Option `work_dir` lässt sich das umdrehen.

**Updates laufen über `version:` in `config.yaml`.** GitHub-Releases spielen
keine Rolle. Jeder Push nach `main` mit erhöhter Nummer ist bereits die
Veröffentlichung.

**Seit 0.10.2 zieht HA fertige Images** (`image:` in `config.yaml`,
`ghcr.io/jenser1/{arch}-radio_recorder:<version>`). Gebaut werden sie von
`.github/workflows/build.yaml`, ausgelöst durch den Tag `v<version>`, nach
bestandenen Rauchtests; Tag und `version:` müssen übereinstimmen, sonst
bricht der Lauf ab. Daraus folgt die **Reihenfolge**: erst den Tag pushen,
den Lauf abwarten, dann `main`. Andersherum bietet HA das Update an, bevor
das Image existiert, und die Installation scheitert. Der Tag ist damit
nicht mehr nur für Menschen. Das Grundimage im `Dockerfile` ist fest
eingetragen und wird von Hand angehoben.

**Download-Zahlen zählen wir selbst.** GitHub gibt sie für ghcr.io über
keine Schnittstelle heraus. `.github/workflows/downloads.yaml` liest sie
täglich mit `.github/scripts/downloads.py` von den Paketseiten und legt je
Paket eine JSON-Datei im Zweig `badges` ab; die Abzeichen in der README
lesen von dort. Der fremde Dienst backage, der vorher dafür eingetragen
war, hatte das Konto nie erfasst — die Abzeichen zeigten „resource not
found". Ein neues Paket muss im Workflow **und** in der README stehen, der
Rauchtest prüft beides. Findet das Skript die Zahl nicht, bricht es ab,
statt 0 zu schreiben.

## Stand der Phasen

| Phase | Inhalt | Stand |
|---|---|---|
| 0 | Fundament: Zeitzone, SQLite, neustartsichere Aufnahmen, Platzprüfung | fertig, im Betrieb bestätigt |
| 1 | Sender, Codec-Erkennung, Endzeit, Vor-/Nachlauf, Bibliothek | fertig, im Betrieb bestätigt |
| 2 | Speicherziele | NAS läuft über HA-Netzwerkspeicher; Cloud-Kopie fertig (0.9.0), Upload zu OneDrive im Betrieb bestätigt; Aufräumen von Hand fertig (0.10.0), erste Tests im Betrieb gut, automatische Regeln bewusst nicht |
| 3 | Aufnahmen in Einzeltitel zerlegen | Stufen 1–2 im Betrieb bestätigt, Stufe 3 fertig (0.8.0), Stufe 4 offen, siehe unten |
| 4 | MQTT-Anbindung an Home Assistant | offen |
| 5 | Podcasts, Statistik, Programmführer | offen |

## Titelerkennung

Phase 3 zerlegt Aufnahmen anhand der ICY-Metadaten in Einzeltitel. Das
Mitschreiben funktioniert: ffmpeg meldet Titelwechsel als
`Metadata update for StreamTitle: …`, sie werden mit ihrer Position in
`track_marks` abgelegt und in der Bibliothek angezeigt.

**Ob Titel ankommen, hängt am Programm, nicht am Sender.** Im Betrieb
bestätigt:

* **Automatische Playlist** — Sunshine-Live Classics, 29 Minuten, fünf
  Lieder mit Interpret und Titel (Terry Bones, DJ Quicksilver, Veracocha,
  Scooter, Tek Room), dazu zu Beginn einmal die Senderkennung. Die
  Abstände von zwei bis sieben Minuten passen zu Extended Mixes.
* **Moderiertes Liveprogramm** — der Hauptstrom (Simulcast) und auch die
  Spartenkanäle während einer Livesendung melden nur die Senderkennung
  oder den Sendungsnamen: `SUNSHINE LIVE - Simulcast`, oder
  `Dance Department - Armin Van Buuren`, wo Interpret und Titel vertauscht
  stehen. Eine Aufnahme der 90er über 5 Std. 16 Min. ergab so neun
  Meldungen, gelaufen sind weit über hundert Lieder.

Lücken von Stunden sind demnach normal und kein Fehler. Stufe 4 muss
damit rechnen: Abschnitte ohne echte Titel bleiben ungeteilt.

**Stufe 3 (Aussortieren)** steckt in `titelfilter.py` und läuft erst beim
Anzeigen — `track_marks` bleibt roh, damit geänderte Regeln rückwirkend
greifen. Reihenfolge der Regeln: Wiederholung, nur Sendername (plus
`NEBENWORTE` wie „Simulcast"), Werbung, Muster des Senders
(`stations.title_filters`, eine Zeile je Muster), unter 60 Sekunden bis
zur nächsten Meldung. Sendungsnamen wie „Dance Department - Armin Van
Buuren" sind nur über Muster erkennbar. Die Kennungsregel verlangt, dass
**jedes** Wort der Meldung zum Sender gehört — sonst flöge die Band
„Live" bei Sunshine Live mit raus.

**Nächster Schritt:** Stufe 4 — Schneiden, Beschriften, Titelbild.

Entschieden ist bereits: zerlegt wird erst auf Knopfdruck, die
Originalaufnahme bleibt erhalten, Ablage in einem Ordner je Aufnahme,
Titelbilder über das Cover Art Archive.

## Cloud-Kopie

Phase 2, seit 0.9.0. Der Zielordner bleibt das eigentliche Ziel, die Cloud
bekommt nur eine **Kopie** — gelöscht wird nach dem Upload nichts, und auch
beim Aufräumen bleibt die Cloud unberührt.

* Zustand steht in `recordings.cloud_state` (queued, uploading, done,
  failed). Die Datenbank ist maßgeblich; das Wecksignal des Threads ist nur
  ein Hinweis, alle fünf Minuten wird ohnehin nachgesehen.
* rclone läuft mit `--retries 1`, wiederholt wird in `cloud.py` (dreimal,
  eine Minute Pause). Wird das Add-on in der Pause beendet, geht der
  Eintrag zurück auf queued, nicht auf failed.
* WebDAV und S3: die rclone.conf entsteht aus den Optionen unter
  `/data/rclone-cloud.conf`. Das WebDAV-Passwort geht über
  `rclone obscure -` per Standardeingabe hinein, nie als Argument.
* Anbieter mit Browser-Anmeldung (Drive, Dropbox, OneDrive) nur über eine
  eigene rclone.conf in `/share`, Option `cloud_type: rclone`. rclone
  bekommt **nie** die Vorlage, sondern eine Kopie in
  `/data/rclone-eigen.conf`: `/share` ist nur lesend, und rclone muss den
  stündlich erneuerten Zugangsschlüssel zurückschreiben können, sonst
  verfällt die Anmeldung. Neu kopiert wird nur bei geänderter Vorlage
  (SHA-256 in `rclone-eigen.quelle`), sonst gingen die erneuerten
  Schlüssel bei jedem Upload verloren. Mit OneDrive im Betrieb bestätigt
  (11.11.2026, 435 MB).
* Automatisch nur bei Zustand `completed`; von Hand gestoppte Aufnahmen
  nur über den Knopf.

## Aufräumen

Phase 2, seit 0.10.0, in `aufraeumen.py`. **Entschieden: es löscht nichts
von selbst.** Keine Regel nach Alter, Anzahl oder freiem Platz — wer welche
Aufnahme behält, entscheidet der Mensch. Deshalb braucht es auch kein
„Behalten"-Schloss und keine Schema-Änderung.

Was es stattdessen gibt: Kästchen je Zeile mit einem Löschknopf für die
ganze Auswahl, Filter (Sender, Zeitplan, Monat, Cloud, fehlende Datei),
Sortierung, Gruppen mit Summen und Ankreuzhilfen. Die Hilfen setzen nur
Häkchen.

Erste Tests auf dem laufenden System waren gut (27.11.2026). Noch nicht
gegengeprüft: das Löschen der Reste im Arbeitsordner auf einem echten
Fehlschlag und das Verhalten, während eine Aufnahme läuft.

Dabei zu beachten:

* **Der Arbeitsordner einer laufenden Aufnahme ist tabu.** `reste()` sammelt
  die Pfade laufender Aufnahmen vorher ein — aus der Spalte `work_dir` *und*
  aus `WORK_DIR / id`, weil die Option zwischen zwei Starts gewechselt haben
  kann.
* **Aus dem Formular kommt nie ein Pfad**, nur die Art des Rests.
  `reste_entfernen` sucht selbst noch einmal; sonst ließe sich dem Add-on
  ein beliebiger Ordner unterschieben.
* **Jedes übergangene Stück wird gemeldet.** Wer 20 ankreuzt und 18 löschen
  kann, darf nicht glauben, alle 20 seien weg.
* **Keine Größenrechnung im JavaScript.** Der Zähler nennt nur die Anzahl.
  Summen je Gruppe und die freigewordene Menge kommen vom Server über
  `recorder.format_size` — eine zweite Fassung hat hier schon einmal
  falsche Werte angezeigt.
* **Die Zielordner-Regel steht einmal**, in `library.aufnahme_pfad`.
  Anzeige, Auslieferung und Löschen müssen dieselbe Antwort bekommen.
* **Verschachtelte Formulare gibt es in HTML nicht.** In den Zeilen stehen
  schon welche (Download, Cloud, Einzellöschung), deshalb hängen die
  Kästchen über `form="aufraeumen"` am Formular weiter oben.

Offen bleibt bewusst: die Cloud wird nie geleert, auch nicht auf Knopfdruck.

## Konventionen

* Oberfläche, Dokumentation und Kommentare auf **Deutsch**; Bezeichner im
  Code gemischt, neue Hilfsfunktionen deutsch benannt.
* Kommentare erklären das **Warum**, nicht das Was.
* Commit-Nachrichten deutsch, ohne Umlaute, mit Begründung im Rumpf.
* Jede Verhaltensänderung bekommt eine Prüfung im passenden Rauchtest.
* Vor dem Hochladen fragen, wenn es nicht ausdrücklich freigegeben wurde.
* Keine Angaben zur eigenen Installation in dieser Datei — die gehören in
  `CLAUDE.local.md`.
