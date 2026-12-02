# -*- coding: utf-8 -*-
"""Reihenfolge nach Aufnahmezeit statt nach Dateinamen.

Dateinamen tragen oft nur die Uhrzeit ("08-24-45.jpg"). Liegen mehrere
Tage zusammen, reiht die alphabetische Ordnung sie nach Tageszeit auf -
das Video spraenge zwischen den Tagen hin und her. Und mit Unterordnern
duerfen die Zwischenbilder nicht alle in einen flachen Ordner, sonst
ueberschreiben sich die gleichnamigen Bilder verschiedener Tage."""
import os, sys, shutil, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

def z(tag, h, m, s=0):
    return datetime.datetime(2019, 9, tag, h, m, s)

print("=== Reihenfolge aus den Aufnahmezeiten ===")
pruef(pm.reihenfolge_nach_zeit([z(15, 8, 0), z(15, 8, 1), z(15, 8, 2)]) is None,
      "schon richtig: nichts umstellen")
pruef(pm.reihenfolge_nach_zeit([]) is None, "leere Liste")
# Zwei Tage, Namen nur mit Uhrzeit: 08-00 Tag1, 08-00 Tag2, 09-00 Tag1 ...
gemischt = [z(15, 8, 0), z(16, 8, 0), z(15, 9, 0), z(16, 9, 0)]
pruef(pm.reihenfolge_nach_zeit(gemischt) == [0, 2, 1, 3],
      f"zwei Tage entflochten: {pm.reihenfolge_nach_zeit(gemischt)}")
pruef(pm.reihenfolge_nach_zeit([z(15, 8, 0), None, z(15, 9, 0)]) is None,
      "fehlt eine Zeit, bleibt alles wie es ist")
pruef(pm.reihenfolge_nach_zeit([z(15, 8, 0), z(15, 8, 0)]) is None,
      "gleiche Zeiten: bisherige Reihenfolge bleibt")
pruef(pm.reihenfolge_nach_zeit([z(16, 8, 0), z(15, 8, 0), z(15, 8, 0)]) is None,
      "zwei Kameras in zwei Ordnern: gleiche Sekunde, also Finger weg")
pruef(pm.reihenfolge_nach_zeit([z(16, 8, 0), z(15, 8, 0), z(15, 8, 1)]) == [1, 2, 0],
      "sind alle Zeiten verschieden, wird sortiert")
rueck = pm.reihenfolge_nach_zeit([z(15, 9, 0), z(15, 8, 0)])
pruef(rueck == [1, 0], f"verkehrt herum wird gedreht: {rueck}")

print("=== Aufnahmedaten wandern mit ===")
exif = {'times': [z(15, 8, 0), z(16, 8, 0), z(15, 8, 30)],
        'ev': [10.0, 20.0, 30.0], 'daten': {'x': 1}}
neu = pm.exif_umordnen(exif, [0, 2, 1])
pruef(neu['times'] == [z(15, 8, 0), z(15, 8, 30), z(16, 8, 0)], "Zeiten umgeordnet")
pruef(neu['ev'] == [10.0, 30.0, 20.0], "Belichtungswerte bleiben bei ihrem Bild")
pruef(neu['daten'] == {'x': 1}, "die gelesenen Rohdaten bleiben")
pruef(neu['interval'][1] == 1800.0 and neu['interval'][0] == 1800.0,
      f"Abstaende neu gerechnet: {neu['interval'][:2]}")
pruef(neu['interval'][2] == 84600.0,
      f"Tageswechsel als grosser Abstand: {neu['interval'][2]}")
import math
pruef(math.isnan(pm.intervalle([z(15, 8, 0), None])[1]), "ohne Zeit kein Abstand")

print("=== Die Bildleiste stellt um und sagt es ===")
src = open(pm.__file__, encoding='utf-8').read()
lauf = src.split("class GalleryWorker")[1].split("class Worker(")[0]
pruef("folge = reihenfolge_nach_zeit(exif['times'])" in lauf
      and "sterne = [sterne[i] for i in folge]" in lauf,
      "die Bildleiste sortiert um - samt Keyframe-Sternen")
pruef(lauf.index("folge = reihenfolge_nach_zeit") < lauf.index("self.curves_ready.emit"),
      "umgestellt wird vor den Kurven, sonst passen Zeiten und Bilder nicht zusammen")
pruef(lauf.index("folge = reihenfolge_nach_zeit") < lauf.index("tasks = [[f, self.roi_rel"),
      "und vor den Kacheln, damit die Bildleiste gleich richtig steht")
pruef("self.reihenfolge.emit" in lauf, "die neue Reihenfolge geht ans Fenster")
fenster = src.split("    def _on_reihenfolge")[1].split("\n    def ")[0]
pruef("self._jpg_files = list(jpg)" in fenster and "self._nef_files = list(nef)" in fenster,
      "das Fenster uebernimmt sie - davon lebt der spaetere Lauf")
pruef("Aufnahmezeit" in fenster and "capture time" in fenster,
      "und sagt es im Protokoll, deutsch wie englisch")

print("=== Zwischenbilder behalten ihren Unterordner ===")
jpg = src.split("    def _run_jpg")[1].split("\n    def ")[0]
pruef('kennung_datei(out_dir, datei_stamm(f), ".jpg")' in jpg
      and "os.path.basename(f))" not in jpg.split("def speichern")[1].split("\n\n")[0],
      "der JPG-Ablauf legt ueber die Kennung ab, nicht ueber den Dateinamen")
o = os.path.join(ARBEIT, "kennung"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
ziel = pm.kennung_datei(o, "2019-09-15/08-24-45", ".jpg")
ziel2 = pm.kennung_datei(o, "2019-09-16/08-24-45", ".jpg")
open(ziel, 'w').write("a"); open(ziel2, 'w').write("b")
pruef(os.path.isdir(os.path.join(o, "2019-09-15")) and open(ziel).read() == "a"
      and open(ziel2).read() == "b",
      "gleiche Namen aus zwei Tagen liegen in getrennten Ordnern")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
