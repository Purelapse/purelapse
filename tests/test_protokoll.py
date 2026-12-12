# -*- coding: utf-8 -*-
"""
Das Protokoll jedes Laufs liegt als Datei neben dem Video.

Im Fenster steht es nur, solange Purelapse laeuft. Nach einem Lauf von
einer halben Stunde will man aber noch wissen, was passiert ist - und
bei einem Fehler soll man es weiterreichen koennen.
"""
import os, sys, io, datetime, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_main as pm


class _Fenster:
    """Nur so viel vom Hauptfenster, wie das Protokoll braucht."""
    _protokoll_sichern = pm.MainWindow._protokoll_sichern
    _protokoll_kuerzen = pm.MainWindow._protokoll_kuerzen

    def __init__(self, ordner):
        self.target_dir = ordner


print("=== 1. Schreiben ===")
o = os.path.join(ARBEIT, "protokoll")
shutil.rmtree(o, ignore_errors=True)
os.makedirs(o)
f = _Fenster(o)
wann = datetime.datetime(2026, 12, 12, 17, 54, 14)
f._protokoll_sichern(wann, "> Driftkorrektur: 95 von 95 Abgleichen")
f._protokoll_sichern(wann, "Zweite Zeile mit Umlauten: größte Berichtigung")

pfad = pm.pl_datei(o, pm.LAUF_PROTOKOLL)
pruef(os.path.exists(pfad), f"die Protokolldatei entsteht nicht: {pfad}")
inhalt = io.open(pfad, encoding="utf-8").read()
pruef("12.12. 17:54:14  > Driftkorrektur: 95 von 95 Abgleichen" in inhalt,
      f"die Zeile steht nicht mit Zeitstempel drin:\n{inhalt}")
pruef("größte Berichtigung" in inhalt, "Umlaute ueberleben das Schreiben nicht")
pruef(inhalt.count("\n") == 2, f"es sind nicht zwei Zeilen: {inhalt!r}")
pruef(pm.PL_ORDNER in pfad,
      "das Protokoll gehoert in den Purelapse-Ordner, neben das Video")

# Mehrzeilige Meldungen - etwa der fertige Pfad - bekommen jede Zeile
# ihren Zeitstempel, sonst laesst sich spaeter nichts zuordnen.
f._protokoll_sichern(wann, "Zeile A\nZeile B\nZeile C")
inhalt = io.open(pfad, encoding="utf-8").read()
pruef(inhalt.count("12.12. 17:54:14") == 5,
      f"nicht jede Zeile hat einen Zeitstempel: {inhalt.count('12.12. 17:54:14')}")

print("\n=== 2. Nichts davon darf stoeren ===")
# Ohne Ordner, mit falschem Ordner, bei einer Schreibsperre: immer still.
_Fenster("")._protokoll_sichern(wann, "x")
_Fenster("/gibt/es/nicht")._protokoll_sichern(wann, "x")
pruef(True, "ohne gueltigen Ordner darf nichts fliegen")
gesperrt = os.path.join(ARBEIT, "gesperrt")
shutil.rmtree(gesperrt, ignore_errors=True)
os.makedirs(gesperrt)
try:
    os.chmod(gesperrt, 0o500)
    _Fenster(gesperrt)._protokoll_sichern(wann, "x")
    pruef(True, "eine Schreibsperre darf keinen Fehler ausloesen")
finally:
    os.chmod(gesperrt, 0o700)
    shutil.rmtree(gesperrt, ignore_errors=True)

print("\n=== 3. Kuerzen ===")
lang = os.path.join(o, "lang.log")
with io.open(lang, "w", encoding="utf-8") as fh:
    for i in range(1000):
        fh.write(f"Zeile {i}\n")
pm.MainWindow._protokoll_kuerzen(lang)
nach = io.open(lang, encoding="utf-8").read().splitlines()
pruef(nach[0].startswith("--- gekürzt am"),
      f"der Hinweis aufs Kuerzen fehlt: {nach[0]!r}")
pruef("500 ältere Zeilen entfernt" in nach[0],
      f"die Zahl der entfernten Zeilen stimmt nicht: {nach[0]!r}")
pruef(nach[1] == "Zeile 500", f"es bleibt die falsche Haelfte: {nach[1]!r}")
pruef(nach[-1] == "Zeile 999", "das Ende muss stehen bleiben")
pruef(len(nach) == 501, f"falsche Zeilenzahl nach dem Kuerzen: {len(nach)}")

print("\n=== 4. Der Knopf 'Zurücksetzen' raeumt es mit weg ===")
pruef(pm.LAUF_PROTOKOLL in pm.PROTOKOLLE,
      "das Laufprotokoll steht nicht in PROTOKOLLE - der Knopf findet es nicht")
pruef(pm.LAUF_PROTOKOLL.endswith(".log"),
      "unter 'Protokolle und Messdaten (CSV, LOG)' gehoert eine .log-Datei")
quelle = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
pruef("for name in PROTOKOLLE:" in quelle,
      "der Zuruecksetzen-Dialog geht PROTOKOLLE nicht durch")
pruef("self._protokoll_sichern(wann, msg)" in quelle,
      "das Protokoll wird nirgends mitgeschrieben")

