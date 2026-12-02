# -*- coding: utf-8 -*-
"""Profile ohne fsync je Datei, wo Purelapse sie massenhaft im Hintergrund
schreibt: weiter atomar (nie eine halbe Datei), aber ohne bei jeder Datei
auf die Platte zu warten. Die Oberflaeche sichert weiter sofort."""
import os, sys, threading, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

o = os.path.join(ARBEIT, "schreiben"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
gezaehlt = []
echt = os.fsync
os.fsync = lambda fd: gezaehlt.append(fd) or echt(fd)
f = os.path.join(o, "a.pp3")
pe.datei_atomar(f, "eins")
pruef(len(gezaehlt) == 1 and open(f).read() == "eins", "normal: gesichert mit fsync")
gezaehlt.clear()
with pe.ohne_fsync():
    for i in range(20):
        pe.datei_atomar(f, f"x{i}")
    pruef(gezaehlt == [] and open(f).read() == "x19", "im Block: ohne fsync, Inhalt stimmt")
    neben = []
    th = threading.Thread(target=lambda: (pe.datei_atomar(f + ".b", "b"), neben.append(len(gezaehlt))))
    th.start(); th.join()
    pruef(neben == [1], "ein anderer Faden sichert weiter (Oberflaeche)")
    with pe.ohne_fsync():
        pass
    gezaehlt.clear()
    pe.datei_atomar(f, "y")
    pruef(gezaehlt == [], "verschachtelt: der äußere Block gilt weiter")
pe.datei_atomar(f, "z")
pruef(len(gezaehlt) == 1, "nach dem Block wieder mit fsync")
pruef(not [n for n in os.listdir(o) if n.startswith(".purelapse_")], "keine Reste von Nachbardateien")
try:
    with pe.ohne_fsync():
        raise ValueError
except ValueError:
    pass
gezaehlt.clear(); pe.datei_atomar(f, "w")
pruef(len(gezaehlt) == 1, "nach einem Fehler im Block wieder mit fsync")
os.fsync = echt

src = open(pm.__file__, encoding="utf-8").read()
lauf = src.split("class Worker(QtCore.QThread):")[1].split("    def _run(self):")[0]
pruef("with ohne_fsync():" in lauf and "self._run()" in lauf, "der Hintergrundlauf schreibt ohne fsync")
verteilen = src.split("    def _prepare_keyframe_profiles")[1].split("\n    def ")[0]
pruef("self._fortschritt(titel" in verteilen and verteilen.count("schreiben(i, new_arp)") == 3,
      "beim Verteilen der Keyframes läuft der Fortschritt")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
