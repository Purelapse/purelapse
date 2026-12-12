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
import io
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

print("=== 4. Der Hinweis oben nennt die aktuelle Version ===")
# Oben auf der Startseite sitzt ein Knopf "Neu in 2.51" mit den drei
# wichtigsten Neuerungen und einem Verweis auf die Versionsseite. Der
# traegt keine volle Versionsnummer und faellt beim Veroeffentlichen
# deshalb leicht durchs Raster - genau das ist beim RC passiert.
quelle = open(os.path.join(WURZEL, "purelapse_main.py"), encoding='utf-8').read()
m = re.search(r'^VERSION = "([^"]+)"', quelle, re.M)
pruef(m is not None, "in purelapse_main.py steht keine Versionsnummer")
if m:
    voll = m.group(1)                       # 2.51.0-rc.1
    kern = voll.split("-")[0]               # 2.51.0
    kurz = ".".join(kern.split(".")[:2])    # 2.51
    anker = "v" + kern.replace(".", "-")    # v2-51-0
    for seite, verseite, wort in (("index.html", "versionen.html", "Neu in"),
                                  ("en.html", "versions.html", "New in")):
        t = open(os.path.join(DOCS, seite), encoding='utf-8').read()
        k = re.search(r"<b>" + wort + r" ([0-9.]+)</b>", t)
        pruef(k is not None, f"{seite}: der Hinweis \"{wort} ...\" fehlt")
        if k:
            pruef(k.group(1) == kurz,
                  f"{seite}: der Hinweis nennt {k.group(1)}, aktuell ist {kurz}")
        pruef(f'href="{verseite}#{anker}"' in t,
              f"{seite}: der Hinweis verweist nicht auf {verseite}#{anker}")
        ziel = open(os.path.join(DOCS, verseite), encoding='utf-8').read()
        pruef(f'id="{anker}"' in ziel,
              f"{verseite}: es gibt keinen Abschnitt mit id=\"{anker}\"")
        # Die Download-Verweise muessen dieselbe Version meinen
        pruef(f"/v{voll}/" in t,
              f"{seite}: die Download-Verweise zeigen nicht auf v{voll}")
        # Und der Technik-Teil sagt, welche Fassung er beschreibt. Diese
        # Zahl stand lange auf 2.42, waehrend der Text laengst weiter war.
        k2 = re.search(r"(?:von|of) Purelapse ([0-9.]+):", t)
        pruef(k2 is not None, f"{seite}: der Technik-Teil nennt keine Version")
        if k2:
            pruef(k2.group(1) == kurz,
                  f"{seite}: der Technik-Teil beschreibt {k2.group(1)}, "
                  f"aktuell ist {kurz}")

print("=== 5. Alle Engines stehen auf der Karte ===")
# Die Weltkarte liess Lightroom und RapidRAW aus - wer damit entwickelt,
# fand sich in der Auswahl nicht wieder.
karte = open(os.path.join(DOCS, "assets", "karte.js"), encoding='utf-8').read()
for kuerzel in ("art", "rt", "dt", "lr", "rr", "jpg", "andere"):
    pruef(f"{kuerzel}:" in karte, f"karte.js kennt die Engine {kuerzel} nicht")
for seite, worte in (("index.html", ("ART", "RawTherapee", "darktable",
                                     "Lightroom", "RapidRAW", "JPG", "Andere")),
                     ("en.html", ("ART", "RawTherapee", "darktable",
                                  "Lightroom", "RapidRAW", "JPG", "Other"))):
    t = open(os.path.join(DOCS, seite), encoding='utf-8').read()
    for w in worte:
        pruef(f">{w}</span>" in t, f"{seite}: {w} fehlt in der Karte")
    for kuerzel in ("art", "rt", "dt", "lr", "rr", "jpg", "andere"):
        pruef(f'value="{kuerzel}"' in t,
              f"{seite}: die Engine {kuerzel} laesst sich nicht auswaehlen")

print("\n=== Aufrufe aus dem Programm ===")
# Die Links im Info-Fenster tragen "?von=app", damit in der
# Besuchszaehlung zu sehen ist, wie oft die Anleitung aus Purelapse
# heraus geoeffnet wird. Kein Erkennungsmerkmal, fuer jeden gleich.
quelle = io.open(os.path.join(WURZEL, "purelapse_main.py"),
                 encoding="utf-8").read()
info = quelle.split("def info_html")[1].split("\ndef ")[0]
pruef('aus_app = "?von=app"' in info,
      "die Links aus dem Programm sind nicht gekennzeichnet")
for name in ("seite", "anleitung", "versionen"):
    pruef(f"{name} = " in info and info.split(f"{name} = ")[1].split("\n")[0:3],
          f"Link {name} fehlt")
pruef(info.count("+ aus_app") == 3,
      "nicht alle drei Links tragen die Kennzeichnung")
pruef("uuid" not in info.lower() and "random" not in info.lower(),
      "an den Links darf nichts haengen, woran sich jemand wiedererkennen laesst")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
