# -*- coding: utf-8 -*-
"""Masken zwischen den Keyframes fuehren: gerade (ab 2 Keyframes) oder im
Bogen (ab 3). Rechenkern (Kreis durch drei Lagen, Bahn durch alle
Keyframes, Winkel auf dem kurzen Weg, starre Form), RapidRAW (radial,
linear, Rechteck, Pfad; Pinsel bleibt) und RawTherapee (Spots der lokalen
Anpassungen, Verlaufsfilter) im ganzen Lauf, Schalter und Statuszeile."""
import os, sys, shutil, json, math, glob, struct
import xml.etree.ElementTree as ET_
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
from PyQt5 import QtCore
import numpy as np
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

def auf_kreis(mx, my, r, grad):
    return (mx + r * math.cos(math.radians(grad)), my + r * math.sin(math.radians(grad)))

def radial(p, w=0.0, rx=100.0):
    return {'typ': 'radial', 'punkte': [p], 'winkel': w, 'werte': {'radiusX': rx}}

print("=== Rechenkern ===")
k = pe._kreis_durch((0, 0), (10, 10), (20, 0))
pruef(k and abs(k[0] - 10) < 1e-9 and abs(k[1]) < 1e-9 and abs(k[2] - 10) < 1e-9, f"Kreis durch drei Punkte: {k}")
pruef(pe._kreis_durch((0, 0), (10, 10), (20, 20)) is None, "drei Punkte auf einer Geraden: kein Kreis")
pruef(pe._kreis_durch((0, 0), (10, 1e-9), (20, 0)) is None, "fast gerade: kein riesiger Kreis")
pruef(pe._winkel_diff(350, 10) == 20 and pe._winkel_diff(10, 350) == -20, "Winkel auf dem kurzen Weg")
pruef(pe._winkel_diff(0, 180) == 180 and pe._winkel_diff(170, -170) == 20, "Winkel ueber 180")

M, R = (1500.0, 1200.0), 800.0
stuetzen = [(0, radial(auf_kreis(*M, R, 200), 350, 100)), (50, radial(auf_kreis(*M, R, 240), 0, 140)),
            (100, radial(auf_kreis(*M, R, 280), 10, 120))]
b = pe.MaskenBahn(stuetzen, 'bogen')
for bild, f in stuetzen:
    pruef(b.an(bild)['punkte'] == f['punkte'], f"Bogen laeuft genau durch den Keyframe {bild}")
abst = [math.hypot(b.an(i)['punkte'][0][0] - M[0], b.an(i)['punkte'][0][1] - M[1]) for i in range(0, 101, 5)]
pruef(max(abs(a - R) for a in abst) < 1e-6, f"drei Keyframes: alles auf dem Kreis ({min(abst):.3f}..{max(abst):.3f})")
w25 = math.degrees(math.atan2(b.an(25)['punkte'][0][1] - M[1], b.an(25)['punkte'][0][0] - M[0])) % 360
pruef(abs(w25 - 220) < 1e-6, f"gleichmaessig auf dem Bogen: nach halber Strecke bei 220 Grad ({w25:.3f})")
pruef(abs(b.an(25)['winkel'] - (-5)) < 1e-9 and abs(b.an(75)['winkel'] - 5) < 1e-9,
      f"Drehung 350 -> 0 -> 10 auf dem kurzen Weg: {b.an(25)['winkel']}, {b.an(75)['winkel']}")
pruef(abs(b.an(25)['werte']['radiusX'] - 120) < 1e-9, "Groesse gleichmaessig")
pruef(b.an(-5)['punkte'] == stuetzen[0][1]['punkte'] and b.an(200)['punkte'] == stuetzen[-1][1]['punkte'],
      "vor und nach der Bahn: die erste bzw. letzte Lage")
g = pe.MaskenBahn(stuetzen, 'gerade')
p0, p1, pm_ = stuetzen[0][1]['punkte'][0], stuetzen[1][1]['punkte'][0], g.an(25)['punkte'][0]
pruef(abs(pm_[0] - (p0[0] + p1[0]) / 2) < 1e-9 and abs(pm_[1] - (p0[1] + p1[1]) / 2) < 1e-9,
      "gerade: in der Mitte zwischen zwei Keyframes genau auf halber Strecke")
pruef(abs(math.hypot(pm_[0] - M[0], pm_[1] - M[1]) - R) > 10, "gerade: nicht auf dem Kreis")
# Mehr als drei Keyframes: durch alle, glatt
viele = [(i * 25, radial(auf_kreis(*M, R, 180 + 20 * i))) for i in range(6)]
bv = pe.MaskenBahn(viele, 'bogen')
pruef(all(bv.an(bi)['punkte'] == f['punkte'] for bi, f in viele), "sechs Keyframes: durch jeden")
abst = [math.hypot(bv.an(i)['punkte'][0][0] - M[0], bv.an(i)['punkte'][0][1] - M[1]) for i in range(126)]
pruef(max(abs(a - R) for a in abst) < 1e-6, "Keyframes auf einem Kreis: die Bahn bleibt auf dem Kreis")
pos = np.array([bv.an(i)['punkte'][0] for i in range(126)])
schritte = np.hypot(*np.diff(pos, axis=0).T)
pruef(schritte.max() / schritte.min() < 1.01, f"gleich schnell, kein Ruck an den Keyframes: {schritte.min():.2f}..{schritte.max():.2f}")
# Gerade Lagen im Bogen-Modus: dann eben gerade
ger = [(0, radial((0.0, 0.0))), (10, radial((100.0, 0.0))), (20, radial((200.0, 0.0)))]
pruef(abs(pe.MaskenBahn(ger, 'bogen').an(5)['punkte'][0][1]) < 1e-9, "drei Lagen auf einer Geraden: gerade Bahn")
# Starre Form (Pfad): dreht sich als Ganzes mit dem Himmel
form0 = [(1000.0, 500.0), (1300.0, 520.0), (1350.0, 700.0), (1050.0, 680.0)]
def gedreht(pkt, grad, um=(1500.0, 1500.0)):
    return [pe._drehen(x - um[0], y - um[1], grad) for x, y in pkt]
def verschoben(pkt, um=(1500.0, 1500.0)):
    return [(x + um[0], y + um[1]) for x, y in pkt]
pfad = [(i * 40, {'typ': 'pen', 'punkte': verschoben(gedreht(form0, -20 * i)), 'winkel': None,
                  'werte': {'feather': 0.3}}) for i in range(3)]
