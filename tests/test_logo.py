# -*- coding: utf-8 -*-
"""Logo oben rechts (Info per Klick, dreht sich weich, solange gearbeitet
wird - auch ueber dem abgedunkelten Fenster), Farbspur am linken Rand,
runde Marken in der Schrittleiste und die aus dem Logo abgeleiteten
Schrittfarben."""
import os, sys, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

def oklch(hx):
    r, g, b = [int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = lin(r), lin(g), lin(b)
    l = (0.4122214708 * r + 0.5363015186 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360, (L, a, bb)
dE = lambda x, y: math.dist(oklch(x)[3], oklch(y)[3])

print("=== Schrittfarben aus dem Logo ===")
schritte = ('load', 'smooth', 'keys', 'render')
oben, unten = oklch(pm.LOGO_OBEN)[2], oklch(pm.LOGO_UNTEN)[2]
for thema in ('dark', 'light'):
    T = pm.THEMES[thema]
    f = [T['steps'][k] for k in schritte]
    tone = [(oklch(c)[2] - oben) % 360 for c in f]
    weg = (unten - oben) % 360
    pruef(all(abs(x) < 8 or abs(x - 360) < 8 or 0 <= x <= weg + 8 for x in tone)
          and tone[1:] == sorted(tone[1:]) and tone[-1] > tone[1],
          f"{thema}: Farbtöne nicht auf dem Weg Violett → Magenta → Orange: {tone}")
    pruef(abs(((oklch(f[0])[2] - oben + 180) % 360) - 180) < 8, f"{thema}: Schritt 1 nicht Violett wie das Logo oben")
    pruef(abs(((oklch(f[3])[2] - unten + 180) % 360) - 180) < 12, f"{thema}: Schritt 4 nicht Orange wie das Logo unten")
    hell = [oklch(c)[0] for c in f]
    pruef(hell == sorted(hell), f"{thema}: Helligkeit steigt nicht von Schritt zu Schritt: {hell}")
    for i in range(3):
        pruef(dE(f[i], f[i + 1]) >= 0.08, f"{thema}: Schritt {i + 1} und {i + 2} zu ähnlich ({dE(f[i], f[i + 1]):.3f})")
    pruef(dE(f[3], T['warn']) >= 0.08, f"{thema}: Rendern sieht aus wie eine Warnung ({dE(f[3], T['warn']):.3f})")
    pruef(dE(f[2], T['err']) >= 0.08 and dE(f[3], T['err']) >= 0.08, f"{thema}: Schrittfarbe sieht aus wie ein Fehler")
    pruef(dE(T['ok'], min(f, key=lambda c: dE(c, T['ok']))) >= 0.12, f"{thema}: Grün ist nicht mehr frei")
    for c in f + [T['warn'], T['err']]:
        pruef(pm.kontrast(c, T['panel']) >= 4.0, f"{thema}: {c} hebt sich nicht von der Fläche ab")
        pruef(pm.kontrast(c, pm.kontrast_text(c)) >= 4.5, f"{thema}: Schrift auf {c} zu kontrastarm")

print("=== Farbspur ===")
T = pm.THEMES['dark']
seg = pm.spur_segmente(T, schritte, 'keys', {'load', 'smooth'})
pruef([k for k, _f, _g in seg] == list(schritte), "Reihenfolge der Abschnitte")
pruef(seg[2][1] == T['steps']['keys'] and seg[2][2] > seg[0][2], "aktiver Schritt in voller Farbe und länger")
pruef(seg[0][1] != T['steps']['load'] and pm.kontrast(seg[0][1], T['bg']) > pm.kontrast(seg[3][1], T['bg']) * 1.5,
      "erledigt deutlich, offen nur angedeutet")
pruef(len(pm.spur_segmente(T, ('load', 'smooth', 'render'), 'render', set())) == 3, "JPG: drei Abschnitte")
sp = pm.FarbSpur.__new__(pm.FarbSpur)
sp.segmente = seg
sp.height = lambda: 603
ab = sp._abschnitte()
pruef(abs(ab[-1][2] + ab[-1][3] - 603) < 1e-6 and abs(ab[2][3] / ab[0][3] - 1.6) < 1e-6, f"Abschnitte füllen die Höhe: {ab}")
pruef(sp.schritt_bei(5) == 'load' and sp.schritt_bei(ab[2][2] + 3) == 'keys' and sp.schritt_bei(602) == 'render'
      and sp.schritt_bei(-1) is None, "Klick trifft den richtigen Schritt")

print("=== Schwung des aktiven Schritts ===")
def bez(p0, p1, p2, p3, s):
    return tuple((1 - s) ** 3 * a + 3 * (1 - s) ** 2 * s * b + 3 * (1 - s) * s * s * c + s ** 3 * d
                 for a, b, c, d in zip(p0, p1, p2, p3))
fo = pm.spur_form(100, 300, True, 5, 10, 40)
pruef(fo[0] == ('M', 0.0, 100.0) and fo[1] == ('L', 5, 100.0) and fo[-2] == ('L', 0.0, 400.0) and fo[-1] == ('Z',),
      f"liegt am Fensterrand und beginnt/endet schmal: {fo}")
c1, c2 = [x for x in fo if x[0] == 'C']
pruef(c1[5:] == (10, 140.0) and fo[3] == ('L', 10, 360.0) and c2[5:] == (5, 400.0), "in der Mitte breit, Schwung 40 px")
pruef(c1[1] == 5 and c1[3] == 10 and c2[1] == 10 and c2[3] == 5, "senkrechte Tangenten: ohne Knick in Nachbarn und Mitte")
punkte = [bez((5, 100), c1[1:3], c1[3:5], c1[5:7], i / 50) for i in range(51)]
pruef(all(b[0] >= a[0] - 1e-9 and b[1] >= a[1] - 1e-9 for a, b in zip(punkte, punkte[1:])), "Schwung oben wird stetig breiter")
punkte = [bez((10, 360), c2[1:3], c2[3:5], c2[5:7], i / 50) for i in range(51)]
pruef(all(b[0] <= a[0] + 1e-9 for a, b in zip(punkte, punkte[1:])), "unten verjüngt er sich stetig")
kurz = [x for x in pm.spur_form(0, 60, True) if x[0] == 'C']
pruef(kurz[0][6] == 18.0 and kurz[1][2] == 60 - 9.0, f"kurzer Abschnitt: Schwung höchstens 30 % ({kurz})")
pruef(pm.spur_form(0, 100, False, 5, 10) == [('M', 0.0, 0.0), ('L', 5, 0.0), ('L', 5, 100.0), ('L', 0.0, 100.0), ('Z',)],
      "andere Schritte gerade und schmal")
pruef(pm.FarbSpur.BREITE > pm.FarbSpur.SCHMAL >= 4, "aktiv breiter als die anderen")

print("=== Lasche der Registerkarte ===")
K = pm.SchrittKarten
ka = pm.karte_form(500.0, 620.0, True, niedrig=0.0, hoch=46.0, uebergang=54.0)
pruef(ka[0] == ('M', 500.0, 46.0) and ka[-2] == ('L', 1120.0, 46.0) and ka[-1] == ('Z',),
      f"beginnt und endet auf der Linie: {ka}")
d1, d2 = [x for x in ka if x[0] == 'C']
pruef(d1[6] == 0.0 and d2[2] == 0.0 and ka[3] == ('L', 1066.0, 0.0),
      "steigt auf volle Hoehe und läuft oben über den Text")
pruef(d1[2] == 46.0 and d1[4] == 0.0 and d2[2] == 0.0 and d2[4] == 46.0,
      "waagerechte Tangenten: die Linie knickt weder unten noch oben")
pruef(abs(d1[5] - 554.0) < 1e-9 and abs(ka[3][1] - (1120.0 - 54.0)) < 1e-9,
      f"Schwung 54 px, links wie rechts: {ka}")
punkte = [bez((500.0, 46.0), d1[1:3], d1[3:5], d1[5:7], i / 50) for i in range(51)]
pruef(all(b[0] >= a[0] - 1e-9 and b[1] <= a[1] + 1e-9 for a, b in zip(punkte, punkte[1:])),
      "die Lasche steigt stetig an")
eng = pm.karte_form(0.0, 100.0, True, niedrig=0.0, hoch=46.0, uebergang=54.0)
pruef(eng[2][5] == 30.0 and eng[3] == ('L', 70.0, 0.0),
      f"schmaler Schritt: Schwung höchstens 30 % ({eng})")
flach = pm.karte_form(10.0, 200.0, False, niedrig=0.0, hoch=46.0)
pruef(all(abs(teil[2] - 46.0) < 1e-9 for teil in flach if teil[0] in ('M', 'L')),
      f"die anderen Schritte bleiben auf der Linie: {flach}")
pruef(K.HOCH > 2 * K.LINIE and K.SCHWUNG > 0, "Masse der Schrittleiste plausibel")
pruef((K.HOCH, K.SCHWUNG, K.LINIE) == (pm.KARTE_HOCH, pm.KARTE_SCHWUNG, pm.KARTE_LINIE),
      "Form und Stilblatt rechnen mit denselben Massen")
lauf = pm.karte_form(0.0, 600.0, True, niedrig=0.0, hoch=float(pm.KARTE_HOCH),
                     uebergang=float(pm.KARTE_SCHWUNG))
cc = [x for x in lauf if x[0] == 'C'][0]
oben = max(p[1] for p in
           [bez((0.0, float(pm.KARTE_HOCH)), cc[1:3], cc[3:5], cc[5:7], i / 400) for i in range(401)]
           if p[0] >= pm.KARTE_TEXT)
pruef(oben + 2 <= (pm.KARTE_HOCH - 14) / 2.0,
      f"der Text beginnt hinter dem Schwung und läuft nicht aus der Karte (Oberkante {oben:.1f})")
stil = pm.build_stylesheet(T)
pruef(f"padding: 8px 12px 8px {pm.KARTE_TEXT}px" in stil
      and "QPushButton#step:checked {{".replace('{{', '{') in stil
      and "padding" not in stil.split("QPushButton#step:checked {")[1].split("}")[0],
      "der Textabstand steht im Stilblatt und wechselt beim Umschalten nicht")

print("=== Marken und Verbinder ===")
f_, r_, z_ = pm.schritt_marke_farben(T, "#f6a14f", 'fertig')
pruef(f_ == "#f6a14f" and r_ is None and pm.kontrast(f_, z_) >= 4.5, "erledigt: gefüllt, Haken lesbar")
f_, r_, z_ = pm.schritt_marke_farben(T, "#f6a14f", 'aktiv')
pruef(f_ is None and r_ == z_ == "#f6a14f", "aktiv: Ring und Nummer in der Schrittfarbe")
f_, r_, z_ = pm.schritt_marke_farben(T, "#f6a14f", 'offen')
pruef(f_ is None and r_ == T['border2'] and z_ == T['faint'], "offen: grau")
pruef(pm.verbinder_farbe(T, "#f6a14f", True) != T['border2'] and pm.verbinder_farbe(T, "#f6a14f", False) == T['border2'],
      "Verbinder färbt sich nach dem erledigten Schritt")

print("=== Drehung ===")
d = pm.LogoDrehung()
pruef(not d.bewegt() and d.winkel(0) == 0, "in Ruhe: Grundstellung")
d.starten(10.0)
w = [d._zustand(10.0 + i / 100)[0] for i in range(301)]
v = [d._zustand(10.0 + i / 100)[1] for i in range(301)]
pruef(w[0] == 0 and v[0] == 0 and abs(v[60] - 150) < 1e-6 and abs(v[30] - 75) < 1e-6, f"weicher Anlauf: {v[0]}, {v[30]}, {v[60]}")
pruef(all(b >= a for a, b in zip(w, w[1:])), "dreht immer in eine Richtung")
pruef(max(b - a for a, b in zip(w, w[1:])) <= 150 / 100 + 1e-6, "kein Sprung")
for halt_bei in (10.1, 10.3, 11.0, 11.77, 12.5, 13.95, 15.0):
    d = pm.LogoDrehung(); d.starten(10.0)
    w0, v0 = d._zustand(halt_bei)
    d.anhalten(halt_bei)
    zeit = [halt_bei + i / 200 for i in range(int(3.2 * 200) + 1)]
    ws = [d._zustand(t)[0] for t in zeit]
    vs = [d._zustand(t)[1] for t in zeit]
    fertig = [t for t in zeit if d.winkel(t) == 0 and not d.bewegt()]
    d2 = pm.LogoDrehung(); d2.starten(10.0); d2.anhalten(halt_bei)
    pruef(abs(vs[0] - v0) < 1e-6 and abs(ws[0] - w0 % 360) < 1e-6, f"Halt bei {halt_bei}: ohne Ruck aus der Fahrt")
    pruef(all(b >= a - 1e-9 for a, b in zip(ws, ws[1:])), f"Halt bei {halt_bei}: dreht nicht zurück")
    pruef(abs(ws[-1] % 360) < 1e-6 or abs(ws[-1] % 360 - 360) < 1e-6, f"Halt bei {halt_bei}: endet in der Grundstellung ({ws[-1] % 360:.3f})")
    pruef(d2._dauer <= 3.0 + 1e-9 and d2._dauer >= 0.8 - 1e-9, f"Halt bei {halt_bei}: Dauer {d2._dauer:.2f} s")
    pruef(vs[-1] < 1e-6 and max(abs(b - a) for a, b in zip(vs, vs[1:])) < 2.0, f"Halt bei {halt_bei}: bremst weich")
    pruef(bool(fertig) and not d.bewegt(), f"Halt bei {halt_bei}: kommt zur Ruhe")
d = pm.LogoDrehung(); d.starten(0.0); d.anhalten(2.0)
w1, v1 = d._zustand(2.5)
d.starten(2.5)
w2, v2 = d._zustand(2.5)
pruef(abs(w1 % 360 - w2) < 1e-6 and abs(v1 - v2) < 1e-6 and d.laeuft(), "neu gestartet beim Bremsen: weiter ohne Sprung")
pruef(abs(d._zustand(3.5)[1] - 150) < 1e-6, "und wieder auf voller Geschwindigkeit")
d = pm.LogoDrehung(); d.anhalten(1.0); d.starten(1.0); d.starten(1.2)
pruef(d.laeuft() and abs(d._zustand(1.2)[1] - 50) < 1e-6, "doppeltes Starten bricht den Anlauf nicht")

print("=== Logo zeichnen ===")
pruef(pm.logo_punkte(256) == pm.LOGO_PUNKTE and min(r for _x, _y, r in pm.logo_punkte(22)) * 22 / 256 >= 0.75 - 1e-9,
      "kleine Punkte bleiben klein mindestens 1,5 Bildpunkte")
pruef(pm.logo_linie(22)[3] * 2 * 22 / 256 >= 1 - 1e-9 and pm.logo_linie(256)[3] == 4.0, "Horizontlinie mindestens 1 Bildpunkt")
pruef(pm.LogoKnopf.LOGO <= pm.LogoKnopf.GROESSE, "Logo passt auf seinen Platz")
a, e = pm.logo_verlauf(0)
pruef(a == (128.0, 0.0) and e == (128.0, 256.0), f"in Ruhe Violett oben, Orange unten wie im Programmsymbol: {a}, {e}")
a, e = pm.logo_verlauf(90)
pruef(abs(a[0] - 256) < 1e-9 and abs(a[1] - 128) < 1e-9 and abs(e[0]) < 1e-9, f"nach einer Vierteldrehung Violett rechts: {a}, {e}")
for w_ in (0, 37, 180, 359):
    a, e = pm.logo_verlauf(w_)
    pruef(abs(math.dist(a, e) - 256) < 1e-9 and abs((a[0] + e[0]) / 2 - 128) < 1e-9 and abs((a[1] + e[1]) / 2 - 128) < 1e-9,
          f"Verlauf bei {w_}°: gleich lang, um die Mitte")
src_ = open(pm.__file__, encoding="utf-8").read()
pruef("p.rotate(" not in src_.split("def logo_malen")[1].split("def logo_bild")[0],
      "das Logo selbst dreht sich nicht, nur sein Farbverlauf")

print("=== Info ===")
de = pm.info_html('de', "RawTherapee", "Python 3")
en = pm.info_html('en', "ART", "")
pruef(pm.VERSION in de and "purelapse.org" in de and "anleitung.html" in de and "versionen.html" in de
      and "github.com/purelapse/purelapse" in de and "General Public License" in de and "RawTherapee" in de, de)
pruef("guide.html" in en and "versions.html" in en and "Source code" in en and "Eingestellte" not in en, en)
for name in ("slvobng", "Silvio", "Adobe"):
    pruef(name not in de and name not in en, f"{name} steht in der Info")
pruef("Python" in pm.technik_text() and sys.platform in pm.technik_text(), pm.technik_text())

print("=== Im Fenster ===")
f = pm.MainWindow()
pruef(isinstance(f.logo, pm.LogoKnopf) and isinstance(f.farbspur, pm.FarbSpur), "Logo und Farbspur da")
pruef(all(isinstance(f.step_arrows[k], pm.SchrittVerbinder) for k in f.step_arrows), "Verbinder statt Pfeile")
gesehen = []
pm.InfoDialog.exec_ = lambda self: gesehen.append(self.lbl_text.text()) or 0
f.logo.clicked.emit()
pruef(gesehen and "Purelapse" in gesehen[0] and pm.VERSION in gesehen[0], "Klick auf das Logo zeigt die Info")
f._busy = False
f.lade_schirm.hide()
f._logo_pruefen()
pruef(not f.logo.drehung.bewegt(), "in Ruhe dreht nichts")
oben = []
f.logo.raise_ = lambda: oben.append('logo')
f.lade_schirm.raise_ = lambda: oben.append('schirm')
f.abdunkler.schleier.raise_ = lambda: oben.append('schleier')
f.lade_schirm.show()
f._logo_pruefen()
pruef(f.logo.drehung.laeuft(), "beim Einlesen dreht es sich")
pruef(oben and oben[-1] == 'logo', f"dabei liegt es über dem Ladeschirm: {oben}")
f.lade_schirm.hide()
f._logo_pruefen()
pruef(f.logo.drehung.modus == 'halt',
      f"danach hält es weich an (Modus: {f.logo.drehung.modus})")
# Die Uhr fuer die Animation: perf_counter. monotonic zaehlt unter Windows
# bis Python 3.12 in Stufen von rund 16 ms - Start und Halt in derselben
# Stufe waeren derselbe Zeitpunkt, und das Logo bliebe ohne Bremsweg stehen.
quelle = open(pm.__file__, encoding='utf-8').read().split("class LogoKnopf")[1].split("\nclass ")[0]
# Gezaehlt wird nicht auf eine feste Zahl: Das Blitzen braucht dieselbe
# Uhr aus demselben Grund, und spaetere Bewegungen werden es auch.
pruef(quelle.count("time.perf_counter()") >= 3 and "time.monotonic()" not in quelle,
      f"das Logo nimmt perf_counter als Uhr "
      f"({quelle.count('time.perf_counter()')}x perf_counter, "
      f"{quelle.count('time.monotonic()')}x monotonic)")
d = pm.LogoDrehung()
d.starten(100.0)
d.anhalten(100.0 + 1e-6)
pruef(d.modus == 'halt', "auch nach einem Augenblick wird gebremst, nicht angehalten")
d2 = pm.LogoDrehung()
d2.starten(100.0)
d2.anhalten(100.0)
pruef(d2.modus == 'ruhe', "ohne vergangene Zeit steht es ohnehin still")
f._busy = True
f._logo_pruefen()
pruef(f.logo.drehung.laeuft(), "während eines Laufs dreht es sich")
f._busy = False
f._logo_pruefen()
f.logo.drehung.modus = 'ruhe'
oben.clear()
f.abdunkler.schleier.show()
f._logo_pruefen()
pruef(oben[-2:] == ['logo', 'schleier'], f"in Ruhe liegt es unter dem Schleier eines Dialogs: {oben}")
f.abdunkler.schleier.hide()

f.rb_raw.setChecked(True)
f._go_step('keys')
texte = [f.step_buttons[k].text() for k in f.STEPS]
pruef(not any("✔" in x or x.strip()[:1].isdigit() for x in texte), f"keine Haken und Nummern mehr im Text: {texte}")
pruef("Keyframes" in f.farbspur.toolTip() and "●" in f.farbspur.toolTip(), f"Hover der Farbspur: {f.farbspur.toolTip()}")
pruef([s[0] for s in f.farbspur.segmente] == list(f.STEPS) and f.farbspur.segmente[2][2] > 1,
      f"Farbspur zeigt den aktiven Schritt: {f.farbspur.segmente}")
f.farbspur.geklickt.emit('render')
pruef(f.step == 'render', "Klick auf die Farbspur wechselt den Schritt")
f.rb_jpg.setChecked(True)
f._on_format_changed()
pruef(len(f.farbspur.segmente) == 3, "JPG: Farbspur ohne Keyframes")

print("=== Fenster bleibt beim Einlesen bedienbar ===")
class Takt:
    def __init__(self): self.starts = []; self.aktiv = False
    def start(self, ms=0): self.starts.append(ms); self.aktiv = True
    def isActive(self): return self.aktiv
    def stop(self): self.aktiv = False
import threading as _th, time as _time
lw = pm.GalleryWorker("/tmp")
pruef(lw.gegendruck is None, "ohne Oberfläche liest der Lader ohne Bremse")
lw._warten_auf_platz()
lw.gegendruck = _th.Semaphore(2)
t0 = _time.monotonic(); lw._warten_auf_platz(); lw._warten_auf_platz()
pruef(_time.monotonic() - t0 < 0.05, "solange Platz ist, wartet er nicht")
frei = []
_th.Timer(0.3, lambda: (frei.append(1), lw.gegendruck.release())).start()
t0 = _time.monotonic(); lw._warten_auf_platz(); dauer = _time.monotonic() - t0
pruef(0.25 < dauer < 1.0 and frei, f"voll: wartet, bis eine Kachel fertig ist ({dauer:.2f} s)")
lw._abort = True
t0 = _time.monotonic(); lw._warten_auf_platz()
pruef(_time.monotonic() - t0 < 0.3, "beim Abbrechen wartet er nicht weiter")
lw._abort = False
alt_mono = pm.time.monotonic
basis = [alt_mono()]
pm.time.monotonic = lambda: basis.__setitem__(0, basis[0] + 1.0) or basis[0]
lw._warten_auf_platz()
pm.time.monotonic = alt_mono
pruef(True, "ein verlorenes Signal hält das Einlesen höchstens 5 s auf")
g = pm.MainWindow()
g.gallery_worker = pm.GalleryWorker("/tmp")
g.gallery_worker.gegendruck = _th.Semaphore(0)
def kaputt(*a): raise ValueError("Kachel kaputt")
g._kachel_bauen = kaputt
try:
    g._on_image_ready(0, "B.NEF", None, {})
except ValueError:
    pass
pruef(g.gallery_worker.gegendruck.acquire(timeout=0.01), "auch eine misslungene Kachel gibt ihren Platz zurück")
src_g = open(pm.__file__, encoding="utf-8").read()
pruef("w.gegendruck = threading.Semaphore(self.KACHELN_UNTERWEGS)" in src_g and pm.MainWindow.KACHELN_UNTERWEGS <= 8
      and "self._warten_auf_platz()\n                    self.image_ready.emit(" in src_g,
      "die Oberfläche bremst den Lader, bevor sich Bilder stauen")
g._status_takt = Takt()
titel = []
g.graph.setTitle = lambda x: titel.append(x)
for i in range(30):
    g._on_gallery_status(f"Lese Bilder ein: {i}/30")
pruef(titel == [] and len(g._status_takt.starts) == 1, "Ladestand nicht bei jedem Bild")
g._status_zeigen()
pruef(len(titel) == 1 and "29/30" in titel[0] and "29/30" in g.lbl_status.text(), "gezeigt wird der neueste Stand")
app_ = pm.QtWidgets.QApplication.instance()
gesetzt = []
if app_ is not None:
    alt_set = app_.setStyleSheet
    app_.setStyleSheet = lambda s: gesetzt.append(1)
    g._qss_gesetzt = None
    g._apply_theme(g.theme); g._apply_theme(g.theme)
    pruef(len(gesetzt) == 1, f"unveränderter Stil wird nicht neu gesetzt ({len(gesetzt)}x)")
    app_.setStyleSheet = alt_set

src = open(pm.__file__, encoding="utf-8").read()
pruef("self._logo_pruefen()" in src and src.count("self._logo_pruefen()") >= 3, "Logo wird beim Einlesen und Start sofort nachgezogen")
qss = pm.build_stylesheet(pm.thema_mit_schritt('dark', 'keys'))
pruef("steparrow" not in qss and "QPushButton#step[done=\"true\"] { color: " + pm.THEMES['dark']['text'] in qss,
      "erledigte Schritte nicht mehr grün geschrieben")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
