# -*- coding: utf-8 -*-
"""Star Trails zwischen zwei Keyframes: vorher laeuft das Video normal, ab
dem Start-Keyframe ziehen die Sterne Spuren (wachsend oder als
Kometenschweif), am End-Keyframe hoeren sie auf - sofort oder mit
Ausklingen - und danach laeuft das Video wieder normal. Ohne Ende bis zum
letzten Bild. Gespeichert pro Ordner, gesetzt in "Keyframe einstellen…"."""
import os, sys, shutil, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import numpy as np, cv2
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

staemme = [f"S_{i:02d}" for i in range(20)]

print("=== Einstellungen pruefen ===")
pruef(pm.sternspuren_normal(None) is None and pm.sternspuren_normal({}) is None
      and pm.sternspuren_normal({'ende': 'S_05'}) is None, "ohne Start keine Star Trails")
d = pm.sternspuren_normal({'start': 'S_03'})
pruef(d == {'start': 'S_03', 'ende': None, 'art': 'wachsend', 'schweif': 30, 'ausklingen': 2.0},
      f"Vorgaben: {d}")
d = pm.sternspuren_normal({'start': 'S_03', 'art': 'quatsch', 'schweif': 'x', 'ausklingen': 2.4})
pruef(d['art'] == 'wachsend' and d['schweif'] == 30 and d['ausklingen'] == 2.0, f"Unsinn abgefangen: {d}")
pruef(pm.sternspuren_normal({'start': 'a', 'schweif': 1})['schweif'] == 2
      and pm.sternspuren_normal({'start': 'a', 'schweif': 99999})['schweif'] == 1000, "Schweif begrenzt")

print("=== Bereich ===")
pruef(pm.sternspuren_bereich({'start': 'S_05'}, staemme) == staemme[5:], "ohne Ende bis zum letzten Bild")
pruef(pm.sternspuren_bereich({'start': 'S_05', 'ende': 'S_09'}, staemme) == staemme[5:10],
      "vom Start- bis einschliesslich End-Keyframe")
pruef(pm.sternspuren_bereich({'start': 'S_05', 'ende': 'S_02'}, staemme) == staemme[5:],
      "Ende vor dem Start zaehlt nicht")
pruef(pm.sternspuren_bereich({'start': 'S_05', 'ende': 'X'}, staemme) == staemme[5:],
      "Ende ausserhalb der Serie (Bildbereich gekuerzt): bis zum letzten Bild")
pruef(pm.sternspuren_bereich({'start': 'X'}, staemme) == [], "Start nicht in der Serie: keine Wirkung")
t = pm.sternspuren_text({'start': 'S_05', 'ende': 'S_09', 'art': 'komet', 'schweif': 12}, staemme)
pruef("S_05" in t and "S_09" in t and "5 Bilder" in t and "12" in t and "ausklingen" in t, t)
t = pm.sternspuren_text({'start': 'S_05', 'ausklingen': 0}, staemme, de=False)
pruef("end" in t and "15 frames" in t and "growing" in t, t)
pruef("nicht in der Serie" in pm.sternspuren_text({'start': 'X'}, staemme), "Hinweis bei fehlendem Start")

