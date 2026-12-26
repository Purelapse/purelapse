# -*- coding: utf-8 -*-
"""
Der Messbereich (ROI) muss sich auch wieder aufheben lassen.

Er liess sich setzen, aber nicht loswerden: Im Fenster standen nur OK
und Abbrechen, und der Hinweis versprach "Abbrechen = kein Rahmen" -
was nicht stimmte, denn der Aufrufer schaut nur auf OK, und so blieb
der alte Rahmen stehen. Der einzige Weg hinaus war einer, den niemand
findet: Fenster oeffnen, nichts ziehen, OK druecken.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

quelle = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           "purelapse_main.py"), encoding="utf-8").read()
roi = quelle.split("class ROIDialog")[1].split("\nclass ")[0]

# --- der Knopf ---------------------------------------------------------
pruef("Ohne Messbereich" in roi, "deutscher Knopf zum Aufheben")
pruef("No measuring area" in roi, "englischer Knopf zum Aufheben")
pruef("DestructiveRole" in roi,
      "der Knopf steht abgesetzt, nicht neben OK")
pruef("_ohne_messbereich" in roi, "der Knopf haengt an einer eigenen Methode")

# --- was die Methode tut ----------------------------------------------
m = roi.split("def _ohne_messbereich")[1].split("\n    def ")[0]
pruef("self.roi_rel = None" in m, "sie loescht den Messbereich")
pruef("self.accept()" in m,
      "und schliesst mit OK - sonst merkt der Aufrufer nichts davon")

# --- der falsche Hinweis ist weg --------------------------------------
pruef("Abbrechen = kein Rahmen" not in roi, "der falsche deutsche Hinweis ist weg")
pruef("Cancel = no frame" not in roi, "der falsche englische Hinweis ist weg")
pruef("Abbrechen lässt alles" in roi, "jetzt steht da, was Abbrechen wirklich tut")
pruef("setWordWrap" in roi, "der laengere Hinweis bricht um")

# --- der Knopf im Hauptfenster sagt es auch ---------------------------
pruef("Klick = neu" not in quelle,
      "der alte Text liess offen, dass man den Bereich auch loswird")
pruef("Klick = ändern oder aufheben" in quelle, "der neue Text sagt es")
texte = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                          "purelapse_texte.py"), encoding="utf-8").read()
pruef("Klick = ändern oder aufheben" in texte and "click to change or clear" in texte,
      "die englische Uebersetzung ist nachgezogen")
pruef("click to redo" not in texte, "die alte Uebersetzung ist weg")

# --- der Weg ohne Rahmen muss weiter gehen ----------------------------
auf = quelle.split("def _select_roi")[1].split("\n    def ")[0]
pruef("self.roi_rel = None" in auf,
      "ein zu kleiner oder fehlender Rahmen hebt den Messbereich weiter auf")
pruef("dlg.roi_rel and dlg.roi_rel[2] > 0.05" in auf,
      "winzige Rahmen gelten weiterhin nicht als Messbereich")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
