# -*- coding: utf-8 -*-
"""Vergleichsvideo mit wandernder Grenze: links die Rohfassung, rechts
Purelapse, die Grenze faehrt weich zwischen 5 % und 95 % hin und her,
mit Linie und Beschriftung. Video B wird auf Groesse und Bildrate von A
gebracht; ein Abbruch hinterlaesst kein halbes Video."""
import os, sys, shutil, subprocess, threading, time, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import numpy as np, cv2
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

print("=== Lage der Grenze ===")
W, P = 1000, 8.0
pruef(pm.grenze_x(0, P, W) == 500, f"Start in der Mitte: {pm.grenze_x(0, P, W)}")
pruef(pm.grenze_x(P / 4, P, W) == 950, f"nach einem Viertel rechts, 5 % vor dem Rand: {pm.grenze_x(P / 4, P, W)}")
pruef(pm.grenze_x(3 * P / 4, P, W) == 50, f"nach drei Vierteln links: {pm.grenze_x(3 * P / 4, P, W)}")
pruef(pm.grenze_x(P, P, W) == 500, "nach einer Periode wieder in der Mitte")
lagen = [pm.grenze_x(i / 25.0, P, W) for i in range(25 * 20)]
pruef(min(lagen) == 50 and max(lagen) == 950, f"nie naeher als 5 % am Rand: {min(lagen)}..{max(lagen)}")
schritte = np.abs(np.diff(lagen))
pruef(schritte.max() <= math.ceil(math.pi * 900 / (P * 25)) + 1, f"kein Sprung: groesster Schritt {schritte.max()}")
pruef(schritte[49:51].max() <= 2 and schritte[0] >= 10,
      f"an den Umkehrpunkten langsam, in der Mitte schnell: {schritte[49:51]}, {schritte[0]}")
pruef(pm.grenze_x(P / 4, 0, W) in range(50, 951), "Periode 0 bricht nicht")

