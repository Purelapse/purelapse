# -*- coding: utf-8 -*-
"""
Hyperlapse: Ankerpunkt verfolgen, Bild nachschieben, Hintergrund weich.

Der Kern ist eine andere Aufgabe als die Stabilisierung, auch wenn beide
die Bilder verschieben. Die Stabilisierung glaettet Zittern weg und laesst
die langsame Bewegung stehen. Der Hyperlapse macht das Gegenteil: Er
nimmt genau die langsame Bewegung heraus, damit das eingerahmte Objekt
an seinem Platz bleibt, waehrend der Hintergrund daran vorbeizieht.
Deshalb darf hier nichts geglaettet werden - jedes Bild bekommt genau
die Verschiebung, die es braucht.

Die wichtigste Pruefung ist die letzte: Nach dem Nachschieben muss das
Objekt in allen Bildern an derselben Stelle stehen. Alles andere sind
Bausteine dafuer.
"""
import os, sys, math, shutil, io, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import numpy as np
import cv2

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_main as pm

B, H = 1100, 740


def bild_mit_haus(dx, dy, textur=True):
    """Eine Szene, die um (dx, dy) verschoben ist.

    Das Haus hat klare Ecken - genau das, woran sich eine Spur
    festhalten kann. Der Himmel bekommt ein Rauschen, damit das Bild
    nicht nur an einer Stelle Struktur hat.
    """
    img = np.full((H, B, 3), 30, np.uint8)
    if textur:
        rng = np.random.RandomState(7)
        img[:] = rng.randint(20, 60, (H, B, 3)).astype(np.uint8)
    # Haus: helles Rechteck mit dunklem Fenstergitter
    x, y = int(430 + dx), int(300 + dy)
    cv2.rectangle(img, (x, y), (x + 150, y + 140), (220, 215, 200), -1)
    for i in range(1, 4):
        cv2.line(img, (x + i * 37, y), (x + i * 37, y + 140), (40, 40, 45), 3)
        cv2.line(img, (x, y + i * 35), (x + 150, y + i * 35), (40, 40, 45), 3)
    cv2.rectangle(img, (x, y), (x + 150, y + 140), (10, 10, 10), 3)
    return img


def serie(wege, ordner, textur=True):
    os.makedirs(ordner, exist_ok=True)
    namen = []
    for i, (dx, dy) in enumerate(wege):
        p = os.path.join(ordner, f"b{i:03d}.png")
        cv2.imwrite(p, bild_mit_haus(dx, dy, textur))
        namen.append(p)
    return namen


tmp = os.path.join(ARBEIT, "hyperlapse")
shutil.rmtree(tmp, ignore_errors=True)
os.makedirs(tmp, exist_ok=True)

# ---------------------------------------------------------------- Bausteine
print("\n1) Die Spur folgt dem Objekt")

# Das Haus wandert gleichmaessig nach rechts und etwas nach unten.
wege = [(i * 3.0, i * 1.5) for i in range(22)]
files = serie(wege, os.path.join(tmp, "lauf"))
anker = (430 / B, 300 / H, 150 / B, 140 / H)
versatz, verloren, masse, _ab = pm.hyperlapse_spur(files, anker, None, None, lambda: False)

pruef(len(versatz) == len(files),
      f"fuer jedes Bild eine Verschiebung erwartet, {len(versatz)} von {len(files)}")
pruef(masse == (B, H), f"Bildgroesse falsch gemeldet: {masse}")
pruef(verloren == [], f"Spur riss ab, obwohl das Haus klar zu sehen ist: {verloren}")

# Die Verschiebung muss das Wandern aufheben, also sein Gegenteil sein.
abw = [max(abs(versatz[i][0] + wege[i][0]), abs(versatz[i][1] + wege[i][1]))
       for i in range(len(wege))]
pruef(max(abw) < 0.6,
      f"Verschiebung weicht um {max(abw):.2f} Bildpunkte ab, hoechstens 0,6 erlaubt")
pruef(all(abs(v[2]) < 1e-9 for v in versatz),
      "der Hyperlapse darf nicht drehen, nur verschieben")

print("\n2) Nichts wird geglaettet")
# Ein Ruck mitten in der Serie muss voll im Versatz stehen. Eine
# Glaettung wie bei der Stabilisierung wuerde ihn verschmieren.
ruck = [(0.0, 0.0)] * 5 + [(40.0, 0.0)] * 5
f2 = serie(ruck, os.path.join(tmp, "ruck"))
v2, verl2, _m2, _a2 = pm.hyperlapse_spur(f2, anker, None, None, lambda: False)
pruef(abs(v2[4][0]) < 0.6, f"vor dem Ruck darf nichts stehen, ist {v2[4][0]:.2f}")
pruef(abs(v2[5][0] + 40.0) < 0.8,
      f"der Ruck kommt nicht voll an: {v2[5][0]:.2f} statt -40")

print("\n3) Abgerissene Spuren werden gemeldet")
# Ein Anker auf gleichmaessig grauer Flaeche: dort gibt es keine Ecken.
leer = os.path.join(tmp, "leer")
os.makedirs(leer, exist_ok=True)
f3 = []
for i in range(6):
    img = np.full((H, B, 3), 128, np.uint8)
    cv2.rectangle(img, (20, 20), (90, 90), (250, 250, 250), -1)
    p = os.path.join(leer, f"l{i}.png")
    cv2.imwrite(p, img)
    f3.append(p)
v3, verl3, _m3, _a3 = pm.hyperlapse_spur(f3, (0.4, 0.4, 0.2, 0.2), None, None, lambda: False)
pruef(len(verl3) > 0, "ein Anker ohne jede Struktur muesste als verloren gelten")
pruef(len(v3) == len(f3), "auch bei verlorener Spur braucht jedes Bild einen Wert")
pruef(all(isinstance(i, int) for i in verl3),
      "die verlorenen Bilder muessen als Nummern kommen, sonst ist die Meldung unbrauchbar")

print("\n4) Der noetige Zoom")
z = pm.hyperlapse_zoom([[0, 0, 0], [-60, -30, 0], [-20, 10, 0]], B, H)
# Groesster Weg: 60 von 1100 waagerecht, 30 von 740 senkrecht.
erwartet = max(1.0 + 2 * 60.0 / B, 1.0 + 2 * 30.0 / H)
pruef(abs(z - erwartet) < 1e-6, f"Zoom {z:.4f} statt {erwartet:.4f}")
pruef(pm.hyperlapse_zoom([[0, 0, 0]], B, H) == 1.0,
      "ohne Bewegung darf nicht gezoomt werden")
pruef(pm.hyperlapse_zoom([[0, 0, 0], [-9000, 0, 0]], B, H)
      == pm.HYPERLAPSE_MAX_ZOOM,
      "ein unmoeglicher Weg muss am Deckel haengen bleiben, nicht ins Leere zoomen")
pruef(pm.HYPERLAPSE_MAX_ZOOM == 2.0,
      f"Deckel soll 2,0 sein, ist {pm.HYPERLAPSE_MAX_ZOOM}")

print("\n4b) Wie streng festgehalten wird")
# Ein Objekt, das sich langsam wirklich bewegt und dabei zittert. Beides
# muss sich trennen lassen: Die Bewegung darf bleiben, das Zittern nicht.
anzahl = 120
drift = np.array([[-0.8 * i, -0.3 * i, 0.0] for i in range(anzahl)])
zittern = np.array([[2.5 * math.sin(i * 1.7), 2.0 * math.cos(i * 2.3), 0.0]
                    for i in range(anzahl)])
voll = (drift + zittern).tolist()      # so sieht die volle Gegenbewegung aus


def bahn(versatz):
    """Wo das Objekt landet: eigene Bewegung plus angewandte Gegenbewegung."""
    return np.array([[-voll[i][0] + versatz[i][0], -voll[i][1] + versatz[i][1]]
                     for i in range(len(versatz))])


streng, w_streng = pm.hyperlapse_festigkeit(voll, 1.0)
pruef(np.allclose(np.array(streng), np.array(voll)),
      "bei voller Staerke muss die Gegenbewegung unveraendert bleiben")
pruef(np.allclose(np.array(w_streng), 0.0),
      "bei voller Staerke darf das Objekt nicht wandern")
pruef(float(np.abs(bahn(streng)).max()) < 0.001,
      "bei voller Staerke muss das Objekt stillstehen")

locker, w_locker = pm.hyperlapse_festigkeit(voll, 0.0)
b = bahn(locker)
# Die eigene Bewegung bleibt: Am Ende muss das Objekt weit gewandert sein.
pruef(abs(b[-1][0]) > 60,
      f"bei 0 muss die eigene Bewegung stehen bleiben, gewandert: {b[-1][0]:.1f}")
# Aber ruhig: von Bild zu Bild duerfen keine Spruenge mehr sein. Das
# Zittern hat einen Ausschlag von 2,5 Bildpunkten, die eigene Bewegung
# 0,8 je Bild - uebrig bleiben darf nur Letztere.
schritte = np.abs(np.diff(b[:, 0]))
pruef(float(schritte.max()) < 1.3,
      f"bei 0 muss das Zittern heraus sein, groesster Schritt {schritte.max():.2f}")
roh_schritte = np.abs(np.diff(-np.array(voll)[:, 0]))
pruef(float(roh_schritte.max()) > 3.0,
      "die Gegenprobe taugt nicht - die Rohbahn muesste springen")
pruef(np.allclose(np.array(w_locker), b, atol=0.001),
      "'wandern' muss sagen, wo das Objekt wirklich sitzt")

