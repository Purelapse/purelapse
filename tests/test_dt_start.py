# -*- coding: utf-8 -*-
"""
Wenn darktable gar nicht erst hochkommt.

Ein Fehlschlag, der am 10.12.2026 auftrat: darktable wurde als Flatpak
auf 5.6.2 aktualisiert, und Pass 2 scheiterte danach bei allen 1440
Bildern. Die Kette:

1. Purelapse kopiert darktablerc und data.db des Benutzers in seine
   Slot-Ordner. Gesucht wurde zuerst ~/.config/darktable - der Ordner
   einer frueheren NATIVEN Installation, der stehen geblieben war. Das
   Flatpak schreibt aber nach ~/.var/app/...
2. Nach dem Update war die kopierte Datenbank zu alt:
   "database is out-of-date. aborting". Ein Start der Oberflaeche half
   nicht - die hebt ihre eigene Datenbank an, nicht die aus dem anderen
   Ordner.
3. Beim Abbrechen liess darktable seine Sperrdatei liegen. Die enthaelt
   die Prozessnummer aus der Sandbox ("2"), und die lebt in jeder neuen
   Sandbox wieder. Ab da scheiterte jeder weitere Aufruf an der Sperre.
4. 1440 Fehlversuche in 49 Sekunden, und am Ende stand nur
   "Keine entwickelten JPGs gefunden". Die Erklaerung lag 1440-mal im
   Protokoll.

Geprueft wird hier jeder dieser vier Punkte.
"""
import os, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

o = os.path.join(ARBEIT, "dtstart"); shutil.rmtree(o, ignore_errors=True)
os.makedirs(o)


def konfig(pfad, inhalt="plugins/x=1\n"):
    """Einen Konfigurationsordner von darktable vortaeuschen."""
    os.makedirs(pfad, exist_ok=True)
    open(os.path.join(pfad, "darktablerc"), "w").write(inhalt)
    open(os.path.join(pfad, "data.db"), "wb").write(b"SQLite format 3\x00")
    return pfad


# ===================================================================
print("=== 1. Der Konfigurationsordner gehoert zur benutzten Engine ===")
# Beide liegen da - wie auf dem Rechner, auf dem der Fehler auftrat.
nativ = konfig(os.path.join(o, "home", ".config", "darktable"), "nativ=1\n")
sandkasten = konfig(os.path.join(o, "home", ".var", "app",
                                 "org.darktable.Darktable", "config",
                                 "darktable"), "flatpak=1\n")

merk_nativ, merk_flat = pe.DT_KONFIG_NATIV, pe.DT_KONFIG_FLATPAK
merk_env = os.environ.pop('DARKTABLE_CONFIGDIR', None)
pe.DT_KONFIG_NATIV = nativ
pe.DT_KONFIG_FLATPAK = sandkasten
try:
    pruef(pe.dt_konfig_quelle("flatpak:org.darktable.Darktable") == sandkasten,
          "Flatpak-Engine bekommt den nativen Ordner - genau der Fehler")
    pruef(pe.dt_konfig_quelle("/usr/bin/darktable-cli") == nativ,
          "native Engine bekommt nicht den nativen Ordner")
    pruef(pe.dt_konfig_quelle(None) == nativ,
          "ohne Angabe sollte der native Ordner gelten (wie bisher)")

    # Nur einer da: dann der, egal welche Engine.
    pe.DT_KONFIG_NATIV = os.path.join(o, "gibtsnicht")
    pruef(pe.dt_konfig_quelle("/usr/bin/darktable-cli") == sandkasten,
          "ohne nativen Ordner muss der des Flatpaks genommen werden")
    pe.DT_KONFIG_NATIV = nativ
    pe.DT_KONFIG_FLATPAK = os.path.join(o, "gibtsauchnicht")
    pruef(pe.dt_konfig_quelle("flatpak:org.darktable.Darktable") == nativ,
          "ohne Flatpak-Ordner muss der native genommen werden")
    pe.DT_KONFIG_FLATPAK = sandkasten

    # Die Umgebungsvariable schlaegt beide.
    eigen = konfig(os.path.join(o, "eigener"), "eigen=1\n")
    os.environ['DARKTABLE_CONFIGDIR'] = eigen
    pruef(pe.dt_konfig_quelle("flatpak:org.darktable.Darktable") == eigen,
          "DARKTABLE_CONFIGDIR wird uebergangen")
    del os.environ['DARKTABLE_CONFIGDIR']

    # Ein Ordner ohne darktablerc zaehlt nicht.
    leer = os.path.join(o, "leer"); os.makedirs(leer, exist_ok=True)
    pe.DT_KONFIG_FLATPAK = leer
    pruef(pe.dt_konfig_quelle("flatpak:org.darktable.Darktable") == nativ,
          "ein Ordner ohne darktablerc darf nicht gewaehlt werden")
    pe.DT_KONFIG_FLATPAK = sandkasten

    # ===============================================================
    print("=== 2. Die Slots bekommen die Datenbank der richtigen Seite ===")
    basis = os.path.join(o, "cache")
    slots, quelle = pe.dt_konfig_slots(3, basis,
                                       programm="flatpak:org.darktable.Darktable")
    pruef(len(slots) == 3, f"{len(slots)} Slots statt 3")
    pruef(quelle == sandkasten, "die Slots wurden aus dem falschen Ordner gefuellt")
    for s in slots:
        rc = os.path.join(s, "darktablerc")
        pruef(os.path.isfile(rc), f"{s}: darktablerc fehlt")
        pruef(open(rc).read().strip() == "flatpak=1",
              f"{s}: darktablerc stammt aus dem nativen Ordner")
        pruef(os.path.isfile(os.path.join(s, "data.db")), f"{s}: data.db fehlt")

    slots2, quelle2 = pe.dt_konfig_slots(1, basis, programm="/usr/bin/darktable-cli")
    pruef(quelle2 == nativ, "die native Engine bekommt nicht den nativen Ordner")
