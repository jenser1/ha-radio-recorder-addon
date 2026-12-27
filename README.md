<p align="center">
  <img src="radio_recorder/logo.png" alt="ha-radio-recorder" width="320">
</p>

<h1 align="center">Radio Recorder – Add-on für Home Assistant</h1>

<p align="center">
Zeichnet Internetradio zeitgesteuert mit FFmpeg auf – manuell oder nach
Zeitplan, bis zu 24 Stunden am Stück.
</p>

![Version](https://img.shields.io/badge/Version-0.11.0-blue)
[![Downloads amd64](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fjenser1%2Fha-radio-recorder-addon%2Fbadges%2Famd64-radio_recorder.json&query=%24.downloads&label=Downloads%20amd64&logo=github)](https://github.com/jenser1/ha-radio-recorder-addon/pkgs/container/amd64-radio_recorder)
[![Downloads aarch64](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fjenser1%2Fha-radio-recorder-addon%2Fbadges%2Faarch64-radio_recorder.json&query=%24.downloads&label=Downloads%20aarch64&logo=github)](https://github.com/jenser1/ha-radio-recorder-addon/pkgs/container/aarch64-radio_recorder)
![Lizenz](https://img.shields.io/badge/Lizenz-MIT-green)
[![Erstellt mit Claude Code](https://img.shields.io/badge/Erstellt%20mit-Claude%20Code-d97757)](https://claude.com/claude-code)

<p align="center">
  <video src="https://github.com/user-attachments/assets/4794457b-34a5-4c49-9a1c-2e7c42039575" width="640" controls></video>
</p>

<p align="center">
  Spielt der Clip nicht? <a href="docs/kurzclip.mp4">Als Datei ansehen (MP4, 5,4 MB)</a>
</p>

## Was es kann

**Aufnehmen**

* Sofort, einmalig zu einem Termin oder jede Woche – alles in einem Formular
* Über Dauer oder Endzeit, auf Wunsch mit Vor- und Nachlauf
* Angefangene Aufnahmen überstehen einen Neustart des Add-ons
* Der Speicherplatz wird vor dem Start geprüft und währenddessen überwacht

**Sender**

* Beliebig viele, über die Suche in
  [radio-browser.info](https://www.radio-browser.info) oder von Hand
* Codec und Bitrate werden erkannt, der Ton wird unverändert gespeichert
* Gemeldete Musiktitel werden mitgeschrieben, sofern der Sender sie liefert

**Bibliothek**

* Abspielen, herunterladen, löschen; vorhandene Dateien werden gefunden
* Aufräumen mit Filtern und Mehrfachauswahl – von selbst gelöscht wird nie
* Auf Wunsch eine Kopie in die Cloud: WebDAV, S3 oder über
  [rclone](https://rclone.org) etwa Google Drive, Dropbox und OneDrive

## Installation

Voraussetzung ist ein Home Assistant mit Add-on-Store, auf amd64 oder aarch64
(zum Beispiel Raspberry Pi mit 64 Bit).

1. **Einstellungen → Add-ons → Add-on-Store** öffnen
2. Oben rechts **⋮ → Repositories** wählen und diese Adresse eintragen:

   ```
   https://github.com/jenser1/ha-radio-recorder-addon
   ```

3. Den Store neu laden, **Radio Recorder** installieren und starten

Updates kommen danach über Home Assistant wie bei jedem anderen Add-on.

## Erste Schritte

1. In den Optionen den Zielordner `output_dir` prüfen. Vorgabe ist
   `/media/radio`, auch ein eingebundenes Netzlaufwerk unter `/media` geht.
2. **Radio Recorder** öffnen und unter **Sender** einen Sender suchen.
3. Unter **Neue Aufnahme** den Sender wählen. Ohne Startzeit geht es sofort
   los, mit Startzeit einmalig, mit dem Haken **Jede Woche wiederholen**
   regelmäßig.

Alle Optionen und Einzelheiten: **[Dokumentation](radio_recorder/DOCS.md)** ·
Was sich geändert hat: **[Änderungsverlauf](radio_recorder/CHANGELOG.md)**

## Was noch kommt

* Aufnahmen in einzelne Lieder schneiden, mit Titel und Bild. Das Erkennen
  der Titel und das Aussortieren von Werbung sind schon fertig.
* Anbindung an Home Assistant über MQTT: Sensoren, Schalter,
  Benachrichtigungen
* Podcasts, Statistik, Programmführer

## Für Entwickler

| Ordner | Inhalt |
|---|---|
| `radio_recorder/` | Das Add-on, darin das gleichnamige Python-Paket |
| `tests/` | Rauchtests, laufen ohne ffmpeg, rclone und Internet |
| `docs/` | Kurzclip für diese Seite |
| `legacy/` | Frühere Fassung, nicht mehr aktiv |

```bash
python tests/test_phase0.py && python tests/test_phase1.py && python tests/test_phase2.py && python tests/test_phase3.py
```

Alle Dateien müssen Unix-Zeilenenden (LF) behalten, sonst startet das Add-on
nicht. `.gitattributes` erzwingt das, die Rauchtests prüfen es.

## Unterstützen

Das Add-on ist kostenlos und bleibt es. Wenn es dir nützt und du etwas
zurückgeben möchtest:

[![Spenden über PayPal](https://img.shields.io/badge/Spenden-PayPal-00457C?logo=paypal&logoColor=white)](https://paypal.me/jenser1)

## Rechtliches

Mitschnitte fürs eigene Archiv sind in Deutschland als Privatkopie gedeckt
(§ 53 UrhG). Weitergabe oder Veröffentlichung der Aufnahmen ist es nicht.

Lizenz: [MIT](LICENSE) · Entwickelt mit [Claude Code](https://claude.com/claude-code)