halb, _ = pm.hyperlapse_festigkeit(voll, 0.5)
b_halb = bahn(halb)
pruef(abs(b_halb[-1][0]) < abs(b[-1][0]) * 0.75,
      f"bei 0,5 muss weniger Bewegung stehen bleiben als bei 0 "
      f"({b_halb[-1][0]:.1f} gegen {b[-1][0]:.1f})")
pruef(abs(b_halb[-1][0]) > 1.0,
      "bei 0,5 darf nicht alles weggerechnet werden")

# Je lockerer, desto weniger muss abgeschnitten werden - das ist der
# praktische Gewinn und soll nicht aus Versehen verlorengehen.
z_streng = pm.hyperlapse_zoom(streng, B, H)
z_locker = pm.hyperlapse_zoom(locker, B, H)
pruef(z_locker < z_streng,
      f"lockerer muss weniger Zoom brauchen ({z_locker:.4f} gegen {z_streng:.4f})")
pruef(pm.hyperlapse_festigkeit([[0.0, 0.0, 0.0]], 0.0)[0] == [[0.0, 0.0, 0.0]],
      "eine zu kurze Reihe darf nicht umgerechnet werden")
pruef(all(abs(z[2]) < 1e-9 for z in locker),
      "auch hier darf nicht gedreht werden")

print("\n4b2) Vorauslesen")
# Das Dekodieren eines 24-Megapixel-JPEG kostet rund 70 ms und laesst
# sich kaum beschleunigen - die Huffman-Entschluesselung muss den ganzen
# Datenstrom durchgehen. Gemessen: voll 71 ms, geachtelt 57 ms. Nebenher
# erledigen laesst es sich aber sehr wohl.
#
# Die Reihenfolge ist dabei die ganze Gefahr: Kaeme auch nur ein Bild
# verdreht heraus, waere die Spur Unsinn, und zwar unauffaelliger
# Unsinn.
import random as _zufall
import time as _zeit

gelesen = []


def langsam(name):
    _zeit.sleep(_zufall.random() * 0.01)     # ungleich lange
    gelesen.append(name)
    return name


namen = [f"bild{i:03d}" for i in range(60)]
raus = list(pm.bilder_vorauslesen(namen, langsam))
pruef(raus == namen,
      "das Vorauslesen gibt die Bilder nicht in der richtigen Reihenfolge")
pruef(sorted(gelesen) == sorted(namen) and len(gelesen) == len(namen),
      "es wird nicht jedes Bild genau einmal gelesen")
pruef(set(gelesen) == set(namen), "es fehlen Bilder")

# Der Vorrat muss begrenzt bleiben, sonst liegt bei langen Serien die
# halbe Kamera im Arbeitsspeicher.
offen = []


def mitzaehlen(name):
    offen.append(name)
    return name


schritt = pm.bilder_vorauslesen(namen, mitzaehlen, vorrat=4)
next(schritt)
pruef(len(offen) <= 6,
      f"es wird zu weit vorausgelesen: {len(offen)} Bilder nach dem ersten")
list(schritt)

pruef(list(pm.bilder_vorauslesen([], langsam)) == [],
      "eine leere Liste muss leer bleiben")

print("\n4c) Driftkorrektur")
# Verfolgt wird von Bild zu Bild, und die Schritte werden aufaddiert.
# Jeder einzelne ist sehr genau, aber bei tausend Bildern summiert sich
# auch das: In einer echten Serie von 1440 Bildern wanderte der Anker am
# Ende um 19 Bildpunkte davon - gleichmaessig, ohne Sprung, und genau
# deshalb als Rutschen zu sehen.


