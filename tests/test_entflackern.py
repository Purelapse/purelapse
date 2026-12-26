# -*- coding: utf-8 -*-
"""
Die Helligkeitsmessung fuers Entflackern von JPG-Serien.

Eine Kamera mit Belichtungsautomatik haelt den Mittelwert des Bildes
konstant. Tritt jemand in dunkler Jacke davor, belichtet sie laenger:
Der Hintergrund springt, der Mittelwert nicht. Wer das Flackern am
Mittelwert misst, sieht dann nichts - und umgekehrt haelt er die Jacke
fuer ein Flackern, wenn die Kamera fest eingestellt ist.

Purelapse vergleicht darum feldweise mit dem unbewegten Hintergrund der
Nachbarbilder. Hier wird das an Serien geprueft, deren Verlauf bekannt ist.
"""
import os, sys, tempfile, time
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import cv2

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

rng = np.random.default_rng(4)
H, W = 160, 240
# Hintergrund mit Struktur und Farbe, nirgends ausgefressen
grob = cv2.resize(rng.uniform(50, 130, (10, 15, 3)).astype(np.float32), (W, H),
                  interpolation=cv2.INTER_CUBIC)

def bild(ev=0.0, jacke=None, farbe=(25, 20, 18), grund=grob, ev_kanal=(0, 0, 0)):
    """Ein Bild der Serie; jacke = (links, rechts) verdeckt diese Spalten."""
    b = grund.copy()
    if jacke:
        b[:, jacke[0]:jacke[1]] = farbe
    b = b * 2.0 ** (ev + np.asarray(ev_kanal, np.float32))
    return np.clip(b + rng.normal(0, 1.5, b.shape), 0, 255).astype(np.uint8)

def messen(bilder):
    m = np.log2([cv2.mean(b)[:3] for b in bilder])
    return m, pm.hintergrund_verlauf([pm.helligkeits_felder(b) for b in bilder], m)

def ohne_versatz(x):
    return x - np.median(x, axis=0)

def fehler(gemessen, wahr):
    """Groesste Abweichung vom bekannten Verlauf in EV, gleichbleibender Versatz zaehlt nicht."""
    d = gemessen - np.asarray(wahr, float)[:, None]
    return float(np.abs(ohne_versatz(d)).max())

n = 90

# ------------------------------------------------- 1. Belichtungsautomatik
# Zweimal verdeckt eine dunkle Jacke gut ein Drittel, die Kamera hellt auf.
ev = np.zeros(n); ev[30:36] = 0.30; ev[60:70] = 0.30
serie = [bild(ev[i], (20, 110) if ev[i] else None) for i in range(n)]
mittel, neu = messen(serie)
pruef(fehler(mittel, ev) > 0.25,
      f"der Mittelwert sieht den Sprung nicht ({fehler(mittel, ev):.3f} EV daneben)")
pruef(fehler(neu, ev) < 0.01,
      f"der Hintergrund zeigt ihn ({fehler(neu, ev):.4f} EV daneben)")

# ------------------------------- 2. feste Belichtung: die Jacke ist nichts
serie = [bild(0.0, (20, 110) if 30 <= i < 36 else None) for i in range(n)]
mittel, neu = messen(serie)
pruef(fehler(mittel, np.zeros(n)) > 0.2, "der Mittelwert haelt die Jacke fuer Flackern")
pruef(fehler(neu, np.zeros(n)) < 0.01,
      f"der Hintergrund bleibt ruhig ({fehler(neu, np.zeros(n)):.4f} EV)")

# ------------------------------------- 3. eine rote Jacke gibt keinen Farbstich
serie = [bild(0.0, (20, 110) if 30 <= i < 36 else None, farbe=(20, 30, 200)) for i in range(n)]
mittel, neu = messen(serie)
rb = lambda x: float(np.abs(ohne_versatz(x[:, 2] - x[:, 0])).max())
pruef(rb(mittel) > 0.3, "der Mittelwert macht aus Rot einen Farbstich")
pruef(rb(neu) < 0.01, f"der Hintergrund nicht ({rb(neu):.4f} EV)")
# Ein echter Farbsprung (automatischer Weissabgleich) muss gefunden werden.
serie = [bild(ev_kanal=(-0.08, 0, 0.08) if 40 <= i < 45 else (0, 0, 0)) for i in range(n)]
_, neu = messen(serie)
sprung = (neu[40:45, 2] - neu[40:45, 0]).mean() - (neu[20:40, 2] - neu[20:40, 0]).mean()
pruef(abs(sprung - 0.16) < 0.01, f"ein echter Farbsprung wird gemessen ({sprung:.3f} statt 0.160)")

# --------------------------------------------- 4. gewoehnliches Flackern
ev = rng.normal(0, 0.06, n)
_, neu = messen([bild(e) for e in ev])
pruef(fehler(neu, ev) < 0.012, f"Zittern der Blende ({fehler(neu, ev):.4f} EV daneben)")

