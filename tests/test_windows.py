# -*- coding: utf-8 -*-
"""Vorbereitung fuer Windows - laeuft auf jedem System.

1. Dateilisten ohne Doppelte (Windows unterscheidet *.nef und *.NEF nicht).
2. Engines in den ueblichen Installationsordnern finden.
3. Lange Befehlszeilen auf mehrere Durchgaenge verteilen (Grenze 32767).
4. Encoder, die es auf dem System nicht gibt (VAAPI unter Windows), gesperrt.
5. Kein Konsolenfenster je Engine- oder FFmpeg-Aufruf.
6. Abbruch beendet unter Windows den ganzen Prozessbaum (.cmd-Huellen).
7. Die Pruefreihen selbst rufen nichts auf, was es nur unter POSIX gibt.
8. Bilder werden nicht ueber cv2.imread/imwrite gelesen und geschrieben:
   Die kennen unter Windows keine Umlaute im Pfad."""
import os, sys, re, subprocess, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

print("=== 1. Dateilisten ===")
pruef(pm.ohne_doppelte(["/a/b.NEF", "/a/b.NEF", "/a/a.NEF"]) == ["/a/a.NEF", "/a/b.NEF"],
      "dieselbe Datei aus zwei Suchmustern muss einmal bleiben")
d = tempfile.mkdtemp(dir=ARBEIT)
for n in ("IMG_1.NEF", "IMG_2.nef", "IMG_3.jpg", "IMG_4.JPG", "notiz.txt"):
    open(os.path.join(d, n), "wb").close()
raws = [os.path.basename(f) for f in pm.find_raw_files(d)]
jpgs = [os.path.basename(f) for f in pm.find_jpg_files(d)]
pruef(sorted(raws) == ["IMG_1.NEF", "IMG_2.nef"], f"RAW: {raws}")
pruef(sorted(jpgs) == ["IMG_3.jpg", "IMG_4.JPG"], f"JPG: {jpgs}")
src = open(os.path.join(PROJEKT, "purelapse_main.py"), encoding="utf-8").read()
pruef(not re.search(r'glob\.glob\([^)]*"\*\.(jpg|JPG)"', src),
      "es wird noch irgendwo *.jpg und *.JPG getrennt gesucht")

