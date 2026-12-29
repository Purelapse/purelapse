# -*- coding: utf-8 -*-
"""
Haertefaelle, zweite Runde (Dezember 2026): lange Serien, Abbruch,
Kamera kopfueber, Fenster schliessen, Zuruecksetzen mit Unterordnern.

Wo etwas nur schneller oder sparsamer geworden ist, wird gegen den alten
Rechenweg geprueft, der hier noch einmal dasteht: Das Ergebnis muss auf
das letzte Bit dasselbe sein.
"""
import os, sys, glob, shutil, json, subprocess, threading, concurrent.futures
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
rng = np.random.default_rng(11)


print("=== Der Reihe nach, aber nicht davonlaufen ===")
unterwegs, hoechst, vorher_gesehen, sperre = [0], [0], [], threading.Lock()
def arbeit(x):
    with sperre:
        unterwegs[0] += 1; hoechst[0] = max(hoechst[0], unterwegs[0])
    time.sleep(0.002)
    return x * x
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    abgeholt, voraus = [], 0
    for wert in pm.der_reihe_nach(pool, arbeit, list(range(200)), 8, vorher_gesehen.append):
        abgeholt.append(wert)
        voraus = max(voraus, len(vorher_gesehen) - len(abgeholt))
        with sperre:
            unterwegs[0] -= 1
pruef(abgeholt == [x * x for x in range(200)], "Reihenfolge der Ergebnisse")
pruef(vorher_gesehen == list(range(200)), "'vorher' kommt nicht fuer jede Aufgabe genau einmal")
pruef(voraus <= 8, f"mehr als 8 Aufgaben voraus eingereiht: {voraus}")
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    pruef(list(pm.der_reihe_nach(pool, arbeit, [], 4)) == [], "leere Liste")
    def kaputt(x):
        if x == 3: raise ValueError("drei")
        return x
    try:
        list(pm.der_reihe_nach(pool, kaputt, list(range(6)), 2)); gemeldet = False
    except ValueError:
        gemeldet = True
    pruef(gemeldet, "ein Fehler in einer Aufgabe geht verloren")