# ------------------------------- 5. dauerhafter Sprung und langsamer Verlauf
ev = np.where(np.arange(n) >= 45, -0.7, 0.0)
_, neu = messen([bild(e) for e in ev])
pruef(fehler(neu, ev) < 0.02, f"verstellte Blende bleibt ein Sprung ({fehler(neu, ev):.4f} EV)")
ev = np.linspace(0.6, -1.6, n)
_, neu = messen([bild(e) for e in ev])
pruef(fehler(neu, ev) < 0.05, f"Daemmerung ueber 2,2 EV ({fehler(neu, ev):.4f} EV)")

# --------------------------------------------------- 6. bewegte Kamera
breit = cv2.resize(rng.uniform(50, 130, (10, 30, 3)).astype(np.float32), (W * 2, H),
                   interpolation=cv2.INTER_CUBIC)
ev = rng.normal(0, 0.06, n)
_, neu = messen([bild(ev[i], grund=breit[:, i:i + W]) for i in range(n)])
rest = neu.mean(1) - ev
rest = rest - np.convolve(np.pad(rest, 7, mode='edge'), np.ones(15) / 15, 'valid')
pruef(rest.std() < 0.01, f"Slider, ein Bildpunkt je Bild ({rest.std():.4f} EV gegen 0.06)")

# --------------------------------------- 6b. Daemmerung mit Schwarzsockel
# Kameras schreiben Schwarz als Stufe 3, nicht als 0. Solche Felder ruehren
# sich nicht, wenn das Licht springt, und duerfen nicht mitstimmen. Hier
# liegen gut 60 % des Bildes im Schwarz.
dunkel = grob * 0.25
dunkel[:, 90:] = 0.4
ev = np.zeros(n); ev[30:] = -0.25; ev[60:] = 0.05
_, neu = messen([np.maximum(bild(e, grund=dunkel), 3) for e in ev])
sprung = [(neu[a:a + 8] - neu[a - 8:a]).mean() for a in (30, 60)]
pruef(abs(sprung[0] + 0.25) < 0.02 and abs(sprung[1] - 0.30) < 0.02,
      f"Spruenge in der Daemmerung ({sprung[0]:+.3f} statt -0.25, {sprung[1]:+.3f} statt +0.30)")

# ------------------------------------------------------ 7. Rueckfallwege
m = np.log2(np.full((6, 3), 50.0)); m[3] += 0.5
nacht = [pm.helligkeits_felder(np.zeros((H, W, 3), np.uint8)) for _ in range(6)]
pruef(np.allclose(pm.hintergrund_verlauf(nacht, m), m, atol=0.51)
      and np.isfinite(pm.hintergrund_verlauf(nacht, m)).all(),
      "schwarze Bilder: kein Absturz, es gilt der Mittelwert")
r = pm.hintergrund_verlauf(nacht, m)
pruef(abs((r[3] - r[2])[0] - 0.5) < 0.01, "und dessen Sprung bleibt erhalten")
gemischt = [pm.helligkeits_felder(np.full((8 + i, 9, 3), 90, np.uint8)) for i in range(6)]
pruef(np.array_equal(pm.hintergrund_verlauf(gemischt, m), m),
      "verschieden grosse Raster: es gilt der Mittelwert")
pruef(np.array_equal(pm.hintergrund_verlauf(nacht[:2], m[:2]), m[:2]), "zwei Bilder: ebenso")
class Halt(Exception): pass
def halt(): raise Halt()
try:
    pm.hintergrund_verlauf(nacht, m, halt); pruef(False, "Abbrechen muss durchkommen")
except Halt:
    pruef(True, "")

# ----------------------------------------------------------- 8. das Raster
weiss = grob.astype(np.uint8).copy(); weiss[:80, :120] = 255
f = pm.helligkeits_felder(weiss)
pruef(f.dtype == np.uint16 and f.shape == (48 * 32, 4), "48 mal 32 Felder in 16 Bit")
pruef(abs(np.isnan(pm._felder_log(f)[:, 0]).mean() - 0.25) < 0.02, "ausgefressene Felder zaehlen nicht")

# ------------------------------------------- 8b. die Kennlinie der Kamera
# Eine nachgebaute Kamera: Schatten reagieren stark, Lichter kaum, Weiss
# bleibt Weiss. Der Fels ist roetlich, oben steht ein fast weisser Himmel.
def kamera(licht, e):
    return 255.0 * (1.0 - np.exp(-1.6 * licht * 2.0 ** e)) ** 0.62

szene_licht = cv2.resize(rng.uniform(0.03, 0.40, (10, 15, 1)).astype(np.float32), (W, H),
                         interpolation=cv2.INTER_CUBIC).clip(0.02)[..., None] * (0.6, 0.8, 1.3)
szene_licht[:40] = 2.0
ev = np.zeros(n); ev[30:36] = 0.33; ev[60:75] = 0.33; ev[80:84] = -0.33

