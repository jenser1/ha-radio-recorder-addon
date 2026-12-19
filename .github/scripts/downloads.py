"""Download-Zahlen der Images von den Paketseiten lesen.

GitHub gibt die Zahl fuer ghcr.io ueber keine Schnittstelle heraus, auch
nicht mit Anmeldung. Sie steht nur auf der Paketseite unter "Total
downloads". Dieses Skript liest sie dort ab und legt je Paket eine kleine
JSON-Datei ab, aus der shields.io das Abzeichen in der README baut.

Aufruf:  python downloads.py ZIELORDNER PAKET [PAKET ...]
Besitzer und Repository kommen aus GITHUB_REPOSITORY (owner/repo).
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

# Die Zahl steht zweimal da: als Text (bei grossen Werten gekuerzt, "1.2k")
# und vollstaendig im title-Attribut. Genommen wird das Attribut, und nur
# direkt hinter der Beschriftung - so kann keine andere Zahl der Seite
# (Issues, Sterne) hineinrutschen.
_MUSTER = re.compile(
    r"Total downloads\s*</span>\s*<h3\b[^>]*\btitle=\"([\d,.]+)\"",
    re.IGNORECASE)


def lies_downloads(html):
    """Gibt die Download-Zahl einer Paketseite zurueck.

    Wirft ValueError, wenn sie nicht zu finden ist. Eine 0 als Ersatz wuerde
    das Abzeichen still auf null setzen; so bleibt der alte Wert stehen und
    der Lauf wird rot.
    """
    treffer = _MUSTER.search(html)
    if not treffer:
        raise ValueError("'Total downloads' nicht auf der Seite gefunden - "
                         "hat GitHub den Seitenaufbau geaendert?")
    return int(treffer.group(1).replace(",", "").replace(".", ""))


def hole_seite(besitzer, repo, paket):
    url = f"https://github.com/{besitzer}/{repo}/pkgs/container/{paket}"
    anfrage = urllib.request.Request(
        url, headers={"User-Agent": "radio-recorder-downloads"})
    with urllib.request.urlopen(anfrage, timeout=30) as antwort:
        return antwort.read().decode("utf-8", errors="replace")


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    ziel = Path(argv[1])
    pakete = argv[2:]
    besitzer, _, repo = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
    if not besitzer or not repo:
        print("GITHUB_REPOSITORY fehlt oder hat nicht die Form owner/repo")
        return 2

    # Erst alles lesen, dann schreiben: scheitert ein Paket, bleibt auch das
    # andere beim alten Stand, statt halb aktualisiert dazustehen.
    zahlen = {}
    for paket in pakete:
        zahlen[paket] = lies_downloads(hole_seite(besitzer, repo, paket))
        print(f"{paket}: {zahlen[paket]}")

    ziel.mkdir(parents=True, exist_ok=True)
    for paket, anzahl in zahlen.items():
        # newline="" - sonst schreibt Windows CRLF.
        with open(ziel / f"{paket}.json", "w", encoding="utf-8",
                  newline="") as datei:
            json.dump({"downloads": anzahl}, datei)
            datei.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
