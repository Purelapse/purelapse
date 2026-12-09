# -*- coding: utf-8 -*-
"""Bildleiste ruht, solange ein Dateidialog offen ist: laufende
Engine-Prozesse samt Kindern stehen still (prozess_anhalten), neue starten
nicht, die angehaltene Zeit zaehlt weder zum Zeitlimit noch zum Stillstand.
Danach geht es weiter, ohne dass etwas verloren geht."""
import os, sys, shutil, time, json, glob, threading, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import numpy as np, cv2
from PyQt5 import QtWidgets, QtCore
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)


def warte_bis(bed, sek=30):
    ende = time.time() + sek
    while time.time() < ende:
        if bed():
            return True
        time.sleep(0.05)
    return bed()


def _zombie(pid):
    """Beendet, aber noch nicht abgeholt (Linux): zaehlt als fort."""
    try:
        with open(f"/proc/{pid}/stat") as f_:
            s = f_.read()
        return s[s.rindex(")") + 2] in "ZX"
    except (OSError, ValueError, IndexError):
        return True


def zeilen(pfad):
    try:
        return len(open(pfad).read().split())
    except OSError:
        return 0


print("=== Prozess anhalten, fortsetzen, beenden ===")
o = os.path.join(ARBEIT, "pause"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
zaehler = os.path.join(o, "zaehler.py")
open(zaehler, "w").write(
    "import sys, time, subprocess, os\n"
    "ziel = sys.argv[1]\n"
    "if len(sys.argv) > 2:\n"
    "    # Elternteil: startet das eigentliche Programm als Kind (wie flatpak run)\n"
    "    k = subprocess.Popen([sys.executable, __file__, ziel])\n"
    "    k.wait(); sys.exit(0)\n"
    "while True:\n"
    "    with open(ziel, 'a') as f: f.write('x ')\n"
    "    time.sleep(0.05)\n")
for mit_kind in (False, True):
    art = "Kind eines Elternprozesses" if mit_kind else "einzelnes Programm"
    spur = os.path.join(o, f"spur_{int(mit_kind)}.txt")
    cmd = [sys.executable, zaehler, spur] + (["eltern"] if mit_kind else [])
    pr = subprocess.Popen(cmd)
    pruef(warte_bis(lambda: zeilen(spur) > 5), f"{art}: laeuft")
    pe.prozess_anhalten(pr)
    time.sleep(0.4)
    n1 = zeilen(spur); time.sleep(0.8); n2 = zeilen(spur)
    pruef(n1 == n2, f"{art}: angehalten rechnet es nicht weiter ({n1} -> {n2})")
    pruef(pr.poll() is None, f"{art}: angehalten ist nicht beendet")
    pe.prozess_fortsetzen(pr)
    pruef(warte_bis(lambda: zeilen(spur) > n2 + 5), f"{art}: laeuft nach dem Fortsetzen weiter")
    if mit_kind:
        kinder = pe._nachfahren(pr.pid)
        pruef(len(kinder) == 1, f"Kind gefunden: {kinder}")
        pe.prozess_anhalten(pr)
        time.sleep(0.2)
        pe.prozess_beenden(pr)
        pruef(warte_bis(lambda: pr.poll() is not None, 10), "angehalten beendet: der Elternprozess ist fort")
        # Das Kind (die eigentliche Engine hinter einer Huelle) endet mit -
        # sonst hielte es die Ausgabe offen, und wer darauf wartet, wartete
        n_k = zeilen(spur)
        pruef(warte_bis(lambda: not set(kinder) & set(pe._prozessliste())
                        or (os.name != 'nt' and all(_zombie(k) for k in kinder)), 10),
              "das angehaltene Kind ist mit beendet")
        time.sleep(0.4)
        pruef(zeilen(spur) == n_k, "das Kind schreibt nicht weiter")
    else:
        pe.prozess_anhalten(pr)
        pe.prozess_beenden(pr)
        pruef(warte_bis(lambda: pr.poll() is not None, 10), "angehalten laesst es sich beenden")
pruef(pe._nachfahren(-12345) == [], "unbekannte Prozessnummer: keine Kinder")
pe.prozess_anhalten(None); pe.prozess_fortsetzen(None)   # darf nicht scheitern

print("=== Pause: Gruende, Anmelden ===")
P = pm.BildleistenPause()
pruef(not P.aktiv() and P.warten(), "anfangs frei")
P.an('a'); P.an('b'); P.aus('a')
pruef(P.aktiv(), "ein Grund weg, einer bleibt: weiter angehalten")
P.aus('b')
pruef(not P.aktiv(), "alle Gruende weg: frei")
P.aus('b')
pruef(not P.aktiv(), "doppeltes aus schadet nicht")
spur = os.path.join(o, "spur_anmelden.txt")
P.an('dialog')
pr = subprocess.Popen([sys.executable, zaehler, spur])
P.prozess(pr)
time.sleep(0.8)
pruef(zeilen(spur) <= 2, f"waehrend der Pause angemeldet: sofort angehalten ({zeilen(spur)})")
t0 = time.time(); fertig = []
th = threading.Thread(target=lambda: fertig.append(P.warten())); th.start()
time.sleep(0.5)
pruef(not fertig, "warten blockiert waehrend der Pause")
P.aus('dialog'); th.join(5)
pruef(fertig == [True], "nach der Pause geht warten weiter")
pruef(warte_bis(lambda: zeilen(spur) > 5), "der Prozess laeuft nach der Pause")
P.an('x')
abbr = []
th = threading.Thread(target=lambda: abbr.append(P.warten(lambda: True))); th.start(); th.join(5)
pruef(abbr == [False], "Abbruch waehrend der Pause: warten kehrt zurueck")
P.aus('x')
pe.prozess_beenden(pr)
with P.waehrend('k'):
    pruef(P.aktiv(), "waehrend(): angehalten")
pruef(not P.aktiv(), "waehrend(): danach frei")
try:
    with P.waehrend('k'):
        raise ValueError
except ValueError:
    pass
pruef(not P.aktiv(), "waehrend(): auch nach einem Fehler frei")

print("=== RapidRAW: Bildleiste ruht ===")
pe.set_engine('rr')
orr = os.path.join(ARBEIT, "pause_rr")
d, _ = szene(orr, n=12, seed=21)
adj = {"exposure": 0.3, "contrast": 12, "activeTools": {"basic": True}}
for f in d:
    open(pe.sidecar(f), "w").write(json.dumps({"version": 1, "rating": 5, "adjustments": adj, "tags": None}))
shutil.rmtree(os.path.join(pm.cache_ordner(), "bildleiste"), ignore_errors=True)
P = pm.BildleistenPause()
os.environ["FAKE_VERZOEGERUNG"] = "0.25"
alt = pm.RR_STILLSTAND_SEK
pm.RR_STILLSTAND_SEK = 2
erg = {}
th = threading.Thread(target=lambda: erg.update(bilder=pm.bildleiste_rr_entwickeln(RR_CLI, d, pause=P)))
try:
    th.start()
    arbeit = lambda: glob.glob(os.path.join(pm.cache_ordner(), "bildleiste", "bildleiste_*", "*.jpg"))
    pruef(warte_bis(lambda: len(arbeit()) >= 2, 60), f"RapidRAW entwickelt: {len(arbeit())}")
    P.an('dialog')
    time.sleep(0.6)
    n1 = len(arbeit()); time.sleep(3.0); n2 = len(arbeit())
    pruef(n1 == n2 and n2 < 12, f"waehrend der Pause entsteht kein Bild ({n1} -> {n2})")
    pruef(th.is_alive(), "laenger angehalten als die Stillstandsgrenze: kein Abbruch")
    P.aus('dialog')
    th.join(120)
finally:
    pm.RR_STILLSTAND_SEK = alt
    os.environ["FAKE_VERZOEGERUNG"] = "0"
pruef(len(erg.get('bilder', {})) == 12, f"nach der Pause alle fertig: {len(erg.get('bilder', {}))}")
pruef(not prozesse_mit(RR_CLI), "kein RapidRAW laeuft mehr")

print("=== Pause beginnt, bevor RapidRAW startet ===")
for f in d:
    a_ = dict(adj, contrast=20)
    open(pe.sidecar(f), "w").write(json.dumps({"version": 1, "rating": 5, "adjustments": a_, "tags": None}))
P = pm.BildleistenPause(); P.an('dialog')
erg = {}
th = threading.Thread(target=lambda: erg.update(bilder=pm.bildleiste_rr_entwickeln(RR_CLI, d[:3], pause=P)))
th.start(); time.sleep(1.5)
pruef(not prozesse_mit(RR_CLI), "waehrend der Pause startet RapidRAW gar nicht erst")
P.aus('dialog'); th.join(60)
pruef(len(erg.get('bilder', {})) == 3, "danach entwickelt")

print("=== Einzelbild-Engines: Zeitlimit ohne Pause ===")
pe.set_engine('rt')
ort = os.path.join(ARBEIT, "pause_rt")
d2, _ = szene(ort, n=3, seed=22)
e = lauf(parameter(ort, d2, raw_mode='pass1', make_video=False, engine='rt', art_cli_path=RT_CLI))
pruef(e.ok(), f"Pass 1: {e.fehler}")
langsam = os.path.join(ARBEIT, "rawtherapee-cli-langsam.py")
open(langsam, "w").write(
    "#!/usr/bin/env python3\nimport time, sys, runpy\n"
    "time.sleep(3)\n"
    f"sys.argv[0] = {os.path.join(HIER, 'rawtherapee-cli')!r}\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n")
langsam = ausfuehrbar(langsam)
profil = pe.read_arp_dict(pe.sidecar(d2[0]))
P = pm.BildleistenPause()
e0 = pm.engine_einzelbild(langsam, d2[0], profil, 120, zeitlimit=1)
pruef(e0['bgr'] is None and "Zeit" in e0['fehler'], f"ohne Pause greift das Zeitlimit: {e0['fehler']}")
# Die Pause dauert laenger als die nachgebaute Engine braucht (3 s
# Schlaf und ihre Arbeit), damit nach dem Fortsetzen kaum noch Zeit
# zaehlt. Das Zeitlimit liegt dazwischen: kleiner als die Pause (8,8 s),
# sonst wuerde nichts bewiesen - und gross genug, dass auch ein langsamer
# Rechner nicht hineinlaeuft.
#
# Der Abstand nach unten ist das Entscheidende: Gezaehlt werden rund 3 s,
# erlaubt sind 6 - also 3 s Luft. Mit 5,5 s Schlaf war es eine halbe
# Sekunde, und auf einem ausgelasteten Pruefserver von GitHub reichte das
# nicht: Lauf 57 fiel genau hier um, auf demselben Stand, der hier und
# unter Windows durchlief.
def angehalten_starten():
    time.sleep(0.2); P.an('dialog'); time.sleep(8.8); P.aus('dialog')
th = threading.Thread(target=angehalten_starten); th.start()
e1 = pm.engine_einzelbild(langsam, d2[0], profil, 120, zeitlimit=6,
                          prozess=P.prozess, pausiert=P.aktiv)
th.join()
pruef(e1['bgr'] is not None, f"angehaltene Zeit zaehlt nicht zum Zeitlimit: {e1['fehler']}")
P = pm.BildleistenPause(); P.an('dialog')
erg = {}
shutil.rmtree(os.path.join(pm.cache_ordner(), "bildleiste"), ignore_errors=True)
th = threading.Thread(target=lambda: erg.update(b=pm.bildleiste_engine_entwickeln(RT_CLI, d2[:2], pause=P)))
th.start(); time.sleep(1.0)
pruef(th.is_alive() and not erg, "Einzelbild-Engine wartet waehrend der Pause")
P.aus('dialog'); th.join(60)
pruef(len(erg.get('b', {})) == 2, f"danach beide entwickelt: {erg}")

print("=== Dateidialoge halten die Bildleiste an ===")
# Im Pruefstand ist Qt nachgebaut: die Ereignisse gehen direkt an den Filter
P = pm.BildleistenPause()
filt = pm.DateiDialogPause(None, pause=P)
zeige = lambda obj: filt.eventFilter(obj, QtCore.QEvent(QtCore.QEvent.Show))
verbirg = lambda obj: filt.eventFilter(obj, QtCore.QEvent(QtCore.QEvent.Hide))
dlg = QtWidgets.QFileDialog(None, "x", ARBEIT)
pruef(zeige(dlg) is False, "der Filter schluckt kein Ereignis")
pruef(P.aktiv(), "Dateidialog offen: angehalten")
verbirg(dlg)
pruef(not P.aktiv(), "Dateidialog zu: weiter")
zeige(dlg)
dlg.destroyed.emit()
pruef(not P.aktiv(), "Dateidialog geloescht, ohne verborgen zu werden: weiter")
w = pm.MainWindow()
od = pm.OrdnerDialog(w, "Ordner", ARBEIT)
zeige(od)
pruef(P.aktiv(), "Ordner-Dialog offen: angehalten")
zweiter = QtWidgets.QFileDialog(None, "y", ARBEIT); zeige(zweiter)
verbirg(od)
pruef(P.aktiv(), "zwei Dateidialoge, einer zu: weiter angehalten")
verbirg(zweiter)
pruef(not P.aktiv(), "beide zu: weiter")
box = QtWidgets.QMessageBox(w); zeige(box)
pruef(not P.aktiv(), "andere Dialoge halten nichts an")
verbirg(box)
# Ordner oeffnen im Hauptfenster: waehrend exec_ ruht die Bildleiste
gesehen = []
alt_exec = pm.OrdnerDialog.exec_ if hasattr(pm.OrdnerDialog, 'exec_') else None
pm.OrdnerDialog.exec_ = lambda self_: (gesehen.append(pm.BILDLEISTE_PAUSE.aktiv()), 0)[1]
try:
    w._browse()
finally:
    if alt_exec is not None:
        pm.OrdnerDialog.exec_ = alt_exec
    else:
        del pm.OrdnerDialog.exec_
pruef(gesehen == [True] and not pm.BILDLEISTE_PAUSE.aktiv(),
      f"Ordner oeffnen: Bildleiste ruht waehrend der Wahl, danach weiter ({gesehen})")

src = open(os.path.join(os.path.dirname(os.path.abspath(pm.__file__)), "purelapse_main.py"), encoding="utf-8").read()
pruef("installEventFilter(dateidialog_pause)" in src, "der Filter ist im Programm eingebaut")
pruef(src.count("BILDLEISTE_PAUSE.waehrend('dateiwahl')") == 4,
      "Systemdialoge (Datei waehlen, speichern, Export-Ordner) halten die Bildleiste an")
pruef("BILDLEISTE_PAUSE.waehrend('ordnerwahl')" in src, "Ordner oeffnen haelt die Bildleiste an")
import re
for m in re.finditer(r"QFileDialog\.get\w+\(", src):
    vorher = src[max(0, m.start() - 420):m.start()]
    pruef("BILDLEISTE_PAUSE.waehrend" in vorher, f"Aufruf ohne Pause: {src[m.start():m.start()+40]}")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