print("=== Ein Bild zusammensetzen ===")
h, w = 540, 960
a = np.full((h, w, 3), 40, np.uint8)
b = np.full((h, w, 3), 200, np.uint8)
x = 480
bild = pm.wander_bild(a, b, x)
pruef(bild.shape == a.shape and bild.dtype == np.uint8, "Groesse und Typ")
pruef((bild[h // 2, 100:x - 10] == 40).all(), "links die Rohfassung")
pruef((bild[h // 2, x + 10:w - 100] == 200).all(), "rechts Purelapse")
pruef((bild[:, x - 1:x + 1] == 255).all(), "helle Linie an der Grenze")
pruef(bild[h // 2, x + 2].max() < 200, "dunkler Saum neben der Linie")
pruef((a == 40).all() and (b == 200).all(), "die Eingangsbilder bleiben unberuehrt")
oben_links, oben_rechts = bild[10:60, 10:200], bild[10:60, w - 200:w - 10]
pruef(oben_links.max() == 255 and oben_links.min() < 40, "Beschriftung oben links (heller Text auf dunklem Kasten)")
pruef(oben_rechts.max() == 255 and oben_rechts.min() < 200, "Beschriftung oben rechts")
rand = pm.wander_bild(a, b, int(0.05 * w))
pruef((rand[10:60, 0:40] <= 40).all(), "Rohfassung zu schmal fuer den Text: keine Beschriftung links")
pruef(rand[10:60, w - 200:w - 10].max() == 255, "rechts weiter beschriftet")
ohne = pm.wander_bild(a, b, x, texte=("", ""))
pruef((ohne[10:60, 10:200] == 40).all(), "ohne Text keine Kaesten")
for xx in (-5, 0, w, w + 5):
    pruef(pm.wander_bild(a, b, xx).shape == a.shape, f"Grenze am/ueber dem Rand ({xx}) bricht nicht")
gross = pm.wander_bild(np.zeros((2160, 3840, 3), np.uint8), np.full((2160, 3840, 3), 255, np.uint8), 1920)
pruef((gross[:, 1918:1922] == 255).all() and (gross[1000, 1910] == 0).all(), "4K: Linie 4 Punkte breit, Saum dunkel")

print("=== Bewegungsarten ===")
seite = lambda l, X, Y: (X - l[0][0]) * l[1][0] + (Y - l[0][1]) * l[1][1]   # < 0: Video A
for art in pm.WANDER_ARTEN:
    l0 = pm.wander_linie(art, 0, P, 1920, 1080)
    pruef(abs(math.hypot(*l0[1]) - 1) < 1e-9, f"{art}: Normale hat Laenge 1")
    pruef(abs(seite(l0, 960, 540)) < 1e-6, f"{art}: Start durch die Bildmitte")
l = pm.wander_linie('ou', P / 4, P, 1920, 1080)
pruef(l[1] == (0.0, 1.0) and abs(l[0][1] - 0.95 * 1080) < 1e-6, f"oben-unten: nach einem Viertel unten bei 95 %: {l}")
pruef(seite(l, 960, 10) < 0 and seite(l, 960, 1070) > 0, "oben-unten: A oben, B unten")
l = pm.wander_linie('ou', 3 * P / 4, P, 1920, 1080)
pruef(abs(l[0][1] - 0.05 * 1080) < 1e-6, "oben-unten: kehrt 5 % vor dem oberen Rand um")
l = pm.wander_linie('diag', P / 4, P, 1920, 1080)
pruef(abs(seite(l, 0.95 * 1920, 0.95 * 1080)) < 1e-6 and seite(l, 1920, 0) < 0 < seite(l, 1920, 1080),
      "diagonal: parallel zur Diagonale links unten - rechts oben, A links oben")
pruef(abs(seite(pm.wander_linie('diag', 0, P, 1920, 1080), 1920, 0)) < 1e-6,
      "diagonal: in der Mitte genau durch die Ecken rechts oben und links unten")
l = pm.wander_linie('kreis', P / 4, P, 1920, 1080)
pruef(abs(l[1][0]) < 1e-9 and abs(l[1][1] - 1) < 1e-9 and seite(l, 960, 10) < 0,
      f"kreisend: nach einer Viertelrunde waagrecht, A oben: {l}")
l = pm.wander_linie('kreis', P / 2, P, 1920, 1080)
pruef(seite(l, 10, 540) > 0, "kreisend: nach einer halben Runde liegt A rechts")
pruef(pm.wander_linie('kreis', P, P, 1920, 1080)[1][0] > 0.999, "kreisend: nach einer Runde wieder am Anfang")
pruef(pm.wander_linie('unbekannt', 0, P, 1920, 1080) == pm.wander_linie('lr', 0, P, 1920, 1080),
      "unbekannte Art: links-rechts")

h, w = 540, 960
for art, tt in (('ou', 1.0), ('diag', 1.0), ('kreis', 1.0)):
    l = pm.wander_linie(art, tt, P, w, h)
    f = pm.wander_bild(a, b, l, ("", ""), art)
    ys, xs = np.mgrid[0:h, 0:w]
    s = seite(l, xs, ys)
    weit_a, weit_b = s < -6, s > 6
    pruef((f[weit_a] == 40).all() and (f[weit_b] == 200).all(), f"{art}: A und B auf ihren Seiten")
    nah = np.abs(s) < 0.6
    pruef(f[nah].max() >= 230, f"{art}: helle Linie auf der Grenze")
f = pm.wander_bild(a, b, pm.wander_linie('ou', 1.0, P, w, h), ("Rohfassung", "Purelapse"), 'ou')
pruef(f[10:50, 10:150].max() == 255 and f[h - 50:h - 10, 10:150].max() == 255,
      "oben-unten: Beschriftung oben links und unten links")
f = pm.wander_bild(a, b, pm.wander_linie('diag', 0, P, w, h), ("Rohfassung", "Purelapse"), 'diag')
pruef(f[10:50, 10:150].max() == 255 and f[h - 50:h - 10, w - 150:w - 10].max() == 255,
      "diagonal: Beschriftung oben links und unten rechts")
l = pm.wander_linie('kreis', 0, P, w, h)
f = pm.wander_bild(a, b, l, ("Rohfassung", "Purelapse"), 'kreis')
pruef(f[250:290, int(w / 2 - 0.3 * h) - 60:int(w / 2 - 0.3 * h) + 60].max() == 255
      and f[250:290, int(w / 2 + 0.3 * h) - 60:int(w / 2 + 0.3 * h) + 60].max() == 255,
      "kreisend: Beschriftung mitten in jeder Haelfte")

print("=== Eigene Beschriftung ===")
m1 = pm.wander_etikett("Vorher", 30)
m2 = pm.wander_etikett("Nachher – mit Purelapse", 30)
pruef(m1.dtype == np.float32 and 0 <= m1.min() and m1.max() <= 1.0 and m1.max() > 0.5, "Maske 0..1")
pruef(m2.shape[1] > 2 * m1.shape[1], f"laengerer Text, breiterer Kasten: {m1.shape} {m2.shape}")
pruef(pm.wander_etikett("Über Nacht", 30).max() > 0.5, "Umlaute gehen nicht verloren")
pruef(pm.wander_etikett("Vorher", 60).shape[0] > 1.6 * m1.shape[0], "Schrift waechst mit der Bildhoehe")
f1 = pm.wander_bild(a, b, 480, ("Vorher", "Nachher"))
f2 = pm.wander_bild(a, b, 480, ("Rohfassung", "Purelapse"))
pruef(not np.array_equal(f1, f2), "eigener Text erscheint im Bild")
f3 = pm.wander_bild(a, b, 480, ("Vorher", ""))
pruef(f3[10:50, 10:150].max() == 255 and (f3[10:60, w - 300:w - 10] == 200).all(),
      "nur eine Seite beschriftet: die andere bleibt frei")

print("=== Eckdaten eines Videos ===")
o = os.path.join(ARBEIT, "wandern"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
va, vb = os.path.join(o, "roh.mp4"), os.path.join(o, "purelapse.mp4")
def erzeugen(ziel, farbe, groesse, fps, sek):
    subprocess.run([pm.FFMPEG_BIN, "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c={farbe}:s={groesse}:r={fps}:d={sek}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", ziel], check=True)
erzeugen(va, "0x282828", "640x360", 25, 4)
erzeugen(vb, "0xC8C8C8", "320x180", 30, 5)
ea, eb = pm.video_eckdaten(va), pm.video_eckdaten(vb)
pruef(ea[:3] == (640, 360, 25.0) and abs(ea[3] - 4.0) < 0.1, f"Video A: {ea}")
pruef(eb[:3] == (320, 180, 30.0) and abs(eb[3] - 5.0) < 0.1, f"Video B: {eb}")
kein = os.path.join(o, "kein.mp4"); open(kein, "wb").write(b"kein Video")
pruef(pm.video_eckdaten(kein) is None, "kein Video: None")
pruef(pm.video_eckdaten(os.path.join(o, "fehlt.mp4")) is None, "fehlende Datei: None")

print("=== Ganzer Lauf ===")
out = os.path.join(o, "Vergleich.mp4")
e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': va, 'video_b': vb,
          'compare_style': 'wandern', 'compare_periode': 2.0, 'compare_out': out, 'diag': False})
pruef(e.ok() and os.path.exists(out), f"Vergleichsvideo: {e.fehler}")
eo = pm.video_eckdaten(out)
pruef(eo and eo[:3] == (640, 360, 25.0), f"Groesse und Bildrate von Video A: {eo}")
pruef(eo and abs(eo[3] - 4.0) < 0.15, f"so lang wie das kuerzere Video: {eo}")
pruef(any("wandernde Grenze" in z for z in e.log), "im Protokoll")
cap = cv2.VideoCapture(out)
bilder = []
while True:
    ok_, f_ = cap.read()
    if not ok_:
        break
    bilder.append(f_)
cap.release()
pruef(len(bilder) == 100, f"100 Bilder: {len(bilder)}")
if len(bilder) >= 50:
    for i in (0, 12, 37):
        xx = pm.grenze_x(i / 25.0, 2.0, 640)
        zeile = bilder[i][250].astype(int).mean(axis=1)
        links_ok = xx < 30 or abs(zeile[max(0, xx - 30):xx - 8].mean() - 40) < 8
        rechts_ok = xx > 610 or abs(zeile[xx + 8:xx + 30].mean() - 200) < 8
        pruef(links_ok and rechts_ok, f"Bild {i}: Grenze bei {xx} - links dunkel, rechts hell")
        pruef(zeile[xx - 1:xx + 1].max() > 230, f"Bild {i}: helle Linie bei {xx}")

out_k = os.path.join(o, "Vergleich_kreis.mp4")
e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': va, 'video_b': vb,
          'compare_style': 'wandern', 'compare_periode': 2.0, 'compare_bewegung': 'kreis',
          'compare_text_a': "Vorher", 'compare_text_b': "", 'compare_out': out_k, 'diag': False})
pruef(e.ok() and os.path.exists(out_k), f"kreisend mit eigener Beschriftung: {e.fehler}")
pruef(any("kreisend" in z and "Vorher" in z for z in e.log), "Bewegung und Text im Protokoll")
cap = cv2.VideoCapture(out_k); bilder_k = []
while True:
    ok_, f_ = cap.read()
    if not ok_:
        break
    bilder_k.append(f_)
cap.release()
if len(bilder_k) > 12:
    z = bilder_k[12]     # nach einer Viertelrunde: waagrecht, A oben
    pruef(abs(z[20:60, 300:340].mean() - 40) < 10 and abs(z[300:340, 300:340].mean() - 200) < 10,
          "kreisend nach einer Viertelrunde: oben Rohfassung, unten Purelapse")

print("=== Abbruch und Fehler ===")
os.remove(out)
lang = os.path.join(o, "lang.mp4")
erzeugen(lang, "0x282828", "1280x720", 25, 60)
e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': lang, 'video_b': lang,
          'compare_style': 'wandern', 'compare_periode': 8.0, 'compare_out': out, 'diag': False},
         vor_start=lambda w_: threading.Timer(1.0, lambda: setattr(w_, '_abort', True)).start())
pruef(not e.ok() and "abgebrochen" in " ".join(e.fehler).lower(), f"Abbruch: {e.fehler}")
pruef(not os.path.exists(out), "nach dem Abbruch kein halbes Video")
pruef(not prozesse_mit(lang), f"keine FFmpeg-Prozesse mehr: {prozesse_mit(lang)}")
e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': kein, 'video_b': vb,
          'compare_style': 'wandern', 'compare_out': out, 'diag': False})
pruef(not e.ok() and "nicht lesbar" in " ".join(e.fehler), f"kein Video: {e.fehler}")

print("=== Dialog ===")
# Im Pruefstand ist Qt nachgebaut; der Dialog wird nur mit seinen
# Bedienelementen bestueckt, die values/periode/_stil_gewaehlt brauchen.
class Wahl:
    def __init__(self, i=0): self.i = i
    def setCurrentIndex(self, i): self.i = i
    def currentIndex(self): return self.i
class Feld:
    def __init__(self, v=8): self.v, self.sichtbar = v, True
    def value(self): return self.v
    def setVisible(self, b): self.sichtbar = bool(b)
    def isVisible(self): return self.sichtbar
    def text(self): return ""
class Text(Feld):
    def __init__(self, t=""): super().__init__(); self.t = t
    def text(self): return self.t
d = pm.CompareDialog.__new__(pm.CompareDialog)
d.cmb_style, d.spn_periode, d.box_wandern = Wahl(), Feld(8), Feld()
d.txt_a = d.txt_b = d.txt_out = Feld()
d.cmb_bewegung, d.txt_text_a, d.txt_text_b = Wahl(3), Text(" Vorher "), Text("")
d.cmb_style.setCurrentIndex(2)
d._stil_gewaehlt(2)
pruef(d.values()[2] == 'wandern' and d.box_wandern.isVisible(), "dritte Darstellung: wandernde Grenze, Einstellungen sichtbar")
d._stil_gewaehlt(1)
pruef(not d.box_wandern.isVisible(), "beim geteilten Bild keine Einstellungen der Grenze")
werte = d.wandern()
pruef(werte == {'compare_periode': 8.0, 'compare_bewegung': 'kreis', 'compare_text_a': "Vorher",
                'compare_text_b': ""}, f"Einstellungen fuer den Lauf: {werte}")
pruef(pe.konfig_lesen('vergleich', 'bewegung') == 'kreis' and pe.konfig_lesen('vergleich', 'text_a') == "Vorher"
      and pe.konfig_lesen('vergleich', 'text_b') == "" and pe.konfig_lesen('vergleich', 'periode') == 8,
      "gemerkt fuers naechste Mal - auch eine leere Beschriftung")
d.cmb_style.setCurrentIndex(1)
pruef(d.values()[2] == 'split', "geteiltes Bild unveraendert")
d.cmb_style.setCurrentIndex(0)
pruef(d.values()[2] == 'side', "nebeneinander unveraendert")
pruef(d.periode() == 8.0, f"Vorgabe 8 s: {d.periode()}")
src = open(os.path.join(os.path.dirname(os.path.abspath(pm.__file__)), "purelapse_main.py"), encoding="utf-8").read()
pruef("params.update(dlg.wandern())" in src, "die Einstellungen gehen an den Lauf")
pruef("text_a is None else str(text_a)" in src, "eine leere gemerkte Beschriftung bleibt leer")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