print("\n=== 5. Was nur in die Datei gehoert ===")
# Die Marken der Driftkorrektur sind bei einer langen Serie hundert
# Zeilen. Im Fenster waeren sie Laerm; beim Nachsehen, warum der Anker
# an einer Stelle gewandert ist, sind sie genau das, was man braucht.
pruef(isinstance(getattr(pm.Worker, 'nur_datei', None),
                 type(pm.Worker.log)),
      "dem Arbeiter fehlt der Weg, der nur in die Datei geht")
quelle = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
pruef("self.worker.nur_datei.connect(self._on_log_datei)" in quelle,
      "das Signal ist angelegt, aber nirgends angeschlossen")
pruef("def _on_log_datei" in quelle, "der Empfaenger fehlt")
kern = quelle.split("def _on_log_datei")[1].split("\n    def ")[0]
pruef("_protokoll_sichern" in kern and "_log_schreiben" not in kern,
      "was nur in die Datei soll, darf nicht im Fenster landen")

o5 = os.path.join(ARBEIT, "nurdatei")
shutil.rmtree(o5, ignore_errors=True)
os.makedirs(o5)


class _Fenster2(_Fenster):
    _on_log_datei = pm.MainWindow._on_log_datei


f5 = _Fenster2(o5)
f5._on_log_datei("Zeile eins\nZeile zwei")
inhalt5 = io.open(pm.pl_datei(o5, pm.LAUF_PROTOKOLL), encoding="utf-8").read()
pruef("Zeile eins" in inhalt5 and "Zeile zwei" in inhalt5,
      f"die Meldung steht nicht in der Datei: {inhalt5!r}")
pruef(inhalt5.count("\n") == 2, f"es sind nicht zwei Zeilen: {inhalt5!r}")


print("\n=== 6. Die Marken der Driftkorrektur ===")


class _Arbeiter:
    """Nur so viel vom Arbeiter, wie die Markenliste braucht."""
    _marken_protokollieren = pm.Worker._marken_protokollieren

    def __init__(self, lang='de'):
        self.p = {'lang': lang}
        self.zeilen = []
        self.nur_datei = type("S", (), {"emit": self.zeilen.append})()

    def _t(self, de, en):
        return en if self.p.get('lang') == 'en' else de


a6 = _Arbeiter()
a6._marken_protokollieren({})
a6._marken_protokollieren({'marken': []})
pruef(a6.zeilen == [], "ohne Marken darf nichts geschrieben werden")

a6._marken_protokollieren({
    'marken': [(15, 'erstes', 0.31, -0.08),
               (30, 'letzter', -1.25, 0.44),
               (45, 'erstes', 4.60, 0.02)],
    'sprung_roh': 5.85})
pruef(len(a6.zeilen) == 1, f"es muss ein Block sein, nicht drei: {len(a6.zeilen)}")
zeilen = a6.zeilen[0].splitlines()
pruef(len(zeilen) == 5,
      f"Kopf, drei Marken und der groesste Unterschied: {len(zeilen)}")
pruef("Driftkorrektur" in zeilen[0] and "Bildpunkte" in zeilen[0],
      f"der Kopf sagt nicht, was da steht: {zeilen[0]}")
pruef("15" in zeilen[1] and "erstes Bild" in zeilen[1]
      and "+0.31" in zeilen[1] and "-0.08" in zeilen[1],
      f"die erste Marke steht nicht vollstaendig da: {zeilen[1]!r}")
pruef("letzter Abgleich" in zeilen[2],
      f"die zweite Rueckfallstufe wird nicht benannt: {zeilen[2]!r}")
pruef("5.85" in zeilen[4],
      f"der groesste Unterschied zwischen zwei Marken fehlt: {zeilen[4]!r}")
# Englisch muss ebenso gehen - und darf keine deutschen Reste enthalten.
a7 = _Arbeiter('en')
a7._marken_protokollieren({'marken': [(15, 'erstes', 0.3, 0.0)]})
pruef("first frame" in a7.zeilen[0] and "erstes Bild" not in a7.zeilen[0],
      f"die englische Fassung stimmt nicht: {a7.zeilen[0]!r}")

# Und der ganze Weg: Was hyperlapse_spur meldet, muss sich so
# ausgeben lassen, ohne dass ein Feld fehlt.
roh = [[-0.01 * i, 0.0, 0.0] for i in range(200)]
marken = [(i, (0.01 * i, 0.0)) for i in range(15, 200, 15)]
_v, _gr, info = pm.spur_abgleichen([list(z) for z in roh], marken, 1.0)
for feld in ('ausreisser', 'gebremst', 'gebremst_bilder', 'gebremst_faktor',
             'sprung_roh'):
    pruef(feld in info, f"der Bericht hat kein Feld '{feld}': {info}")
a8 = _Arbeiter()
bericht = dict(info)
bericht['marken'] = [(15, 'erstes', 0.1, 0.0)]
a8._marken_protokollieren(bericht)
pruef(len(a8.zeilen) == 1 and "15" in a8.zeilen[0],
      "der Bericht aus hyperlapse_spur laesst sich nicht ausgeben")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
