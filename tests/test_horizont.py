# -*- coding: utf-8 -*-
"""
Horizont begradigen: Messung, Geometrie und Drehung beim Ausschneiden.

Gedreht wird nicht das Bild und danach ausgeschnitten - das wuerde
zweimal abtasten und Feinzeichnung kosten. Stattdessen steckt die
Drehung in derselben Matrix wie Ausschnitt und Massstab.

Die Messung gewichtet die Bildmitte schwerer als den Rand: Jedes
Objektiv verzeichnet nach aussen hin, eine Laterne am Bildrand steht
dort krumm im Bild, obwohl sie gerade ist. Dass diese Gewichtung
wirklich greift, ist der wichtigste Punkt hier.
"""
import os, sys, math, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import numpy as np
import cv2

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

AR = 16.0 / 9.0


def szene(kipp_mitte=0.0, kipp_rand=None):
    """Eine Landschaft: Horizont, Masten, ein Haus.

    'kipp_rand' neigt nur die Geraden am Bildrand - so sieht eine
    Objektivverzeichnung aus.
    """
    b, h = 1200, 800
    img = np.full((h, b, 3), 40, np.uint8)
    img[:420] = (90, 70, 50)

    def strich(x1, y1, x2, y2, grad, dreh_um):
        bogen = math.radians(grad)
        kos, sin = math.cos(bogen), math.sin(bogen)
        mx, my = dreh_um
        p = []
        for x, y in ((x1, y1), (x2, y2)):
            dx, dy = x - mx, y - my
            p.append((int(round(mx + kos * dx - sin * dy)),
                      int(round(my + sin * dx + kos * dy))))
        cv2.line(img, p[0], p[1], (235, 235, 235), 3)

    # Mitte: Horizont und drei Masten. Der Horizont ist lang - ein halbes
    # Grad hebt eine 900 Punkte lange Gerade um acht Punkte, bei einem
    # 120 Punkte kurzen Mast um einen einzigen. Kleine Winkel kann nur
    # messen, wer lange Kanten im Bild hat; das ist keine Schwaeche der
    # Rechnung, sondern Geometrie.
    strich(150, 420, 1050, 420, kipp_mitte, (600, 420))
    for x in (480, 600, 720):
        strich(x, 300, x, 420, kipp_mitte, (x, 360))
    # Rand: zwei Masten links, zwei rechts
    rand = kipp_mitte if kipp_rand is None else kipp_rand
    for x in (60, 150, 1050, 1140):
        strich(x, 290, x, 430, rand, (x, 360))
    return img


