# -*- coding: utf-8 -*-
"""Die Seiten unter docs/ - was auf jeder einzelnen stehen muss.

Die Seiten entstehen teils von Hand, teils aus Bauskripten. Geht eine
davon neu durch den Bau, fehlt leicht etwas, das vorher da war - und
niemand merkt es, weil die Seite ja aussieht wie immer. Diese Reihe
haelt fest, was auf keiner Seite fehlen darf:

1. Die Besuchszaehlung (Cloudflare Web Analytics) mit dem richtigen
   Token - sonst zaehlt die Seite ins Leere.
2. Der Hinweis dazu in der Fusszeile - gezaehlt wird nur, was auch
   dasteht.
3. Kein zweiter Zaehler und keine fremden Zaehldienste.
"""
import os
import re
import sys
import glob

HIER = os.path.dirname(os.path.abspath(__file__))
WURZEL = os.path.dirname(HIER)
DOCS = os.path.join(WURZEL, "docs")

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

TOKEN = "bd684b72ac29472199ac880b170f3633"
BEACON = "static.cloudflareinsights.com/beacon.min.js"
# Englische Seiten heissen so; alles andere ist deutsch.
ENGLISCH = {"en.html", "guide.html", "versions.html"}
HINWEIS = {
    'de': "Besuche zählt Cloudflare Web Analytics",
    'en': "Visits are counted by Cloudflare Web Analytics",
}
# Was sonst noch mitzaehlt, soll auffallen - auch wenn es harmlos ist.
FREMDE = ("google-analytics.com", "googletagmanager.com", "matomo",
          "plausible.io", "umami", "statcounter", "hotjar", "clarity.ms")

seiten = sorted(glob.glob(os.path.join(DOCS, "*.html")))
pruef(len(seiten) >= 6, f"nur {len(seiten)} Seiten unter docs/ gefunden")

print("=== 1. Besuchszaehlung auf jeder Seite ===")
for pfad in seiten:
    name = os.path.basename(pfad)
    t = open(pfad, encoding='utf-8').read()
    sprache = 'en' if name in ENGLISCH else 'de'

    pruef(BEACON in t, f"{name}: die Besuchszaehlung fehlt")
    pruef(t.count(BEACON) == 1,
          f"{name}: die Besuchszaehlung steht {t.count(BEACON)}-mal drin")
    pruef(TOKEN in t, f"{name}: der Token der Besuchszaehlung fehlt oder "
                      "ist ein anderer")
    # Der Zaehler gehoert ans Ende, damit er den Seitenaufbau nicht aufhaelt.
    if BEACON in t and "</body>" in t:
        pruef(t.index(BEACON) > t.rindex("<footer"),
              f"{name}: die Besuchszaehlung steht vor der Fusszeile")

    pruef(HINWEIS[sprache] in t,
          f"{name}: in der Fusszeile fehlt der Hinweis auf die Zaehlung "
          f"({sprache})")
    pruef("ohne Cookies" in t or "no cookies" in t,
          f"{name}: der Hinweis sagt nicht, dass keine Cookies gesetzt werden")

print("=== 2. Keine weiteren Zaehldienste ===")
for pfad in seiten:
    name = os.path.basename(pfad)
    t = open(pfad, encoding='utf-8').read().lower()
    for dienst in FREMDE:
        pruef(dienst not in t, f"{name}: fremder Zaehldienst {dienst}")

print("=== 3. Der Token steht nur an einer Stelle im Projekt ===")
# Sonst wird er beim naechsten Wechsel irgendwo vergessen.
anderswo = []
for muster in ("*.py", "*.sh", "*.xml", "*.md"):
    for pfad in glob.glob(os.path.join(WURZEL, muster)):
        if TOKEN in open(pfad, encoding='utf-8', errors='ignore').read():
            anderswo.append(os.path.basename(pfad))
pruef(not anderswo,
      f"der Token steht ausserhalb der Seiten in: {', '.join(anderswo)}")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
