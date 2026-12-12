# -*- coding: utf-8 -*-
"""
Das Protokoll jedes Laufs liegt als Datei neben dem Video.

Im Fenster steht es nur, solange Purelapse laeuft. Nach einem Lauf von
einer halben Stunde will man aber noch wissen, was passiert ist - und
bei einem Fehler soll man es weiterreichen koennen.
"""
import os, sys, io, datetime, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_main as pm


class _Fenster:
    """Nur so viel vom Hauptfenster, wie das Protokoll braucht."""
    _protokoll_sichern = pm.MainWindow._protokoll_sichern
    _protokoll_kuerzen = pm.MainWindow._protokoll_kuerzen

    def __init__(self, ordner):
        self.target_dir = ordner


print("=== 1. Schreiben ===")
o = os.path.join(ARBEIT, "protokoll")
shutil.rmtree(o, ignore_errors=True)
os.makedirs(o)
f = _Fenster(o)
wann = datetime.datetime(2026, 12, 12, 17, 54, 14)
f._protokoll_sichern(wann, "> Driftkorrektur: 95 von 95 Abgleichen")
f._protokoll_sichern(wann, "Zweite Zeile mit Umlauten: größte Berichtigung")

pfad = pm.pl_datei(o, pm.LAUF_PROTOKOLL)
pruef(os.path.exists(pfad), f"die Protokolldatei entsteht nicht: {pfad}")
inhalt = io.open(pfad, encoding="utf-8").read()
pruef("12.12. 17:54:14  > Driftkorrektur: 95 von 95 Abgleichen" in inhalt,
      f"die Zeile steht nicht mit Zeitstempel drin:\n{inhalt}")
pruef("größte Berichtigung" in inhalt, "Umlaute ueberleben das Schreiben nicht")
pruef(inhalt.count("\n") == 2, f"es sind nicht zwei Zeilen: {inhalt!r}")
pruef(pm.PL_ORDNER in pfad,
      "das Protokoll gehoert in den Purelapse-Ordner, neben das Video")

# Mehrzeilige Meldungen - etwa der fertige Pfad - bekommen jede Zeile
# ihren Zeitstempel, sonst laesst sich spaeter nichts zuordnen.
f._protokoll_sichern(wann, "Zeile A\nZeile B\nZeile C")
inhalt = io.open(pfad, encoding="utf-8").read()
pruef(inhalt.count("12.12. 17:54:14") == 5,
      f"nicht jede Zeile hat einen Zeitstempel: {inhalt.count('12.12. 17:54:14')}")

print("\n=== 2. Nichts davon darf stoeren ===")
# Ohne Ordner, mit falschem Ordner, bei einer Schreibsperre: immer still.
_Fenster("")._protokoll_sichern(wann, "x")
_Fenster("/gibt/es/nicht")._protokoll_sichern(wann, "x")
pruef(True, "ohne gueltigen Ordner darf nichts fliegen")
gesperrt = os.path.join(ARBEIT, "gesperrt")
shutil.rmtree(gesperrt, ignore_errors=True)
os.makedirs(gesperrt)
try:
    os.chmod(gesperrt, 0o500)
    _Fenster(gesperrt)._protokoll_sichern(wann, "x")
    pruef(True, "eine Schreibsperre darf keinen Fehler ausloesen")
finally:
    os.chmod(gesperrt, 0o700)
    shutil.rmtree(gesperrt, ignore_errors=True)

print("\n=== 3. Kuerzen ===")
lang = os.path.join(o, "lang.log")
with io.open(lang, "w", encoding="utf-8") as fh:
    for i in range(1000):
        fh.write(f"Zeile {i}\n")
pm.MainWindow._protokoll_kuerzen(lang)
nach = io.open(lang, encoding="utf-8").read().splitlines()
pruef(nach[0].startswith("--- gekürzt am"),
      f"der Hinweis aufs Kuerzen fehlt: {nach[0]!r}")
pruef("500 ältere Zeilen entfernt" in nach[0],
      f"die Zahl der entfernten Zeilen stimmt nicht: {nach[0]!r}")
pruef(nach[1] == "Zeile 500", f"es bleibt die falsche Haelfte: {nach[1]!r}")
pruef(nach[-1] == "Zeile 999", "das Ende muss stehen bleiben")
pruef(len(nach) == 501, f"falsche Zeilenzahl nach dem Kuerzen: {len(nach)}")

print("\n=== 4. Der Knopf 'Zurücksetzen' raeumt es mit weg ===")
pruef(pm.LAUF_PROTOKOLL in pm.PROTOKOLLE,
      "das Laufprotokoll steht nicht in PROTOKOLLE - der Knopf findet es nicht")
pruef(pm.LAUF_PROTOKOLL.endswith(".log"),
      "unter 'Protokolle und Messdaten (CSV, LOG)' gehoert eine .log-Datei")
quelle = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
pruef("for name in PROTOKOLLE:" in quelle,
      "der Zuruecksetzen-Dialog geht PROTOKOLLE nicht durch")
pruef("self._protokoll_sichern(wann, msg)" in quelle,
      "das Protokoll wird nirgends mitgeschrieben")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
