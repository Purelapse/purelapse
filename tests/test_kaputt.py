# -*- coding: utf-8 -*-
"""Kaputte, leere und fehlende Bilddateien beenden keinen Lauf.

OpenCV 5 bricht bei einem leeren Puffer mit einer Zusicherung ab
("!buf.empty()"), wo OpenCV 4 noch None lieferte. Purelapse liest deshalb
jede Bilddatei ueber bild_roh/bild_dekodieren und ueberspringt, was sich
nicht lesen laesst."""
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

o = os.path.join(ARBEIT, "kaputt"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
gut = os.path.join(o, "gut.jpg")
cv2.imwrite(gut, np.full((40, 60, 3), 128, np.uint8))
leer = os.path.join(o, "leer.jpg"); open(leer, 'wb').close()
muell = os.path.join(o, "muell.jpg"); open(muell, 'wb').write(b"keine Bilddatei")
fehlt = os.path.join(o, "gibtsnicht.jpg")

print("=== Bytes einer Datei ===")
pruef(pm.bild_roh(gut) is not None and pm.bild_roh(gut).size > 100, "gute Datei: Bytes da")
pruef(pm.bild_roh(leer) is None, "leere Datei: None statt leerer Puffer")
pruef(pm.bild_roh(fehlt) is None, "fehlende Datei: None statt Ausnahme")
pruef(pm.bild_roh(o) is None, "ein Ordner statt einer Datei: None")

print("=== Dekodieren ===")
pruef(pm.bild_dekodieren(None) is None and pm.bild_dekodieren(b"") is None,
      "nichts hinein, nichts heraus")
pruef(pm.bild_dekodieren(np.frombuffer(b"", np.uint8)) is None, "leeres Array: None")
pruef(pm.bild_dekodieren(b"keine Bilddatei") is None, "Muell: None statt Ausnahme")
pruef(pm.bild_dekodieren(open(gut, 'rb').read()).shape == (40, 60, 3), "Bytes eines Bildes")

print("=== Datei lesen ===")
pruef(pm.bild_datei_lesen(gut).shape == (40, 60, 3), "gute Datei")
for name, pfad in (("leer", leer), ("Muell", muell), ("fehlend", fehlt)):
    try:
        pruef(pm.bild_datei_lesen(pfad) is None, f"{name}: None")
    except Exception as e:
        pruef(False, f"{name}: Ausnahme {type(e).__name__}")

print("=== Messung und Bildleiste ueberspringen sie ===")
for name, pfad in (("leer", leer), ("Muell", muell)):
    try:
        pruef(pm.get_brightness_jpg(pfad) is None, f"Helligkeit {name}: None")
    except Exception as e:
        pruef(False, f"Helligkeit {name}: Ausnahme {type(e).__name__}")
pruef(pm.get_brightness_jpg(gut) is not None, "Helligkeit der guten Datei")
try:
    pruef(pm.bild_fuer_kachel(leer) is None, "Kachel aus leerer Datei: None")
except Exception as e:
    pruef(False, f"Kachel aus leerer Datei: Ausnahme {type(e).__name__}")
pruef(pm.bild_lesen(leer) is None and pm.bild_lesen(gut) is not None,
      "bild_lesen: leer None, gut gelesen")
pruef(pm.load_preview_image(leer) is None, "Vorschau aus leerer Datei: None")

print("=== Im Quelltext ===")
src = open(pm.__file__, encoding="utf-8").read()
kern = src.split("def bild_dekodieren")[1].split("\ndef ", 1)[0]
pruef(src.count("cv2.imdecode(") == 1 and "cv2.imdecode(roh, flags)" in kern,
      "cv2.imdecode wird nur noch an einer Stelle aufgerufen")
pruef("except cv2.error" in kern, "auch eine Zusicherung von OpenCV wird abgefangen")
mess = src.split("luma_vals, b_vals, g_vals, r_vals, valid_files")[1].split("if not entflackern")[0]
pruef("unlesbar.append(f)" in mess and "aussen vor" in mess,
      "die Messung benennt uebersprungene Dateien im Protokoll")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
