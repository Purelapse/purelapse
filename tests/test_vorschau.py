# -*- coding: utf-8 -*-
"""Zwischenspeicher der Bildleiste: beim zweiten Oeffnen desselben Ordners
werden die Bilder nicht noch einmal gelesen. Gemerkt werden das kleine
Vorschaubild, die Messwerte und die Aufnahmedaten - im Zwischenspeicher von
Purelapse, nicht neben den Bildern."""
import os, sys, time, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
import cv2
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

o = os.path.join(ARBEIT, "vorschau_cache")
shutil.rmtree(o, ignore_errors=True)
dateien, _ = szene(o, n=24, art="jpg", seed=3)
shutil.rmtree(os.path.join(pm.cache_ordner(), "vorschau"), ignore_errors=True)

def einlesen(roi=None):
    """Einmal einlesen wie das Hauptfenster, Rueckgabe: {Name: (Kachel, Daten)}."""
    w = pm.GalleryWorker(o, roi_rel=roi)
    aus, kurven, status = {}, [], []
    w.image_ready.connect(lambda i, n, q, d: aus.__setitem__(n, (q, d)))
    w.curves_ready.connect(kurven.append)
    w.status.connect(status.append)
    w.run()
    return aus, (kurven[0] if kurven else {}), status

print("=== Erstes Einlesen ===")
eins, kurven1, st1 = einlesen()
pruef(len(eins) == 24, f"{len(eins)} Kacheln")
pfad = pm.vorschau_datei(o)
pruef(os.path.exists(pfad), f"Zwischenspeicher nicht angelegt: {pfad}")
pruef(pm.cache_ordner() in pfad and not os.path.exists(os.path.join(o, "Purelapse")),
      "der Zwischenspeicher liegt neben den Bildern statt im Cache")
pruef(any("Lese Bilder ein" in s and "Zwischenspeicher" not in s for s in st1), f"Statuszeile: {st1[:1]}")
pruef(len(kurven1.get('ev', [])) == 24, "EXIF beim ersten Mal")

print("=== Zweites Einlesen: ohne die Bilder anzufassen ===")
gelesen = []
echt_bild, echt_exif = pm.bild_fuer_kachel, pm.get_exif_data
pm.bild_fuer_kachel = lambda f: gelesen.append(f) or echt_bild(f)
pm.get_exif_data = lambda f: gelesen.append(f) or echt_exif(f)
zwei, kurven2, st2 = einlesen()
pruef(gelesen == [], f"es wurden doch Bilder gelesen: {len(gelesen)}")
pruef(len(zwei) == 24, f"{len(zwei)} Kacheln aus dem Zwischenspeicher")
pruef(all(zwei[n][1] == eins[n][1] for n in eins), "die Messwerte stimmen nicht mit dem ersten Mal ueberein")
pruef([str(x) for x in kurven2.get('ev', [])] == [str(x) for x in kurven1.get('ev', [])],
      "die Aufnahmedaten kommen nicht aus dem Zwischenspeicher")
pruef(any("Zwischenspeicher" in s for s in st2), f"Statuszeile sagt nichts: {st2[:1]}")

print("=== Geaendertes Bild wird neu gelesen ===")
gelesen.clear()
os.utime(dateien[5], (time.time(), time.time()))
drei, _, _ = einlesen()
pruef([os.path.basename(f) for f in gelesen] == [os.path.basename(dateien[5])] * 2,
      f"neu gelesen wurde: {sorted(set(os.path.basename(f) for f in gelesen))}")
pruef(len(drei) == 24, "nach der Aenderung fehlen Kacheln")
gelesen.clear()
vier, _, _ = einlesen()
pruef(gelesen == [], "das geaenderte Bild ist nicht wieder gemerkt worden")

print("=== Anderer Messbereich: Werte neu, Bilder nicht ===")
gelesen.clear()
fuenf, _, _ = einlesen(roi=(0.1, 0.1, 0.3, 0.3))
pruef(gelesen == [], "fuer einen anderen Messbereich wurden Bilder gelesen")
anders = [n for n in eins if abs(fuenf[n][1]['luma'] - eins[n][1]['luma']) > 1e-9]
pruef(len(anders) > 10, f"der Messbereich wirkt sich nicht aus ({len(anders)} von 24)")
gelesen.clear()
sechs, _, _ = einlesen()
pruef(gelesen == [] and all(abs(sechs[n][1]['luma'] - eins[n][1]['luma']) < 1e-9 for n in eins),
      "zurueck beim alten Messbereich stimmen die Werte nicht mehr")
pm.bild_fuer_kachel, pm.get_exif_data = echt_bild, echt_exif

print("=== Aufraeumen und Grenze ===")
sp = pm.VorschauSpeicher(o)
pruef(len(sp.lesen(dateien)) == 24, "Eintraege")
os.remove(dateien[0])
rest = dateien[1:]
sp.aufraeumen(rest)
pruef(len(sp.lesen(rest)) == 23, "geloeschtes Bild noch im Zwischenspeicher")
sp.schliessen()
kn = os.path.join(pm.cache_ordner(), "vorschau")
for i in range(5):
    open(os.path.join(kn, f"alt{i}.db"), "w").write("x")
    os.utime(os.path.join(kn, f"alt{i}.db"), (1000 + i, 1000 + i))
