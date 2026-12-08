# -*- coding: utf-8 -*-
"""darktable 5.x: neuere Modulversionen (exposure 7, temperature 4,
denoiseprofile 12, hazeremoval 3) lesen, schreiben und ueberblenden."""
import os, sys, shutil, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)
PROBEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "daten")
NORMAL = open(os.path.join(PROBEN, "normal.xmp"), encoding="utf-8").read()
pe.set_engine('dt')
o = os.path.join(ARBEIT, "dt5"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)

print("=== Belichtung Version 7 ===")
alt = "000000000000000031082c3f00004842000080c000000000"
v7 = struct.pack('<iffffii', 0, 0.01, 0.6, 50.0, -4.0, 1, 1).hex()
xmp7 = NORMAL.replace(f'darktable:modversion="6" darktable:params="{alt}"',
                      f'darktable:modversion="7" darktable:params="{v7}"')
pruef(xmp7 != NORMAL, "Probe nicht umgebaut")
pruef(pe._dt_decode_exposure(v7, 7)['compensate_hilite_pres'] == 1, "v7 lesen")
pruef(pe._dt_decode_exposure(v7, 6) is None, "v7 darf nicht als v6 gelten")
pruef(pe._dt_decode_exposure(alt, 7) is None, "v6 darf nicht als v7 gelten")
f = os.path.join(o, "A.NEF"); open(f, "wb").write(b"x"); open(f + ".xmp", "w").write(xmp7)
pruef(abs(float(pe.read_arp_dict_dt(f + ".xmp")['Exposure']['Compensation']) - 0.6) < 1e-3,
      "Belichtung aus darktable-5-XMP nicht gelesen")
pe.write_arp_file(f, 0.42, None)
inhalt = open(f + ".xmp", encoding="utf-8").read()
import re
m = re.search(r'darktable:operation="exposure"[^>]*darktable:modversion="(\d+)" darktable:params="([0-9a-f]+)"', inhalt)
pruef(m and m.group(1) == "7", f"Version muss 7 bleiben: {m and m.group(1)}")
w = struct.unpack('<iffffii', bytes.fromhex(m.group(2))) if m else None
pruef(w and abs(w[2] - 0.42) < 1e-5, f"Belichtung: {w}")
pruef(w and abs(w[1] - 0.01) < 1e-6 and w[5] == 1 and w[6] == 1,
      f"Schwarzwert/Ausgleich/Lichterschutz verloren: {w}")
# v6 bleibt v6
f6 = os.path.join(o, "B.NEF"); open(f6, "wb").write(b"x"); open(f6 + ".xmp", "w").write(NORMAL)
pe.write_arp_file(f6, 0.3, None)
pruef('darktable:modversion="6"' in open(f6 + ".xmp").read(), "v6 umgeschrieben")

print("=== Layouts ===")
for op, v, n in (('exposure', 7, 7), ('temperature', 4, 5), ('denoiseprofile', 12, 18),
                 ('hazeremoval', 3, 4), ('temperature', 3, 4), ('exposure', 6, 6)):
    felder = pe.dt_felder_fuer(op, v)
    pruef(felder is not None and len(felder) == n, f"{op} v{v}: {felder and len(felder)}")
pruef(pe.dt_felder_fuer('temperature', 9) is None, "unbekannte Version")

def sektion(op, v, roh):
    s = pe._dt_felder_lesen(op, str(v), roh)
    s.update({'~modversion': str(v), '~enabled': '1', '~params': roh.hex(),
              '~blendop_version': '13', '~blendop_params': 'x'})
    return s

print("=== Weissabgleich ueberblenden ===")
sek = pe.DT_SEK + "temperature#0"
a = sektion('temperature', 4, struct.pack('<ffffi', 2.0, 1.0, 1.5, 1.0, 2))
b = sektion('temperature', 4, struct.pack('<ffffi', 2.4, 1.0, 1.1, 1.0, 2))
m, harte = pe.dt_sektion_mischen(sek, a, b, 0.5)
pruef(not harte and abs(float(m['red']) - 2.2) < 1e-6 and m['preset'] == '2', f"v4 weich: {harte} {m.get('red')}")
pruef(m['~params'] == struct.pack('<ffffi', 2.2, 1.0, 1.3, 1.0, 2).hex(), "v4 gepackt")
# gemischt: Keyframe aus darktable 4 und darktable 5
c = sektion('temperature', 3, struct.pack('<ffff', 2.4, 1.0, 1.1, 1.0))
m, harte = pe.dt_sektion_mischen(sek, a, c, 0.25)
pruef(not harte and m['~modversion'] == '4' and abs(float(m['red']) - 2.1) < 1e-6,
      f"v3+v4 weich: {harte} {m.get('~modversion')} {m.get('red')}")