def drehen(img, grad):
    h, b = img.shape[:2]
    m = cv2.getRotationMatrix2D((b / 2.0, h / 2.0), grad, 1.0)
    return cv2.warpAffine(img, m, (b, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)


# =====================================================================
print("=== 1. Geometrie: wie viel Platz bleibt ===")
B, H = 6000.0, 4000.0
voll = pe.horizont_halbbreite(B / 2, H / 2, AR, 0.0, B, H)
pruef(abs(voll - B / 2) < 1e-6, f"ohne Drehung muss die halbe Breite {B/2} sein, ist {voll}")
pruef(pe.horizont_verlust(0.0, AR, B, H) == 0.0, "ohne Drehung darf nichts verloren gehen")

letzte = voll + 1
for g in (0.5, 1, 2, 5, 10, 15):
    jetzt = pe.horizont_halbbreite(B / 2, H / 2, AR, g, B, H)
    pruef(jetzt < letzte, f"bei {g} Grad wird der Ausschnitt nicht kleiner")
    letzte = jetzt
pruef(abs(pe.horizont_halbbreite(B / 2, H / 2, AR, 3, B, H)
          - pe.horizont_halbbreite(B / 2, H / 2, AR, -3, B, H)) < 1e-9,
      "links und rechts herum muessen gleich viel kosten")
v15 = pe.horizont_verlust(15.0, AR, B, H) * 100
pruef(14 < v15 < 20, f"bei 15 Grad erwarte ich rund 17 % Verlust, nicht {v15:.1f} %")
pruef(pe.horizont_halbbreite(0, H / 2, AR, 5, B, H) == 0.0,
      "am aeussersten Rand bleibt kein Platz")

print("=== 2. Geometrie: der Rahmen bleibt im Bild ===")
def passt(r, grad, b, h):
    """Liegt das gedrehte Rechteck ganz im Bild?"""
    x, y, rb, rh = r
    mx, my = (x + rb / 2) * b, (y + rh / 2) * h
    hb, hh = rb * b / 2, rh * h / 2
    kos = abs(math.cos(math.radians(grad)))
    sin = abs(math.sin(math.radians(grad)))
    ax, ay = hb * kos + hh * sin, hb * sin + hh * kos
    return (mx - ax >= -1e-6 and mx + ax <= b + 1e-6
            and my - ay >= -1e-6 and my + ay <= h + 1e-6)

mittig = (0.1, 0.2, 0.8, 0.45)
pruef(pe.horizont_rahmen_anpassen(mittig, 0.0, B, H) == mittig,
      "ohne Drehung darf sich nichts aendern")
gleich = pe.horizont_rahmen_anpassen(mittig, 2.0, B, H)
pruef(abs(gleich[2] - 0.8) < 1e-9 and abs(gleich[3] - 0.45) < 1e-9,
      "ein Rahmen mit Luft soll seine Groesse behalten")

am_rand = (0.0, 0.0, 0.8, 0.45)
gerueckt = pe.horizont_rahmen_anpassen(am_rand, 2.0, B, H)
pruef(gerueckt[0] > 0 and gerueckt[1] > 0, "am Rand muss nach innen gerueckt werden")
pruef(abs(gerueckt[2] - 0.8) < 1e-9,
      "ruecken genuegt hier, der Rahmen muss nicht schrumpfen")

for g in (0.5, 2.0, 5.0, 10.0, 15.0, -7.0):
    for r in ((0.0, 0.0, 1.0, 0.5625), (0.0, 0.0, 0.5, 0.28),
              (0.5, 0.6, 0.5, 0.28), (0.25, 0.25, 0.5, 0.28)):
        neu = pe.horizont_rahmen_anpassen(r, g, B, H)
        pruef(passt(neu, g, B, H), f"{r} bei {g} Grad liegt nicht im Bild: {neu}")
        pruef(neu[2] <= r[2] + 1e-9, f"{r} bei {g} Grad wurde breiter statt schmaler")
ganz = pe.horizont_rahmen_anpassen((0.0, 0.0, 1.0, 0.5625), 5.0, B, H)
pruef(ganz[2] < 1.0, "ein bildfuellender Rahmen muss bei Drehung schrumpfen")

# =====================================================================
print("=== 3. Messung: der Winkel wird gefunden ===")
for echt in (0.0, -0.5, 2.0, -4.0, 7.0, -11.0):
    grad, guete, n = pm.horizont_schaetzen(drehen(szene(), echt))
    pruef(grad is not None, f"bei {echt} Grad wurde nichts gefunden")
    if grad is not None:
        # Gemessen wird die Schieflage: ein nach links gedrehtes Bild
        # muss nach rechts zurueck.
        pruef(abs(grad + echt) < 0.45,
              f"bei {echt} Grad gemessen {grad} (erwartet {-echt})")
        pruef(n >= 4, f"bei {echt} Grad nur {n} Geraden")
pruef(pm.horizont_schaetzen(drehen(szene(), 3.0))[1] > pm.HORIZONT_GUT,
      "ein eindeutiges Bild muss eine gute Guete ergeben")

print("=== 4. Messung: nichts Brauchbares ===")
rausch = np.random.default_rng(7).integers(0, 255, (600, 900, 3), dtype=np.uint8)
pruef(pm.horizont_schaetzen(rausch)[0] is None, "Rauschen darf keinen Winkel ergeben")
pruef(pm.horizont_schaetzen(np.full((400, 600, 3), 20, np.uint8))[0] is None,
      "eine leere Flaeche darf keinen Winkel ergeben")
pruef(pm.horizont_schaetzen(None) == (None, 0.0, 0), "None muss sauber durchgehen")
pruef(pm.horizont_schaetzen(np.zeros((10, 10, 3), np.uint8))[0] is None,
      "ein winziges Bild darf keinen Winkel ergeben")
weit = pm.horizont_schaetzen(drehen(szene(), 30.0))[0]
pruef(weit is None or abs(weit) <= pm.HORIZONT_MAX_GRAD,
      f"ausserhalb des Bereichs darf nichts zurueckkommen: {weit}")

print("=== 5. Messung: die Bildmitte wiegt schwerer ===")
# Die Masten am Rand sind um 6 Grad geneigt - so sieht eine
# Objektivverzeichnung aus. Die Mitte steht gerade. Die Messung muss
# der Mitte folgen, den Rand aber nicht voellig ignorieren.
verzerrt = szene(kipp_mitte=0.0, kipp_rand=6.0)
grad, guete, n = pm.horizont_schaetzen(verzerrt)
pruef(grad is not None, "im verzeichneten Bild wurde nichts gefunden")
if grad is not None:
    pruef(abs(grad) < 2.5,
          f"die Randgeraden ziehen die Messung zu stark: {grad} statt nahe 0")
    pruef(guete < 1.0, "bei uneinigen Geraden darf die Guete nicht voll sein")
# Und die Gegenprobe: Stehen Mitte UND Rand schief, folgt die Messung.
beide = pm.horizont_schaetzen(szene(kipp_mitte=5.0, kipp_rand=5.0))[0]
pruef(beide is not None and abs(beide - 5.0) < 0.6,
      f"wenn alles schief steht, muessen 5 Grad herauskommen, nicht {beide}")

# =====================================================================
print("=== 6. Ausschneiden mit Drehung ===")
bild = szene()
ohne = pm.ausschnitt_subpixel(bild, 100, 80, 800, 450, 640, 360)
ohne2 = pm.ausschnitt_subpixel(bild, 100, 80, 800, 450, 640, 360, grad=0.0)
pruef(ohne.shape == (360, 640, 3), f"falsche Groesse: {ohne.shape}")
pruef(np.array_equal(ohne, ohne2), "grad=0 muss genau das Alte liefern")

for echt in (-3.0, 2.0, 6.0):
    schief = drehen(szene(), echt)
    gemessen = pm.horizont_schaetzen(schief)[0]
    gerade = pm.ausschnitt_subpixel(schief, 150, 100, 900, 506, 1280, 720,
                                    grad=gemessen)
    rest = pm.horizont_schaetzen(gerade)[0]
    pruef(rest is not None and abs(rest) < 0.4,
          f"nach dem Begradigen von {echt} Grad bleibt {rest} uebrig")
    pruef(gerade.shape == (720, 1280, 3), "falsche Groesse nach dem Begradigen")

# Keine schwarzen Ecken, wenn der Rahmen angepasst wurde.
r = pe.horizont_rahmen_anpassen((0.0, 0.0, 1.0, 0.5625), 8.0, 1200, 800)
x, y, rb, rh = r
eck = pm.ausschnitt_subpixel(szene(), x * 1200, y * 800, rb * 1200, rh * 800,
                             640, 360, grad=8.0)
ecken = [eck[0, 0], eck[0, -1], eck[-1, 0], eck[-1, -1]]
pruef(all(int(e.max()) > 8 for e in ecken),
      f"schwarze Ecken nach dem Drehen: {[int(e.max()) for e in ecken]}")

# =====================================================================
print("=== 7. Start und Ende getrennt ===")
pruef(pe.horizont_paar(None) == (0.0, 0.0), "None muss (0, 0) ergeben")
pruef(pe.horizont_paar(2.5) == (2.5, 2.5),
      "eine einzelne Zahl gilt fuer beide Seiten - alte Einstellungen")
pruef(pe.horizont_paar([1.0, -2.0]) == (1.0, -2.0), "Paar wird nicht gelesen")
pruef(pe.horizont_paar((3.0,)) == (3.0, 3.0), "ein Einzelwert in der Liste")
pruef(pe.horizont_paar([]) == (0.0, 0.0), "leere Liste muss (0, 0) ergeben")
pruef(pe.horizont_paar("krumm") == (0.0, 0.0), "Unsinn darf nicht krachen")

print("=== 8. Eingebaut und verdrahtet ===")
quelle = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding="utf-8").read()
pruef("'horizont_grad': self.horizont_grad," in quelle,
      "der Winkel steht nicht im Auftrag")
