# -*- coding: utf-8 -*-
"""Deutsche Anzeigetexte tragen Umlaute - kein ae/oe/ue/ss als Ersatz.

Betroffen sind die Texte, die der Benutzer zu sehen bekommt: Protokoll,
Hilfetexte an den Reglern, Meldungsfenster, Beschriftungen. Nicht
betroffen sind Kommentare, Docstrings, Namen im Quelltext, Spalten der
Datenbank und die englischen Fassungen.

Die Liste der Woerter steht in tests/umlaute.py. Eine Regel ginge nicht:
"ss" ist in "dass" richtig und in "Weissabgleich" falsch.
"""
import os, sys, ast, re
HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
sys.path.insert(0, os.path.dirname(HIER))
from umlaute import ERSATZ, ersetze, anzeigetexte

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

WURZEL = os.path.dirname(HIER)
DATEIEN = ("purelapse_main.py", "purelapse_texte.py", "purelapse_engines.py",
           "purelapse_design.py")
WORT = re.compile(r"[A-Za-zÄÖÜäöüß]+")


# Welche Zeichenketten in der Oberflaeche landen, entscheidet
# anzeigetexte() in umlaute.py - dieselbe Stelle, aus der auch das
# Werkzeug liest. Zwei getrennte Regelwerke hatten wir schon: Der
# Wandler fasste die einwortige Beschriftung "Zuruecksetzen" nicht an,
# und diese Reihe sah sie ebenso wenig.


# ---------------------------------------------------------------- 1. Die Liste
pruef(len(ERSATZ) > 150, f"Die Wortliste ist zu kurz: {len(ERSATZ)} Eintraege")
for falsch, richtig in ERSATZ.items():
    pruef(falsch == falsch.lower(), f"Eintrag nicht kleingeschrieben: {falsch}")
    pruef(falsch != richtig, f"Eintrag aendert nichts: {falsch}")
    pruef(re.search(r'[äöüß]', richtig) is not None,
          f"Ersatz ohne Umlaut: {falsch} -> {richtig}")
    # "ss" darf im Ersatz stehen - "laesst" wird "lässt", nicht "läßt".
    pruef(not re.search(r'ae|oe|ue', richtig),
          f"Ersatz traegt noch ae/oe/ue: {falsch} -> {richtig}")

# Grossschreibung wird uebernommen, Unbekanntes bleibt stehen
pruef(ersetze("Fuer dich") == "Für dich", "Grossschreibung geht verloren")
pruef(ersetze("fuer dich") == "für dich", "Kleinschreibung geht verloren")
pruef(ersetze("Das Wasser muss fliessen") == "Das Wasser muss fliessen",
      "Unbekanntes Wort wurde veraendert")
pruef(ersetze("dass und Fluss") == "dass und Fluss",
      "Richtiges ss wurde zu ss gemacht")
pruef(ersetze("aktuell und Quelle") == "aktuell und Quelle",
      "Richtiges ue wurde angefasst")
# Im Quelltext steht vor dem Wort oft ein Steuerzeichen: "\\nFuers" ist
# Backslash, n, F, u, e, r, s. Ohne Trennung hiesse das Wort "nFuers".
pruef(ersetze("\\nFuers Telefon") == "\\nFürs Telefon",
      "Wort hinter \\n wird nicht erkannt")
pruef(ersetze("\\tDaemmerung") == "\\tDämmerung",
      "Wort hinter \\t wird nicht erkannt")

# ------------------------------------------------- 2. Die Texte im Programm
gefunden = []
gesamt = 0
for name in DATEIEN:
    pfad = os.path.join(WURZEL, name)
    if not os.path.exists(pfad):
        continue
    for zeile, s, _k in anzeigetexte(pfad):
        gesamt += 1
        for w in WORT.findall(s):
            if w.lower() in ERSATZ:
                gefunden.append((name, zeile, w, s.replace('\n', ' ')[:70]))

pruef(gesamt > 2000, f"Zu wenige Anzeigetexte gefunden ({gesamt}) - "
                    "pruefe den Filter, sonst prueft diese Reihe nichts")
pruef(not gefunden,
      f"{len(gefunden)} deutsche Anzeigetexte ohne Umlaut, z. B.: "
      + "; ".join(f"{d}:{z} '{w}'" for d, z, w, _ in gefunden[:6]))

# Jeder einzelne Fund als eigene Meldung, damit man sie abarbeiten kann
for d, z, w, s in gefunden[:40]:
    pruef(False, f"{d}:{z}  '{w}'  in: {s}")

# ------------------------------------- 3. Die Umlaute kommen wirklich an
# Gegenprobe: Es gibt genug deutsche Texte MIT Umlaut - sonst stimmt
# der Filter nicht und die Reihe ginge nur zufaellig durch.
mit = 0
for name in DATEIEN:
    pfad = os.path.join(WURZEL, name)
    if not os.path.exists(pfad):
        continue
    for zeile, s, _k in anzeigetexte(pfad):
        if re.search(r'[äöüß]', s):
            mit += 1
pruef(mit > 300, f"Nur {mit} Anzeigetexte tragen Umlaute - der Filter "
                 "erfasst die deutschen Texte offenbar nicht")

print(f"{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
