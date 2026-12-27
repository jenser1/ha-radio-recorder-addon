# Änderungsverlauf

Alle nennenswerten Änderungen an diesem Add-on.
Die Versionsnummer in `config.yaml` steuert, wann Home Assistant ein
Update anbietet - eigene GitHub-Releases braucht es dafür nicht.

## Version 0.11.0

- **Ein Formular statt zwei.** „Manuelle Aufnahme“ und „Zeitplan
  hinzufügen“ sind zusammengelegt. Mit dem Haken „Jede Woche wiederholen“
  entsteht ein Zeitplan, ohne Startzeit beginnt die Aufnahme sofort.

- **Einmalige Aufnahmen.** Startzeit ohne Haken nimmt genau einmal auf, auf
  Wunsch an einem bestimmten Datum. War das Add-on zum Beginn aus, wird der
  Rest aufgenommen.

- Eine sofortige Aufnahme kann jetzt auch bis zu einer Endzeit laufen.

- Die Datenbank wird auf Stand 8 gehoben. Bestehende Zeitpläne bleiben
  unverändert.

## Version 0.10.2

- **Helles und dunkles Design.** Oben rechts gibt es die Wahl
  „Automatisch (wie Home Assistant)“, „Hell“ oder „Dunkel“. Sie bleibt im
  Browser gespeichert. „Automatisch“ übernimmt die Farben des in Home
  Assistant eingestellten Themes und folgt einem Wechsel sofort; außerhalb
  von Home Assistant gilt die Einstellung des Betriebssystems.

- **Fertige Images statt Bau auf dem eigenen Rechner.** Das Add-on wird
  jetzt vorab auf GitHub gebaut und als Image von ghcr.io geladen, für
  amd64 und aarch64. Installation und Update gehen dadurch deutlich
  schneller, gerade auf kleinen Rechnern wie dem Raspberry Pi. Am
  Verhalten des Add-ons ändert sich nichts.

- Das Grundimage ist auf eine feste Fassung gesetzt statt auf „latest":
  dieselbe Versionsnummer ergibt so immer dasselbe Image.

## Version 0.10.0

- **Aufräumen von Hand.** Die Bibliothek hat jetzt Kästchen: mehrere
  Aufnahmen lassen sich ankreuzen und in einem Schwung löschen, statt eine
  nach der anderen mit je einer Rückfrage. Danach steht da, wie viel Platz
  frei wurde.

- **Finden, was weg kann.** Filter nach Sender, Zeitplan, Monat,
  Cloud-Zustand und fehlender Datei; Sortierung nach Alter oder Größe;
  wahlweise Gruppen nach Sender, Zeitplan oder Monat, jede mit Anzahl und
  Summe. Ankreuzhilfen für „älter als 30 Tage", „in der Cloud" und „Datei
  fehlt" setzen nur die Häkchen - gelöscht wird erst auf Knopfdruck.

- **Reste.** Ein eigener Kasten zeigt, was keine Aufnahme ist und trotzdem
  Platz belegt: liegengebliebene Segmente gescheiterter Aufnahmen im
  Arbeitsordner und Einträge, deren Datei über die Netzwerkfreigabe
  verschwunden ist. Der Arbeitsordner einer laufenden Aufnahme bleibt tabu.

- Es löscht weiterhin **nichts von selbst**. Eine Regel nach Alter, Anzahl
  oder freiem Platz gibt es bewusst nicht, und eine Kopie in der Cloud wird
  nie mitgelöscht.

## Version 0.9.0

- **Kopie in die Cloud.** Fertige Aufnahmen lassen sich zusätzlich in eine
  Cloud kopieren - über WebDAV (Nextcloud und viele andere), S3 (Backblaze,
  Wasabi, Hetzner und andere) oder eine eigene rclone-Konfiguration für
  Google Drive, Dropbox und OneDrive. Der Zielordner bleibt unverändert, die
  Cloud bekommt nur eine Kopie. Eingerichtet wird in den Add-on-Optionen
  unter `cloud_type`; ohne Einrichtung ändert sich nichts.