print("=== 2. Engines finden ===")
wurzel = tempfile.mkdtemp(dir=ARBEIT)
for rel in ("PF/RawTherapee/5.9/rawtherapee-cli.exe", "PF/RawTherapee/5.10/rawtherapee-cli.exe",
            "PF/ART/ART-cli.exe", "LA/Programs/darktable/bin/darktable-cli.exe"):
    p = os.path.join(wurzel, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()
env = {'ProgramFiles': os.path.join(wurzel, "PF"), 'LOCALAPPDATA': os.path.join(wurzel, "LA")}
# Ohne Suchpfad: ein auf diesem Rechner installiertes RawTherapee wuerde
# sonst gefunden, bevor die nachgebauten Installationsordner dran sind.
gefunden = {k: pe.engine_suchen(k, env, nt=True, suchpfad=False) for k in ('art', 'rt', 'dt')}
pruef(gefunden['rt'].endswith(os.path.join("5.10", "rawtherapee-cli.exe")),
      f"RawTherapee: die neueste Version (5.10 vor 5.9): {gefunden['rt']}")
pruef(gefunden['art'].endswith("ART-cli.exe"), f"ART: {gefunden['art']}")
pruef(gefunden['dt'].endswith(os.path.join("bin", "darktable-cli.exe")), f"darktable: {gefunden['dt']}")
leer = {k: pe.engine_suchen(k, {'ProgramFiles': os.path.join(wurzel, "nichts")}, nt=True, suchpfad=False)
        for k in ('art', 'rt', 'dt')}
pruef(all(v == "" for v in leer.values()), f"Phantom-Fund: {leer}")
pruef(pe.engine_suchen('rt', env, nt=False) in ("", __import__("shutil").which("rawtherapee-cli") or ""),
      "unter Linux keine Windows-Ordner durchsuchen")

print("=== 3. Lange Befehlszeilen ===")
kopf = ["C:\\Program Files\\ART\\ART-cli.exe", "-S", "-Y", "-o", "C:\\Ziel", "-j100", "-c"]
bilder = [f"C:\\Users\\Name\\Bilder\\Zeitraffer 2026\\Serie\\IMG_{i:05d}.NEF" for i in range(3000)]
teile = pm.bilder_aufteilen(bilder, 3)
wellen = pm.befehls_wellen(kopf, teile, 30000)
laengen = [len(subprocess.list2cmdline(c)) for w in wellen for c in w]
pruef(len(wellen) > 1, f"3000 lange Pfade muessen geteilt werden: {len(wellen)} Durchgang")
pruef(max(laengen) <= 30000, f"eine Befehlszeile ist zu lang: {max(laengen)}")
alle = [b for w in wellen for c in w for b in c[len(kopf):]]
pruef(sorted(alle) == sorted(bilder), "Bilder gehen verloren oder doppelt")
pruef(all(c[:len(kopf)] == kopf for w in wellen for c in w), "Kopf fehlt in einer Zeile")
pruef(all(len(w) <= 3 for w in wellen), "mehr Prozesse gleichzeitig als eingestellt")
eine = pm.befehls_wellen(kopf, teile, None)
pruef(len(eine) == 1 and len(eine[0]) == 3, "ohne Grenze muss es bei einem Durchgang bleiben")
pruef(pm.befehls_wellen(kopf, pm.bilder_aufteilen(bilder[:50], 3), 30000) == pm.befehls_wellen(kopf, pm.bilder_aufteilen(bilder[:50], 3), None),
      "kurze Listen duerfen nicht geteilt werden")
pruef((pm.KOMMANDO_MAX is None) == (os.name != 'nt'), f"Grenze passt nicht zum System: {pm.KOMMANDO_MAX}")
rw = src[src.index("    def _render_with_engine"):src.index("    def _measure_and_correct")]
pruef("befehls_wellen(" in rw and "KOMMANDO_MAX" in rw, "Pass 2 teilt die Befehlszeile nicht")

print("=== 4. Encoder je System ===")
vaapi = [c for c in pm.VIDEO_CODECS if c.get('hw') == 'vaapi']
pruef(vaapi and not any(pm.codec_verfuegbar(c, nt=True) for c in vaapi), "VAAPI unter Windows angeboten")
pruef(all(pm.codec_verfuegbar(c, nt=False) for c in pm.VIDEO_CODECS), "unter Linux fehlt ein Encoder")
pruef(all(pm.codec_verfuegbar(c, nt=True) for c in pm.VIDEO_CODECS if c.get('hw') != 'vaapi'),
      "unter Windows fehlt ein Encoder, den es dort gibt")

print("=== 5. Ohne Konsolenfenster ===")
pruef((pe.OHNE_FENSTER == {}) == (os.name != 'nt'), f"OHNE_FENSTER: {pe.OHNE_FENSTER}")
for name in ("purelapse_main.py", "purelapse_engines.py"):
    text = open(os.path.join(PROJEKT, name), encoding="utf-8").read()
    for m in re.finditer(r"subprocess\.(Popen|run|call|check_output)\(", text):
        # bis zur schliessenden Klammer des Aufrufs
        tiefe, i = 0, m.end() - 1
        while True:
            if text[i] == "(":
                tiefe += 1
            elif text[i] == ")":
                tiefe -= 1
                if tiefe == 0:
                    break
            i += 1
        aufruf = text[m.start():i + 1]
        zeile = text.count("\n", 0, m.start()) + 1
        pruef("OHNE_FENSTER" in aufruf, f"{name}:{zeile} startet ohne OHNE_FENSTER: {aufruf[:60]}")

print("=== 6. Abbruch beendet den ganzen Prozessbaum ===")
# terminate() erreicht unter Windows nur den gestarteten Prozess; hinter
# einer .cmd-Huelle liefe die Engine weiter und schriebe nach dem Abbruch
# noch Bilder. Jedes terminate() braucht daneben den Windows-Weg.
for name in ("purelapse_main.py", "purelapse_engines.py"):
    zeilen = open(os.path.join(PROJEKT, name), encoding="utf-8").read().splitlines()
    for nr, z in enumerate(zeilen):
        if ".terminate()" in z and not z.strip().startswith("#"):
            umfeld = "\n".join(zeilen[max(0, nr - 12):nr + 1])
            pruef("os.name == 'nt'" in umfeld and "prozess_beenden" in umfeld,
                  f"{name}:{nr + 1} terminate() ohne Windows-Weg")
# und wirklich: eine .cmd-Huelle mit einem langsamen Kind wird samt Kind beendet
if os.name == 'nt':
    import time
    ordner = tempfile.mkdtemp()
    marke = os.path.join(ordner, "marke.txt")
    kind = os.path.join(ordner, "kind.py")
    with open(kind, "w", encoding="utf-8") as f:
        f.write("import time, sys\ntime.sleep(3)\nopen(sys.argv[1], 'w').write('x')\n")
    huelle = os.path.join(ordner, "huelle.cmd")
    with open(huelle, "w", encoding="utf-8") as f:
        f.write(f'@"{sys.executable}" "{kind}" %*\r\n')
    pr = subprocess.Popen([huelle, marke], **pe.OHNE_FENSTER)
    time.sleep(1.0)
    pe.prozess_beenden(pr)
    pr.wait(timeout=10)
    time.sleep(4.0)
    pruef(not os.path.exists(marke), "das Kind hinter der .cmd-Huelle lief nach dem Abbruch weiter")

print("=== 7. Die Pruefreihen selbst laufen unter Windows ===")
# Die Prueflaeufe auf GitHub laufen auch unter windows-latest. Ein
# POSIX-eigener Aufruf in einer Pruefreihe bricht dort mit
# AttributeError ab - und zwar erst nach dem Hochladen.
import glob as _glob
# Die Namen stehen einzeln da und werden erst hier zu Mustern
# zusammengesetzt: stuende "os.uname(" als Ganzes im Quelltext, fiele
# diese Pruefung ueber sich selbst.
NUR_POSIX = [(r"\bos\." + n + r"\s*\(", f"os.{n}()")
             for n in ("geteuid", "getuid", "getgid", "chown", "getppid",
                       "uname", "fork", "setuid")]
NUR_POSIX.append((r"^\s*import\s+(pwd|grp|fcntl|termios|resource)\b",
                  "ein POSIX-Modul"))
NUR_POSIX.append((r"\bsignal\." + "SIG" + "KILL" + r"\b", "signal.SIG" + "KILL"))
ORDNER = os.path.dirname(os.path.abspath(__file__))
dateien = sorted(set(_glob.glob(os.path.join(ORDNER, "*.py"))
                     + _glob.glob(os.path.join(ORDNER, "pruefstand", "*.py"))))
pruef(len(dateien) > 40, f"nur {len(dateien)} Pruefdateien gefunden")
for pfad in dateien:
    name = os.path.basename(pfad)
    text = io.open(pfad, encoding="utf-8").read()
    # Zeilen mit ausdruecklichem Windows-Vorbehalt und Kommentare zaehlen nicht
    # Ein ausdruecklicher Windows-Vorbehalt in derselben Zeile entschuldigt
    # den Aufruf: "if WINDOWS or os.geteuid() == 0" wertet den zweiten Teil
    # unter Windows nie aus.
    rumpf = "\n".join(z for z in text.splitlines()
                      if not any(w in z for w in ("os.name", "sys.platform", "WINDOWS"))
                      and not z.lstrip().startswith("#"))
    for muster, was in NUR_POSIX:
        pruef(not re.search(muster, rumpf, re.M),
              f"{name}: {was} läuft unter Windows nicht")


# ---------------------------------------------------------------------------
#  8. Bilddateien: kein cv2.imread / cv2.imwrite
# ---------------------------------------------------------------------------
# OpenCV reicht den Pfad an seine C++-Bibliothek weiter, und die nimmt ihn
# unter Windows in der Zeichentabelle des Systems entgegen. Ein Ordner wie
# "Zeitraffer Koeln" mit oe als Umlaut laesst cv2.imwrite stillschweigend
# False zurueckgeben - die Datei ist einfach nicht da. Deshalb gehen alle
# Bilddateien ueber bild_datei_lesen() und bild_datei_schreiben(), die im
# Arbeitsspeicher kodieren und Python schreiben lassen.
print("\n=== 8. Bilddateien ohne cv2.imread/imwrite ===")
WURZEL = os.path.dirname(ORDNER)
for name in ("purelapse_main.py", "purelapse_engines.py", "purelapse_design.py"):
    pfad = os.path.join(WURZEL, name)
    if not os.path.exists(pfad):
        continue
    rumpf = "\n".join(z for z in io.open(pfad, encoding="utf-8").read().splitlines()
                      if not z.lstrip().startswith("#"))
    for ruf in ("cv2.imread(", "cv2.imwrite("):
        pruef(ruf not in rumpf,
              f"{name}: {ruf.rstrip('(')} kennt unter Windows keine Umlaute "
              "im Pfad - bild_datei_lesen() bzw. bild_datei_schreiben() nehmen")

# Und die Helfer tun wirklich, was sie sollen - auch mit Umlauten im Pfad.
import numpy as _np
_ordner = os.path.join(tempfile.mkdtemp(), "Zeitraffer K\u00f6ln (Gr\u00f6\u00dfe)")
os.makedirs(_ordner, exist_ok=True)
_bild = _np.full((8, 12, 3), 120, dtype=_np.uint8)
_ziel = os.path.join(_ordner, "pr\u00fcf.jpg")
pruef(pm.bild_datei_schreiben(_ziel, _bild) is True,
      "bild_datei_schreiben scheitert an einem Pfad mit Umlauten")
pruef(os.path.exists(_ziel) and os.path.getsize(_ziel) > 0,
      "die Datei mit Umlauten im Pfad wurde nicht angelegt")
_zurueck = pm.bild_datei_lesen(_ziel)
pruef(_zurueck is not None and _zurueck.shape == _bild.shape,
      f"bild_datei_lesen bringt den Pfad mit Umlauten nicht zurueck: "
      f"{None if _zurueck is None else _zurueck.shape}")
pruef(pm.bild_datei_schreiben(os.path.join(_ordner, "x.png"), _bild) is True,
      "PNG laesst sich nicht schreiben")
pruef(pm.bild_datei_schreiben(os.path.join(_ordner, "gibt", "es", "nicht.jpg"),
                              _bild) is False,
      "ein unmoeglicher Pfad muss False ergeben, nicht eine Ausnahme")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