bp = pe.MaskenBahn(pfad, 'bogen')
mitte = bp.an(20)['punkte']
soll = verschoben(gedreht(form0, -10))
pruef(max(math.hypot(a[0] - s[0], a[1] - s[1]) for a, s in zip(mitte, soll)) < 0.5,
      "Pfad, gedreht um einen Punkt: in der Mitte genau halb gedreht, Form unveraendert")

print("=== RapidRAW: Masken lesen und schreiben ===")
pe.set_engine('rr')
def maske(mid, name, subs, deckkraft=100, belichtung=0.5):
    return {'id': mid, 'name': name, 'visible': True, 'invert': False, 'opacity': deckkraft,
            'adjustments': {'exposure': belichtung, 'contrast': 10}, 'subMasks': subs}
def sub_radial(x, y, rot, rx=600.0):
    return {'id': 's-rad', 'type': 'radial', 'visible': True, 'invert': False, 'opacity': 100,
            'mode': 'additive', 'parameters': {'centerX': x, 'centerY': y, 'radiusX': rx,
                                               'radiusY': 300.0, 'rotation': rot, 'feather': 0.5}}
def sub_linear(sx, sy, ex, ey):
    return {'id': 's-lin', 'type': 'linear', 'visible': True, 'invert': False, 'opacity': 100,
            'mode': 'additive', 'parameters': {'startX': sx, 'startY': sy, 'endX': ex, 'endY': ey,
                                               'range': 50.0}}
def sub_pen(pkt):
    return {'id': 's-pen', 'type': 'pen', 'visible': True, 'invert': False, 'opacity': 100,
            'mode': 'additive', 'parameters': {
                'points': [{'x': x, 'y': y, 'inX': -20.0, 'inY': 0.0, 'outX': 20.0, 'outY': 0.0}
                           for x, y in pkt], 'closed': True, 'feather': 0.2}}
PINSEL = {'id': 's-brush', 'type': 'brush', 'visible': True, 'invert': False, 'opacity': 100,
          'mode': 'additive', 'parameters': {'lines': [{'tool': 'brush', 'brushSize': 40,
                                                         'points': [{'x': 1, 'y': 2}], 'feather': 0.5}]}}
def masken_kf(i):
    """Keyframe i (0, 1, 2): Milchstrasse im Bogen, Pfad gedreht, Horizont nur im ersten und letzten."""
    x, y = auf_kreis(*M, R, 200 + 40 * i)
    m = [maske('m-mw', "Milchstraße", [sub_radial(x, y, [350.0, 0.0, 10.0][i])], 50 + 20 * i, 0.2 + 0.2 * i),
         maske('m-band', "Band", [sub_pen(verschoben(gedreht(form0, -20 * i)))]),
         maske('m-pinsel', "Pinsel", [dict(PINSEL, parameters={'lines': [{'tool': 'brush', 'brushSize': 40 + i,
                                                                           'points': [{'x': i, 'y': i}], 'feather': 0.5}]})])]
    if i != 1:
        m.append(maske('m-hor', "Horizont", [sub_linear(0.0, 2000.0 - 300 * i, 6000.0, 2100.0 - 300 * i)]))
    return m
prof = {'Version': {}, 'Exposure': {'Compensation': '0'}, 'rr': {'masks': json.dumps(masken_kf(0))}}
f = pe.masken_formen(prof)
pruef(set(f) == {'rr:m-mw/s-rad', 'rr:m-band/s-pen', 'rr:m-hor/s-lin'}, f"gefuehrte Masken: {sorted(f)}")
pruef(f['rr:m-mw/s-rad']['name'] == "Milchstraße" and f['rr:m-mw/s-rad']['winkel'] == 350.0, "radial: Name, Winkel")
pruef(len(f['rr:m-band/s-pen']['punkte']) == 12, "Pfad: Knoten und beide Griffe als Punkte")
neu = {'rr:m-band/s-pen': dict(f['rr:m-band/s-pen'], punkte=[(x + 5, y + 7) for x, y in f['rr:m-band/s-pen']['punkte']])}
pe.masken_einsetzen(prof, neu)
pk = [m for m in json.loads(prof['rr']['masks']) if m['id'] == 'm-band'][0]['subMasks'][0]['parameters']['points']
pruef(abs(pk[0]['x'] - (verschoben(gedreht(form0, 0))[0][0] + 5)) < 1e-9
      and abs(pk[0]['y'] - (verschoben(gedreht(form0, 0))[0][1] + 7)) < 1e-9,
      "Pfad zurueckgeschrieben: Knoten verschoben")
pruef(abs(pk[0]['inX'] + 20.0) < 1e-9 and abs(pk[0]['outX'] - 20.0) < 1e-9, "Griffe bleiben relativ zum Knoten")
pruef(json.loads(prof['rr']['masks'])[2]['subMasks'][0]['parameters']['lines'][0]['brushSize'] == 40,
      "Pinsel unberuehrt")
pruef(pe.masken_formen({'rr': {'masks': 'kaputt'}}) == {} and pe.masken_formen({}) == {}, "kaputte/fehlende Masken")

print("=== RapidRAW: ganzer Lauf ===")
o = os.path.join(ARBEIT, "masken_rr")
d, _ = szene(o, n=41, seed=31)
KF = (0, 20, 40)
def rr_keyframes():
    for i, kf in enumerate(KF):
        doc = {'version': 1, 'rating': 5, 'adjustments': {
            'exposure': 0.0, 'contrast': 10, 'activeTools': {'basic': True}, 'masks': masken_kf(i)}, 'tags': None}
        open(pe.sidecar(d[kf]), "w", encoding="utf-8").write(json.dumps(doc, indent=2))
def masken_von(i):
    return {m['id']: m for m in json.load(open(pe.sidecar(d[i]), encoding="utf-8"))['adjustments'].get('masks') or []}
rr_keyframes()
e = lauf(parameter(o, d, raw_mode='pass1', make_video=False, engine='rr', art_cli_path=RR_CLI))
pruef(e.ok(), f"Pass 1: {e.fehler}")
rr_keyframes()
kf_vorher = {i: open(pe.sidecar(d[i]), encoding="utf-8").read() for i in KF}
e = lauf(parameter(o, d, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='bogen'))
pruef(e.ok(), f"Pass 2 im Bogen: {e.fehler}")
log = "\n".join(e.log)
pruef("„Milchstraße“: 3 Keyframes - wandert auf einem Bogen mit" in log, "Protokoll: Milchstrasse im Bogen")
pruef("„Horizont“: nur in 1 Keyframe(s) hintereinander" in log, "Protokoll: Horizont zu wenige Keyframes")
pruef("[rr] masks" not in log, "keine Warnung mehr, dass die Masken springen")
pruef(all(json.loads(open(pe.sidecar(d[i]), encoding="utf-8").read())['adjustments']['masks'] ==
          json.loads(kf_vorher[i])['adjustments']['masks'] for i in KF), "Keyframes behalten ihre Masken")