pruef(m['preset'] == '2', f"Anzeige vom neueren Keyframe: {m['preset']}")
m, harte = pe.dt_sektion_mischen(sek, c, a, 0.25)
pruef(not harte and m['~modversion'] == '4' and m['preset'] == '2', f"v3 naeher: {harte} {m.get('preset')}")

print("=== Belichtung ueberblenden 6 + 7 ===")
sek = pe.DT_SEK + "exposure#0"
e6 = sektion('exposure', 6, struct.pack('<iffffi', 0, 0.0, 0.2, 50.0, -4.0, 0))
e7 = sektion('exposure', 7, struct.pack('<iffffii', 0, 0.0, 0.6, 50.0, -4.0, 0, 1))
m, harte = pe.dt_sektion_mischen(sek, e6, e7, 0.5)
pruef(m['~modversion'] == '7' and len(bytes.fromhex(m['~params'])) == 28, f"{harte} {m.get('~modversion')}")

print("=== Hochstufen ===")
h = pe.dt_hochstufen('hazeremoval', sektion('hazeremoval', 1, struct.pack('<ff', 0.2, 0.2)), '3')
pruef(h and struct.unpack('<ffii', bytes.fromhex(h['~params'])) == (struct.unpack('<f', struct.pack('<f', 0.2))[0],) * 2 + (1, 0), f"{h}")
pruef(pe.dt_hochstufen('hazeremoval', h, '1') is None, "kein Herabstufen")
d = pe.dt_hochstufen('denoiseprofile', {'~modversion': '11'}, '12')
pruef(d is None, "unvollstaendige Sektion")

print("=== darktable nach 5.6: neuere Modulversionen ===")
# Jede Version, die darktable schreibt und Purelapse nicht kennt, faellt
# lautlos auf "harter Wechsel" zurueck. Groesse und Reihenfolge stammen
# aus src/iop/*.c des Entwicklungsstands.
for op, version, werte in (('temperature', 5, 6), ('channelmixerrgb', 4, 49),
                           ('sigmoid', 4, 15), ('highlights', 5, 10)):
    felder = pe.dt_felder_fuer(op, version)
    pruef(felder is not None, f"{op} v{version}: kein Layout")
    if felder:
        pruef(sum(n for _, _, n in felder) == werte,
              f"{op} v{version}: {sum(n for _, _, n in felder)} statt {werte} Werte")

# Weissabgleich in Version 5 muss weich ueberblenden - sonst springt die
# Farbe zwischen den Keyframes, sobald jemand sein darktable aktualisiert.
sek = pe.DT_SEK + "temperature#0"
a5 = sektion('temperature', 5, struct.pack('<ffffii', 2.0, 1.0, 1.5, 1.0, 2, 0))
b5 = sektion('temperature', 5, struct.pack('<ffffii', 2.4, 1.0, 1.1, 1.0, 2, 0))
m5, harte5 = pe.dt_sektion_mischen(sek, a5, b5, 0.5)
pruef(not harte5, f"temperature v5 springt: {harte5}")
pruef(m5 and abs(float(m5['red']) - 2.2) < 1e-5 and abs(float(m5['blue']) - 1.3) < 1e-5,
      f"temperature v5 falsch gemischt: {m5.get('red')}/{m5.get('blue')}")
pruef(m5 and len(bytes.fromhex(m5['~params'])) == 24, "temperature v5 falsch gepackt")

