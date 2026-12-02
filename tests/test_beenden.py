# -*- coding: utf-8 -*-
"""Abbrechen beendet die Engine samt allem, was sie gestartet hat - auch
hinter einer Huelle wie "flatpak run", die das Signal nicht weitergibt.
Vorher liefen nach jedem Abbruch die rawtherapee-cli im Sandkasten weiter."""
import os, sys, time, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

def laufende(marke):
    out = []
    for e in os.listdir("/proc"):
        if e.isdigit():
            try:
                cmd = open(f"/proc/{e}/cmdline", "rb").read().replace(b"\0", b" ").decode()
                if cmd.startswith("sleep ") and marke in cmd and pe._lebt(int(e)):
                    out.append(int(e))
            except OSError:
                pass
    return out

if os.name == 'nt':
    print("\n0 Pruefungen bestanden, 0 fehlgeschlagen")
    sys.exit(0)

print("=== Huelle stirbt, Engine liefe weiter ===")
# Die Huelle wartet auf ihr Kind und endet bei SIGTERM - das Kind bekommt
# davon nichts mit (wie bwrap/flatpak run und die Engine darin).
huelle = "sleep 3101 & sleep 3102 & wait"
procs = [subprocess.Popen(["sh", "-c", huelle]) for _ in range(3)]
time.sleep(0.4)
pruef(len(laufende("sleep 310")) == 6, f"sechs Engines laufen: {laufende('sleep 310')}")
# So war es vorher: nur die Huelle beenden
alt = subprocess.Popen(["sh", "-c", "sleep 3201 & wait"])
time.sleep(0.3)
alt.terminate(); alt.wait(5)
time.sleep(0.2)
pruef(len(laufende("sleep 3201")) == 1, "Gegenprobe: ohne Nachfahren läuft die Engine weiter")
for pid in laufende("sleep 3201"):
    os.kill(pid, 9)
t0 = time.monotonic()
pe.prozesse_sanft_beenden(procs, warten=3.0)
time.sleep(0.2)
pruef(laufende("sleep 310") == [] and all(p.poll() is not None for p in procs),
      f"Huelle und Engine beendet: {laufende('sleep 310')}")
pruef(time.monotonic() - t0 < 2.0, "wer freundlich endet, wird nicht bis zum Ende der Frist abgewartet")

print("=== Engine ignoriert SIGTERM ===")
stur = subprocess.Popen(["sh", "-c", "sh -c \"trap '' TERM; sleep 3301\" & wait"])
time.sleep(0.4)
pruef(len(laufende("sleep 3301")) == 1, "sture Engine läuft")
t0 = time.monotonic()
pe.prozesse_sanft_beenden([stur], warten=1.0)
time.sleep(0.2)
dauer = time.monotonic() - t0
pruef(laufende("sleep 3301") == [] and 0.9 < dauer < 3.0, f"nach der Frist hart beendet ({dauer:.1f} s)")
pe.prozesse_sanft_beenden([], warten=1.0)
pe.prozesse_sanft_beenden([None, stur], warten=1.0)
pruef(True, "leere und schon beendete Prozesse brechen nicht")

src = open(pm.__file__, encoding="utf-8").read()
pruef("prozesse_sanft_beenden(procs, warten=5.0)" in src and "pr.terminate()" not in src,
      "Abbruch der Entwicklung beendet die Engines samt Nachfahren")
pruef("self.worker.wait(12000)" in src, "Purelapse wartet beim Schließen, bis die Engines beendet sind")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