print("=== Bildleiste: beim zweiten Oeffnen wird nichts von der Platte gelesen ===")
o = O("h2_leiste"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
for i in range(700):
    cv2.imwrite(os.path.join(o, f"L_{i:04d}.jpg"), np.full((90, 130, 3), 40 + i % 150, np.uint8))
gelesen, echt = [0], pm.bild_fuer_kachel
def gezaehlt(f):
    gelesen[0] += 1
    return echt(f)
pm.bild_fuer_kachel = gezaehlt
def leiste():
    gelesen[0] = 0
    w = pm.GalleryWorker(o, None, 'de')
    kacheln = []
    # Die Bildleiste holt langsamer ab, als die Helfer rechnen
    w.image_ready.connect(lambda i, name, bild, daten: (time.sleep(0.0005), kacheln.append((i, name, round(daten['luma'], 4)))))
    w.run()
    return kacheln
erst = leiste(); n_erst = gelesen[0]
zweit = leiste(); n_zweit = gelesen[0]
pm.bild_fuer_kachel = echt
pruef(len(erst) == 700 and n_erst == 700, f"erstes Oeffnen: {len(erst)} Kacheln, {n_erst} gelesen")
pruef(n_zweit == 0, f"zweites Oeffnen: {n_zweit} von 700 Bildern noch einmal von der Platte gelesen")
pruef(zweit == erst, "die Kacheln aus dem Zwischenspeicher sind andere als beim ersten Mal")

print("=== Verhaeltnismessung: gleitendes Fenster, gleiches Ergebnis ===")
def verhaeltnis_alt(bloecke, form, kern, fenster=12):
    """Der Rechenweg bis 2.52: alle Bilder auf einmal im Speicher."""
    idx = [i for i, b in enumerate(bloecke) if b is not None and b[0].shape == form]
    out = [None] * len(bloecke)
    if len(idx) < 2:
        return out
    s = np.stack([bloecke[i][0].ravel() for i in idx]).astype(np.float64)
    v = np.stack([(cv2.dilate(bloecke[i][1].astype(np.uint8), kern) > 0).ravel() for i in idx])
    s_frei = np.where(v, np.nan, s)
    n = len(idx)
    for j, i in enumerate(idx):
        von, bis = max(0, j - fenster), min(n, j + fenster + 1)
        bezug = pm._nan_median_spalten(s_frei[von:bis])
        frei = np.isfinite(bezug) & ~v[j]
        if not frei.any():
            continue
        frei &= bezug > np.nanmax(bezug) * 0.01
        if frei.sum() < max(4, int(0.05 * frei.size)):
            continue
        q = s[j][frei] / bezug[frei]
        skala = float(np.nanmean(bezug[np.isfinite(bezug)])) / bloecke[i][2]
        out[i] = float(np.median(q)) * skala
    return out
def bloecke_bauen(n, anteil, form=(30, 44)):
    grund = rng.random(form).astype(np.float32) * 5000 + 50
    aus = []
    for i in range(n):
        if i % 17 == 5:
            aus.append(None); continue
        k = 1.0 + 0.3 * np.sin(i / 3.0) + rng.normal(0, 0.05)
        su = (grund * k * (1 + rng.normal(0, 0.01, form))).astype(np.float32)
        voll = rng.random(form) < anteil * (0.5 + 0.5 * np.sin(i / 5.0) ** 2)
        if i % 23 == 7:
            su, voll = su[:15], voll[:15]
        aus.append((su, voll, 576))
    return aus
kern = np.ones((3, 3), np.uint8)
for n, anteil in ((1, .5), (2, .5), (30, .5), (150, .3), (150, .95), (260, .6)):
    b = bloecke_bauen(n, anteil)
    form = next((x[0].shape for x in b if x is not None), (30, 44))
    pruef(pm._verhaeltnis_messung(b, form, kern) == verhaeltnis_alt(b, form, kern),
          f"{n} Bilder, {anteil:.0%} ausgebrannt: anderes Ergebnis als der alte Rechenweg")

print("=== Defekte Bildpunkte: nur die Nachbarschaft rechnen ===")
for dtype, form in ((np.uint8, (61, 83, 3)), (np.uint16, (40, 50, 3)), (np.uint8, (30, 30)),
                    (np.uint8, (1, 9, 3)), (np.uint8, (7, 1, 3))):
    for anzahl in (0, 1, 7, 40):
        img = (rng.random(form) * (65535 if dtype == np.uint16 else 255)).astype(dtype)
        h, w = form[:2]
        ys, xs = rng.integers(0, h, anzahl), rng.integers(0, w, anzahl)
        if anzahl >= 7:
            ys[:4], xs[:4] = [0, h - 1, 0, h - 1], [0, w - 1, w - 1, 0]      # die vier Ecken
        soll = img.copy(); med = cv2.medianBlur(soll, 3); soll[(ys, xs)] = med[(ys, xs)]
        pruef(np.array_equal(pm.apply_hotpixel_fix(img.copy(), (ys, xs)), soll),
              f"Hotpixel {dtype.__name__} {form} mit {anzahl} Punkten: anders als medianBlur")

print("=== Nacht: Keyframes bleiben, auch bei langen Serien ===")
files = [f"/x/s/IMG_{i:05d}.jpg" for i in range(3000)]
weg = [pm.datei_stamm(f) for f in files[400:2300]]
behalten = {pm.datei_stamm(files[900]), pm.datei_stamm(files[1500]), "gibt_es_nicht"}
noetig = pm.dateien_fuer_messung(files, weg, 12, behalten)
soll = files[:412] + [files[900], files[1500]] + files[2288:]
pruef(noetig == soll, f"Nacht mit Saum und Keyframes: {len(noetig)} statt {len(soll)} Bilder")
pruef(pm.dateien_fuer_messung(files, weg, 12, list(behalten)) == soll, "'behalten' als Liste")

print("=== RAW zur Kennung: mit und ohne gemerktem Ordnerinhalt ===")
o = O("h2_raw"); shutil.rmtree(o, ignore_errors=True); os.makedirs(os.path.join(o, "100"))
for n in ("A_1.NEF", "A_2.nef", "A_3.CR2", "100/B_1.ARW"):
    open(os.path.join(o, n), "w").close()
merk = {}
erwartet = {"A_1": "A_1.NEF", "A_2": "A_2.nef", "A_3": "A_3.CR2", "A_4": "A_4.NEF",
            "100/B_1": os.path.join("100", "B_1.ARW"), "200/C_1": os.path.join("200", "C_1.NEF")}
for st, name in erwartet.items():
    soll = os.path.join(o, name)
    pruef(pm.find_original_raw(o, st) == soll == pm.find_original_raw(o, st, merk)
          == pm.find_original_raw(o, st, merk), f"RAW zu {st}")
pruef(set(merk) == {o, os.path.join(o, "100"), os.path.join(o, "200")}, "gemerkte Ordner")

print("=== Kamera kopfueber: die Maske der Lichter liegt wie das Bild ===")
sensor = np.arange(12).reshape(3, 4)
def wie_libraw(src, flip):
    """So legt LibRaw (dcraw: flip_index) das Bild aus den Sensordaten."""
    h, w = src.shape
    aus = np.empty((w, h) if flip & 4 else (h, w), src.dtype)
    for zeile in range(aus.shape[0]):
        for spalte in range(aus.shape[1]):
            r, c = (spalte, zeile) if flip & 4 else (zeile, spalte)
            if flip & 2: r = h - 1 - r
            if flip & 1: c = w - 1 - c
            aus[zeile, spalte] = src[r, c]
    return aus
for flip in range(8):
    pruef(np.array_equal(pm.sensor_lage(sensor, flip), wie_libraw(sensor, flip)), f"sensor_lage bei flip={flip}")
pruef(pm.sensor_lage(sensor, None) is sensor and pm.sensor_lage(sensor, "x") is sensor, "flip unbekannt")

class KopfueberRaw:
    """Eine RAW-Datei, deren Kamera kopfueber hing (flip = 3)."""
    white_level = 65535
    camera_whitebalance = [2.0, 1.0, 1.5, 0.0]
    def __init__(self, flip):
        g = np.random.default_rng(4)
        self.mosaik = (g.random((80, 120)) * 3000 + 2000).astype(np.uint16)
        self.mosaik[4:30, 6:50] = 65535                   # ausgebrannt, oben links auf dem Sensor
        class Groesse: pass
        self.sizes = Groesse(); self.sizes.flip = flip
        self.flip = flip
    raw_image_visible = property(lambda self: self.mosaik)
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def postprocess(self, **k):
        halb = self.mosaik.reshape(40, 2, 60, 2).max(axis=(1, 3))
        return np.ascontiguousarray(np.dstack([wie_libraw(halb, self.flip)] * 3))
echt_imread = pm.rawpy.imread
werte = {}
for flip in (0, 3, 5, 6):
    pm.rawpy.imread = lambda pfad, flip=flip: KopfueberRaw(flip)
    werte[flip] = pm.measure_nef("egal.NEF")
pm.rawpy.imread = echt_imread
pruef(all(w is not None for w in werte.values()), "measure_nef liefert nichts")
if all(w is not None for w in werte.values()):
    for flip in (3, 5, 6):
        pruef(abs(werte[flip]['luma'] - werte[0]['luma']) < 1e-3 * werte[0]['luma'],
              f"flip={flip}: gemessen {werte[flip]['luma']:.1f}, aufrecht {werte[0]['luma']:.1f} "
              "- die ausgebrannte Ecke wurde mitgemessen")
        pruef(abs(werte[flip]['clip'] - werte[0]['clip']) < 1e-9, f"flip={flip}: anderer Anteil ausgebrannt")

print("=== Abbruch: kein halbes Video bleibt liegen ===")
def nach_bildern(n):
    """Bricht den Lauf ab, sobald n Bilder in den Encoder geschrieben sind."""
    def einrichten(w):
        start_alt, zahl = w._start_encoder, [0]
        def start(cmd):
            proc = start_alt(cmd)
            schreiben = proc.stdin.write
            class Zaehler:
                def write(self, daten):
                    zahl[0] += 1
                    if zahl[0] > n:
                        w.cancel(); w._check_abort()
                    return schreiben(daten)
                def close(self): proc.stdin_echt.close()
                def flush(self): proc.stdin_echt.flush()
            proc.stdin_echt, proc.stdin = proc.stdin, Zaehler()
            w.encoder_probe = proc
            return proc
        w._start_encoder = start
    return einrichten
def encoder_tot(e):
    proc = getattr(e.worker, 'encoder_probe', None)
    return proc is not None and proc.poll() is not None
o = O("h2_abbruch"); dateien, _ = szene(o, n=30, art="jpg")
for name, mehr in (("Rohfassung", {'mode': 'plain'}), ("Schnellvorschau", {'mode': 'schnell'}),
                   ("JPG-Lauf", {})):
    for alt in videos(o):
        os.remove(alt)
    e = lauf(parameter(o, dateien, **mehr), nach_bildern(5))
    pruef(not e.ok() and "bgebrochen" in meld(e), f"{name}: der Abbruch kommt nicht an ({meld(e)[:60]})")
    pruef(videos(o) == [], f"{name}: nach dem Abbruch liegt ein halbes Video da: "
          f"{[os.path.basename(v) for v in videos(o)]}")
    pruef(encoder_tot(e), f"{name}: der Encoder laeuft nach dem Abbruch weiter")
    e = lauf(parameter(o, dateien, **mehr))
    pruef(e.ok() and len(videos(o)) >= 1 and all(os.path.getsize(v) > 0 for v in videos(o)),
          f"{name}: ohne Abbruch entsteht kein Video ({meld(e)[:80]})")
ov = O("h2_vgl"); shutil.rmtree(ov, ignore_errors=True); os.makedirs(ov)
a, b = os.path.join(ov, "a.mp4"), os.path.join(ov, "b.mp4")
for f, farbe in ((a, "red"), (b, "blue")):
    subprocess.run([pm.FFMPEG_BIN, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color={farbe}:s=640x360:r=25:d=20", f])
ziel = os.path.join(ov, "c.mp4")
def gleich_abbrechen(w):
    threading.Timer(0.4, w.cancel).start()
t0 = time.time()
e = lauf({'mode': 'compare', 'target_dir': ov, 'video_a': a, 'video_b': b,
          'compare_style': 'side', 'compare_out': ziel, 'diag': False}, gleich_abbrechen)
pruef(not e.ok() and "bgebrochen" in meld(e), f"Vergleich nebeneinander laesst sich nicht abbrechen ({meld(e)[:60]})")
pruef(not os.path.exists(ziel), "Vergleich nebeneinander: halbes Video nach dem Abbruch")
e = lauf({'mode': 'compare', 'target_dir': ov, 'video_a': a, 'video_b': b,
          'compare_style': 'side', 'compare_out': ziel, 'diag': False})
pruef(e.ok() and os.path.getsize(ziel) > 0, f"Vergleich ohne Abbruch: {meld(e)[:80]}")

print("=== JPG messen: mehrere zugleich, gleiche Zahlen ===")
o1, o4 = O("h2_kern1"), O("h2_kern4")
d1, _ = szene(o1, n=40, art="jpg", seed=5); d4, _ = szene(o4, n=40, art="jpg", seed=5)
e1 = lauf(parameter(o1, d1, cores=1, make_video=False)); e4 = lauf(parameter(o4, d4, cores=4, make_video=False))
def bilder_von(o):
    return [open(f, "rb").read() for f in sorted(glob.glob(os.path.join(o, "Purelapse", "*", "*.jpg")))]
pruef(e1.ok() and e4.ok() and len(bilder_von(o1)) == 40, f"JPG-Lauf: {meld(e1)[:60]} / {meld(e4)[:60]}")
pruef(bilder_von(o1) == bilder_von(o4), "ein Kern und vier Kerne liefern verschiedene Bilder")

print("=== Zuruecksetzen: Unterordner und alles, was Purelapse angelegt hat ===")
import types
from PyQt5 import QtWidgets
class Haken:
    def __init__(self, an): self.an = an
    def isChecked(self): return self.an
def ruecksetzen(o, tief, gruppen):
    dlg = types.SimpleNamespace(target_dir=o, tief=tief, deleted=0, _de=True,
                                accept=lambda: None, reject=lambda: None)
    dlg._groups = pm.ResetDialog._scan(dlg)
    gefunden = {k: len(v) for k, v in dlg._groups.items()}
    dlg.boxes = {k: Haken(k in gruppen) for k in dlg._groups}
    pm.ResetDialog._confirm(dlg)
    return gefunden, dlg.deleted
def ordner_bauen(name):
    o = O(name); shutil.rmtree(o, ignore_errors=True)
    ext = pm.eng('ext')
    for unter in ("100", "101"):
        os.makedirs(os.path.join(o, unter))
        for i in range(3):
            open(os.path.join(o, unter, f"DSC_{i}.NEF"), "w").close()
            open(os.path.join(o, unter, f"DSC_{i}.NEF{ext}"), "w").close()
    open(os.path.join(o, "oben.NEF"), "w").close(); open(os.path.join(o, "oben.NEF" + ext), "w").close()
    zw = pm.zwischen_ordner(o)
    for unter in ("100", "101"):
        os.makedirs(os.path.join(zw, unter))
        for i in range(3):
            open(os.path.join(zw, unter, f"DSC_{i}.jpg"), "w").close()
        open(os.path.join(zw, unter, pm.DEV_INDEX), "w").write("{}")
    open(os.path.join(zw, "oben.jpg"), "w").close(); open(os.path.join(zw, pm.DEV_INDEX), "w").write("{}")
    for name in (pm.DEFLICKER_DB, pm.CALIB_DB, pm.RESULT_DB, pm.MODUS_DB, pm.LAUF_PROTOKOLL):
        open(pm.pl_datei(o, name), "w").write("{}")
    return o
o = ordner_bauen("h2 reset [1]")
gefunden, weg = ruecksetzen(o, True, ('logs', 'state', 'output', 'sidecars'))
pruef(gefunden == {'logs': 1, 'state': 4, 'output': 7, 'sidecars': 7},
      f"mit Unterordnern gefunden: {gefunden}")
pruef(weg == 19 and not os.path.exists(pm.pl_ordner(o)),
      f"{weg} geloescht; vom Ordner Purelapse bleibt: "
      f"{[os.path.relpath(os.path.join(w, n), o) for w, _o, ns in os.walk(pm.pl_ordner(o)) for n in ns]}")
pruef(len(pm.find_raw_files(o, True)) == 7 and not glob.glob(os.path.join(glob.escape(o), "*", "*" + pm.eng('ext'))),
      "die RAW-Dateien muessen bleiben, die Begleitdateien der Unterordner gehen")
o = ordner_bauen("h2_reset_flach")
gefunden, weg = ruecksetzen(o, False, ('output', 'sidecars'))
pruef(gefunden['sidecars'] == 1 and gefunden['output'] == 7, f"ohne Unterordner gefunden: {gefunden}")
pruef(len(glob.glob(os.path.join(o, "10?", "*" + pm.eng('ext')))) == 6,
      "ohne den Haken 'Unterordner' bleiben deren Begleitdateien unberuehrt")
pruef(not os.path.exists(pm.zwischen_ordner(o)) and os.path.exists(pm.pl_datei(o, pm.DEFLICKER_DB)),
      "der Ordner der entwickelten Bilder geht ganz, die Betriebsdaten bleiben")
o = ordner_bauen("h2_reset_video")
open(os.path.join(pm.pl_ordner(o), "h2_Purelapse_1080p.mp4"), "w").write("video")
ruecksetzen(o, True, ('logs', 'state', 'output', 'sidecars'))
pruef(os.listdir(pm.pl_ordner(o)) == ["h2_Purelapse_1080p.mp4"], f"ein fertiges Video bleibt: {os.listdir(pm.pl_ordner(o))}")

print("=== Fenster schliessen: ein haengender Faden wird nicht zerstoert ===")
class Signal:
    def __init__(self): self.ziele = []
    def connect(self, f): self.ziele.append(f)
    def disconnect(self): self.ziele = []
class Haengt:
    """Ein Faden, der auf ein Netzlaufwerk wartet und sich nicht abbrechen laesst."""
    def __init__(self):
        self.fertig, self.schritt, self.schiefgelaufen, self.finished = Signal(), Signal(), Signal(), Signal()
        self.gewartet = 0
    def isRunning(self): return True
    def abbrechen(self): pass
    def wait(self, ms=0):
        self.gewartet += 1
        return False
faden = Haengt()
fenster = types.SimpleNamespace(_probe=faden, btn_probe=types.SimpleNamespace(setEnabled=lambda an: None))
pm.HyperlapseDialog._probe_stoppen(fenster)
pruef(fenster._probe is None and faden in pm.NACHLAUFENDE_FAEDEN and faden.gewartet == 1,
      "Hyperlapse: der haengende Probelauf wird nicht festgehalten")
for ziel in list(faden.finished.ziele):
    ziel()
pruef(faden not in pm.NACHLAUFENDE_FAEDEN, "nach dem Ende bleibt der Faden in der Liste")
for klasse in (pm.MaskenBahnDialog, pm.QuickLookDialog, pm.OrdnerDialog):
    pruef('done' in vars(klasse), f"{klasse.__name__}: OK und Abbrechen gehen am Aufraeumen vorbei")

print(f"{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