pruef("self.horizont_grad = [0.0, 0.0]" in quelle, "kein Feld fuer den Winkel")
pruef(quelle.count("self.horizont_grad = [0.0, 0.0]") >= 3,
      "der Winkel wird beim Ordnerwechsel nicht zurueckgesetzt")
pruef("horizont_paar(self.p.get('horizont_grad'))" in quelle,
      "das Rendern liest den Winkel nicht")
pruef("width, calc_height, grad=grad)" in quelle,
      "die Kamerafahrt gibt den Winkel nicht weiter")
pruef("horizont_halbbreite(orig_w / 2.0, orig_h / 2.0," in quelle,
      "ohne Kamerafahrt wird der Ausschnitt nicht angepasst")
pruef("self.horizont_grad = dlg.grad" in quelle,
      "der Dialog gibt den Winkel nicht zurueck")
pruef("int(round(HORIZONT_MAX_GRAD * 10))" in quelle,
      "der Schieberegler kennt die Grenze nicht")
pruef("#4caf50" in quelle and "#ffaa00" in quelle,
      "Automatik wird nicht gruen bzw. gelb eingefaerbt")
pruef("_drehen_um_mitte" in quelle,
      "ohne Umrechnung sitzt der Rahmen im gedrehten Bild falsch")
pruef(quelle.count("_drehen_um_mitte(") >= 3,
      "die Umrechnung wird nicht in beide Richtungen benutzt")