for i in (5, 10, 15, 25, 33):
    p = masken_von(i)['m-mw']['subMasks'][0]['parameters']
    r_ = math.hypot(p['centerX'] - M[0], p['centerY'] - M[1])
    pruef(abs(r_ - R) < 0.01, f"Bild {i}: Milchstrassen-Maske auf dem Bogen (Abstand {r_:.3f})")
p10 = masken_von(10)['m-mw']
pruef(abs(p10['subMasks'][0]['parameters']['rotation'] - (-5)) < 1e-6, f"Bild 10: Drehung -5 Grad: {p10['subMasks'][0]['parameters']['rotation']}")
pruef(abs(p10['opacity'] - 60) < 1e-6 and abs(p10['adjustments']['exposure'] - 0.3) < 1e-6,
      f"Bild 10: Deckkraft und Regler der Maske weich ({p10['opacity']}, {p10['adjustments']['exposure']})")
pk = masken_von(10)['m-band']['subMasks'][0]['parameters']['points']
soll = verschoben(gedreht(form0, -10))
pruef(max(math.hypot(q['x'] - s[0], q['y'] - s[1]) for q, s in zip(pk, soll)) < 0.5, "Bild 10: Pfad halb gedreht")
pruef(masken_von(9)['m-pinsel'] == masken_von(0)['m-pinsel'] and masken_von(11)['m-pinsel'] == masken_von(20)['m-pinsel'],
      "Pinsel kommt wie bisher vom naeheren Keyframe")
pruef('m-hor' in masken_von(5) and masken_von(5)['m-hor'] == masken_von(0)['m-hor'], "Horizont (nur 1 Keyframe hintereinander) unveraendert")

e = lauf(parameter(o, d, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='gerade'))
pruef(e.ok(), f"Pass 2 gerade: {e.fehler}")
p = masken_von(10)['m-mw']['subMasks'][0]['parameters']
a_, b_ = auf_kreis(*M, R, 200), auf_kreis(*M, R, 240)
pruef(abs(p['centerX'] - (a_[0] + b_[0]) / 2) < 0.01 and abs(p['centerY'] - (a_[1] + b_[1]) / 2) < 0.01,
      "gerade: Bild 10 genau zwischen Keyframe 0 und 20")

e = lauf(parameter(o, d, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='aus'))
pruef(e.ok() and masken_von(9) == masken_von(0) and masken_von(11) == masken_von(20),
      "aus: wie bisher, die Masken wechseln in der Mitte")
pruef(not any("Maske „" in z for z in e.log), "aus: keine Maskenzeilen im Protokoll")

# Zwei Keyframes mit Bogen: bleibt wie ohne Fuehrung
o2 = os.path.join(ARBEIT, "masken_rr2")
d2, _ = szene(o2, n=21, seed=32)
for j, kf in enumerate((0, 20)):
    doc = {'version': 1, 'rating': 5, 'adjustments': {'exposure': 0.0, 'contrast': 10,
           'activeTools': {'basic': True}, 'masks': masken_kf(2 * j)}, 'tags': None}
    open(pe.sidecar(d2[kf]), "w", encoding="utf-8").write(json.dumps(doc))
e = lauf(parameter(o2, d2, raw_mode='pass1', make_video=False, engine='rr', art_cli_path=RR_CLI))
e = lauf(parameter(o2, d2, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='bogen'))
pruef(e.ok() and any("„Milchstraße“: nur in 2 Keyframe(s) hintereinander - auf einem Bogen braucht mindestens 3" in z
                     for z in e.log), f"zwei Keyframes, Bogen: Hinweis ({[z for z in e.log if 'Maske' in z][:2]})")
m9 = {m['id']: m for m in json.load(open(pe.sidecar(d2[9]), encoding="utf-8"))['adjustments']['masks']}
m0 = {m['id']: m for m in json.load(open(pe.sidecar(d2[0]), encoding="utf-8"))['adjustments']['masks']}
pruef(m9['m-mw']['subMasks'] == m0['m-mw']['subMasks'], "zwei Keyframes, Bogen: Lage wie ohne Fuehrung")

print("=== RapidRAW: in jedem Keyframe einzeln gezeichnet (eigene Kennungen) ===")
o6 = os.path.join(ARBEIT, "masken_rr_einzeln")
d6, _ = szene(o6, n=41, seed=35)
def einzeln_kf(i):
    x, y = auf_kreis(*M, R, 200 + 40 * i)
    m = maske(f'id-{i}', "Mask 2", [dict(sub_radial(x, y, 0.0), id=f'sub-{i}')], 100, 4.0 + i)
    leer = maske(f'leer-{i}', "Mask 1", [])
    return [leer, m]
def einzeln_schreiben():
    for i, kf in enumerate(KF):
        doc = {'version': 1, 'rating': 5, 'adjustments': {'exposure': 0.0, 'contrast': 10,
               'activeTools': {}, 'masks': einzeln_kf(i)}, 'tags': None}
        open(pe.sidecar(d6[kf]), "w", encoding="utf-8").write(json.dumps(doc, indent=2))
einzeln_schreiben()
kfp6 = [(kf, pe.strip_rank(pe.read_arp_dict(pe.sidecar(d6[kf])))) for kf in KF]
plan6 = pe.masken_planen(kfp6, 'bogen')
pruef(len(plan6['bericht']) == 1 and plan6['bericht'][0]['gefuehrt'] and plan6['bericht'][0]['am_namen']
      and plan6['bericht'][0]['keyframes'] == 3, f"am Namen erkannt: {plan6['bericht']}")
e = lauf(parameter(o6, d6, raw_mode='pass1', make_video=False, engine='rr', art_cli_path=RR_CLI))
einzeln_schreiben()
e = lauf(parameter(o6, d6, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='bogen'))
pruef(e.ok() and any("Am Namen erkannt" in z for z in e.log), f"Protokoll: am Namen erkannt ({e.fehler})")
def m6(i):
    return {m['name']: m for m in json.load(open(pe.sidecar(d6[i]), encoding="utf-8"))['adjustments']['masks']}
for i, kf_nah in ((5, 0), (15, 20), (25, 20), (35, 40)):
    mm = m6(i)['Mask 2']
    p_ = mm['subMasks'][0]['parameters']
    pruef(abs(math.hypot(p_['centerX'] - M[0], p_['centerY'] - M[1]) - R) < 0.01,
          f"einzeln gezeichnet, Bild {i}: auf dem Bogen")
    pruef(mm['id'] == f'id-{KF.index(kf_nah)}', f"Bild {i}: Kennung des naeheren Keyframes ({mm['id']})")