print("=== Speichern pro Ordner ===")
o = os.path.join(ARBEIT, "sternspuren"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
pruef(pm.sternspuren_laden(o) is None, "neuer Ordner: keine Star Trails")
pm.sternspuren_speichern(o, {'start': 'S_04', 'ende': 'S_08', 'art': 'komet', 'schweif': 10, 'ausklingen': 0})
pfad = os.path.join(o, "Purelapse", pm.STERNSPUREN_DB)
pruef(os.path.exists(pfad), "Datei im Purelapse-Ordner")
pruef(pm.sternspuren_laden(o) == {'start': 'S_04', 'ende': 'S_08', 'art': 'komet', 'schweif': 10,
                                   'ausklingen': 0.0}, f"wieder geladen: {pm.sternspuren_laden(o)}")
open(pfad, "w").write("{kaputt")
pruef(pm.sternspuren_laden(o) is None, "kaputte Datei bricht nicht")
pm.sternspuren_speichern(o, {'start': 'S_04'})
pm.sternspuren_speichern(o, None)
pruef(not os.path.exists(pfad) and pm.sternspuren_laden(o) is None, "entfernen loescht die Datei")
pm.sternspuren_speichern(o, None)
pruef(True, "doppelt entfernen bricht nicht")

print("=== Rechnen: wachsend ===")
def punkt(i, dt=np.uint8, hell=200):
    b = np.full((60, 100, 3), 10, dt)
    b[30, 5 + i * 4] = hell
    return b
sp = pm.SternSpuren({'start': 'S_03', 'ende': 'S_08', 'ausklingen': 0}, staemme, 25)
pruef(sp.aktiv and sp.komet is None and sp.aus_schritte == 0, "Bereich erkannt")
aus = []
for i, s in enumerate(staemme[:12]):
    b = punkt(i)
    aus.append(sp.bild(b, b.copy(), s))
pruef(all((aus[i] == punkt(i)).all() for i in range(3)), "vor dem Start unveraendert")
pruef(aus[3][30, 5 + 12, 0] == 200 and (aus[3][30, :5 + 12] == 10).all(), "am Start: nur der eine Stern")
pruef(all(aus[8][30, 5 + k * 4, 0] == 200 for k in range(3, 9)) and aus[8][30, 5 + 2 * 4, 0] == 10,
      "am Ende: Spur vom Start bis zum End-Keyframe, nichts davor")
pruef((aus[9] == punkt(9)).all() and (aus[11] == punkt(11)).all(), "nach dem Ende sofort wieder normal")
pruef(aus[8].dtype == np.uint8, "Typ bleibt")
b = punkt(4)
sp2 = pm.SternSpuren({'start': 'S_03'}, staemme, 25)
sp2.bild(punkt(3), punkt(3), 'S_03')
r = sp2.bild(b, b, 'S_04')
pruef((b == punkt(4)).all() and r is not b, "Eingangsbild bleibt unberuehrt")

print("=== Rechnen: Kometenschweif ===")
sp = pm.SternSpuren({'start': 'S_00', 'art': 'komet', 'schweif': 4}, staemme, 25)
for i, s in enumerate(staemme[:10]):
    r = sp.bild(punkt(i), punkt(i), s)
pruef(r[30, 5 + 36, 0] == 200, "der aktuelle Stern voll hell")
pruef(100 < r[30, 5 + 32, 0] < 200, f"der letzte schon etwas blasser: {r[30, 5 + 32, 0]}")
pruef(r[30, 5 + 20, 0] <= 20, f"nach dem Schweif verblasst: {r[30, 5 + 20, 0]}")
pruef(r[30, 50, 0] == 10, "der Himmel bleibt wie er ist (nie dunkler als das Bild)")

print("=== Rechnen: Ausklingen ===")
sp = pm.SternSpuren({'start': 'S_02', 'ende': 'S_05', 'ausklingen': 1.0}, staemme, 10)
pruef(sp.aus_schritte == 10, f"1 s bei 10 Bildern/s: {sp.aus_schritte}")
reihe = [sp.bild(punkt(i), punkt(i), s) for i, s in enumerate(staemme)]
spur = [int(reihe[i][30, 5 + 8, 0]) for i in range(6, 18)]
pruef(spur[0] > 150 and all(a >= b for a, b in zip(spur, spur[1:])), f"klingt gleichmaessig aus: {spur}")
pruef(spur[-1] == 10 and (reihe[16] == punkt(16)).all(), f"danach wieder ganz normal: {spur}")
pruef(reihe[7][30, 5 + 28, 0] == 200, "der aktuelle Stern beim Ausklingen voll da")

print("=== 16 Bit ===")
sp = pm.SternSpuren({'start': 'S_00'}, staemme, 25)
for i, s in enumerate(staemme[:5]):
    r = sp.bild(punkt(i, np.uint16, 60000), punkt(i, np.uint16, 60000), s)
pruef(r.dtype == np.uint16 and all(r[30, 5 + k * 4, 0] == 60000 for k in range(5)), "16 Bit ohne Ueberlauf")
pruef(not pm.SternSpuren(None, staemme, 25).aktiv and not pm.SternSpuren({'start': 'X'}, staemme, 25).aktiv,
      "ohne Einstellung: aus")
b = punkt(1)
pruef(pm.SternSpuren(None, staemme, 25).bild(b, b, 'S_01') is b, "aus: Bild geht unveraendert durch")

print("=== Im Video (Bildstrecke) ===")
bilder = []
for i in range(20):
    b = np.full((360, 640, 3), 20, np.uint8)
    cv2.circle(b, (20 + i * 30, 180), 3, (230, 230, 230), -1)
    f = os.path.join(o, f"S_{i:02d}.png"); cv2.imwrite(f, b); bilder.append(f)
pm.get_exif_data = lambda f: {'shutter': 20.0, 'iso': 100, 'aperture': 2.8, 'time': ''}
gesehen = []
class Rohr:
    def __init__(self): self.stdin = self
    def write(self, b): gesehen.append(np.frombuffer(b, np.uint8).reshape(360, 640, 3).copy())
def lauf_(**mehr):
    pm._EXIF_MERKER.clear()
    gesehen.clear()
    p = parameter(o, bilder, **dict({'max_blur': 1, 'min_blur': 1}, **mehr))
    w = pm.Worker(p)
    logs = []
    w.log.connect(logs.append)
    folge = list(reversed(bilder)) if p.get('reverse_play') else bilder
    n = w._video_bauen(folge, lambda f: cv2.imread(f), lambda f: f, Rohr(), None, 640, 360)
    return n, list(gesehen), logs
n, ohne, _ = lauf_()
pruef(n == 20 and len(ohne) == 20, "ohne Star Trails: normale Bilder")
n, mit, logs = lauf_(sternspuren={'start': 'S_05', 'ende': 'S_12', 'ausklingen': 0})
pruef(n == 20 and len(mit) == 20, "gleich viele Bilder")
pruef(all((mit[i] == ohne[i]).all() for i in range(5)), "vor dem Start-Keyframe wie ohne")
pruef(all(mit[12][180, 20 + k * 30, 0] > 200 for k in range(5, 13)) and mit[12][180, 20 + 4 * 30, 0] < 60,
      "am End-Keyframe die ganze Spur ab dem Start")
pruef(all((mit[i] == ohne[i]).all() for i in range(13, 20)), "danach laeuft das Video normal weiter")
pruef(any("Star Trails von S_05 bis S_12" in l for l in logs), f"Protokoll: {logs}")
n, bis, _ = lauf_(sternspuren={'start': 'S_05'})
pruef(all(bis[19][180, 20 + k * 30, 0] > 200 for k in range(5, 20)), "ohne Ende bis zum letzten Bild")
n, aus_, _ = lauf_(sternspuren={'start': 'S_05', 'ende': 'S_12', 'ausklingen': 0.0}, max_blur=3, min_blur=3)
pruef(all(aus_[12][180, 20 + k * 30, 0] > 200 for k in range(5, 13)),
      "mit Motion Blur: Spur trotzdem voll hell (Blur wirkt im Spurbereich nicht)")
n, rueck, _ = lauf_(sternspuren={'start': 'S_05', 'ende': 'S_12', 'ausklingen': 0}, reverse_play=True)
pruef(n == 20 and all((rueck[i] == ohne[19 - i]).all() for i in range(7)),
      "rueckwaerts: zuerst normal ...")
pruef(all(rueck[14][180, 20 + k * 30, 0] > 200 for k in range(5, 13)), "... dann die Spur ...")
pruef(all((rueck[i] == ohne[19 - i]).all() for i in range(15, 20)), "... dann wieder normal")
n, kl, _ = lauf_(sternspuren={'start': 'S_05', 'ende': 'S_12', 'ausklingen': 2.0}, fps='2')
pruef(kl[13][180, 20 + 6 * 30, 0] > 60 and kl[17][180, 20 + 6 * 30, 0] < 40
      and (kl[18] == ohne[18]).all(), "Ausklingen ueber 2 s (4 Bilder), dann normal")

print("=== Dialog „Keyframe einstellen…“ ===")
class W:
    def __init__(self, an=False, idx=0, wert=30):
        self.an, self.idx, self.wert, self.text, self.frei = an, idx, wert, "", True
    def setChecked(self, a): self.an = bool(a)
    def isChecked(self): return self.an
    def blockSignals(self, *_): pass
    def setEnabled(self, a): self.frei = bool(a)
    def currentIndex(self): return self.idx
    def value(self): return self.wert
    def setText(self, t): self.text = t
def dialog(stamm, spuren=None, reihe=staemme):
    d = pm.QuickLookDialog.__new__(pm.QuickLookDialog)
    d._de, d._stamm, d._reihe = True, stamm, list(reihe)
    d._spuren = pm.sternspuren_normal(spuren) or {}
    d.btn_spur_start, d.btn_spur_ende = W(), W()
    s = d._spuren   # wie im echten Dialog: die Auswahl steht beim Oeffnen auf dem Gespeicherten
    d.cmb_spur_art = W(idx=1 if s.get('art') == 'komet' else 0)
    d.cmb_spur_aus = W(idx=pm.SPUR_AUSKLINGEN.index(s.get('ausklingen', 2.0)))
    d.spn_spur_schweif, d.lbl_spur_schweif = W(wert=s.get('schweif', 30)), W()
    d.lbl_spur = W()
    d._spur_zeigen()
    return d
d = dialog('S_04')
pruef(not d.btn_spur_start.an and not d.cmb_spur_art.frei and d.sternspuren() is None,
      "ohne Star Trails: Auswahl gesperrt")
d._spur_ende(True)
pruef(not d.btn_spur_ende.an and "Start" in d.lbl_spur.text and d.sternspuren() is None,
      "Ende ohne Start geht nicht, mit Hinweis")
d._spur_start(True)
s = d.sternspuren()
pruef(s and s['start'] == 'S_04' and s['ende'] is None and s['ausklingen'] == 2.0 and d.cmb_spur_art.frei,
      f"Start gesetzt: {s}")
pruef("S_04" in d.lbl_spur.text and "16 Bilder" in d.lbl_spur.text, d.lbl_spur.text)
pruef(not d.spn_spur_schweif.frei, "Schweiflaenge nur beim Kometenschweif")
d.cmb_spur_art.idx = 1; d.spn_spur_schweif.wert = 12; d._spur_geaendert()
pruef(d.sternspuren()['art'] == 'komet' and d.sternspuren()['schweif'] == 12 and d.spn_spur_schweif.frei,
      "Kometenschweif gewaehlt")
e = dialog('S_10', d.sternspuren())
pruef(not e.btn_spur_start.an and not e.btn_spur_ende.an, "anderer Keyframe: weder Start noch Ende")
e._spur_ende(True)
pruef(e.btn_spur_ende.an and e.sternspuren()['ende'] == 'S_10' and e.sternspuren()['art'] == 'komet',
      "Ende an einem spaeteren Keyframe, der Rest bleibt")
f = dialog('S_02', e.sternspuren())
f._spur_ende(True)
pruef(f.sternspuren()['ende'] == 'S_10' and not f.btn_spur_ende.an, "Ende vor dem Start abgelehnt")
f._spur_start(True)
pruef(f.sternspuren()['start'] == 'S_02' and f.sternspuren()['ende'] == 'S_10', "Start nach vorn verlegt, Ende bleibt")
g = dialog('S_12', f.sternspuren())
g._spur_start(True)
pruef(g.sternspuren()['start'] == 'S_12' and g.sternspuren()['ende'] is None,
      "Start hinter das Ende verlegt: das Ende faellt weg")
h = dialog('S_12', g.sternspuren())
pruef(h.btn_spur_start.an, "beim Oeffnen am Start-Keyframe: Start gedrueckt")
h._spur_start(False)
pruef(h.sternspuren() is None and not h.cmb_spur_art.frei, "Start loesen entfernt die Star Trails")
k = dialog('S_10', {'start': 'S_02', 'ende': 'S_10'})
pruef(k.btn_spur_ende.an, "beim Oeffnen am End-Keyframe: Ende gedrueckt")
k._spur_ende(False)
pruef(k.sternspuren() == pm.sternspuren_normal({'start': 'S_02'}), "Ende loesen: wieder bis zum Schluss")

print("=== Verdrahtung ===")
src = open(pm.__file__, encoding="utf-8").read()
pruef("'sternspuren': sternspuren_laden(self.target_dir)," in src, "geht in die Parameter des Laufs")
pruef("sternspuren=sternspuren_laden(self.target_dir)," in src and "neu_spuren = dlg.sternspuren()" in src,
      "der Dialog bekommt und liefert die Einstellung")
pruef(src.count("spuren.bild(") >= 2, "Video und Schnellvorschau rechnen die Spuren")
pruef("self._spuren_status()" in src and "self.lbl_sternspuren" in src, "Statuszeile im Kasten Keyframes")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