finally:
    pe.DT_KONFIG_NATIV, pe.DT_KONFIG_FLATPAK = merk_nativ, merk_flat
    if merk_env is not None:
        os.environ['DARKTABLE_CONFIGDIR'] = merk_env
    else:
        os.environ.pop('DARKTABLE_CONFIGDIR', None)

# ===================================================================
print("=== 3. Liegengebliebene Sperren ===")
slot = os.path.join(o, "slotprobe"); os.makedirs(slot, exist_ok=True)
for name in ('data.db.lock', 'library.db.lock'):
    open(os.path.join(slot, name), "w").write("2")
pruef(pe.dt_sperren_loesen(slot) == 2, "nicht beide Sperren weggeraeumt")
pruef(not os.path.exists(os.path.join(slot, 'data.db.lock')),
      "data.db.lock liegt noch da")
pruef(not os.path.exists(os.path.join(slot, 'library.db.lock')),
      "library.db.lock liegt noch da")
pruef(pe.dt_sperren_loesen(slot) == 0,
      "ohne Sperren muss 0 herauskommen, nicht ein Fehler")
pruef(pe.dt_sperren_loesen(os.path.join(o, "gibtsnicht")) == 0,
      "ein Ordner, den es nicht gibt, darf keinen Fehler werfen")

# Sie fallen auch beim Anlegen der Slots weg.
slot_mit = os.path.join(o, "cache", "slot1")
open(os.path.join(slot_mit, "data.db.lock"), "w").write("2")
pe.dt_konfig_slots(1, os.path.join(o, "cache"), programm="/usr/bin/darktable-cli")
pruef(not os.path.exists(os.path.join(slot_mit, "data.db.lock")),
      "dt_konfig_slots raeumt die Sperre nicht weg")

# ===================================================================
print("=== 4. Die Meldung der Engine wird gedeutet ===")
AUS_DEM_FELD = (
    "     0,0104 [init] database `/home/x/.cache/purelapse/darktable/slot1/"
    "data.db' is out-of-date. aborting")
SPERRE = "     0,0109 ERROR: can't acquire database lock, aborting."

for text, wort_de, wort_en in (
        (AUS_DEM_FELD, "Oberfläche", "interface"),
        (SPERRE, "Sperrdatei", "lock file")):
    de = pe.engine_fehler_deuten(text, 'de')
    en = pe.engine_fehler_deuten(text, 'en')
    pruef(wort_de in de, f"deutsche Deutung passt nicht: {de[:60]!r}")
    pruef(wort_en in en, f"englische Deutung passt nicht: {en[:60]!r}")
    pruef(de != en, "deutsche und englische Deutung sind gleich")