pruef(abs(m6(10)['Mask 2']['adjustments']['exposure'] - 4.5) < 1e-6, "Regler der Maske ueber den Namen weich")

print("=== RapidRAW: erster Keyframe anders benannt (wie im Ordner 2) ===")
def anders_kf(i):
    x, y = auf_kreis(*M, R, 200 + 40 * i)
    if i == 0:     # leere "Mask 1", die Form in "Mask 2"
        return [maske('leer', "Mask 1", []), maske('a0', "Mask 2", [dict(sub_radial(x, y, 0.0), id='s0')])]
    return [maske(f'b{i}', "Mask 1", [dict(sub_radial(x, y, 0.0), id=f's{i}')])]
kfp7 = [(kf, {'rr': {'masks': json.dumps(anders_kf(i))}}) for i, kf in enumerate(KF)]
plan7 = pe.masken_planen(kfp7, 'bogen')
pruef(len(plan7['bericht']) == 1 and plan7['bericht'][0]['keyframes'] == 3 and plan7['bericht'][0]['an_art'],
      f"anders benannt, aber die einzige radiale Maske: dieselbe ({plan7['bericht']})")
pruef(plan7['bericht'][0]['name'] == "Mask 2 / Mask 1", f"Name zeigt beide: {plan7['bericht'][0]['name']}")
f5 = pe.masken_fuer_bild(plan7, 5)
pruef(list(f5) == ['rr:a0/s0'], f"Bild 5 schreibt in die Maske seines naeheren Keyframes: {list(f5)}")
pruef(list(pe.masken_fuer_bild(plan7, 15)) == ['rr:b1/s1'], "Bild 15: Maske des Keyframes 20")
# Farbe der Maske aendert sich von Keyframe zu Keyframe (anders benannt):
# sie geht mit ueber, statt in der Mitte zu springen
def farbig(i):
    ms = anders_kf(i)
    ms[-1]['adjustments'].update(temperature=[50, -20, -20][i],
                                 colorGrading={'global': {'hue': [350, 10, 10][i], 'saturation': 40}})
    return ms
pe.set_engine('rr')
o9 = os.path.join(ARBEIT, "masken_rr_farbe")
d9, _ = szene(o9, n=41, seed=36)
def farbe_schreiben():
    for i, kf in enumerate(KF):
        doc = {'version': 1, 'rating': 5, 'adjustments': {'exposure': 0.0, 'contrast': 10,
               'activeTools': {}, 'masks': farbig(i)}, 'tags': None}
        open(pe.sidecar(d9[kf]), "w", encoding="utf-8").write(json.dumps(doc))
farbe_schreiben()
e = lauf(parameter(o9, d9, raw_mode='pass1', make_video=False, engine='rr', art_cli_path=RR_CLI))
farbe_schreiben()
e = lauf(parameter(o9, d9, raw_mode='pass2', make_video=False, engine='rr', art_cli_path=RR_CLI,
                   masken_fuehrung='gerade'))
pruef(e.ok(), f"Farbe: Pass 2 ({e.fehler})")
def m9(i):
    return [m for m in json.load(open(pe.sidecar(d9[i]), encoding="utf-8"))['adjustments']['masks'] if m['subMasks']][0]
for i, soll_t in ((5, 32.5), (10, 15.0), (15, -2.5)):
    pruef(abs(m9(i)['adjustments']['temperature'] - soll_t) < 1e-6,
          f"Bild {i}: Farbtemperatur der Maske weich {m9(i)['adjustments']['temperature']} (soll {soll_t})")
hue10 = m9(10)['adjustments']['colorGrading']['global']['hue']
pruef(abs(hue10 - 0) < 1e-6 or abs(hue10 - 360) < 1e-6, f"Farbton 350 -> 10 ueber 0: Bild 10 bei {hue10}")
pruef(m9(5)['id'] == 'a0' and m9(15)['id'] == 'b1', "Kennung jeweils vom naeheren Keyframe")

# zwei radiale in einem Keyframe: nicht zusammenraten
zwei = [(kf, {'rr': {'masks': json.dumps(anders_kf(i) + ([maske('z', "Mask 3", [dict(sub_radial(1, 1, 0.0), id='z')])] if i == 1 else []))}})
        for i, kf in enumerate(KF)]
plan8 = pe.masken_planen(zwei, 'bogen')
pruef(all(not z_['an_art'] for z_ in plan8['bericht']), f"mehrdeutig: nichts zusammengelegt ({plan8['bericht']})")

print("=== RawTherapee: ganzer Lauf ===")
pe.set_engine('rt')
o3 = os.path.join(ARBEIT, "masken_rt")
d3, _ = szene(o3, n=41, seed=33)
e = lauf(parameter(o3, d3, raw_mode='pass1', make_video=False, engine='rt', art_cli_path=RT_CLI))
pruef(e.ok(), f"RT Pass 1: {e.fehler}")
W, H = 300, 200                          # Pruefbilder
MR, RR_ = (150.0, 130.0), 90.0       # ganz im Bild (RawTherapee kennt nur -1000..1000)
def rel(p):
    return (int(round(p[0] / W * 2000)), int(round(p[1] / H * 2000)))
for i, kf in enumerate(KF):
    prof = pe.read_arp_dict(pe.sidecar(d3[kf]))
    prof.setdefault('General', {})['Rank'] = '5'
    cx, cy = rel(auf_kreis(*MR, RR_, 200 + 40 * i))
    prof['Locallab'] = {'Enabled': 'true', 'Nspot': '1', 'Selspot': '0', 'Name_0': 'Milchstraße',
                        'Shape_0': 'ELI', 'CenterX_0': str(cx), 'CenterY_0': str(cy), 'Circrad_0': '18',
                        'Loc_0': '150;150;150;150', 'Transit_0': '60'}
    prof['Gradient'] = {'Enabled': 'true', 'Degree': ['170', '180', '-170'][i], 'Feather': '25',
                        'Strength': '0.6', 'CenterX': str(-20 + 20 * i), 'CenterY': '10'}
    pe.write_arp_dict(pe.sidecar(d3[kf]), prof)
e = lauf(parameter(o3, d3, raw_mode='pass2', make_video=False, engine='rt', art_cli_path=RT_CLI,
                   masken_fuehrung='bogen'))
pruef(e.ok(), f"RT Pass 2 im Bogen: {e.fehler}")
pruef(any("„Milchstraße“: 3 Keyframes" in z for z in e.log) and any("„Verlaufsfilter“: 3 Keyframes" in z for z in e.log),
      "RT: Spot und Verlaufsfilter im Protokoll")
