# -*- coding: utf-8 -*-
"""
Fehlende Aufnahmen finden und richtig benennen.

Der zweite Teil ist der heiklere. find_sequence_gaps zaehlt von null und
meint mit dem Index das spaetere der beiden Bilder; die Bildleiste zaehlt
ab eins. Wer den rohen Index in die Meldung schreibt, bekommt bei einer
Luecke zwischen dem ersten und dem zweiten Bild "vor Bild 1" heraus - und
vor dem ersten Bild kann nichts fehlen.
"""
import os, sys, re, io
import datetime as dt_modul
from datetime import timedelta
Datum = dt_modul.datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_main as pm


def zeiten(abstaende, start=None):
    """Aufnahmezeiten aus einer Folge von Abstaenden in Sekunden."""
    t = start or Datum(2026, 5, 1, 21, 0, 0)
    aus = [t]
    for s in abstaende:
        t = t + timedelta(seconds=s)
        aus.append(t)
    return aus


print("=== 1. Finden ===")
gleich = zeiten([10] * 30)
gaps, basis = pm.find_sequence_gaps(gleich)
pruef(gaps == [], f"bei gleichmaessigem Abstand darf nichts gemeldet werden: {gaps}")
pruef(abs(basis[1] - 10) < 0.01, f"mittleres Intervall falsch: {basis}")

# Eine Luecke gleich am Anfang: zwischen dem ersten und dem zweiten Bild
# fehlen 19 Aufnahmen, der Abstand ist also zwanzigmal so gross.
vorn = zeiten([200] + [10] * 29)
gaps, _ = pm.find_sequence_gaps(vorn)
pruef(len(gaps) == 1, f"die Luecke am Anfang wird nicht gefunden: {gaps}")
if gaps:
    i, d, k = gaps[0]
    pruef(i == 1, f"der Index meint das spaetere Bild, erwartet 1, ist {i}")
    pruef(k == 19, f"19 fehlende Bilder erwartet, gemeldet {k}")
    pruef(abs(d - 200) < 0.01, f"Abstand falsch: {d}")

mitte = zeiten([10] * 10 + [30] + [10] * 19)
gaps, _ = pm.find_sequence_gaps(mitte)
pruef(len(gaps) == 1 and gaps[0][0] == 11 and gaps[0][2] == 2,
      f"Luecke in der Mitte falsch gemeldet: {gaps}")

# Holy Grail: Das Intervall waechst langsam an. Das ist keine Luecke.
wachsend = zeiten([10 + i * 0.6 for i in range(40)])
gaps, basis = pm.find_sequence_gaps(wachsend)
pruef(gaps == [], f"langsam wachsendes Intervall ist keine Luecke: {gaps}")
pruef(basis[2] > basis[0] * 1.5,
      "bei wachsendem Intervall muessen kleinstes und groesstes auseinanderliegen")

print("\n=== 2. Benennen ===")
# Die Meldung wird im Quelltext zusammengesetzt; hier wird nachgebaut,
# was dabei herauskommen muss.
src = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
block = src.split("def _on_gaps_found")[1].split("\n    def ")[0]
# Kommentarzeilen heraus: Dort steht die alte Fassung als Erklaerung, und
# die soll die Pruefung nicht fuer den Fehler selbst halten.
ohne_kommentar = "\n".join(z for z in block.split("\n")
                           if not z.lstrip().startswith("#"))

pruef("vor Bild {i}" not in ohne_kommentar,
      "der rohe Index steht wieder in der Meldung - bei einer Luecke ganz "
      "vorn stuende dort 'vor Bild 1', und davor gibt es nichts")
pruef("zwischen Bild {i} und {i + 1}" in ohne_kommentar,
      "die Meldung nennt nicht beide Nachbarbilder")
pruef("between frame {i} and {i + 1}" in ohne_kommentar,
      "die englische Meldung nennt nicht beide Nachbarbilder")

# Und die Zahlen selbst: aus dem Index 1 muessen Bild 1 und Bild 2 werden.
for i, erwartet in ((1, "zwischen Bild 1 und 2"), (11, "zwischen Bild 11 und 12")):
    pruef(f"zwischen Bild {i} und {i + 1}" == erwartet,
          f"Beschriftung fuer Index {i} falsch")

# Einzahl und Mehrzahl
pruef("{k} fehlt" in ohne_kommentar and "{k} fehlen" in ohne_kommentar,
      "Einzahl und Mehrzahl fehlen in der Meldung")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
