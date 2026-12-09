#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pruefungen fuer die AppStream-Beschreibung und die Startdatei.

Softwarezentren lesen diese beiden Dateien; stimmt darin etwas nicht,
faellt es erst im Zentrum oder bei der Flathub-Pruefung auf. Was sich
ohne appstreamcli feststellen laesst, steht hier. Laeuft ohne Qt.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

BASIS = os.environ.get("PURELAPSE_PROJEKT",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KENNUNG = "org.purelapse.Purelapse"
META = os.path.join(BASIS, f"{KENNUNG}.metainfo.xml")
START = os.path.join(BASIS, "appimage", f"{KENNUNG}.desktop")

ok_n = fail_n = 0
def pruef(b, text):
    global ok_n, fail_n
    if b:
        ok_n += 1
    else:
        fail_n += 1
        print(f"  FEHLER: {text}")

print("=== 1. Die Dateien sind da und lesbar ===")
pruef(os.path.exists(META), f"{KENNUNG}.metainfo.xml fehlt")
pruef(os.path.exists(START), f"appimage/{KENNUNG}.desktop fehlt")
if not (os.path.exists(META) and os.path.exists(START)):
    print(f"\n{ok_n} Pruefungen bestanden, {fail_n} fehlgeschlagen")
    sys.exit(1)
w = ET.parse(META).getroot()

print("=== 2. Pflichtangaben ===")
pruef(w.tag == "component" and w.get("type") == "desktop-application",
      f"falsche Wurzel: {w.tag}/{w.get('type')}")
for feld in ("id", "metadata_license", "project_license", "name", "summary",
             "description", "launchable", "content_rating"):
    pruef(w.find(feld) is not None, f"<{feld}> fehlt")
pruef(w.findtext("id") == KENNUNG, f"id ist {w.findtext('id')}")
# Die Kennung gehoert zu einer Domain, die dem Projekt gehoert - sonst
# weist Flathub sie zurueck.
pruef(w.findtext("id", "").startswith("org.purelapse."),
      "die Kennung passt nicht zu purelapse.org")

print("=== 3. Zusammenfassung ===")
# AppStream: eine Zeile, kein Punkt am Ende, hoechstens 35 Zeichen laut
# Empfehlung - Flathub prueft auf 35 und warnt daneben bei Satzzeichen.
for s in w.findall("summary"):
    text = (s.text or "").strip()
    sprache = s.get("{http://www.w3.org/XML/1998/namespace}lang", "en")
    pruef(text and "\n" not in text, f"Zusammenfassung ({sprache}) ist mehrzeilig")
    pruef(not text.endswith("."), f"Zusammenfassung ({sprache}) endet mit einem Punkt")
    pruef(not text.lower().startswith(("purelapse", "a ", "an ", "the ", "ein ", "eine ")),
          f"Zusammenfassung ({sprache}) beginnt mit dem Namen oder einem Artikel: {text!r}")

print("=== 4. Beschreibung nur mit erlaubten Elementen ===")
# AppStream laesst in <description> genau diese zu.
erlaubt = {"p", "ul", "ol", "li", "em", "code"}
for e in w.find("description").iter():
    if e is w.find("description"):
        continue
    pruef(e.tag in erlaubt, f"<{e.tag}> ist in der Beschreibung nicht erlaubt")
# Zu jedem englischen Absatz gehoert die deutsche Fassung
def ohne_sprache(eltern):
    return [e.tag for e in eltern if not e.get("{http://www.w3.org/XML/1998/namespace}lang")]
def mit_sprache(eltern, lang="de"):
    return [e.tag for e in eltern
            if e.get("{http://www.w3.org/XML/1998/namespace}lang") == lang]
kinder = list(w.find("description"))
pruef(ohne_sprache(kinder) == mit_sprache(kinder),
      f"deutsche Fassung unvollstaendig: {ohne_sprache(kinder)} gegen {mit_sprache(kinder)}")

print("=== 4b. Suchwoerter ===")
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
# Uebersetzt wird jedes Suchwort einzeln. Ein zweiter <keywords>-Block mit
# xml:lang laesst appstreamcli nicht durch (metainfo-localized-keywords-tag),
# und das faellt sonst erst beim Validieren auf.
bloecke = w.findall("keywords")
pruef(len(bloecke) <= 1, f"{len(bloecke)} <keywords>-Bloecke - es darf nur einer sein")
for b in bloecke:
    pruef(b.get(LANG) is None,
          "der <keywords>-Block trägt xml:lang - uebersetzt wird je <keyword>")
woerter = w.findall("keywords/keyword")
pruef(woerter, "keine Suchwoerter angegeben")
pruef(any(k.get(LANG) == "de" for k in woerter), "keine deutschen Suchwoerter")
pruef(any(k.get(LANG) is None for k in woerter), "keine englischen Suchwoerter")
for k in woerter:
    pruef((k.text or "").strip() and "\n" not in (k.text or ""),
          f"leeres oder mehrzeiliges Suchwort: {k.text!r}")
# Dieselbe Falle gibt es bei jeder Liste: nur <summary>, <p>, <li> und
# Verwandte duerfen mehrfach mit xml:lang stehen.
for tag in ("keywords", "categories", "screenshots", "releases", "url"):
    doppelt = [e for e in w.findall(tag) if e.get(LANG)]
    pruef(not doppelt, f"<{tag}> mit xml:lang ist nicht erlaubt")

print("=== 5. Bildschirmfotos ===")
bilder = w.findall("screenshots/screenshot")
pruef(bilder, "kein Bildschirmfoto angegeben")
pruef(sum(1 for b in bilder if b.get("type") == "default") == 1,
      "es muss genau ein Bildschirmfoto als 'default' gekennzeichnet sein")
for b in bilder:
    adressen = [(e.text or "").strip() for e in b.findall("image")]
    pruef(adressen, "Bildschirmfoto ohne Bild")
    for url in adressen:
        pruef(url.startswith("https://"), f"Bild ohne https-Adresse: {url!r}")
        # PNG oder JPEG - webp nimmt nicht jedes Softwarezentrum an
        pruef(url.lower().endswith((".png", ".jpg", ".jpeg")),
              f"Bildformat ungeeignet (PNG oder JPEG nötig): {url}")
    # Zu jedem Bild die Beschriftung, und zwar in beiden Sprachen
    sprachen = {e.get(LANG) for e in b.findall("image")}
    beschriftung = {e.get(LANG) for e in b.findall("caption")}
    pruef(None in beschriftung, f"Bildschirmfoto ohne englische Beschriftung: {adressen[:1]}")
    pruef("de" in beschriftung, f"Bildschirmfoto ohne deutsche Beschriftung: {adressen[:1]}")
    pruef(sprachen <= {None, "de"}, f"unerwartete Sprache am Bild: {sprachen}")
pruef(len(bilder) >= 3, f"nur {len(bilder)} Bildschirmfotos - drei sind das Mindeste")
# Die Dateien muessen wirklich im Projekt liegen, sonst zeigt das
# Softwarezentrum ein Loch.
import urllib.parse as _up
for b in bilder:
    for e in b.findall("image"):
        pfad = _up.urlparse((e.text or "").strip()).path.lstrip("/")
        ort = os.path.join(BASIS, "docs", pfad)
        pruef(os.path.exists(ort), f"Bilddatei fehlt im Projekt: docs/{pfad}")

print("=== 6. Adressen und Versionen ===")
arten = {u.get("type") for u in w.findall("url")}
for art in ("homepage", "bugtracker"):
    pruef(art in arten, f"Adresse vom Typ {art} fehlt")
for u in w.findall("url"):
    pruef((u.text or "").startswith("https://"), f"Adresse ohne https: {u.text!r}")
ausgaben = w.findall("releases/release")
pruef(ausgaben, "keine Version angegeben")
for r in ausgaben:
    pruef(re.fullmatch(r"\d+\.\d+(\.\d+)?", r.get("version") or ""),
          f"Versionsnummer ohne Anhaengsel nötig: {r.get('version')!r}")
    pruef(re.fullmatch(r"\d{4}-\d{2}-\d{2}", r.get("date") or ""),
          f"Datum nicht als JJJJ-MM-TT: {r.get('date')!r}")
# Die oberste Version muss die neueste sein
daten = [r.get("date") for r in ausgaben]
pruef(daten == sorted(daten, reverse=True), f"Versionen nicht nach Datum sortiert: {daten}")
# und zur Programmversion passen
quelle = open(os.path.join(BASIS, "purelapse_main.py"), encoding="utf-8").read()
version = re.search(r'^VERSION = "([^"]+)"', quelle, re.M).group(1)
kern = version.split("-")[0]
pruef(ausgaben[0].get("version") == kern,
      f"neueste Version {ausgaben[0].get('version')} passt nicht zu VERSION {version}")

print("=== 7. Startdatei ===")
d = open(START, encoding="utf-8").read()
felder = dict(z.split("=", 1) for z in d.splitlines() if "=" in z and not z.startswith("["))
pruef(d.startswith("[Desktop Entry]"), "die Startdatei beginnt nicht mit [Desktop Entry]")
for feld in ("Type", "Name", "Exec", "Icon", "Categories"):
    pruef(feld in felder, f"{feld} fehlt in der Startdatei")
pruef(felder.get("Type") == "Application", f"Type ist {felder.get('Type')}")
pruef(w.findtext("launchable") == os.path.basename(START),
      f"launchable zeigt auf {w.findtext('launchable')}, die Datei heißt "
      f"{os.path.basename(START)}")
# Das Symbol muss es wirklich geben
symbol = felder.get("Icon", "")
pruef("/" not in symbol and not symbol.endswith((".png", ".svg")),
      f"Icon muss ein Name ohne Pfad und Endung sein: {symbol!r}")
pruef(os.path.exists(os.path.join(BASIS, "appimage", symbol + ".png")),
      f"zu Icon={symbol} gibt es keine Datei appimage/{symbol}.png")
pruef(felder.get("Categories", "").endswith(";"),
      "Categories muss mit einem Semikolon enden")
# Die Rubriken der Startdatei und der Beschreibung muessen zueinander passen
aus_meta = {c.text for c in w.findall("categories/category")}
aus_start = {c for c in felder.get("Categories", "").split(";") if c}
pruef(aus_meta == aus_start, f"Rubriken weichen ab: {aus_meta} gegen {aus_start}")
# Regeln der Menue-Spezifikation, die desktop-file-validate anmahnt:
# "Video" und "Audio" verlangen zusaetzlich "AudioVideo", und mehr als
# eine Hauptrubrik laesst das Programm zweimal im Menue erscheinen.
HAUPT = {"AudioVideo", "Audio", "Video", "Development", "Education", "Game",
         "Graphics", "Network", "Office", "Science", "Settings", "System",
         "Utility"}
for rubriken, woher in ((aus_start, "Startdatei"), (aus_meta, "Beschreibung")):
    for r in ("Video", "Audio"):
        pruef(r not in rubriken or "AudioVideo" in rubriken,
              f"{woher}: '{r}' verlangt zusätzlich 'AudioVideo'")
    haupt = rubriken & HAUPT
    if "AudioVideo" in haupt:
        haupt -= {"Audio", "Video"}      # gehoeren als Paar zusammen
    pruef(len(haupt) == 1,
          f"{woher}: {len(haupt)} Hauptrubriken ({sorted(haupt)}) - mit mehr "
          "als einer steht Purelapse zweimal im Menue")

print("=== 8. Im AppImage-Bau verankert ===")
innen = os.path.join(BASIS, "appimage", "innen.sh")
if os.path.exists(innen):
    t = open(innen, encoding="utf-8").read()
    pruef(f"{KENNUNG}.metainfo.xml" in t, "innen.sh legt die Beschreibung nicht ins AppImage")
    pruef(f"{KENNUNG}.desktop" in t, "innen.sh nimmt die neue Startdatei nicht")
    pruef("purelapse.desktop /tmp/AppDir" not in t, "innen.sh nimmt noch die alte Startdatei")
else:
    print("  (appimage/innen.sh nicht vorhanden, übersprungen)")

print(f"\n{ok_n} Pruefungen bestanden, {fail_n} fehlgeschlagen")
sys.exit(1 if fail_n else 0)