for i in (5, 10, 30):
    lk = pe.read_arp_dict(pe.sidecar(d3[i]))['Locallab']
    x, y = int(lk['CenterX_0']) / 2000 * W, int(lk['CenterY_0']) / 2000 * H
    r_ = math.hypot(x - MR[0], y - MR[1])
    pruef(abs(r_ - RR_) < 0.5, f"RT Bild {i}: Spot auf dem Bogen in Bildpunkten (Abstand {r_:.2f})")
gr = pe.read_arp_dict(pe.sidecar(d3[10]))['Gradient']
pruef(abs(abs(float(gr['Degree'])) - 175) < 0.01, f"RT Verlaufsfilter: 170 -> 180 auf dem kurzen Weg: {gr['Degree']}")
gr = pe.read_arp_dict(pe.sidecar(d3[30]))['Gradient']
pruef(abs(abs(float(gr['Degree'])) - 175) < 0.01 and gr['CenterX'] == '10', f"RT Verlaufsfilter: 180 -> -170: {gr}")
pruef(pm.bild_masse(d3[0]) == (300, 200), f"Bildgroesse fuer die Umrechnung: {pm.bild_masse(d3[0])}")
pruef(pm.bild_masse(os.path.join(o3, "fehlt.NEF")) is None, "Bildgroesse: unlesbar -> None")

print("=== ART: ganzer Lauf ===")
pe.set_engine('art')
o4 = os.path.join(ARBEIT, "masken_art")
d4, _ = szene(o4, n=41, seed=34)
e = lauf(parameter(o4, d4, raw_mode='pass1', make_video=False, engine='art', art_cli_path=ART_CLI))
pruef(e.ok(), f"ART Pass 1: {e.fehler}")
def art_xy(p):
    return (p[0] / (W / 2) * 100, p[1] / (H / 2) * 100)
MA, RA = (0.0, 30.0), 60.0                      # in Bildpunkten um die Bildmitte
POLY = [(-20.0, -10.0), (20.0, -12.0), (25.0, 15.0), (-15.0, 12.0)]
for i, kf in enumerate(KF):
    prof = pe.read_arp_dict(pe.sidecar(d4[kf]))
    prof.setdefault('General', {})['Rank'] = '5'
    x, y = art_xy(auf_kreis(*MA, RA, 200 + 40 * i))
    knoten = []
    for px, py in gedreht(POLY, -20 * i, um=(0.0, 0.0)):
        kx, ky = art_xy((px + 10, py - 20))
        knoten += [kx, ky, 0.5]
    prof['ColorCorrection'] = {'Enabled': 'true', 'AreaMaskType_0': 'rectangle',
                               'AreaMaskX_0': f"{x:.3f}", 'AreaMaskY_0': f"{y:.3f}",
                               'AreaMaskWidth_0': '30', 'AreaMaskHeight_0': '20',
                               'AreaMaskAngle_0': ['170', '180', '-170'][i], 'AreaMaskRoundness_0': '0',
                               'AreaMaskMode_0': 'additive', 'AreaMaskShapeFeather_0': '10',
                               'AreaMaskShapeBlur_0': '0',
                               'AreaMask_1_Type_0': 'polygon',
                               'AreaMask_1_Knots_0': pe._art_knoten_schreiben(knoten, 'b64'),
                               'AreaMask_1_Mode_0': 'additive', 'AreaMask_1_ShapeFeather_0': '5',
                               'AreaMask_1_ShapeBlur_0': '0'}
    pe.write_arp_dict(pe.sidecar(d4[kf]), prof)
f = pe.masken_formen(pe.read_arp_dict(pe.sidecar(d4[0])), (W, H))
pruef(len(f) == 2 and {v['typ'] for v in f.values()} == {'art-rectangle', 'art-polygon'}, f"ART: Formen {sorted(f)}")
e = lauf(parameter(o4, d4, raw_mode='pass2', make_video=False, engine='art', art_cli_path=ART_CLI,
                   masken_fuehrung='bogen'))
pruef(e.ok(), f"ART Pass 2 im Bogen: {e.fehler}")
pruef(sum("3 Keyframes - wandert auf einem Bogen mit" in z for z in e.log) == 2, "ART: beide Formen im Protokoll")
for i in (5, 10, 30):
    cc = pe.read_arp_dict(pe.sidecar(d4[i]))['ColorCorrection']
    x = float(cc['AreaMaskX_0']) / 100 * W / 2
    y = float(cc['AreaMaskY_0']) / 100 * H / 2
    r_ = math.hypot(x - MA[0], y - MA[1])
    pruef(abs(r_ - RA) < 0.01, f"ART Bild {i}: Rechteck auf dem Bogen (Abstand {r_:.3f})")
cc = pe.read_arp_dict(pe.sidecar(d4[10]))['ColorCorrection']
pruef(abs(abs(float(cc['AreaMaskAngle_0'])) - 175) < 0.01, f"ART: Winkel 170 -> 180 auf dem kurzen Weg: {cc['AreaMaskAngle_0']}")
kn, art_ = pe._art_knoten_lesen(cc['AreaMask_1_Knots_0'])
ist = [(kn[j] / 100 * W / 2, kn[j + 1] / 100 * H / 2) for j in range(0, len(kn), 3)]
soll = [(px + 10, py - 20) for px, py in gedreht(POLY, -10, um=(0.0, 0.0))]
pruef(art_ == 'b64' and max(math.hypot(a[0] - s[0], a[1] - s[1]) for a, s in zip(ist, soll)) < 0.1,
      "ART Bild 10: Polygon halb gedreht (16-Bit-Knoten)")
pruef(pe._art_knoten_lesen("1;2;3;")[0] == [1.0, 2.0, 3.0] and pe._art_knoten_schreiben([1.0, 2.5, 3.0], 'liste') == "1;2.5;3;",
      "ART: alte Knotenliste mit Semikolon")

print("=== darktable: Keyframe-Verteilung ===")
pe.set_engine('dt')
DATEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "daten")
KF_XMP = open(os.path.join(DATEN, "keyframe.xmp"), encoding="utf-8").read()
assert '<darktable:masks_history>\n    <rdf:Seq/>\n   </darktable:masks_history>' in KF_XMP
DW, DH = 3000, 2000                              # ohne lesbares RAW: Vorgabe
def dt_li(num, mid, typ, name, roh, gz=False):
    punkte = pe._dt_params_schreiben(roh, 'gz' if gz else '')
    return (f'<rdf:li darktable:mask_num="{num}" darktable:mask_id="{mid}" darktable:mask_type="{typ}" '
            f'darktable:mask_name="{name}" darktable:mask_version="6" darktable:mask_points="{punkte}" '
            f'darktable:mask_nb="{len(roh) // 36 if typ == 2 else 1}" darktable:mask_src="0000000000000000"/>')