# late_correction ist ein Schalter: unterschiedlich gesetzt -> harter Wechsel
c5 = sektion('temperature', 5, struct.pack('<ffffii', 2.4, 1.0, 1.1, 1.0, 2, 1))
_, harte_lc = pe.dt_sektion_mischen(sek, a5, c5, 0.5)
pruef('late_correction' in harte_lc, f"late_correction nicht gemeldet: {harte_lc}")

# Reine Anhaenge duerfen hochgestuft werden, umnummerierte Felder nicht.
def leer(op, v):
    """Ein Modul dieser Version mit lauter Nullen - die Felder kommen aus
    dem Layout selbst, damit die Pruefung nicht an einer von Hand
    getippten struct-Zeile scheitert."""
    felder = pe.dt_felder_fuer(op, v)
    form = '<' + ''.join(art[0] * n for _, art, n in felder)
    return struct.pack(form, *([0] * sum(n for _, _, n in felder)))

s3 = sektion('sigmoid', 3, leer('sigmoid', 3))
h = pe.dt_hochstufen('sigmoid', s3, '4')
pruef(h is not None and h['~modversion'] == '4' and h.get('white_target_from_output') == '0',
      f"sigmoid 3->4: {h.get('white_target_from_output') if h else None}")
t4 = sektion('temperature', 4, struct.pack('<ffffi', 2.0, 1.0, 1.5, 1.0, 2))
pruef(pe.dt_hochstufen('temperature', t4, '5') is None,
      "temperature 4->5 darf nicht hochgestuft werden (preset wird umnummeriert)")
h4 = sektion('highlights', 4, leer('highlights', 4))
pruef(pe.dt_hochstufen('highlights', h4, '5') is None,
      "highlights 4->5 darf nicht hochgestuft werden (blendL/blendC fallen weg)")

print("=== Module, die bisher nur hart wechseln konnten ===")
# Ohne Layout gilt ein Modul als Schalter und kommt vom naeheren Keyframe.
# Fuer diese drei lohnt das Ueberblenden: Farb-Equalizer und AgX sind
# Werkzeuge, an denen man zwischen zwei Keyframes dreht, die Vignette auch.
for op, version, werte in (('colorequal', 4, 32), ('agx', 7, 36),
                           ('agx', 8, 38), ('vignette', 4, 11)):
    felder = pe.dt_felder_fuer(op, version)
    pruef(felder is not None, f"{op} v{version}: kein Layout")
    if felder:
        pruef(sum(n for _, _, n in felder) == werte,
              f"{op} v{version}: {sum(n for _, _, n in felder)} statt {werte} Werte")
# center ist dt_iop_vector_2d_t, also ZWEI float - der haeufigste Fehler
# beim Abschreiben einer solchen Struktur
vign = {n: (art, anz) for n, art, anz in pe.dt_felder_fuer('vignette', 4)}
pruef(vign.get('center') == ('f', 2), f"vignette: center ist {vign.get('center')}")
# und sie muessen wirklich weich ueberblenden
sek = pe.DT_SEK + "colorequal#0"
roh_a = leer('colorequal', 4); roh_b = leer('colorequal', 4)
a = sektion('colorequal', 4, roh_a)
b = sektion('colorequal', 4, roh_b)
b['sat_red'] = '2.0'
b['~params'] = pe._dt_felder_packen('colorequal', b)
m, harte = pe.dt_sektion_mischen(sek, a, b, 0.5)
pruef(not harte and m and abs(float(m['sat_red']) - 1.0) < 1e-5,
      f"colorequal mischt nicht: {harte} {m.get('sat_red') if m else None}")
# agx 7 -> 8 ist ein reiner Anhang mit festen Werten
a7 = sektion('agx', 7, leer('agx', 7))
h8 = pe.dt_hochstufen('agx', a7, '8')
pruef(h8 is not None and h8.get('target_white_from_output') == '0'
      and abs(float(h8.get('hdr_purity', 0)) - 0.5) < 1e-6,
      f"agx 7->8: {h8.get('hdr_purity') if h8 else None}")
pruef(pe.dt_modulname(pe.DT_SEK + 'colorequal#0', {}) == "Farb-Equalizer"
      and pe.dt_modulname(pe.DT_SEK + 'agx#0', {}) == "AgX",
      "die neuen Module haben keinen lesbaren Namen")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