- Hochgeladen wird auf Knopfdruck aus der Bibliothek, je Zeitplan nach
  jeder Aufnahme oder mit `cloud_auto` immer. Der Upload läuft im
  Hintergrund, wird bei Fehlern wiederholt und übersteht einen Neustart.
  Den Stand zeigt die Bibliothek an jeder Aufnahme.

- Das Add-on bindet jetzt zusätzlich `/share` ein, nur lesend - dort darf
  eine eigene `rclone.conf` liegen. Gearbeitet wird mit einer Kopie in
  `/data`, damit rclone erneuerte Zugangsschlüssel speichern kann; sonst
  verfiele die Anmeldung bei OneDrive und Co. nach einiger Zeit.

- Datenbank auf Stand 7 (neue Spalten für Zeitpläne und Aufnahmen).
  Zeitpläne, Aufnahmen und Titel bleiben beim Update erhalten; kein
  vorhandener Zeitplan lädt von sich aus hoch.

## Version 0.8.0

- **Titel werden aussortiert.** Die Titelliste einer Aufnahme zeigt nur
  noch Lieder. Senderkennungen („SUNSHINE LIVE - Simulcast"), Werbung,
  Wiederholungen derselben Meldung und Abschnitte unter 60 Sekunden fallen
  heraus. Ein Schalter blendet sie ausgegraut wieder ein, jeweils mit dem
  Grund.

- **Sendungsnamen je Sender.** Manche Sender melden statt des Lieds den
  Namen der Sendung, etwa „Dance Department - Armin Van Buuren". Das ist
  von einem Lied nicht zu unterscheiden. Unter *Sender* lassen sich dafür
  Muster eintragen, eines je Zeile.

- Aussortiert wird nur in der Anzeige. Die gemeldeten Titel bleiben
  vollständig gespeichert, deshalb wirkt beides auch auf Aufnahmen, die
  schon vorhanden sind.

- Bei moderiertem Liveprogramm melden die Sender keine Lieder. Eine solche
  Aufnahme zeigt jetzt einen Hinweis statt einer Liste aus Senderkennungen.

- Datenbank auf Stand 6 (neue Spalte für die Muster). Zeitpläne,
  Aufnahmen und Titel bleiben beim Update erhalten.

## Version 0.7.3

- **Zeitumstellung.** Aufnahmen über die Nacht der Umstellung hinweg waren
  eine Stunde zu kurz. Ein Zeitplan von 01:30 bis 03:30 bedeutete immer
  120 Minuten; Ende Oktober sind es aber 180, Ende März 60. Ende Oktober
  fehlte dadurch die letzte Stunde, Ende März griff ein Wächter, und die
  Aufnahme erschien in der Bibliothek als „abgebrochen", obwohl sie
  vollständig war.

  Gerechnet wird jetzt durchgehend mit Zeitpunkten samt Zeitzone. Ist ein
  Zeitplan über die **Endzeit** erfasst, ist die Uhrzeit des Endes
  maßgeblich — die Aufnahme läuft dann eben 60 oder 180 Minuten. Ist er
  über die **Dauer** erfasst, bleibt die Dauer gemeint: vier Stunden
  Aufnahme sind vier Stunden, auch wenn die Uhr dazwischen springt.

- Ein Stopp zur geplanten Endzeit wird nicht mehr als Abbruch vermerkt.

- Die Startzeiten waren nie betroffen: ein Zeitplan um 20:00 lief immer um
  20:00 Ortszeit. In der Umstellungsnacht selbst wandert eine Startzeit
  zwischen 02:00 und 02:59 Ende März um eine Stunde nach hinten, und Ende
  Oktober wird sie nur beim ersten Durchlauf dieser Stunde ausgelöst.

## Version 0.7.2

- Der Vorgabewert für `output_dir` lautet jetzt `/media/radio` statt eines
  Ordners, der nach der Musiksammlung des Entwicklers benannt war.

  **Bestehende Installationen sind nicht betroffen:** Home Assistant
  speichert die eingestellten Optionen und behält sie beim Update. Nur
  Neuinstallationen bekommen den neuen Vorgabewert. Wer den Zielordner
  ändern möchte, tut das in den Add-on-Optionen.

## Version 0.7.1

- Jede Aufnahme baute gegen Ende überflüssig neu auf: Server schicken beim
  Verbinden einige Sekunden am Stück, dadurch ist ffmpeg mit seiner
  Spielzeit früher durch als die Uhr. Das galt als Abbruch und löste einen
  Verbindungsversuch mit 15 Sekunden Pause aus. Jetzt zählt die erreichte
  Spielzeit.

## Version 0.7.0

- Gemeldete Titel werden während der Aufnahme mitgeschrieben und in der
  Bibliothek angezeigt, samt ihrer Stelle in der Datei
- Eigenes Symbol und Logo
- Dieser Änderungsverlauf, den Home Assistant beim Update anzeigt
- `startup`, `boot` und `ingress_port` aus der Konfiguration entfernt, sie
  standen auf den ohnehin geltenden Vorgaben

## Version 0.6.0

- Titelerkennung je Sender prüfbar (Knopf 🎵 in der Senderliste)
- Grundlage für das spätere Zerlegen von Aufnahmen in Einzeltitel

## Version 0.5.0

- Der Zielordner wird beim Start nach Aufnahmen durchsucht, die noch nicht
  in der Bibliothek stehen; solche Einträge sind als **gefunden**
  gekennzeichnet
- Knopf **Zielordner durchsuchen** für einen erneuten Durchlauf
- Spieldauer gefundener Aufnahmen wird über `ffprobe` ermittelt
- Größenangaben ab einem Terabyte waren um den Faktor 1024 zu hoch; ein
  Netzlaufwerk mit 7,2 TB wurde als „7346,3 TB" angezeigt
- Ergebnis jeder Stream-Prüfung steht jetzt auch im Protokoll
- Ungeprüfte Sender heißen „noch nicht geprüft" statt „?"
- Arbeitsordner wird mehrfach zu räumen versucht und gemeldet, wenn er
  liegenbleibt

## Version 0.4.0

- Beliebig viele Sender, verwaltet in der Datenbank statt fest im Code
- Sendersuche über radio-browser.info
- Codec und Bitrate werden aus dem Stream ermittelt, die Dateiendung richtet
  sich danach
- Zeitpläne wahlweise über Dauer oder Endzeit, mit Vor- und Nachlauf
- Bibliothek mit Abspielen, Herunterladen und Löschen
- Oberfläche auf drei Seiten aufgeteilt
- Eingaben außerhalb des zulässigen Bereichs werden abgelehnt statt
  stillschweigend gekürzt

Bestehende Zeitpläne und Aufnahmen werden beim Update übernommen; der bisher
fest eingebaute Sender wird als erster Eintrag angelegt.

## Version 0.3.1

- Platzbedarf wird vor dem Start geprüft, inklusive des doppelten Bedarfs
  beim Zusammenfügen auf einem gemeinsamen Datenträger
- Platzüberwachung während langer Aufnahmen mit geordnetem Stopp
- Speicherübersicht in der Oberfläche mit Reichweite in Stunden
- neue Optionen `min_free_mb` und `work_dir`

## Version 0.3.0

- Zeitpläne und Aufnahmen in SQLite statt JSON-Dateien
- Angefangene Aufnahmen überstehen einen Neustart des Add-ons
- Fehlerursachen werden in der Oberfläche angezeigt
- Zeitzone wird ausdrücklich gesetzt und ist nachprüfbar
- Zeitpläne pausierbar, nächster Lauf wird angezeigt
- Übersicht der letzten Aufnahmen
- Startzeit und Wochentage werden geprüft statt blind übernommen
- Code in Module aufgeteilt, Rauchtest ergänzt