def dt_kf(i):
    ex, ey = auf_kreis(1500.0, 1300.0, 700.0, 200 + 40 * i)
    ell = struct.pack('<6fi', ex / DW, ey / DH, 0.1, 0.05, [350.0, 0.0, 10.0][i], 0.05, 0)
    kreis = struct.pack('<4f', (500 + 100 * i) / DW, 400 / DH, 0.08, 0.02)
    pfad = b''.join(struct.pack('<8fi', (x + 1500) / DW, (y + 800) / DH, (x + 1480) / DW, (y + 800) / DH,
                                (x + 1520) / DW, (y + 800) / DH, 0.01, 0.01, 0)
                    for x, y in gedreht(POLY, -20 * i, um=(0.0, 0.0)))
    pinsel = struct.pack('<10fi', *([0.5] * 10), 0)
    lis = [dt_li(1, 111, 32, "Milchstraße", ell), dt_li(1, 222, 1, "Kreis", kreis, gz=True),
           dt_li(1, 333, 2, "Pfad", pfad), dt_li(1, 444, 64, "Pinsel", pinsel),
           dt_li(0, 111, 32, "Milchstraße", struct.pack('<6fi', 0.1, 0.1, 0.1, 0.1, 0.0, 0.1, 0))]
    return KF_XMP.replace('<darktable:masks_history>\n    <rdf:Seq/>\n   </darktable:masks_history>',
                          '<darktable:masks_history><rdf:Seq>' + ''.join(lis) + '</rdf:Seq></darktable:masks_history>')
o5 = os.path.join(ARBEIT, "masken_dt"); shutil.rmtree(o5, ignore_errors=True); os.makedirs(o5)
d5 = []
NORMAL_XMP = open(os.path.join(DATEN, "normal.xmp"), encoding="utf-8").read()
for i in range(41):
    f_ = os.path.join(o5, f"IMG_{i:03d}.NEF"); open(f_, "wb").write(b"x"); d5.append(f_)
    open(f_ + ".xmp", "w", encoding="utf-8").write(NORMAL_XMP)
json.dump({os.path.basename(f_): 0.0 for f_ in d5}, open(pm.pl_datei(o5, pm.DEFLICKER_DB, anlegen=True), "w"))
for i, kf in enumerate(KF):
    open(d5[kf] + ".xmp", "w", encoding="utf-8").write(dt_kf(i))
pruef(pe.check_is_keyframe(d5[0] + ".xmp"), "darktable-Keyframe erkannt")
f = pe.masken_formen(pe.read_arp_dict(d5[0] + ".xmp"), (DW, DH))
pruef(set(f) == {'dt:111', 'dt:222', 'dt:333'}, f"darktable: Ellipse, Kreis, Pfad (ohne Pinsel): {sorted(f)}")
pruef(abs(f['dt:111']['winkel'] - 350.0) < 1e-4, "darktable: juengster Verlaufsschritt der Ellipse zaehlt")
w5 = pm.Worker(parameter(o5, d5, engine='dt', masken_fuehrung='bogen'))
logs = []; w5.log.connect(logs.append)
w5._prepare_keyframe_profiles(d5)
alles = "\n".join(logs)
pruef("„Milchstraße“: 3 Keyframes - wandert auf einem Bogen mit" in alles and "„Pfad“: 3 Keyframes" in alles,
      f"darktable: Protokoll ({[z for z in logs if 'Maske' in z][:4]})")
pruef("Modul-Reihenfolge/Masken" not in alles, "darktable: keine Warnung mehr, dass die Masken springen")
for i in (5, 10, 30):
    fi = pe.masken_formen(pe.read_arp_dict(d5[i] + ".xmp"), (DW, DH))
    x, y = fi['dt:111']['punkte'][0]
    pruef(abs(math.hypot(x - 1500, y - 1300) - 700) < 0.5, f"darktable Bild {i}: Ellipse auf dem Bogen")
fi = pe.masken_formen(pe.read_arp_dict(d5[10] + ".xmp"), (DW, DH))
pruef(abs(fi['dt:111']['winkel'] - (-5)) < 1e-3, f"darktable: Drehung -5 Grad: {fi['dt:111']['winkel']}")
soll = [(x + 1500, y + 800) for x, y in gedreht(POLY, -10, um=(0.0, 0.0))]
pruef(max(math.hypot(a[0] - s[0], a[1] - s[1]) for a, s in zip(fi['dt:333']['punkte'][0::3], soll)) < 0.5,
      "darktable Bild 10: Pfad halb gedreht")
pruef(abs(fi['dt:222']['punkte'][0][0] - 550) < 0.5, "darktable: Kreis (komprimiert gespeichert) wandert mit")
roh_li = [li for li in ET_.fromstring(pe.read_arp_dict(d5[10] + ".xmp")[pe.DT_STAPEL]['masks_history']).iter()
          if li.get('{http://darktable.sf.net/}mask_id') == '222']
pruef(roh_li and roh_li[0].get('{http://darktable.sf.net/}mask_points').startswith('gz'), "darktable: bleibt komprimiert")
pin = [li for li in ET_.fromstring(pe.read_arp_dict(d5[10] + ".xmp")[pe.DT_STAPEL]['masks_history']).iter()
       if li.get('{http://darktable.sf.net/}mask_id') == '444']
pruef(pin and pe.dt_params_lesen(pin[0].get('{http://darktable.sf.net/}mask_points')) == struct.pack('<10fi', *([0.5] * 10), 0),
      "darktable: Pinsel unberuehrt")

print("=== Lightroom ===")
pruef(not pe.masken_unterstuetzt('lr'), "Lightroom: ohne Maskenfuehrung")
pe.set_engine('lr')
pruef(pe.masken_formen({'crs': {}}) == {} and pe.masken_planen([(0, {}), (5, {}), (9, {})], 'bogen') ==
      {'bahnen': {}, 'bericht': []}, "Lightroom: leerer Plan")

