# -*- coding: utf-8 -*-
"""
Haertefaelle aus der Durchsicht des ganzen Programms (Dezember 2026).

Jeder Abschnitt stellt einen Fehler nach, der vorher wirklich auftrat:
Ordnernamen mit eckigen Klammern, ein unlesbares erstes Bild, die Nacht
in Unterordnern, die Warteschlange mit Startbild und Endbild, ein
Vergleichsvideo, dessen Ziel eine der Quellen ist, und andere.
"""
import os, sys, glob, shutil, json, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)
def O(n): return os.path.join(ARBEIT, n)
def meld(e): return (e.fehler or e.fertig or [""])[0]
class Still:
    def emit(self, *a): pass

print("=== Bilder suchen ===")
o = O("haerte [2026]"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
for n in ("DSC_1.JPG", "DSC_2.Jpg", "DSC_3.jpg", "._DSC_1.JPG", "DSC_9.txt"):
    cv2.imwrite(os.path.join(o, "x.jpg"), np.zeros((9, 9, 3), np.uint8))
    os.rename(os.path.join(o, "x.jpg"), os.path.join(o, n))
namen = [os.path.basename(x) for x in pm.find_jpg_files(o)]
pruef(namen == ["DSC_1.JPG", "DSC_2.Jpg", "DSC_3.jpg"],
      f"eckige Klammern im Ordnernamen, gemischte Endung, Mac-Schattendatei: {namen}")
pruef([os.path.basename(x) for x in pm.find_jpg_files(o, True)] == namen,
      "flach und mit Unterordnern findet nicht dasselbe")
pruef(pm.find_jpg_files(O("gibt es nicht")) == [], "ein fehlender Ordner")

print("=== Unlesbare Bilder verschieben nichts ===")
rng = np.random.default_rng(3)
gross = cv2.normalize(cv2.GaussianBlur((rng.random((400, 900)) * 255).astype(np.uint8), (0, 0), 2),
                      None, 0, 255, cv2.NORM_MINMAX)
bilder = [gross[50:350, 100 + 5 * i:600 + 5 * i].copy() for i in range(13)]
reihe = [None] + bilder[1:]
v, verloren, _m, _b = pm.hyperlapse_spur(list(range(13)), (0.4, 0.4, 0.2, 0.2), lesen=lambda i: reihe[i])
pruef(len(v) == 13, f"Hyperlapse, erstes Bild unlesbar: {len(v)} Eintraege fuer 13 Bilder")
pruef(0 in verloren, "das unlesbare erste Bild wird nicht gemeldet")
reihe = list(bilder); reihe[4] = None
t = pm.calculate_stabilization(list(range(13)), Still(), Still(), lambda: None, lesen=lambda i: reihe[i])
pruef(len(t) == 13, f"Stabilisierung, ein Bild unlesbar: {len(t)} Eintraege")
reihe = [None, None] + bilder[2:]
t = pm.calculate_stabilization(list(range(13)), Still(), Still(), lambda: None, lesen=lambda i: reihe[i])
pruef(len(t) == 13, f"Stabilisierung, die ersten beiden unlesbar: {len(t)} Eintraege")
gut = pm.calculate_stabilization(list(range(13)), Still(), Still(), lambda: None, lesen=lambda i: bilder[i])
pruef(len(gut) == 13, "Stabilisierung ohne Ausfall")

print("=== Hotpixel bei gemischten Bildgroessen ===")
o = O("haerte_hot"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o); fs = []
for i in range(6):
    b = np.zeros((100, 150, 3) if i != 3 else (150, 100, 3), np.uint8)
    b[10, 20] = 255
    fs.append(os.path.join(o, f"{i}.png")); cv2.imwrite(fs[-1], b)
try:
    idx = pm.build_hotpixel_map(fs, Still(), lambda: None)
    pruef(idx is not None and (10 in idx[0]), "der heisse Punkt wird trotz des Hochformats gefunden")
    pm.apply_hotpixel_fix(np.zeros((5, 5, 3), np.uint8), idx)
    pruef(True, "")
except Exception as ex:
    pruef(False, f"gemischte Bildgroessen: {type(ex).__name__}: {ex}")

print("=== Messbereich: der Rahmen gehoert nicht ins Bild ===")
grau = np.full((pm.KACHEL_HOEHE, pm.KACHEL_BREITE, 3), 90, np.uint8)
vorher = grau.copy()
kachel, rgb, klein, _w = pm.kachel_bauen(grau, (0.2, 0.2, 0.5, 0.5))
pruef((grau == vorher).all(), "das uebergebene Bild wird bemalt")
pruef((klein == 90).all() and (rgb == 90).all(), "der Rahmen steht im Bild, das gemessen und gemerkt wird")
pruef((kachel[:pm.KACHEL_HOEHE] != 90).any(), "in der Anzeige fehlt der Rahmen")
_k, daten = pm.kachel_aus_klein(grau, (0.2, 0.2, 0.5, 0.5), False)
pruef(daten['clip'] == 0.0, f"mit Messbereich gilt ein graues Bild als ausgefressen: {daten['clip']}")

print("=== Aufnahmedaten ===")
class _B:
    def __init__(s, n, d): s.num, s.den = n, d
class _T:
    def __init__(s, w, t=None): s.values, s._t = w, t
    def __str__(s): return s._t if s._t is not None else str(s.values)
echt = exifread.process_file
exifread.process_file = lambda f, **k: {
    'EXIF ExposureTime': _T([_B(1, 100)]), 'EXIF FNumber': _T([_B(0, 0)]),
    'EXIF ISOSpeedRatings': _T([400]),
    'Image DateTime': _T(["x"], "2026:12:01 10:00:00"),
    'EXIF DateTimeOriginal': _T(["x"], "2022:04:28 12:30:00")}
d = pm.get_exif_data(fs[0])
exifread.process_file = echt
pruef(d['time'] == "2022:04:28 12:30:00", f"Aufnahmezeit statt Aenderungszeit: {d['time']}")
pruef(d['shutter'] == 0.01 and d['iso'] == 400 and d['aperture'] == 0.0,
      f"eine Blende 0/0 reisst die anderen Felder mit: {d}")

print("=== Messen: eine Zeitueberschreitung in der Messung ===")
def lahm(i):
    if i == 1:
        raise TimeoutError("Netzlaufwerk")
    return i
import threading
erg = {}
def los():
    try: erg['wert'] = pm.parallel_messen(lahm, [(0,), (1,), (2,)], 2)
    except BaseException as ex: erg['fehler'] = ex
fa = threading.Thread(target=los, daemon=True); fa.start(); fa.join(10)
pruef(not fa.is_alive(), "parallel_messen haengt in einer Endlosschleife")
pruef(isinstance(erg.get('fehler'), TimeoutError), f"der Fehler kommt nicht an: {erg}")

print("=== Vergleichsvideo: Ziel ist eine der Quellen ===")
o = O("haerte_vgl"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
a, b = os.path.join(o, "a.mp4"), os.path.join(o, "b.mp4")
for f, farbe in ((a, "red"), (b, "blue")):
    subprocess.run([pm.FFMPEG_BIN, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color={farbe}:s=320x180:r=25:d=2", f])
inhalt = open(a, "rb").read()
for stil in ('wandern', 'side'):
    e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': a, 'video_b': b,
              'compare_style': stil, 'compare_out': a, 'diag': False})
    pruef(not e.ok() and open(a, "rb").read() == inhalt,
          f"{stil}: das Eingangsvideo wird ueberschrieben ({meld(e)[:60]})")
pruef(pm.gleiche_datei(a, os.path.join(o, ".", "a.mp4")) and not pm.gleiche_datei(a, b), "gleiche_datei")
e = lauf({'mode': 'compare', 'target_dir': o, 'video_a': a, 'video_b': b,
          'compare_style': 'side', 'compare_out': os.path.join(o, "c.mp4"), 'diag': False})
pruef(e.ok() and os.path.getsize(os.path.join(o, "c.mp4")) > 0, f"ein gewoehnlicher Vergleich: {meld(e)[:80]}")

print("=== Pass 1 ein zweites Mal: die Nachkalibrierung ist nicht die Aenderung des Nutzers ===")
pe.set_engine('rt')
o = O("haerte_kalib"); d, _ = szene(o, n=52)
lauf(parameter(o, d, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI))
basis = pm.load_base_ev(o); k = 20; name = os.path.basename(d[k])
p = pe.read_arp_dict(pe.sidecar(d[k])); p.setdefault('General', {})['Rank'] = '5'
pe.set_exposure(p, basis[name] + 0.30 + 0.12); pe.write_arp_dict(pe.sidecar(d[k]), p)
pm.save_calib(o, {name: 0.12})
lauf(parameter(o, d, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI))
delta = float(pe.read_arp_dict(pe.sidecar(d[k]))['Exposure']['Compensation']) - pm.load_base_ev(o)[name]
pruef(abs(delta - 0.30) < 0.01, f"aus +0.30 des Nutzers wurden {delta:+.3f}")

print("=== Eine kaputte RAW-Datei wird genannt ===")
o = O("haerte_kaputt"); d, _ = szene(o, n=52); open(d[17], "wb").write(b"kaputt")
e = lauf(parameter(o, d, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI))
pruef(e.ok() and any("IMG_0017" in z and "nicht lesen" in z for z in e.log), "Pass 1 nennt die unlesbare Datei nicht")

print("=== Vorschau: Blende mit entfernter Nacht, Unterordner ===")
o = O("haerte_vor"); d, _ = szene(o, n=60, art="jpg")
nacht = [pm.datei_stamm(f) for f in d[10:40]]
e = lauf(parameter(o, d, mode='preview', preview_count=5, fade_sec=1.0, nacht_auslassen=nacht,
                   luma_curve=[100.0] * 60, entflackern=False))
hell = {int(t.split("|")[0]): float(cv2.imread(t.split("|")[1]).mean()) for t in e.fertig[0][9:].split(";;")}
roh = {i: float(pm.load_preview_image(d[i]).mean()) for i in hell}
pruef(all(hell[i] <= roh[i] * 1.5 + 5 for i in hell), f"die Blende hellt auf statt abzublenden: {hell} / {roh}")
o = O("haerte_unter"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
g1, _ = szene(os.path.join(o, "100"), n=26, seed=1); g2, _ = szene(os.path.join(o, "101"), n=26, seed=2)
alle = pm.find_raw_files(o, True)
lauf(parameter(o, alle, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI, unterordner=True))
e = lauf(parameter(o, alle, raw_mode='pass2', mode='preview', preview_count=5, art_cli_path=RT_CLI, unterordner=True))
pruef(e.ok(), f"Vorschau mit Unterordnern: {meld(e)[:80]}")

print("=== Nacht entfernen mit Unterordnern ===")
nacht = ["100/" + pm.nur_name(f) for f in g1[13:]] + ["101/" + pm.nur_name(f) for f in g2[:13]]
e = lauf(parameter(o, alle, raw_mode='pass2', art_cli_path=RT_CLI, unterordner=True,
                   nacht_auslassen=nacht, calib_rounds=0))
v = videos(o)
pruef(e.ok() and v and video_flackern(v[-1])[1] == 26,
      f"der Saum der Nacht bleibt im Video: {video_flackern(v[-1])[1] if v else 0} Bilder statt 26")
# Verglichen wird mit dem, was nach dem Setzen dasteht: Unter Windows wird
# aus "/eigener/ordner" ein Pfad mit Laufwerk.
pm.stamm_wurzel_setzen("/eigener/ordner"); wurzel_gesetzt = pm.STAMM_WURZEL
lauf({'mode': 'compare', 'target_dir': O("haerte_vgl"), 'video_a': a, 'video_b': b,
      'compare_style': 'side', 'compare_out': os.path.join(O("haerte_vgl"), "d.mp4"), 'diag': False})
pruef(pm.STAMM_WURZEL == wurzel_gesetzt, f"ein Lauf laesst eine fremde Wurzel zurueck: {pm.STAMM_WURZEL}")
pm.stamm_wurzel_setzen(None)

print("=== Ein JPG-Lauf macht entwickelte RAWs ungueltig ===")
o = O("haerte_misch"); d, _ = szene(o, n=52)
lauf(parameter(o, d, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI))
lauf(parameter(o, d, raw_mode='pass2', art_cli_path=RT_CLI, calib_rounds=0))
jp = []
for x in d:
    jp.append(x[:-4] + ".jpg"); cv2.imwrite(jp[-1], np.full((200, 300, 3), (0, 0, 200), np.uint8))
lauf(parameter(o, jp))
lauf(parameter(o, d, raw_mode='pass2', art_cli_path=RT_CLI, calib_rounds=0))
bild = cv2.imread(os.path.join(pm.zwischen_ordner(o), "IMG_0005.jpg"))
pruef(not (bild[..., 2].mean() > 150 and bild[..., 0].mean() < 60), "Pass 2 nimmt die JPG-Fassung als entwickeltes Bild")

print("=== Lightroom: Nachkommastellen beim Ueberblenden ===")
pe.set_engine('lr')
m, _h = pe.lr_sektion_mischen('crs', {'CropTop': '0'}, {'CropTop': '0.2'}, 0.5)
pruef(m['CropTop'] == '0.1', f"0 -> 0.2 zur Haelfte: {m['CropTop']}")
m, _h = pe.lr_sektion_mischen('crs', {'Contrast2012': '+10'}, {'Contrast2012': '+20'}, 0.5)
pruef(m['Contrast2012'] == '+15', f"ganze Zahlen bleiben ganz: {m['Contrast2012']}")
pe.set_engine('rt')

print("=== Im Fenster ===")
o = O("haerte_fenster"); d, _ = szene(o, n=80, art="jpg")
for i, f in enumerate(d):               # nach Namen eine andere Reihenfolge als nach Zeit
    n = f"{'A' if i >= 50 else 'B'}_{i:04d}.jpg"
    exifread.DATEN[n] = exifread.DATEN[os.path.basename(f)]
    os.rename(f, os.path.join(o, n))
pm.ordner_optionen_setzen(o)
f = pm.MainWindow(); f._set_folder(o)
pruef(not os.path.isdir(pl(o)), "schon das Oeffnen legt einen Purelapse-Ordner an")
f.list_widget.setCurrentRow(10); f._setze_bereich('start')
f.list_widget.setCurrentRow(69); f._setze_bereich('ende')
f._go_step('render'); p = f._collect_params()
gefangen = []; echt_start = f._launch
f._launch = lambda params, banner: gefangen.append(params)
f._queue_add(); f._queue_start()
q = gefangen[-1]
pruef(len(p['files']) == 60 and q['files'] == p['files'],
      f"Warteschlange: {len(q['files'])} Bilder, {os.path.basename(q['files'][0])} ... statt "
      f"{len(p['files'])}, {os.path.basename(p['files'][0])} ...")
liste = f.queue[-1].get('liste')
pruef(liste and os.path.exists(os.path.join(pm.auftrag_listen_ordner(), liste + ".json")), "die Bilderliste des Auftrags fehlt")
f.batch_running = False
f.list_queue.setCurrentRow(len(f.queue) - 1); f._queue_remove()
pruef(not os.path.exists(os.path.join(pm.auftrag_listen_ordner(), str(liste) + ".json")), "die Liste bleibt nach dem Entfernen liegen")
f._start_preview(); q = gefangen[-1]
pruef(len(q['luma_curve']) == len(q['files']) == 60, f"Vorschau: {len(q['luma_curve'])} Werte fuer {len(q['files'])} Bilder")
f._start_plain()
pruef('unterordner' in gefangen[-1], "die Rohfassung kennt die Unterordner nicht")
f._launch = echt_start
# Zuruecksetzen nimmt auch den Ankerpunkt sichtbar zurueck
f.hyper_anker = (0.4, 0.4, 0.2, 0.2); f._hyper_status_setzen()
from PyQt5 import QtWidgets
class _Reset:
    def __init__(s, *a): s.deleted = 0
    def exec_(s): return QtWidgets.QDialog.Accepted
alt_dlg = pm.ResetDialog; pm.ResetDialog = _Reset
f._open_reset_dialog(); pm.ResetDialog = alt_dlg
pruef(f.chk_stab.isEnabled() and f.hyper_anker is None and "gesetzt" not in f.lbl_hyper_status.text(),
      f"nach dem Zuruecksetzen: {f.lbl_hyper_status.text()!r}, Stabilisierung frei: {f.chk_stab.isEnabled()}")
# Waehrend eines Laufs: kein Ordnerwechsel
f._busy = True
for w in f._lauf_gesperrt(): w.setEnabled(False)
vorher = f.target_dir; f._set_folder(O("haerte_misch")); f._browse(); f._open_reset_dialog()
pruef(f.target_dir == vorher, "waehrend eines Laufs laesst sich der Ordner wechseln")
f._enable_buttons()
pruef(f.btn_browse.isEnabled() and f.btn_reset.isEnabled() and f.chk_unter.isEnabled(), "nach dem Lauf bleibt etwas gesperrt")
quelle = open(os.path.join(PROJEKT, "purelapse_main.py"), encoding="utf-8").read()
start = quelle.split("    def _launch(")[1].split("\n    def ")[0]
pruef("_lauf_gesperrt()" in start and "_protokoll_ordner" in start, "der Start sperrt Ordnerwahl und Zuruecksetzen nicht")
# Restflackern steht beim richtigen Bild
o = O("haerte_rest"); d, _ = szene(o, n=60)
os.makedirs(pl(o), exist_ok=True)
json.dump({os.path.basename(x): 0.01 * (i + 1) for i, x in list(enumerate(d))[20:]},
          open(os.path.join(pl(o), pm.RESULT_DB), "w"))
g = pm.MainWindow(); g._set_folder(o)
r = g.curves['residual']
pruef(len(r) == 60 and r[0] != r[0] and abs(r[20] - 0.21) < 1e-9, f"Restflackern: {len(r)} Werte, Bild 21: {r[20] if len(r) > 20 else None}")
# Lichter: gezaehlt wird wie in der Bildleiste, ab eins
g._zeige_lichter(1, 4, [(2, 0.5)], quelle='raw')
pruef("Bild 3:" in g.lbl_clip.toolTip(), f"das dritte Bild heisst: {g.lbl_clip.toolTip()[-60:]!r}")
pruef("rect.x() / w" not in quelle.split("class ROIDialog")[1].split("\nclass ")[0], "Messbereich ueber den Rand hinaus wird nicht beschnitten")

print(f"{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
