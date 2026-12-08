# -*- coding: utf-8 -*-
"""Was mit der Bildanzahl waechst, darf die Oberflaeche nicht ausbremsen.

Drei Stellen: die Frage nach dem Keyframe-Stern (wurde bei jedem Klick
fuer jedes Bild neu aus den Dateien beantwortet), das Aufraeumen des
Mülleinsammlers (ein voller Durchgang kostet bei langen Serien hunderte
Millisekunden) und das Skalieren der Vorschaubilder beim Verbreitern der
Bildleiste (tausend Bilder, von denen man ein Dutzend sieht)."""
import os, sys, time, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_engines as pe

print("=== Keyframe-Stern wird gemerkt ===")
o = os.path.join(ARBEIT, "flott"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
bild = os.path.join(o, "IMG_0001.NEF")
open(bild, 'wb').write(b"roh")
xmp = bild + ".xmp"
open(xmp, 'w').write('<x><xmp:Rating>5</xmp:Rating></x>')
pe._KF_SPEICHER.clear()
pruef(pe.check_is_keyframe(bild + ".pp3") is True, "Stern wird erkannt")
pruef(len(pe._KF_SPEICHER) == 1, "und gemerkt")
# Zweite Frage ohne Lesen: Datei unlesbar machen, Antwort muss stehen
os.chmod(xmp, 0o000)
try:
    pruef(pe.check_is_keyframe(bild + ".pp3") is True,
          "zweite Frage kommt aus dem Gedaechtnis, ohne die Datei zu lesen")
finally:
    os.chmod(xmp, 0o644)
# Aendert sich die Datei, wird neu gelesen
time.sleep(0.01)
open(xmp, 'w').write('<x><xmp:Rating>0</xmp:Rating></x>')
pruef(pe.check_is_keyframe(bild + ".pp3") is False,
      "geaenderte Datei wird neu gelesen")
# Auch eine neu hinzugekommene Datei faellt auf
zweites = os.path.join(o, "IMG_0002.NEF")
open(zweites, "wb").write(b"roh")
pruef(pe.check_is_keyframe(zweites + ".pp3") is False, "ohne Stern: nein")
open(zweites + ".xmp", 'w').write('<x><xmp:Rating>5</xmp:Rating></x>')
pruef(pe.check_is_keyframe(zweites + ".pp3") is True,
      "neue Begleitdatei faellt auf")
# Schnell genug: tausend Fragen zur selben Datei
t0 = time.perf_counter()
for _ in range(1000):
    pe.check_is_keyframe(bild + ".pp3")
dauer = time.perf_counter() - t0
pruef(dauer < 1.0, f"1000 Fragen in {dauer*1000:.0f} ms")
quelle_e = open(pe.__file__, encoding='utf-8').read()
pruef("_KF_SPEICHER" in quelle_e and "st_mtime_ns" in quelle_e,
      "gemerkt wird mit Zeit und Groesse der Dateien")

print("=== Aufraeumen stockt nicht ===")
src = open(pm.__file__, encoding='utf-8').read()
teil = src.split("    def _muell_runde_laufen")[1].split("\n    def ")[0]
pruef("gc.collect(0)" in teil and "gc.collect()" in teil,
      "junge Generation oft, alles selten")
pruef("% 30" in teil, "einmal je Minute vollstaendig (30 x 2 s)")
takt = src.split("    def _muell_einsammeln")[1].split("\n    def ")[0]
pruef("timeout.connect(self._muell_runde_laufen)" in takt,
      "der Zeitgeber ruft die Runde, nicht mehr gc.collect selbst")

print("=== Nur sichtbare Kacheln werden skaliert ===")
rt = src.split("    def _resize_tile")[1].split("\n    def ")[0]
pruef("def _resize_tile(self, eintrag, breite, bild=True)" in src,
      "_resize_tile kennt den Schalter")
pruef("if qimg is not None and bild:" in rt, "ohne bild kein Skalieren")
pruef("eintrag['breite'] = breite if (bild or qimg is None) else None" in rt,
      "was ausgelassen wurde, wird vermerkt")
rl = src.split("    def _relayout_gallery")[1].split("\n    def ")[0]
pruef("bild=(von <= i <= bis)" in rl, "beim Verbreitern nur das Sichtfenster")
pruef("setUpdatesEnabled(False)" in rl and "finally:" in rl,
      "und das Zeichnen ruht so lange")
kf = src.split("    def _kachel_fenster")[1].split("\n    def ")[0]
pruef("eintrag.get('breite') != breite" in kf,
      "beim Rollen wird das Ausgelassene nachgeholt")
# Eine Kachel kann ein Bild haben und trotzdem keines zeigen - wenn eine
# Breitenaenderung sie uebersprungen hat oder ihr Bild freigegeben wurde.
# Frueher half dagegen nur, die Bildleiste breiter zu ziehen: Hoch- und
# Runterrollen aenderte nichts, weil in der Buchfuehrung "fertig" stand.
pruef("_kachel_zeigt_nichts(eintrag)" in kf,
      "sichtbare Kacheln ohne Bild werden nicht nachgezeichnet")
frei = src.split("    def _kachel_freigeben")[1].split("\n    def ")[0]
pruef("eintrag['breite'] = None" in frei,
      "eine freigegebene Kachel gilt weiterhin als gezeichnet")
pruef(rl.index("doItemsLayout()") < rl.index("self._kachel_fenster()"),
      "das Sichtfenster wird gefragt, bevor die Kacheln neu angeordnet sind")
pruef("horizontalScrollBar().valueChanged" in src,
      "nur der senkrechte Rollbalken meldet eine Bewegung")
pruef("_fenster_bereich" in src.split("    def _kamerabilder_zurueck")[1].split("\n    def ")[0],
      "auch die Rueckkehr zum Kamerabild skaliert nur Sichtbares")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