pruef(pe.engine_fehler_deuten("alles in bester Ordnung") == "",
      "eine harmlose Zeile wurde gedeutet")
pruef(pe.engine_fehler_deuten("") == "", "leerer Text muss leer bleiben")
pruef("Platz" in pe.engine_fehler_deuten("No space left on device"),
      "volle Platte wird nicht erkannt")

# ===================================================================
print("=== 5. Die ersten Fehlerzeilen aus dem Protokoll ===")
log = os.path.join(o, "purelapse_art.log")
open(log, "w", encoding="utf-8").write(
    "\n===== Entwicklung (darktable-cli, 4 Prozesse) - 2026-12-10 09:40:58 =====\n"
    "flatpak:org.darktable.Darktable /bilder/a.NEF /bilder/a.jpg --core\n"
    'Gtk-Message: 09:40:58.370: Failed to load module "xapp-gtk3-module"\n'
    + AUS_DEM_FELD + "\n"
    "flatpak:org.darktable.Darktable /bilder/b.NEF /bilder/b.jpg --core\n"
    + SPERRE + "\n" + SPERRE + "\n")
zeilen = pe.engine_erste_fehler(log)
pruef("out-of-date" in zeilen, "die erste Fehlerzeile fehlt")
pruef("flatpak:" not in zeilen, "die aufgezeichnete Befehlszeile steht mit drin")
pruef("Gtk-Message" not in zeilen, "das Gtk-Rauschen steht mit drin")
pruef(zeilen.count("acquire database lock") == 1,
      "dieselbe Zeile steht mehrfach drin")
pruef(len(zeilen.splitlines()) <= 3, "mehr als drei Zeilen")

# Vier Prozesse melden viermal dasselbe, nur mit anderem Slot und anderer
# Zeitmarke. Im Fehlerfenster soll das einmal stehen, nicht viermal.
viele = os.path.join(o, "viele.log")
open(viele, "w", encoding="utf-8").write("".join(
    f"     0,010{i} [init] database `/x/slot{i}/data.db' is out-of-date. aborting\n"
    for i in range(1, 5)))
pruef(len(pe.engine_erste_fehler(viele).splitlines()) == 1,
      "dieselbe Meldung aus vier Slots steht mehrfach drin")
pruef("slot1" in pe.engine_erste_fehler(viele),
      "die zusammengefasste Zeile sollte die erste sein")

# Die Ueberschrift darf nicht "keine JPGs" behaupten, wenn es nur dieser
# Lauf war - bei einer Fortsetzung liegen tausend fertige Bilder da.
hw = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding="utf-8").read()
pruef("def _kein_bild_grund(self, kopf=None):" in hw,
      "_kein_bild_grund nimmt keine eigene Ueberschrift")
pruef("ist fehlgeschlagen." in hw,
      "der fruehe Abbruch benutzt weiter die irrefuehrende Ueberschrift")
pruef(pe.engine_erste_fehler(os.path.join(o, "gibtsnicht.log")) == "",
      "ein fehlendes Protokoll muss leer ergeben, nicht krachen")
ruhig = os.path.join(o, "ruhig.log")
open(ruhig, "w").write("alles gut\nfertig\n")
pruef(pe.engine_erste_fehler(ruhig) == "",
      "ein Protokoll ohne Fehler darf nichts liefern")

# ===================================================================
print("=== 6. Frueher Abbruch statt 1440 Fehlversuchen ===")
quelle = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding="utf-8").read()
pruef("DT_FRUEH_ABBRUCH" in quelle, "die Grenze fuer den fruehen Abbruch fehlt")
pruef("fehler == fertig and fertig >= DT_FRUEH_ABBRUCH" in quelle,
      "der Abbruch prueft nicht auf lauter Fehlversuche")
pruef("_kein_bild_grund" in quelle, "die ausfuehrliche Meldung fehlt")
pruef(quelle.count("_kein_bild_grund") >= 3,
      "die Meldung wird nicht ueberall benutzt, wo sie hingehoert")
pruef('raise RuntimeError(self._kein_bild_grund())' in quelle,
      "_alle_entwickelt benutzt weiterhin die nackte Meldung")
pruef("dt_sperren_loesen(slot)" in quelle,
      "vor dem einzelnen Aufruf werden die Sperren nicht geraeumt")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