print("=== Schalter und Statuszeile ===")
pe.set_engine('rr')
w = pm.MainWindow()
w.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('rr')); pe.set_engine('rr')
w.txt_art_path.setText(RR_CLI); w.rb_raw.setChecked(True)
w._set_folder(o); pe.set_engine('rr')
rr_keyframes()
w.cmb_masken.setCurrentIndex(2); w._recount_keyframes()
pruef("„Milchstraße“: 3 Keyframes – folgt einem Bogen" in w.lbl_masken.text(), f"Status: {w.lbl_masken.text()!r}")
pruef("„Horizont“: nur 1 Keyframe(s) hintereinander – braucht mindestens 3" in w.lbl_masken.text(), "Status: Horizont")
pruef(w.lbl_masken.isVisible() and w.cmb_masken.isEnabled(), "Status sichtbar, Schalter aktiv")
pruef(w.btn_maskenbahn.isEnabled(), "Maskenbahn ansehen: aktiv, sobald eine Maske gefuehrt wird")
pruef(w._masken_modus() == 'bogen', "Modus Bogen")
pruef(pm.ordner_optionen(o)['masken'] == 'bogen', f"je Ordner gemerkt: {pm.ordner_optionen(o)}")
w.cmb_masken.setCurrentIndex(1)
pruef("wandert gerade mit" in w.lbl_masken.text(), "Status gerade")
w.cmb_masken.setCurrentIndex(0)
pruef(not w.lbl_masken.isVisible() and pm.ordner_optionen(o)['masken'] == 'aus', "aus: keine Statuszeile, nicht gemerkt")
pruef(not w.btn_maskenbahn.isEnabled(), "aus: Maskenbahn ansehen gesperrt")
w.cmb_masken.setCurrentIndex(2)
w.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('art')); w._on_engine_changed()
pruef(w.cmb_masken.isEnabled() and w._masken_modus() == 'bogen', "ART: Schalter aktiv")
w.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('lr')); w._on_engine_changed()
pruef(not w.cmb_masken.isEnabled() and "Für alle Engines außer Lightroom" in w.lbl_masken.text(),
      "Lightroom: Schalter ausgegraut, mit Hinweis")
pruef(w._masken_modus() == 'aus', "Lightroom: Lauf ohne Maskenfuehrung")
pe.set_engine('rr')
src = open(os.path.join(os.path.dirname(os.path.abspath(pm.__file__)), "purelapse_main.py"), encoding="utf-8").read()
pruef("'masken_fuehrung': self._masken_modus()" in src, "die Einstellung geht in den Lauf (und die Warteschlange)")
import purelapse_texte as tx
for k_ in ("TT_MASKEN",):
    pruef(k_ in tx.TRANSLATIONS and k_ in tx.TRANSLATIONS_TT_EN, f"Hover-Text {k_} deutsch und englisch")
pruef("mindestens 3 Keyframes" in tx.TRANSLATIONS["TT_MASKEN"] and "at least 3 keyframes" in tx.TRANSLATIONS_TT_EN["TT_MASKEN"],
      "Hover-Text nennt die Mindestzahl")
for t_ in ("Masken zwischen Keyframes:", "Nicht führen", "Gerade führen (ab 2 Keyframes)",
           "Im Bogen führen (ab 3 Keyframes)"):
    pruef(t_ in tx.TRANSLATIONS, f"Uebersetzung fehlt: {t_}")

print("=== Statuszeile nach dem Einlesen ===")
pe.set_engine('rr')
w2 = pm.MainWindow()
w2.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('rr')); pe.set_engine('rr')
w2.rb_raw.setChecked(True)
w2.cmb_masken.setCurrentIndex(2)
w2._nef_files = []
w2._masken_status()
pruef("eingelesen" in w2.lbl_masken.text(), f"vor dem Einlesen: kein falsches 'keine Formmaske' ({w2.lbl_masken.text()!r})")
rr_keyframes()
w2._on_scan_done(0, len(d), [], list(d), 3)
pruef("„Milchstraße“: 3 Keyframes – folgt einem Bogen" in w2.lbl_masken.text(),
      f"nach dem Einlesen: Masken erkannt ({w2.lbl_masken.text()!r})")
w2._on_scan_done(0, 1, [], [os.path.join(o, "keins.NEF")], 0)
pruef("Noch keine Keyframes" in w2.lbl_masken.text(), f"ohne Keyframes: eigener Hinweis ({w2.lbl_masken.text()!r})")

print("=== Keyframe-Dialog schliesst ohne zu warten ===")
class Faden:
    def __init__(self): self.abgebrochen = False; self.finished = Sig_()
    def abbrechen(self): self.abgebrochen = True
    def isRunning(self): return True
    def wait(self, *a): raise AssertionError("das Fenster wartet auf die Engine")
class Sig_:
    def __init__(self): self.f = []
    def connect(self, f): self.f.append(f)
    def emit(self):
        for f in self.f: f()
ql = pm.QuickLookDialog.__new__(pm.QuickLookDialog)
class Uhr:
    def stop(self): pass
ql._echt_timer = ql._v_timer = ql._puls_timer = Uhr()
ql._echt_alle = [Faden(), Faden()]
try:
    ql._echt_beenden()
    gewartet = ""
except AssertionError as fehler:
    gewartet = str(fehler)
pruef(not gewartet, f"Abbrechen schliesst sofort: {gewartet}")
pruef(all(f.abgebrochen for f in ql._echt_alle) and all(f in pm.NACHLAUFENDE_FAEDEN for f in ql._echt_alle),
      "Engine abgebrochen, Faeden laufen im Hintergrund zu Ende")
for f in ql._echt_alle:
    f.finished.emit()
pruef(not any(f in pm.NACHLAUFENDE_FAEDEN for f in ql._echt_alle), "fertige Faeden werden losgelassen")

print("=== Maskenbahn ansehen: Zeichnen ===")
pe.set_engine('rr')
MS = (6000, 4000)
f_rad = {'typ': 'radial', 'punkte': [(3000.0, 1000.0)], 'winkel': 30.0, 'werte': {'radiusX': 600.0, 'radiusY': 300.0}}
um = pe.masken_umriss(f_rad, MS)
pruef(len(um) == 1 and len(um[0]) > 30, "radial: eine geschlossene Ellipse")
xs, ys = [p_[0] for p_ in um[0]], [p_[1] for p_ in um[0]]
pruef(abs((max(xs) + min(xs)) / 2 - 0.5) < 1e-6 and abs((max(ys) + min(ys)) / 2 - 0.25) < 1e-6,
      "radial: Mitte normiert bei (0,5 | 0,25)")
pruef(pe.masken_mitte_normiert(f_rad, MS) == (0.5, 0.25), "Mitte normiert")
um = pe.masken_umriss({'typ': 'linear', 'punkte': [(0.0, 2000.0), (6000.0, 2000.0)], 'winkel': None,
                       'werte': {'range': 400.0}}, MS)
pruef(len(um) == 3 and abs(um[1][0][1] - um[2][0][1]) - 0.2 < 1e-9, "linear: Linie und Uebergangsbreite")
um = pe.masken_umriss({'typ': 'spot', 'punkte': [(0.0, 0.0)], 'winkel': None, 'form': 'ELI',
                       'werte': {'lx': 300, 'lxl': 300, 'ly': 200, 'lyt': 200}}, MS)