def wander_serie(ordner, n=240, weg=0.42, dunkler=False):
    """Ein Objekt mit bekanntem Weg, Rauschen und JPEG-Artefakten."""
    shutil.rmtree(ordner, ignore_errors=True)
    os.makedirs(ordner)
    br, ho = 640, 360
    rng = np.random.RandomState(3)
    grund = cv2.resize((rng.rand(ho // 4, br // 4, 3) * 70 + 25).astype(np.uint8),
                       (br, ho), interpolation=cv2.INTER_CUBIC)
    namen = []
    for i in range(n):
        bild = grund.copy()
        for k in range(30):
            cv2.circle(bild, ((k * 61 + i * 5) % br, 60 + (k * 47) % 240), 3,
                       (235, 240, 250), -1)
        x0 = 210 + weg * i
        fels = np.zeros((85, 100, 3), np.uint8)
        fels[:] = (205, 200, 190)
        for j in range(1, 5):
            cv2.line(fels, (j * 21, 0), (j * 21, 85), (30, 30, 35), 2)
            cv2.line(fels, (0, j * 18), (100, j * 18), (30, 30, 35), 2)
        m = np.float32([[1, 0, x0], [0, 1, 150]])
        gross = cv2.warpAffine(fels, m, (br, ho))
        maske = cv2.warpAffine(np.full((85, 100), 255, np.uint8), m, (br, ho))
        bild[maske > 128] = gross[maske > 128]
        if dunkler:                       # Sonnenuntergang
            bild = cv2.convertScaleAbs(bild, alpha=1.0 - 0.88 * i / float(n))
        bild = cv2.add(bild, (rng.rand(ho, br, 3) * 6).astype(np.uint8))
        pfad = os.path.join(ordner, f"w{i:04d}.jpg")
        cv2.imwrite(pfad, bild, [cv2.IMWRITE_JPEG_QUALITY, 90])
        namen.append(pfad)
    return namen, (210 / float(br), 150 / float(ho), 100 / float(br),
                   85 / float(ho)), weg * (n - 1)


def ohne_korrektur(dateien, anker):
    alt = pm.HYPERLAPSE_ABGLEICH
    pm.HYPERLAPSE_ABGLEICH = 10 ** 9      # nie abgleichen
    try:
        return pm.hyperlapse_spur(dateien, anker, None, None, lambda: False)
    finally:
        pm.HYPERLAPSE_ABGLEICH = alt


ow = os.path.join(tmp, "wandern")
d_w, a_w, wahr = wander_serie(ow)
mit, _vl, _ms, bericht = pm.hyperlapse_spur(d_w, a_w, None, None, lambda: False)
ohne, _v2, _m2, _b2 = ohne_korrektur(d_w, a_w)
f_mit = abs(-mit[-1][0] - wahr)
f_ohne = abs(-ohne[-1][0] - wahr)
pruef(bericht['punkte'] > 0,
      f"kein einziger Abgleich hat gegriffen: {bericht}")
pruef(bericht['punkte'] == bericht['versuche'],
      f"bei gleichem Licht muessten alle Abgleiche greifen: {bericht}")
pruef(f_mit < f_ohne * 0.5,
      f"die Korrektur bringt nichts: {f_mit:.2f} gegen {f_ohne:.2f} px")
pruef(f_mit < 1.5, f"nach der Korrektur bleiben {f_mit:.2f} px Fehler")
pruef(bericht['korrektur'] > 0, "es wurde nichts geradegezogen")

# Kein Sprung an den Marken: Ein Ruck waere deutlicher zu sehen als das
# Rutschen, das hier behoben wird.
schritte_mit = [abs(mit[i + 1][0] - mit[i][0]) for i in range(len(mit) - 1)]
schritte_ohne = [abs(ohne[i + 1][0] - ohne[i][0]) for i in range(len(ohne) - 1)]
pruef(max(schritte_mit) < max(schritte_ohne) * 1.6,
      f"die Korrektur ruckelt: groesster Schritt {max(schritte_mit):.2f} "
      f"gegen {max(schritte_ohne):.2f} ohne")

# Der Rueckfall: Wird es dunkler, passt das erste Bild irgendwann nicht
# mehr - dann muss gegen den letzten gelungenen Abgleich gemessen werden.
od = os.path.join(tmp, "dunkel")
d_d, a_d, wahr_d = wander_serie(od, dunkler=True)
mit_d, _v, _m, ber_d = pm.hyperlapse_spur(d_d, a_d, None, None, lambda: False)
ohne_d, _v, _m, _b = ohne_korrektur(d_d, a_d)
pruef(ber_d['punkte'] > 0, f"beim Sonnenuntergang greift nichts mehr: {ber_d}")
pruef(ber_d['quelle'].get('letzter', 0) > 0,
      f"die zweite Rueckfallebene wird nie benutzt: {ber_d['quelle']}")
pruef(abs(-mit_d[-1][0] - wahr_d) < abs(-ohne_d[-1][0] - wahr_d),
      "auch beim Sonnenuntergang muss die Korrektur helfen")

print("\n4d) Die Teile der Driftkorrektur einzeln")
# Ohne Marken bleibt alles, wie es war - das ist der aeusserste Rueckfall.
roh = [[-float(i), -0.5 * i, 0.0] for i in range(50)]
gleich, gr, info = pm.spur_abgleichen([list(z) for z in roh], [], 1.0)
pruef(gleich == roh and gr == 0.0 and info == {},
      "ohne Marken darf die Spur nicht angefasst werden")

# Eine Marke bei 20, mit einer Berichtigung, die langsam genug ist
# (0,3 px auf 20 Bilder = 0,015 je Bild, unter dem erlaubten Tempo):
# dort muss die Spur genau durchgehen.
korr, gr, _i = pm.spur_abgleichen([list(z) for z in roh],
                                  [(20, (20.3, 10.0))], 1.0)
pruef(abs(-korr[20][0] - 20.3) < 1e-6,
      f"an der Marke muss die Spur sitzen: {-korr[20][0]}")
pruef(abs(-korr[0][0]) < 1e-6, "vor der ersten Marke darf nichts verschoben sein")
# Dazwischen geradlinig, also auf halbem Weg die halbe Berichtigung.
pruef(abs(-korr[10][0] - 10.15) < 1e-6,
      f"zwischen den Marken muss geradlinig verteilt werden: {-korr[10][0]}")
# Nach der letzten Marke wird die Berichtigung gehalten, nicht
# zurueckgenommen - sonst liefe die Spur wieder weg.
pruef(abs((-korr[49][0]) - (49.0 + 0.3)) < 1e-6,
      f"nach der letzten Marke muss die Berichtigung bleiben: {-korr[49][0]}")
pruef(abs(gr - 0.3) < 1e-6, f"groesste Berichtigung falsch gemeldet: {gr}")
# Eine Marke, die weiter weg liegt, als die Korrektur wandern darf,
# wird nicht verweigert - sie wird nur langsam angefahren.
weit, gr_w, i_w = pm.spur_abgleichen([list(z) for z in roh],
                                     [(20, (40.0, 10.0))], 1.0)
pruef(i_w['gebremst_bilder'] > 0, "eine zu schnelle Korrektur muss bremsen")
pruef(gr_w < 20.0 and gr_w > 0.0,
      f"gebremst heisst weder null noch voll: {gr_w:.2f}")
# Die Spur selbst wandert um 1,0 je Bild; uebrig bleibt der Schritt
# der Korrektur, und nur der wird gebremst.
schritte = [abs(weit[i + 1][0] - weit[i][0] + 1.0) for i in range(49)]
pruef(max(schritte) <= pm.HYPERLAPSE_KORR_TEMPO + 1e-9,
      f"die Bremse haelt das Tempo nicht ein: {max(schritte):.4f}")

print("\n4d2) Die Korrektur wird geglaettet, nicht durchgezwungen")
# Frueher ging die Spur genau durch jede Messung. Das klingt richtig,
# ist es aber nicht: Widersprachen sich zwei benachbarte Marken, wurde
# die ganze Differenz in fuenfzehn Bilder gekippt. In einem echten
# Video war das ein Rutschen von 4,6 Bildpunkten in einer halben
# Sekunde - genau der Ruck, den die Korrektur vermeiden soll.
leer, aus0 = pm.korrektur_glaetten([])
pruef(leer == [] and aus0 == 0.0, "eine leere Liste muss leer bleiben")
eins, aus1 = pm.korrektur_glaetten([(3.0, 4.0)])
pruef(eins == [(3.0, 4.0)] and aus1 == 0.0,
      f"eine einzelne Marke hat keine Nachbarn, die sie ueberstimmen: {eins}")

# Eine Marke, die danebenliegt, wird von ihren Nachbarn ueberstimmt.
reihe = [(0.0, 0.0)] * 20
reihe[10] = (4.6, 0.0)
glatt, ausreisser = pm.korrektur_glaetten(reihe)
pruef(abs(ausreisser - 4.6) < 1e-6,
      f"der Ausreisser muss gemeldet werden: {ausreisser}")
pruef(max(abs(x) for x, _y in glatt) < 0.05,
      f"der Ausreisser steht noch in der Korrektur: "
      f"{max(abs(x) for x, _y in glatt):.3f}")

# Eine echte Stufe ist kein Ausreisser - sie bleibt, wird aber weich.
stufe = [(0.0, 0.0)] * 10 + [(4.6, 0.0)] * 10
glatt2, aus2 = pm.korrektur_glaetten(stufe)
pruef(aus2 < 0.01, f"eine Stufe ist kein Ausreisser: {aus2}")
pruef(abs(glatt2[0][0]) < 0.1 and abs(glatt2[-1][0] - 4.6) < 0.1,
      f"die Stufe muss erhalten bleiben: {glatt2[0][0]:.2f} .. {glatt2[-1][0]:.2f}")
ecken = max(abs(glatt2[i + 1][0] - glatt2[i][0]) for i in range(19))
pruef(ecken < 1.9,
      f"die Stufe wurde nicht weich genug: groesster Schritt {ecken:.2f}")
# Langsames Wandern bleibt unangetastet - das ist die echte Drift.
drift = [(0.05 * i, 0.0) for i in range(40)]
glatt3, aus3 = pm.korrektur_glaetten(drift)
pruef(max(abs(a - b[0]) for (a, _), b in zip(glatt3[5:-5], drift[5:-5])) < 0.01,
      "gleichmaessige Drift darf die Glaettung nicht verbiegen")

print("\n4d3) Die Bremse")
gerade = [(0.01 * i, 0.0) for i in range(100)]
ohne, g0, n0 = pm.korrektur_bremsen(gerade)
pruef(n0 == 0 and g0 == 0.0 and max(abs(a - b[0]) for (a, _), b
                                    in zip(ohne, gerade)) < 1e-9,
      "was langsam genug ist, darf die Bremse nicht anfassen")
sprung = [(0.0, 0.0)] * 5 + [(5.0, 0.0)] * 95
mit, g1, n1 = pm.korrektur_bremsen(sprung)
pruef(n1 > 0 and g1 > pm.HYPERLAPSE_KORR_TEMPO,
      f"der Sprung muss gebremst werden: {n1} Bilder, {g1:.2f} px")
pruef(max(abs(mit[i + 1][0] - mit[i][0]) for i in range(99))
      <= pm.HYPERLAPSE_KORR_TEMPO + 1e-9,
      "nach dem Bremsen darf kein Schritt mehr ueber dem Tempo liegen")
pruef(mit[-1][0] > 1.0, f"die Bremse darf nicht ganz abwuergen: {mit[-1][0]:.2f}")
# Schraeg heisst schraeg: Gebremst wird die Laenge des Schrittes, nicht
# jede Achse fuer sich - sonst bekaeme die Korrektur unterwegs eine
# andere Richtung als am Ziel.
schraeg = [(0.0, 0.0)] + [(3.0, 4.0)] * 99
sm, _g, _n = pm.korrektur_bremsen(schraeg)
pruef(abs(sm[1][0] * 4.0 - sm[1][1] * 3.0) < 1e-9,
      f"die Richtung stimmt nach dem Bremsen nicht: {sm[1]}")
pruef(abs(math.hypot(*sm[1]) - pm.HYPERLAPSE_KORR_TEMPO) < 1e-9,
      f"die Schrittlaenge stimmt nicht: {math.hypot(*sm[1]):.4f}")
# Mit ausgeschalteter Bremse bleibt alles, wie es war.
roh_b, g2, n2 = pm.korrektur_bremsen(sprung, tempo=0)
pruef(roh_b == sprung and g2 == 0.0 and n2 == 0,
      "ohne Tempogrenze darf nichts gebremst werden")

print("\n4d4) Zusammen: der Fall aus dem echten Video")
# 1440 Bilder, echte Drift 0,013 px je Bild, und ab Bild 600 messen die
# Marken ploetzlich 4,6 Bildpunkte mehr. Frueher rutschte das Bild
# deshalb in einem Fuenfzehntel-Stueck um 4,6 px; jetzt nicht mehr.
n_e = 1440
roh_e = [[-0.013 * i, 0.0, 0.0] for i in range(n_e)]
marken_e = [(i, (0.013 * i + (4.6 if i >= 600 else 0.0), 0.0))
            for i in range(15, n_e, 15)]


def korrtempo(spur):
    k = [spur[i][0] - roh_e[i][0] for i in range(n_e)]
    return max(abs(k[i + 1] - k[i]) for i in range(n_e - 1))


echt_g, echt_b = pm.korrektur_glaetten, pm.korrektur_bremsen
try:
    pm.korrektur_glaetten = lambda w, **k: (list(w), 0.0)
    pm.korrektur_bremsen = lambda f, **k: (list(f), 0.0, 0)
    frueher, _g, _i = pm.spur_abgleichen([list(z) for z in roh_e], marken_e, 1.0)
finally:
    pm.korrektur_glaetten, pm.korrektur_bremsen = echt_g, echt_b
jetzt, _g, info_e = pm.spur_abgleichen([list(z) for z in roh_e], marken_e, 1.0)
t_frueher, t_jetzt = korrtempo(frueher), korrtempo(jetzt)
print(f"   Tempo der Korrektur: frueher {t_frueher:.4f}, jetzt {t_jetzt:.4f} "
      f"px/Bild ({t_frueher / max(t_jetzt, 1e-9):.0f}-mal langsamer)")
pruef(t_jetzt <= pm.HYPERLAPSE_KORR_TEMPO + 1e-9,
      f"die Korrektur wandert noch zu schnell: {t_jetzt:.4f} px/Bild")
pruef(t_frueher > t_jetzt * 5,
      f"es ist nicht besser geworden: {t_frueher:.4f} gegen {t_jetzt:.4f}")
# Angekommen sein muss sie trotzdem.
pruef(abs(-jetzt[-1][0] - (0.013 * (n_e - 1) + 4.6)) < 0.2,
      f"die Korrektur kommt nicht mehr an: {-jetzt[-1][0]:.2f}")
pruef(info_e['gebremst_bilder'] > 0 and info_e['gebremst_faktor'] > 1,
      f"die Bremse haette hier greifen muessen: {info_e}")

# Und eine einzelne Fehlmessung faellt jetzt ganz heraus.
marken_a = [(i, (0.013 * i + (4.6 if i == 600 else 0.0), 0.0))
            for i in range(15, n_e, 15)]
aus_s, _g, info_a = pm.spur_abgleichen([list(z) for z in roh_e], marken_a, 1.0)
pruef(korrtempo(aus_s) < 0.001,
      f"die einzelne Fehlmessung wirkt noch: {korrtempo(aus_s):.4f} px/Bild")
pruef(abs(info_a['ausreisser'] - 4.6) < 0.01,
      f"der Ausreisser wird nicht gemeldet: {info_a}")

# Streuen die Punkte, ist etwas anderes gefunden worden - dann nichts.
bild_a = (np.random.RandomState(1).rand(200, 200) * 255).astype(np.uint8)
pkt = cv2.goodFeaturesToTrack(bild_a, 40, 0.01, 4)
pruef(pm.abgleich_messen(None, pkt, bild_a, (0, 0)) is None,
      "ohne Vorlage darf nichts gemessen werden")
pruef(pm.abgleich_messen(bild_a, pkt[:2], bild_a, (0, 0)) is None,
      "mit zwei Punkten darf nichts gemessen werden")
lage = pm.abgleich_messen(bild_a, pkt, bild_a, (0, 0))
pruef(lage is not None and abs(lage[0]) < 0.5 and abs(lage[1]) < 0.5,
      f"dasselbe Bild muss Versatz null ergeben: {lage}")
rauschen = (np.random.RandomState(9).rand(200, 200) * 255).astype(np.uint8)
pruef(pm.abgleich_messen(bild_a, pkt, rauschen, (0, 0)) is None,
      "in reinem Rauschen darf der Abgleich nichts zu finden glauben")

print("\n5) Die Unschaerfe faengt erst hinter dem Oval an")

def schaerfe(img, x, y, r=30):
    """Wie stark das Bild in einem Fleck schwankt - je weicher, desto kleiner."""
    a = img[max(0, y - r):y + r, max(0, x - r):x + r]
    return float(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).std())

schach = np.zeros((H, B, 3), np.uint8)
kach = 10
for yy in range(0, H, kach):
    for xx in range(0, B, kach):
        if ((xx // kach) + (yy // kach)) % 2 == 0:
            schach[yy:yy + kach, xx:xx + kach] = 255
mx, my = 400, 370
hx, hy = 160, 130      # halbe Achsen des Ovals
weich = pm.zoom_unschaerfe(schach, mx, my, pm.HYPERLAPSE_UNSCHAERFE_MAX,
                           kasten=(hx, hy))
s_roh = schaerfe(schach, mx, my)

# Im Rahmen muss alles scharf bleiben - nicht nur in der Mitte. Genau
# daran hat es gefehlt: Ohne Rahmen war schon das eingerahmte Objekt
# verwischt, weil die Streifen vom Mittelpunkt an wachsen.
for px, py, wo in ((mx, my, "Mitte"),
                   (mx - hx + 45, my, "linker Rand innen"),
                   (mx + hx - 45, my, "rechter Rand innen"),
                   (mx, my - hy + 45, "oben innen"),
                   (mx + hx * 0.6, my + hy * 0.6, "schraeg innen")):
    s = schaerfe(weich, int(px), int(py))
    pruef(s > s_roh * 0.9,
          f"im Oval ({wo}) ist das Bild nicht mehr scharf: {s:.1f} von {s_roh:.1f}")

# Draussen muss sie greifen - und bis zum Rand immer weiter zunehmen.
# Genau daran fehlte es: Die Maske war eine halbe Ovalbreite hinter dem
# Oval schon voll ausgefahren, danach wuchs nur noch die Streifenlaenge,
# und das Ergebnis wirkte draussen ueberall gleich stark verwischt.
stufenfolge = [schaerfe(weich, int(mx + hx * k), my)
               for k in (1.4, 2.0, 2.8, 3.6, 4.3)]
pruef(stufenfolge[0] < s_roh * 0.95,
      f"knapp hinter dem Oval fehlt die Unschaerfe: "
      f"{stufenfolge[0]:.1f} von {s_roh:.1f}")
pruef(all(a > b for a, b in zip(stufenfolge, stufenfolge[1:])),
      f"die Unschaerfe nimmt nach aussen nicht stetig zu: "
      f"{[round(v, 1) for v in stufenfolge]}")
pruef(stufenfolge[-1] < stufenfolge[0] * 0.4,
      f"am Rand fehlt die Abstufung zu richtig unscharf: "
      f"{stufenfolge[0]:.1f} aussen noch {stufenfolge[-1]:.1f}")

# Die Masken selbst
m, mweich = pm.anker_masken(B, H, mx, my, hx, hy)
pruef(m.shape == (H, B), f"Maske hat die falsche Form: {m.shape}")
pruef(float(m[my, mx]) == 0.0, "in der Mitte darf die Maske nicht wirken")
pruef(float(m[my, mx + hx - 2]) == 0.0,
      "bis zum Ovalrand muss die Maske null bleiben")
# Und in der Diagonale genauso: Ein Rechteck liesse hier vier Zipfel
# Schaerfe stehen, weil seine Ecken 1,41-mal so weit draussen liegen.
d = 0.707
pruef(float(m[int(my + hy * d * 0.95), int(mx + hx * d * 0.95)]) == 0.0,
      "schraeg im Oval muss die Maske auch null sein")
# Schraeg und gerade muss bei gleichem Ovalabstand dasselbe herauskommen -
# sonst waere es doch wieder ein Rechteck.
pruef(abs(float(m[int(my + hy * d * 2.0), int(mx + hx * d * 2.0)])
          - float(m[my, int(mx + hx * 2.0)])) < 0.02,
      "schraeg und gerade muessen bei gleichem Ovalabstand gleich sein")
pruef(0.0 < float(m[my, int(mx + hx * 1.2)]) < 1.0,
      "kurz hinter dem Rahmen muss die Maske anlaufen, nicht springen")
# Die Maske laeuft bis zur entferntesten Bildecke durch - nur dort ist
# sie voll. Das ist der Unterschied zu vorher.
# Die Streifen sind der eigentliche Effekt. Sie muessen gleich hinter
# dem Oval zu sehen sein und bei doppeltem Ovalabstand voll da sein -
# dort soll es aussehen wie ein Zoom auf den Ankerpunkt. Wuerden sie,
# wie einmal gerechnet, nie ueber ein Viertel kommen, saehe das
# Ergebnis nach Nebel aus und nicht nach einem Zoom.
reihe_raus = [float(m[my, int(mx + hx * k)]) for k in (1.0, 1.4, 2.0, 2.8)]
pruef(all(a < b for a, b in zip(reihe_raus, reihe_raus[1:])),
      f"die Streifenmaske muss nach aussen steigen: "
      f"{[round(v, 2) for v in reihe_raus]}")
pruef(reihe_raus[1] > 0.1,
      f"gleich hinter dem Oval fehlen die Streifen: {reihe_raus[1]:.2f}")
pruef(reihe_raus[-1] > 0.85,
      f"bei knapp drei Ovalradien muessen die Streifen voll da sein: "
      f"{reihe_raus[-1]:.2f}")

# Die zweite Maske - das richtige Weichsein - laeuft dagegen ueber den
# ganzen Weg bis zur entferntesten Bildecke und ist nur dort voll.
ecken = {(y, x): float(mweich[y, x]) for y in (0, H - 1) for x in (0, B - 1)}
pruef(max(ecken.values()) > 0.9,
      f"in der entferntesten Bildecke muss weichgezeichnet werden: {ecken}")
weit = [float(mweich[my, int(mx + hx * k)]) for k in (1.4, 2.8, 4.0)]
pruef(all(a < b for a, b in zip(weit, weit[1:])),
      f"die Weichzeichnung muss nach aussen steigen: {[round(v,3) for v in weit]}")
pruef(weit[0] < 0.05,
      f"nahe am Oval darf noch nicht weichgezeichnet werden: {weit[0]:.3f}")
pruef(float(mweich[my, mx]) == 0.0, "im Oval darf nicht weichgezeichnet werden")

print("\n5b) Stufenzahl und Weichzeichnung ganz aussen")
# Eine feste Stufenzahl reichte nicht: Am Bildrand ist der Weg, ueber den
# ein Punkt verschmiert, so lang, dass acht Fassungen als einzelne
# Geisterbilder nebeneinander zu sehen waren.
pruef(pm.zoom_stufen(0.30, 1280, 720) > pm.zoom_stufen(0.08, 1280, 720),
      "mehr Staerke muss mehr Stufen geben")
pruef(pm.zoom_stufen(0.30, 3840, 2160) <= 28,
      "die Stufenzahl darf nicht ausufern")
pruef(pm.zoom_stufen(0.01, 320, 240) >= 8,
      "unter acht Stufen darf es nie gehen")
# Die Weichzeichnung ganz aussen: ohne sie blieben nur Striche, und
# Striche sehen am Rand zwar laenger, aber nicht unschaerfer aus.
glatt = pm._defokus(schach, pm.HYPERLAPSE_UNSCHAERFE_MAX)
pruef(schaerfe(glatt, 400, 300) < schaerfe(schach, 400, 300) * 0.25,
      "die Weichzeichnung fuer den Rand wirkt nicht")
pruef(glatt.shape == schach.shape and glatt.dtype == np.uint8,
      "die Weichzeichnung aendert Form oder Typ")
pruef(pm._defokus(schach, 0.0) is schach,
      "ohne Staerke darf nicht weichgezeichnet werden")
pruef(float(m.max()) <= 1.0 and float(m.min()) >= 0.0,
      "die Maske liegt nicht zwischen 0 und 1")
# Weicher Uebergang: kein Sprung von einem Bildpunkt zum naechsten
reihe = m[my, mx:]
pruef(float(np.max(np.abs(np.diff(reihe)))) < 0.06,
      "die Maske hat eine harte Kante - das Oval waere als Umriss zu sehen")

gleich = pm.zoom_unschaerfe(schach, mx, my, 0.0, kasten=(hx, hy))
pruef(np.array_equal(gleich, schach),
      "Staerke 0 muss das Bild unveraendert lassen")
pruef(weich.dtype == np.uint8 and weich.shape == schach.shape,
      "die Unschaerfe darf Form und Typ des Bildes nicht aendern")

print("\n6) Nach dem Nachschieben steht das Haus still")
# Das ist die Probe aufs Ganze: dieselbe Rechnung wie im Videobau.
mitten = []
for i, p in enumerate(files):
    img = cv2.imread(p)
    dx, dy, da = versatz[i]
    zoom = pm.hyperlapse_zoom(versatz, B, H)
    m = np.zeros((2, 3), np.float32)
    m[0, 0] = math.cos(da) * zoom
    m[0, 1] = -math.sin(da) * zoom
    m[1, 0] = math.sin(da) * zoom
    m[1, 1] = math.cos(da) * zoom
    m[0, 2] = dx * zoom + (1.0 - zoom) * B / 2.0
    m[1, 2] = dy * zoom + (1.0 - zoom) * H / 2.0
    fertig = cv2.warpAffine(img, m, (B, H), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    # Wo liegt die helle Hausflaeche jetzt?
    grau = cv2.cvtColor(fertig, cv2.COLOR_BGR2GRAY)
    maske = (grau > 170).astype(np.uint8)
    mom = cv2.moments(maske, binaryImage=True)
    mitten.append((mom['m10'] / mom['m00'], mom['m01'] / mom['m00']))

sx = max(abs(a[0] - mitten[0][0]) for a in mitten)
sy = max(abs(a[1] - mitten[0][1]) for a in mitten)
pruef(sx < 2.0 and sy < 2.0,
      f"das Haus wandert noch um ({sx:.1f}, {sy:.1f}) Punkte, hoechstens 2 erlaubt")
# Gegenprobe: ohne Nachschieben wandert es weit.
roh = []
for p in (files[0], files[-1]):
    grau = cv2.cvtColor(cv2.imread(p), cv2.COLOR_BGR2GRAY)
    mom = cv2.moments((grau > 170).astype(np.uint8), binaryImage=True)
    roh.append(mom['m10'] / mom['m00'])
pruef(abs(roh[1] - roh[0]) > 40,
      "die Gegenprobe taugt nicht - ohne Hyperlapse muesste das Haus weit wandern")

# ------------------------------------------------------------- Einbau
print("\n9) Der ganze Lauf - beide Renderstrecken")
# Das hier ist die Pruefung, die gefehlt hat. Alle anderen pruefen
# Einzelteile oder Zeichenketten im Quelltext; dass der Hyperlapse im
# fertigen Video ankommt, sagte keine. Die JPG- und die RAW-Strecke
# entscheiden getrennt voneinander, ob verschoben wird - beim Einbau
# bekam nur die JPG-Strecke den Hyperlapse ab, und wer RAW entwickelte,
# sah nichts davon und erhielt nicht einmal eine Meldung.


def serie_mit_haus(ordner, n=12):
    """Bewegter Hintergrund, ruhiges Haus - gut fuer Auge und Messung."""
    shutil.rmtree(ordner, ignore_errors=True)
    os.makedirs(ordner)
    br, ho = 960, 640
    namen = []
    rng = np.random.RandomState(5)
    grund = rng.randint(30, 70, (ho, br, 3)).astype(np.uint8)
    for i in range(n):
        bild = grund.copy()
        for k in range(40):
            x = (k * 53 + i * 9) % br
            cv2.circle(bild, (x, 120 + (k * 37) % (ho - 200)), 6,
                       (240, 240, 250), -1)
        x = int(380 + i * 4.0)
        cv2.rectangle(bild, (x, 250), (x + 170, 400), (215, 210, 200), -1)
        for j in range(1, 4):
            cv2.line(bild, (x + j * 42, 250), (x + j * 42, 400), (30, 30, 35), 3)
            cv2.line(bild, (x, 250 + j * 37), (x + 170, 250 + j * 37), (30, 30, 35), 3)
        pfad = os.path.join(ordner, f"IMG_{i:03d}.jpg")
        cv2.imwrite(pfad, bild)
        namen.append(pfad)
    return namen, (380 / br, 250 / ho, 170 / br, 150 / ho)


def erstes_bild(pfad):
    kamera = cv2.VideoCapture(pfad)
    da, bild = kamera.read()
    kamera.release()
    return bild if da else None


o = os.path.join(tmp, "e2e_jpg")
dateien, anker = serie_mit_haus(o)
e = lauf(parameter(o, dateien, engine='jpg', make_video=True,
                   hyper_anker=anker, hyper_unschaerfe=85, width=640))
pruef(e.ok(), f"JPG-Strecke scheitert: {e.fehler[:1]}")
prot = "\n".join(e.log)
pruef("Ankerpunkt verfolgt" in prot,
      "JPG-Strecke: der Ankerpunkt wird gar nicht verfolgt")
pruef("weichgezeichnet: 85 %" in prot,
      "JPG-Strecke: keine Meldung, was mit dem Hintergrund geschieht")
vids = videos(o)
pruef(len(vids) == 1, f"JPG-Strecke: kein Video entstanden ({vids})")
bild = erstes_bild(vids[0]) if vids else None
pruef(bild is not None, "JPG-Strecke: das Video laesst sich nicht lesen")
if bild is not None:
    grau = cv2.cvtColor(bild, cv2.COLOR_BGR2GRAY)
    ho, br = grau.shape
    innen = float(grau[int(ho * 0.42):int(ho * 0.68), int(br * 0.41):int(br * 0.59)].std())
    aussen = float(grau[int(ho * 0.42):int(ho * 0.68), 8:int(br * 0.18)].std())
    pruef(innen > 40,
          f"JPG-Strecke: im Oval ist nichts Scharfes mehr (std {innen:.0f})")
    pruef(aussen < innen * 0.5,
          f"JPG-Strecke: der Hintergrund ist nicht weichgezeichnet "
          f"(aussen {aussen:.0f}, innen {innen:.0f})")

# Dieselbe Serie ueber die RAW-Strecke. Die nachgebaute Engine entwickelt
# die JPGs, der Weg durch _run_raw_pass2 ist aber derselbe wie bei RAW.
o2 = os.path.join(tmp, "e2e_raw")
dateien2, anker2 = serie_mit_haus(o2)
for f in dateien2:
    io.open(f + ".xmp", "w").write('<x xmp:Rating="5"></x>')
e2 = lauf(parameter(o2, dateien2, raw_mode='pass2', engine='rt',
                    art_cli_path=RT_CLI, make_video=True,
                    hyper_anker=anker2, hyper_unschaerfe=85, width=640))
prot2 = "\n".join(e2.log)
pruef("Ankerpunkt verfolgt" in prot2,
      "RAW-Strecke: der Ankerpunkt wird nicht verfolgt - genau das war der Fehler")
pruef("weichgezeichnet: 85 %" in prot2,
      "RAW-Strecke: keine Meldung ueber den Hintergrund")
# Und auch hier im fertigen Bild nachmessen, nicht nur im Protokoll.
# Beim ersten Mal stand hier nur die Protokollpruefung - die haette
# gegriffen, wenn die RAW-Strecke zwar meldet, aber nicht weichzeichnet.
vids2 = videos(o2)
pruef(len(vids2) == 1, f"RAW-Strecke: kein Video entstanden ({vids2})")
bild2 = erstes_bild(vids2[0]) if vids2 else None
pruef(bild2 is not None, "RAW-Strecke: das Video laesst sich nicht lesen")
if bild2 is not None:
    grau2 = cv2.cvtColor(bild2, cv2.COLOR_BGR2GRAY)
    ho2, br2 = grau2.shape
    innen2 = float(grau2[int(ho2*0.42):int(ho2*0.68), int(br2*0.41):int(br2*0.59)].std())
    aussen2 = float(grau2[int(ho2*0.42):int(ho2*0.68), 8:int(br2*0.18)].std())
    pruef(innen2 > 40,
          f"RAW-Strecke: im Oval ist nichts Scharfes mehr (std {innen2:.0f})")
    pruef(aussen2 < innen2 * 0.5,
          f"RAW-Strecke: der Hintergrund ist nicht weichgezeichnet "
          f"(aussen {aussen2:.0f}, innen {innen2:.0f})")

# Dritte Strecke: die Schnellvorschau. Sie wendete Bildausschnitt und
# Kamerafahrt an, aber weder Stabilisierung noch Hyperlapse - und sagte
# nichts davon. Wer sie ansah, um das Ergebnis zu beurteilen, bekam
# genau den Teil nicht zu sehen, um den es ihm ging.
o4 = os.path.join(tmp, "e2e_schnell")
dateien4, anker4 = serie_mit_haus(o4)
p4 = parameter(o4, dateien4, engine='jpg', make_video=True,
               hyper_anker=anker4, hyper_unschaerfe=85, width=640)
p4['mode'] = 'schnell'
e4 = lauf(p4)
prot4 = "\n".join(e4.log)
pruef("Ankerpunkt verfolgt" in prot4,
      "Schnellvorschau: der Ankerpunkt wird nicht verfolgt")
pruef("weichgezeichnet: 85 %" in prot4,
      "Schnellvorschau: keine Meldung ueber den Hintergrund")
vids4 = videos(o4)
bild4 = erstes_bild(vids4[0]) if vids4 else None
pruef(bild4 is not None, f"Schnellvorschau: kein lesbares Video ({vids4})")
if bild4 is not None:
    g4 = cv2.cvtColor(bild4, cv2.COLOR_BGR2GRAY)
    h4, b4 = g4.shape
    innen4 = float(g4[int(h4*0.42):int(h4*0.68), int(b4*0.41):int(b4*0.59)].std())
    aussen4 = float(g4[int(h4*0.42):int(h4*0.68), 8:int(b4*0.18)].std())
    pruef(aussen4 < innen4 * 0.6,
          f"Schnellvorschau: der Hyperlapse schlaegt nicht durch "
          f"(aussen {aussen4:.0f}, innen {innen4:.0f})")

# Auch wenn gar kein Video gerendert werden soll, baut die
# Schnellvorschau eines - und muss dabei genauso stabilisieren.
o5 = os.path.join(tmp, "e2e_schnell_ohne")
dateien5, anker5 = serie_mit_haus(o5, n=10)
p5 = parameter(o5, dateien5, engine='jpg', make_video=False,
               hyper_anker=anker5, hyper_unschaerfe=50, width=640)
p5['mode'] = 'schnell'
e5 = lauf(p5)
pruef("Ankerpunkt verfolgt" in "\n".join(e5.log),
      "Schnellvorschau ohne Videoauftrag: nicht stabilisiert")

# Und ohne Unschaerfe muss es auch dastehen, statt still zu bleiben.
o3 = os.path.join(tmp, "e2e_ohne")
dateien3, anker3 = serie_mit_haus(o3, n=8)
e3 = lauf(parameter(o3, dateien3, engine='jpg', make_video=True,
                    hyper_anker=anker3, hyper_unschaerfe=0, width=640))
pruef("Hintergrund bleibt scharf" in "\n".join(e3.log),
      "ohne Unschaerfe muss das Protokoll es trotzdem sagen")

print("\n10) Der Probelauf")
# Der Probelauf soll in Sekunden zeigen, was ein ganzer Lauf erst nach
# Stunden zeigt. Hier wird er ohne Oberflaeche durchgerechnet: Sein
# Faden laeuft einfach der Reihe nach ab.
op = os.path.join(tmp, "probe")
dateien_p, anker_p = serie_mit_haus(op, n=30)
probe = pm.HyperlapseProbe(dateien_p, anker_p, 100, 85, breite=480, anzahl=12)
ergebnis = {}
probe.fertig.connect(lambda m, o, z: ergebnis.update(
    {'mit': m, 'ohne': o, 'zahlen': z}))
fehler = []
probe.schiefgelaufen.connect(lambda s: fehler.append(s))
t0 = time.time()
probe.run()
dauer = time.time() - t0

pruef(not fehler, f"der Probelauf ist gescheitert: {fehler}")
pruef('mit' in ergebnis, "der Probelauf hat nichts geliefert")
if 'mit' in ergebnis:
    mit, ohne, zahlen = ergebnis['mit'], ergebnis['ohne'], ergebnis['zahlen']
    pruef(len(mit) == len(ohne) == 12,
          f"es muessen zwoelf Bilder sein, sind {len(mit)} und {len(ohne)}")
    pruef(zahlen['von'] == 30 and zahlen['bilder'] == 12,
          f"die Zahlen stimmen nicht: {zahlen}")
    pruef(zahlen['zoom'] > 1.0 and zahlen['beschnitt'] > 0,
          f"ohne Beschnitt waere nichts auszugleichen: {zahlen}")
    pruef(dauer < 20, f"der Probelauf darf nicht lange dauern, war {dauer:.1f}s")

    def haus_mitte(bild):
        grau = cv2.cvtColor(bild, cv2.COLOR_BGR2GRAY)
        mom = cv2.moments((grau > 170).astype(np.uint8), binaryImage=True)
        return mom['m10'] / mom['m00'] if mom['m00'] else None

    mitten_mit = [haus_mitte(b) for b in mit]
    mitten_ohne = [haus_mitte(b) for b in ohne]
    pruef(all(m is not None for m in mitten_mit + mitten_ohne),
          "das Haus ist in den Probebildern nicht zu finden")
    if all(m is not None for m in mitten_mit + mitten_ohne):
        wandert_mit = max(mitten_mit) - min(mitten_mit)
        wandert_ohne = max(mitten_ohne) - min(mitten_ohne)
        pruef(wandert_ohne > 15,
              f"die Gegenprobe taugt nicht - ohne Hyperlapse muesste das "
              f"Haus wandern ({wandert_ohne:.1f})")
        pruef(wandert_mit < wandert_ohne * 0.25,
              f"im Probelauf steht das Haus nicht still "
              f"({wandert_mit:.1f} gegen {wandert_ohne:.1f} ohne)")

# Mit lockerer Festigkeit darf es wandern - aber weniger als ohne.
probe2 = pm.HyperlapseProbe(dateien_p, anker_p, 0, 0, breite=480, anzahl=12)
erg2 = {}
probe2.fertig.connect(lambda m, o, z: erg2.update({'mit': m, 'zahlen': z}))
probe2.run()
pruef('mit' in erg2, "der lockere Probelauf hat nichts geliefert")
if 'mit' in erg2 and 'mit' in ergebnis:
    pruef(erg2['zahlen']['zoom'] <= ergebnis['zahlen']['zoom'],
          f"lockerer muss hoechstens so viel beschneiden: "
          f"{erg2['zahlen']['zoom']:.3f} gegen {ergebnis['zahlen']['zoom']:.3f}")

# Abbrechen muss wirken und darf keinen Fehler melden.
probe3 = pm.HyperlapseProbe(dateien_p, anker_p, 100, 0, breite=480, anzahl=12)
fehler3, fertig3 = [], []
probe3.schiefgelaufen.connect(lambda s: fehler3.append(s))
probe3.fertig.connect(lambda *a: fertig3.append(a))
probe3.abbrechen()
probe3.run()
pruef(not fehler3 and not fertig3,
      f"ein Abbruch darf weder melden noch liefern: {fehler3} {fertig3}")

print("\n10b) Der Probelauf-Faden wird richtig beendet")
# Hier lag ein echter Fehler: Wurde ein Regler geschoben, waehrend der
# Probelauf noch rechnete, brach ihn niemand ab - der Film lief ja noch
# nicht. Beim naechsten Start wurde die Referenz auf den laufenden Faden
# ueberschrieben, Qt zerstoerte einen laufenden Faden, und danach ging im
# Fenster nichts mehr.


class _FadenAttrappe:
    """Tut so, als waere sie ein QThread, und schreibt mit."""

    def __init__(self, laeuft=True):
        self._laeuft = laeuft
        self.abgebrochen = False
        self.gewartet = 0
        self.getrennt = 0
        self.fertig = self.schritt = self.schiefgelaufen = self.finished = self

    def disconnect(self):
        self.getrennt += 1

    def isRunning(self):
        return self._laeuft

    def abbrechen(self):
        self.abgebrochen = True
        self._laeuft = False

    def wait(self, ms):
        self.gewartet = ms
        return True


class _Knopf:
    def __init__(self):
        self.text, self.an = "", True

    def setText(self, s):
        self.text = s

    def setEnabled(self, b):
        self.an = b

    def setVisible(self, b):
        self.an = b


class _FensterAttrappe:
    _de = True
    _probe_stoppen = pm.HyperlapseDialog._probe_stoppen
    _film_anhalten = pm.HyperlapseDialog._film_anhalten
    _film_verwerfen = pm.HyperlapseDialog._film_verwerfen

    def __init__(self, probe=None, film=None):
        self._probe = probe
        self._film = list(film or [])
        self._film_roh = []
        self.btn_probe = _Knopf()
        self.chk_vergleich = _Knopf()
        self.roi = _Knopf()
        self.lbl_probe = _Knopf()
        self._film_timer = _Knopf()
        self._film_timer.stop = lambda: None
        self.vorschauen = 0

    def _vorschau(self):
        self.vorschauen += 1


faden = _FadenAttrappe(laeuft=True)
fenster = _FensterAttrappe(probe=faden)        # rechnet, kein Film
fenster._film_verwerfen()
pruef(faden.abgebrochen,
      "ein noch rechnender Probelauf wird beim Reglerschieben nicht "
      "abgebrochen - genau das war der Fehler")
pruef(faden.gewartet > 0, "es wird nicht auf das Ende des Fadens gewartet")
pruef(faden.getrennt == 4,
      f"die Verbindungen werden nicht geloest ({faden.getrennt} von 4) - "
      "ein spaetes Ergebnis gehoerte zu den alten Einstellungen")
pruef(fenster._probe is None,
      "die Referenz auf den Faden bleibt stehen und wird spaeter ueberschrieben")
pruef("geändert" in fenster.lbl_probe.text,
      f"der Nutzer erfaehrt nicht, dass sein Probelauf verfiel: "
      f"{fenster.lbl_probe.text!r}")

# Laeuft ein Film, muss er anhalten und das Oval zurueckkommen.
faden2 = _FadenAttrappe(laeuft=False)
fenster2 = _FensterAttrappe(probe=faden2, film=[1, 2, 3])
fenster2.roi.an = False                        # waehrend des Films versteckt
fenster2._film_verwerfen()
pruef(not fenster2._film, "der Film laeuft weiter")
pruef(fenster2.roi.an, "das Oval bleibt nach dem Film verschwunden")
pruef("Probelauf" in fenster2.btn_probe.text,
      f"der Knopf sagt noch 'anhalten': {fenster2.btn_probe.text!r}")

# Ein fertiger Faden ohne Film wird still weggeraeumt, ohne Meldung.
faden3 = _FadenAttrappe(laeuft=False)
fenster3 = _FensterAttrappe(probe=faden3)
fenster3._film_verwerfen()
pruef(fenster3._probe is None, "ein fertiger Faden bleibt liegen")
pruef(fenster3.lbl_probe.text == "",
      f"ein fertiger Faden soll keine Meldung ausloesen: "
      f"{fenster3.lbl_probe.text!r}")

# Und gar nichts da: nichts tun, auch keine Vorschau neu rechnen.
fenster4 = _FensterAttrappe()
fenster4._film_verwerfen()
pruef(fenster4.vorschauen == 0,
      "ohne Probelauf darf das Reglerschieben nichts zusaetzlich auslosen")

print("\n7) Verdrahtung im Programm")
quelle = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()

pruef("def _hyper_melden" in quelle, "die Meldung ueber die Spur fehlt")
pruef("self._hyper_melden(versatz, verloren, len(video_files), masse,\n"
      "                               abgleich)" in quelle,
      "die Meldung wird nicht aufgerufen")
pruef("def _versatz_bestimmen" in quelle,
      "die Entscheidung Hyperlapse/Stabilisierung hat keine eigene Stelle")
# Beide Renderstrecken muessen dieselbe Stelle fragen. Stuende die
# Entscheidung zweimal da, koennte eine davon wieder etwas verpassen.
pruef(quelle.count("stab_diffs = self._versatz_bestimmen(") == 3,
      "nicht alle drei Strecken (JPG, RAW, Schnellvorschau) fragen dieselbe Stelle")
pruef("immer=True)" in quelle,
      "die Schnellvorschau bliebe bei abgeschaltetem Video unstabilisiert")
# Verfolgt wird an genau zwei Stellen: in der gemeinsamen Entscheidung
# fuer alle Renderstrecken und im Probelauf. Keine Strecke darf sich
# daran vorbeimogeln.
pruef(quelle.count("hyperlapse_spur(") == 3,
      "hyperlapse_spur wird woanders aufgerufen als in der Entscheidung "
      "und im Probelauf")
pruef(quelle.count("calculate_stabilization(") == 2,
      "calculate_stabilization darf nur an einer Stelle aufgerufen werden")
pruef("if p.get('hyper_anker'):" in quelle
      and quelle.index("if p.get('hyper_anker'):")
      < quelle.index("        if p['stabilize']:"),
      "der Hyperlapse muss vor der Stabilisierung entschieden werden")
pruef("m[0, 2] = dx * zoom + (1.0 - zoom) * b / 2.0" in quelle,
      "der Versatz wird nicht mitgezoomt - der Anker wandert langsam davon")
# Die Verzerrung darf nur einmal im Programm stehen. Sonst bekommt die
# naechste Strecke, die sie braucht, eine Kopie - und die Feinheit mit
# dem mitgezoomten Versatz geht dort wieder verloren.
pruef(quelle.count("def versatz_anwenden") == 1
      and quelle.count("m[0, 2] = dx * zoom") == 1,
      "die Verzerrung steht mehrfach im Programm")
pruef(quelle.count("def anker_lage") == 1,
      "die Lage des Ovals wird mehrfach gerechnet")
pruef("def abgleich_messen" in quelle and "def spur_abgleichen" in quelle,
      "die Driftkorrektur fehlt")
pruef("cv2.OPTFLOW_USE_INITIAL_FLOW" in quelle,
      "ohne Startwert findet der Abgleich ueber hunderte Bilder nichts")
pruef("streuung > HYPERLAPSE_ABGLEICH_STREUUNG" in quelle,
      "ohne Streuungspruefung glaubt der Abgleich jedem Fund")
pruef("HYPERLAPSE_ABGLEICH_MAX * max(klein.shape)" in quelle,
      "eine unsinnig grosse Berichtigung wird nicht abgewiesen")
pruef("elif ref_bild is not None:" in quelle,
      "die zweite Rueckfallebene fehlt")
pruef("Driftkorrektur" in quelle,
      "das Protokoll sagt nichts ueber die Driftkorrektur")
pruef(quelle.count("def _versatz_anwenden") == 1
      and quelle.count("self._versatz_anwenden(") == 2,
      "Videobau und Schnellvorschau benutzen nicht dieselbe Verzerrung")
pruef("getattr(self, '_stab_zoom', 1.03)" in quelle,
      "der Videobau nimmt noch den festen Zoom von 3 Prozent")
pruef("self._stab_zoom = hyperlapse_zoom(versatz, *masse)" in quelle,
      "der Zoom wird nicht aus der Spur gerechnet")
pruef("def _anker_im_bild" in quelle,
      "ohne die Lage des Ankers kann die Unschaerfe nicht zentriert werden")
pruef("def _hyper_weich" in quelle, "die Unschaerfe wird nicht angewandt")
pruef("kasten=(anker[2] * sx, anker[3] * sy))" in quelle,
      "der Videobau reicht die Rahmengroesse nicht durch - die Unschaerfe "
      "wuerde schon im Rahmen anfangen")
pruef("hx, hy = b * self.img_w / 2.0, h * self.img_h / 2.0" in quelle
      and "kasten=(hx, hy))" in quelle,
      "die Vorschau im Dialog reicht die Groesse des Ovals nicht durch")
pruef("ab * breite / 2.0 * zoom, ah * hoehe / 2.0 * zoom)" in quelle,
      "die Rahmengroesse wird nicht mitgezoomt")
pruef("(Hyperlapse)" not in quelle,
      "der Zusatz (Hyperlapse) steht doppelt - die Ueberschrift sagt es schon")
pruef(quelle.count("self._hyper_weich(fertig, anker") == 3,
      "die Unschaerfe muss an allen drei Ausgaengen des Ausschnitts haengen")
pruef("class HyperlapseDialog" in quelle, "der Dialog zum Einrahmen fehlt")
pruef("def _open_hyperlapse_dialog" in quelle, "der Knopf oeffnet nichts")
pruef("'hyper_anker': self.hyper_anker," in quelle,
      "der Ankerpunkt steht nicht im Auftrag")
pruef("'hyper_unschaerfe': self.hyper_unschaerfe," in quelle,
      "die Unschaerfe steht nicht im Auftrag")
pruef("'hyper_anker': None, 'hyper_unschaerfe': 0," in quelle,
      "die Grundstellung kennt die neuen Werte nicht")
pruef("self.chk_stab.setEnabled(not an)" in quelle,
      "Stabilisierung und Hyperlapse muessen sich ausschliessen")
pruef("if an and self.chk_stab.isChecked():" in quelle,
      "ein gesetzter Anker muss die Stabilisierung abwaehlen")
pruef("def _hyper_status_setzen" in quelle, "das Schild am Knopf fehlt")

print("\n7b) Der Probelauf haengt richtig im Fenster")
pruef("class HyperlapseProbe" in quelle, "der Probelauf-Faden fehlt")
pruef("self.btn_probe.clicked.connect(self._probelauf)" in quelle,
      "der Knopf fuer den Probelauf ist nicht angeschlossen")
pruef("self._film_timer.timeout.connect(self._film_weiter)" in quelle,
      "die Schleife wird nicht abgespielt")
# Nach einer Reglerbewegung gilt das Gezeigte nicht mehr. Bliebe es
# stehen, waere es schlimmer als gar keine Vorschau.
# Beide Regler und das Ziehen des Ovals muessen einen alten Probelauf
# verwerfen - sonst steht ein Bild im Fenster, das nicht mehr gilt.
pruef(quelle.count("self._film_verwerfen()") == 3,
      "nicht jede Aenderung verwirft den alten Probelauf")
pruef("self.chk_vergleich.toggled.connect(self._film_weiter)" in quelle,
      "der Vergleich mit und ohne fehlt")
pruef("probe.abbrechen()" in quelle and "probe.wait(3000)" in quelle,
      "der Faden wird nicht beendet und abgewartet")
pruef(quelle.count("self._probe_stoppen()") >= 4,
      "nicht ueberall wird der Faden ordentlich beendet")
pruef("def done(self, ergebnis)" in quelle
      and "self._probe_stoppen()" in quelle.split("def done(self, ergebnis)")[1][:200],
      "beim Schliessen des Fensters bleibt der Faden laufen")
pruef("self._videodateien()" in quelle.split("def _open_hyperlapse_dialog")[1][:700],
      "dem Fenster werden die Bilder der Serie nicht mitgegeben")
pruef("schnell_bild_laden(pfad, self.breite)" in quelle,
      "der Probelauf entwickelt die Bilder, statt die Kameravorschau zu nehmen")
pruef("anzahl=100" in quelle,
      "der Probelauf nimmt nicht hundert Bilder")
# Die Auswahl muss die ganze Serie abdecken, nicht nur ihren Anfang -
# sonst sagt der gemessene Beschnitt nichts ueber das fertige Video.
auswahl = pm.HyperlapseProbe([f"b{i:04d}" for i in range(423)],
                             (0.4, 0.4, 0.2, 0.2), 100, 0)._auswahl()
pruef(len(auswahl) == 100, f"es muessen hundert Bilder sein, sind {len(auswahl)}")
pruef(auswahl[0] == "b0000" and auswahl[-1] == "b0422",
      f"erstes und letztes Bild muessen dabei sein: {auswahl[0]}, {auswahl[-1]}")
pruef(len(set(auswahl)) == 100, "die Auswahl enthaelt Doppelte")
abstaende = {int(auswahl[i + 1][1:]) - int(auswahl[i][1:]) for i in range(99)}
pruef(max(abstaende) - min(abstaende) <= 1,
      f"die Bilder liegen nicht gleichmaessig verteilt: {sorted(abstaende)}")
# Kurze Serien werden ganz genommen, nicht ausgeduennt.
pruef(len(pm.HyperlapseProbe([f"b{i}" for i in range(30)],
                             (0.4, 0.4, 0.2, 0.2), 100, 0)._auswahl()) == 30,
      "eine kurze Serie muss vollstaendig genommen werden")
pruef("'hyper_fest': self.hyper_fest," in quelle,
      "die Festigkeit steht nicht im Auftrag")
pruef("'hyper_fest': 100, 'diag': False," in quelle,
      "die Grundstellung kennt die Festigkeit nicht")
pruef("self.sl_fest = QtWidgets.QSlider" in quelle,
      "der Regler fuer die Festigkeit fehlt")
pruef("self.sl_fest.valueChanged.connect(self._fest_geschoben)" in quelle,
      "der Regler ist nicht angeschlossen")
pruef("self.hyper_fest = dlg.fest if dlg.anker else 100" in quelle,
      "die Einstellung wird aus dem Fenster nicht uebernommen")
pruef("hyperlapse_festigkeit(\n                versatz, float(p.get('hyper_fest', 100)) / 100.0)"
      in quelle,
      "die Festigkeit wird im Ablauf nicht angewandt")
pruef("self._anker_im_bild(w, h, zoom, idx)" in quelle,
      "die Unschaerfe folgt dem Objekt nicht, wenn es wandern darf")
pruef("wandern[idx] if wandern and idx < len(wandern)" in quelle
      and "px = (ax + ab / 2.0) * breite + wandern[0]" in quelle,
      "der Wanderweg wird beim Ankerpunkt nicht beruecksichtigt")
# Der Knopf muss auch wirklich in der Oberflaeche entstehen. Das war
# einmal verlorengegangen, und weil _set_folder das Schild anfasst, lud
# das Programm danach keine Bilder mehr.
pruef("self.btn_hyper = QtWidgets.QPushButton" in quelle,
      "der Knopf wird nicht angelegt")
pruef("self.btn_hyper.clicked.connect(self._open_hyperlapse_dialog)" in quelle,
      "der Knopf ist nicht angeschlossen")
pruef("self.lbl_hyper_status = QtWidgets.QLabel" in quelle,
      "das Schild wird nicht angelegt")
pruef("zeile_hyper.addWidget(self.btn_hyper, 1)" in quelle
      and "zeile_hyper.addWidget(self.lbl_hyper_status" in quelle,
      "Knopf oder Schild haengen in keiner Anordnung")
pruef("ge.addLayout(zeile_hyper, 2, 1)" in quelle
      and "ge.addWidget(trenner, 3, 0, 1, 2)" in quelle
      and "ge.addLayout(g_schalter, 4, 0, 1, 2)" in quelle,
      "die Zeilen im Raster ueberlagern sich")
pruef("self._hyper_status_setzen()" in quelle,
      "das Schild wird nie neu gesetzt")
# Die Unschaerfe kommt nach dem Verkleinern, nicht davor - sonst waere sie
# bei einem 6000-Punkte-Rohbild unbezahlbar.
pruef(quelle.index("def _hyper_weich") < quelle.index("def _apply_camera_move"),
      "Reihenfolge im Quelltext verrutscht")
for stelle in ("fertig = ausschnitt_subpixel(", "fertig = cv2.resize(img_crop"):
    pruef(stelle in quelle, f"Ausgang nicht umgebaut: {stelle}")

print("\n8) Die Vorschau im Dialog")
pruef("def _vorschau" in quelle and "self._img_item.setImage" in quelle,
      "ohne Vorschau stellt man die Unschaerfe blind ein")
pruef("self.sl_weich.valueChanged.connect" in quelle,
      "der Regler ist nicht angeschlossen")
pruef("self.roi.sigRegionChanged.connect(self._oval_gezogen)" in quelle,
      "beim Ziehen des Ovals muss die Vorschau mitgehen")
pruef("self.roi.setVisible(False)" in quelle and "self.roi.setVisible(True)" in quelle,
      "das Oval wird waehrend der Schleife nicht ausgeblendet")

print("\n8a2) Was unter den Reglern steht")
# Unter dem Festigkeitsregler stand ein erklaerender Satz, unter dem
# Weichzeichner nur eine Zahl. Eine Zahl allein sagt nicht, was sie
# bewirkt - und gerade bei diesem Regler ist das nicht zu erraten.
quelle_r = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"),
    encoding="utf-8").read()
kern_r = quelle_r.split("def _beschriften")[1].split("\n    def ")[0]
for marke, was in (("lbl_fest", "Festigkeit"), ("lbl_weich", "Weichzeichner")):
    stellen = kern_r.count(f"self.{marke}.setText(")
    pruef(stellen >= 3,
          f"der {was}-Regler erklaert sich nicht in allen Lagen: {stellen}")
pruef('f"{self.unschaerfe} %")' not in kern_r,
      "unter dem Weichzeichner steht noch die nackte Zahl")
for stueck in ("außerhalb des Ovals", "je weiter vom Oval entfernt",
               "outside the oval", "the further from the oval"):
    pruef(stueck in kern_r, f"der Hinweis '{stueck}' fehlt")
pruef("self.lbl_weich.setWordWrap(True)" in quelle_r,
      "der laengere Hinweis braucht einen Umbruch, sonst sprengt er das Fenster")

print("\n8b) Das Ziehen darf nicht haken")
# Die volle Unschaerfe ueber das Vorschaubild dauert laenger, als bis zur
# naechsten Mausbewegung vergeht. Rechnet die Vorschau jede davon voll
# durch, stauen sich die Ereignisse und der Griff haengt hinterher.
pruef("self._vorschau_timer.setSingleShot(True)" in quelle
      and "self._vorschau_timer.setInterval(30)" in quelle,
      "ohne Zeitgeber rechnet jede Mausbewegung einzeln durch")
pruef("self._vorschau_timer.start()" in quelle,
      "der Zeitgeber wird beim Ziehen nicht neu gestartet")
pruef("self.roi.sigRegionChangeFinished.connect(self._vorschau)" in quelle,
      "nach dem Loslassen muss die volle Fassung kommen")
pruef("kasten=(hx * f, hy * f))" in quelle,
      "die Grobfassung bekommt die Groesse des Ovals nicht mitverkleinert")
pruef("520.0 / max(self.img_w, self.img_h)" in quelle,
      "es gibt keine verkleinerte Fassung fuers Ziehen")
pruef("self.sl_weich.sliderReleased.connect(self._vorschau)" in quelle,
      "auch der Regler braucht die volle Fassung beim Loslassen")

# Und die Griffe selbst: EllipseROI bringt einen Drehgriff mit, der hier
# nichts bewirkt - die Maske wird achsenparallel gerechnet.
pruef("self.roi.removeHandle(0)" in quelle,
      "die vorgegebenen Griffe werden nicht entfernt - einer davon dreht nur")
pruef("for gx, gy in ((0, 0), (1, 0), (0, 1), (1, 1)," in quelle
      and "(0.5, 0), (0.5, 1), (0, 0.5), (1, 0.5)):" in quelle,
      "es fehlen die acht eigenen Griffe an Ecken und Seiten")
pruef("self.roi.addScaleHandle([gx, gy], [1 - gx, 1 - gy])" in quelle,
      "ein Griff muss an der gegenueberliegenden Seite festhalten")
pruef("self.roi.handleSize = 10" in quelle,
      "die Griffe sind zu klein zum Treffen")

# Dass die Grobfassung dasselbe zeigt wie die volle, nur unschaerfer
# gerechnet: Beide muessen den Anker an derselben Stelle scharf lassen.
pruef_bild = np.zeros((400, 600, 3), np.uint8)
for yy in range(0, 400, 8):
    for xx in range(0, 600, 8):
        if ((xx // 8) + (yy // 8)) % 2 == 0:
            pruef_bild[yy:yy + 8, xx:xx + 8] = 255
f = 0.4
klein = cv2.resize(pruef_bild, (0, 0), fx=f, fy=f)
voll = pm.zoom_unschaerfe(pruef_bild, 300, 200, 0.12, kasten=(90, 70))
grob = cv2.resize(pm.zoom_unschaerfe(klein, 300 * f, 200 * f, 0.12, stufen=5,
                                     kasten=(90 * f, 70 * f)),
                  (600, 400), interpolation=cv2.INTER_LINEAR)


def mitte_scharf(b):
    a = cv2.cvtColor(b[170:230, 270:330], cv2.COLOR_BGR2GRAY)
    return float(a.std())


pruef(mitte_scharf(voll) > 100 and mitte_scharf(grob) > 60,
      f"im Oval muss beides scharf bleiben: voll {mitte_scharf(voll):.0f}, "
      f"grob {mitte_scharf(grob):.0f}")


def rand_weich(b):
    a = cv2.cvtColor(b[170:230, 520:580], cv2.COLOR_BGR2GRAY)
    return float(a.std())


pruef(rand_weich(voll) < 60 and rand_weich(grob) < 60,
      f"draussen muss beides weich sein: voll {rand_weich(voll):.0f}, "
      f"grob {rand_weich(grob):.0f}")
pruef("max_width=1200" in quelle,
      "der Dialog soll ein verkleinertes Bild nehmen, sonst ruckelt der Regler")
pruef("self.img_w / 50.0" in quelle,
      "ein winziges Oval muss abgewiesen werden")
pruef("pg.EllipseROI" in quelle,
      "der Dialog zeichnet noch ein Rechteck statt eines Ovals")
pruef("cv2.ellipse(maske," in quelle,
      "die Verfolgung sucht Ecken noch im Huellrechteck statt im Oval")
pruef("np.sqrt(ax[None, :] ** 2 + ay[:, None] ** 2)" in quelle,
      "die Maske rechnet noch rechteckig")
pruef("def anker_masken" in quelle and "return streifen, weich * weich * weich" in quelle,
      "Streifen und Weichzeichnung haengen noch an derselben Maske")
pruef("cv2.multiply(erg, m8, scale=1.0 / 255.0)" in quelle,
      "die Streifen bekommen nicht das volle Gewicht der Maske")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