pm.vorschau_cache_begrenzen(grenze=3)
uebrig = sorted(x for x in os.listdir(kn) if x.endswith(".db"))
pruef(len(uebrig) == 3 and "alt0.db" not in uebrig and os.path.basename(pfad) in uebrig,
      f"uebrig: {uebrig}")

print("=== Nichts gelesen, nichts angelegt ===")
leer = os.path.join(ARBEIT, "vorschau_leer")
shutil.rmtree(leer, ignore_errors=True)
os.makedirs(leer)
w = pm.GalleryWorker(leer)
w.run()
pruef(not os.path.exists(pm.vorschau_datei(leer)) and not os.path.exists(os.path.join(leer, "Purelapse")),
      "ein leerer Ordner legt etwas an")
sp = pm.VorschauSpeicher(os.path.join(ARBEIT, "gibtsnicht", "tief"), schreiben=False)
pruef(sp.lesen([]) == {}, "ein fehlender Zwischenspeicher stoert nicht")
sp.schliessen()

print("=== Kaputte Datei ===")
open(pfad, "wb").write(b"kein sqlite")
sp = pm.VorschauSpeicher(o)
pruef(sp.lesen(rest) == {}, "eine kaputte Datei liefert Eintraege")
sp.schliessen()
sieben, _, _ = einlesen()
pruef(len(sieben) == 23, "nach einer kaputten Datei wird nicht neu gelesen")

print("=== Aufraeumen nur im Hauptfaden ===")
# Qt-Bedienelemente duerfen nur im Hauptfaden sterben. Pythons zyklischer
# Mülleinsammler springt aber dort an, wo gerade viel erzeugt wird - auch
# im Hintergrundlauf der Bildleiste. Loest er dort einen Ring mit einem
# Dialog auf, steht danach in Qts Widget-Liste ein Zeiger ins Leere, und
# das naechste Anwenden des Stilblatts stuerzt ohne Meldung ab.
quelle = open(pm.__file__, encoding='utf-8').read()
pruef("\nimport gc\n" in quelle, "gc ist eingebunden")
teil = quelle.split("    def _muell_einsammeln")[1].split("\n    def ")[0]
pruef("gc.disable()" in teil, "automatisches Einsammeln ist aus")
pruef("getattr(QtCore, 'PRUEFSTAND', False)" in teil,
      "im Pruefstand bleibt es an - dort laeuft keine Ereignisschleife, die aufraeumt")
import gc as _gc
pruef(_gc.isenabled(), "und genau das gilt hier gerade")
pruef("self._muell_takt" in teil and "timeout.connect(self._muell_runde_laufen)" in teil
      and ".start(" in teil, "ein Zeitgeber raeumt stattdessen im Hauptfaden auf")
fenster = quelle.split("class MainWindow")[1]
pruef("\n        self._muell_einsammeln()" in fenster,
      "wird beim Aufbau des Fensters eingeschaltet - und zwar nicht in einem "
      "try, das den Aufruf verschlucken koennte (dann waere es eingerueckt)")
pruef("STAND = 2" in quelle, "der Aufbau des Zwischenspeichers hat eine neue Kennziffer")
pruef('os.environ.get("PURELAPSE_OHNE_ZWISCHENSPEICHER")' in quelle,
      "der Notausgang ohne Zwischenspeicher ist da")
pruef("PURELAPSE_OHNE_NACHLADEN" not in quelle, "der Messschalter ist wieder draussen")
# Was aus dem Zwischenspeicher kommt, geht geprueft an Qt
pruef(quelle.count("kachel_gueltig(") >= 4, "jedes Bild wird vor dem QImage geprueft")
pruef(pm.kachel_gueltig(np.zeros((4, 5, 3), np.uint8)) is True, "gutes Bild")
pruef(pm.kachel_gueltig(np.zeros((4, 5), np.uint8)) is False, "zweidimensional: nein")
pruef(pm.kachel_gueltig(np.zeros((4, 5, 4), np.uint8)) is False, "vier Kanaele: nein")
pruef(pm.kachel_gueltig(np.zeros((4, 5, 3), np.float32)) is False, "falscher Typ: nein")
pruef(pm.kachel_gueltig(np.zeros((0, 5, 3), np.uint8)) is False, "leer: nein")
pruef(pm.kachel_gueltig(None) is False and pm.kachel_gueltig("x") is False,
      "nichts und Unsinn: nein")
pruef(pm.kachel_gueltig(np.zeros((4, 10, 3), np.uint8)[:, ::2]) is False,
      "nicht zusammenhaengend: nein")

print("=== Kacheln werden nicht verschachtelt gebaut ===")
fertig = quelle.split("    def _on_image_ready")[1].split("\n    def ")[0]
pruef("self._kachel_warte.append(" in fertig and "_kachel_bauen" not in fertig,
      "das Signal reiht nur ein, es baut nicht")
ab = quelle.split("    def _kacheln_abarbeiten")[1].split("\n    def ")[0]
pruef("_kachel_bauen" in ab and "_thema_laeuft" in ab,
      "gebaut wird aus dem Zeitgeber, und nicht waehrend das Stilblatt laeuft")
thema = quelle.split("    def _apply_theme")[1].split("\n    def ")[0]
pruef("self._thema_laeuft = True" in thema and "finally:" in thema,
      "die Markierung wird gesetzt und sicher wieder geloescht")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