xs = [p_[0] for p_ in um[0]]
pruef(abs(min(xs) - 0.35) < 1e-6 and abs(max(xs) - 0.65) < 1e-6, "RawTherapee-Spot: von der Bildmitte aus, Ausdehnung")
um = pe.masken_umriss({'typ': 'art-rectangle', 'punkte': [(0.0, 0.0)], 'winkel': 0.0,
                       'werte': {'Width': 50.0, 'Height': 20.0}}, MS)
xs = [p_[0] for p_ in um[0]]
pruef(abs(min(xs) - 0.25) < 1e-6 and abs(max(xs) - 0.75) < 1e-6, "ART-Rechteck: Breite in Prozent der Bildbreite")
um = pe.masken_umriss({'typ': 'dt-kreis', 'punkte': [(3000.0, 2000.0)], 'winkel': None,
                       'werte': {'radius': 0.1, 'border': 0.01}}, MS)
ys = [p_[1] for p_ in um[0]]
pruef(abs(max(ys) - min(ys) - 0.2) < 1e-3, "darktable-Kreis: Radius bezogen auf die kuerzere Seite")
for typ_ in ('verlauf', 'art-gradient', 'dt-verlauf'):
    pruef(len(pe.masken_umriss({'typ': typ_, 'punkte': [(0.0, 0.0)], 'winkel': 45.0, 'werte': {}}, MS)[0]) == 2,
          f"{typ_}: eine lange Linie")
kn = [(1000.0, 1000.0), (980.0, 1000.0), (1020.0, 1000.0), (2000.0, 1000.0), (1980.0, 1000.0), (2020.0, 1000.0),
      (1500.0, 2000.0), (1480.0, 2000.0), (1520.0, 2000.0)]
for typ_ in ('pen', 'dt-pfad'):
    um = pe.masken_umriss({'typ': typ_, 'punkte': kn, 'winkel': None, 'werte': {}}, MS)
    pruef(len(um[0]) > 20 and um[0][0] == um[0][-1], f"{typ_}: geschlossene Kurve")
pruef(pe.masken_umriss({'typ': 'unbekannt', 'punkte': [(0.0, 0.0)], 'werte': {}}, MS) == [], "unbekannt: nichts")

print("=== Maskenbahn ansehen: Bahn und Bild ===")
rr_keyframes()
kfp = [(i, pe.strip_rank(pe.read_arp_dict(pe.sidecar(d[i])))) for i in KF]
plan = pe.masken_planen(kfp, 'bogen', MS)
spur = pe.maskenbahn_spur(plan, MS)
pruef(set(spur) == {'rr:m-mw/s-rad', 'rr:m-band/s-pen'}, f"Spuren der gefuehrten Masken: {sorted(spur)}")
lagen = spur['rr:m-mw/s-rad']['keyframes']
pruef([b_ for b_, _p in lagen] == list(KF), "Keyframe-Lagen")
pruef(all(abs(math.hypot(u * MS[0] - M[0], v * MS[1] - M[1]) - R) < 0.01 for _b, (u, v) in spur['rr:m-mw/s-rad']['spur']),
      "Spur der Milchstrasse liegt auf dem Kreis")
bild10 = pe.maskenbahn_bild(plan, kfp, 10, MS)
pruef(len(bild10) == 2 and not any(kf_ for *_x, kf_ in bild10), "Bild 10: zwei Masken, kein Keyframe")
pruef(all(kf_ for *_x, kf_ in pe.maskenbahn_bild(plan, kfp, 20, MS)), "Bild 20: Keyframe")
vor = pe.maskenbahn_bild(plan, kfp, 0, MS)
pruef(vor[0][2]['punkte'] == pe.masken_formen(kfp[0][1])[vor[0][0]]['punkte'], "am Anfang: Lage des ersten Keyframes")

print("=== Maskenbahn ansehen: Fenster ===")
pe.set_engine('rr')
dlg = pm.MaskenBahnDialog(None, d, 'bogen', 'de')
pruef(dlg.slider.value() == 0 and dlg.nummer == 0, "startet beim ersten Keyframe")
pruef(getattr(dlg.slider, '_max', None) == len(d) - 1, "Schieberegler ueber alle Bilder")
dlg.slider.setValue(10); dlg.zeigen(10)
pruef("Bild 11 von 41" in dlg.lbl_bild.text() and len(dlg.flaeche.umrisse) == 2, f"Bild 11: {dlg.lbl_bild.text()}")
pruef(10 in dlg._bilder or dlg.flaeche.hintergrund is not None, "Vorschaubild geladen")
pruef(len(dlg._bilder) <= 60, "Zwischenspeicher begrenzt")
mitte_bogen = dlg.flaeche.umrisse[0][1][0][0]
dlg.cmb_modus.setCurrentIndex(0); dlg._planen()
pruef(dlg.modus() == 'gerade' and dlg.flaeche.umrisse[0][1][0][0] != mitte_bogen, "gerade/Bogen im Fenster umschaltbar")
dlg._keyframe(1)
pruef(dlg.nummer == 20 and "★" in dlg.lbl_bild.text(), "zum naechsten Keyframe")
dlg._keyframe(-1)
pruef(dlg.nummer == 0, "zum vorherigen Keyframe")
dlg.zeigen(500)
pruef(dlg.nummer == len(d) - 1, "Spulen ueber das Ende hinaus: letztes Bild")
dlg.zeigen(5); dlg._abspielen()
pruef(dlg.nummer == 6, "Abspielen: naechstes Bild")
class Taste:
    def __init__(self, k): self.k = k
    def key(self): return self.k
dlg.keyPressEvent(Taste(QtCore.Qt.Key_Left))
pruef(dlg.nummer == 5, "Pfeil links")
dlg.keyPressEvent(Taste(QtCore.Qt.Key_PageDown))
pruef(dlg.nummer == 20, "Bild ab: naechster Keyframe")
pruef("✓ „Milchstraße“: 3 Keyframes" in dlg.lbl_masken.text() and "„Horizont“: nur" in dlg.lbl_masken.text(),
      f"Masken im Fenster: {dlg.lbl_masken.text()}")
dlg.reject()
import purelapse_texte as tx2
pruef("TT_MASKENBAHN" in tx2.TRANSLATIONS and "TT_MASKENBAHN" in tx2.TRANSLATIONS_TT_EN
      and "Maskenbahn ansehen…" in tx2.TRANSLATIONS, "Knopf und Hover-Text deutsch und englisch")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