pruef("tr.rotate(-self._grad)" in quelle,
      "die Vorschau dreht nicht gegen den gemessenen Winkel")
# Gestrichelte Waagerechte beim Schieben
pruef("HORIZONT_LINIEN" in quelle, "keine Hilfslinien im Zuschnitt-Fenster")
pruef(pm.HORIZONT_LINIEN >= 4,
      f"zu wenige Abschnitte: {pm.HORIZONT_LINIEN}")
pruef("QtCore.Qt.DashLine" in quelle, "die Hilfslinien sind nicht gestrichelt")
pruef("pg.InfiniteLine(" in quelle, "die Hilfslinien gehen nicht durchs ganze Bild")
pruef("linie.setVisible(False)" in quelle,
      "die Hilfslinien stehen von Anfang an im Bild")
pruef("self._hilfslinien_zeigen(True)" in quelle,
      "beim Schieben erscheinen keine Hilfslinien")
pruef("self._linien_uhr.start()" in quelle,
      "die Hilfslinien blenden sich nicht von selbst wieder aus")
pruef("setSingleShot(True)" in quelle, "der Zeitgeber laeuft dauernd")
# Die Linien duerfen sich nicht mitdrehen - sonst taugen sie nicht als
# Bezug. Gedreht wird allein das Bild.
pruef("self._img_item.setTransform(tr)" in quelle,
      "die Drehung haengt nicht allein am Bild")
pruef("setTransform" not in quelle.split("self._hilfslinien = []")[1].split("self._linien_uhr")[0],
      "die Hilfslinien bekommen eine eigene Drehung")

# Start und Ende getrennt, dazwischen ueberblendet
pruef("horizont_paar(self.p.get('horizont_grad'))" in quelle,
      "das Rendern liest nicht beide Winkel")
pruef("grad = g_start + (g_ende - g_start) * t" in quelle,
      "zwischen den Winkeln wird nicht ueberblendet")
pruef("rechteck = horizont_rahmen_anpassen(rechteck, grad," in quelle,
      "der Zwischenschritt wird nicht nachgerechnet - schwarze Ecken drohen")
pruef("self._grade = {'start': anfang, 'end': ende}" in quelle,
      "der Dialog fuehrt keine zwei Winkel")
pruef("return [self._grade['start'], self._grade['end']]" in quelle,
      "der Dialog gibt kein Paar zurueck")
pruef("self._grade[self.active_state] = wert / 10.0" in quelle,
      "der Regler stellt nicht die gewaehlte Seite ein")
pruef("r, self._grade[zustand], self.img_w, self.img_h))" in quelle,
      "jede Seite muss mit ihrem eigenen Winkel geprueft werden")
pruef("-self._grade[state])" in quelle,
      "die Umrechnung nimmt den Winkel der falschen Seite")
pruef("self._grade['end'] = self._grade['start']" in quelle,
      "Start-auf-Ende-kopieren nimmt den Winkel nicht mit")
pruef("def _bild_wechseln" in quelle,
      "beim Umschalten auf Ende bleibt das erste Bild stehen")
pruef("self._gezeigtes_bild()" in quelle,
      "die Automatik misst nicht das gezeigte Bild")
pruef("def _horizont_text" in quelle,
      "die Zusammenfassung kann kein Winkelpaar anzeigen")

pruef(pe.HORIZONT_MAX_GRAD == 15.0,
      f"der Bereich soll +/-15 Grad sein, ist {pe.HORIZONT_MAX_GRAD}")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