def aufnahme(i):
    l = szene_licht.copy()
    if ev[i] > 0:
        l[40:, 20:100] = (0.012, 0.010, 0.010)
    b = kamera(l, ev[i]) + rng.normal(0, 1.2, l.shape)
    return np.clip(b, 0, 255).astype(np.uint8)

serie = [aufnahme(i) for i in range(n)]
felder = [pm.helligkeits_felder(b) for b in serie]
m = np.log2([cv2.mean(b)[:3] for b in serie])
verlauf, reaktion = pm.licht_messen(felder, m)
pruef(reaktion is not None, "die Kennlinie wird aus den Spruengen gemessen")
if reaktion is not None:
    phi = dict(zip(pm.KENN_STUFEN.astype(int), reaktion))
    pruef(phi[45] > phi[120] > phi[200] > phi[255],
          f"Schatten reagieren staerker als Lichter ({reaktion.round(2)})")
    ziel = np.median(verlauf, axis=0)
    def fertig(i, r):
        g = 2.0 ** (ziel - verlauf[i]) if r is not None else 2.0 ** (np.median(einfach, 0) - einfach[i])
        return cv2.LUT(serie[i], pm.helligkeits_tabelle(g, r)).astype(float)
    einfach = pm.hintergrund_verlauf(felder, m)
    def abstand(r, bereich):
        ruhe = fertig(10, r)[bereich].mean(axis=(0, 1))
        return max(np.abs(fertig(i, r)[bereich].mean(axis=(0, 1)) - ruhe).max() for i in (32, 65, 70, 81))
    himmel, fels = np.s_[4:36, :], np.s_[44:, 104:]
    pruef(abstand(None, himmel) > 15, f"ein Faktor fuer alles macht den Himmel grau ({abstand(None, himmel):.1f} Stufen)")
    pruef(abstand(reaktion, himmel) < 3, f"mit Kennlinie bleibt er weiss ({abstand(reaktion, himmel):.1f} Stufen)")
    pruef(abstand(reaktion, fels) < 1.5, f"der Fels steht in allen drei Farben ({abstand(reaktion, fels):.2f} Stufen)")
    t = pm.helligkeits_tabelle((0.8, 0.9, 1.2), reaktion)
    pruef((np.diff(t[0].astype(int), axis=0) >= 0).all(), "keine Stufe ueberholt eine andere")
    pruef(np.abs(pm.helligkeits_tabelle((1.0, 1.0, 1.0), reaktion)[0, :, 0].astype(int)
                 - np.arange(256)).max() <= 1, "ohne Verstaerkung bleibt alles, wie es ist")
    hin = pm.kennlinie_anwenden(np.log2(90.0), 0.4, reaktion)
    pruef(abs(2 ** pm.kennlinie_anwenden(hin, -0.4, reaktion) - 90.0) < 0.5, "hin und zurueck ergibt dasselbe")
    # Der Helligkeitswunsch des Nutzers laeuft nicht ueber die Kennlinie.
    d = pm.helligkeits_tabelle((0.5,) * 3, reaktion, ev=-1.0)[0, :, 0].astype(int)
    pruef(np.abs(d - np.arange(256) / 2.0).max() <= 1.0, "minus 1 EV halbiert wie bisher")

# Ohne Spruenge gibt es nichts zu messen, dann gilt der einfache Faktor.
ruhig = [pm.helligkeits_felder(bild()) for _ in range(20)]
pruef(pm.licht_messen(ruhig, np.zeros((20, 3)))[1] is None, "ruhige Serie: keine Kennlinie")
alt = np.clip(np.arange(256, dtype=np.float32) * np.float32(1.137) + 0.5, 0, 255).astype(np.uint8)
pruef(np.array_equal(pm.helligkeits_tabelle((1.137,) * 3)[0, :, 1], alt),
      "ohne Kennlinie rechnet die Tabelle genau wie die alte Malnahme")

# ----------------------------------------------- 9. der ganze Ablauf
with tempfile.TemporaryDirectory() as o:
    d = []
    for i in range(60):
        an = 25 <= i < 32
        p = os.path.join(o, f"b{i:03d}.jpg")
        cv2.imwrite(p, cv2.resize(bild(0.30 if an else 0.0, (20, 110) if an else None), (720, 480)),
                    [cv2.IMWRITE_JPEG_QUALITY, 97])
        d.append(p)
    e = lauf(parameter(o, d, make_video=False))
    aus = os.path.join(o, "Purelapse", "Deflickered_JPG")
    fs = sorted(os.listdir(aus)) if os.path.isdir(aus) else []
    pruef(e.ok() and len(fs) == 60, f"60 Bilder kommen heraus ({len(fs)}) {e.fehler[:1]}")
    if len(fs) == 60:
        # rechts steht nie jemand
        x = np.log2([cv2.imread(os.path.join(aus, f))[:, 380:].mean() for f in fs])
        pruef(np.ptp(x) < 0.02, f"der Hintergrund laeuft im Ergebnis ruhig durch ({np.ptp(x):.4f} EV)")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
