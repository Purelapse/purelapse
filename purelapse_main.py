#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
"""
PURELAPSE - GUI (Linux)
================================
Grafische Oberfläche für den JPG-, ART/RawTherapee- und Darktable-RAW-
Zeitraffer-Workflow.
Features: ROI, Export, Astro-Clean, Visueller 16:9 Keyframe-Crop, Sonnenstand.
"""
import sys
# --- Einzeldatei-Build (PyInstaller): Der Starter setzt LD_LIBRARY_PATH auf die
# mitgelieferten Bibliotheken. Externe Programme (ffmpeg, darktable-cli,
# rawtherapee-cli, ART-cli) duerfen das NICHT erben, sonst laden sie falsche
# Bibliotheken. Fuer den eigenen Prozess ist die Variable ab hier egal.
if getattr(sys, "frozen", False):
    _ld_orig = os.environ.get("LD_LIBRARY_PATH_ORIG")
    if _ld_orig:
        os.environ["LD_LIBRARY_PATH"] = _ld_orig
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)
from PyQt5 import QtCore, QtGui, QtWidgets
# --- FIX: App zwingend als Allererstes starten ---
if not QtWidgets.QApplication.instance():
    app_instance = QtWidgets.QApplication(sys.argv)
else:
    app_instance = QtWidgets.QApplication.instance()
# ------------------------------------------------
import glob
import math
import time
import subprocess
import shutil
import tempfile
import collections
import multiprocessing
import concurrent.futures
from collections import deque
import json
import sqlite3
import gc
import hashlib
import threading
import contextlib
import functools
import re
import html
import datetime
import cv2
import numpy as np
import rawpy
from scipy.ndimage import gaussian_filter1d, median_filter
import exifread
import pyqtgraph as pg
# pyqtgraph zeichnet ohne Antialiasing, dadurch bekommen schraege Linien
# sichtbare Treppenstufen. Fuer die paar tausend Punkte hier ist der
# Aufwand unerheblich.
pg.setConfigOptions(antialias=True)

# Engine-Logik (ART / RawTherapee / Darktable) kommt aus einem eigenen
# Modul - purelapse_engines.py muss im selben Ordner liegen wie diese Datei.
from purelapse_engines import *
from purelapse_texte import *
from purelapse_design import *
from purelapse_design import _rgb
import purelapse_design as design

# === VERSIONSNUMMER ===
# "-beta": oeffentliche Testversion. Fuer die erste stabile Ausgabe das
# Anhaengsel entfernen (siehe CHANGELOG.md).
VERSION = "2.52.0"
# ======================

# Wo nachgesehen wird, ob es etwas Neueres gibt. Die GitHub-API gibt die
# Veroeffentlichungen als JSON zurueck; ohne Anmeldung sind sechzig
# Abfragen in der Stunde je Anschluss erlaubt, und Purelapse sieht
# hoechstens einmal am Tag nach.
#
# Nicht ".../releases/latest": Das laesst Vorabfassungen aus und
# antwortet mit 404, solange es ueberhaupt nur Vorabfassungen gibt -
# derzeit ist das bei Purelapse so. Also die Liste holen und selbst
# entscheiden, welche die neueste ist.
GITHUB_RELEASES = ("https://api.github.com/repos/purelapse/purelapse"
                   "/releases?per_page=12")
UPDATE_ABSTAND = 24 * 3600      # Sekunden zwischen zwei Nachfragen
UPDATE_TIMEOUT = 8              # so lange wird auf GitHub gewartet

# Startbild und Endbild je Ordner: was davor und danach liegt, bleibt im
# ganzen Arbeitsgang aussen vor. Steht in der Konfiguration ('bereiche').


def lade_bereiche():
    d = konfig_lesen('bereiche', standard={})
    return d if isinstance(d, dict) else {}


def speichere_bereich(ordner, start, ende):
    d = lade_bereiche()
    if start or ende:
        d[ordner] = [start or "", ende or ""]
    else:
        d.pop(ordner, None)
    konfig_setzen('bereiche', d)


def bild_name(pfad, wurzel=None):
    """Der Name eines Bildes, wie ihn die Bildleiste zeigt und merkt: mit
    Unterordnern der Weg ab dem gewaehlten Ordner, sonst der Dateiname."""
    name = str(pfad)
    wurzel = STAMM_WURZEL if wurzel is None else wurzel
    if wurzel and os.path.isabs(name):
        try:
            rel = os.path.relpath(name, wurzel)
            if not rel.startswith(".."):
                return rel.replace(os.sep, "/")
        except ValueError:
            pass
    return os.path.basename(name)


def bereich_anwenden(files, start_name, end_name):
    """
    Schneidet eine Dateiliste auf Startbild bis Endbild zu.
    Rueckgabe: (Liste, erster Index, letzter Index). Ein unbekannter Name
    oder ein verdrehter Bereich gilt als "keine Einschraenkung".
    """
    n = len(files)
    if n == 0:
        return [], 0, -1
    namen = [bild_name(f) for f in files]
    a = namen.index(start_name) if start_name in namen else 0
    b = namen.index(end_name) if end_name in namen else n - 1
    if a > b:
        a, b = 0, n - 1
    return list(files[a:b + 1]), a, b


# ==========================================================================
#  EINSTELLUNGEN JE ORDNER: Entflackern an/aus, Nacht entfernen
#
#  Beides gehoert zur Aufnahme, nicht zum Programm: ein 24-Stunden-Zeitraffer
#  will die Nacht los sein, der Sonnenuntergang daneben nicht.
# ==========================================================================
# Welche Masken je Engine gefuehrt werden (Schalter, Statuszeile, Protokoll)
MASKEN_ARTEN = {
    'rr': ("radiale und lineare Masken, Rechtecke und Pfade",
           "radial and linear masks, rectangles and paths"),
    'rt': ("Spots der lokalen Anpassungen und der Verlaufsfilter",
           "spots of the local adjustments and the graduated filter"),
    'art': ("Bereichsmasken: Rechteck, Verlauf und Polygon",
            "area masks: rectangle, gradient and polygon"),
    'dt': ("gezeichnete Formen: Kreis, Ellipse, Verlauf und Pfad",
           "drawn shapes: circle, ellipse, gradient and path"),
    'lr': ("–", "–"),
}


def bild_masse(pfad):
    """(Breite, Hoehe) eines RAWs, wie es entwickelt herauskommt (Hochformat
    gedreht); None, wenn es sich nicht lesen laesst."""
    try:
        with rawpy.imread(pfad) as raw:
            w, h = int(raw.sizes.width), int(raw.sizes.height)
            if getattr(raw.sizes, 'flip', 0) in (5, 6):
                w, h = h, w
            return (w, h) if w > 0 and h > 0 else None
    except Exception:
        return None


def ordner_optionen(ordner):
    """{'entflackern': bool, 'nacht': Grenze in EV oder None,
    'masken': 'aus' | 'gerade' | 'bogen', 'unterordner': bool}
    fuer einen Ordner."""
    alle = konfig_lesen('ordner_optionen', standard={})
    d = alle.get(ordner) if isinstance(alle, dict) else None
    d = d if isinstance(d, dict) else {}
    nacht = d.get('nacht')
    try:
        nacht = None if nacht is None else float(nacht)
    except (TypeError, ValueError):
        nacht = None
    masken = d.get('masken', 'aus')
    return {'entflackern': bool(d.get('entflackern', True)), 'nacht': nacht,
            'masken': masken if masken in MASKEN_MODI else 'aus',
            'unterordner': bool(d.get('unterordner', False))}


def ordner_optionen_setzen(ordner, entflackern=True, nacht=None, masken='aus',
                           unterordner=False):
    """Merkt sich die Einstellungen; Standardwerte werden nicht gespeichert."""
    if not ordner:
        return
    alle = konfig_lesen('ordner_optionen', standard={})
    alle = dict(alle) if isinstance(alle, dict) else {}
    masken = masken if masken in MASKEN_MODI else 'aus'
    if entflackern and nacht is None and masken == 'aus' and not unterordner:
        alle.pop(ordner, None)
    else:
        alle[ordner] = {'entflackern': bool(entflackern),
                        'nacht': None if nacht is None else round(float(nacht), 2)}
        if masken != 'aus':
            alle[ordner]['masken'] = masken
        if unterordner:
            alle[ordner]['unterordner'] = True
    konfig_setzen('ordner_optionen', alle)


def modus_lesen(target_dir):
    """Lief Pass 1 mit Entflackern? Ohne Vermerk: ja (Laeufe vor 2.45)."""
    try:
        with open(pl_datei(target_dir, MODUS_DB), encoding="utf-8") as f:
            return bool(json.load(f).get('entflackern', True))
    except (OSError, ValueError, AttributeError):
        return True


def modus_schreiben(target_dir, entflackern):
    datei_atomar(pl_datei(target_dir, MODUS_DB, anlegen=True),
                 json.dumps({'entflackern': bool(entflackern)}))


# --------------------------------------------------------------------------
#  Nacht entfernen
#
#  Gemessen wird die Helligkeit der SZENE, nicht die des Bildes: eine Kamera
#  mit Belichtungsautomatik belichtet nachts so lange, dass das Bild kaum
#  dunkler aussieht. Szene = Bildhelligkeit x Belichtung, in Blenden:
#      log2(Bildhelligkeit linear) + EV100 aus Zeit, Blende und ISO.
#  Null ist das Tageslicht der Serie (95. Perzentil); die Nacht liegt zehn
#  und mehr Blenden darunter, die Daemmerung dazwischen.
#
#  Damit in der Daemmerung keine einzelnen Bilder hin und her kippen, wird
#  die Kurve vorher ueber einige Bilder geglaettet, und kurze Inseln - ein
#  paar helle Bilder mitten in der Nacht (Scheinwerfer), ein paar dunkle am
#  Tag (Wolke) - gehen in ihrer Umgebung auf. Im Video gibt es dann genau
#  einen Schnitt je Nacht.
# --------------------------------------------------------------------------
NACHT_STANDARD = -7.0           # Grenze in Blenden unter Tageslicht
NACHT_BEREICH = (-14.0, -1.0)   # was der Regler anbietet
NACHT_GLAETTEN = 9              # Bilder im gleitenden Median
NACHT_INSEL = 6                 # kuerzere Strecken gehen in der Umgebung auf


def szenen_helligkeit(luma, ev):
    """
    Relative Helligkeit der Szene je Bild, in Blenden; 0 = Tageslicht.

    luma  mittlerer Tonwert des Vorschaubildes, 0..255 (sRGB)
    ev    EV100 aus den EXIF-Daten; fehlt er (nan), wird er aus den
          Nachbarn ergaenzt - ohne jeden EXIF-Wert zaehlt nur das Bild
    """
    lum = np.asarray(luma, dtype=np.float64)
    n = lum.size
    if n == 0:
        return np.zeros(0)
    x = np.clip(lum / 255.0, 0.0, 1.0)
    linear = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    s = np.log2(np.maximum(linear, 2.0 ** -16))
    e = np.full(n, np.nan)
    roh = np.asarray(list(ev)[:n], dtype=np.float64) if ev is not None else np.zeros(0)
    e[:roh.size] = roh
    gut = np.isfinite(e)
    if gut.any():
        if not gut.all():
            idx = np.arange(n)
            e = np.interp(idx, idx[gut], e[gut])
        s = s + e
    return s - float(np.percentile(s, 95))


def _kurze_strecken(maske, wert, laenge):
    """Strecken mit dem Wert 'wert', kuerzer als 'laenge', umkehren."""
    m = np.asarray(maske, dtype=bool).copy()
    n = m.size
    i = 0
    while i < n:
        if m[i] != wert:
            i += 1
            continue
        j = i
        while j < n and m[j] == wert:
            j += 1
        # Eine Strecke am Rand der Serie hat nur einen Nachbarn; auch sie
        # geht auf, sonst begaenne das Video mit drei Nachtbildern.
        if j - i < laenge and not (i == 0 and j == n):
            m[i:j] = not wert
        i = j
    return m


def nacht_maske(szene, grenze, glaetten=NACHT_GLAETTEN, insel=NACHT_INSEL):
    """True fuer jedes Bild, das als Nacht aus dem Video faellt."""
    s = np.asarray(szene, dtype=np.float64)
    if s.size == 0 or grenze is None:
        return np.zeros(s.size, dtype=bool)
    if s.size >= 3 and glaetten > 1:
        s = median_filter(s, size=min(int(glaetten), s.size), mode='nearest')
    dunkel = s < float(grenze)
    dunkel = _kurze_strecken(dunkel, True, insel)     # Wolke am Tag bleibt drin
    dunkel = _kurze_strecken(dunkel, False, insel)    # Scheinwerfer bei Nacht faellt
    return dunkel


def nacht_strecken(maske):
    """[(erstes, letztes)] der zusammenhaengenden Nachtstrecken."""
    m = np.asarray(maske, dtype=bool)
    out, i, n = [], 0, m.size
    while i < n:
        if not m[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and m[j + 1]:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


# --------------------------------------------------------------------------
#  KENNUNG EINES BILDES
#
#  Purelapse spricht jedes Bild ueber eine Kennung an: sie verbindet RAW,
#  Begleitdatei, Zwischenbild, Kachel, Keyframe, Nacht und Messwert. Solange
#  alle Bilder in einem Ordner liegen, ist das der Dateiname ohne Endung.
#
#  Werden Unterordner einbezogen, reicht der Name nicht mehr: Kameras
#  nummerieren in jedem Ordner von vorne, und zwei DSC_0001 waeren dann ein
#  und dasselbe Bild. Dann ist die Kennung der Weg ab dem gewaehlten Ordner
#  ("100/DSC_0001"), und die entwickelten Zwischenbilder liegen in genauso
#  benannten Unterordnern. Welcher Ordner die Wurzel ist, steht in
#  STAMM_WURZEL - gesetzt beim Oeffnen des Ordners und zu Beginn eines
#  Laufs, so wie die eingestellte Engine (set_engine).
# --------------------------------------------------------------------------
STAMM_WURZEL = None


def stamm_wurzel_setzen(ordner):
    """Setzt die Wurzel der Kennungen (None: nur Dateinamen)."""
    global STAMM_WURZEL
    STAMM_WURZEL = os.path.abspath(ordner) if ordner else None


def nur_name(pfad):
    """Dateiname ohne Ordner und Endung - fuer flache Ablagen (etwa den
    Arbeitsordner der Bildleiste), die nie Unterordner haben."""
    return os.path.splitext(os.path.basename(str(pfad)))[0]


def datei_stamm(pfad, wurzel=None):
    """
    Die Kennung eines Bildes (siehe oben): ohne Unterordner der Dateiname
    ohne Endung, mit Unterordnern der Weg ab der Wurzel.

    wurzel: ausdruecklich ein anderer Bezugsordner - etwa der Ordner der
    Zwischenbilder, wenn die Kennung eines entwickelten Bildes gesucht ist.
    False heisst: nur der Dateiname.
    """
    name = os.path.splitext(str(pfad))[0]
    wurzel = STAMM_WURZEL if wurzel is None else wurzel
    if not wurzel:
        return os.path.basename(name)
    if not os.path.isabs(name):
        # Schon ein Weg ab der Wurzel (etwa der Name einer Kachel)
        return name.replace(os.sep, "/")
    try:
        rel = os.path.relpath(name, wurzel)
    except ValueError:                      # anderes Laufwerk unter Windows
        return os.path.basename(name)
    if rel.startswith(".."):
        return os.path.basename(name)
    return rel.replace(os.sep, "/")


def kennung_datei(ordner, kennung, endung):
    """Der Weg zu einer Datei mit dieser Kennung - mit Unterordner, wenn
    die Kennung einen nennt. Legt den Unterordner bei Bedarf an."""
    pfad = os.path.join(ordner, *kennung.split("/")) + endung
    unter = os.path.dirname(pfad)
    if unter and unter != ordner:
        os.makedirs(unter, exist_ok=True)
    return pfad


def ohne_nacht(files, auslassen):
    """Die Dateien ohne die als Nacht markierten (nach Dateistamm)."""
    weg = set(auslassen or ())
    if not weg:
        return list(files)
    return [f for f in files if datei_stamm(f) not in weg]


NACHT_SAUM = 12          # Bilder je Nachtrand, die noch mitlaufen


def dateien_fuer_messung(files, auslassen, saum=NACHT_SAUM, behalten=None):
    """
    Die Bilder, die gemessen und entwickelt werden muessen.

    Was als Nacht aus dem Video faellt, braucht auch keine Messung und
    keine Entwicklung - bei einer langen Nacht ist das der groesste Teil
    der Serie. Nur ein Saum von 'saum' Bildern an jedem Rand einer
    Nachtstrecke laeuft mit: an ihm haengt die geglaettete Zielkurve in
    der Daemmerung, sonst knickte sie am Schnitt ab. Keyframes bleiben
    immer drin ('behalten': Dateistaemme).
    """
    weg = set(auslassen or ())
    if not weg:
        return list(files)
    maske = np.array([datei_stamm(f) in weg for f in files], dtype=bool)
    noetig = ~maske
    saum = max(0, int(saum))
    for a, b in nacht_strecken(maske):
        if saum:
            noetig[a:min(b + 1, a + saum)] = True
            noetig[max(a, b - saum + 1):b + 1] = True
    for stamm in (behalten or ()):
        for i, f in enumerate(files):
            if datei_stamm(f) == stamm:
                noetig[i] = True
    return [f for f, k in zip(files, noetig) if k]

# ==========================================================================
#  RAW-FORMATE
#
#  Von rawpy/libraw unterstuetzte RAW-Endungen, die Purelapse als "RAW"
#  behandelt. An EINER Stelle gepflegt statt an mehreren endswith()-Tupeln.
# ==========================================================================
RAW_EXTS = ('.nef', '.cr2', '.cr3', '.dng', '.arw', '.raf', '.orf', '.rw2', '.pef', '.srw')

def is_raw_file(path):
    return path.lower().endswith(RAW_EXTS)

def ohne_doppelte(pfade):
    """
    Sortierte Dateiliste, jede Datei einmal.

    Gesucht wird je Endung klein und gross (*.nef und *.NEF). Unter Linux
    sind das verschiedene Dateien; Windows unterscheidet Gross- und
    Kleinschreibung nicht und liefert fuer beide Muster dieselben Dateien -
    jedes Bild stuende sonst zweimal in der Liste.
    """
    gesehen, out = set(), []
    for p in pfade:
        k = os.path.normcase(os.path.abspath(p))
        if k not in gesehen:
            gesehen.add(k)
            out.append(p)
    return sorted(out)


def eigener_ordner(name):
    """Ordner, die Purelapse selbst anlegt (oder die nichts zu suchen
    haben): sie werden beim Blick in die Unterordner uebersprungen."""
    n = name.lower()
    return (n == PL_ORDNER.lower() or n == ZWISCHEN_ORDNER.lower()
            or n.startswith(".") or n == "__macosx")


def bilder_suchen(ordner, endungen, tief=False):
    """
    Alle Dateien mit den Endungen (klein und gross), ohne Doppelte.

    tief=True sieht auch in die Unterordner. Was Purelapse selbst angelegt
    hat - der Purelapse-Ordner mit den entwickelten Zwischenbildern und
    den Videos - bleibt aussen vor, sonst kaemen die eigenen Ergebnisse
    als neue Bilder zurueck. Sortiert wird ueber den ganzen Pfad: die
    Bilder eines Unterordners bleiben in ihrer Reihenfolge beieinander.
    """
    endungen = tuple(e.lower() for e in endungen)
    if not tief:
        out = []
        for ext in endungen:
            out += glob.glob(os.path.join(ordner, "*" + ext))
            out += glob.glob(os.path.join(ordner, "*" + ext.upper()))
        return ohne_doppelte(out)
    out = []
    for wurzel, unter, dateien in os.walk(ordner):
        unter[:] = sorted(u for u in unter if not eigener_ordner(u))
        for n in dateien:
            if os.path.splitext(n)[1].lower() in endungen:
                out.append(os.path.join(wurzel, n))
    return ohne_doppelte(out)


def find_jpg_files(target_dir, tief=False):
    """Alle JPG-Dateien eines Ordners."""
    return bilder_suchen(target_dir, (".jpg",), tief)


def find_raw_files(target_dir, tief=False):
    """Alle RAW-Dateien eines Ordners, unabhaengig vom Kamerahersteller."""
    return bilder_suchen(target_dir, RAW_EXTS, tief)


def bilder_unten(ordner, zeit=1.5, grenze=50000):
    """
    Wie viele Bilder liegen in den Unterordnern? (Anzahl, vollstaendig)

    Fuer den Hinweis "hier nichts, aber unten etwas": ein Ordner, in dem
    nur die Unterordner die Bilder haben, sieht sonst leer aus. Gezaehlt
    wird mit Zeitlimit - bei zehntausenden Bildern auf einer langsamen
    Platte soll niemand warten.
    """
    ende = time.monotonic() + float(zeit)
    endungen = tuple(e.lower() for e in RAW_EXTS) + (".jpg",)
    n = 0
    for wurzel, unter, dateien in os.walk(ordner):
        if wurzel == ordner:
            unter[:] = sorted(u for u in unter if not eigener_ordner(u))
            continue
        unter[:] = sorted(u for u in unter if not eigener_ordner(u))
        for name in dateien:
            if name.lower().endswith(endungen):
                n += 1
        if n >= grenze or time.monotonic() > ende:
            return n, False
    return n, True


def doppelte_namen(files):
    """
    {Dateiname: [Pfade]} fuer Namen, die mehrfach vorkommen.

    Purelapse spricht jedes Bild ueber seinen Dateinamen an - das
    entwickelte Zwischenbild, der Keyframe, die Nacht. Zwei Bilder
    gleichen Namens aus verschiedenen Unterordnern wuerden einander
    ueberschreiben; deshalb wird davor gewarnt, bevor etwas laeuft.
    """
    nach_namen = {}
    for f in files:
        nach_namen.setdefault(nur_name(f).lower(), []).append(f)
    return {k: v for k, v in nach_namen.items() if len(v) > 1}

# Die Zugabe fuers Telefon: hoechstens 1080p, 30 Bilder je Sekunde, H.264.
# Das spielt jedes Telefon ab, und Dienste wie WhatsApp rechnen am wenigsten
# daran herum.
TELEFON_ZUSATZ = "_Telefon"
TELEFON_BREITE = 1920
TELEFON_CRF = 24
TELEFON_FPS = 30


def find_original_raw(target_dir, stem):
    """
    Sucht zu einer Kennung (Dateiname ohne Endung, mit Unterordnern
    "100/DSC_0001") die zugehoerige RAW-Datei.

    Verglichen wird mit den Namen, die wirklich im Ordner stehen, nicht
    mit os.path.exists: Windows und macOS finden "DSC_0001.nef" auch
    dann, wenn die Datei "DSC_0001.NEF" heisst. Purelapse gaebe sonst
    einen Pfad zurueck, den es so nicht gibt - und Begleitdatei,
    Zwischenbild und Kennung lauteten anders als die Datei daneben.
    """
    teile = str(stem).split("/")
    ordner = os.path.join(target_dir, *teile[:-1])
    name = teile[-1]
    try:
        da = set(os.listdir(ordner))
    except OSError:
        da = set()
    for ext in RAW_EXTS:
        for e in (ext, ext.upper()):
            if name + e in da:
                return os.path.join(ordner, name + e)
    return os.path.join(ordner, name + ".NEF")  # Fallback wie zuvor

# Datei im Bilderordner, in der Pass 1 seine reinen Deflicker-Werte ablegt.
DEFLICKER_DB = "purelapse_deflicker.json"
CALIB_DB = "purelapse_calib.json"
DEV_INDEX = ".purelapse_developed.json"
RESULT_DB = "purelapse_result.json"
# Ob Pass 1 mit oder ohne Entflackern lief. Ohne die Datei: mit (alte Laeufe).
MODUS_DB = "purelapse_modus.json"
# Alles, was Purelapse in einem Bilderordner anlegt - Videos, entwickelte
# Bilder, Messwerte, Protokolle -, liegt im Unterordner "Purelapse". Nur die
# Begleitdateien der Engines (.arp/.pp3/.xmp) bleiben neben den Bildern,
# weil ART, RawTherapee und darktable sie genau dort erwarten.
PL_ORDNER = "Purelapse"
ZWISCHEN_ORDNER = "Deflickered_JPG"
# Das Laufprotokoll steht mit in dieser Liste: Dadurch raeumt der Knopf
# "Zuruecksetzen" es unter "Protokolle und Messdaten" mit weg, ohne dass
# es dort eigens eingetragen werden muesste.
LAUF_PROTOKOLL = "purelapse_protokoll.log"
# Wird es groesser, bleibt die juengere Haelfte stehen. Ein Protokoll,
# das ueber Monate waechst, liest ohnehin niemand mehr von vorn.
LAUF_PROTOKOLL_MAX = 2 * 1024 * 1024
PROTOKOLLE = ("purelapse_pass1.csv", "purelapse_pass2.csv", "purelapse_profiles.csv",
              "purelapse_arp_check.log", "purelapse_art.log", LAUF_PROTOKOLL)

if os.environ.get("APPIMAGE"):
    # AppImage: das Programm liegt in einem schreibgeschuetzten Abbild.
    # "Programmverzeichnis" meint dann den Ordner, in dem die .AppImage liegt.
    SCRIPT_DIR = os.path.dirname(os.path.abspath(os.environ["APPIMAGE"]))
elif getattr(sys, "frozen", False):
    # Einzeldatei-Build: __file__ liegt in einem Temp-Ordner, der beim Beenden
    # geloescht wird -> stattdessen den Ordner der Programmdatei nehmen.
    SCRIPT_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    try:
        SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        SCRIPT_DIR = os.getcwd()


def ffmpeg_kandidaten():
    """
    Alle FFmpeg-Programme, die in Frage kommen, in dieser Reihenfolge:
    das des Systems, dann das mitgelieferte aus imageio-ffmpeg.

    Das System-FFmpeg kommt zuerst, auch im AppImage: es ist zu den
    Grafiktreibern des Rechners passend gebaut. Das mitgelieferte ist
    meist neuer und verlangt fuer NVENC einen ebenso neuen
    NVIDIA-Treiber ("Driver does not support the required nvenc API
    version") - es dient als Rueckfall, wenn das System keines hat.
    """
    out = []
    system = shutil.which("ffmpeg")
    if system:
        out.append(system)
    try:
        import imageio_ffmpeg
        eigen = imageio_ffmpeg.get_ffmpeg_exe()
        if eigen and eigen not in out:
            out.append(eigen)
    except Exception:
        pass
    return out or ["ffmpeg"]


def _find_ffmpeg():
    return ffmpeg_kandidaten()[0]


FFMPEG_BIN = _find_ffmpeg()


# ==========================================================================
#  AUSGEFRESSENE LICHTER
#
#  Zwei Messungen mit unterschiedlicher Aussagekraft:
#
#  Beim Einlesen eines Ordners steht nur das in der RAW-Datei eingebettete
#  Vorschau-JPEG zur Verfuegung. Das ist die Kamera-Entwicklung mit ihrer
#  eigenen Tonwertkurve und klippt deutlich frueher als die Sensordaten -
#  ein Hinweis also, keine Diagnose. Entsprechend hoch ist die Schwelle.
#
#  In Pass 1 misst measure_nef() dagegen die Sensordaten in 16 Bit und
#  linearem Licht. Was dort anschlaegt, ist wirklich verloren und laesst
#  sich auch von der Belichtungskorrektur nicht zurueckholen.
# ==========================================================================
CLIP_SCHWELLE_VORSCHAU = 0.010   # Anteil geklippter Pixel im Vorschau-JPEG
CLIP_SCHWELLE_RAW = 0.005        # Anteil geklippter Pixel in den Sensordaten


def lichter_auswerten(werte, schwelle):
    """
    Wertet eine Liste von Klipp-Anteilen aus (ein Wert je Bild).

    Rueckgabe: (anzahl_betroffen, gesamt, [(index, anteil), ...] absteigend
    nach Anteil, hoechstens 25 Eintraege).
    """
    treffer = []
    gesamt = 0
    for i, v in enumerate(werte):
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        gesamt += 1
        if f > schwelle:
            treffer.append((i, f))
    treffer.sort(key=lambda t: -t[1])
    return len(treffer), gesamt, treffer[:25]


# ==========================================================================
#  ZEITANZEIGE
#
#  Die Restzeit allein sagt wenig: sie schwankt, weil die Bilder
#  unterschiedlich lange brauchen. Zusammen mit der bereits verstrichenen
#  Zeit und der geschaetzten Gesamtdauer kann man dagegen entscheiden, ob
#  man wartet oder weggeht. Alle Arbeitsschritte benutzen denselben Text,
#  damit die Statuszeile nicht je Schritt anders aussieht.
# ==========================================================================
# ==========================================================================
#  RECHENKERN DER LIVE-VORSCHAU
#
#  Die Vorschau zeigt die Wirkung der Schnelleinstellungen, ohne ART oder
#  RawTherapee zu starten. Sie ist eine NAEHERUNG und keine Simulation der
#  Engine: deren Tonwertkurve, Farbprofil und Demosaik bleiben aussen vor.
#  Beurteilt wird damit die Veraenderung gegenueber dem jetzigen Zustand -
#  genau das, wofuer man beim Schieben eines Reglers ein Bild braucht.
#
#  Richtung der Weissabgleich-Regler: In der Oberflaeche beider Engines
#  macht eine hoehere Farbtemperatur das Bild waermer. Beide rechnen
#  intern "gmul /= green" (ART src/engine/colortemp.cc, RawTherapee
#  rtengine/colortemp.cc), Temperatur und Gruenwert folgen also derselben
#  Vorzeichenregel. Aus "waermer" folgt damit: ein hoeherer Gruenwert
#  macht das Bild gruener.
# ==========================================================================
VORSCHAU_BREITE = 1100       # Ladebreite der Vorschau in Pixeln
HISTOGRAMM_HOEHE = 150       # Hoehe des Histogramms im Dialog
HISTOGRAMM_BREITE = 260      # Breite - schmal genug, um es auf einen Blick zu lesen
ECHT_KANTE = 2000            # Kantenlaenge der echten Vorschau (Reserve zum Zoomen)
ZOOM_MAX = 8.0


def planck_xy(kelvin):
    """
    Farbort eines schwarzen Strahlers im CIE-1931-Diagramm.

    Naeherung nach Kim et al., wie sie auch in Bildbearbeitungen ueblich
    ist; im Bereich 1667 bis 25000 K genau genug fuer eine Vorschau.
    """
    t = max(1667.0, min(25000.0, float(kelvin)))
    if t <= 4000.0:
        x = (-0.2661239e9 / t ** 3 - 0.2343589e6 / t ** 2
             + 0.8776956e3 / t + 0.179910)
    else:
        x = (-3.0258469e9 / t ** 3 + 2.1070379e6 / t ** 2
             + 0.2226347e3 / t + 0.240390)
    if t <= 2222.0:
        y = (-1.1063814 * x ** 3 - 1.34811020 * x ** 2
             + 2.18555832 * x - 0.20219683)
    elif t <= 4000.0:
        y = (-0.9549476 * x ** 3 - 1.37418593 * x ** 2
             + 2.09137015 * x - 0.16748867)
    else:
        y = (3.0817580 * x ** 3 - 5.87338670 * x ** 2
             + 3.75112997 * x - 0.37001483)
    return x, y


# XYZ -> lineares sRGB (D65)
_XYZ_ZU_RGB = np.array([[3.2404542, -1.5371385, -0.4985314],
                        [-0.9692660, 1.8760108, 0.0415560],
                        [0.0556434, -0.2040259, 1.0572252]])


def beleuchtung_rgb(kelvin):
    """Lineares sRGB eines schwarzen Strahlers, auf Gruen normiert."""
    x, y = planck_xy(kelvin)
    y = max(1e-6, y)
    xyz = np.array([x / y, 1.0, (1.0 - x - y) / y])
    rgb = _XYZ_ZU_RGB.dot(xyz)
    rgb = np.maximum(rgb, 1e-4)
    return rgb / rgb[1]


def wb_faktoren(kelvin, gruen=1.0):
    """
    Kanalfaktoren fuer eine eingestellte Farbtemperatur.

    Kehrwert der Beleuchtung: wer der Entwicklung sagt, das Licht sei
    blaeulich gewesen, bekommt ein waermeres Bild zurueck. Deshalb steigt
    der Rotfaktor mit der Temperatur.
    """
    f = 1.0 / beleuchtung_rgb(kelvin)
    f = f / f[1]
    try:
        g = float(gruen)
    except (TypeError, ValueError):
        g = 1.0
    f[1] *= max(0.05, g)
    return f / f[1] if f[1] > 0 else f


def temperatur_aus_kamera(faktoren, kamera_xyz):
    """
    Farbtemperatur, die die Kamera fuer die Aufnahme eingestellt hatte.

    faktoren    Kanalfaktoren der Aufnahme (R, G, B), wie im RAW gespeichert
    kamera_xyz  Farbmatrix der Kamera, XYZ -> Kamera-RGB (aus libraw)

    So rechnen auch die Engines: fuer jede Temperatur das Licht eines
    schwarzen Strahlers durch die Matrix der Kamera schicken, daraus die
    Faktoren bilden, die es grau machen, und die Temperatur nehmen, deren
    Faktoren denen der Aufnahme am naechsten kommen. Ueber die Farben der
    Anzeige statt der Kamera gerechnet, laege Kunstlicht rund 1000 K daneben.
    Rueckgabe: Kelvin (auf 50 gerundet) oder None.
    """
    try:
        m = np.asarray(list(faktoren)[:3], dtype=np.float64)
        matrix = np.asarray(kamera_xyz, dtype=np.float64)[:3, :3]
    except (TypeError, ValueError, IndexError):
        return None
    if m.size != 3 or not np.all(np.isfinite(m)) or m.min() <= 0 \
            or not np.all(np.isfinite(matrix)) or not np.any(matrix):
        return None
    m = m / m[1]
    beste, abstand = None, None
    for kelvin in range(2000, 12001, 25):
        x, y = planck_xy(kelvin)
        kamera = matrix.dot(np.array([x / y, 1.0, (1.0 - x - y) / y]))
        if kamera.min() <= 0:
            continue
        f = 1.0 / kamera
        f = f / f[1]
        d = math.log(f[0] / m[0]) ** 2 + math.log(f[2] / m[2]) ** 2
        if abstand is None or d < abstand:
            beste, abstand = kelvin, d
    if beste is None or beste in (2000, 12000):
        return None
    return int(round(beste / 50.0) * 50)


def kamera_temperatur(pfad):
    """Farbtemperatur der Aufnahme, aus dem RAW berechnet; sonst None."""
    if not pfad or not is_raw_file(pfad):
        return None
    try:
        with rawpy.imread(pfad) as raw:
            return temperatur_aus_kamera(raw.camera_whitebalance,
                                         raw.rgb_xyz_matrix)
    except Exception:
        return None


def srgb_kodieren(linear):
    """Lineares Licht in die sRGB-Kennlinie, zum Anzeigen."""
    c = np.clip(linear, 0.0, 1.0)
    return np.where(c <= 0.0031308, 12.92 * c,
                    1.055 * np.power(c, 1.0 / 2.4) - 0.055)


# --------------------------------------------------------------------------
#  Tiefen und Lichter fuer die Naeherung
#
#  Nachgebaut ist der Tonwert-Equalizer von ART (src/engine/
#  iptoneequalizer.cc): zwoelf Glockenkurven im Abstand von zwei Blenden,
#  jede mit dem Faktor ihres Bandes. Die Regler bedeuten in allen drei
#  Engines ungefaehr dasselbe (siehe QUICK_KEYS), deshalb taugt diese eine
#  Rechnung als Naeherung fuer alle.
#
#  Die Maske ist die weichgezeichnete Helligkeit - ohne sie wuerde aus dem
#  Aufhellen eine flache Tonkurve, die jeden Kontrast im Schatten
#  zusammendrueckt. Weichgezeichnet wird kantenerhaltend wie in den
#  Engines, sonst entstehen an harten Kanten helle Hoefe.
# --------------------------------------------------------------------------
TE_MITTEN = tuple(float(c) for c in range(-16, 7, 2))
TE_BAND = (0, 0, 0, 0, 0, 1, 2, 3, 4, 4, 4, 4)
# (Band, Anteil) je Regler - dieselben Zahlen wie QUICK_KEYS['art']
TE_TIEFEN = ((1, 0.6), (0, 0.35), (2, 0.2))
TE_LICHTER = ((4, -0.5), (3, -0.2))


def _te_band_faktor(band, wert):
    """Verstaerkung eines Bandes - die Umrechnung aus ART."""
    if band <= 1:
        tief, hoch = 2.0, 3.0
    elif band == 2:
        tief, hoch = 2.5, 2.5
    else:
        tief, hoch = 3.0, 2.0
    return 2.0 ** (float(wert) / 100.0 * (tief if wert < 0 else hoch))


def tonwert_kennlinie(tiefen, lichter, stuetzen=None):
    """
    Verstaerkung je Helligkeit, in Blenden unter Weiss.

    Rueckgabe: (Stuetzstellen in Blenden, Faktor je Stuetzstelle)
    """
    baender = [0.0] * 5
    for band, anteil in TE_TIEFEN:
        baender[band] += anteil * float(tiefen)
    for band, anteil in TE_LICHTER:
        baender[band] += anteil * float(lichter)
    faktoren = np.array([_te_band_faktor(b, baender[b]) for b in TE_BAND])
    mitten = np.array(TE_MITTEN)
    if stuetzen is None:
        stuetzen = np.linspace(-14.0, 4.0, 181)
    l = np.asarray(stuetzen, dtype=np.float64)
    glocke = np.exp(-((l[:, None] - mitten[None, :]) ** 2) / 4.0)
    summe = float(np.exp(-(mitten ** 2) / 4.0).sum())
    return l, (glocke * faktoren[None, :]).sum(axis=1) / summe


def maske_weich(ev, radius, eps=0.25):
    """
    Weichgezeichnete Helligkeit, die an Kanten haelt (gefuehrter Filter
    nach He, Sun und Tang, mit dem Bild als eigener Fuehrung).

    Eine gewoehnliche Glocke wuerde ueber die Kante zwischen hellem Himmel
    und dunklem Zaunpfosten hinweg mitteln - der Pfosten bekaeme einen
    hellen Hof. Die Engines vermeiden das mit demselben Prinzip; ohne es
    zeigte die Naeherung Hoefe, die im fertigen Bild gar nicht da sind.

    ev      Helligkeit in Blenden (float32)
    radius  Fenster in Pixeln
    eps     ab welcher Streuung (in Blenden zum Quadrat) eine Kante gilt
    """
    k = (2 * int(radius) + 1, 2 * int(radius) + 1)
    mittel = cv2.boxFilter(ev, -1, k)
    quadrat = cv2.boxFilter(ev * ev, -1, k)
    streuung = np.maximum(quadrat - mittel * mittel, 0.0)
    a = streuung / (streuung + np.float32(eps))
    b = mittel - a * mittel
    return (cv2.boxFilter(a, -1, k) * ev
            + cv2.boxFilter(b, -1, k)).astype(np.float32)


def bild_roh(pfad):
    """
    Die Bytes einer Bilddatei als Array fuer cv2.imdecode - oder None.

    Eine fehlende, leere oder unlesbare Datei ergibt None. Ohne diese
    Pruefung bricht cv2.imdecode in OpenCV 5 mit einer Zusicherung ab
    ("!buf.empty()"), waehrend es in OpenCV 4 noch None lieferte - eine
    einzige kaputte Datei wuerde sonst einen ganzen Lauf beenden.
    """
    try:
        roh = np.fromfile(pfad, dtype=np.uint8)
    except (OSError, ValueError):
        return None
    return roh if roh.size else None


def bild_dekodieren(roh, flags=cv2.IMREAD_COLOR):
    """
    Bild aus Bytes oder Array - oder None, wenn nichts zu holen ist.
    Nimmt auch die eingebetteten Vorschauen aus RAW-Dateien an.
    """
    if roh is None:
        return None
    if isinstance(roh, (bytes, bytearray, memoryview)):
        if len(roh) == 0:
            return None
        roh = np.frombuffer(roh, np.uint8)
    if getattr(roh, 'size', 0) == 0:
        return None
    try:
        return cv2.imdecode(roh, flags)
    except cv2.error:
        return None


def bild_datei_lesen(pfad, flags=cv2.IMREAD_COLOR):
    """Bilddatei als BGR-Array - oder None, wenn sie nicht lesbar ist."""
    return bild_dekodieren(bild_roh(pfad), flags)


def bild_datei_schreiben(pfad, img, qualitaet=92):
    """
    Schreibt ein Bild - auch in einen Ordner mit Umlauten. True/False.

    cv2.imwrite reicht den Pfad an die C++-Bibliothek von OpenCV weiter,
    und die nimmt ihn unter Windows in der Zeichentabelle des Systems
    entgegen: "Zeitraffer Koeln" ginge, "Zeitraffer Koeln" mit oe als
    Umlaut nicht. Die Datei waere dann ohne jede Fehlermeldung einfach
    nicht da - cv2.imwrite gibt nur False zurueck, und wer das nicht
    abfragt, merkt nichts. Deshalb kodiert Purelapse das Bild im
    Arbeitsspeicher und laesst Python schreiben; Python kennt den Pfad
    als Text und reicht ihn unter Windows als UTF-16 weiter.
    """
    endung = os.path.splitext(pfad)[1].lower() or ".jpg"
    kenn = ([int(cv2.IMWRITE_JPEG_QUALITY), int(qualitaet)]
            if endung in (".jpg", ".jpeg") else [])
    try:
        ok, kodiert = cv2.imencode(endung, img, kenn)
    except cv2.error:
        return False
    if not ok:
        return False
    try:
        kodiert.tofile(pfad)
    except (OSError, ValueError):
        return False
    return True


def tiefen_lichter(linear, tiefen=0.0, lichter=0.0):
    """Hellt Tiefen auf und dunkelt Lichter ab - lokal, ueber eine Maske."""
    b = np.asarray(linear, dtype=np.float32)
    if not tiefen and not lichter:
        return b
    y = b[..., 0] * 0.2126 + b[..., 1] * 0.7152 + b[..., 2] * 0.0722
    ev = np.log2(np.maximum(y, 2.0 ** -14)).astype(np.float32)
    ev = maske_weich(ev, max(2, int(round(b.shape[1] * 0.02))))
    stuetzen, faktor = tonwert_kennlinie(tiefen, lichter)
    g = np.interp(np.clip(ev, -14.0, 4.0), stuetzen, faktor).astype(np.float32)
    return b * g[..., None]


def dynamik(linear, wert):
    """
    Dynamik wie in ART: der Abstand jeder Farbe zum Grau wird mit
    1 - Wert/1000 potenziert. Kleine Abstaende - blasse Farben - wachsen
    dadurch staerker als grosse; satte Farben kippen nicht ins Grelle.
    """
    b = np.asarray(linear, dtype=np.float32)
    if not wert:
        return b
    hoch = np.float32(max(0.05, 1.0 - float(wert) / 1000.0))
    y = (b[..., 0] * 0.2126 + b[..., 1] * 0.7152
         + b[..., 2] * 0.0722)[..., None]
    d = b - y
    a = np.abs(d)
    neu = np.where(a > 2.0 ** -16, np.sign(d) * np.power(a, hoch), d)
    return np.maximum(y + neu, 0.0).astype(np.float32)


def vorschau_rechnen(basis_linear, basis_temp, basis_gruen, werte):
    """
    Wendet die Schnelleinstellungen auf ein lineares Vorschaubild an.

    basis_linear  float32-Bild (H, W, 3) in linearem Licht, 0..1
    basis_temp    Farbtemperatur, die im Profil steht
    basis_gruen   Gruenwert, der im Profil steht
    werte         {id: Zahl} wie aus dem Dialog

    Gerechnet wird die DIFFERENZ zum jetzigen Zustand: bei unveraenderten
    Reglern kommt das Ausgangsbild zurueck. Was die Engine daraus absolut
    macht, bleibt ihre Sache.

    Schaerfe und Entrauschen sind nicht dabei - bei 520 Pixeln Breite
    waere jede Aussage darueber irrefuehrend.
    """
    bild = np.asarray(basis_linear, dtype=np.float32)
    # Zuerst die Lichter: in der Engine sitzt die Rekonstruktion ganz am
    # Anfang der Kette, noch vor Weissabgleich und Tonwerten.
    hl = float(werte.get('_hl_staerke', 0.0))
    if hl > 0:
        bild = lichter_ausbleichen(bild, hl)
    temp = werte.get('wb_temp', basis_temp)
    gruen = werte.get('wb_green', basis_gruen)
    # RapidRAW regelt den Weissabgleich relativ zum Wert der Kamera: eine
    # Einheit sind 1,5 Mired, bei der Toenung 1,5 Einheiten entlang der
    # Isotherme (siehe QUICK_CONTROLS). Die Vorschau rechnet daraus eine
    # Temperatur und einen Gruenwert; in die Datei geht weiterhin
    # RapidRAWs eigener Wert, unveraendert.
    rel = float(werte.get('wb_rel', 0.0) or 0.0)
    if rel:
        temp = 1.0e6 / max(20.0, 1.0e6 / max(1.0, temp) - rel * 1.5)
    toenung = float(werte.get('wb_tint', 0.0) or 0.0)
    if toenung:
        # Positiv ist Magenta, negativ Gruen - wie in RapidRAW. Der Faktor
        # ist fuer die Vorschau geschaetzt - eine genaue Umrechnung
        # braeuchte RapidRAWs Farbort-Modell.
        gruen = gruen * math.exp(-toenung * 0.0025)
    if temp != basis_temp or gruen != basis_gruen:
        faktor = (wb_faktoren(temp, gruen) / wb_faktoren(basis_temp, basis_gruen))
        bild = bild * faktor.astype(np.float32).reshape(1, 1, 3)

    tiefen = float(werte.get('shadows', 0.0))
    lichter = float(werte.get('highlights', 0.0))
    if tiefen or lichter:
        bild = tiefen_lichter(bild, tiefen, lichter)

    hell = float(werte.get('brightness', 0.0))
    if hell:
        # +-100 entsprechen rund +-1,5 Blendenstufen - in der Groessen-
        # ordnung dessen, was die Engines bei Vollausschlag tun.
        bild = bild * np.float32(2.0 ** (hell / 66.0))

    vib = float(werte.get('vibrance', 0.0))
    if vib:
        bild = dynamik(bild, vib)

    anzeige = srgb_kodieren(bild).astype(np.float32)

    kontrast = float(werte.get('contrast', 0.0))
    if kontrast:
        k = np.float32(2.0 ** (kontrast / 100.0))
        anzeige = np.clip(0.5 + (anzeige - 0.5) * k, 0.0, 1.0)

    saettigung = float(werte.get('saturation', 0.0))
    if saettigung:
        sf = np.float32(1.0 + saettigung / 100.0)
        luma = (anzeige[..., 0] * 0.2126 + anzeige[..., 1] * 0.7152
                + anzeige[..., 2] * 0.0722)[..., None]
        anzeige = np.clip(luma + (anzeige - luma) * sf, 0.0, 1.0)

    return (np.clip(anzeige, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def vorschau_basis_pegel(pfad, breite=VORSCHAU_BREITE):
    """
    Laedt ein Bild als lineares Vorschaubild.

    Rueckgabe: (float32 (H, W, 3) in 0..1 oder None, Pegel)

    Der Pegel sagt, wie hoch die hellsten Stellen VOR dem Normieren
    lagen (1.0 = am Anschlag). Nur bei hohem Pegel kann ueberhaupt etwas
    ausgebrannt sein.

    Die Helligkeit wird einmal so normiert, dass die hellsten Stellen
    gerade anliegen. Der Faktor bleibt danach fest - sonst wuerde der
    Helligkeitsregler nichts bewirken, weil sich die Anzeige jedes Mal
    nachzieht.
    """
    try:
        if is_raw_file(pfad):
            with rawpy.imread(pfad) as raw:
                roh = raw.postprocess(use_camera_wb=True, half_size=True,
                                      no_auto_bright=True, gamma=(1, 1),
                                      output_bps=16)
            bild = roh.astype(np.float32) / 65535.0
        else:
            roh = bild_datei_lesen(pfad, cv2.IMREAD_COLOR)
            if roh is None:
                return None, 0.0
            # srgb_to_linear() arbeitet mit einer Tabelle und erwartet
            # ganze Zahlen 0..255.
            bild = np.asarray(srgb_to_linear(
                cv2.cvtColor(roh, cv2.COLOR_BGR2RGB)), dtype=np.float32)
    except Exception:
        return None, 0.0
    h, w = bild.shape[:2]
    if w > breite:
        hoehe = max(1, int(round(h * breite / float(w))))
        bild = cv2.resize(bild, (breite, hoehe), interpolation=cv2.INTER_AREA)
    obergrenze = float(np.percentile(bild, 99.5))
    if obergrenze > 1e-6:
        bild = bild / obergrenze
    return np.clip(bild, 0.0, 1.0).astype(np.float32), obergrenze


def vorschau_basis(pfad, breite=VORSCHAU_BREITE):
    """Wie vorschau_basis_pegel(), nur das Bild."""
    return vorschau_basis_pegel(pfad, breite)[0]


# Ab wann ein helles Pixel als verfaerbt gilt: der Abstand zwischen
# staerkstem und schwaechstem Kanal, bezogen auf 0..1.
HL_FARBSTICH_SCHWELLE = 0.12
HL_HELL_SCHWELLE = 0.93          # ab hier zaehlt ein Pixel als "Licht"
# Die Naeherungsvorschau zieht jedes Bild auf volle Helligkeit. Lagen die
# hellsten Stellen in Wahrheit darunter, ist dort nichts ausgebrannt - und
# eine Farbe in den Lichtern ist dann einfach die Farbe des Motivs.
HL_PEGEL_SCHWELLE = 0.80
# Echte Vorschau: so lange muessen die Regler ruhen, bevor die Engine
# losgeschickt wird, und so viele fertige Bilder bleiben im Speicher.
ECHT_WARTEZEIT_MS = 600
ECHT_MERKER_MAX = 16


# Ein Kanal gilt als "am Anschlag", ab diesem Wert (0..1).
HL_ANSCHLAG = 0.96


def lichter_farbstich(bild, linear=True):
    """
    Sucht den rosa Sonnenball: Stellen, an denen Rot UND Blau am Anschlag
    stehen, Gruen aber deutlich zurueckbleibt.

    So entsteht er: im Kern der Sonne laeuft Gruen auf dem Sensor zuerst
    voll, die Faktoren des Weissabgleichs heben Rot und Blau danach weiter
    an - heraus kommt Magenta statt Weiss.

    Bisher zaehlte jede helle Stelle, deren Kanaele auseinanderliefen.
    Damit schlug die Warnung bei jedem Abendhimmel an: ein kraeftiges
    Orange (255, 200, 130) ist hell und bunt, aber eine echte Farbe und
    kein Fehler. An zwei Referenzbildern meldete die alte Pruefung 82 und
    99 % der hellen Stellen als "verfaerbt", obwohl dort kein einziger
    Bildpunkt ausgebrannt war.

    bild    (H, W, 3) in RGB, float 0..1 wenn linear=True, sonst uint8
    Rueckgabe: (anteil_heller_pixel_verfaerbt, anteil_am_ganzen_bild,
                'magenta' oder '')
    """
    if bild is None or getattr(bild, 'size', 0) == 0:
        return 0.0, 0.0, ""
    b = np.asarray(bild, dtype=np.float32)
    if not linear:
        b = b / 255.0
    hoch = b.max(axis=2)
    hell = hoch >= HL_HELL_SCHWELLE
    n_hell = int(np.count_nonzero(hell))
    if n_hell == 0:
        return 0.0, 0.0, ""
    r, g, bl = b[..., 0], b[..., 1], b[..., 2]
    verfaerbt = (hell & (r >= HL_ANSCHLAG) & (bl >= HL_ANSCHLAG - 0.08)
                 & ((np.minimum(r, bl) - g) >= HL_FARBSTICH_SCHWELLE))
    n_bunt = int(np.count_nonzero(verfaerbt))
    if n_bunt == 0:
        return 0.0, 0.0, ""
    gesamt = float(b.shape[0] * b.shape[1])
    return n_bunt / float(n_hell), n_bunt / gesamt, 'magenta'


def ausgebrannt_anteil(bild_bgr8):
    """
    Anteil ausgebrannter Bildpunkte in einem 8-Bit-Bild (Vorschau-JPEG).

    Ausgebrannt heisst: mindestens ZWEI Kanaele am Anschlag - Weiss, Gelb
    oder Rosa. Ein einzelner Kanal am Anschlag ist meist eine kraeftige
    Farbe, die nur ueber den Farbraum des JPEGs hinausgeht, etwa das
    Rot eines Abendhimmels; im RAW ist dort noch alles da.
    """
    if bild_bgr8 is None or getattr(bild_bgr8, 'size', 0) == 0:
        return 0.0
    zweit = np.sort(np.asarray(bild_bgr8), axis=2)[..., 1]
    return float((zweit >= 245).mean())


def lichter_ausbleichen(linear, staerke=1.0, einsatz=0.85):
    """
    Naeherung der Lichter-Rekonstruktion fuer die Vorschau.

    Zieht die Kanaele in den hellsten Stellen zum staerksten Kanal hin,
    bis dort Weiss steht. Das ist nicht das Verfahren der Engine - die
    rechnet den fehlenden Kanal aus der Umgebung - aber es zeigt
    zuverlaessig, ob der Farbstich verschwindet.
    """
    b = np.asarray(linear, dtype=np.float32)
    if staerke <= 0:
        return b
    hoch = b.max(axis=2, keepdims=True)
    gewicht = np.clip((hoch - einsatz) / max(1e-6, 1.0 - einsatz), 0.0, 1.0)
    gewicht = gewicht * float(min(1.0, max(0.0, staerke)))
    return b * (1.0 - gewicht) + hoch * gewicht


def histogramm_bild(rgb, breite, hoehe, hintergrund=(26, 29, 35),
                    gitterfarbe=(70, 74, 82)):
    """
    Zeichnet ein RGB-Histogramm als Bild.

    Die Hoehe ist auf den hoechsten Wert aller drei Kanaele bezogen, nicht
    je Kanal einzeln - sonst sieht ein schwach besetzter Kanal genauso
    hoch aus wie ein starker und das Bild luegt ueber die Farbverteilung.

    Der oberste und unterste Balken sind ausgenommen: reines Schwarz und
    reines Weiss haeufen sich bei jedem Bild und wuerden die Skala
    zusammendruecken. Stattdessen markieren zwei senkrechte Streifen an
    den Raendern, wenn dort beschnitten wird.
    """
    bild = np.full((hoehe, breite, 3), hintergrund, dtype=np.uint8)
    for anteil in (0.25, 0.5, 0.75):
        x = int(anteil * (breite - 1))
        bild[:, x] = gitterfarbe
    if rgb is None or rgb.size == 0:
        return bild
    farben = ((255, 80, 80), (80, 220, 110), (90, 150, 255))
    # Immer 256 Balken rechnen - einen je moeglichem Wert - und erst
    # danach auf die Zeichenbreite bringen. Direkt mit 300 Balken ueber
    # 256 Werte bliebe jeder sechste leer und das Bild saehe aus wie ein
    # Kamm, obwohl die Verteilung glatt ist.
    hists = [cv2.calcHist([rgb], [k], None, [256], [0, 256]).flatten()
             for k in range(3)]

    # Beschnitt zuerst: bei einem durchweg schwarzen oder weissen Bild
    # sind die inneren Balken leer, und genau dann ist die Warnung am
    # wichtigsten.
    gesamt = float(rgb.shape[0] * rgb.shape[1])
    if gesamt > 0:
        tief = sum(float(h[0]) for h in hists) / (3.0 * gesamt)
        hell = sum(float(h[-1]) for h in hists) / (3.0 * gesamt)
        if tief > 0.005:
            bild[:, :2] = (90, 140, 255)
        if hell > 0.005:
            bild[:, -2:] = (255, 90, 90)

    # Leicht glaetten, bevor die Hoehe bestimmt wird. Ein JPEG - und die
    # echte Vorschau der Engine ist eines - besetzt durch die Kompression
    # einzelne Tonwerte gehaeuft. Diese Zacken bestimmten bisher die Skala:
    # kam das Bild der Engine, sackten alle Kurven ab, obwohl sich die
    # Verteilung kaum geaendert hatte.
    if max(float(h[1:-1].max()) for h in hists) <= 0:
        return bild
    kern = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2)
    kern /= kern.sum()
    geglaettet = []
    for h in hists:
        h = h.astype(np.float64)
        innen = np.convolve(np.pad(h[1:-1], 4, mode='edge'), kern, mode='valid')
        geglaettet.append(np.concatenate(([h[0]], innen, [h[-1]])))
    hists = geglaettet
    hoechster = max((float(h[1:-1].max()) for h in hists), default=0.0)
    if hoechster <= 0:
        return bild
    x_ziel = np.linspace(0, 255, breite)
    for h, farbe in zip(hists, farben):
        y = np.interp(x_ziel, np.arange(256), np.clip(h / hoechster, 0.0, 1.0))
        punkte = np.column_stack((np.arange(breite),
                                  (hoehe - 1 - y * (hoehe - 3)).astype(np.int32)))
        cv2.polylines(bild, [punkte], False, farbe, 1, cv2.LINE_AA)
    return bild


# ==========================================================================
#  AUTOMATISCH OPTIMIEREN
#
#  Schlaegt Reglerwerte vor, gemessen am Bild - nicht geraten. Zielbild
#  ist ein gefaelliges, heutiges Ergebnis, wie man es von einer guten
#  Entwicklungsautomatik kennt: offene Tiefen, Zeichnung in den Lichtern,
#  ein satter Mittelton, lebendige aber natuerliche Farben, sichtbare
#  Schaerfe ohne Saeume.
#
#  Der Weg dorthin ist nicht ein steiler Kontrast, sondern das Gegenteil
#  mit anschliessendem Ausgleich:
#    1. die Lichter lokal herunterholen und die Tiefen lokal aufhellen -
#       das Bild bekommt seinen ganzen Tonumfang in den sichtbaren Bereich,
#       ohne dass der Kontrast im Kleinen verloren geht;
#    2. danach so viel Kontrast, dass der Mittelton wieder Biss hat;
#    3. Farbe ueber die Dynamik statt ueber die Saettigung - blasse Toene
#       gewinnen, satte kippen nicht ins Grelle.
#
#  Was dieses Ziel AUSSCHLIESST, ist genauso wichtig: ein kraeftiger
#  globaler Kontrast, der die Tiefen zudrueckt, und eine hochgezogene
#  Saettigung obendrauf - diese Kombination ist das, was alt aussieht.
#
#  Fuer den Zeitraffer entscheidend: die Automatik rechnet EINMAL am
#  Keyframe und schreibt feste Zahlen. Zwischen den Keyframes werden sie
#  ueberblendet. Eine Automatik, die die Engine fuer jedes Bild neu
#  rechnen liesse, wuerde flackern.
#
#  Der Weissabgleich bleibt mit Absicht unberuehrt. Ob ein warmes Bild ein
#  Sonnenuntergang oder ein Fehlgriff der Automatik ist, laesst sich aus
#  einem einzelnen Bild nicht entscheiden - eine Korrektur wuerde genau
#  die Abendstimmung wegrechnen, derentwegen man ueberhaupt filmt.
# ==========================================================================
AUTO_HELLIGKEIT_ZIEL = 0.44     # angestrebter Mittelwert in der Anzeige
AUTO_HELLIGKEIT_MAX = 25        # Reglerausschlag, der hoechstens kommt
AUTO_KONTRAST_MAX = 28
AUTO_SPANNE_GENUG = 0.88        # ab hier ist das Histogramm weit genug
AUTO_SPANNE_ZIEL = 0.92         # darauf wird gestreckt, wenn Luft ist
AUTO_SAETTIGUNG_MAX = 25
AUTO_SCHAERFE_GLATT = 240       # ruhiges Motiv: weniger, sonst Saeume
AUTO_SCHAERFE_DETAIL = 380      # viel Struktur: vertraegt mehr
AUTO_LICHTER_MAX = 70           # Lichter abdunkeln, hoechstens
AUTO_LICHTER_HELL = 0.80        # ab hier zaehlt ein Bildpunkt als hell
AUTO_TIEFEN_MAX = 60            # Tiefen aufhellen, hoechstens
AUTO_TIEFEN_DUNKEL = 0.18       # bis hier zaehlt ein Bildpunkt als dunkel
AUTO_NACHT_ANTEIL = 0.65        # so viel Dunkles: eine Nachtszene
AUTO_KONTRAST_NACH_TL = 18      # Kontrast, wenn Tiefen/Lichter mitlaufen
AUTO_KONTRAST_NACHT = 10        # Kontrast in einer Nachtszene
AUTO_KONTRAST_AUSGLEICH = 15    # Biss zurueck nach Tiefen und Lichtern
# Regler, ueber die die Automatik entscheidet - auch wenn sie sie nicht
# verstellt. Weissabgleich und Gruen gehoeren nicht dazu: die bleiben mit
# Absicht, wie sie sind.
AUTO_BEURTEILT = ('brightness', 'contrast', 'highlights', 'shadows',
                  'vibrance', 'saturation', 'sharpen', 'denoise_l', 'denoise_c')
AUTO_DYNAMIK_MIN = 10
AUTO_DYNAMIK_MAX = 40


def _luma_anzeige(basis_linear):
    """Helligkeit in der Anzeige-Kennlinie, wie das Auge sie sieht."""
    a = srgb_kodieren(np.asarray(basis_linear, dtype=np.float32))
    return (a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722), a


def _entrauschen_aus_iso(iso):
    """
    Entrauschen nach ISO-Wert.

    Nicht am Bild gemessen, sondern an der Aufnahme: in einer 520 Pixel
    breiten Vorschau ist das Korn weggerechnet, eine Messung daran waere
    wertlos. Der ISO-Wert aus den EXIF-Daten sagt es verlaesslicher.
    """
    try:
        i = float(iso)
    except (TypeError, ValueError):
        return 0.0, 15.0
    if i <= 200:
        return 0.0, 15.0
    stufen = [(400, 5.0, 15.0), (800, 10.0, 18.0), (1600, 18.0, 22.0),
              (3200, 28.0, 28.0), (6400, 38.0, 35.0)]
    for grenze, lum, chrom in stufen:
        if i <= grenze:
            return lum, chrom
    return 45.0, 40.0


def auto_optimieren(basis_linear, iso=100, erlaubt=None, lang='de'):
    """
    Schlaegt Werte fuer die Schnelleinstellungen vor.

    basis_linear  lineares Vorschaubild (H, W, 3), 0..1
    iso           ISO-Wert der Aufnahme, fuer das Entrauschen
    erlaubt       Menge der Regler-Kennungen, die das Profil kennt;
                  None heisst alle
    lang          Sprache der Begruendungen ('de' oder 'en')

    Rueckgabe: ({id: Wert}, [Begruendung je Entscheidung])

    Jeder Wert kommt aus einer Messung, und jede Messung steht in der
    Begruendung mit ihrer Zahl. Wer das Ergebnis nicht mag, soll sehen
    koennen, worauf es beruht.

    Die Schritte bauen aufeinander auf: Tiefen, Lichter, Kontrast und
    Farbe werden am Bild gemessen, wie es NACH den vorigen Schritten
    aussieht - die Naeherung der Vorschau rechnet es dafuer vor.
    """
    if basis_linear is None:
        return {}, []
    erlaubt = None if erlaubt is None else set(erlaubt)

    def darf(kid):
        return erlaubt is None or kid in erlaubt

    basis = np.asarray(basis_linear, dtype=np.float32)
    luma, anzeige = _luma_anzeige(basis)
    werte, grund = {}, []
    en = (lang == 'en')

    def sag(de, en_text):
        grund.append(en_text if en else de)

    try:
        iso_zahl = float(iso)
    except (TypeError, ValueError):
        iso_zahl = 100.0

    # ---- Helligkeit: Mittelwert auf einen brauchbaren Mittelton -------
    mittel = float(np.median(luma))
    if darf('brightness') and mittel > 1e-4:
        stufen = math.log2(max(1e-4, AUTO_HELLIGKEIT_ZIEL) / mittel)
        hell = max(-AUTO_HELLIGKEIT_MAX,
                   min(AUTO_HELLIGKEIT_MAX, stufen * 66.0))
        if abs(hell) >= 2.0:
            werte['brightness'] = round(hell)
            sag(f"Helligkeit {werte['brightness']:+.0f}: Mittelton "
                f"liegt bei {mittel:.2f}, angestrebt {AUTO_HELLIGKEIT_ZIEL:.2f}",
                f"Brightness {werte['brightness']:+.0f}: midtone is "
                f"{mittel:.2f}, target {AUTO_HELLIGKEIT_ZIEL:.2f}")
        else:
            sag(f"Helligkeit unverändert: Mittelton {mittel:.2f} passt bereits",
                f"Brightness unchanged: midtone {mittel:.2f} already fits")

    def jetzt():
        """Das Bild mit allem, was bis hierher vorgeschlagen ist."""
        b = basis
        if werte.get('shadows') or werte.get('highlights'):
            b = tiefen_lichter(b, werte.get('shadows', 0),
                               werte.get('highlights', 0))
        if werte.get('brightness'):
            b = b * np.float32(2.0 ** (werte['brightness'] / 66.0))
        return _luma_anzeige(b)

    luma1, _ = jetzt()

    # ---- Lichter: Zeichnung in den hellen Flaechen --------------------
    if darf('highlights'):
        hell_anteil = float((luma1 >= AUTO_LICHTER_HELL).mean())
        p99 = float(np.percentile(luma1, 99.0))
        lichter = AUTO_LICHTER_MAX * min(1.0, hell_anteil / 0.20)
        if p99 >= 0.97:
            # Es reicht bis an den Anschlag: dort braucht es Zeichnung,
            # auch wenn die Flaeche klein ist.
            lichter = max(lichter, 20.0)
        # Was die Helligkeit nach oben schiebt, muss oben wieder Platz
        # bekommen.
        lichter += 0.4 * max(0.0, float(werte.get('brightness', 0)))
        lichter = min(AUTO_LICHTER_MAX, lichter)
        if lichter >= 5.0:
            werte['highlights'] = round(lichter)
            sag(f"Lichter abdunkeln {werte['highlights']:.0f}: "
                f"{100 * hell_anteil:.0f} % des Bildes sind hell, "
                f"die hellsten Stellen bei {p99:.2f}",
                f"Recover highlights {werte['highlights']:.0f}: "
                f"{100 * hell_anteil:.0f} % of the image is bright, "
                f"brightest areas at {p99:.2f}")
        else:
            sag(f"Lichter unverändert: nur {100 * hell_anteil:.0f} % "
                "des Bildes sind hell",
                f"Highlights unchanged: only {100 * hell_anteil:.0f} % "
                "of the image is bright")

    # ---- Tiefen: offene Schatten, aber keine graue Nacht --------------
    dunkel_anteil = float((luma1 <= AUTO_TIEFEN_DUNKEL).mean())
    nacht = dunkel_anteil >= AUTO_NACHT_ANTEIL
    if darf('shadows'):
        tiefen = AUTO_TIEFEN_MAX * min(1.0, dunkel_anteil / 0.30)
        if nacht:
            # Ein Nachthimmel ist dunkel, weil er dunkel IST. Aufgehellt
            # wird er grau und rauscht.
            tiefen = min(tiefen, 15.0)
        if iso_zahl >= 3200:
            tiefen *= 0.5
        elif iso_zahl >= 1600:
            tiefen *= 0.7
        if tiefen >= 5.0:
            werte['shadows'] = round(tiefen)
            zusatz_de = zusatz_en = ""
            if nacht:
                zusatz_de, zusatz_en = " (Nachtszene, zurückhaltend)", \
                    " (night scene, restrained)"
            elif iso_zahl >= 1600:
                zusatz_de = f" (wegen ISO {iso_zahl:.0f} gedämpft)"
                zusatz_en = f" (damped because of ISO {iso_zahl:.0f})"
            sag(f"Tiefen aufhellen {werte['shadows']:.0f}: "
                f"{100 * dunkel_anteil:.0f} % des Bildes sind dunkel" + zusatz_de,
                f"Lift shadows {werte['shadows']:.0f}: "
                f"{100 * dunkel_anteil:.0f} % of the image is dark" + zusatz_en)
        else:
            sag(f"Tiefen unverändert: nur {100 * dunkel_anteil:.0f} % "
                "des Bildes sind dunkel",
                f"Shadows unchanged: only {100 * dunkel_anteil:.0f} % "
                "of the image is dark")

    luma2, anzeige2 = jetzt()

    # ---- Kontrast: nur so viel, wie Luft im Histogramm ist ------------
    # Gemessen am Ausgangsbild: Tiefen und Lichter stauchen den Umfang mit
    # Absicht, und ein Bild, das ihn schon fuellte, soll danach nicht
    # wieder bis an die Raender gestreckt werden. Was sie dem Mittelton
    # nehmen, gibt der Ausgleich unten zurueck.
    p2, p98 = (float(x) for x in np.percentile(luma, (2.0, 98.0)))
    spanne = max(1e-3, p98 - p2)
    if darf('contrast'):
        kontrast = 0.0
        if spanne < AUTO_SPANNE_GENUG:
            k = min(1.45, AUTO_SPANNE_ZIEL / spanne)
            kontrast = max(0.0, min(AUTO_KONTRAST_MAX, 100.0 * math.log2(k)))
        # Tiefen und Lichter nehmen dem Mittelton etwas Biss; ein wenig
        # Kontrast gibt ihn zurueck.
        ausgleich = min(AUTO_KONTRAST_AUSGLEICH,
                        0.15 * (werte.get('shadows', 0)
                                + werte.get('highlights', 0)))
        # Kontrast dreht um die Bildmitte: was darunter liegt, wird
        # dunkler. Nach dem Aufhellen der Tiefen wuerde voller Kontrast das
        # gerade Gewonnene wieder zudruecken, und in einem ueberwiegend
        # dunklen Bild versaenke er alles.
        decke = AUTO_KONTRAST_MAX
        if werte.get('shadows') or werte.get('highlights'):
            decke = min(decke, AUTO_KONTRAST_NACH_TL)
        if nacht:
            decke = min(decke, AUTO_KONTRAST_NACHT)
        gedeckelt = kontrast > decke
        kontrast = min(kontrast, decke)
        ausgeglichen = ausgleich > kontrast
        kontrast = min(decke, max(kontrast, ausgleich))
        # Unter fuenf Punkten sieht man den Unterschied nicht; so ein
        # Vorschlag setzt nur ein Haekchen ohne Wirkung.
        if kontrast >= 5.0:
            werte['contrast'] = round(kontrast)
            if ausgeglichen:
                sag(f"Kontrast {werte['contrast']:+.0f}: gibt dem Mittelton "
                    "nach Tiefen und Lichtern wieder Biss",
                    f"Contrast {werte['contrast']:+.0f}: restores midtone "
                    "punch after shadows and highlights")
            else:
                sag(f"Kontrast {werte['contrast']:+.0f}: Histogramm "
                    f"nutzt nur {spanne:.2f} der Skala"
                    + (" (gedeckelt, damit die Tiefen offen bleiben)"
                       if gedeckelt else ""),
                    f"Contrast {werte['contrast']:+.0f}: histogram "
                    f"uses only {spanne:.2f} of the range"
                    + (" (capped so the shadows stay open)"
                       if gedeckelt else ""))
        else:
            sag(f"Kontrast unverändert: Histogramm nutzt schon {spanne:.2f} der Skala",
                f"Contrast unchanged: histogram already uses {spanne:.2f} of the range")

    # ---- Farbe: Dynamik vor Saettigung --------------------------------
    bunt = float(np.mean(anzeige2.max(axis=2) - anzeige2.min(axis=2)))
    if darf('vibrance'):
        anteil = min(1.0, max(0.0, (0.28 - bunt) / 0.28))
        vib = AUTO_DYNAMIK_MIN + (AUTO_DYNAMIK_MAX - AUTO_DYNAMIK_MIN) * anteil
        # Kontrast hebt die Farbigkeit mit an.
        vib *= max(0.5, 1.0 - werte.get('contrast', 0) / 60.0)
        werte['vibrance'] = round(vib)
        sag(f"Dynamik {werte['vibrance']:+.0f}: Farbabstand liegt bei {bunt:.2f}",
            f"Vibrance {werte['vibrance']:+.0f}: colour spread is {bunt:.2f}")
        if darf('saturation'):
            sag("Sättigung unverändert - die Dynamik hebt blasse Farben, "
                "ohne satte ins Grelle zu treiben",
                "Saturation unchanged - vibrance lifts muted colours "
                "without pushing saturated ones into garishness")
    elif darf('saturation'):
        if bunt >= 0.28:
            sag(f"Sättigung unverändert: Bild ist mit {bunt:.2f} schon farbkräftig",
                f"Saturation unchanged: at {bunt:.2f} the image is already colourful")
        else:
            anteil = (0.28 - bunt) / 0.28
            sat = AUTO_SAETTIGUNG_MAX * min(1.0, max(0.0, anteil))
            # Kontrast hebt die Farbigkeit mit an. Beides voll aufzudrehen
            # ergibt den grellen Eindruck, den wir vermeiden wollen.
            sat *= max(0.4, 1.0 - werte.get('contrast', 0) / 50.0)
            if sat >= 2.0:
                werte['saturation'] = round(sat)
                gedaempft = werte.get('contrast', 0) > 10
                sag(f"Sättigung {werte['saturation']:+.0f}: "
                    f"Farbabstand liegt bei {bunt:.2f}"
                    + (" (wegen des Kontrasts gedämpft)" if gedaempft else ""),
                    f"Saturation {werte['saturation']:+.0f}: "
                    f"colour spread is {bunt:.2f}"
                    + (" (damped because of the contrast)" if gedaempft else ""))

    # ---- Schaerfe: wie viel Struktur traegt das Motiv? ----------------
    if darf('sharpen'):
        weich = cv2.GaussianBlur(luma, (0, 0), 1.6)
        struktur = float(np.std(luma - weich))
        anteil = min(1.0, max(0.0, (struktur - 0.012) / 0.030))
        scharf = (AUTO_SCHAERFE_GLATT
                  + (AUTO_SCHAERFE_DETAIL - AUTO_SCHAERFE_GLATT) * anteil)
        werte['sharpen'] = int(round(scharf))
        ruhig = anteil < 0.34
        sag(f"Schärfe {werte['sharpen']}: Strukturmaß {struktur:.3f}"
            + (" (ruhiges Motiv, zurückhaltend)" if ruhig
               else " (viel Struktur, trägt mehr)"),
            f"Sharpening {werte['sharpen']}: structure measure {struktur:.3f}"
            + (" (calm subject, restrained)" if ruhig
               else " (lots of structure, takes more)"))

    # ---- Entrauschen: nach ISO, nicht nach der Vorschau ---------------
    lum_n, chrom_n = _entrauschen_aus_iso(iso)
    if darf('denoise_l'):
        werte['denoise_l'] = lum_n
        if lum_n <= 0:
            sag(f"Entrauschen aus: ISO {iso} braucht keines",
                f"Noise reduction off: ISO {iso} needs none")
        else:
            sag(f"Entrauschen {lum_n:.0f}: ISO {iso}",
                f"Noise reduction {lum_n:.0f}: ISO {iso}")
    if darf('denoise_c') and lum_n > 0:
        werte['denoise_c'] = chrom_n

    # ---- Verfaerbte Lichter ------------------------------------------
    anteil, am_bild, richtung = lichter_farbstich(basis_linear)
    if anteil > 0.15 and am_bild > 0.0002:
        werte['_hl'] = True
        sag(f"Lichter rekonstruieren: {100 * anteil:.0f} % der "
            "hellsten Stellen sind rosa verfärbt",
            f"Reconstruct highlights: {100 * anteil:.0f} % of the "
            "brightest areas are tinted pink")
    elif anteil > 0:
        sag(f"Lichter in Ordnung: nur {100 * anteil:.0f} % der "
            "hellsten Stellen zeigen einen Farbstich",
            f"Highlights fine: only {100 * anteil:.0f} % of the "
            "brightest areas show a colour cast")

    sag("Weißabgleich unverändert - aus einem Bild lässt sich "
        "nicht entscheiden, ob die Farbstimmung gewollt ist",
        "White balance unchanged - a single image cannot tell whether "
        "the colour mood is intended")
    return werte, grund


# Ab wie vielen Bildern die Punktsymbole der Messkurve verschwinden.
# Darueber liegen die Punkte dichter als ein Pixel und machen aus der
# Kurve ein breites Band.
SYMBOL_GRENZE = 150


def blass(farbe, anteil):
    """
    Dieselbe Farbe, nur durchscheinend (anteil 0..1).

    Damit liegen Band und Schein als Wolke unter den Kurven, ohne eine
    zweite Farbe in das Diagramm zu bringen: Was darunter liegt - Nacht,
    Gitter, die andere Kurve - bleibt sichtbar.
    """
    f = QtGui.QColor(farbe)
    f.setAlpha(max(0, min(255, int(round(255 * anteil)))))
    return f


def stift(farbe, breite=2, style=None):
    """
    Zeichenstift mit runden Enden und Verbindungen.

    Ohne das stossen die Liniensegmente mit eckigen Kanten aneinander,
    was bei einer dicken Linie an jedem Messpunkt als kleine Ecke
    sichtbar wird.
    """
    p = pg.mkPen(farbe, width=breite)
    p.setCapStyle(QtCore.Qt.RoundCap)
    p.setJoinStyle(QtCore.Qt.RoundJoin)
    if style is not None:
        p.setStyle(style)
    return p


def dauer_text(sekunden):
    """Sekunden als m:ss, ab einer Stunde als h:mm:ss."""
    try:
        sek = max(0, int(round(float(sekunden))))
    except (TypeError, ValueError):
        return "--:--"
    std, rest = divmod(sek, 3600)
    mins, sek = divmod(rest, 60)
    if std:
        return f"{std}:{mins:02d}:{sek:02d}"
    return f"{mins}:{sek:02d}"


def videolaenge_text(sekunden, lang='de'):
    """Laenge eines Videos fuer Menschen: "29,4 s", "1:05 min", "1:02:10 h"."""
    try:
        s = max(0.0, float(sekunden))
    except (TypeError, ValueError):
        return "--"
    if s < 60:
        zahl = f"{s:.1f}"
        return (zahl if lang == 'en' else zahl.replace(".", ",")) + " s"
    ganz = int(round(s))
    std, rest = divmod(ganz, 3600)
    mins, sek = divmod(rest, 60)
    if std:
        return f"{std}:{mins:02d}:{sek:02d} h"
    return f"{mins}:{sek:02d} min"


def fortschritt_text(label, fertig, gesamt, start_zeit, zusatz="", lang='de'):
    """
    Statuszeile aus Zaehlerstand, verstrichener Zeit, geschaetzter
    Gesamtdauer und Restzeit.

    Vor dem ersten fertigen Bild gibt es keine Grundlage fuer eine
    Schaetzung - dann wird nur die verstrichene Zeit genannt und nicht
    geraten.
    """
    verstrichen = max(0.0, time.time() - start_zeit)
    kopf = f"{label}: {fertig}/{gesamt}" if gesamt else str(label)
    if zusatz:
        kopf += f" | {zusatz}"
    englisch = (lang == 'en')
    if fertig > 0 and gesamt > 0:
        geschaetzt = verstrichen / fertig * gesamt
        rest = max(0.0, geschaetzt - verstrichen)
        if englisch:
            return (f"{kopf} | {dauer_text(verstrichen)} of approx. "
                    f"{dauer_text(geschaetzt)} | {dauer_text(rest)} left")
        return (f"{kopf} | {dauer_text(verstrichen)} von ca. "
                f"{dauer_text(geschaetzt)} | Rest {dauer_text(rest)}")
    if englisch:
        return f"{kopf} | {dauer_text(verstrichen)} | total duration not yet known"
    return f"{kopf} | {dauer_text(verstrichen)} | Gesamtdauer noch unbekannt"


# ==========================================================================
#  ABLAUF EINES LAUFS
#
#  Waehrend ein Video entsteht, will man drei Dinge auf einen Blick sehen:
#  was erledigt ist, was gerade laeuft, was noch kommt - jeweils mit Zeit.
#  Der Worker meldet seinen Stand als Statuszeile ("Entwicklung: 12/963 |
#  ..."). Daraus wird hier der Ablauf abgeleitet; am Worker selbst aendert
#  sich dafuer nichts.
# ==========================================================================
def status_zerlegen(text):
    """
    Zerlegt eine Statuszeile des Workers.

    Rueckgabe: (Bezeichnung, fertig, gesamt, Zusatz)
    "Entwicklung: 12/963 | 0:10 von ca. 9:00 | Rest 8:50"
        -> ("Entwicklung", 12, 963, "")
    "Schreibe Sidecar: IMG_0001.NEF" -> ("Schreibe Sidecar", 0, 0, "")
    """
    teile = [t.strip() for t in str(text or "").split(" | ")]
    kopf = teile[0]
    zusatz = " | ".join(teile[1:-2]) if len(teile) > 3 else ""
    m = re.match(r"^(.*?):\s*(\d+)\s*/\s*(\d+)$", kopf)
    if m:
        return m.group(1).strip(), int(m.group(2)), int(m.group(3)), zusatz
    return kopf.split(":")[0].rstrip(". ").strip(), 0, 0, zusatz


def status_kurz(text, lang='de'):
    """
    Die Statuszeile ohne die Zeitangaben - die stehen im Ablauf darunter.
    "Entwicklung: 12/963 | 0:10 von ca. 9:00 | Rest 8:50"
        -> "Entwicklung  ·  12 von 963"
    Alles, was nicht nach diesem Muster gebaut ist, bleibt wie es ist.
    """
    teile = [t.strip() for t in str(text or "").split(" | ")]
    if len(teile) < 3:
        return status_sprache(text, lang)
    label, fertig, gesamt, zusatz = status_zerlegen(text)
    kurz = status_sprache(label, lang)
    if gesamt:
        kurz += (f"  ·  {fertig} of {gesamt}" if lang == 'en'
                 else f"  ·  {fertig} von {gesamt}")
    if zusatz:
        kurz += f"  ·  {zusatz}"
    return kurz


# Statusmeldungen ohne Zaehler, die der Worker auf Deutsch schickt. Der
# Worker meldet intern immer deutsch, weil die Ablaufanzeige die Phase am
# deutschen Anfang erkennt (PHASEN); uebersetzt wird erst fuer die Anzeige.
STATUS_EN = (
    ("Vergleichsvideo wird erstellt", "Creating comparison video"),
    ("Erzeuge einmalig ein Basisprofil", "Creating a base profile (only once)"),
    ("Schreibe Sidecar", "Writing sidecar"),
    ("Suche defekte Pixel", "Finding defective pixels"),
)


def status_sprache(text, lang='de'):
    """
    Der Anfang einer Statuszeile in der Sprache der Oberflaeche.
    "Analysiere RAWs: 12/56" -> "Measure RAWs: 12/56" (englisch),
    "Nachkalibrierung 2" -> "Recalibration 2". Unbekanntes bleibt, wie es ist.
    """
    text = str(text or "")
    if lang != 'en':
        return text
    for de, en in STATUS_EN:
        if text.startswith(de):
            return en + text[len(de):]
    for praefix, _k, _de, en in PHASEN:
        if text.startswith(praefix):
            return en + text[len(praefix):]
    return text


# Anfang der Bezeichnung -> (Schluessel, Titel deutsch, Titel englisch)
PHASEN = [
    ("Erzeuge einmalig ein Basisprofil", 'basis', "Basisprofil", "Base profile"),
    ("Suche defekte Pixel", 'pixel', "Defekte Pixel suchen", "Find dead pixels"),
    ("Lese Daten", 'lesen', "Bilder messen", "Measure frames"),
    ("Analysiere RAWs", 'analyse', "RAWs messen", "Measure RAWs"),
    ("Schreibe Sidecar", 'schreiben', "Profile schreiben", "Write profiles"),
    ("Entwicklung", 'entwicklung', "Entwicklung", "Development"),
    ("Messe Ergebnis", 'messung', "Ergebnis messen", "Measure result"),
    ("Nachkalibrierung", 'kalib', "Nachkalibrierung", "Recalibration"),
    ("Analysiere Kamera-Wackeln", 'stab', "Stabilisierung", "Stabilisation"),
    ("Rendere Video", 'video', "Video rendern", "Render video"),
    ("Rohfassung", 'roh', "Rohfassung", "Plain version"),
    ("Vergleichsvideo", 'vergleich', "Vergleichsvideo", "Comparison video"),
    ("Schnellvorschau lesen", 'schnell_lesen', "Vorschaubilder lesen", "Read previews"),
    ("Schnellvorschau Video", 'schnell_video', "Video erzeugen", "Encode video"),
]


def phase_titel(key, lang='de'):
    for _anfang, k, de, en in PHASEN:
        if k == key:
            return en if lang == 'en' else de
    return str(key)


def phase_schluessel(label):
    """Zu welchem Schritt gehoert diese Bezeichnung? Unbekanntes bildet
    einen eigenen Schritt und wird unter seinem Namen gezeigt."""
    for anfang, key, _de, _en in PHASEN:
        if str(label).startswith(anfang):
            return key
    return str(label)


def ablauf_plan(params):
    """
    Die Schritte, die ein Lauf voraussichtlich durchlaeuft.

    Nur eine Vorschau fuer die Anzeige: kommt ein Schritt nicht vor, wird
    er als "nicht noetig" gezeigt, kommt ein unerwarteter hinzu, reiht er
    sich ein. Der Worker richtet sich nicht nach diesem Plan.
    """
    p = params or {}
    modus = p.get('mode', 'normal')
    if modus == 'plain':
        return ['roh']
    if modus == 'compare':
        return ['vergleich']
    if modus == 'schnell':
        return ['schnell_lesen', 'schnell_video']
    if modus == 'preview':
        return []
    video = bool(p.get('make_video', True))
    entflackern = bool(p.get('entflackern', True))
    if p.get('format') != 'raw':
        plan = ['lesen'] if entflackern else []
        if video and p.get('stabilize'):
            plan.append('stab')
        if video:
            plan.append('video')
        return plan
    if p.get('raw_mode') == 'pass1':
        return ['analyse', 'schreiben'] if entflackern else ['schreiben']
    if p.get('engine') == 'lr':
        # Lightroom entwickelt selbst; Purelapse misst den Export
        plan = ['messung'] if entflackern else []
        if video and p.get('stabilize'):
            plan.append('stab')
        if video:
            plan.append('video')
        return plan
    plan = ['entwicklung', 'messung'] if entflackern else ['entwicklung']
    try:
        if entflackern and int(p.get('calib_rounds', 2)) > 0:
            plan.append('kalib')
    except (TypeError, ValueError):
        pass
    if video and p.get('stabilize'):
        plan.append('stab')
    if video:
        plan.append('video')
    return plan


class Ablauf:
    """
    Der zeitliche Ablauf eines Laufs.

    Zustaende je Schritt: 'offen', 'aktiv', 'fertig', 'entfallen', 'fehler'.
    Reine Buchfuehrung ohne Oberflaeche - gezeichnet wird in AblaufLeiste.
    """

    def __init__(self, plan=None, jetzt=None):
        self.start = time.time() if jetzt is None else jetzt
        self.ende = None
        self.erfolg = None
        self.schritte = [self._neu(k) for k in (plan or [])]

    @staticmethod
    def _neu(key):
        return {'key': key, 'zustand': 'offen', 'dauer': 0.0, 'seit': None,
                'beginn': None, 'ende': None, 'label': "", 'teil_seit': None,
                'fertig': 0, 'gesamt': 0, 'runde': 0}

    def aktiver(self):
        for s in self.schritte:
            if s['zustand'] == 'aktiv':
                return s
        return None

    def melde(self, label, fertig=0, gesamt=0, jetzt=None):
        """Eine Statuszeile ist eingetroffen."""
        if self.ende is not None or not label:
            return
        jetzt = time.time() if jetzt is None else jetzt
        key = phase_schluessel(label)
        # Die Messungen nach einer Nachkalibrierung gehoeren zu dieser.
        if key == 'messung' and any(s['key'] == 'kalib' and s['zustand'] != 'offen'
                                    for s in self.schritte):
            key = 'kalib'
        akt = self.aktiver()
        if akt is None or akt['key'] != key:
            if akt is not None:
                self._beenden(akt, 'fertig', jetzt)
            idx = next((i for i, s in enumerate(self.schritte) if s['key'] == key), None)
            if idx is None:
                # Unerwarteter Schritt: hinter den letzten begonnenen.
                idx = 0
                for i, s in enumerate(self.schritte):
                    if s['zustand'] != 'offen':
                        idx = i + 1
                self.schritte.insert(idx, self._neu(key))
            for s in self.schritte[:idx]:
                if s['zustand'] == 'offen':
                    s['zustand'] = 'entfallen'
            akt = self.schritte[idx]
            akt['zustand'] = 'aktiv'
            akt['seit'] = jetzt
            if akt['beginn'] is None:
                akt['beginn'] = jetzt
            akt['label'] = ""
        if akt['label'] != label:
            # Neuer Teilschritt: die Restzeit rechnet ab hier.
            akt['label'] = label
            akt['teil_seit'] = jetzt
            m = re.search(r"(\d+)\s*$", str(label))
            if key == 'kalib' and m and str(label).startswith("Nachkalibrierung"):
                akt['runde'] = int(m.group(1))
        akt['fertig'], akt['gesamt'] = int(fertig or 0), int(gesamt or 0)

    def _beenden(self, s, zustand, jetzt):
        if s['seit'] is not None:
            s['dauer'] += max(0.0, jetzt - s['seit'])
        s['seit'] = None
        s['ende'] = jetzt
        s['zustand'] = zustand

    def abschliessen(self, erfolg=True, jetzt=None):
        """Der Lauf ist zu Ende - gut oder nicht."""
        if self.ende is not None:
            return
        jetzt = time.time() if jetzt is None else jetzt
        akt = self.aktiver()
        if akt is not None:
            self._beenden(akt, 'fertig' if erfolg else 'fehler', jetzt)
        if erfolg:
            for s in self.schritte:
                if s['zustand'] == 'offen':
                    s['zustand'] = 'entfallen'
        self.ende = jetzt
        self.erfolg = bool(erfolg)

    def dauer(self, s, jetzt=None):
        """Bisherige Dauer eines Schritts in Sekunden."""
        jetzt = time.time() if jetzt is None else jetzt
        laufend = (jetzt - s['seit']) if s['seit'] is not None else 0.0
        return max(0.0, s['dauer'] + laufend)

    def rest(self, s, jetzt=None):
        """Geschaetzte Restzeit des laufenden Teilschritts, oder None."""
        if s['zustand'] != 'aktiv' or s['teil_seit'] is None:
            return None
        if s['fertig'] <= 0 or s['gesamt'] <= 0:
            return None
        jetzt = time.time() if jetzt is None else jetzt
        je = max(0.0, jetzt - s['teil_seit']) / s['fertig']
        return max(0.0, je * (s['gesamt'] - s['fertig']))

    def gesamt_dauer(self, jetzt=None):
        ende = self.ende if self.ende is not None else (
            time.time() if jetzt is None else jetzt)
        return max(0.0, ende - self.start)


def uhrzeit(zeitpunkt):
    """Sekunden seit 1970 als Uhrzeit HH:MM."""
    try:
        return datetime.datetime.fromtimestamp(float(zeitpunkt)).strftime("%H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "--:--"


def ablauf_texte(ablauf, s, lang='de', jetzt=None):
    """
    Beschriftung eines Schritts fuer die Anzeige.
    Rueckgabe: (Titelzeile, Zeitzeile, Hinweis fuer den Tooltip)
    """
    en = (lang == 'en')
    titel = phase_titel(s['key'], lang)
    if s['runde'] and s['zustand'] == 'aktiv':
        titel += f" ({'round' if en else 'Runde'} {s['runde']})"
    z = s['zustand']
    d = dauer_text(ablauf.dauer(s, jetzt))
    tip = ""
    if s['beginn'] is not None:
        tip = (f"started {uhrzeit(s['beginn'])}" if en
               else f"begonnen {uhrzeit(s['beginn'])}")
        if s['ende'] is not None and z != 'aktiv':
            tip += (f", finished {uhrzeit(s['ende'])}" if en
                    else f", beendet {uhrzeit(s['ende'])}")
    if z == 'fertig':
        return ("✓  " + titel,
                f"{d}  ·  {'until' if en else 'bis'} {uhrzeit(s['ende'])}", tip)
    if z == 'aktiv':
        rest = ablauf.rest(s, jetzt)
        zeit = f"{'for' if en else 'seit'} {d}"
        if rest is not None:
            zeit += (f"  ·  approx. {dauer_text(rest)} left" if en
                     else f"  ·  Rest ca. {dauer_text(rest)}")
        if s['gesamt']:
            tip += f"\n{s['fertig']} / {s['gesamt']}"
        return ("●  " + titel, zeit, tip.strip())
    if z == 'fehler':
        return ("✕  " + titel,
                f"{'stopped after' if en else 'abgebrochen nach'} {d}", tip)
    if z == 'entfallen':
        return ("–  " + titel, "not needed" if en else "nicht nötig", tip)
    return ("○  " + titel, "pending" if en else "steht aus", tip)


def ablauf_kopf(ablauf, lang='de', jetzt=None):
    """Die Zeile rechts neben dem Status: Beginn, Dauer, Ende."""
    if ablauf is None:
        return ""
    en = (lang == 'en')
    d = dauer_text(ablauf.gesamt_dauer(jetzt))
    if ablauf.ende is None:
        return (f"started {uhrzeit(ablauf.start)}  ·  running for {d}" if en
                else f"gestartet {uhrzeit(ablauf.start)}  ·  läuft seit {d}")
    return (f"{uhrzeit(ablauf.start)} – {uhrzeit(ablauf.ende)}  ·  took {d}" if en
            else f"{uhrzeit(ablauf.start)} – {uhrzeit(ablauf.ende)}  ·  Dauer {d}")


# ==========================================================================
#  PROTOKOLL
#
#  Jede Meldung bekommt Datum und Uhrzeit. Ueberschriften, Warnungen,
#  Fehler und Erfolgsmeldungen sind farblich abgesetzt, lange Befehlszeilen
#  treten zurueck. Der Wortlaut der Meldungen bleibt, wie er ist.
# ==========================================================================
LOG_PROMPT = "purelapse@engine:~$"


def log_art(zeile):
    """Ordnet eine Protokollzeile ein. Rueckgabe: (Art, anzuzeigender Text)"""
    roh = str(zeile).rstrip()
    if roh.startswith(LOG_PROMPT):
        text = roh[len(LOG_PROMPT):].strip()
        gross = text.upper()
        if "FEHLER" in gross or "ABBRUCH" in gross:
            return 'fehler', text
        return 'kopf', text
    eingerueckt = roh.startswith("    ") or roh.startswith("\t")
    text = roh.strip()
    if text.startswith("> "):
        text = text[2:].strip()
    elif text == ">":
        text = ""
    gross = text.upper()
    if gross.startswith("[FEHLER]") or gross.startswith("FEHLER") or gross.startswith("ERROR"):
        return 'fehler', text
    if gross.startswith(("WARNUNG", "ACHTUNG", "WARNING")):
        return 'warnung', text
    if eingerueckt:
        return 'fort', text
    if ("ffmpeg" in text and " -" in text) or "-cli" in text and " -" in text:
        return 'befehl', text
    if (text.startswith(("Fertig", "Erfolg", "Ziel erreicht", "Done", "Target reached"))
            or "✔" in text or "erfolgreich" in text.lower()):
        return 'ok', text
    return 'text', text


LOG_ZEICHEN = {'fehler': "✕ ", 'warnung': "⚠ ", 'ok': "✓ ",
               'kopf': "▸ "}


def log_stempel(wann):
    """Datum und Uhrzeit einer Meldung: 16.11. 21:04:13"""
    return wann.strftime("%d.%m. %H:%M:%S")


def log_html(msg, wann, farben):
    """
    Eine Meldung als HTML fuer das Protokollfenster.

    Die erste Zeile traegt Datum und Uhrzeit, Folgezeilen sind eingerueckt.
    Leerzeilen, die bisher nur als Abstand dienten, entfallen - den
    Abstand macht jetzt die Ueberschrift selbst.
    """
    t = farben
    farbe = {'kopf': t['text'], 'fehler': t['err'], 'warnung': t['warn'],
             'ok': t['ok'], 'befehl': t['faint'], 'fort': t['dim'],
             'text': t['log_fg']}
    stempel = log_stempel(wann)
    leer = "&nbsp;" * len(stempel)
    aus = []
    erste = True
    for zeile in str(msg).split("\n"):
        if not zeile.strip():
            continue
        art, text = log_art(zeile)
        if not text:
            continue
        inhalt = html.escape(LOG_ZEICHEN.get(art, "") + text).replace("  ", "&nbsp; ")
        if art == 'fort':
            inhalt = "&nbsp;&nbsp;" + inhalt
        fett = "font-weight:bold;" if art in ('kopf', 'fehler') else ""
        kopf = (f'<span style="color:{t["faint"]};">{stempel}</span>'
                if erste else leer)
        aus.append(f'{kopf}&nbsp;&nbsp;<span style="color:{farbe[art]};{fett}">'
                   f'{inhalt}</span>')
        erste = False
    return "<br>".join(aus)


# ==========================================================================
#  PARALLELE ENTWICKLUNG
#
#  ART und RawTherapee parallelisieren die Entwicklung EINES Bildes intern.
#  Das skaliert aber nur bis etwa vier bis acht Threads: Teile der Kette
#  sind einstraengig, und am Ende jeder Stufe warten alle Threads
#  aufeinander. Mehrere Prozesse mit je wenigen Threads lasten eine
#  vielkernige Maschine deshalb deutlich besser aus als ein Prozess, der
#  alle Kerne bekommt.
#
#  Begrenzt wird das von drei Dingen: der eingestellten Kernzahl, dem
#  freien Arbeitsspeicher (jede Instanz haelt ein ganzes RAW samt
#  Arbeitspuffern) und der Anzahl der Bilder.
# ==========================================================================
THREADS_PRO_PROZESS = 4      # Zielgroesse je Instanz
VIDEO_THREADS_MAX = 4        # Vorauslesen beim Rendern; mehr kostet nur Speicher
DT_MAX_PROZESSE = 4          # darktable-cli: mehr bringt auf einer Grafikkarte nichts
DT_GB_PRO_PROZESS = 3.0      # darktable-cli braucht mehr Speicher als ART
DT_ZEITLIMIT_S = 600         # haengt ein darktable-cli laenger, wird es beendet
# Scheitern die ersten Aufrufe ALLE, liegt es nicht an den Bildern,
# sondern daran, dass darktable gar nicht erst hochkommt. Dann hat es
# keinen Sinn, noch 1400 weitere Male dasselbe zu versuchen.
DT_FRUEH_ABBRUCH = 8         # so viele Fehlstarts in Folge genuegen
GB_PRO_PROZESS = 2.5         # Schaetzung des Speicherbedarfs je Instanz
MAX_PROZESSE = 8             # darueber bringt es erfahrungsgemaess nichts
# Auswahl in der Oberflaeche; 0 bedeutet "automatisch"
PROZESS_WAHL = [0, 1, 2, 3, 4, 6, 8]


def cache_ordner():
    """Zwischenspeicher von Purelapse (keine Einstellungen, nur Wegwerfbares)."""
    if os.name == 'nt':
        basis = os.environ.get('LOCALAPPDATA') or os.path.expanduser("~")
        return os.path.join(basis, "purelapse", "cache")
    basis = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser("~/.cache")
    return os.path.join(basis, "purelapse")


def freier_speicher_gb():
    """Verfuegbarer Arbeitsspeicher in GiB, oder None wenn unbekannt."""
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for zeile in f:
                if zeile.startswith("MemAvailable:"):
                    return int(zeile.split()[1]) / (1024.0 * 1024.0)
    except (OSError, ValueError, IndexError):
        pass
    if sys.platform.startswith("win"):
        # Windows kennt /proc/meminfo nicht; ohne diese Abfrage liefe die
        # Entwicklung dort ohne Speichergrenze.
        try:
            import ctypes

            class _Speicher(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = _Speicher()
            m.dwLength = ctypes.sizeof(_Speicher)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.ullAvailPhys / (1024.0 ** 3)
        except Exception:
            pass
    return None


# ==========================================================================
#  GLEICHZEITIGES MESSEN
#
#  Die Messungen (RAWs in Pass 1, entwickelte JPGs in Pass 2) laufen auf
#  mehreren Kernen. An den ZAHLEN aendert das nichts: jedes Bild wird von
#  derselben Funktion auf dieselbe Weise vermessen wie im Einzellauf, nur
#  eben mehrere zugleich, und die Ergebnisse stehen in Bildreihenfolge.
#
#  Bewusst NICHT gemacht: die Bilder verkleinert zu dekodieren. Das waere
#  noch einmal deutlich schneller, wuerde aber die Messwerte veraendern -
#  und an denen haengt die Entflackerung.
# ==========================================================================
# Unter dieser Streuung (EV) gilt das Ergebnis als ruhig.
RESTFLACKERN_ZIEL = 0.008
MESS_THREADS_MAX = 8          # darueber bremst die Platte, nicht der Rechner
MESS_MB_JE_BILD = 450         # Arbeitsspeicher, den ein Bild beim Messen belegt


def mess_threads(kerne, frei_gb=None):
    """Wie viele Bilder gleichzeitig vermessen werden."""
    n = max(1, min(int(kerne or 1), MESS_THREADS_MAX))
    if frei_gb is None:
        frei_gb = freier_speicher_gb()
    if frei_gb:
        # hoechstens die Haelfte des freien Speichers belegen
        n = min(n, max(1, int(frei_gb * 1024 * 0.5 // MESS_MB_JE_BILD)))
    return n


def parallel_messen(funktion, argumente, threads, pruefe_abbruch=None, melde=None):
    """
    Ruft funktion(*argument) fuer jedes Argument auf, mehrere zugleich.

    Die Ergebnisliste hat dieselbe Reihenfolge wie die Argumente. Ein
    Abbruch wird alle Viertelsekunde geprueft und nimmt die noch nicht
    begonnenen Messungen zurueck.
    """
    n = len(argumente)
    ergebnisse = [None] * n
    if threads <= 1 or n < 2:
        for i, a in enumerate(argumente):
            if pruefe_abbruch:
                pruefe_abbruch()
            ergebnisse[i] = funktion(*a)
            if melde:
                melde(i + 1, n)
        return ergebnisse
    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
        auftraege = [pool.submit(funktion, *a) for a in argumente]
        try:
            for i, auftrag in enumerate(auftraege):
                while True:
                    if pruefe_abbruch:
                        pruefe_abbruch()
                    try:
                        ergebnisse[i] = auftrag.result(timeout=0.25)
                        break
                    except concurrent.futures.TimeoutError:
                        continue
                if melde:
                    melde(i + 1, n)
        except BaseException:
            for auftrag in auftraege:
                auftrag.cancel()
            raise
    return ergebnisse


def prozess_anzahl(n_bilder, kerne, wunsch=0, frei_gb=None):
    """
    Wie viele CLI-Prozesse parallel laufen sollen.

    wunsch=0 heisst automatisch. frei_gb nur fuer die Pruefungen
    einsetzbar; normalerweise wird der Wert selbst ermittelt.
    """
    kerne = max(1, int(kerne))
    n_bilder = max(0, int(n_bilder))
    if n_bilder == 0:
        return 1
    if wunsch and int(wunsch) > 0:
        jobs = int(wunsch)
    else:
        jobs = max(1, kerne // THREADS_PRO_PROZESS)
    jobs = min(jobs, MAX_PROZESSE, kerne, n_bilder)
    if frei_gb is None:
        frei_gb = freier_speicher_gb()
    if frei_gb:
        jobs = min(jobs, max(1, int(frei_gb // GB_PRO_PROZESS)))
    return max(1, jobs)


def bilder_aufteilen(files, jobs):
    """
    Verteilt die Bilder reihum auf die Prozesse: files[i::jobs].

    Reihum und nicht in zusammenhaengenden Bloecken, damit jeder Prozess
    eine Mischung aus hellen und dunklen Aufnahmen bekommt. Bei Bloecken
    haette bei einer Nachtsequenz ein Prozess alle langsamen Bilder und
    waere lange nach den anderen noch beschaeftigt.
    """
    jobs = max(1, int(jobs))
    teile = [files[i::jobs] for i in range(jobs)]
    return [t for t in teile if t]


# Windows begrenzt eine Befehlszeile auf 32767 Zeichen. Mit 900 Bildern
# zu je 60 Zeichen Pfad laege ein einzelner Aufruf weit darueber, und die
# Engine startete gar nicht ("Dateiname oder Erweiterung ist zu lang").
# Unter Linux liegt die Grenze bei mehreren Megabyte - dort keine Teilung.
KOMMANDO_MAX = 30000 if os.name == 'nt' else None


def befehls_wellen(kopf, teile, max_laenge=None):
    """
    Teilt die Bildlisten der Prozesse so, dass keine Befehlszeile zu lang wird.

    kopf        Programm und Schalter vor den Bildern
    teile       je Prozess eine Liste von Bildern (siehe bilder_aufteilen)
    max_laenge  hoechstens so viele Zeichen je Befehlszeile; None = beliebig

    Rueckgabe: Liste von Wellen; jede Welle ist eine Liste von Befehlen, die
    gleichzeitig laufen. Ohne Grenze ist es genau eine Welle wie bisher.
    """
    if not max_laenge:
        return [[list(kopf) + list(t) for t in teile]]
    stuecke = []
    for teil in teile:
        eigene, aktuell = [], []
        laenge = len(subprocess.list2cmdline(list(kopf)))
        for bild in teil:
            zusatz = len(subprocess.list2cmdline([bild])) + 1
            if aktuell and laenge + zusatz > max_laenge:
                eigene.append(aktuell)
                aktuell = []
                laenge = len(subprocess.list2cmdline(list(kopf)))
            aktuell.append(bild)
            laenge += zusatz
        if aktuell:
            eigene.append(aktuell)
        stuecke.append(eigene)
    wellen = []
    for k in range(max((len(e) for e in stuecke), default=0)):
        wellen.append([list(kopf) + e[k] for e in stuecke if k < len(e)])
    return wellen


def find_dri_device(art="vaapi", knoten=None):
    """
    Der Render-Knoten der Karte, die diese Beschleunigung kann.

    Stecken zwei Karten im Rechner, ist der erste Knoten (renderD128)
    oft die falsche Adresse: Bei einer NVIDIA-Karte im ersten Steckplatz
    und einer Intel-Einheit im Prozessor gehoert renderD128 der NVIDIA-
    Karte - FFmpeg fragt sie dann nach QuickSync und bekommt "Error
    during set display" zu hoeren.

    QuickSync gibt es nur von Intel; ohne Intel-Knoten also None, dann
    bleibt die Geraeteangabe weg. VAAPI koennen AMD und Intel, NVIDIA
    nicht (dafuer braeuchte es nvidia-vaapi-driver) - lieber die
    eigenstaendige AMD-Karte als die Einheit im Prozessor.
    """
    liste = dri_knoten() if knoten is None else list(knoten)
    for wunsch in (('intel',) if art == 'qsv' else ('amd', 'intel')):
        # Erst ein Knoten, den dieser Prozess auch oeffnen darf. Fehlt dem
        # Benutzer die Gruppe "render", ist die Geraetedatei zwar da, aber
        # FFmpeg bekommt sie nicht auf. Gibt es keinen zugaenglichen,
        # bleibt es beim ersten passenden - dann sagt der Selbsttest, was
        # los ist, statt dass die Geraeteangabe stillschweigend wegfaellt.
        for nur_nutzbare in (True, False):
            for pfad, hersteller in liste:
                if hersteller == wunsch and (not nur_nutzbare or dri_nutzbar(pfad)):
                    return pfad
    if art == 'qsv':
        return None
    # Unbekannter Hersteller (etwa eine virtuelle Karte): der erste Knoten,
    # der nicht von NVIDIA ist. Sonst bleibt es beim ueblichen Namen.
    for pfad, hersteller in liste:
        if hersteller != 'nvidia':
            return pfad
    return "/dev/dri/renderD128"


def dri_nutzbar(pfad):
    """
    Darf dieser Prozess den Render-Knoten oeffnen?

    Auf einem frisch eingerichteten Rechner fehlt dem Benutzer haeufig die
    Gruppe "render" (auf aelteren Systemen "video"). Die Geraetedatei
    liegt dann da und wird gefunden, aufbekommen tut FFmpeg sie aber
    nicht - und meldet dasselbe nichtssagende "Device creation failed"
    wie bei einer fehlenden Laufzeit.
    """
    try:
        return os.access(pfad, os.R_OK | os.W_OK)
    except OSError:
        return False


def dri_rechte_fehlen(art="vaapi", knoten=None):
    """
    Gibt es zwar eine passende Karte, aber keinen Knoten dazu, den dieser
    Prozess oeffnen darf? Dann liegt es an den Rechten, nicht am Treiber.
    """
    liste = dri_knoten() if knoten is None else list(knoten)
    wunsch = ('intel',) if art == 'qsv' else ('amd', 'intel')
    passend = [p for p, h in liste if h in wunsch]
    return bool(passend) and not any(dri_nutzbar(p) for p in passend)


def dri_knoten(sys_wurzel="/sys/class/drm", dev_wurzel="/dev/dri"):
    """
    Alle Render-Knoten des Rechners mit ihrem Hersteller, nach Nummer
    geordnet: [("/dev/dri/renderD128", "nvidia"), ...].

    Wer zu welchem Knoten gehoert, steht in der Kennung des Herstellers
    unter /sys/class/drm/renderD*/device/vendor. Unter Windows gibt es
    das alles nicht - dann ist die Liste leer.
    """
    hersteller = {'0x8086': 'intel', '0x1002': 'amd', '0x1022': 'amd',
                  '0x10de': 'nvidia', '0x1af4': 'virtio'}
    aus = []
    try:
        # Nach der Nummer, nicht nach dem Namen: renderD128 und renderD1280
        # stuenden alphabetisch nebeneinander, obwohl 1280 weit hinten liegt.
        namen = sorted((n for n in os.listdir(sys_wurzel) if n.startswith("renderD")),
                       key=lambda n: ((0, int(n[7:]), "") if n[7:].isdigit()
                                      else (1, 0, n)))
    except OSError:
        return aus
    for name in namen:
        pfad = os.path.join(dev_wurzel, name)
        if not os.path.exists(pfad):
            continue
        try:
            with open(os.path.join(sys_wurzel, name, "device", "vendor"),
                      encoding="utf-8") as f:
                kennung = f.read().strip().lower()
        except OSError:
            kennung = ""
        aus.append((pfad, hersteller.get(kennung, "")))
    return aus


# ==========================================================================
#  WELCHER TEIL FEHLT?
#
#  Scheitert ein Hardware-Codec, meldet FFmpeg meist nur "Device creation
#  failed" - und das heisst alles Moegliche. Die Stuecke, auf die es
#  ankommt, liegen aber als Dateien auf der Platte und lassen sich
#  nachsehen, ohne irgendetwas zu starten:
#    - der VA-API-Treiber zur gefundenen Karte (iHD, i965, radeonsi ...)
#    - die Laufzeit, die QuickSync zusaetzlich braucht (oneVPL bzw. MFX)
#  Fehlt eines davon, nennt Purelapse das Paket beim Namen, statt den
#  Nutzer raten zu lassen. Der Kerneltreiber (i915, amdgpu) ist etwas
#  anderes und fast immer da - er steht in /sys und wird mitgelesen.
# ==========================================================================
VAAPI_TREIBER = {'intel': ("iHD_drv_video.so", "i965_drv_video.so"),
                 'amd': ("radeonsi_drv_video.so", "r600_drv_video.so"),
                 'nvidia': ("nvidia_drv_video.so",),
                 'virtio': ("virtio_gpu_drv_video.so",)}
# Die Laufzeit hinter QuickSync. libmfx-gen ist die neue (oneVPL),
# libmfx die alte - eine von beiden muss da sein.
QSV_LAUFZEIT = ("libmfx-gen.so.1.2", "libmfx-gen.so", "libvpl.so.2",
                "libmfx.so.1", "libmfx.so")
# Paketnamen nur dort, wo sie sicher stimmen. Sonst beschreibt Purelapse,
# was fehlt, und nennt keinen Namen - ein falscher Name ist schlimmer als
# gar keiner.
PAKETE = {
    'debian': {'intel': "intel-media-va-driver-non-free", 'amd': "mesa-va-drivers",
               'qsv': "libmfx-gen1.2"},
    'arch':   {'intel': "intel-media-driver", 'amd': "libva-mesa-driver",
               'qsv': "vpl-gpu-rt (zusammen mit libvpl)"},
}


def treiber_orte(umgebung=None):
    """Verzeichnisse, in denen die VA-API-Treiber liegen koennen."""
    umg = os.environ if umgebung is None else umgebung
    orte = []
    eigen = umg.get("LIBVA_DRIVERS_PATH", "")
    orte.extend(p for p in eigen.split(os.pathsep) if p)
    orte.extend(["/usr/lib/x86_64-linux-gnu/dri", "/usr/lib64/dri", "/usr/lib/dri",
                 "/usr/lib/aarch64-linux-gnu/dri", "/usr/local/lib/dri",
                 "/usr/lib/x86_64-linux-gnu/dri-nonfree"])
    return orte


def bibliotheks_orte():
    """Verzeichnisse, in denen die Laufzeitbibliotheken liegen koennen."""
    return ["/usr/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib",
            "/usr/lib/aarch64-linux-gnu", "/usr/local/lib"]


def _datei_finden(namen, orte):
    """Der erste Treffer aus 'namen' in einem der Verzeichnisse - sonst None."""
    for ort in orte:
        for name in namen:
            pfad = os.path.join(ort, name)
            if os.path.exists(pfad):
                return pfad
    return None


def vaapi_treiber_fehlt(hersteller, orte=None):
    """True, wenn zu dieser Kartenart kein VA-API-Treiber auf der Platte liegt."""
    namen = VAAPI_TREIBER.get(hersteller)
    if not namen:
        return False          # unbekannte Karte: nichts behaupten
    return _datei_finden(namen, treiber_orte() if orte is None else list(orte)) is None


def qsv_laufzeit_fehlt(orte=None):
    """True, wenn die Laufzeit hinter QuickSync nirgends zu finden ist."""
    return _datei_finden(QSV_LAUFZEIT,
                         bibliotheks_orte() if orte is None else list(orte)) is None


def distribution(pfad="/etc/os-release"):
    """'debian', 'arch' oder "" - wonach sich die Paketnamen richten."""
    try:
        with open(pfad, encoding="utf-8", errors="ignore") as f:
            text = f.read().lower()
    except OSError:
        return ""
    kennungen = set()
    for zeile in text.splitlines():
        if zeile.startswith(("id=", "id_like=")):
            kennungen.update(zeile.split("=", 1)[1].strip('"\' ').split())
    for familie in ('debian', 'arch'):
        if familie in kennungen:
            return familie
    if kennungen & {'ubuntu', 'linuxmint', 'pop'}:
        return 'debian'
    if kennungen & {'manjaro', 'endeavouros'}:
        return 'arch'
    return ""


def _paket(was, distro=None):
    """Der Paketname, wenn er sicher ist - sonst ""."""
    return PAKETE.get(distribution() if distro is None else distro, {}).get(was, "")


HERSTELLER_NAME = {'intel': "Intel", 'amd': "AMD", 'nvidia': "NVIDIA",
                   'virtio': "virtio"}


def treiber_diagnose(hw, knoten=None, distro=None, lang='de'):
    """
    Was auf diesem Rechner fehlt, damit dieser Hardware-Codec arbeiten
    kann - als kurzer Satz, oder "" wenn nichts auffaellt.

    Geprueft wird nur, was sich ohne Start eines Programms feststellen
    laesst: ob zur gefundenen Karte ueberhaupt ein VA-API-Treiber auf der
    Platte liegt und ob die Laufzeit hinter QuickSync da ist. Ein leeres
    Ergebnis heisst deshalb nicht "alles in Ordnung", sondern "daran
    liegt es jedenfalls nicht".
    """
    en = (lang == 'en')
    if os.name == 'nt' or hw not in ('qsv', 'vaapi'):
        return ""              # NVENC laeuft nicht ueber VA-API
    liste = dri_knoten() if knoten is None else list(knoten)
    wunsch = ('intel',) if hw == 'qsv' else ('amd', 'intel')
    karten = [h for _, h in liste if h in wunsch]
    if liste and not karten:
        if hw == 'qsv':
            return ("This machine has no graphics chip that can do it - QuickSync "
                    "only exists from Intel." if en else
                    "In diesem Rechner steckt keine Grafikeinheit, die das kann - "
                    "QuickSync gibt es nur von Intel.")
        return ("This machine has no graphics chip that can do it." if en else
                "In diesem Rechner steckt keine Grafikeinheit, die das kann.")
    fehlt = []
    for hersteller in dict.fromkeys(karten):
        if vaapi_treiber_fehlt(hersteller):
            name = HERSTELLER_NAME.get(hersteller, hersteller)
            paket = _paket(hersteller, distro)
            fehlt.append((f"the VA-API driver for the {name} chip" if en else
                          f"der VA-API-Treiber für die Grafikeinheit von {name}")
                         + ((f" (package {paket})" if en else f" (Paket {paket})")
                            if paket else ""))
    if hw == 'qsv' and qsv_laufzeit_fehlt():
        paket = _paket('qsv', distro)
        fehlt.append(("the QuickSync runtime oneVPL/MFX" if en else
                      "die QuickSync-Laufzeit oneVPL/MFX")
                     + ((f" (package {paket})" if en else f" (Paket {paket})")
                        if paket else ""))
    if not fehlt:
        return ""
    if en:
        return "This machine is missing " + " and ".join(fehlt) + "."
    return "Auf diesem Rechner fehlt " + " und ".join(fehlt) + "."


# ==========================================================================
#  VIDEO-CODECS
#
#  Eine Tabelle statt verstreuter if/elif-Ketten: Beschriftung, FFmpeg-
#  Aufruf, Groessenschaetzung und Selbsttest lesen alle aus derselben Zeile.
#
#  WICHTIG: Der Index ist Teil der gespeicherten Einstellungen
#  (codec_idx in der Konfigurationsdatei und in der Warteschlange).
#  Neue Codecs deshalb nur ANHAENGEN, niemals dazwischen einfuegen.
#
#  Felder
#    label  Text in der Auswahlliste
#    enc    FFmpeg-Encoder
#    args   Funktion(crf) -> zusaetzliche Argumente
#    pix    erzwungenes Pixelformat hinter den Encoder-Argumenten
#    pre    Argumente VOR "-i" (Geraeteauswahl bei VAAPI)
#    vf     Filterkette, falls die Bilder in den Grafikspeicher muessen
#    ext    Dateiendung des Containers (ProRes passt nicht in MP4)
#    mult   Faktor fuer die Dateigroessen-Schaetzung
#    hw     None = reine CPU (kein Selbsttest), sonst Art der Beschleunigung
#    fb     Index des CPU-Codecs, auf den zurueckgefallen wird
# ==========================================================================
# QuickSync an die Intel-Einheit binden. "child_device" ist der Weg, der
# wirklich den Knoten waehlt - die Kurzform "qsv=hw:<pfad>" liest FFmpeg als
# Namen der MFX-Fassung und oeffnet den Knoten gar nicht erst.
QSV_GERAET = ["-init_hw_device", "qsv=hw,child_device=@DRI@",
              "-filter_hw_device", "hw"]


def _args_x26x(crf):
    # "slow" statt "fast": bei gleicher Qualitaetsstufe sichtbar weniger
    # Artefakte in feinen Strukturen (Wolken, Laub), kostet nur Kodierzeit.
    return ["-preset", "slow", "-crf", crf]


def _args_nvenc(crf):
    # p6 statt p4: gruendlichere Bewegungssuche, auf jeder NVENC-Generation
    # verfuegbar, die p4 kennt.
    return ["-preset", "p6", "-cq", crf]


def _args_nvenc10(crf):
    return _args_nvenc(crf) + ["-profile:v", "main10"]


def _args_qsv(crf):
    return ["-preset", "slow", "-global_quality", crf]


def _args_vaapi(crf):
    return ["-rc_mode", "CQP", "-qp", crf]


def _args_prores(_crf):
    return ["-profile:v", "3", "-qscale:v", "9"]


VIDEO_CODECS = [
    dict(label="H.264 (CPU Standard)",        enc="libx264",    args=_args_x26x,
         pix="yuv420p", pre=[], vf=None, ext=".mp4", mult=1.0,  hw=None,     fb=0),
    dict(label="H.264 (NVIDIA GPU)",          enc="h264_nvenc", args=_args_nvenc,
         pix="yuv420p", pre=[], vf=None, ext=".mp4", mult=1.0,  hw="nvenc",  fb=0),
    dict(label="H.265/HEVC (CPU)",            enc="libx265",    args=_args_x26x,
         pix="yuv420p", pre=[], vf=None, ext=".mp4", mult=0.6,  hw=None,     fb=2),
    dict(label="H.265/HEVC (NVIDIA GPU)",     enc="hevc_nvenc", args=_args_nvenc,
         pix="yuv420p", pre=[], vf=None, ext=".mp4", mult=0.6,  hw="nvenc",  fb=2),
    # ProRes kann MP4 nicht aufnehmen - FFmpeg bricht sonst mit
    # "Could not find tag for codec prores" ab, bevor ein Bild geschrieben ist.
    dict(label="Apple ProRes 422 HQ",         enc="prores_ks",  args=_args_prores,
         pix=None,      pre=[], vf=None, ext=".mov", mult=12.0, hw=None,     fb=4,
         pix_intern="yuv422p10le"),
    # --- ab hier angehaengt (Version 2.12.0) -----------------------------
    dict(label="H.264 (Intel QuickSync)",     enc="h264_qsv",   args=_args_qsv,
         pix="nv12",    pre=QSV_GERAET, vf=None, ext=".mp4", mult=1.1,  hw="qsv",  fb=0),
    dict(label="H.265/HEVC (Intel QuickSync)", enc="hevc_qsv",  args=_args_qsv,
         pix="nv12",    pre=QSV_GERAET, vf=None, ext=".mp4", mult=0.7,  hw="qsv",  fb=2),
    dict(label="H.264 (VAAPI: AMD/Intel)",    enc="h264_vaapi", args=_args_vaapi,
         pix=None,      pre=["-vaapi_device", "@DRI@"],
         vf="format=nv12,hwupload", ext=".mp4", mult=1.1, hw="vaapi", fb=0),
    dict(label="H.265/HEVC (VAAPI: AMD/Intel)", enc="hevc_vaapi", args=_args_vaapi,
         pix=None,      pre=["-vaapi_device", "@DRI@"],
         vf="format=nv12,hwupload", ext=".mp4", mult=0.7, hw="vaapi", fb=2),
    # --- ab hier angehaengt (Version 2.42.0) -----------------------------
    dict(label="H.265/HEVC 10 Bit (CPU)",     enc="libx265",    args=_args_x26x,
         pix="yuv420p10le", pre=[], vf=None, ext=".mp4", mult=0.65, hw=None,  fb=9),
    dict(label="H.265/HEVC 10 Bit (NVIDIA GPU)", enc="hevc_nvenc", args=_args_nvenc10,
         pix="p010le",  pre=[], vf=None, ext=".mp4", mult=0.65, hw="nvenc", fb=9),
]


def codec_verfuegbar(c, nt=None):
    """Gibt es den Encoder auf diesem System grundsaetzlich? VAAPI ist
    eine Schnittstelle von Linux - unter Windows nie vorhanden."""
    windows = (os.name == 'nt') if nt is None else nt
    return not (windows and c.get('hw') == 'vaapi')


def codec_def(idx):
    """Codec-Zeile zum gespeicherten Index, mit Rueckfall auf libx264."""
    if isinstance(idx, int) and 0 <= idx < len(VIDEO_CODECS):
        return VIDEO_CODECS[idx]
    return VIDEO_CODECS[0]


# Woran man erkennt, dass nicht der Treiber fehlt, sondern die
# QuickSync-Laufzeit: FFmpeg bekommt die MFX-Sitzung nicht auf.
MFX_MELDUNG = re.compile(r"mfx session|mfx-sitzung|device creation failed",
                         re.IGNORECASE)


def codec_ausweichkette(idx):
    """
    Die Codecs, die der Reihe nach probiert werden, wenn der gewaehlte
    nicht laeuft.

    Scheitert QuickSync, ist nicht gleich der Prozessor dran: dieselbe
    Intel-Einheit spricht meist ueber VAAPI an. QuickSync braucht neben
    dem Grafiktreiber eine eigene Laufzeit (oneVPL bzw. MFX), VAAPI nicht
    - genau daran scheitert es in den allermeisten Faellen. Das Rendern
    bleibt damit auf der Grafikeinheit statt auf den Prozessor zu fallen.

    Rueckgabe: Liste von Indizes in VIDEO_CODECS, beste Wahl zuerst.
    """
    c = codec_def(idx)
    kette = []
    if c.get('hw') == 'qsv':
        familie = c['enc'].split('_')[0]
        for i, k in enumerate(VIDEO_CODECS):
            if (i != idx and k.get('hw') == 'vaapi'
                    and k['enc'].split('_')[0] == familie):
                kette.append(i)
    if c['fb'] != idx and c['fb'] not in kette:
        kette.append(c['fb'])
    return kette


# Farbraum des Videos. Die JPGs sind sRGB; Player gehen bei HD-Video von
# BT.709 aus. Ohne Angabe rechnete FFmpeg nach BT.601 (Standard-Definition)
# um und kennzeichnete nichts - Gruen- und Rottoene waren leicht
# verschoben. Jetzt wird nach BT.709 umgerechnet und das auch so in die
# Datei geschrieben.
FARBRAUM_ARGS = ["-colorspace", "bt709", "-color_primaries", "bt709",
                 "-color_trc", "bt709"]


def codec_filter(c):
    """Filterkette: RGB -> YUV mit BT.709 im eingeschraenkten Bereich,
    dann das Pixelformat des Encoders (bzw. dessen eigener Filter)."""
    umrechnen = "scale=out_color_matrix=bt709:out_range=tv"
    # Primaervalenzen und Kennlinie auch an den Bildern selbst vermerken:
    # neuere FFmpeg (ab 8) nehmen sie von dort und liessen die Angaben
    # aus -color_primaries/-color_trc sonst weg - das Video hiesse dann
    # "Farbraum unbekannt", und Player raten.
    merken = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    if c.get('vf'):
        return f"{umrechnen},{merken},{c['vf']}"
    ziel = c.get('pix') or c.get('pix_intern')
    return f"{umrechnen},format={ziel},{merken}" if ziel else f"{umrechnen},{merken}"


def codec_pre_args(c, knoten=None):
    """
    pre-Argumente mit eingesetztem Render-Knoten.

    Findet sich keine Karte, die das kann (QuickSync ohne Intel-Einheit,
    oder Windows, wo es keine Render-Knoten gibt), bleibt die Angabe ganz
    weg: FFmpeg trifft dann seine eigene Wahl, und der Selbsttest sagt,
    ob daraus etwas wird.
    """
    if not c['pre']:
        return []
    geraet = find_dri_device('qsv' if c.get('hw') == 'qsv' else 'vaapi', knoten)
    if not geraet:
        return []
    return [a.replace("@DRI@", geraet) for a in c['pre']]


def probe_encoder(idx, crf="23", timeout=30):
    """
    Kodiert drei schwarze Testbilder ins Nichts, um zu pruefen, ob der
    gewaehlte Encoder auf diesem Rechner wirklich arbeitet.

    Das kostet unter einer Sekunde und erspart die Entdeckung, dass die
    Grafikkarte nicht mitspielt, erst nach Stunden Entwicklungsarbeit.

    Rueckgabe: (True, "") oder (False, "Grund in Klartext")
    """
    global FFMPEG_BIN
    # Erst das eingestellte FFmpeg, dann die anderen: kann ein anderes den
    # Encoder, wird fuer diesen Programmlauf auf dieses umgestellt.
    reihe = [FFMPEG_BIN] + [k for k in ffmpeg_kandidaten() if k != FFMPEG_BIN]
    erster_grund = None
    for programm in reihe:
        ok, grund = _probe_mit(programm, idx, crf, timeout)
        if ok:
            if programm != FFMPEG_BIN:
                FFMPEG_BIN = programm
            return True, ""
        if erster_grund is None:
            erster_grund = grund
    return False, erster_grund or "FFmpeg wurde nicht gefunden."


def _probe_mit(programm, idx, crf="23", timeout=30):
    """Ein Encoder-Testlauf mit einem bestimmten FFmpeg."""
    c = codec_def(idx)
    if not os.path.exists(programm) and not shutil.which(programm):
        return False, "FFmpeg wurde nicht gefunden."
    cmd = [programm, "-hide_banner", "-loglevel", "error"]
    cmd += codec_pre_args(c)
    cmd += ["-f", "lavfi", "-i", "color=c=black:s=640x360:r=25:d=0.4"]
    cmd += ["-vf", codec_filter(c)]
    cmd += ["-c:v", c['enc']] + c['args'](crf)
    if c['pix']:
        cmd += ["-pix_fmt", c['pix']]
    cmd += FARBRAUM_ARGS
    cmd += ["-frames:v", "3", "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, timeout=timeout, **OHNE_FENSTER)
    except subprocess.TimeoutExpired:
        return False, "Der Testlauf von FFmpeg hat nicht geantwortet."
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {e}"
    if proc.returncode == 0:
        return True, ""
    txt = proc.stderr.decode("utf-8", errors="ignore").strip()
    # Aus der FFmpeg-Ausgabe die Zeilen heraussuchen, die den Grund nennen.
    schluessel = ("driver", "nvenc", "qsv", "vaapi", "mfx", "cuda",
                  "not support", "no such", "unknown encoder", "permission",
                  "no va display", "failed", "invalid")
    zeilen = [z.strip() for z in txt.splitlines()
              if any(k in z.lower() for k in schluessel)]
    grund = "\n".join(zeilen[:4]) if zeilen else txt[:400]
    return False, grund or f"FFmpeg endete mit Fehlercode {proc.returncode}."


def probe_grund_text(grund, lang='de'):
    """Die eigenen Meldungen des Encoder-Selbsttests in der Sprache der
    Oberflaeche. Was FFmpeg selbst schreibt, bleibt unveraendert."""
    grund = str(grund or "")
    if lang != 'en':
        return grund
    feste = {"FFmpeg wurde nicht gefunden.": "FFmpeg was not found.",
             "Der Testlauf von FFmpeg hat nicht geantwortet.":
                 "The FFmpeg test run did not respond."}
    if grund in feste:
        return feste[grund]
    m = re.match(r"^FFmpeg endete mit Fehlercode (-?\d+)\.$", grund)
    if m:
        return f"FFmpeg exited with error code {m.group(1)}."
    return grund


def get_theme():
    v = konfig_lesen('design', standard='dark')
    return v if v in THEMES else 'dark'

def save_theme(name):
    konfig_setzen('design', name)

def get_lang():
    v = konfig_lesen('sprache', standard='de')
    return v if v in ("de", "en") else "de"

def save_lang(lang):
    konfig_setzen('sprache', lang)

# ==========================================================================
#  KERN-FUNKTIONEN
# ==========================================================================
def load_preview_image(filepath, max_width=None):
    """
    Laedt ein Bild als BGR-Array, unabhaengig vom Format.
    cv2.imdecode kann keine RAW-Dateien lesen und liefert dann None. Jede
    Stelle, die ein Vorschaubild braucht, muss deshalb hierueber gehen.
    """
    img = None
    try:
        if is_raw_file(filepath):
            with rawpy.imread(filepath) as raw:
                rgb = raw.postprocess(use_camera_wb=True, half_size=True,
                                      no_auto_bright=True)
            img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        else:
            img = bild_datei_lesen(filepath, cv2.IMREAD_COLOR)
    except Exception:
        return None
    if img is None:
        return None
    if max_width and img.shape[1] > max_width:
        scale = max_width / img.shape[1]
        img = cv2.resize(img, (int(img.shape[1] * scale), int(img.shape[0] * scale)))
    return np.ascontiguousarray(img)

def get_last_path():
    return str(konfig_lesen('letzter_ordner', standard="") or "")

def save_last_path(path):
    konfig_setzen('letzter_ordner', path)

def get_brightness_jpg(filepath, roi_rel=None, mit_feldern=False):
    """
    Die Helligkeit eines JPGs fuer das Entflackern: (Luma, B, G, R).

    Mit mit_feldern=True kommt als fuenfter Wert das Feldraster dazu,
    aus dem hintergrund_verlauf() das Flackern bestimmt.
    """
    img = bild_datei_lesen(filepath, cv2.IMREAD_COLOR)
    if img is None:
        return None
    if roi_rel:
        h, w = img.shape[:2]
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * w)), w - 1)
        y1 = min(max(0, int(ry * h)), h - 1)
        w1 = max(1, min(int(rw * w), w - x1))
        h1 = max(1, min(int(rh * h), h - y1))
        img = np.ascontiguousarray(img[y1:y1 + h1, x1:x1 + w1])
    b_mean, g_mean, r_mean = cv2.mean(img, jpg_lichtermaske(img))[:3]
    luma = 0.2989 * r_mean + 0.5870 * g_mean + 0.1140 * b_mean
    if not mit_feldern:
        return (luma, b_mean, g_mean, r_mean)
    return (luma, b_mean, g_mean, r_mean, helligkeits_felder(img))


# --------------------------------------------------------------------------
#  Flackern am unbewegten Hintergrund messen
#
#  Ein Mittelwert ueber das ganze Bild kann nicht unterscheiden, ob das Licht
#  schwaecher wurde oder ob jemand in dunkler Jacke davorsteht. Mit einer
#  Belichtungsautomatik wird daraus ein echter Fehler: Die Kamera hellt
#  auf, WEIL die dunkle Jacke im Bild ist, haelt den Mittelwert also gerade
#  konstant - und der Sprung im Hintergrund faellt der Messung nicht auf.
#
#  Darum wird jedes Bild in Felder zerlegt und feldweise mit dem verglichen,
#  was seine Nachbarbilder an derselben Stelle zeigen. Der Median ueber alle
#  Felder ist die Belichtungsaenderung: Was durchs Bild laeuft, verdeckt
#  nur einen Teil der Felder und kann ihn nicht verschieben.
# --------------------------------------------------------------------------
FELDER = (48, 32)            # Raster, Breite mal Hoehe
FELD_SCHWARZ = 6.0           # dunklere Felder zaehlen nicht: Kameras schreiben
                             # Schwarz als Stufe 2 bis 4, dort folgt nichts dem Licht
FELD_FENSTER = 15            # so viele Nachbarn je Seite bilden den Hintergrund
FELD_MIN_ANTEIL = 0.10       # so viele Felder muessen vergleichbar sein
FELD_LANGSAM = 60.0          # ab hier (Sigma, Bilder) zaehlt wieder der Mittelwert


def _auf_raster(x, raster):
    """Flaechenmittel je Feld, als Gleitkomma."""
    # Erst in 8 Bit auf das Achtfache des Rasters, das geht schnell;
    # die Rundung dabei mittelt sich im zweiten Schritt heraus.
    grob = (raster[0] * 8, raster[1] * 8)
    if x.shape[1] > grob[0] and x.shape[0] > grob[1]:
        x = cv2.resize(x, grob, interpolation=cv2.INTER_AREA)
    return cv2.resize(x.astype(np.float32), raster, interpolation=cv2.INTER_AREA)


def helligkeits_felder(img):
    """
    Das Bild als grobes Raster, je Feld B, G, R und der ausgefressene Anteil.

    Festkomma mit 1/256 Stufe in 16 Bit: rund 12 KB je Bild, damit auch
    Serien mit Zehntausenden Bildern in den Speicher passen.
    """
    h, w = img.shape[:2]
    raster = (max(1, min(FELDER[0], w)), max(1, min(FELDER[1], h)))

    mittel = _auf_raster(img, raster)
    b, g, r = cv2.split(img)
    voll = _auf_raster(cv2.compare(cv2.max(cv2.max(b, g), r), 250, cv2.CMP_GE), raster)
    alles = np.dstack([mittel, voll])
    return np.round(alles * 256.0).astype(np.uint16).reshape(-1, 4)


def _felder_log(f, reaktion=None):
    """
    log2 der Felder; NaN, wo sie dem Licht nicht folgen (weiss oder schwarz).
    Mit Kennlinie nicht der Tonwert, sondern die Belichtung dahinter.
    """
    x = f[:, :3].astype(np.float32) / 256.0
    x[(f[:, 3] > 0.01 * 255 * 256) | (x.min(axis=1) < FELD_SCHWARZ)] = np.nan
    x = np.log2(x)
    return x if reaktion is None else belichtung_aus_stufe(x, reaktion).astype(np.float32)


def _median_ohne_luecken(x):
    """Median ueber Achse 0; NaN zaehlt nicht mit. Viel schneller als nanmedian."""
    s = np.sort(x, axis=0)                       # NaN landet am Ende
    n = np.sum(~np.isnan(x), axis=0)
    u = np.maximum((n - 1) // 2, 0)[None]
    o = np.minimum(n // 2, len(x) - 1)[None]
    return 0.5 * (np.take_along_axis(s, u, 0)[0] + np.take_along_axis(s, o, 0)[0])


def _feld_vergleich(x, grund, mindest):
    """Unterschied je Kanal zum Hintergrund; None, wenn zu wenig vergleichbar ist."""
    d = x - grund
    d = d[~np.isnan(d).any(axis=1)]
    if len(d) < mindest:
        return None
    # Verdeckte Felder liegen alle auf derselben Seite und zoegen den
    # Median ein kleines Stueck mit. Darum scheiden sie nach dem
    # ersten Schaetzen aus, und zwar in allen drei Kanaelen zugleich.
    mitte = np.median(d, axis=0)
    for _ in range(2):
        weg = np.abs(d - mitte).max(axis=1)
        nah = d[weg <= max(0.05, 4.5 * float(np.median(weg)))]
        if len(nah) < mindest:
            break
        mitte = np.median(nah, axis=0)
    return mitte


def hintergrund_verlauf(felder, ersatz, check_abort=None, reaktion=None):
    """
    Belichtungsverlauf (log2) je Farbkanal, gemessen am Hintergrund.

    felder   Liste der Raster aus helligkeits_felder()
    ersatz   (n, 3) log2 der Mittelwerte - fuer Bilder, in denen zu wenige
             Felder vergleichbar sind, und fuer den langsamen Lichtverlauf
    reaktion Kennlinie der Kamera; dann kommt der Verlauf in Licht statt in
             Tonwerten zurueck (ersatz muss ebenso umgerechnet sein)
    """
    ersatz = np.asarray(ersatz, dtype=np.float64)
    n = len(felder)
    if n < 3 or any(f.shape != felder[0].shape for f in felder):
        return ersatz.copy()                     # verschieden grosse Bilder
    mindest = max(8, int(FELD_MIN_ANTEIL * felder[0].shape[0]))

    kurve = np.zeros((n, 3))
    fen = FELD_FENSTER
    # 1. Vorwaerts: gegen die schon bereinigten Vorgaenger. So bleiben auch
    #    dauerhafte Spruenge erhalten, etwa eine von Hand verstellte Blende.
    puffer = [_felder_log(felder[0], reaktion)]
    for i in range(1, n):
        if check_abort is not None:
            check_abort()
        x = _felder_log(felder[i], reaktion)
        w = _feld_vergleich(x, _median_ohne_luecken(np.stack(puffer)), mindest)
        kurve[i] = w if w is not None else kurve[i - 1] + ersatz[i] - ersatz[i - 1]
        puffer.append((x - kurve[i]).astype(np.float32))
        if len(puffer) > fen:
            puffer.pop(0)
    # 2. Noch einmal gegen Vorgaenger UND Nachfolger, das ist genauer.
    for _ in range(2):
        alt, puffer = kurve.copy(), {}
        for i in range(n):
            if check_abort is not None:
                check_abort()
            von, bis = max(0, i - fen), min(n, i + fen + 1)
            for j in range(von, bis):
                if j not in puffer:
                    puffer[j] = (_felder_log(felder[j], reaktion) - alt[j]).astype(np.float32)
            puffer.pop(von - 1, None)
            w = _feld_vergleich(_felder_log(felder[i], reaktion), _median_ohne_luecken(
                np.stack([puffer[j] for j in range(von, bis)])), mindest)
            if w is not None:
                kurve[i] = w
    # 3. Ueber viele Bilder hinweg koennen sich winzige Fehler aufsummieren.
    #    Den ganz langsamen Verlauf gibt darum weiter der Mittelwert vor.
    abstand = ersatz - kurve
    breite = int(min(FELD_LANGSAM, n // 2)) | 1
    sigma = min(FELD_LANGSAM, n / 4.0)
    for c in range(3):
        kurve[:, c] += gaussian_filter1d(
            median_filter(abstand[:, c], size=breite, mode='reflect'),
            sigma=sigma, mode='reflect')
    return kurve

# --------------------------------------------------------------------------
#  Kennlinie der Kamera
#
#  Eine Drittelstufe mehr Licht hebt im fertigen JPG die Schatten stark, die
#  Mitten mittel und die Lichter kaum; Weiss bleibt Weiss. Wer das ganze Bild
#  mit EINEM Faktor zurueckrechnet, laesst die Schatten zu hell und macht aus
#  einem weissen Himmel einen grauen. Darum wird aus den Belichtungsspruengen
#  der Serie selbst gemessen, wie stark jede Helligkeitsstufe reagiert.
#
#  Eine Kennlinie fuer die ganze Serie, nicht eine je Bild: Sie gehoert zur
#  Kamera. Je Bild geschaetzt, haette eine schwarze Hose im Vordergrund die
#  Schatten verbogen.
# --------------------------------------------------------------------------
KENN_STUFEN = np.array([4., 20., 45., 80., 120., 160., 200., 235., 255.])
KENN_SPRUNG = 0.08           # ab so viel Unterschied (EV) taugt ein Bildpaar
KENN_PAARE = 300             # mehr Bildpaare machen es nicht genauer
KENN_GRENZEN = (0.05, 2.5)
_KENN_GITTER = np.linspace(0.0, np.log2(255.0), 600)      # log2 der Stufe


def _kenn_summe(reaktion):
    """Weg auf der Kennlinie: noetige Belichtung bis zu jeder Stufe des Gitters."""
    phi = np.interp(2.0 ** _KENN_GITTER, KENN_STUFEN, reaktion)
    schritt = np.diff(_KENN_GITTER) * 0.5 * (1.0 / phi[1:] + 1.0 / phi[:-1])
    return np.concatenate([[0.0], np.cumsum(schritt)])


def belichtung_aus_stufe(stufe_log, reaktion):
    """Welche Belichtung (EV) hinter einem Tonwert (log2 der Stufe) steckt."""
    aus = np.interp(stufe_log, _KENN_GITTER, _kenn_summe(reaktion))
    return np.where(np.isnan(stufe_log), np.nan, aus)


def kennlinie_anwenden(stufe_log, belichtung, reaktion):
    """log2 der Stufe nach einer Aenderung um 'belichtung' EV."""
    weg = _kenn_summe(reaktion)
    return np.interp(np.interp(stufe_log, _KENN_GITTER, weg) + belichtung,
                     weg, _KENN_GITTER)


def _kenn_paare(felder, kurve):
    """Vergleichspunkte (vorher, nachher, Belichtung) aus Spruengen der Serie."""
    n = len(felder)
    hell = kurve.mean(axis=1)
    paare = [(i, j) for i in range(n) for j in range(max(0, i - 4), min(n, i + 5))
             if i != j and abs(hell[j] - hell[i]) >= KENN_SPRUNG]
    if len(paare) > KENN_PAARE:
        paare = [paare[int(k)] for k in np.linspace(0, len(paare) - 1, KENN_PAARE)]
    aus = []
    # Eine Belichtung fuer alle drei Kanaele, sonst steckte der Unterschied,
    # den die Kennlinie beschreiben soll, schon in der Vorgabe.
    kurve = np.repeat(hell[:, None], 3, axis=1)
    for i, j in paare:
        a, b = felder[i].astype(np.float32) / 256.0, felder[j].astype(np.float32) / 256.0
        # Halb ausgefressene Felder sind Kanten, die sagen nichts - ausser
        # sie sind rundum hell, dann ist es Himmel knapp an der Grenze.
        klar = np.ones(len(a), bool)
        for f in (a, b):
            klar &= (f[:, 3] < 2.5) | (f[:, 3] > 250.0) | (f[:, :3].min(axis=1) > 200.0)
        klar &= (a[:, :3].min(axis=1) > 1.0) & (b[:, :3].min(axis=1) > 1.0)
        x, y = np.log2(a[klar, :3]), np.log2(b[klar, :3])
        s = np.broadcast_to((kurve[j] - kurve[i])[None], x.shape)
        # Was sich ganz anders aendert als die Belichtung, hat sich bewegt.
        d = y - x
        fest = (np.abs(d - s) < 0.05) | ((d / np.where(np.abs(s) < 1e-3, 1e-3, s) > -0.3)
                                         & (d / np.where(np.abs(s) < 1e-3, 1e-3, s) < 2.5))
        fest = fest.all(axis=1)
        aus.append(np.stack([x[fest], y[fest], s[fest]], axis=-1).reshape(-1, 3))
    return aus


def _kenn_buendeln(punkte):
    """Median je Stufe und Belichtung, damit Ausreisser nicht zaehlen."""
    grenzen = np.array([1, 8, 14, 22, 32, 45, 60, 78, 98, 120, 145, 170, 195, 215, 235, 252, 256.])
    e = np.digitize(2.0 ** punkte[:, 0], grenzen) * 1000 \
        + np.round(np.clip(punkte[:, 2], -2, 2) / 0.05).astype(int) + 500
    ordnung = np.argsort(e, kind='stable')
    e, punkte = e[ordnung], punkte[ordnung]
    anfang = np.flatnonzero(np.r_[True, e[1:] != e[:-1]])
    aus = [np.r_[np.median(g, axis=0), len(g)] for g in np.split(punkte, anfang[1:])
           if len(g) >= 40]
    return np.array(aus).reshape(-1, 4)


def _kenn_rest(q, g, gewicht):
    """Abweichung der Kennlinie q von den gebuendelten Punkten g."""
    # Wo Messwerte fehlen, zieht eine schwache Feder zurueck auf 1.
    return np.concatenate([
        gewicht * (kennlinie_anwenden(g[:, 0], g[:, 2], q) - g[:, 1]),
        0.15 * (q - 1.0), 0.5 * np.diff(q)])


def _kenn_anpassen(teile):
    """Kennlinie aus Vergleichspunkten (gedaempfte kleinste Quadrate)."""
    g = _kenn_buendeln(np.concatenate(teile))
    if len(g) < 6 or len(np.unique(np.round(g[:, 0] * 2))) < 4:
        return None
    gewicht = np.sqrt(np.minimum(g[:, 3], 2000.0))
    phi = np.ones(len(KENN_STUFEN))
    r0, daempfung = _kenn_rest(phi, g, gewicht), 1e-2
    for _ in range(40):
        jac = np.empty((len(r0), len(phi)))
        for k in range(len(phi)):
            versuch = phi.copy()
            versuch[k] += 1e-3
            jac[:, k] = (_kenn_rest(versuch, g, gewicht) - r0) / 1e-3
        a = jac.T @ jac
        neu = np.clip(phi - np.linalg.solve(a + daempfung * np.diag(np.diag(a) + 1e-9),
                                            jac.T @ r0), *KENN_GRENZEN)
        r1 = _kenn_rest(neu, g, gewicht)
        if r1 @ r1 < r0 @ r0:
            fertig = np.abs(neu - phi).max() < 1e-4
            phi, r0, daempfung = neu, r1, daempfung * 0.3
            if fertig:
                break
        else:
            daempfung *= 5.0
            if daempfung > 1e6:
                break
    return phi


def kennlinie_messen(felder, kurve):
    """
    Wie stark jede Stufe aus KENN_STUFEN auf Licht reagiert (1 = wie das Bild).

    None, wenn die Serie keine brauchbaren Spruenge hat oder die Kennlinie
    an Bildpaaren, die sie nicht kennt, nichts verbessert. Dann bleibt es
    beim einfachen Faktor.
    """
    if len(felder) < 3 or any(f.shape != felder[0].shape for f in felder):
        return None
    paare = _kenn_paare(felder, np.asarray(kurve, dtype=np.float64))
    if len(paare) < 6:
        return None

    # Gegenprobe: an der einen Haelfte messen, an der anderen pruefen.
    probe = _kenn_anpassen(paare[0::2])
    if probe is None:
        return None
    g = _kenn_buendeln(np.concatenate(paare[1::2]))
    if not len(g):
        return None
    gewicht = np.sqrt(np.minimum(g[:, 3], 2000.0))
    einfach = np.minimum(g[:, 0] + g[:, 2], _KENN_GITTER[-1])
    vorher = np.average(np.abs(einfach - g[:, 1]), weights=gewicht)
    nachher = np.average(np.abs(kennlinie_anwenden(g[:, 0], g[:, 2], probe) - g[:, 1]),
                         weights=gewicht)
    if nachher > 0.85 * vorher:
        return None
    return _kenn_anpassen(paare)


def licht_messen(felder, mittel_log, check_abort=None):
    """
    Belichtungsverlauf und Kennlinie einer Serie: (verlauf, reaktion).

    Beides haengt aneinander: Die Kennlinie braucht die Spruenge, und wie gross
    ein Sprung in Licht war, sagt erst die Kennlinie. Rot liegt oft heller als
    Blau und reagiert darum schwaecher - in Tonwerten gemessen, gaebe das einen
    Farbstich. Also erst grob in Tonwerten, dann auf der Kennlinie. Ohne
    brauchbare Kennlinie bleibt es beim Verlauf in Tonwerten.
    """
    mittel_log = np.asarray(mittel_log, dtype=np.float64)
    verlauf = grob = hintergrund_verlauf(felder, mittel_log, check_abort)
    reaktion = None
    for _ in range(2):
        neu = kennlinie_messen(felder, verlauf)
        if neu is None:
            return grob, None
        reaktion = neu
        verlauf = hintergrund_verlauf(
            felder, belichtung_aus_stufe(mittel_log, reaktion), check_abort, reaktion)
    return verlauf, reaktion


def einstellungen_text(p, lang='de'):
    """
    Die Entflacker-Einstellungen eines Auftrags als eine Protokollzeile.

    Ohne sie laesst sich einem Protokoll nicht ansehen, womit ein Video
    entstanden ist - bei der Fehlersuche ist das die erste Frage.
    """
    de = lang != 'en'
    szene = {1: ("Sonnenaufgang", "Sunrise"), 2: ("Sonnenuntergang", "Sunset")}.get(
        p.get('scene_int'), ("Gleichbleibend", "Constant"))[0 if de else 1]
    staerke = int(p.get('smooth_val', 50))
    gerade = (" (reine Gerade)" if de else " (straight line)") if staerke >= 100 else ""
    roi = p.get('roi_rel')
    if roi:
        x, y, b, h = (round(100 * float(v)) for v in roi)
        bereich = (f"{b} × {h} % des Bildes, ab {x} % von links und {y} % von oben" if de
                   else f"{b} × {h} % of the frame, from {x} % left and {y} % top")
    else:
        bereich = "ganzes Bild" if de else "whole frame"
    teile = [(f"Lichtverlauf {szene}", f"light {szene}"),
             (f"Deflicker-Stärke {staerke} %{gerade}", f"deflicker strength {staerke} %{gerade}"),
             (f"Belichtung {float(p.get('ev_val', 0.0)):+.1f} EV",
              f"exposure {float(p.get('ev_val', 0.0)):+.1f} EV"),
             (f"Messbereich: {bereich}", f"measuring area: {bereich}")]
    if p.get('format') == 'raw' and p.get('raw_mode') == 'pass2' and p.get('engine') != 'lr':
        runden = max(0, int(p.get('calib_rounds', 2)))
        teile.append((f"Nachkalibrierung: höchstens {runden}-mal" if runden else "ohne Nachkalibrierung",
                      f"recalibration: up to {runden} times" if runden else "no recalibration"))
    return ("> Einstellungen: " if de else "> Settings: ") + ", ".join(
        z[0 if de else 1] for z in teile)


def helligkeits_tabelle(faktoren, reaktion=None, ev=0.0):
    """
    Umrechnung aller 256 Stufen fuer B, G, R als (1, 256, 3) fuer cv2.LUT.

    faktoren sind die Verstaerkungen je Kanal, die Belichtungskorrektur ev
    schon eingerechnet. Ohne Kennlinie ist es genau diese Malnahme. Der
    Wunsch des Nutzers (ev) laeuft nie ueber die Kennlinie, nur das Flackern.
    """
    stufen = np.arange(256, dtype=np.float64)
    tab = np.empty((1, 256, 3), np.uint8)
    for c in range(3):
        if reaktion is None:
            aus = stufen * float(faktoren[c])
        else:
            aus = np.zeros(256)
            aus[1:] = 2.0 ** (kennlinie_anwenden(
                np.log2(stufen[1:]), np.log2(float(faktoren[c])) - ev, reaktion) + ev)
        tab[0, :, c] = np.clip(aus + 0.5, 0, 255).astype(np.uint8)
    return tab


def _srgb_tabelle():
    x = np.arange(256, dtype=np.float64) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


_SRGB16 = None


def _srgb_tabelle16():
    global _SRGB16
    if _SRGB16 is None:
        x = np.arange(65536, dtype=np.float64) / 65535.0
        _SRGB16 = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    return _SRGB16


def jpg_lichtermaske(img, grenze=250):
    """Maske (255 = messen) ohne ausgebrannte Bildpunkte eines 8- oder
    16-Bit-Bildes; None, wenn so viel ausgebrannt ist, dass ueber alles
    gemessen wird. grenze gilt fuer 8 Bit und wird fuer 16 Bit umgerechnet."""
    if img.dtype == np.uint16:
        grenze = grenze * 257
    b, g, r = cv2.split(img)
    hoechst = cv2.max(cv2.max(b, g), r)
    voll = cv2.compare(hoechst, grenze, cv2.CMP_GE)
    if not cv2.countNonZero(voll):
        return None
    maske = np.where(lichter_saum(voll > 0), 0, 255).astype(np.uint8)
    gut = cv2.countNonZero(maske)
    if gut == maske.size:
        return None
    if gut < MESS_MIN_ANTEIL * maske.size:
        return None
    return maske


def jpg_belichtung(img, maske=None):
    """
    Mittlere Helligkeit eines 8-Bit-BGR-Bildes in linearem Licht.

    Exakt und ohne Gleitkomma-Zwischenbilder: weil das Mittel linear ist,
    genuegt je Farbkanal ein Histogramm der 256 Stufen, gewichtet mit
    ihrem linearen Wert. maske (uint8, 0 = auslassen) begrenzt die
    Messung auf bestimmte Bildpunkte.
    """
    anzahl = (img.shape[0] * img.shape[1]) if maske is None else int(cv2.countNonZero(maske))
    if anzahl <= 0:
        return None
    mittel = []
    if img.dtype == np.uint16:
        lin = _srgb_tabelle16()
        auswahl = None if maske is None else (maske > 0)
        for kanal in range(3):
            werte = img[..., kanal] if auswahl is None else img[..., kanal][auswahl]
            hist = np.bincount(werte.ravel(), minlength=65536)
            mittel.append(float(np.dot(hist.astype(np.float64), lin)) / anzahl)
    else:
        lin = _srgb_tabelle()
        for kanal in range(3):
            hist = cv2.calcHist([img], [kanal], maske, [256], [0, 256]).ravel()
            mittel.append(float(np.dot(hist.astype(np.float64), lin)) / anzahl)
    return 0.1140 * mittel[0] + 0.5870 * mittel[1] + 0.2989 * mittel[2]


_SRGB_LUT = None
def srgb_to_linear(values):
    """8-Bit sRGB nach linearem Licht. Nötig, damit Mittelwerte physikalisch
    einer Belichtung entsprechen und Differenzen echte Blendenstufen sind."""
    global _SRGB_LUT
    if _SRGB_LUT is None:
        x = np.arange(256, dtype=np.float64) / 255.0
        _SRGB_LUT = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    return _SRGB_LUT[values]

def measure_jpg_linear(filepath, roi_rel=None):
    """
    Helligkeit eines entwickelten JPGs in linearem Licht.

    Frueher wurde das Bild vor der Messung auf 320 x 213 Punkte verkleinert,
    und zwar ohne Mittelung: von 20 x 20 Punkten blieb einer stehen. Sterne
    und feine Details erzeugten so Messrauschen, das in die
    Nachkalibrierung ging. Jetzt zaehlt jeder Bildpunkt (siehe
    jpg_belichtung).
    """
    img = bild_lesen(filepath)
    if img is None:
        return None
    if roi_rel:
        h, w = img.shape[:2]
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * w)), w - 1)
        y1 = min(max(0, int(ry * h)), h - 1)
        w1 = max(1, min(int(rw * w), w - x1))
        h1 = max(1, min(int(rh * h), h - y1))
        img = img[y1:y1 + h1, x1:x1 + w1]
    return jpg_belichtung(img, jpg_lichtermaske(img))

def measure_nef(filepath, roi_rel=None):
    """
    Misst Helligkeit eines RAWs in linearem Licht.
    16 Bit und Gamma 1.0: bei 8-Bit-Gamma-Ausgabe fallen in Nachtaufnahmen
    große Teile des Bildes auf Schwarz zusammen, dort ist der Mittelwert
    kein verlässliches Maß für die Belichtung mehr.
    """
    wb = None
    zellen_voll = None
    try:
        with rawpy.imread(filepath) as raw:
            # Ausgebrannt ist, was auf dem Sensor am Anschlag steht. Nach
            # Weissabgleich und Umrechnung in sRGB stuende ein kraeftiges
            # Rot schon bei voll, obwohl der Sensor noch Reserve hatte.
            sensor_clip = None
            try:
                weiss = float(raw.white_level)
                roh = raw.raw_image_visible
                if weiss > 0 and roh is not None and roh.size:
                    # Je 2x2-Zelle des Farbfilters (ein Bildpunkt): voll,
                    # sobald einer ihrer Sensorpunkte voll ist. Auf dem
                    # Sensor ist auch ein einzelner voller Kanal verloren.
                    h2, w2 = (roh.shape[0] // 2) * 2, (roh.shape[1] // 2) * 2
                    zellen = roh[:h2, :w2].reshape(h2 // 2, 2, w2 // 2, 2).max(axis=(1, 3))
                    zellen_voll = zellen >= 0.98 * weiss
                    sensor_clip = float(zellen_voll.mean())
            except Exception:
                sensor_clip = None
            rgb = raw.postprocess(use_camera_wb=True, half_size=True,
                                  no_auto_bright=True, gamma=(1, 1), output_bps=16)
            try:
                wb = [float(v) for v in raw.camera_whitebalance[:3]]
            except Exception:
                wb = None
    except Exception:
        return None
    # Ausgebrannte Bildpunkte: vom Sensor (je Bildpunkt eine 2x2-Zelle,
    # passt zur halben Groesse von postprocess), sonst aus dem Bild.
    voll = None
    if zellen_voll is not None and abs(zellen_voll.shape[0] - rgb.shape[0]) <= 2 \
            and abs(zellen_voll.shape[1] - rgb.shape[1]) <= 2:
        hh = min(zellen_voll.shape[0], rgb.shape[0])
        ww = min(zellen_voll.shape[1], rgb.shape[1])
        rgb = rgb[:hh, :ww]
        voll = zellen_voll[:hh, :ww]
    if voll is None:
        voll = rgb[..., :3].max(axis=2) >= 64000
    if roi_rel:
        h, w = rgb.shape[:2]
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * w)), w - 1)
        y1 = min(max(0, int(ry * h)), h - 1)
        w1 = max(1, min(int(rw * w), w - x1))
        h1 = max(1, min(int(rh * h), h - y1))
        rgb = rgb[y1:y1 + h1, x1:x1 + w1]
        voll = voll[y1:y1 + h1, x1:x1 + w1]
    # 32 statt 64 Bit: halber Speicher je Mess-Thread, Ergebnis gleich
    lum = rgb[..., 0].astype(np.float32) * np.float32(0.2989)
    lum += rgb[..., 1].astype(np.float32) * np.float32(0.5870)
    lum += rgb[..., 2].astype(np.float32) * np.float32(0.1140)
    res = {
        'luma': belichtung_ohne_lichter(lum, voll),
        # Anteil der PIXEL, in denen mindestens ein Kanal anschlaegt.
        # Vorher war es das Mittel ueber alle Kanalwerte: ein Sonnenball,
        # in dem nur Rot anschlaegt, zaehlte dann nur zu einem Drittel und
        # blieb unter der Warnschwelle.
        'clip': (sensor_clip if sensor_clip is not None
                 else float((np.sort(rgb, axis=2)[..., 1] >= 64000).mean())),
        'black': float((lum <= 64).mean()),
        'wb_rg': 0.0, 'wb_bg': 0.0,
    }
    if wb and len(wb) >= 3 and wb[1] > 0:
        res['wb_rg'] = wb[0] / wb[1]
        res['wb_bg'] = wb[2] / wb[1]
    return res

# Anteil der Bildpunkte, der fuer die Messung mindestens uebrig bleiben
# muss. Ist mehr ausgebrannt, wird ueber alle gemessen wie frueher.
MESS_MIN_ANTEIL = 0.20


def lichter_saum(voll):
    """
    Erweitert die ausgebrannten Flaechen um einen schmalen Saum.

    Am Rand einer ausgebrannten Flaeche (Sonnenrand) liegen Bildpunkte
    knapp unter der Grenze. Ob sie gerade noch mitzaehlen, wechselt von
    Bild zu Bild - und weil sie sehr hell sind, wackelte der Messwert.
    Ohne Saum zeigte sich das als Flackern in der Nachkalibrierung.
    """
    if voll is None or not voll.any():
        return voll
    r = max(2, int(round(max(voll.shape) / 1000.0)) * 2)
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    return cv2.dilate(voll.astype(np.uint8), kern) > 0


def belichtung_ohne_lichter(lum, voll):
    """
    Mittlere Helligkeit in linearem Licht - ohne ausgebrannte Bildpunkte.

    Ausgebranntes (Sonne, Lampen) bleibt gleich hell, egal wie die Kamera
    belichtet. Im Mittel zieht es den Messwert zu sich: eine Blende, die
    5 % mehr Licht durchlaesst, wurde dann als weniger gemessen und zu
    schwach ausgeglichen. Darum zaehlen nur Bildpunkte, die das Licht
    noch abbilden. Das Mittel bleibt dabei ein gewoehnliches - anders als
    ein logarithmisches haengt es nicht vom Rauschen ab, das sich mit der
    ISO-Stufe aendert.
    """
    if voll is None or not voll.any():
        return float(lum.mean(dtype=np.float64))
    voll = lichter_saum(voll)
    gut = ~voll
    if gut.mean() < MESS_MIN_ANTEIL:
        return float(lum.mean(dtype=np.float64))
    return float(lum[gut].mean(dtype=np.float64))


# ==========================================================================
#  NACHMESSUNG IN PASS 2: AUSGEBRANNTES FUER DIE GANZE SEQUENZ
#
#  Im fertigen Bild haengt "ausgebrannt" von der Korrektur ab, die gerade
#  gemessen werden soll: eine Sonne, die um 0,3 EV abgedunkelt wurde, ist im
#  JPG grau statt weiss. Je Bild entschieden, zaehlte sie mal mit und mal
#  nicht - die Nachkalibrierung "korrigierte" dann Flackern, das es nicht
#  gab, und machte es sichtbar. Deshalb misst jedes Bild Blocksummen und
#  merkt sich, welche Bloecke ausgebrannt sind; ausgewertet wird ueber die
#  Bloecke, die in KEINEM Bild der Sequenz ausgebrannt sind.
# ==========================================================================
BLOCK_RASTER = 256        # hoechstens so viele Bloecke je Bildbreite


def jpg_bloecke(filepath, roi_rel=None):
    """
    Blocksummen der linearen Helligkeit eines entwickelten Bildes.
    Rueckgabe: (Summen float32, ausgebrannt bool, Bildpunkte je Block) oder None
    """
    img = bild_lesen(filepath)
    if img is None:
        return None
    if roi_rel:
        h, w = img.shape[:2]
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * w)), w - 1)
        y1 = min(max(0, int(ry * h)), h - 1)
        w1 = max(1, min(int(rw * w), w - x1))
        h1 = max(1, min(int(rh * h), h - y1))
        img = img[y1:y1 + h1, x1:x1 + w1]
    h, w = img.shape[:2]
    bs = max(2, -(-w // BLOCK_RASTER))
    gh, gw = h // bs, w // bs
    if gh < 1 or gw < 1:
        return None
    img = img[:gh * bs, :gw * bs]
    tief = img.dtype == np.uint16
    tab = (_srgb_tabelle16() if tief else _srgb_tabelle()).astype(np.float32)
    lum = tab[img[..., 0]] * np.float32(0.1140)
    lum += tab[img[..., 1]] * np.float32(0.5870)
    lum += tab[img[..., 2]] * np.float32(0.2989)
    summen = lum.reshape(gh, bs, gw, bs).sum(axis=(1, 3), dtype=np.float64).astype(np.float32)
    grenze = 250 * 257 if tief else 250
    voll = (img.max(axis=2) >= grenze).reshape(gh, bs, gw, bs).any(axis=(1, 3))
    return summen, voll, bs * bs


def sequenz_helligkeit(bloecke):
    """
    Helligkeit je Bild ueber die Bloecke, die in keinem Bild ausgebrannt
    sind (plus ein Block Saum). Bleibt so zu wenig uebrig, entscheidet
    jedes Bild fuer sich.
    bloecke: Liste von jpg_bloecke-Ergebnissen (None = unlesbar)
    Rueckgabe: Liste der Helligkeiten (None fuer unlesbare Bilder)
    """
    gueltig = [b for b in bloecke if b is not None]
    if not gueltig:
        return [None] * len(bloecke)
    form = gueltig[0][0].shape
    kern = np.ones((3, 3), np.uint8)
    gemeinsam = np.zeros(form, bool)
    for b in gueltig:
        if b[0].shape == form:
            gemeinsam |= b[1]
    gemeinsam = cv2.dilate(gemeinsam.astype(np.uint8), kern) > 0
    gemeinsam_ok = (~gemeinsam).mean() >= MESS_MIN_ANTEIL
    verhaeltnis = [None] * len(bloecke) if gemeinsam_ok else _verhaeltnis_messung(bloecke, form, kern)
    out = []
    for nr, b in enumerate(bloecke):
        if b is None:
            out.append(None)
            continue
        summen, voll, n_px = b
        if gemeinsam_ok and summen.shape == form:
            gut = ~gemeinsam
        else:
            if verhaeltnis[nr] is not None:
                out.append(verhaeltnis[nr])
                continue
            gut = ~(cv2.dilate(voll.astype(np.uint8), kern) > 0)
            if gut.mean() < MESS_MIN_ANTEIL:
                gut = np.ones_like(voll)
        anzahl = int(gut.sum())
        out.append(float(summen[gut].sum(dtype=np.float64)) / (anzahl * n_px) if anzahl else None)
    return out


def _nan_median_spalten(a):
    """Median je Spalte ohne NaN, NaN wo eine Spalte keinen Wert hat.
    Ueber Sortieren - np.nanmedian ist hier rund zwanzigmal langsamer."""
    a = a.reshape(a.shape[0], -1)
    sortiert = np.sort(a, axis=0)              # NaN landen hinten
    anzahl = np.isfinite(a).sum(axis=0)
    unten = np.clip((anzahl - 1) // 2, 0, a.shape[0] - 1)
    oben = np.clip(anzahl // 2, 0, a.shape[0] - 1)
    spalten = np.arange(a.shape[1])
    med = (sortiert[unten, spalten] + sortiert[oben, spalten]) / 2.0
    med[anzahl == 0] = np.nan
    return med


def _verhaeltnis_messung(bloecke, form, kern, fenster=12):
    """
    Helligkeit ueber Verhaeltnisse zu benachbarten Bildern - fuer Serien,
    in denen fast ueberall irgendwann etwas ausbrennt.

    Bisher entschied in diesem Fall jedes Bild fuer sich, welche Bloecke
    zaehlen. Das kippt bei der Nachkalibrierung: wird ein Bild heller,
    brennen mehr Bloecke aus, fallen aus der Messung heraus, und uebrig
    bleiben die dunklen Ecken. Das Bild misst sich DUNKLER, wird noch
    heller gemacht - und so fort bis zum Anschlag. Gesehen in einem
    Kerzenlicht-Zeitraffer mit Slider: einzelne Bilder sprangen um fast
    eine Blende.

    Hier wird jeder Block mit demselben Block eines Bezugs verglichen -
    dem Median der Nachbarbilder (+-fenster), damit auch eine Kamerafahrt
    passt -, und je Bild zaehlt der Median dieser Verhaeltnisse. Wird ein
    Bild um den Faktor k heller, sind alle nicht ausgebrannten
    Verhaeltnisse k, gleich welche Bloecke gerade ausbrennen.
    Rueckgabe: Liste wie bloecke (None, wo so nicht messbar).
    """
    idx = [i for i, b in enumerate(bloecke) if b is not None and b[0].shape == form]
    out = [None] * len(bloecke)
    if len(idx) < 2:
        return out
    s = np.stack([bloecke[i][0].ravel() for i in idx]).astype(np.float64)
    v = np.stack([(cv2.dilate(bloecke[i][1].astype(np.uint8), kern) > 0).ravel() for i in idx])
    s_frei = np.where(v, np.nan, s)
    n = len(idx)
    for j, i in enumerate(idx):
        von, bis = max(0, j - fenster), min(n, j + fenster + 1)
        bezug = _nan_median_spalten(s_frei[von:bis])
        frei = np.isfinite(bezug) & ~v[j]
        if not frei.any():
            continue
        # Sehr dunkle Bloecke rauschen - sie bestimmen das Verhaeltnis nicht mit
        frei &= bezug > np.nanmax(bezug) * 0.01
        if frei.sum() < max(4, int(0.05 * frei.size)):
            continue
        q = s[j][frei] / bezug[frei]
        skala = float(np.nanmean(bezug[np.isfinite(bezug)])) / bloecke[i][2]
        out[i] = float(np.median(q)) * skala
    return out


def get_brightness_nef(filepath, roi_rel=None):
    res = measure_nef(filepath, roi_rel)
    return res['luma'] if res else None

SCHNELL_BREITE_MAX = 1280   # Schnellvorschau: hoechstens so breit


def schnell_bild_laden(pfad, breite, roi_rel=None):
    """
    Liest ein Bild so schnell wie moeglich fuer die Schnellvorschau.

    RAW: das eingebettete Kamera-JPEG statt einer Entwicklung - das ist
    rund zwanzigmal schneller. JPG: verkleinert dekodiert.
    Rueckgabe: (JPEG-Bytes des verkleinerten Bildes, Helligkeit linear)
    oder (None, None).
    """
    img = None
    try:
        if is_raw_file(pfad):
            with rawpy.imread(pfad) as raw:
                try:
                    th = raw.extract_thumb()
                    if th.format == rawpy.ThumbFormat.JPEG:
                        img = bild_dekodieren(th.data, cv2.IMREAD_REDUCED_COLOR_2)
                    else:
                        img = cv2.cvtColor(th.data, cv2.COLOR_RGB2BGR)
                except Exception:
                    rgb = raw.postprocess(use_camera_wb=True, half_size=True,
                                          no_auto_bright=True)
                    img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        else:
            daten = bild_roh(pfad)
            img = bild_dekodieren(daten, cv2.IMREAD_REDUCED_COLOR_2)
            if img is not None and img.shape[1] < breite:
                img = bild_dekodieren(daten, cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is None or img.size == 0:
        return None, None
    h, w = img.shape[:2]
    if w > breite:
        img = cv2.resize(img, (breite, max(1, int(round(h * breite / float(w))))),
                         interpolation=cv2.INTER_AREA)
    mess = img
    if roi_rel:
        hh, ww = img.shape[:2]
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * ww)), ww - 1)
        y1 = min(max(0, int(ry * hh)), hh - 1)
        mess = img[y1:y1 + max(1, int(rh * hh)), x1:x1 + max(1, int(rw * ww))]
    lin = srgb_to_linear(mess)
    luma = float((lin[..., 2] * 0.2126 + lin[..., 1] * 0.7152
                  + lin[..., 0] * 0.0722).mean())
    ok, kodiert = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return (kodiert.tobytes() if ok else None), luma


def helligkeit_lut(faktor):
    """Tabelle fuer cv2.LUT: hebt ein 8-Bit-sRGB-Bild in linearem Licht
    um 'faktor' an."""
    x = np.arange(256, dtype=np.float64) / 255.0
    lin = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    lin = np.clip(lin * float(faktor), 0.0, 1.0)
    s = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(s * 255.0 + 0.5, 0, 255).astype(np.uint8)


def bild_fuer_kachel(f):
    """
    Das Bild fuer die Bildleiste, so klein wie moeglich gelesen.

    RAW: das eingebettete Kamera-JPEG. Es ist meist so gross wie die
    Aufnahme selbst (4288 x 2848); entpackt wird es deshalb nur in
    Viertelgroesse - das ist dreimal schneller und immer noch weit mehr,
    als die 128 Bildpunkte breite Kachel braucht. Nur wenn die Kamera ein
    winziges Vorschaubild eingebettet hat, wird noch einmal ganz gelesen.
    """
    try:
        if is_raw_file(f):
            with rawpy.imread(f) as raw:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format != rawpy.ThumbFormat.JPEG:
                        return cv2.cvtColor(thumb.data, cv2.COLOR_RGB2BGR)
                    roh = thumb.data
                    img = bild_dekodieren(roh, cv2.IMREAD_REDUCED_COLOR_4)
                    if img is None or img.shape[1] < KACHEL_BREITE or img.shape[0] < KACHEL_HOEHE:
                        img = bild_dekodieren(roh, cv2.IMREAD_COLOR)
                    return img
                except Exception:
                    rgb = raw.postprocess(use_camera_wb=True, half_size=True, no_auto_bright=True)
                    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        roh = bild_roh(f)
        img = bild_dekodieren(roh, cv2.IMREAD_REDUCED_COLOR_4)
        if img is None or img.shape[1] < KACHEL_BREITE or img.shape[0] < KACHEL_HOEHE:
            img = bild_dekodieren(roh, cv2.IMREAD_COLOR)
        return img
    except Exception:
        return None


def kachel_aus_klein(img_small, roi_rel, is_kf, werte=None):
    """
    Kachel und Messwerte aus dem schon verkleinerten Bild (128 x 85).
    'werte' sind die beim ersten Lesen gemessenen Zahlen; fehlen sie -
    etwa weil der Messbereich inzwischen ein anderer ist -, werden sie
    aus dem kleinen Bild neu gerechnet.
    """
    combined_img, rgb_img, klein, (b_mean, g_mean, r_mean) = kachel_bauen(img_small, roi_rel)
    if werte is None:
        luma = 0.2989 * r_mean + 0.5870 * g_mean + 0.1140 * b_mean
        werte = {
            # Farbstich in den Lichtern schon beim Einlesen messen - das
            # kostet auf dem 128er Vorschaubild nichts und zeigt, ob das
            # Problem die ganze Sequenz betrifft oder nur ein paar Bilder.
            'hl_bunt': float(lichter_farbstich(rgb_img, linear=False)[0]),
            'luma': float(luma),
            'wb': float(np.log2(max(r_mean, 1e-3) / max(b_mean, 1e-3))),
            'clip': ausgebrannt_anteil(klein),
        }
    daten = dict(werte)
    daten['kf'] = bool(is_kf)
    return combined_img, daten


def process_single_thumb(args):
    """
    (Datei, Kachel, Messwerte, kleines Bild) fuer die Bildleiste.

    Liegt das Bild schon im Zwischenspeicher (vierter Wert der Aufgabe),
    wird es von dort genommen - dann faellt das Lesen der RAW-Datei weg
    und das kleine Bild muss nicht noch einmal gemerkt werden.
    """
    f, roi_rel = args[0], args[1]
    is_kf = args[2] if len(args) > 2 else None
    eintrag = args[3] if len(args) > 3 else None
    if is_kf is None:
        is_kf = check_is_keyframe(sidecar(f))
    if eintrag is not None:
        kachel, daten = vorschau_aus_speicher(eintrag, roi_rel, is_kf)
        if kachel is not None:
            return f, kachel, daten, None
    img = bild_fuer_kachel(f)
    if img is None:
        return f, None, None, None
    klein = cv2.resize(img, (KACHEL_BREITE, KACHEL_HOEHE), interpolation=cv2.INTER_AREA)
    combined_img, daten = kachel_aus_klein(klein, roi_rel, is_kf)
    return f, combined_img, daten, klein


def video_eckdaten(pfad):
    """
    (Breite, Hoehe, Bilder je Sekunde, Dauer in s) eines Videos, gelesen aus
    der Meldung von "ffmpeg -i" (ffprobe ist nicht ueberall dabei).
    None, wenn kein Videostrom zu finden ist. Dauer 0.0, wenn unbekannt.
    """
    try:
        r = subprocess.run([FFMPEG_BIN, "-hide_banner", "-i", pfad],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=30, **OHNE_FENSTER)
    except (OSError, subprocess.SubprocessError):
        return None
    text = r.stderr.decode("utf-8", "ignore")
    zeile = next((z for z in text.splitlines() if "Video:" in z), None)
    if not zeile:
        return None
    m = re.search(r"[ ,](\d{2,5})x(\d{2,5})[ ,\[]", zeile + " ")
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    fps = 25.0
    for muster in (r"([\d.]+) fps", r"([\d.]+)k? tbr"):
        mf = re.search(muster, zeile)
        if mf:
            try:
                fps = float(mf.group(1)) or fps
                break
            except ValueError:
                pass
    dauer = 0.0
    md = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if md:
        dauer = int(md.group(1)) * 3600 + int(md.group(2)) * 60 + float(md.group(3))
    return w, h, fps, dauer


WANDER_RAND = 0.05
WANDER_ARTEN = ('lr', 'ou', 'diag', 'kreis')


def wander_linie(art, t, periode, breite, hoehe, rand=WANDER_RAND):
    """
    Lage der wandernden Grenze zur Zeit t (s) als (Punkt, Normale): Video A
    liegt auf der Seite, wo (p - Punkt) . Normale < 0 ist.

    'lr'     senkrechte Linie, faehrt links <-> rechts (A links)
    'ou'     waagrechte Linie, faehrt oben <-> unten (A oben)
    'diag'   Linie parallel zur Bilddiagonale von links unten nach rechts
             oben, faehrt von links oben nach rechts unten (A links oben)
    'kreis'  Linie durch die Bildmitte, dreht sich einmal je Periode
             (im Uhrzeigersinn; zu Beginn senkrecht, A links)

    Die fahrenden Arten starten in der Mitte und kehren 'rand' vor dem Rand
    um - sinusfoermig, an den Umkehrpunkten langsam und ohne Ruck. Eine
    Periode ist einmal hin und zurueck bzw. eine Umdrehung.
    """
    phase = 2.0 * math.pi * t / max(periode, 0.1)
    s = rand + (0.5 + 0.5 * math.sin(phase)) * (1.0 - 2.0 * rand)
    if art == 'ou':
        return (breite / 2.0, s * hoehe), (0.0, 1.0)
    if art == 'diag':
        laenge = math.hypot(breite, hoehe)
        return (s * breite, s * hoehe), (hoehe / laenge, breite / laenge)
    if art == 'kreis':
        return (breite / 2.0, hoehe / 2.0), (math.cos(phase), math.sin(phase))
    return (s * breite, hoehe / 2.0), (1.0, 0.0)


def grenze_x(t, periode, breite, rand=WANDER_RAND):
    """x der senkrechten Grenze ('lr') zur Zeit t - ganzzahlig."""
    (x, _y), _n = wander_linie('lr', t, periode, breite, 1, rand)
    return int(round(x))


_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe",
                          "Ü": "Ue", "ß": "ss", "„": '"', "“": '"', "”": '"',
                          "–": "-", "—": "-", "…": "..."})


@functools.lru_cache(maxsize=16)
def wander_etikett(text, pixel):
    """
    Die Schrift einer Beschriftung als Deckungsmaske (float32, 0..1), etwa
    'pixel' Punkte hoch, mit Innenabstand - der Kasten ist die ganze Maske.
    Gezeichnet mit Qt (jede Schrift, Umlaute); geht das nicht, mit
    OpenCV (Umlaute umschrieben).
    """
    innen = max(4, int(round(pixel * 0.4)))
    try:
        font = QtGui.QFont()
        font.setPixelSize(int(pixel))
        font.setBold(True)
        fm = QtGui.QFontMetrics(font)
        tw = int(fm.horizontalAdvance(text)) if hasattr(fm, 'horizontalAdvance') \
            else int(fm.width(text))
        th = int(fm.height())
        bw, bh = tw + 2 * innen, th + 2 * innen
        img = QtGui.QImage(bw, bh, QtGui.QImage.Format_Grayscale8)
        img.fill(0)
        maler = QtGui.QPainter(img)
        maler.setRenderHint(QtGui.QPainter.Antialiasing, True)
        maler.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
        maler.setFont(font)
        maler.setPen(QtGui.QColor(255, 255, 255))
        maler.drawText(innen, innen + int(fm.ascent()), text)
        maler.end()
        zeile = img.bytesPerLine()
        roh = np.frombuffer(img.constBits().asstring(zeile * bh), np.uint8)
        maske = roh.reshape(bh, zeile)[:, :bw].astype(np.float32) / 255.0
        if maske.shape == (bh, bw) and maske.max() > 0.5:
            return maske
    except Exception:
        pass
    schrift = cv2.FONT_HERSHEY_SIMPLEX
    t_ = text.translate(_UMLAUTE).encode("ascii", "replace").decode("ascii")
    groesse = pixel / 30.0
    dicke = max(1, int(round(pixel / 15.0)))
    (tw, th), grund = cv2.getTextSize(t_, schrift, groesse, dicke)
    ebene = np.zeros((th + grund + 2 * innen, tw + 2 * innen), np.uint8)
    cv2.putText(ebene, t_, (innen, innen + th), schrift, groesse, 255, dicke, cv2.LINE_AA)
    return ebene.astype(np.float32) / 255.0


def wander_bild(a, b, linie, texte=("Rohfassung", "Purelapse"), art='lr'):
    """
    Setzt ein Bild des Vergleichs zusammen: auf der einen Seite der Linie
    Bild a, auf der anderen Bild b (siehe wander_linie), an der Grenze eine
    helle Linie mit dunklem Saum (sichtbar vor hellem wie dunklem Himmel).
    'linie' ist (Punkt, Normale) oder - wie frueher - nur die x-Lage einer
    senkrechten Grenze.

    Beschriftung: bei 'lr' oben links / oben rechts, bei 'ou' oben links /
    unten links, bei 'diag' oben links / unten rechts, bei 'kreis' in der
    Mitte der jeweiligen Haelfte (wandert mit). Ragt ein Kasten an die
    Grenze heran, blendet er weich aus.
    """
    h, w = a.shape[:2]
    if not isinstance(linie, tuple):
        linie = ((float(linie), h / 2.0), (1.0, 0.0))
    (px, py), (nx, ny) = linie
    bild = b.copy()
    if abs(nx) < 1e-9:
        # waagrecht: A oben (ny > 0) oder unten
        yb = int(round(min(max(py, 0), h)))
        if ny > 0:
            bild[:yb] = a[:yb]
        else:
            bild[yb:] = a[yb:]
    elif abs(ny) < 1e-9:
        xb = int(round(min(max(px, 0), w)))
        if nx > 0:
            bild[:, :xb] = a[:, :xb]
        else:
            bild[:, xb:] = a[:, xb:]
    else:
        # je Zeile ein Stueck: die Grenze schneidet jede Zeile hoechstens einmal
        ys = np.arange(h, dtype=np.float64)
        xb = np.clip(np.round(px - (ys - py) * ny / nx), 0, w).astype(np.int64)
        if nx > 0:
            for y, x_ in enumerate(xb):
                if x_:
                    bild[y, :x_] = a[y, :x_]
        else:
            for y, x_ in enumerate(xb):
                if x_ < w:
                    bild[y, x_:] = a[y, x_:]
    dicke = max(2, int(round(h / 540.0)))
    saum = max(1, dicke // 2)
    lang = float(w + h)
    p1 = (int(round((px - ny * lang) * 16)), int(round((py + nx * lang) * 16)))
    p2 = (int(round((px + ny * lang) * 16)), int(round((py - nx * lang) * 16)))
    gerade = abs(nx) < 1e-9 or abs(ny) < 1e-9
    stil = cv2.LINE_8 if gerade else cv2.LINE_AA
    cv2.line(bild, p1, p2, (28, 28, 28), dicke + 2 * saum, stil, shift=4)
    cv2.line(bild, p1, p2, (255, 255, 255), dicke, stil, shift=4)

    skala = h / 1080.0
    abstand = int(round(24 * skala))
    pixel = max(10, int(round(30 * skala)))
    for seite, text in enumerate(texte):
        text = (text or "").strip()
        if not text:
            continue
        maske = wander_etikett(text, pixel)
        bh, bw = maske.shape
        vz = -1.0 if seite == 0 else 1.0       # A: negative Seite
        if art == 'kreis':
            r = 0.3 * min(w, h)
            cx, cy = w / 2.0 + vz * nx * r, h / 2.0 + vz * ny * r
            kx, ky = int(round(cx - bw / 2.0)), int(round(cy - bh / 2.0))
        else:
            rechts = seite == 1 and art in ('lr', 'diag')
            unten = seite == 1 and art in ('ou', 'diag')
            kx = w - abstand - bw if rechts else abstand
            ky = h - abstand - bh if unten else abstand
        kx = min(max(kx, 0), max(0, w - bw))
        ky = min(max(ky, 0), max(0, h - bh))
        ecken = [(kx, ky), (kx + bw, ky), (kx, ky + bh), (kx + bw, ky + bh)]
        innen = min(vz * ((ex - px) * nx + (ey - py) * ny) for ex, ey in ecken)
        luecke = dicke + saum + 4 * skala
        deckung = min(1.0, max(0.0, (innen - luecke) / max(1.0, 0.5 * bh)))
        if deckung <= 0.0:
            continue
        kx1, ky1 = min(w, kx + bw), min(h, ky + bh)
        m = maske[:ky1 - ky, :kx1 - kx, None]
        stueck = bild[ky:ky1, kx:kx1].astype(np.float32)
        ueber = stueck * 0.45 * (1.0 - m) + 255.0 * m
        mischung = stueck * (1.0 - deckung) + ueber * deckung
        bild[ky:ky1, kx:kx1] = np.clip(mischung + 0.5, 0, 255).astype(np.uint8)
    return bild


KACHEL_BREITE, KACHEL_HOEHE = 128, 85
KACHEL_HOEHE_GESAMT = KACHEL_HOEHE + 30      # mit dem Histogramm darunter


def kachel_bauen(img, roi_rel=None):
    """
    Bild der Kachel in der Bildleiste: verkleinert, darunter das Histogramm.
    Rueckgabe: (Kachel RGB, Bild RGB, Bild BGR klein, Mittelwerte BGR im
    Messbereich)
    """
    # --- Kleineres 3:2 Format für das Raster-Layout ---
    thumb_w, thumb_h = KACHEL_BREITE, KACHEL_HOEHE
    # INTER_AREA mittelt die weggelassenen Bildpunkte, statt sie zu
    # ueberspringen: aus einem 4288 Punkte breiten Bild kommt so eine
    # ruhige Kachel - und der Anteil ausgefressener Lichter zaehlt die
    # Flaeche, nicht zufaellig getroffene einzelne Punkte.
    img_small = (img if img.shape[1] == thumb_w and img.shape[0] == thumb_h
                 else cv2.resize(img, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA))
    if roi_rel:
        rx, ry, rw, rh = roi_rel
        x1 = min(max(0, int(rx * thumb_w)), thumb_w - 1)
        y1 = min(max(0, int(ry * thumb_h)), thumb_h - 1)
        w1 = max(1, min(int(rw * thumb_w), thumb_w - x1))
        h1 = max(1, min(int(rh * thumb_h), thumb_h - y1))
        roi_img = img_small[y1:y1 + h1, x1:x1 + w1]
        b_mean, g_mean, r_mean = cv2.mean(roi_img)[:3]
    else:
        b_mean, g_mean, r_mean = cv2.mean(img_small)[:3]
    hist_h, hist_w = 30, thumb_w
    hist_bgr = np.zeros((hist_h, hist_w, 3), dtype=np.uint8)
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    for i in range(3):
        hist = cv2.calcHist([img_small], [i], None, [hist_w], [0, 256])
        cv2.normalize(hist, hist, 0, hist_h - 2, cv2.NORM_MINMAX)
        pts = np.column_stack((np.arange(hist_w), hist_h - np.int32(np.round(hist.flatten()))))
        cv2.polylines(hist_bgr, [pts], False, colors[i], 1, cv2.LINE_AA)
    hist_bgr[0, :] = [60, 60, 60]
    if roi_rel:
        cv2.rectangle(img_small, (x1, y1), (x1 + w1, y1 + h1), (0, 255, 255), 1)
    rgb_img = cv2.cvtColor(img_small, cv2.COLOR_BGR2RGB)
    hist_rgb = cv2.cvtColor(hist_bgr, cv2.COLOR_BGR2RGB)
    combined_img = np.vstack((rgb_img, hist_rgb))
    return combined_img, rgb_img, img_small, (b_mean, g_mean, r_mean)

def get_exif_data(filepath):
    data = {'shutter': 0.0, 'iso': 100, 'aperture': 0.0, 'time': ''}
    try:
        with open(filepath, 'rb') as f:
            tags = exifread.process_file(f, details=False)
            if 'EXIF ExposureTime' in tags:
                val = tags['EXIF ExposureTime'].values[0]
                data['shutter'] = float(val.num) / float(val.den)
            if 'EXIF ISOSpeedRatings' in tags:
                data['iso'] = int(tags['EXIF ISOSpeedRatings'].values[0])
            if 'EXIF FNumber' in tags:
                val = tags['EXIF FNumber'].values[0]
                data['aperture'] = float(val.num) / float(val.den)
            if 'Image DateTime' in tags:
                data['time'] = str(tags['Image DateTime'])
    except Exception:
        pass
    return data

def exif_series(files):
    """
    Belichtungswert und Aufnahmeabstand je Bild aus den EXIF-Daten.
    EV100 = log2(Blende^2 / Zeit) - log2(ISO/100).
    """
    import datetime
    ev, intervall, zeiten = [], [], []
    for f in files:
        d = get_exif_data(f)
        t, iso, ap = d.get('shutter', 0.0), d.get('iso', 0), d.get('aperture', 0.0)
        if t > 0 and ap > 0 and iso > 0:
            ev.append(math.log2(ap * ap / t) - math.log2(iso / 100.0))
        else:
            ev.append(float('nan'))
        try:
            zeiten.append(datetime.datetime.strptime(d.get('time', ''),
                                                     "%Y:%m:%d %H:%M:%S"))
        except ValueError:
            zeiten.append(None)
    for i in range(len(zeiten)):
        if i > 0 and zeiten[i] and zeiten[i - 1]:
            intervall.append((zeiten[i] - zeiten[i - 1]).total_seconds())
        else:
            intervall.append(float('nan'))
    return ev, intervall

def scan_exif(files, bekannt=None, threads=None, melden=None):
    """
    Liest die Aufnahmedaten einmal fuer die ganze Sequenz.

    Die Dateien werden nebeneinander gelesen - bei tausend Bildern ist
    das der Unterschied zwischen einer halben Minute und ein paar
    Sekunden. Was schon im Zwischenspeicher steht ('bekannt', nach
    Dateiname), wird gar nicht erst angefasst.

    melden: wird waehrend des Lesens mit (fertig, gesamt) aufgerufen und
    darf False zurueckgeben, um abzubrechen. Ohne das stand die
    Oberflaeche in dieser Phase ohne jede Regung - bei einer grossen
    Serie lange genug, dass man sich fragt, ob das Programm noch lebt.
    Gemeldet wird hoechstens fuenfmal je Sekunde; jede Meldung geht ueber
    die Signalschlange der Oberflaeche, und zehntausend davon kosten mehr
    Zeit als das Lesen selbst.

    Rueckgabe: dict mit 'times', 'ev' und 'interval', jeweils in Dateireihenfolge.
    """
    import datetime
    bekannt = bekannt or {}
    fehlen = [f for f in files if f not in bekannt]
    gelesen = {}
    if fehlen:
        gesamt = len(fehlen)
        zuletzt = [0.0]

        def _melde(fertig, immer=False):
            if melden is None:
                return True
            jetzt = time.monotonic()
            if not immer and jetzt - zuletzt[0] < 0.2:
                return True
            zuletzt[0] = jetzt
            return melden(fertig, gesamt) is not False

        # Sagt der Aufrufer gleich ab, wird gar nicht erst gelesen.
        n = 0 if not _melde(0, True) else \
            max(1, min(int(threads or (multiprocessing.cpu_count() or 2)), 16))
        if n == 0:
            pass
        elif n > 1 and gesamt > 4:
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                ergebnisse = pool.map(get_exif_data, fehlen)
                for i, (f, d) in enumerate(zip(fehlen, ergebnisse), 1):
                    gelesen[f] = d
                    if not _melde(i):
                        # map() hat alle Dateien schon eingereiht; ohne das
                        # Streichen liefe das Lesen im Hintergrund weiter.
                        pool.shutdown(wait=False, cancel_futures=True)
                        break
        else:
            for i, f in enumerate(fehlen, 1):
                gelesen[f] = get_exif_data(f)
                if not _melde(i):
                    break
        _melde(len(gelesen), True)
    times, ev = [], []
    for f in files:
        d = gelesen.get(f) or bekannt.get(f) or {}
        try:
            times.append(datetime.datetime.strptime(d.get('time', ''), "%Y:%m:%d %H:%M:%S"))
        except ValueError:
            times.append(None)
        s = d.get('shutter', 0.0) or 0.0
        iso = d.get('iso', 0) or 0
        ap = d.get('aperture', 0.0) or 0.0
        if s > 0 and ap > 0 and iso > 0:
            ev.append(math.log2(ap * ap / s) - math.log2(iso / 100.0))
        else:
            ev.append(float('nan'))
    return {'times': times, 'ev': ev, 'interval': intervalle(times),
            'daten': dict(gelesen)}


def intervalle(times):
    """Abstand jedes Bildes zum vorigen in Sekunden (nan, wo unbekannt)."""
    aus = [float('nan')] * len(times)
    for i in range(1, len(times)):
        if times[i] and times[i - 1]:
            d = (times[i] - times[i - 1]).total_seconds()
            if d > 0:
                aus[i] = d
    if len(aus) > 1 and not math.isnan(aus[1]):
        aus[0] = aus[1]
    return aus


def reihenfolge_nach_zeit(times):
    """
    Die Reihenfolge der Aufnahmen als Liste von Plaetzen - oder None,
    wenn umsortieren nicht noetig oder nicht verantwortbar ist.

    Purelapse nimmt die Bilder sonst so, wie sie im Ordner stehen: nach
    Namen. Dateinamen tragen aber oft nur die Uhrzeit ("08-24-45.jpg").
    Liegen dann mehrere Tage in einem Ordner, reiht die alphabetische
    Ordnung sie nach Tageszeit auf, und das Video springt zwischen den
    Tagen hin und her.

    Umgestellt wird nur, wenn jedes Bild eine eigene Aufnahmezeit hat:
    Fehlt sie auch nur bei einem, bliebe dessen Platz Glueckssache - und
    teilen sich zwei Bilder dieselbe Sekunde, ist die Reihenfolge nicht
    aus der Zeit zu lesen. Das ist der Fall, wenn zwei Kameras
    nebeneinander in zwei Ordner aufnehmen: Dort gibt die Ordnung der
    Ordner den Ausschlag, nicht die Uhr. Im Zweifel bleibt alles, wie es
    im Ordner steht.
    """
    if not times or any(t is None for t in times):
        return None
    if len(set(times)) != len(times):
        return None
    folge = sorted(range(len(times)), key=lambda i: (times[i], i))
    return None if folge == list(range(len(times))) else folge


def exif_umordnen(exif, folge):
    """Die Aufnahmedaten in die neue Reihenfolge bringen; die Abstaende
    zwischen den Bildern gelten dann anders und werden neu gerechnet."""
    times = [exif['times'][i] for i in folge]
    return {'times': times, 'ev': [exif['ev'][i] for i in folge],
            'interval': intervalle(times), 'daten': exif.get('daten', {})}

def find_sequence_gaps(times, tolerance=1.6, window=21):
    """
    Sucht fehlende Bilder anhand der Aufnahmezeiten, robust gegen die
    wachsende/schrumpfende Belichtungszeit bei Holy-Grail-Aufnahmen (mit-
    laufender Median statt fester Vergleichswert).
    Rueckgabe: (Liste von (Index, Sekunden, fehlende Bilder),
                [kleinstes, mittleres, groesstes uebliches Intervall])
    """
    paare = [(i, (times[i] - times[i - 1]).total_seconds())
             for i in range(1, len(times)) if times[i] and times[i - 1]]
    paare = [(i, d) for i, d in paare if d > 0]
    if len(paare) < 8:
        return [], [0.0, 0.0, 0.0]
    idx = np.array([i for i, _ in paare])
    d = np.array([v for _, v in paare], dtype=np.float64)
    h = max(3, window // 2)
    basis = np.array([np.median(d[max(0, k - h):min(d.size, k + h + 1)])
                      for k in range(d.size)])
    gaps = []
    for k in range(d.size):
        if basis[k] <= 0:
            continue
        verhaeltnis = d[k] / basis[k]
        if verhaeltnis >= tolerance:
            gaps.append((int(idx[k]), float(d[k]), max(1, int(round(verhaeltnis)) - 1)))
    return gaps, [float(basis.min()), float(np.median(basis)), float(basis.max())]

def format_shutter(s):
    if s <= 0:
        return "N/A"
    if s < 0.3:
        return f"1/{int(round(1/s))}s"
    return f"{s:.1f}s"
# ==========================================================================
#  DEFLICKER-BASISWERTE UND DATEI-HELFER
# ==========================================================================
def pl_ordner(target_dir, anlegen=False):
    """Der Purelapse-Ordner im Bilderordner. Beim Schreiben anlegen=True."""
    d = os.path.join(target_dir, PL_ORDNER)
    if anlegen:
        os.makedirs(d, exist_ok=True)
    return d


# --------------------------------------------------------------------------
#  Star Trails: ab einem Keyframe Sternspuren, bis zu einem zweiten (oder
#  bis zum Ende), danach laeuft das Video normal weiter
# --------------------------------------------------------------------------
STERNSPUREN_DB = "purelapse_sternspuren.json"
SPUR_ARTEN = ('wachsend', 'komet')
SPUR_AUSKLINGEN = (0.0, 1.0, 2.0, 3.0, 5.0)     # Sekunden nach dem Ende
SPUR_SCHWEIF_STANDARD = 30


def sternspuren_normal(d):
    """Gespeicherte Einstellungen in gueltiger Form (oder None ohne Start)."""
    if not isinstance(d, dict) or not d.get('start'):
        return None
    art = d.get('art') if d.get('art') in SPUR_ARTEN else 'wachsend'
    try:
        schweif = max(2, min(1000, int(d.get('schweif', SPUR_SCHWEIF_STANDARD))))
    except (TypeError, ValueError):
        schweif = SPUR_SCHWEIF_STANDARD
    try:
        aus = float(d.get('ausklingen', 2.0))
    except (TypeError, ValueError):
        aus = 2.0
    aus = min(SPUR_AUSKLINGEN, key=lambda s: abs(s - aus))
    return {'start': str(d['start']), 'ende': str(d['ende']) if d.get('ende') else None,
            'art': art, 'schweif': schweif, 'ausklingen': aus}


def sternspuren_laden(target_dir):
    if not target_dir:
        return None
    try:
        with open(pl_datei(target_dir, STERNSPUREN_DB), encoding="utf-8") as f:
            return sternspuren_normal(json.load(f))
    except (OSError, ValueError):
        return None


def sternspuren_speichern(target_dir, d):
    """Merkt sich die Star-Trails-Einstellung des Ordners (None: loeschen)."""
    if not target_dir:
        return
    d = sternspuren_normal(d)
    pfad = pl_datei(target_dir, STERNSPUREN_DB, anlegen=d is not None)
    if d is None:
        try:
            os.remove(pfad)
        except OSError:
            pass
        return
    datei_atomar(pfad, json.dumps(d, ensure_ascii=False, indent=1))


def sternspuren_bereich(d, staemme):
    """Die Dateistaemme mit Star Trails, in der Reihenfolge der Serie -
    vom Start-Keyframe bis zum End-Keyframe (oder bis zum letzten Bild).
    Leer, wenn der Start nicht (mehr) in der Serie ist."""
    d = sternspuren_normal(d)
    staemme = list(staemme)
    if d is None or d['start'] not in staemme:
        return []
    a = staemme.index(d['start'])
    e = staemme.index(d['ende']) if d['ende'] in staemme else len(staemme) - 1
    if e < a:
        e = len(staemme) - 1
    return staemme[a:e + 1]


def sternspuren_text(d, staemme, de=True):
    """Kurzbeschreibung fuer Statuszeile und Dialog."""
    d = sternspuren_normal(d)
    if d is None:
        return ("Keine Star Trails." if de else "No star trails.")
    bereich = sternspuren_bereich(d, staemme)
    if not bereich:
        return (f"Star Trails: Start-Keyframe {d['start']} ist nicht in der Serie – ohne Wirkung."
                if de else f"Star trails: start keyframe {d['start']} is not in the sequence – no effect.")
    bis = (d['ende'] if d['ende'] and d['ende'] in staemme
           else ("Ende" if de else "end"))
    art = ({'wachsend': "wachsende Spuren", 'komet': f"Kometenschweif ({d['schweif']} Bilder)"}
           if de else {'wachsend': "growing trails", 'komet': f"comet tail ({d['schweif']} frames)"})[d['art']]
    aus = (f", danach {d['ausklingen']:g} s ausklingen" if de else f", then fading out over {d['ausklingen']:g} s") \
        if d['ausklingen'] else (", danach sofort normal" if de else ", then straight back to normal")
    return (f"★ Star Trails von {d['start']} bis {bis} ({len(bereich)} Bilder): {art}{aus}."
            if de else f"★ Star trails from {d['start']} to {bis} ({len(bereich)} frames): {art}{aus}.")


class SternSpuren:
    """
    Rechnet Bild fuer Bild die Sternspuren fuers Video.

    Im Bereich (vom Start- bis zum End-Keyframe) zeigt jedes Videobild das
    Hellste aller Bilder seit dem Start - die Sterne ziehen Spuren
    (wachsend). Als Kometenschweif verblassen aeltere Spuren gleichmaessig:
    jedes Bild nimmt der Spur 1/'schweif' der vollen Helligkeit, ein heller
    Stern ist nach 'schweif' Bildern ganz weg, ein schwacher frueher. Nie
    wird ein Bild dunkler als die Aufnahme selbst. Nach dem Ende blenden die
    Spuren in 'ausklingen' Sekunden gleichmaessig aus (oder sind sofort
    weg), dann laeuft das Video normal weiter.
    """

    def __init__(self, einst, staemme, fps):
        d = sternspuren_normal(einst)
        self.bereich = set(sternspuren_bereich(d, staemme)) if d else set()
        self.aktiv = bool(self.bereich)
        self.komet = d['schweif'] if (d and d['art'] == 'komet') else None
        try:
            fps = float(fps)
        except (TypeError, ValueError):
            fps = 25.0
        self.aus_schritte = int(round((d['ausklingen'] if d else 0.0) * fps))
        self.acc = None
        self.nach = 0

    def bild(self, roh, final, stamm):
        """roh: das Bild des Augenblicks; final: was ohne Spuren ins Video
        ginge (mit Bewegungsunschaerfe). Rueckgabe: das Videobild."""
        if not self.aktiv:
            return final
        if stamm in self.bereich:
            self.nach = 0
            if self.acc is None or self.acc.shape != roh.shape:
                self.acc = roh.astype(np.float32)
            else:
                if self.komet:
                    self.acc -= bild_hoechstwert(roh) / float(self.komet)
                np.maximum(self.acc, roh, out=self.acc)
            return np.clip(self.acc + 0.5, 0, bild_hoechstwert(roh)).astype(roh.dtype)
        if self.acc is not None and self.nach < self.aus_schritte and self.acc.shape == final.shape:
            self.nach += 1
            gewicht = 1.0 - self.nach / float(self.aus_schritte + 1)
            f = final.astype(np.float32)
            out = f + np.maximum(self.acc - f, 0) * gewicht
            return np.clip(out + 0.5, 0, bild_hoechstwert(final)).astype(final.dtype)
        self.acc = None
        return final


def pl_datei(target_dir, name, anlegen=False):
    """Pfad einer Purelapse-Datei (Messwerte, Protokolle) im Purelapse-Ordner."""
    return os.path.join(pl_ordner(target_dir, anlegen), name)


# Reihenfolge der Engines in der Auswahl (gespeichert wird die Stelle)
ENGINE_REIHE = ('art', 'rt', 'dt', 'lr', 'rr')


def engine_aus_index(i):
    return ENGINE_REIHE[i] if 0 <= i < len(ENGINE_REIHE) else 'art'


# Lightroom exportiert hierher; daraus entsteht das Video
LR_EXPORT_ORDNER = "Lightroom_Export"
# Feinabgleich des Exports: groesster Ausgleich je Bild in Blenden
LR_FEIN_MAX = 0.5


def lr_export_ordner(target_dir):
    return os.path.join(pl_ordner(target_dir), LR_EXPORT_ORDNER)


LR_XMP_FEHLT = {
    'de': "Zu diesem Bild gibt es noch keine Lightroom-XMP mit "
          "Entwicklungseinstellungen.\n\n"
          "In Lightroom Classic die Bilder der Serie auswählen und "
          "Metadaten → Metadaten in Datei speichern (Strg+S). Danach "
          "stehen die Einstellungen hier zur Verfügung.",
    'en': "There is no Lightroom XMP with develop settings for this image "
          "yet.\n\nIn Lightroom Classic select the frames of the sequence "
          "and choose Metadata → Save Metadata to File (Ctrl+S). The "
          "settings are available here afterwards.",
}
LR_EXPORT_ENDUNGEN = (".jpg", ".JPG", ".jpeg", ".JPEG", ".tif", ".TIF", ".tiff", ".TIFF")


def lr_export_datei(ordner, stem):
    """Das aus Lightroom exportierte Bild zu einem RAW oder None."""
    for ext in LR_EXPORT_ENDUNGEN:
        pfad = os.path.join(ordner, stem + ext)
        if os.path.exists(pfad):
            return pfad
    return None


RR_RRDATA_FEHLT = {
    'de': "In diesem Ordner hat noch kein Bild eine RapidRAW-Bearbeitung "
          "(.rrdata).\n\n"
          "Purelapse übernimmt den Look aus RapidRAW, statt ihn zu erfinden: "
          "Bitte den Ordner in RapidRAW öffnen und mindestens ein Bild der "
          "Serie bearbeiten – am besten die Keyframes, mit 5 Sternen "
          "markiert. Danach Pass 1 erneut starten.",
    'en': "No image in this folder has a RapidRAW edit (.rrdata) yet.\n\n"
          "Purelapse takes the look from RapidRAW instead of inventing one: "
          "please open the folder in RapidRAW and edit at least one frame of "
          "the sequence – ideally the keyframes, marked with 5 stars. Then "
          "start pass 1 again.",
}
RR_HINWEIS_KURZ = {
    'de': "RapidRAW braucht kein Basisprofil: Purelapse arbeitet mit den "
          ".rrdata-Dateien. Ablauf: in RapidRAW die Keyframes bearbeiten und "
          "mit 5 Sternen markieren, dann Pass 1 und Pass 2. Entwickelt wird mit "
          "„RapidRAW export“ (ab RapidRAW 1.6), ohne dass RapidRAW sich öffnet.",
    'en': "RapidRAW needs no base profile: Purelapse works with the .rrdata "
          "files. Workflow: edit the keyframes in RapidRAW and mark them with "
          "5 stars, then pass 1 and pass 2. Developing uses “RapidRAW export” "
          "(RapidRAW 1.6 or newer) without opening RapidRAW.",
}
RR_KEYFRAME_HINWEIS = {
    'de': "RapidRAW: Keyframes in RapidRAW bearbeiten und dort mit 5 Sternen "
          "markieren – Purelapse liest die Sterne aus der .rrdata. Formmasken "
          "wandern mit, wenn unten „Masken zwischen Keyframes“ gewählt ist; "
          "sonst, wie Pinsel und KI-Retusche, wechseln sie in der Mitte "
          "zwischen zwei Keyframes.",
    'en': "RapidRAW: edit keyframes in RapidRAW and mark them there with 5 "
          "stars – Purelapse reads the stars from the .rrdata. Shape masks "
          "move along when “Masks between keyframes” is set below; otherwise, "
          "like brush and AI retouching, they switch halfway between two keyframes.",
}


# So lange darf RapidRAW ohne ein neues Bild arbeiten, bevor Purelapse
# von einem Haenger ausgeht (erstes Bild: Programmstart, Objektivdaten ...).
RR_STILLSTAND_SEK = 300


def rr_verknuepfen(dateien, ordner):
    """
    Legt in 'ordner' Verknuepfungen auf die Bilder und ihre .rrdata an -
    damit "RapidRAW export" genau diese Bilder in einem Aufruf entwickelt
    (als Quelle nimmt es einen ganzen Ordner samt Unterordnern).
    Zuerst feste Verknuepfungen (brauchen dasselbe Laufwerk), dann
    symbolische (unter Windows nur mit Entwicklermodus).
    Rueckgabe: 'hart', 'symbolisch' oder '' (geht nicht - dann einzeln).
    """
    for art in ('hart', 'symbolisch'):
        shutil.rmtree(ordner, ignore_errors=True)
        try:
            os.makedirs(ordner)
            for f in dateien:
                for quelle in (f, sidecar(f)):
                    ziel = os.path.join(ordner, os.path.basename(quelle))
                    if art == 'hart':
                        os.link(quelle, ziel)
                    else:
                        os.symlink(os.path.abspath(quelle), ziel)
            return art
        except (OSError, NotImplementedError, AttributeError):
            continue
    shutil.rmtree(ordner, ignore_errors=True)
    return ''


def rr_ausgaben(ordner):
    """Fertige Ausgaben von RapidRAW: {Stamm: Pfad}."""
    out = {}
    try:
        namen = os.listdir(ordner)
    except OSError:
        return out
    for name in namen:
        stamm = rr_ausgabe_stamm(name)
        if stamm:
            out[stamm] = os.path.join(ordner, name)
    return out


class RrAbbruch(RuntimeError):
    """Der Lauf wurde von aussen abgebrochen."""


class RrStillstand(RuntimeError):
    """RapidRAW liefert seit RR_STILLSTAND_SEK kein Bild mehr.

    Traegt mit, wie weit es gekommen war und welche Bilder noch
    ausstanden. Das trennt zwei ganz verschiedene Faelle: Kam gar kein
    Bild, ist meist die Fassung zu alt und RapidRAW hat sein Fenster
    geoeffnet. Blieb es mittendrin stehen, kann das nicht die Ursache
    sein - dann liegt es an einem bestimmten Bild oder am Arbeitsspeicher,
    und dann will man wissen, an welchem.
    """

    def __init__(self, fertig=0, gesamt=0, offen=()):
        super().__init__("RapidRAW steht still")
        self.fertig = int(fertig)
        self.gesamt = int(gesamt)
        self.offen = list(offen)


def rr_export_lauf(cli, files, out_dir, tief=False, quality=100, abbruch=None,
                   takt=None, beginn=None, bericht=None, einzeln_gleichzeitig=2,
                   pausiert=None, prozess=None):
    """
    Entwickelt 'files' mit "RapidRAW export" nach out_dir/STAMM.jpg
    (16 Bit: STAMM.tif). Gemeinsamer Kern fuer Pass 2, die Vorschau und
    die Bildleiste.

    RapidRAW nimmt als Quelle ein Bild oder einen ganzen Ordner samt
    Unterordnern. Im Bilderordner liegen aber auch Purelapses eigene
    Ausgaben und vielleicht die JPGs der Kamera. Deshalb entsteht ein
    Arbeitsordner mit Verknuepfungen auf genau diese Bilder: ein Aufruf
    fuer die ganze Serie, RapidRAW verteilt selbst auf mehrere Kerne.
    Laesst das Laufwerk keine Verknuepfungen zu, kommt jedes Bild einzeln.

    RapidRAW nennt die Ausgabe BILD_edited.jpeg und gibt ihr das Datum der
    Aufnahme. Purelapse legt sie als BILD.jpg mit dem Datum von jetzt ab -
    am Datum erkennt es, welche Bilder sich geaendert haben.

    abbruch()        True: Prozesse beenden, RrAbbruch
    takt(fertig)     nach jedem Blick auf den Fortschritt
    beginn(art, cmds, gleichzeitig)   bevor der erste Prozess startet
    bericht          dict, wird gefuellt: procs, cmds, logs, art
    pausiert()       True: gerade angehalten (Bildleiste) - kein neuer
                     Prozess, und die Zeit zaehlt nicht zum Stillstand
    prozess(proc)    bekommt jeden gestarteten Prozess
    """
    if bericht is None:
        bericht = {}
    bericht.update(procs=[], cmds=[], logs=[], art='')
    if not files:
        return bericht
    quelle = os.path.join(out_dir, ".rapidraw_quelle")
    ausgabe = os.path.join(out_dir, ".rapidraw_ausgabe")
    shutil.rmtree(ausgabe, ignore_errors=True)
    os.makedirs(ausgabe, exist_ok=True)
    stems = [nur_name(f) for f in files]
    gesucht = set(stems)
    art = rr_verknuepfen(files, quelle)
    bericht['art'] = art
    if art:
        cmds = [rr_export_befehl(cli, quelle, ausgabe, tief, quality)]
        gleichzeitig = 1
    else:
        endung = ".tiff" if tief else ".jpeg"
        cmds = [rr_export_befehl(cli, f, os.path.join(ausgabe, st + "_edited" + endung),
                                 tief, quality)
                for f, st in zip(files, stems)]
        gleichzeitig = max(1, min(einzeln_gleichzeitig, len(cmds)))
    if beginn:
        beginn(art, cmds, gleichzeitig)
    freigaben = sorted({os.path.dirname(os.path.abspath(f)) for f in files})
    env = os.environ.copy()
    offen = list(cmds)
    laufend = []
    zuletzt_neu, zuletzt_zahl = time.time(), 0
    verschoben = set()

    def abholen():
        # Jedes fertige Bild gleich in den Ausgabeordner: dort sieht man
        # den Fortschritt, und ein Abbruch verliert nichts. Schreibt
        # RapidRAW noch daran, schreibt es unter Linux in dieselbe Datei
        # weiter; unter Windows schlaegt das Umbenennen dann fehl und
        # klappt beim naechsten Blick.
        for st, pfad in rr_ausgaben(ausgabe).items():
            if st not in gesucht:
                continue
            ziel = os.path.join(out_dir, st + (".tif" if tief else ".jpg"))
            try:
                os.replace(pfad, ziel)
                os.utime(ziel, None)
                verschoben.add(st)
            except OSError:
                pass

    durch = False
    blick = time.time()
    try:
        while offen or laufend:
            jetzt = time.time()
            angehalten = bool(pausiert and pausiert())
            if angehalten:
                # Angehalten rechnet niemand: die Zeit zaehlt nicht
                zuletzt_neu += jetzt - blick
            blick = jetzt
            if abbruch and abbruch():
                for pr in laufend:
                    prozess_beenden(pr)
                for pr in laufend:
                    try:
                        pr.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                raise RrAbbruch()
            while offen and len(laufend) < gleichzeitig and not angehalten:
                cmd = offen.pop(0)
                try:
                    lf = tempfile.TemporaryFile()
                except OSError:
                    lf = None
                pr = subprocess.Popen(
                    engine_befehl(cmd, env, freigaben=freigaben), env=env,
                    stdout=lf or subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if lf else subprocess.DEVNULL,
                    **OHNE_FENSTER)
                laufend.append(pr)
                if prozess:
                    prozess(pr)
                bericht['procs'].append(pr)
                bericht['logs'].append(lf)
                bericht['cmds'].append(cmd)
            laufend = [pr for pr in laufend if pr.poll() is None]
            abholen()
            fertig = len(verschoben)
            if takt:
                takt(fertig)
            if fertig != zuletzt_zahl:
                zuletzt_neu, zuletzt_zahl = time.time(), fertig
            elif laufend and time.time() - zuletzt_neu > RR_STILLSTAND_SEK:
                # Eine RapidRAW-Fassung ohne "export" (vor 1.6) oeffnet
                # stattdessen ihr Fenster und kehrt nie zurueck.
                for pr in laufend:
                    prozess_beenden(pr)
                raise RrStillstand(len(verschoben), len(gesucht),
                                   [st for st in stems if st not in verschoben])
            if offen or laufend:
                time.sleep(0.5)
        durch = True
    finally:
        # Nach einem regulaeren Ende ist alles fertig. Nach einem Abbruch
        # liegt im Arbeitsordner, was RapidRAW gerade schrieb - das bleibt
        # dort und verschwindet mit ihm. Was schon abgeholt ist, bleibt:
        # der naechste Lauf setzt darauf auf (die juengsten verwirft
        # _sichere_teilstand, falls RapidRAW an ihnen noch schrieb).
        if durch:
            abholen()
        for ordner in (quelle, ausgabe):
            # Unter Windows haelt ein eben beendeter Prozess seine Dateien
            # manchmal noch einen Augenblick fest
            for _ in range(20):
                shutil.rmtree(ordner, ignore_errors=True)
                if not os.path.exists(ordner):
                    break
                time.sleep(0.05)
    return bericht


def rr_letzte_zeile(bericht):
    """Letzte Ausgabezeile eines fehlgeschlagenen RapidRAW-Aufrufs."""
    letzte = ""
    for lf, pr in zip(bericht.get('logs', []), bericht.get('procs', [])):
        if lf is None or pr.returncode in (0, None):
            continue
        try:
            lf.flush()
            lf.seek(0)
            zeilen = [z.strip() for z in lf.read().decode("utf-8", "ignore").splitlines()
                      if z.strip()]
            if zeilen:
                letzte = zeilen[-1][:200]
        except (OSError, ValueError):
            pass
    return letzte


DT_HINWEIS_KURZ = {
    'de': "Darktable braucht kein Basisprofil: Purelapse arbeitet mit den "
          "vorhandenen .xmp-Dateien. Es schreibt die Belichtung und überträgt "
          "die Module der Keyframes in die Bilder dazwischen.",
    'en': "Darktable needs no base profile: Purelapse works with the existing "
          ".xmp files. It writes the exposure and carries the modules of the "
          "keyframes over to the frames in between.",
}
LR_HINWEIS_KURZ = {
    'de': "Lightroom Classic hat keine Kommandozeile – Purelapse arbeitet mit "
          "den .xmp-Dateien. Ablauf: in Lightroom alle Bilder wählen → "
          "Metadaten in Datei speichern (Strg+S). Pass 1 und Pass 2 schreiben "
          "Belichtung und Keyframes hinein. Dann in Lightroom „Metadaten aus "
          "Dateien lesen“, nach Purelapse/" + LR_EXPORT_ORDNER + " exportieren "
          "und Pass 2 noch einmal starten: daraus entsteht das Video.",
    'en': "Lightroom Classic has no command line – Purelapse works with the "
          ".xmp files. Workflow: in Lightroom select all frames → Save Metadata "
          "to File (Ctrl+S). Pass 1 and pass 2 write the exposure and keyframes "
          "into them. Then in Lightroom “Read Metadata from Files”, export to "
          "Purelapse/" + LR_EXPORT_ORDNER + " and start pass 2 again: the video "
          "is built from that export.",
}


def zwischen_ordner(target_dir):
    """Ordner der entwickelten Zwischenbilder (Deflickered_JPG)."""
    return os.path.join(pl_ordner(target_dir), ZWISCHEN_ORDNER)


def ist_purelapse_video(name):
    return "_Purelapse_" in name and name.lower().endswith((".mp4", ".mov"))


def alte_ablage_umraeumen(target_dir):
    """
    Bis 2.42 lagen Videos, Deflickered_JPG und die purelapse_*-Dateien lose
    im Bilderordner. Raeumt sie einmalig in den Purelapse-Ordner.
    Liegt dort schon eine gleichnamige Datei, bleibt die alte, wo sie ist -
    ueberschrieben wird nichts.
    Rueckgabe: (verschobene Namen, nicht verschobene Namen)
    """
    try:
        namen = os.listdir(target_dir)
    except OSError:
        return [], []
    alt = set((DEFLICKER_DB, CALIB_DB, RESULT_DB, ZWISCHEN_ORDNER) + PROTOKOLLE)
    kandidaten = sorted(n for n in namen
                        if (n in alt or ist_purelapse_video(n))
                        and (os.path.isfile(os.path.join(target_dir, n))
                             or (n == ZWISCHEN_ORDNER
                                 and os.path.isdir(os.path.join(target_dir, n)))))
    if not kandidaten:
        return [], []
    try:
        ziel_ordner = pl_ordner(target_dir, anlegen=True)
    except OSError:
        return [], kandidaten
    verschoben, geblieben = [], []
    for n in kandidaten:
        ziel = os.path.join(ziel_ordner, n)
        if os.path.exists(ziel):
            geblieben.append(n)
            continue
        try:
            shutil.move(os.path.join(target_dir, n), ziel)
            verschoben.append(n)
        except OSError:
            geblieben.append(n)
    return verschoben, geblieben


def save_base_ev(target_dir, mapping):
    # Ohne diese Werte fehlen Pass 2 die Grundlagen der Keyframe-Uebergaenge:
    # ein Fehler muss den Lauf anhalten, nicht nur auf der Konsole stehen.
    datei_atomar(pl_datei(target_dir, DEFLICKER_DB, anlegen=True),
                 json.dumps(mapping, indent=1))

def arp_fingerprint(arp_path):
    try:
        with open(arp_path, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()[:16]
    except OSError:
        return ""

def load_dev_index(out_dir):
    try:
        with open(os.path.join(out_dir, DEV_INDEX), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def save_dev_index(out_dir, index):
    # Nur ein Merker zum Ueberspringen - fehlt er, wird neu entwickelt.
    try:
        datei_atomar(os.path.join(out_dir, DEV_INDEX), json.dumps(index, indent=0))
    except OSError:
        pass

# Zwischenbilder der Engine: JPG (Standard) oder 16-Bit-TIFF
ZW_JPG = (".jpg", ".JPG")
ZW_TIF = (".tif", ".TIF", ".tiff")


def zw_endungen(tief=False):
    return ZW_TIF if tief else ZW_JPG


def zw_datei(out_dir, stem, tief=False):
    """Pfad des vorhandenen Zwischenbildes oder None. 'stem' ist die
    Kennung - mit Unterordnern also "100/DSC_0001"."""
    for ext in zw_endungen(tief):
        pfad = os.path.join(out_dir, *stem.split("/")) + ext
        if os.path.exists(pfad):
            return pfad
    return None


def _dev_kennung(f, tief):
    # Das Format gehoert zum Entwicklungsstand: wer umschaltet, bekommt die
    # Bilder neu entwickelt, statt alte im falschen Format weiterzuverwenden.
    return arp_fingerprint(sidecar(f)) + ("|16" if tief else "")


def pending_development(files, out_dir, tief=False):
    index = load_dev_index(out_dir)
    todo = []
    for f in files:
        stem = datei_stamm(f)
        if zw_datei(out_dir, stem, tief) is None or index.get(stem, "") != _dev_kennung(f, tief):
            todo.append(f)
    return todo

def mark_developed(files, out_dir, tief=False):
    """Merkt sich, mit welchem Profilstand ein Bild entwickelt wurde -
    aber nur fuer Bilder, deren Zwischenbild auch wirklich da ist."""
    index = load_dev_index(out_dir)
    for f in files:
        stem = datei_stamm(f)
        if zw_datei(out_dir, stem, tief) is not None:
            index[stem] = _dev_kennung(f, tief)
    save_dev_index(out_dir, index)


def bild_lesen(pfad):
    """JPG (8 Bit) oder TIFF (16 Bit bleibt 16 Bit), immer als BGR."""
    return bild_datei_lesen(pfad, cv2.IMREAD_ANYDEPTH | cv2.IMREAD_COLOR)


def bild_hoechstwert(img):
    return 65535 if img.dtype == np.uint16 else 255

def load_queue():
    data = konfig_lesen('warteschlange', standard=[])
    return data if isinstance(data, list) else []

def save_queue(jobs):
    konfig_setzen('warteschlange', list(jobs))

def load_residuals(target_dir, files=None):
    """
    Restflackern des letzten Pass-2-Laufs aus purelapse_result.json.
    Wird 'files' übergeben, kommt die Rückgabe exakt in dieser Reihenfolge
    und Länge zurück (fehlende Werte als NaN) - so bleibt die Kurve auch
    dann korrekt zugeordnet, wenn sich die Dateimenge zwischen zwei Läufen
    veraendert hat.
    """
    try:
        with open(pl_datei(target_dir, RESULT_DB), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if files is None:
        return [float(v) for _, v in sorted(data.items())]
    out = []
    for f in files:
        key = bild_name(f)
        try:
            out.append(float(data.get(key, float('nan'))))
        except (TypeError, ValueError):
            out.append(float('nan'))
    return out

def save_residuals(target_dir, mapping):
    # Nur fuer die Anzeige im Diagramm.
    try:
        datei_atomar(pl_datei(target_dir, RESULT_DB, anlegen=True), json.dumps(mapping, indent=0))
    except OSError:
        pass

def load_calib(target_dir):
    try:
        with open(pl_datei(target_dir, CALIB_DB), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def save_calib(target_dir, mapping):
    # Gehoert zu den Korrekturen in den Sidecars: geht sie verloren, rechnet
    # der naechste Lauf mit falschen Ausgangswerten.
    datei_atomar(pl_datei(target_dir, CALIB_DB, anlegen=True), json.dumps(mapping, indent=1))

def write_check_log(target_dir, filename, header, issues, checked):
    try:
        with open(pl_datei(target_dir, filename, anlegen=True), "w", encoding="utf-8") as f:
            f.write(header + "\n")
            f.write(f"Geprüft: {checked} Profile\n")
            f.write(f"Auffälligkeiten: {len(issues)}\n\n")
            if not issues:
                f.write("Keine Abweichungen gefunden. Die Profile entsprechen "
                        "formal dem Original.\n")
            else:
                for line in issues:
                    f.write(line + "\n")
    except OSError as e:
        print(f"Fehler beim Schreiben von {filename}: {e}")

def save_report(target_dir, filename, rows):
    """Schreibt ein Messprotokoll als CSV in den Purelapse-Ordner."""
    if not rows:
        return
    try:
        import csv
        path = pl_datei(target_dir, filename, anlegen=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    except OSError as e:
        print(f"Fehler beim Schreiben von {filename}: {e}")

def load_base_ev(target_dir):
    try:
        with open(pl_datei(target_dir, DEFLICKER_DB), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

# ==========================================================================
#  GLÄTTUNG DER ZIEL-HELLIGKEITSKURVE
# ==========================================================================
def _pava_monotone(y, increasing=True):
    """Isotone Regression (Pool Adjacent Violators)."""
    v_in = np.asarray(y, dtype=np.float64)
    if not increasing:
        v_in = -v_in
    n = v_in.size
    vals = np.empty(n, dtype=np.float64)
    wts = np.empty(n, dtype=np.float64)
    lens = np.empty(n, dtype=np.int64)
    j = -1
    for i in range(n):
        j += 1
        vals[j] = v_in[i]
        wts[j] = 1.0
        lens[j] = 1
        while j > 0 and vals[j - 1] > vals[j]:
            w = wts[j - 1] + wts[j]
            vals[j - 1] = (wts[j - 1] * vals[j - 1] + wts[j] * vals[j]) / w
            wts[j - 1] = w
            lens[j - 1] += lens[j]
            j -= 1
    out = np.empty(n, dtype=np.float64)
    pos = 0
    for k in range(j + 1):
        out[pos:pos + lens[k]] = vals[k]
        pos += lens[k]
    return out if increasing else -out

def two_pass_smooth(data_array, is_sunset_sunrise_mode=0, smooth_amount=50):
    """Erzeugt die geglättete Ziel-Helligkeitskurve (Rückgabe linear, nicht EV)."""
    data = np.asarray(data_array, dtype=np.float64)
    n = data.size
    if n < 3:
        return data.copy()
    ev = np.log2(np.maximum(data, 1e-6))
    x = np.arange(n, dtype=np.float64)
    slope, intercept = np.polyfit(x, ev, 1)
    trend = slope * x + intercept
    resid = ev - trend
    s = float(max(1, min(100, int(smooth_amount))))
    w_lin = min(1.0, max(0.0, (s - 85.0) / 15.0))
    if w_lin >= 1.0:
        smoothed_ev = trend
    else:
        sigma1 = min(1.0 + 0.60 * s, n / 3.0)
        sigma2 = min(max(1.0, sigma1 / 3.0), n / 6.0)
        base = gaussian_filter1d(resid, sigma=sigma1, mode='reflect')
        dev = resid - base
        mad = float(np.median(np.abs(dev - np.median(dev))))
        limit = max(0.05, 2.5 * 1.4826 * mad)
        clamped = base + np.clip(dev, -limit, limit)
        smoothed_ev = trend + gaussian_filter1d(clamped, sigma=sigma2, mode='reflect')
    final_ev = (1.0 - w_lin) * smoothed_ev + w_lin * trend
    if is_sunset_sunrise_mode == 1:
        final_ev = _pava_monotone(final_ev, increasing=True)
    elif is_sunset_sunrise_mode == 2:
        final_ev = _pava_monotone(final_ev, increasing=False)
    return 2.0 ** final_ev

def build_hotpixel_map(files, status_sig, check_abort, samples=15, threshold=24):
    """Findet defekte Sensorpixel anhand der gesamten Sequenz."""
    if len(files) < 3:
        return None
    step = max(1, len(files) // samples)
    picks = files[::step][:samples]
    counter = None
    used = 0
    for i, f in enumerate(picks):
        check_abort()
        img = bild_datei_lesen(f, cv2.IMREAD_COLOR)
        if img is None:
            continue
        med = cv2.medianBlur(img, 3)
        dev = cv2.absdiff(img, med)
        hit = (dev > threshold).astype(np.uint16)
        counter = hit if counter is None else counter + hit
        used += 1
        status_sig.emit(f"Suche defekte Pixel: {i+1}/{len(picks)}")
    if counter is None or used < 3:
        return None
    mask = counter >= max(3, int(used * 0.85))
    idx = np.nonzero(mask)
    return idx if idx[0].size else None

# ==========================================================================
#  KAMERAFAHRT
#
#  Der Ausschnitt wurde bisher auf ganze Bildpunkte gerundet, Breite und
#  Hoehe jeweils fuer sich. Bei einer langsamen Fahrt sprang er dadurch
#  sichtbar, und das Seitenverhaeltnis "atmete" um einen Punkt. Jetzt wird
#  er mit Bruchteilen von Bildpunkten gesetzt (siehe ausschnitt_subpixel).
# ==========================================================================
KAMERA_RAMPE = 0.10    # Anteil der Laufzeit fuer Anfahren und Abbremsen
KAMERA_WEICH = 0.4     # Weichzeichnung vor dem Abtasten, in Zielpunkten


def kamera_verlauf(t, rampe=KAMERA_RAMPE):
    """
    Fortschritt der Kamerafahrt fuer t in [0, 1].

    In der Mitte gleichmaessig, am Anfang und Ende sanft an- und
    abgebremst (Geschwindigkeit steigt bzw. faellt linear). Vorher fuhr die
    Kamera mit voller Geschwindigkeit los und hielt schlagartig an.
    """
    t = min(1.0, max(0.0, float(t)))
    r = min(0.45, max(0.0, float(rampe)))
    if r <= 0.0:
        return t
    if t < r:
        return t * t / (2.0 * r * (1.0 - r))
    if t > 1.0 - r:
        return 1.0 - (1.0 - t) ** 2 / (2.0 * r * (1.0 - r))
    return (t - r / 2.0) / (1.0 - r)


def _gewichteter_median(werte, gewichte):
    """Median, bei dem jeder Wert so schwer wiegt wie sein Gewicht."""
    paare = sorted(zip(werte, gewichte))
    gesamt = sum(gewichte)
    if gesamt <= 0:
        return 0.0
    haelfte, summe = gesamt / 2.0, 0.0
    for wert, g in paare:
        summe += g
        if summe >= haelfte:
            return wert
    return paare[-1][0]


# Ab diesem Anteil einiger Geraden gilt die Messung als verlaesslich.
HORIZONT_GUT = 0.55
# So viele Abschnitte bilden die gestrichelten Waagerechten im
# Zuschnitt-Fenster - acht Abschnitte heisst sieben Linien.
HORIZONT_LINIEN = 8
# So weit duerfen zwei Geraden auseinanderliegen und noch als einig gelten.
HORIZONT_EINIG_GRAD = 0.6


def horizont_schaetzen(img, max_grad=HORIZONT_MAX_GRAD):
    """
    Wie schief steht das Bild? Gibt (Grad, Guete, Anzahl) zurueck.

    Grad ist der Winkel, um den gedreht werden muss, damit Waagerechtes
    wieder waagerecht steht. Guete liegt zwischen 0 und 1 und sagt, wie
    einig sich die gefundenen Geraden waren. Findet sich nichts
    Brauchbares, kommt (None, 0.0, 0).

    Gemessen wird an Kanten: fast waagerechte Geraden (Horizont,
    Dachkanten, Wasserlinie) und fast senkrechte (Laternenmasten,
    Hauskanten, Tuerrahmen). Die senkrechten sind oft die besseren - ein
    Horizont ist selten eine saubere Gerade, ein Mast schon.

    Dabei wiegt die Bildmitte schwerer als der Rand. Jedes Objektiv
    verzeichnet nach aussen hin, Tonne oder Kissen; eine Laterne am
    Bildrand steht dort krumm im Bild, obwohl sie in Wirklichkeit gerade
    ist. Ganz verwerfen sollte man den Rand aber auch nicht - oft steht
    gerade dort das, was man an Geraden hat. Deshalb faellt das Gewicht
    zur Ecke hin auf ein Drittel, nicht auf null.
    """
    if img is None or getattr(img, 'size', 0) == 0:
        return (None, 0.0, 0)
    hoehe, breite = img.shape[:2]
    if breite < 80 or hoehe < 80:
        return (None, 0.0, 0)

    # Verkleinern: schneller, und feines Rauschen stoert die Kantensuche.
    ziel = 1200
    if breite > ziel:
        massstab = ziel / float(breite)
        klein = cv2.resize(img, (ziel, max(1, int(round(hoehe * massstab)))),
                           interpolation=cv2.INTER_AREA)
    else:
        klein = img
    kh, kb = klein.shape[:2]
    grau = klein if klein.ndim == 2 else cv2.cvtColor(klein, cv2.COLOR_BGR2GRAY)
    grau = cv2.GaussianBlur(grau, (0, 0), 1.2)
    # Schwellen aus dem Bild selbst - ein Nachtbild braucht andere als ein Tagbild.
    mitte = float(np.median(grau))
    unten = int(max(10, 0.66 * mitte))
    oben = int(min(255, max(unten + 10, 1.33 * mitte)))
    kanten = cv2.Canny(grau, unten, oben, L2gradient=True)
    linien = cv2.HoughLinesP(kanten, 1, math.pi / 1440.0,
                             threshold=max(30, kb // 20),
                             minLineLength=max(20, kb // 16),
                             maxLineGap=max(3, kb // 120))
    if linien is None or len(linien) == 0:
        return (None, 0.0, 0)

    mx, my = kb / 2.0, kh / 2.0
    ecke = math.hypot(mx, my)
    winkel, gewichte = [], []
    # Je nach OpenCV-Fassung kommt (N, 1, 4) oder (N, 4) zurueck.
    for (x1, y1, x2, y2) in np.asarray(linien).reshape(-1, 4):
        dx, dy = float(x2 - x1), float(y2 - y1)
        laenge = math.hypot(dx, dy)
        if laenge < 8:
            continue
        a = math.degrees(math.atan2(dy, dx))
        if a > 90:
            a -= 180
        elif a <= -90:
            a += 180
        # Fast waagerecht: der Winkel selbst. Fast senkrecht: der Abstand
        # zur Senkrechten - eine Laterne, die nach rechts kippt, bedeutet
        # dasselbe wie ein Horizont, der nach rechts abfaellt.
        if abs(a) <= 25.0:
            kipp = a
        elif abs(a) >= 65.0:
            kipp = a - 90.0 if a > 0 else a + 90.0
        else:
            continue
        if abs(kipp) > max_grad:
            continue
        # Mitte schwerer als Rand - gegen die Verzeichnung des Objektivs.
        r = math.hypot((x1 + x2) / 2.0 - mx, (y1 + y2) / 2.0 - my)
        nah = 1.0 / (1.0 + 2.0 * (r / ecke) ** 2) if ecke > 0 else 1.0
        winkel.append(kipp)
        gewichte.append(laenge * nah)

    if not winkel:
        return (None, 0.0, 0)
    grad = _gewichteter_median(winkel, gewichte)
    gesamt = sum(gewichte)
    einig = sum(g for w, g in zip(winkel, gewichte)
                if abs(w - grad) <= HORIZONT_EINIG_GRAD)
    guete = einig / gesamt if gesamt > 0 else 0.0
    # Wenig Material heisst wenig Verlass, auch wenn es sich einig ist.
    if gesamt < kb * 0.5:
        guete *= 0.5
    return (round(grad, 2), round(guete, 3), len(winkel))


def ausschnitt_subpixel(img, x0, y0, bw, bh, width, height, grad=0.0):
    """
    Schneidet das Rechteck (x0, y0, bw, bh) - in Bildpunkten, mit
    Nachkommastellen - aus und bringt es auf width x height.

    Erst wird so weichgezeichnet, wie es die Verkleinerung verlangt (sonst
    Treppen und Moire), dann wird mit Bruchteilen von Bildpunkten genau
    abgetastet. Anders als bei einer Verschiebung hinterher bleibt die
    Schaerfe dabei gleich, egal wo zwischen zwei Bildpunkten der
    Ausschnitt gerade liegt - sonst wuerde feine Struktur bei einer
    langsamen Fahrt im Takt der Bildpunkte flimmern.

    'grad' begradigt den Horizont: Stand die Kamera schief, wird schraeg
    abgetastet, und das fertige Bild steht gerade. Die Drehung steckt in
    derselben Matrix wie Ausschnitt und Massstab, es wird also weiterhin
    nur EINMAL abgetastet. Erst drehen und dann ausschneiden wuerde
    zweimal interpolieren und sichtbar Feinzeichnung kosten.
    """
    ih, iw = img.shape[:2]
    bw = max(1.0, min(float(bw), iw))
    bh = max(1.0, min(float(bh), ih))
    x0 = max(0.0, min(float(x0), iw - bw))
    y0 = max(0.0, min(float(y0), ih - bh))
    sx, sy = width / bw, height / bh            # Zielpunkte je Quellpunkt
    bogen = math.radians(float(grad or 0.0))
    kos, sin = math.cos(bogen), math.sin(bogen)
    # Gedreht wird ueber den Ausschnitt hinausgegriffen - so weit, wie die
    # Ecken ausscheren.
    rand = 6 + int(math.ceil((bw + bh) * abs(sin) / 2.0))
    ix0 = max(0, int(math.floor(x0)) - rand)
    iy0 = max(0, int(math.floor(y0)) - rand)
    ix1 = min(iw, int(math.ceil(x0 + bw)) + rand)
    iy1 = min(ih, int(math.ceil(y0 + bh)) + rand)
    grob = img[iy0:iy1, ix0:ix1]
    if sx < 1.0 or sy < 1.0:
        grob = cv2.GaussianBlur(grob, (0, 0),
                                sigmaX=KAMERA_WEICH / min(1.0, sx),
                                sigmaY=KAMERA_WEICH / min(1.0, sy))
    # Zielpunkt (u, v) -> Quellpunkt im Ausschnitt (Pixelmitten).
    # Ohne Drehung bleibt es die alte Rechnung; mit Drehung wird um die
    # Mitte des Ausschnitts gedreht, damit sie an ihrem Platz bleibt.
    if sin == 0.0:
        m = np.array([[1.0 / sx, 0.0, x0 - ix0 + 0.5 / sx - 0.5],
                      [0.0, 1.0 / sy, y0 - iy0 + 0.5 / sy - 0.5]],
                     dtype=np.float64)
    else:
        zu = (width - 1) / 2.0
        zv = (height - 1) / 2.0
        qx = x0 - ix0 + bw / 2.0 - 0.5
        qy = y0 - iy0 + bh / 2.0 - 0.5
        m = np.array([[kos / sx, -sin / sy,
                       qx - kos * zu / sx + sin * zv / sy],
                      [sin / sx, kos / sy,
                       qy - sin * zu / sx - kos * zv / sy]], dtype=np.float64)
    return cv2.warpAffine(grob, m, (int(width), int(height)),
                          flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


_EXIF_MERKER = {}


def exif_gemerkt(pfad):
    """get_exif_data mit Zwischenspeicher - beim Rendern wird jedes Bild
    sonst ein weiteres Mal aus der RAW-Datei gelesen."""
    try:
        st = os.stat(pfad)
        key = (pfad, st.st_mtime_ns, st.st_size)
    except OSError:
        return get_exif_data(pfad)
    merker = _EXIF_MERKER
    wert = merker.get(key)
    if wert is None:
        wert = get_exif_data(pfad)
        if len(merker) > 20000:
            merker.clear()
        merker[key] = wert
    return dict(wert)


def telemetrie_zeichnen(bild, text, hoehe, hoechst):
    """
    Schreibt die Telemetrie-Zeile unten links ins Bild (auf schwarzem
    Kasten), in 8 und in 16 Bit.

    OpenCV zeichnet Text nur noch in 8-Bit-Bilder (ab OpenCV 5:
    "img.depth() == CV_8U"). Mit 16-Bit-Zwischenbildern brach das Rendern
    deshalb am ersten Bild ab. Fuer 16 Bit wird der Text als 8-Bit-Maske
    gezeichnet und mit ihrer Kantenglaettung in das Bild uebertragen -
    das Ergebnis entspricht dem 8-Bit-Bild mal 257.
    """
    schrift, groesse = cv2.FONT_HERSHEY_SIMPLEX, 0.5
    (tw, _th), _ = cv2.getTextSize(text, schrift, groesse, 1)
    cv2.rectangle(bild, (10, hoehe - 35), (20 + tw, hoehe - 10), (0, 0, 0), -1)
    if bild.dtype == np.uint8:
        cv2.putText(bild, text, (15, hoehe - 18), schrift, groesse,
                    (hoechst, hoechst, hoechst), 1, cv2.LINE_AA)
        return bild
    maske = np.zeros(bild.shape[:2], np.uint8)
    cv2.putText(maske, text, (15, hoehe - 18), schrift, groesse, 255, 1, cv2.LINE_AA)
    y0, y1 = max(0, hoehe - 35), max(0, hoehe - 10) + 1
    x0, x1 = 10, 20 + tw + 1
    teil = maske[y0:y1, x0:x1].astype(np.float32) * (float(hoechst) / 255.0)
    ziel = bild[y0:y1, x0:x1]
    ziel[...] = (teil[..., None] + 0.5).astype(bild.dtype)
    return bild


def apply_hotpixel_fix(img, idx):
    """Ersetzt die als defekt erkannten Punkte durch den lokalen Median."""
    if idx is None:
        return img
    med = cv2.medianBlur(img, 3)
    img[idx] = med[idx]
    return img

# Hyperlapse: So wenige verfolgbare Punkte duerfen im Ankerkasten
# uebrig bleiben, bevor neu gesucht wird.
HYPERLAPSE_MIN_PUNKTE = 8
# Mehr als das Doppelte wegzuschneiden ergibt kein Bild mehr.
HYPERLAPSE_MAX_ZOOM = 2.0
# Staerkste Zoom-Unschaerfe bei 100 % am Schieberegler.
# Zoomweg bei 100 Prozent: Wie weit die aeusserste Fassung herangezogen
# wird. 0,30 heisst, dass ein Punkt am Bildrand ueber knapp ein Drittel
# seines Abstands zum Ankerpunkt verschmiert.
HYPERLAPSE_UNSCHAERFE_MAX = 0.30

# Zusaetzliche Weichzeichnung ganz aussen, als Anteil der Bilddiagonale.
# Das Verwischen allein bleibt gerichtet - es zieht Striche. Was nach
# "ausserhalb der Schaerfe" aussieht, braucht auch eine Unschaerfe ohne
# Richtung; die kommt hier dazu, aber nur am aeusseren Ende.
HYPERLAPSE_DEFOKUS_MAX = 0.022


# Jedes wievielte Bild gegen eine feste Vorlage abgeglichen wird, um das
# Aufsummieren der Messfehler zu beenden.
HYPERLAPSE_ABGLEICH = 15
# Wie weit die einzelnen Punkte beim Abgleich auseinanderliegen duerfen
# (Bildpunkte im verkleinerten Bild). Streuen sie staerker, hat die
# Suche vermutlich etwas anderes gefunden.
HYPERLAPSE_ABGLEICH_STREUUNG = 2.5
# Wie gross eine Korrektur hoechstens sein darf, als Anteil der langen
# Bildkante. Alles darueber ist kein Messfehler mehr, sondern ein
# Irrtum - und dann bleibt die bisherige Rechnung stehen.
HYPERLAPSE_ABGLEICH_MAX = 0.10
# Ueber wie viele Marken der Median laeuft, bevor die Korrektur
# angewandt wird. Eine einzelne Marke, die daneben liegt, wird so von
# ihren Nachbarn ueberstimmt.
HYPERLAPSE_KORR_MEDIAN = 5
# Wie stark die Korrektur danach geglaettet wird (Gauss, in Marken).
# Drift aendert sich ueber hunderte Bilder; was sich von einer Marke zur
# naechsten aendert, ist keine Drift, sondern eine Messung.
HYPERLAPSE_KORR_GLAETTUNG = 2.0
# Wie schnell die Korrektur hoechstens wandern darf, je Bild, gemessen
# im verfolgten Bild (lange Kante 800 Bildpunkte, siehe massstab). In
# einer echten Serie von 1440 Bildern betrug die wirkliche Drift dort
# 0,008 Bildpunkte je Bild - zweieinhalbmal so viel laesst jeder
# echten Korrektur Luft und bremst trotzdem alles aus, was als Ruck zu
# sehen waere: im fertigen 1280er Video sind das hoechstens anderthalb
# Bildpunkte in der Sekunde.
HYPERLAPSE_KORR_TEMPO = 0.02


def bilder_vorauslesen(files, lesen, vorrat=None):
    """Gibt die Bilder der Reihe nach, liest aber im Voraus und nebenher.

    Das Dekodieren eines 24-Megapixel-JPEG kostet rund 70 Millisekunden
    und laesst sich kaum beschleunigen: Die Huffman-Entschluesselung
    muss den ganzen Datenstrom durchgehen, auch wenn man das Bild
    anschliessend verkleinert haben will. Gemessen bringt das
    geachtelte Dekodieren nur 71 gegen 57 Millisekunden.

    Dafuer laesst es sich nebenher erledigen. Die Verfolgung selbst ist
    streng der Reihe nach - jedes Bild haengt an seinem Vorgaenger -,
    das Lesen aber nicht. Waehrend ein Bild verfolgt wird, dekodieren
    die anderen Faeden schon die naechsten. cv2.imdecode gibt dabei die
    GIL frei, die Kerne werden also wirklich benutzt.

    Der Vorrat ist begrenzt, sonst lauft das Lesen davon und haelt bei
    einer langen Serie hunderte Bilder im Speicher.
    """
    kerne = max(1, (multiprocessing.cpu_count() or 2) - 1)
    faeden = max(1, min(kerne, 8))
    tiefe = vorrat or (faeden * 2)
    with concurrent.futures.ThreadPoolExecutor(max_workers=faeden) as pool:
        auftraege = collections.deque()
        naechstes = 0
        try:
            while naechstes < len(files) and len(auftraege) < tiefe:
                auftraege.append(pool.submit(lesen, files[naechstes]))
                naechstes += 1
            while auftraege:
                bild = auftraege.popleft().result()
                if naechstes < len(files):
                    auftraege.append(pool.submit(lesen, files[naechstes]))
                    naechstes += 1
                yield bild
        finally:
            for a in auftraege:
                a.cancel()


def grau_lesen(f):
    """Ein Bild als Graustufen - der uebliche Weg ueber die Datei."""
    return bild_datei_lesen(f, cv2.IMREAD_GRAYSCALE)


def abgleich_messen(vorlage_bild, vorlage_punkte, bild, schaetzung):
    """Wo das Objekt liegt, gemessen gegen eine feste Vorlage.

    Anders als die Verfolgung von Bild zu Bild hat dieses Ergebnis keine
    Summe hinter sich: Es wird einmal von der Vorlage zum aktuellen Bild
    gerechnet, mit der laufenden Schaetzung als Startwert - sonst faende
    die Suche ueber hunderte Bilder hinweg nichts mehr.

    Rueckgabe: (x, y) im verkleinerten Bild, oder None, wenn zu wenige
    Punkte uebrig bleiben oder sie zu weit auseinanderliegen. Letzteres
    ist der eigentliche Waechter: Findet die Suche etwas anderes als das
    Objekt, zeigen die Punkte in verschiedene Richtungen.
    """
    if (vorlage_bild is None or vorlage_punkte is None
            or len(vorlage_punkte) < HYPERLAPSE_MIN_PUNKTE):
        return None
    start = vorlage_punkte + np.float32(schaetzung).reshape(1, 1, 2)
    neu, zustand, _f = cv2.calcOpticalFlowPyrLK(
        vorlage_bild, bild, vorlage_punkte, start.copy(),
        flags=cv2.OPTFLOW_USE_INITIAL_FLOW)
    if zustand is None:
        return None
    gut = np.where(zustand == 1)[0]
    if len(gut) < HYPERLAPSE_MIN_PUNKTE:
        return None
    d = neu[gut].reshape(-1, 2) - vorlage_punkte[gut].reshape(-1, 2)
    mitte = np.median(d, axis=0)
    streuung = float(np.median(np.abs(d - mitte)))
    if streuung > HYPERLAPSE_ABGLEICH_STREUUNG:
        return None
    return float(mitte[0]), float(mitte[1])


def korrektur_glaetten(werte, median=None, sigma=None):
    """Glaettet die an den Marken gemessenen Berichtigungen.

    Die Spur ging frueher genau durch jede Messung. Das klingt richtig,
    ist es aber nicht: Die Messungen haben selbst einen Fehler, und
    zwischen zwei Marken liegen nur fuenfzehn Bilder. Widersprachen
    sich zwei Nachbarn um ein paar Bildpunkte, wurde die ganze
    Differenz in dieses eine kurze Stueck gekippt. In einem echten
    Video war das ein Rutschen von 4,6 Bildpunkten in einer halben
    Sekunde - also genau der Ruck, den die Korrektur vermeiden soll,
    nur an einer anderen Stelle.

    Drift ist langsam und glatt, sonst waere sie keine. Was sich von
    einer Marke zur naechsten aendert, ist deshalb eine Messung und
    keine Drift. Erst ueberstimmt der Median die einzelne Marke, die
    danebenliegt, dann nimmt die Glaettung die Ecken heraus.

    Rueckgabe: (geglaettete Werte, groesste Aenderung durch den Median).
    """
    median = HYPERLAPSE_KORR_MEDIAN if median is None else median
    sigma = HYPERLAPSE_KORR_GLAETTUNG if sigma is None else sigma
    n = len(werte)
    if n == 0:
        return [], 0.0
    a = np.asarray(werte, dtype=np.float64).reshape(n, -1)
    if n < 3:
        return [tuple(r) for r in a], 0.0
    w = min(int(median), n)
    if w % 2 == 0:
        w -= 1
    m = a
    if w >= 3:
        m = np.column_stack([median_filter(a[:, k], size=w, mode='nearest')
                             for k in range(a.shape[1])])
    ausreisser = float(np.abs(m - a).max())
    if sigma and sigma > 0:
        m = np.column_stack([gaussian_filter1d(m[:, k], sigma=float(sigma),
                                               mode='nearest')
                             for k in range(m.shape[1])])
    return [tuple(r) for r in m], ausreisser


def korrektur_bremsen(folge, tempo=None):
    """Laesst die Korrektur nur mit begrenztem Tempo wandern.

    Eine Berichtigung, die steht, sieht niemand - es gibt ja nichts,
    woran man sie messen koennte. Eine, die wandert, sieht man. Also
    darf sie wandern, aber langsamer als die Wahrnehmung: Gemessen an
    einer echten Serie betraegt die wirkliche Drift 0,013 Bildpunkte je
    Bild, und so schnell darf die Korrektur ihr auch folgen. Alles
    darueber beschreibt keine Drift mehr, sondern eine Fehlmessung, und
    die wird ueber so viele Bilder verteilt, wie es dafuer braucht.

    Begrenzt wird die Laenge des Schrittes, nicht jede Achse fuer sich -
    sonst bekaeme eine schraege Berichtigung unterwegs eine andere
    Richtung als am Ziel.

    Rueckgabe: (gebremste Folge, groesster gebremster Schritt,
    Anzahl gebremster Bilder).
    """
    tempo = HYPERLAPSE_KORR_TEMPO if tempo is None else tempo
    n = len(folge)
    if n == 0 or not tempo or tempo <= 0:
        return list(folge), 0.0, 0
    aus = [tuple(folge[0])]
    gebremst, oft = 0.0, 0
    for i in range(1, n):
        zx = folge[i][0] - aus[-1][0]
        zy = folge[i][1] - aus[-1][1]
        laenge = math.hypot(zx, zy)
        if laenge > tempo:
            gebremst = max(gebremst, laenge)
            oft += 1
            zx *= tempo / laenge
            zy *= tempo / laenge
        aus.append((aus[-1][0] + zx, aus[-1][1] + zy))
    return aus, gebremst, oft


def spur_abgleichen(versatz, marken, massstab):
    """Zieht die aufsummierte Spur auf die nachgemessenen Lagen zurueck.

    An jeder Marke ist bekannt, wo das Objekt wirklich liegt. Die
    Differenz zur aufsummierten Spur ist der bis dahin aufgelaufene
    Fehler. Diese Berichtigungen werden geglaettet (siehe
    korrektur_glaetten), zwischen den Marken geradlinig verteilt, vor
    der ersten bei null angefangen, nach der letzten gehalten - und
    zuletzt gebremst (siehe korrektur_bremsen), damit kein Stueck der
    Korrektur schneller wandert, als man es uebersehen kann.

    Die Spur geht dadurch nicht mehr punktgenau durch jede Messung, und
    das ist Absicht: Jede einzelne Messung hat ihren eigenen Fehler,
    und ihn als Wahrheit zu nehmen hat den Ruck erst erzeugt, den diese
    Korrektur verhindern soll.

    Ohne Marken bleibt alles, wie es war. Das ist der Rueckfall, wenn
    sich die Szene zu stark aendert und keine Vorlage mehr passt.

    Rueckgabe: (versatz, groesste Korrektur in Bildpunkten, Bericht).
    """
    marken = [(i, l) for i, l in marken if 0 < i < len(versatz)]
    if not marken or massstab <= 0:
        return versatz, 0.0, {}
    n = len(versatz)
    stuetz_i = [0] + [i for i, _l in marken]
    roh = []
    for i, lage in marken:
        roh.append((lage[0] + versatz[i][0] * massstab,
                    lage[1] + versatz[i][1] * massstab))
    # Der erste Stuetzpunkt ist keine Messung, sondern die Festlegung:
    # Im ersten Bild liegt der Anker da, wo ihn der Benutzer eingerahmt
    # hat. Geglaettet werden darum nur die Messungen.
    glatt, ausreisser = korrektur_glaetten(roh)
    stuetz_k = [(0.0, 0.0)] + list(glatt)
    stellen = np.arange(n, dtype=np.float64)
    stuetz = np.asarray(stuetz_i, dtype=np.float64)
    kx = np.interp(stellen, stuetz, [p[0] for p in stuetz_k])
    ky = np.interp(stellen, stuetz, [p[1] for p in stuetz_k])
    gebrems_folge, gebremst, oft = korrektur_bremsen(list(zip(kx, ky)))
    neu = [list(v) for v in versatz]
    groesste = 0.0
    for i, (bx, by) in enumerate(gebrems_folge):
        neu[i][0] = versatz[i][0] - bx / massstab
        neu[i][1] = versatz[i][1] - by / massstab
        groesste = max(groesste, abs(bx / massstab), abs(by / massstab))
    roh_spanne = max((abs(a - b) for (a, _), (b, _) in zip(roh[1:], roh[:-1])),
                     default=0.0)
    return neu, groesste, {
        'ausreisser': ausreisser / massstab,
        'gebremst': gebremst / massstab,
        'gebremst_bilder': oft,
        'gebremst_faktor': (gebremst / HYPERLAPSE_KORR_TEMPO
                            if HYPERLAPSE_KORR_TEMPO > 0 else 0.0),
        'sprung_roh': roh_spanne / massstab,
    }

def hyperlapse_spur(files, anker, status_sig=None, prog_sig=None,
                    check_abort=None, lesen=None):
    """
    Verfolgt das eingerahmte Objekt durch die ganze Serie.

    'anker' ist (x, y, b, h) in Anteilen des ersten Bildes. Zurueck kommt
    (versatz, verloren): je Bild [dx, dy, 0.0] in Bildpunkten - die
    Verschiebung, die das Objekt wieder dorthin bringt, wo es im ersten
    Bild stand - und die Nummern der Bilder, bei denen die Spur abriss.

    Anders als die Stabilisierung wird hier NICHT geglaettet. Die soll
    Wackeln herausnehmen und einen langsamen Schwenk stehen lassen; hier
    soll das Objekt stehen bleiben, komme was wolle. Geglaettet wuerde
    genau das wieder zunichte gemacht.

    Gedreht wird nichts: Ein einzelner Ankerpunkt sagt nichts ueber eine
    Drehung aus, dafuer braeuchte es zwei.

    Verfolgt wird von Bild zu Bild, und die Schritte werden aufaddiert.
    Jeder einzelne ist auf Bruchteile eines Bildpunktes genau, aber bei
    tausend Bildern summiert sich auch das: Gemessen an einer Serie von
    1440 Bildern wanderte der Anker am Ende um neunzehn Bildpunkte
    davon - gleichmaessig, ohne Sprung, und genau deshalb als Rutschen zu
    sehen. Dagegen wird alle HYPERLAPSE_ABGLEICH Bilder gegen eine feste
    Vorlage abgeglichen; was dabei herauskommt, hat keine Summe hinter
    sich. Die Einzelheiten stehen bei spur_abgleichen().

    Rueckgabe: (versatz, verloren, masse, abgleich). 'abgleich' sagt,
    wie oft der Abgleich gegriffen hat und wie viel er geradegezogen
    hat - fuers Protokoll.
    """
    versatz = [[0.0, 0.0, 0.0]]
    verloren = []
    masse = (0, 0)
    bericht = {'punkte': 0, 'versuche': 0, 'korrektur': 0.0, 'quelle': {},
               'marken': []}
    if not files:
        return versatz, verloren, masse, bericht
    start = time.time()
    vorher = None          # Graubild, verkleinert
    punkte = None
    massstab = 1.0
    kasten = None          # (x, y, b, h) im verkleinerten Bild, wandert mit
    summe_x = summe_y = 0.0
    # Fuer den Abgleich: das erste Bild mit seinen Punkten, und zusaetzlich
    # der letzte gelungene Abgleich als zweite Rueckfallebene.
    ziel_groesse = None    # feste Groesse des verkleinerten Bildes
    null_bild = null_punkte = None
    ref_bild = ref_punkte = None
    ref_pos = (0.0, 0.0)
    marken = []            # (Bildnummer, absolute Lage) ohne Aufsummierung

    def suchen(bild, k):
        """Verfolgbare Ecken im Kasten - oder None.

        Der Parameter heisst nicht 'grau', obwohl genau das hineingeht:
        Der Name wuerde die gleichnamige Variable der Schleife verdecken,
        und wer das liest, muss dann zweimal hinsehen.
        """
        maske = np.zeros(bild.shape[:2], np.uint8)
        x, y, b, h = (int(round(v)) for v in k)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(bild.shape[1], x + b), min(bild.shape[0], y + h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return None
        # Oval, wie es der Nutzer gezogen hat - nicht dessen Huellrechteck.
        # In den Ecken eines Rechtecks liegt meist schon der Hintergrund,
        # und dessen Ecken wuerden die Spur in die falsche Richtung ziehen.
        cv2.ellipse(maske, ((x0 + x1) // 2, (y0 + y1) // 2),
                    (max(1, (x1 - x0) // 2), max(1, (y1 - y0) // 2)),
                    0, 0, 360, 255, -1)
        return cv2.goodFeaturesToTrack(bild, maxCorners=120, qualityLevel=0.01,
                                       minDistance=4, mask=maske, blockSize=7)

    # Gelesen wird nebenher, waehrend verfolgt wird. Fuer schon fertige
    # Bilder (Schnellvorschau, Probelauf) ist 'lesen' nur ein Umwandeln
    # und kostet nichts - dann laeuft hier eben nichts Nennenswertes
    # parallel, und das macht auch nichts.
    for i, grau in enumerate(bilder_vorauslesen(files, lesen or grau_lesen)):
        if check_abort is not None:
            check_abort()
        if grau is None:
            if i:
                versatz.append(list(versatz[-1]))
                verloren.append(i)
            continue
        if vorher is None:
            masse = (grau.shape[1], grau.shape[0])
            massstab = 800.0 / max(grau.shape[0], grau.shape[1])
            massstab = min(1.0, massstab)
            # Ab jetzt wird jedes Bild auf genau diese Groesse gebracht,
            # egal wie gross es aus dem Dekoder kam. Damit kann die
            # Verkleinerung beim Dekodieren den Massstab nicht
            # verfaelschen - und ein verfaelschter Massstab wuerde die
            # ganze Spur um denselben Faktor danebenlegen.
            ziel_groesse = (max(2, int(round(grau.shape[1] * massstab))),
                            max(2, int(round(grau.shape[0] * massstab))))
            klein = cv2.resize(grau, ziel_groesse,
                               interpolation=cv2.INTER_AREA)
            ax, ay, ab, ah = anker
            kasten = (ax * klein.shape[1], ay * klein.shape[0],
                      ab * klein.shape[1], ah * klein.shape[0])
            punkte = suchen(klein, kasten)
            null_bild, null_punkte = klein, punkte
            ref_bild, ref_punkte = klein, punkte
            vorher = klein
            continue
        klein = (grau if grau.shape[1::-1] == ziel_groesse
                 else cv2.resize(grau, ziel_groesse,
                                 interpolation=cv2.INTER_AREA))
        if punkte is None or len(punkte) < HYPERLAPSE_MIN_PUNKTE:
            punkte = suchen(vorher, kasten)
        schritt_x = schritt_y = 0.0
        if punkte is not None and len(punkte) >= 3:
            neu_pkt, zustand, _fehler = cv2.calcOpticalFlowPyrLK(
                vorher, klein, punkte, None)
            gut = np.where(zustand == 1)[0] if zustand is not None else []
            if len(gut) >= 3:
                # Median statt Mittelwert: ein einzelner Ausreisser - etwa
                # ein Punkt, der auf den Hintergrund springt - soll die
                # Spur nicht mitziehen.
                d = neu_pkt[gut].reshape(-1, 2) - punkte[gut].reshape(-1, 2)
                schritt_x = float(np.median(d[:, 0]))
                schritt_y = float(np.median(d[:, 1]))
                punkte = neu_pkt[gut].reshape(-1, 1, 2)
            else:
                punkte = None
                verloren.append(i)
        else:
            punkte = None
            verloren.append(i)
        summe_x += schritt_x
        summe_y += schritt_y
        kasten = (kasten[0] + schritt_x, kasten[1] + schritt_y,
                  kasten[2], kasten[3])
        versatz.append([-summe_x / massstab, -summe_y / massstab, 0.0])
        # Alle paar Bilder gegen eine feste Vorlage nachmessen. Zuerst
        # gegen das allererste Bild - was dabei herauskommt, hat keine
        # Summe hinter sich. Findet sich dort nichts mehr, weil sich die
        # Szene zu sehr geaendert hat, dann wenigstens gegen den letzten
        # gelungenen Abgleich; das haelt die Summe kurz.
        if i % HYPERLAPSE_ABGLEICH == 0 and punkte is not None:
            bericht['versuche'] += 1
            lage, woher = None, None
            frisch = abgleich_messen(null_bild, null_punkte, klein,
                                     (summe_x, summe_y))
            if frisch is not None:
                lage, woher = frisch, 'erstes'
            elif ref_bild is not None:
                weiter = abgleich_messen(
                    ref_bild, ref_punkte, klein,
                    (summe_x - ref_pos[0], summe_y - ref_pos[1]))
                if weiter is not None:
                    lage = (ref_pos[0] + weiter[0], ref_pos[1] + weiter[1])
                    woher = 'letzter'
            grenze = HYPERLAPSE_ABGLEICH_MAX * max(klein.shape)
            if lage is not None and max(abs(lage[0] - summe_x),
                                        abs(lage[1] - summe_y)) <= grenze:
                marken.append((len(versatz) - 1, lage))
                bericht['punkte'] += 1
                bericht['quelle'][woher] = bericht['quelle'].get(woher, 0) + 1
                bericht['marken'].append(
                    (len(versatz) - 1, woher,
                     (lage[0] - summe_x) / massstab,
                     (lage[1] - summe_y) / massstab))
                neu_pkt2 = suchen(klein, kasten)
                if neu_pkt2 is not None and len(neu_pkt2) >= HYPERLAPSE_MIN_PUNKTE:
                    ref_bild, ref_punkte, ref_pos = klein, neu_pkt2, lage
        vorher = klein
        if status_sig is not None:
            status_sig.emit(fortschritt_text("Verfolge den Ankerpunkt",
                                             i + 1, len(files), start))
        if prog_sig is not None:
            prog_sig.emit(i + 1, len(files))
    versatz, bericht['korrektur'], weiteres = spur_abgleichen(
        versatz, marken, massstab)
    bericht.update(weiteres)
    return versatz, verloren, masse, bericht


def hyperlapse_zoom(versatz, breite, hoehe):
    """Wie weit herangezoomt werden muss, damit keine Raender frei werden.

    Die Stabilisierung nimmt dafuer feste 3 Prozent. Bei einem Hyperlapse
    wandert das Bild viel weiter, deshalb wird hier aus der tatsaechlichen
    Spur gerechnet: genau so viel wie noetig, und keinen Punkt mehr.
    """
    if not versatz or breite <= 0 or hoehe <= 0:
        return 1.0
    groesst_x = max(abs(float(v[0])) for v in versatz)
    groesst_y = max(abs(float(v[1])) for v in versatz)
    noetig = max(1.0, 1.0 + 2.0 * groesst_x / float(breite),
                 1.0 + 2.0 * groesst_y / float(hoehe))
    return min(noetig, HYPERLAPSE_MAX_ZOOM)


# Wie weit hinter dem Oval die Streifen ihre volle Staerke erreichen,
# gemessen in Ovalradien. Zwei Radien: Am Ovalrand faengt es bei null
# an, bei doppeltem Abstand ist es voll da. Das ist der Bereich, in dem
# es wie der gewohnte Zoom aussieht; dahinter wird es von selbst
# staerker, weil der Weg mit dem Abstand waechst.
HYPERLAPSE_SAUM = 2.0


def anker_masken(breite, hoehe, mx, my, hx, hy, saum=HYPERLAPSE_SAUM):
    """Zwei Gewichte je Bildpunkt: fuer die Streifen und fuers Weichsein.

    Gerechnet wird als Ellipse: 'r' ist der Abstand zur Mitte, gemessen
    in Vielfachen des Ovalrandes in derselben Richtung. Im Oval ist r
    hoechstens 1.

    Ein Rechteck waere hier falsch. Seine Ecken liegen anderthalbmal so
    weit draussen wie seine Seitenmitten, die Unschaerfe setzte dort
    also viel spaeter ein - man saehe vier Zipfel Schaerfe in die
    verwischte Umgebung ragen. Ein Oval hat diese Ecken nicht, und
    Dinge, die man einrahmt, sind ohnehin eher rund als eckig.

    Warum zwei Masken und nicht eine: Die Streifen sind der eigentliche
    Effekt, sie sollen gleich hinter dem Oval zu sehen sein und dort
    aussehen wie ein Zoom auf den Ankerpunkt. Ihre Staerke waechst
    danach von selbst weiter, weil der Weg, ueber den ein Punkt
    verschmiert, mit dem Abstand zunimmt. Was sie nicht koennen, ist
    die letzte Zeichnung herausnehmen - Striche bleiben Striche. Dafuer
    gibt es die zweite Maske, und die laeuft ueber den ganzen Weg bis
    zur entferntesten Bildecke und steigt mit der dritten Potenz: bei
    halbem Weg sind das acht Prozent, sie faellt also erst ganz aussen
    ins Gewicht.

    Beide laufen weich bei null an (3s^2 - 2s^3). Eine harte Kante
    genau am Ovalrand saehe aus wie ein aufgeklebter Aufkleber.
    """
    ax = (np.arange(breite, dtype=np.float32) - float(mx)) / max(float(hx), 1.0)
    ay = (np.arange(hoehe, dtype=np.float32) - float(my)) / max(float(hy), 1.0)
    r = np.sqrt(ax[None, :] ** 2 + ay[:, None] ** 2)

    s = np.clip((r - 1.0) / max(saum, 1e-6), 0.0, 1.0)
    streifen = s * s * (3.0 - 2.0 * s)

    # Bis zur entferntesten Bildecke - dort und nur dort voll.
    ecken = max(abs(ax[0]), abs(ax[-1])) ** 2 + max(abs(ay[0]), abs(ay[-1])) ** 2
    spanne = max(float(np.sqrt(ecken)) - 1.0, saum)
    w = np.clip((r - 1.0) / spanne, 0.0, 1.0)
    weich = w * w * (3.0 - 2.0 * w)
    return streifen, weich * weich * weich


# Wie weit zurueck die Glaettung schaut, wenn der Ankerpunkt nicht
# streng festgehalten wird. Derselbe Wert wie bei der optischen
# Stabilisierung, damit beide dieselbe Vorstellung davon haben, was eine
# Bewegung ist und was Zittern.
HYPERLAPSE_GLAETTUNG = 30.0

def hyperlapse_festigkeit(versatz, staerke, sigma=HYPERLAPSE_GLAETTUNG):
    """Wie streng der Ankerpunkt festgehalten wird.

    'versatz' ist die volle Gegenbewegung aus hyperlapse_spur: Damit
    steht das Objekt wie angenagelt. Das ist nicht immer gewollt. Ein
    Mensch, ein Boot, ein Baum im Wind bewegt sich ja wirklich, und ihn
    auf den Bildpunkt genau festzuhalten laesst stattdessen die ganze
    Welt zappeln.

    'staerke' geht von 0 bis 1 und regelt, wie viel von der eigenen
    Bewegung des Objekts stehen bleibt:

      1,0  Die volle Gegenbewegung. Das Objekt steht still.
      0,5  Die Haelfte seiner geglaetteten Bewegung bleibt.
      0,0  Nur noch die Abweichung von der geglaetteten Bahn wird
           ausgeglichen - das Objekt wandert also, aber ruhig.

    Bei 0 ist das genau die optische Stabilisierung, nur eben auf das
    eingerahmte Objekt bezogen statt auf das ganze Bild. Die Rechnung
    ist dieselbe: Dort wird geglaettete Bahn minus wirkliche Bahn
    angewandt, und hier bleibt bei staerke=0 ebendas uebrig.

    Rueckgabe: (versatz_neu, wandern). 'wandern' sagt je Bild, wo der
    Ankerpunkt dann wirklich sitzt - gemessen von seinem Platz im
    ersten Bild. Das braucht die Unschaerfe, damit sie dem Objekt folgt
    und nicht an seinem Startplatz haengen bleibt.
    """
    v = np.asarray(versatz, dtype=np.float64)
    k = max(0.0, min(1.0, float(staerke)))
    if k >= 1.0 or v.shape[0] < 3:
        return [list(z) for z in v], [[0.0, 0.0] for _ in v]
    glatt = np.zeros_like(v)
    for spalte in (0, 1):
        glatt[:, spalte] = gaussian_filter1d(v[:, spalte], sigma=sigma,
                                             mode='nearest')
    neu = v - (1.0 - k) * glatt
    wandern = -(1.0 - k) * glatt[:, :2]
    return [list(z) for z in neu], [list(z) for z in wandern]


def versatz_anwenden(img, dx, dy, da, zoom):
    """Schiebt ein Bild um (dx, dy), dreht um da und zoomt gegen die Raender.

    Die Verschiebung muss mitgezoomt werden. warpAffine rechnet
    Ziel = Zoom * Quelle + Versatz; ohne das "* Zoom" bleibt von jeder
    Verschiebung ein Rest von (Zoom - 1) stehen. Bei der Stabilisierung
    mit drei Prozent ist das ein Bruchteil eines Bildpunktes, beim
    Hyperlapse wandert der Ankerpunkt dadurch sichtbar davon.
    """
    h, b = img.shape[:2]
    m = np.zeros((2, 3), np.float32)
    m[0, 0] = np.cos(da) * zoom
    m[0, 1] = -np.sin(da) * zoom
    m[1, 0] = np.sin(da) * zoom
    m[1, 1] = np.cos(da) * zoom
    m[0, 2] = dx * zoom + (1.0 - zoom) * b / 2.0
    m[1, 2] = dy * zoom + (1.0 - zoom) * h / 2.0
    return cv2.warpAffine(img, m, (b, h), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)


def anker_lage(breite, hoehe, anker, zoom, wandern=(0.0, 0.0)):
    """Mitte und halbe Achsen des Ovals im verzerrten Bild.

    Der Ankerpunkt steht fest an seiner Stelle aus dem ersten Bild -
    das ist ja der Sinn der Sache. Der Zoom gegen die freien Raender
    zieht ihn noch von der Bildmitte weg und macht ihn ebenso groesser.
    'wandern' ist dazu, wo das Objekt wirklich sitzt, wenn es nicht
    streng festgehalten wird.
    """
    ax, ay, ab, ah = anker
    px = (ax + ab / 2.0) * breite + wandern[0]
    py = (ay + ah / 2.0) * hoehe + wandern[1]
    return (breite / 2.0 + (px - breite / 2.0) * zoom,
            hoehe / 2.0 + (py - hoehe / 2.0) * zoom,
            ab * breite / 2.0 * zoom, ah * hoehe / 2.0 * zoom)


def zoom_stufen(staerke, breite, hoehe):
    """Wie viele Fassungen gemittelt werden muessen.

    Eine feste Zahl war zu wenig. Der Weg, ueber den ein Punkt
    verschmiert, waechst mit seinem Abstand zum Ankerpunkt: Am Bildrand
    sind das bei voller Staerke ueber hundert Bildpunkte. Acht Fassungen
    darueber verteilt stehen dann fuenfzehn Bildpunkte auseinander - man
    sieht keine Unschaerfe mehr, sondern acht Geisterbilder nebeneinander.
    Darum eine Fassung je drei Bildpunkte Weg, gedeckelt bei 28, damit es
    bei grossen Bildern nicht ausufert.
    """
    weg = staerke * 0.5 * float(np.hypot(breite, hoehe))
    return int(max(8, min(28, weg / 3.0 + 4)))


def zoom_unschaerfe(img, mx, my, staerke, stufen=None, kasten=None):
    """
    Radiale Unschaerfe um (mx, my): Das Motiv bleibt scharf, der Rest
    zieht nach aussen.

    Gemittelt werden mehrere Fassungen desselben Bildes, jede ein wenig
    weiter um den Ankerpunkt herangezoomt. Weil die Verschiebung mit dem
    Abstand zum Mittelpunkt waechst, bleibt dort alles stehen und wird
    nach aussen hin zunehmend verwischt.

    Das allein reicht aber nicht: Es bliebe nur der eine Punkt in der
    Mitte scharf, und das eingerahmte Objekt waere schon verwischt.
    Deshalb wird das Ergebnis ueber 'kasten' - die halbe Breite und
    Hoehe des Rahmens in Bildpunkten - gegen das scharfe Bild
    zurueckgeblendet: im Rahmen bleibt es unberuehrt, erst dahinter
    setzt die Unschaerfe ein. Ohne 'kasten' wirkt sie wie zuvor vom
    Mittelpunkt an.

    Gemittelt wird fortlaufend in uint8 statt in einem float-Puffer: bei
    4K spart das ein paar Dutzend Megabyte je Bild, und der
    Rundungsfehler liegt unter einer Stufe. Auch das Zurueckblenden
    bleibt in uint8 - cv2.multiply mit scale rechnet das in einem Zug.
    """
    if img is None or staerke <= 0:
        return img
    h, b = img.shape[:2]
    if stufen is None:
        stufen = zoom_stufen(staerke, b, h)
    if stufen < 2:
        return img
    # Die gestreifte Lage traegt keine feinen Einzelheiten mehr - sie wird
    # gleich mit dem scharfen Bild verrechnet, und das umso staerker, je
    # weiter draussen. Darum reicht die halbe Kantenlaenge: ein Viertel
    # der Bildpunkte je Fassung, und zu sehen ist davon nichts. Das
    # scharfe Bild bleibt unangetastet, die Mitte also knackig.
    halb = max(b, h) > 1100
    sk = 0.5 if halb else 1.0
    quelle = (cv2.resize(img, (b // 2, h // 2), interpolation=cv2.INTER_AREA)
              if halb else img)
    qh, qb = quelle.shape[:2]
    erg = quelle
    for i in range(1, stufen):
        f = 1.0 + staerke * i / float(stufen - 1)
        m = cv2.getRotationMatrix2D((float(mx) * sk, float(my) * sk), 0.0, f)
        gezoomt = cv2.warpAffine(quelle, m, (qb, qh), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
        erg = cv2.addWeighted(erg, i / float(i + 1), gezoomt,
                              1.0 / float(i + 1), 0.0)
    if halb:
        erg = cv2.resize(erg, (b, h), interpolation=cv2.INTER_LINEAR)
    if kasten is None:
        return erg
    hx, hy = kasten
    if hx <= 0 or hy <= 0:
        return erg
    streifen, weich = anker_masken(b, h, mx, my, hx, hy)
    m8 = cv2.cvtColor((streifen * 255.0).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    d8 = cv2.cvtColor((weich * 255.0).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    # Erst scharf gegen gestreift, dann das Ganze gegen richtig weich.
    #     gemischt = scharf*(1-m) + gestreift*m
    #     Ergebnis = gemischt*(1-d) + defokus*d
    #
    # Die Trennung ist der ganze Punkt. Zuerst standen alle drei Lagen
    # nebeneinander, und die Streifen bekamen m*(1-m) - ein Ausdruck,
    # der nie groesser als ein Viertel wird. Die Streifen kamen damit
    # nirgends ueber 25 Prozent, ueberall sonst sass die richtungslose
    # Weichzeichnung. Das Ergebnis sah aus wie Nebel und nicht mehr wie
    # ein Zoom auf den Ankerpunkt, also wie etwas ganz anderes als das,
    # wofuer die Rechnung da ist.
    gemischt = cv2.add(cv2.multiply(img, 255 - m8, scale=1.0 / 255.0),
                       cv2.multiply(erg, m8, scale=1.0 / 255.0))
    defokus = _defokus(erg, staerke)
    return cv2.add(cv2.multiply(gemischt, 255 - d8, scale=1.0 / 255.0),
                   cv2.multiply(defokus, d8, scale=1.0 / 255.0))


def _defokus(img, staerke):
    """Richtungslose Weichzeichnung fuer den aeusseren Rand."""
    h, b = img.shape[:2]
    anteil = staerke / max(HYPERLAPSE_UNSCHAERFE_MAX, 1e-6)
    radius = HYPERLAPSE_DEFOKUS_MAX * anteil * float(np.hypot(b, h))
    if radius < 1.0 or min(b, h) < 16:
        return img
    klein = cv2.resize(img, (max(4, b // 4), max(4, h // 4)),
                       interpolation=cv2.INTER_AREA)
    k = int(radius / 4.0) * 2 + 1
    klein = cv2.GaussianBlur(klein, (k, k), 0, borderType=cv2.BORDER_REPLICATE)
    return cv2.resize(klein, (b, h), interpolation=cv2.INTER_LINEAR)


def calculate_stabilization(files, status_sig, prog_sig, check_abort,
                            lesen=None):
    transforms = [[0.0, 0.0, 0.0]]
    prev_gray = None
    prev_pts = None
    start_time = time.time()
    for i, f in enumerate(files):
        check_abort()
        img = (lesen or grau_lesen)(f)
        if img is None:
            continue
        scale = 800.0 / max(img.shape[0], img.shape[1])
        img_small = cv2.resize(img, (0, 0), fx=scale, fy=scale)
        if prev_gray is None:
            prev_gray = img_small
            prev_pts = cv2.goodFeaturesToTrack(prev_gray, maxCorners=200, qualityLevel=0.01, minDistance=30)
            continue
        if prev_pts is None or len(prev_pts) < 10:
            prev_pts = cv2.goodFeaturesToTrack(prev_gray, maxCorners=200, qualityLevel=0.01, minDistance=30)
        if prev_pts is not None and len(prev_pts) > 0:
            curr_pts, status, err = cv2.calcOpticalFlowPyrLK(prev_gray, img_small, prev_pts, None)
            idx = np.where(status == 1)[0]
            if len(idx) >= 10:
                m, inliers = cv2.estimateAffinePartial2D(prev_pts[idx], curr_pts[idx])
                if m is not None:
                    dx = m[0, 2] / scale
                    dy = m[1, 2] / scale
                    da = np.arctan2(m[1, 0], m[0, 0])
                    transforms.append([dx, dy, da])
                else:
                    transforms.append([0.0, 0.0, 0.0])
            else:
                transforms.append([0.0, 0.0, 0.0])
            prev_pts = curr_pts[idx].reshape(-1, 1, 2)
        else:
            transforms.append([0.0, 0.0, 0.0])
        prev_gray = img_small
        status_sig.emit(fortschritt_text("Analysiere Kamera-Wackeln",
                                         i + 1, len(files), start_time))
        prog_sig.emit(i + 1, len(files))
    traj = np.cumsum(transforms, axis=0)
    smoothed = np.copy(traj)
    smoothed[:, 0] = gaussian_filter1d(traj[:, 0], sigma=30, mode='nearest')
    smoothed[:, 1] = gaussian_filter1d(traj[:, 1], sigma=30, mode='nearest')
    smoothed[:, 2] = gaussian_filter1d(traj[:, 2], sigma=30, mode='nearest')
    return smoothed - traj

# ==========================================================================
#  SONNENSTAND (optionales Zusatzfeature, rein informativ)
# ==========================================================================
def compute_sun_elevation(times, lat, lon, utc_offset_hours):
    """
    Sonnenstand (Grad ueber Horizont) je Aufnahmezeitpunkt.
    times: Liste von datetime (wie von scan_exif() gelesen, ohne Zeitzone)
           oder None, wo der Zeitstempel fehlt.
    utc_offset_hours: Zeitzone der Kamera zur Aufnahmezeit, z.B. 2.0 für MESZ.
    Rückgabe: Liste von float, NaN wo kein Zeitstempel vorhanden ist.
    Rein optionales Feature: liefert nur NaN-Werte, wenn 'astral' fehlt oder
    lat/lon ungueltig sind - beeinflusst den eigentlichen Deflicker nicht.
    """
    import datetime
    try:
        from astral import Observer
        from astral.sun import elevation as sun_elevation
    except ImportError:
        return [float('nan')] * len(times)
    try:
        obs = Observer(latitude=float(lat), longitude=float(lon), elevation=0)
        tz = datetime.timezone(datetime.timedelta(hours=float(utc_offset_hours)))
    except (TypeError, ValueError):
        return [float('nan')] * len(times)
    out = []
    for t in times:
        if t is None:
            out.append(float('nan'))
            continue
        try:
            aware = t.replace(tzinfo=tz)
            out.append(float(sun_elevation(obs, aware)))
        except Exception:
            out.append(float('nan'))
    return out

# ==========================================================================
#  DIALOGE (ROI & CAMERA PATH)
# ==========================================================================
class ROIDialog(QtWidgets.QDialog):
    def __init__(self, qimg, parent=None, lang='de'):
        super().__init__(parent)
        de = (lang == 'de')
        self.setWindowTitle("Referenzbereich (ROI) markieren" if de
                            else "Mark reference area (ROI)")
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.roi_rel = None
        layout = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Ziehe mit gedrückter linker Maustaste einen Rahmen. Ohne Rahmen wird "
            "über die ganze Fläche gemessen – dafür „Ohne Messbereich“. "
            "Abbrechen lässt alles, wie es ist."
            if de else
            "Drag a frame with the left mouse button held down. Without a frame the "
            "whole area is measured – use “No measuring area” for that. "
            "Cancel leaves everything as it is.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #ffaa00; font-weight: bold;")
        layout.addWidget(info)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setPixmap(QtGui.QPixmap.fromImage(qimg))
        self.lbl.setCursor(QtCore.Qt.CrossCursor)
        layout.addWidget(self.lbl)
        self.rubberBand = QtWidgets.QRubberBand(QtWidgets.QRubberBand.Rectangle, self.lbl)
        self.origin = QtCore.QPoint()
        self.lbl.mousePressEvent = self.mousePressEvent
        self.lbl.mouseMoveEvent = self.mouseMoveEvent
        self.lbl.mouseReleaseEvent = self.mouseReleaseEvent
        btn_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        # Einen gesetzten Messbereich wieder loszuwerden ging bisher nur auf
        # einem Weg, den niemand findet: Fenster oeffnen, nichts ziehen, OK.
        # "Abbrechen" half nicht, obwohl der Hinweis es behauptete - der
        # Aufrufer schaut nur auf OK, der alte Rahmen blieb also stehen.
        self.btn_ohne = btn_box.addButton(
            "Ohne Messbereich" if de else "No measuring area",
            QtWidgets.QDialogButtonBox.DestructiveRole)
        self.btn_ohne.clicked.connect(self._ohne_messbereich)
        layout.addWidget(btn_box)

    def _ohne_messbereich(self):
        """Hebt den Messbereich auf: gemessen wird wieder ueber das ganze Bild."""
        self.roi_rel = None
        self.accept()

    def mousePressEvent(self, event):
        self.origin = event.pos()
        self.rubberBand.setGeometry(QtCore.QRect(self.origin, QtCore.QSize()))
        self.rubberBand.show()

    def mouseMoveEvent(self, event):
        self.rubberBand.setGeometry(QtCore.QRect(self.origin, event.pos()).normalized())

    def mouseReleaseEvent(self, event):
        rect = self.rubberBand.geometry()
        w, h = self.lbl.width(), self.lbl.height()
        self.roi_rel = (rect.x() / w, rect.y() / h, rect.width() / w, rect.height() / h)


class HyperlapseProbe(QtCore.QThread):
    """
    Ein kurzer Probelauf: zeigt in Sekunden, wie die Einstellungen
    durchschlagen, statt ein ganzes Video abzuwarten.

    Genommen werden wenige, gleichmaessig ueber die Serie verteilte
    Bilder, und zwar die eingebetteten Vorschaubilder der Kamera - rund
    zwanzigmal schneller als eine Entwicklung. Darauf wird der
    Ankerpunkt verfolgt, die Festigkeit angewandt, der noetige Beschnitt
    gerechnet und der Hintergrund weichgezeichnet.

    Was dabei herauskommt, ist ein Eindruck, keine Vorhersage. Bei 100
    von 500 Bildern springt die Verfolgung in Schritten von fuenf
    Bildern; fuer den Beschnitt und das Aussehen reicht das, aber
    abgerissene Spuren meldet sie dadurch strenger als der echte Lauf,
    wo jedes Bild an seinem Vorgaenger haengt. Bildausschnitt und
    Kamerafahrt bleiben hier aussen vor.

    Die fertigen Bilder bleiben im Speicher, einmal bearbeitet und
    einmal roh fuer den Vergleich. Bei hundert Bildern in 560 Punkten
    Breite sind das zusammen gut 120 MB; sie werden frei, sobald der
    Probelauf verworfen oder das Fenster geschlossen wird.
    """
    fertig = QtCore.pyqtSignal(list, list, dict)
    schiefgelaufen = QtCore.pyqtSignal(str)
    schritt = QtCore.pyqtSignal(int, int)

    def __init__(self, dateien, anker, fest, unschaerfe, breite=560,
                 anzahl=100):
        super().__init__()
        self.dateien = list(dateien)
        self.anker = anker
        self.fest = float(fest)
        self.unschaerfe = float(unschaerfe)
        self.breite = int(breite)
        self.anzahl = int(anzahl)
        self._abort = False

    def abbrechen(self):
        self._abort = True

    def _pruefen(self):
        if self._abort:
            raise RuntimeError("abgebrochen")

    def _auswahl(self):
        n = len(self.dateien)
        if n <= self.anzahl:
            return list(self.dateien)
        schritt = (n - 1) / float(self.anzahl - 1)
        return [self.dateien[int(round(i * schritt))] for i in range(self.anzahl)]

    def run(self):
        try:
            auswahl = self._auswahl()
            roh = []
            for i, pfad in enumerate(auswahl):
                self._pruefen()
                daten, _l = schnell_bild_laden(pfad, self.breite)
                if daten is None:
                    continue
                img = bild_dekodieren(daten, cv2.IMREAD_COLOR)
                if img is None:
                    continue
                if img.shape[1] != self.breite:
                    hoehe = max(2, int(round(self.breite * img.shape[0]
                                             / float(img.shape[1]))))
                    img = cv2.resize(img, (self.breite, hoehe),
                                     interpolation=cv2.INTER_AREA)
                roh.append(img)
                self.schritt.emit(i + 1, len(auswahl) + 2)
            if len(roh) < 4:
                raise RuntimeError("zu wenige lesbare Bilder")
            self._pruefen()
            versatz, verloren, masse, _abgleich = hyperlapse_spur(
                roh, self.anker, None, None, self._pruefen,
                lesen=lambda bgr: cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
            self.schritt.emit(len(auswahl) + 1, len(auswahl) + 2)
            neu, wandern = hyperlapse_festigkeit(versatz, self.fest / 100.0)
            zoom = hyperlapse_zoom(neu, *masse)
            staerke = HYPERLAPSE_UNSCHAERFE_MAX * max(0.0, min(100.0, self.unschaerfe)) / 100.0
            mit = []
            for i, img in enumerate(roh):
                self._pruefen()
                dx, dy, da = neu[i]
                bild = versatz_anwenden(img, dx, dy, da, zoom)
                if staerke > 0 and self.anker:
                    h, b = bild.shape[:2]
                    cx, cy, hx, hy = anker_lage(b, h, self.anker, zoom,
                                                wandern[i])
                    bild = zoom_unschaerfe(bild, cx, cy, staerke,
                                           kasten=(hx, hy))
                mit.append(bild)
            weg = max((abs(v[0]) + abs(v[1])) for v in neu) if neu else 0.0
            self.schritt.emit(len(auswahl) + 2, len(auswahl) + 2)
            self.fertig.emit(mit, roh, {
                'zoom': zoom, 'weg': weg, 'verloren': len(verloren),
                'bilder': len(roh), 'von': len(self.dateien),
                'beschnitt': (1.0 - 1.0 / zoom) * 100.0 if zoom > 0 else 0.0})
        except Exception as e:      # auch der Abbruch landet hier
            if not self._abort:
                self.schiefgelaufen.emit(str(e))


class HyperlapseDialog(QtWidgets.QDialog):
    """
    Ankerpunkt einrahmen und die Unschaerfe des Hintergrunds einstellen.

    Beides gehoert in ein Fenster: Die Unschaerfe zieht zum Ankerpunkt
    hin, ihre Wirkung laesst sich nur beurteilen, wenn man sieht, wo er
    liegt.
    """

    def __init__(self, img_path, anker=None, unschaerfe=0, fest=100,
                 dateien=None, parent=None, lang='de'):
        super().__init__(parent)
        de = (lang == 'de')
        self._de = de
        self.setWindowTitle("Hyperlapse: Ankerpunkt festlegen" if de
                            else "Hyperlapse: set the anchor")
        self.setMinimumSize(1000, 700)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        img = load_preview_image(img_path, max_width=1200)
        if img is None:
            raise ValueError(f"Bild konnte nicht gelesen werden: {img_path}" if de
                             else f"Could not read image: {img_path}")
        self._bild = img
        self.img_h, self.img_w = img.shape[:2]
        self.anker = None
        self.unschaerfe = int(unschaerfe or 0)
        self.fest = 100 if fest is None else int(fest)
        self._dateien = list(dateien or [])
        self._probe = None
        self._film = []
        self._film_roh = []
        self._bild_nr = 0

        layout = QtWidgets.QHBoxLayout(self)
        self.view = pg.PlotWidget()
        self.view.setAspectLocked(True)
        self.view.invertY(True)
        self.view.hideAxis('left')
        self.view.hideAxis('bottom')
        self._img_item = pg.ImageItem(cv2.cvtColor(img, cv2.COLOR_BGR2RGB),
                                      axisOrder='row-major')
        self.view.addItem(self._img_item)
        layout.addWidget(self.view, stretch=4)

        if anker:
            ax, ay, ab, ah = anker
        else:   # mittig, ein Fuenftel der Bildbreite
            ab, ah = 0.2, 0.2 * self.img_w / float(self.img_h)
            ax, ay = 0.5 - ab / 2, 0.5 - ah / 2
        # Ein Oval, kein Rechteck: Genau dieser Bereich bleibt scharf, und
        # was man sieht, soll das sein, was spaeter geschieht.
        self.roi = pg.EllipseROI([ax * self.img_w, ay * self.img_h],
                                 [ab * self.img_w, ah * self.img_h],
                                 pen=pg.mkPen('#9ad14a', width=3))
        self.roi.maxBounds = QtCore.QRectF(0, 0, self.img_w, self.img_h)
        # EllipseROI bringt von sich aus zwei Griffe mit: einen zum Drehen
        # und einen einzigen zum Groesserziehen, der um die Mitte wirkt.
        # Beide sind hier verkehrt. Das Drehen aendert gar nichts - die
        # Unschaerfe wird achsenparallel gerechnet, das Oval drehte sich
        # also unter einer Maske weg, die stehen bleibt. Und mit einem
        # einzigen Griff bekommt man kein Oval, das breiter als hoch ist.
        # Darum alle weg und acht eigene hin: vier Ecken, vier Seiten,
        # jeder zieht an der gegenueberliegenden Seite fest - so, wie man
        # es von jedem Rahmen kennt.
        self.roi.handleSize = 10
        self.roi.handlePen = pg.mkPen('#eaf5e2', width=2)
        while getattr(self.roi, 'handles', None):
            self.roi.removeHandle(0)
        for gx, gy in ((0, 0), (1, 0), (0, 1), (1, 1),
                       (0.5, 0), (0.5, 1), (0, 0.5), (1, 0.5)):
            self.roi.addScaleHandle([gx, gy], [1 - gx, 1 - gy])
        self.view.addItem(self.roi)
        # Grobfassung fuers Ziehen. Die volle Unschaerfe ueber 1200
        # Bildpunkte kostet ein paar Dutzend Millisekunden - laenger, als
        # bis zur naechsten Mausbewegung vergeht. Die Ereignisse stauen
        # sich dann, und der Griff haengt dem Zeiger hinterher.
        self._grob_faktor = min(1.0, 520.0 / max(self.img_w, self.img_h))
        self._grob = (cv2.resize(img, (0, 0), fx=self._grob_faktor,
                                 fy=self._grob_faktor)
                      if self._grob_faktor < 1.0 else img)
        self._vorschau_timer = QtCore.QTimer(self)
        self._vorschau_timer.setSingleShot(True)
        self._vorschau_timer.setInterval(30)
        self._vorschau_timer.timeout.connect(self._vorschau_grob)

        rechts = QtWidgets.QVBoxLayout()
        info = QtWidgets.QLabel(
            "<b>Ankerpunkt einrahmen</b><br><br>Zieh das Oval um das Objekt, "
            "das im Video an seinem Platz bleiben soll. Purelapse verfolgt es "
            "durch die ganze Serie und schiebt jedes Bild so, dass es dort "
            "stehen bleibt. Was dabei am Rand hinausl\u00e4uft, wird "
            "abgeschnitten." if de else
            "<b>Frame the anchor</b><br><br>Drag the oval around the object "
            "that should stay in place. Purelapse tracks it through the whole "
            "sequence and shifts every frame so that it stays put. Whatever "
            "runs out at the border is cropped away.")
        info.setWordWrap(True)
        rechts.addWidget(info)
        rechts.addSpacing(14)
        hinweis = QtWidgets.QLabel(
            "Nimm etwas mit klaren Kanten, das die ganze Strecke \u00fcber zu "
            "sehen ist \u2014 ein Haus, einen Turm, einen Baumstamm. Wolken, "
            "Wasser und Laub taugen nicht." if de else
            "Pick something with clear edges that stays visible the whole way "
            "\u2014 a building, a tower, a tree trunk. Clouds, water and "
            "foliage will not do.")
        hinweis.setWordWrap(True)
        hinweis.setObjectName("hinweis")
        rechts.addWidget(hinweis)
        rechts.addSpacing(18)

        rechts.addWidget(QtWidgets.QLabel(
            "<b>Wie streng festhalten</b>" if de
            else "<b>How strictly to hold</b>"))
        self.sl_fest = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_fest.setRange(0, 100)
        self.sl_fest.setValue(self.fest)
        self.sl_fest.setToolTip(
            "Ganz rechts steht das Objekt still, als wäre es angenagelt. "
            "Das ist nicht immer gewollt: Ein Mensch, ein Boot, ein Baum im "
            "Wind bewegt sich ja wirklich, und ihn auf den Bildpunkt genau "
            "festzuhalten lässt stattdessen die ganze Welt zappeln.\n\nWeiter "
            "links bleibt seine eigene, ruhige Bewegung stehen und nur das "
            "Zittern geht heraus. Ganz links ist das dieselbe Rechnung wie "
            "bei der optischen Stabilisierung, nur auf das eingerahmte "
            "Objekt bezogen statt auf das ganze Bild.\n\nNebenbei: Je weniger "
            "streng, desto weniger muss am Rand abgeschnitten werden."
            if de else
            "At the far right the object stands still, as if nailed down. "
            "That is not always wanted: a person, a boat, a tree in the wind "
            "really does move, and holding it to the pixel makes the whole "
            "world jitter instead.\n\nFurther left its own calm movement "
            "remains and only the jitter is taken out. At the far left this "
            "is the same calculation as optical stabilisation, only applied "
            "to the framed object instead of the whole image.\n\nBy the way: "
            "the less strict, the less has to be cropped at the border.")
        rechts.addWidget(self.sl_fest)
        self.lbl_fest = QtWidgets.QLabel()
        self.lbl_fest.setWordWrap(True)
        rechts.addWidget(self.lbl_fest)
        rechts.addSpacing(18)

        rechts.addWidget(QtWidgets.QLabel(
            "<b>Hintergrund weichzeichnen</b>" if de
            else "<b>Blur the background</b>"))
        self.sl_weich = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_weich.setRange(0, 100)
        self.sl_weich.setValue(self.unschaerfe)
        self.sl_weich.setToolTip(
            "Zieht die Unschaerfe strahlenfoermig zum Ankerpunkt hin: Das "
            "Objekt bleibt scharf, alles andere verwischt nach außen - umso "
            "mehr, je weiter es entfernt ist.\n\nDie Vorschau zeigt es sofort; "
            "gerechnet wird später am fertigen Videobild." if de else
            "Pulls the blur radially towards the anchor: the object stays "
            "sharp, everything else streaks outwards - the further away, the "
            "more.\n\nThe preview shows it at once; it is computed later on "
            "the finished video frame.")
        rechts.addWidget(self.sl_weich)
        self.lbl_weich = QtWidgets.QLabel()
        self.lbl_weich.setWordWrap(True)
        rechts.addWidget(self.lbl_weich)
        rechts.addSpacing(18)
        self.btn_probe = QtWidgets.QPushButton(
            " Probelauf \u25b6" if de else " Trial run \u25b6")
        self.btn_probe.setToolTip(
            "Rechnet aus rund hundert über die Serie verteilten Bildern "
            "eine kurze Schleife und spielt sie hier ab - in Sekunden "
            "statt in Stunden.\n\nDas ist ein Eindruck, keine Vorhersage: "
            "Die Verfolgung springt dabei in großen Schritten, meldet "
            "abgerissene Spuren also strenger als der echte Lauf. "
            "Bildausschnitt und Kamerafahrt bleiben außen vor."
            if de else
            "Computes a short loop from about a hundred frames spread over "
            "the series and plays it here - in seconds instead of hours.\n\n"
            "This is an impression, not a prediction: the tracking jumps in "
            "large steps, so it reports lost tracks more strictly than the "
            "real run. Crop and camera path are left out.")
        rechts.addWidget(self.btn_probe)
        self.chk_vergleich = QtWidgets.QCheckBox(
            "Ohne Hyperlapse zeigen" if de else "Show without Hyperlapse")
        self.chk_vergleich.setEnabled(False)
        rechts.addWidget(self.chk_vergleich)
        self.lbl_probe = QtWidgets.QLabel()
        self.lbl_probe.setWordWrap(True)
        self.lbl_probe.setObjectName("hinweis")
        rechts.addWidget(self.lbl_probe)
        rechts.addStretch()

        self.btn_aus = QtWidgets.QPushButton(
            "Hyperlapse ausschalten" if de else "Switch Hyperlapse off")
        rechts.addWidget(self.btn_aus)
        knopfe = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        rechts.addWidget(knopfe)
        layout.addLayout(rechts, stretch=1)

        self._film_timer = QtCore.QTimer(self)
        self._film_timer.setInterval(80)        # rund zwoelf Bilder je Sekunde
        self._film_timer.timeout.connect(self._film_weiter)
        self.btn_probe.clicked.connect(self._probelauf)
        self.chk_vergleich.toggled.connect(self._film_weiter)
        self.sl_fest.valueChanged.connect(self._fest_geschoben)
        self.sl_weich.valueChanged.connect(self._weich_geschoben)
        self.sl_weich.sliderReleased.connect(self._vorschau)
        self.roi.sigRegionChanged.connect(self._oval_gezogen)
        # Erst wenn der Griff losgelassen ist, lohnt die volle Rechnung.
        self.roi.sigRegionChangeFinished.connect(self._vorschau)
        self.btn_aus.clicked.connect(self._ausschalten)
        knopfe.accepted.connect(self._uebernehmen)
        knopfe.rejected.connect(self.reject)
        self._beschriften()
        self._vorschau()

    def _probe_stoppen(self):
        """Beendet einen laufenden Probelauf und wartet auf seinen Faden.

        Das Warten ist nicht Hoeflichkeit. Die Referenz auf den Faden
        liegt in self._probe; ein neuer Probelauf ueberschreibt sie.
        Laeuft der alte dann noch, zerstoert Qt einen laufenden Faden,
        und von da an geht im Fenster gar nichts mehr. Genau das
        passierte, wenn jemand einen Regler schob, waehrend der
        Probelauf noch rechnete: Der Film lief ja noch nicht, also
        wurde nichts abgebrochen.

        Die Verbindungen werden vorher geloest, damit ein Ergebnis, das
        unterwegs noch fertig wird, nicht mehr ankommt - es gehoerte zu
        den alten Einstellungen.
        """
        probe, self._probe = self._probe, None
        if probe is None:
            return
        for signal in (probe.fertig, probe.schritt, probe.schiefgelaufen,
                       probe.finished):
            try:
                signal.disconnect()
            except TypeError:
                pass
        if probe.isRunning():
            probe.abbrechen()
            probe.wait(3000)
        self.btn_probe.setEnabled(True)

    def _film_anhalten(self):
        """Schleife aus, Oval wieder sichtbar, Knopf zurueck."""
        self._film_timer.stop()
        self._film, self._film_roh = [], []
        self.chk_vergleich.setEnabled(False)
        self.roi.setVisible(True)
        self.btn_probe.setText(" Probelauf \u25b6" if self._de
                               else " Trial run \u25b6")

    def _film_verwerfen(self):
        """Nach einer Reglerbewegung gilt der alte Probelauf nicht mehr.

        Auch einer, der noch rechnet: Sein Ergebnis gehoerte zu den
        Einstellungen von eben und waere beim Erscheinen schon falsch.
        """
        if not self._film and self._probe is None:
            return
        # Nur melden, wenn wirklich etwas lief. Ein fertiger Faden, den
        # niemand mehr braucht, wird still weggeraeumt.
        lief = bool(self._film) or self._probe.isRunning()
        self._probe_stoppen()
        self._film_anhalten()
        if lief:
            self.lbl_probe.setText(
                "Die Einstellung hat sich geändert \u2014 Probelauf erneut "
                "starten." if self._de else
                "The setting has changed \u2014 run the trial again.")
        self._vorschau()

    def _probelauf(self):
        if self._film:                      # laeuft gerade: anhalten
            self._film_anhalten()
            self.lbl_probe.setText("")
            self._vorschau()
            return
        if self._probe is not None and self._probe.isRunning():
            self._probe_stoppen()
            self.lbl_probe.setText("Probelauf abgebrochen." if self._de
                                   else "Trial run cancelled.")
            return
        # Ein fertiger Faden von vorhin liegt noch herum: weg damit, ehe
        # die Referenz ueberschrieben wird.
        self._probe_stoppen()
        x, y, b, h = self._oval()
        if b * self.img_w < self.img_w / 50.0:
            self.lbl_probe.setText("Das Oval ist zu klein." if self._de
                                   else "The oval is too small.")
            return
        if len(self._dateien) < 4:
            self.lbl_probe.setText(
                "Zu wenige Bilder für einen Probelauf." if self._de
                else "Too few images for a trial run.")
            return
        self.lbl_probe.setText("Lese Bilder \u2026" if self._de
                               else "Reading images \u2026")
        self._probe = HyperlapseProbe(self._dateien, (x, y, b, h), self.fest,
                                      self.unschaerfe)
        self._probe.schritt.connect(self._probe_schritt)
        self._probe.fertig.connect(self._probe_fertig)
        self._probe.schiefgelaufen.connect(self._probe_fehler)
        self._probe.finished.connect(self._probe_beendet)
        self.btn_probe.setText(" Probelauf abbrechen" if self._de
                               else " Cancel trial run")
        self._probe.start()

    def _probe_beendet(self):
        """Der Faden ist durch - der Knopf darf wieder."""
        self.btn_probe.setEnabled(True)
        if not self._film:
            self.btn_probe.setText(" Probelauf \u25b6" if self._de
                                   else " Trial run \u25b6")

    def _probe_schritt(self, fertig, gesamt):
        self.lbl_probe.setText(
            (f"Probelauf \u2026 {fertig} von {gesamt}" if self._de
             else f"Trial run \u2026 {fertig} of {gesamt}"))

    def _probe_fehler(self, text):
        self.lbl_probe.setText(
            ("Probelauf nicht möglich: " if self._de
             else "Trial run failed: ") + text)

    def _probe_fertig(self, mit, ohne, zahlen):
        self._film, self._film_roh = mit, ohne
        self._bild_nr = 0
        self.chk_vergleich.setEnabled(True)
        self.btn_probe.setText(" Probelauf anhalten" if self._de
                               else " Stop trial run")
        verloren = zahlen.get('verloren', 0)
        if self._de:
            text = (f"{zahlen['bilder']} von {zahlen['von']} Bildern. "
                    f"Größter Weg {zahlen['weg']:.0f} Bildpunkte, "
                    f"Beschnitt {zahlen['beschnitt']:.1f} %.")
            if verloren:
                text += (f" Bei {verloren} Bildern war der Anker nicht "
                         "wiederzufinden - im echten Lauf meist weniger, "
                         "weil dort jedes Bild an seinem Vorgaenger haengt.")
        else:
            text = (f"{zahlen['bilder']} of {zahlen['von']} frames. "
                    f"Largest shift {zahlen['weg']:.0f} pixels, "
                    f"crop {zahlen['beschnitt']:.1f} %.")
            if verloren:
                text += (f" The anchor was not found in {verloren} frames - "
                         "usually fewer in the real run, where each frame "
                         "follows its predecessor.")
        self.lbl_probe.setText(text)
        # Das Oval waehrend der Schleife aus dem Weg: Es sagt jetzt
        # nichts mehr, was man nicht saehe, und liegt nur im Bild.
        self.roi.setVisible(False)
        self._film_timer.start()
        self._film_weiter()

    def _film_weiter(self):
        if not self._film:
            return
        reihe = (self._film_roh if self.chk_vergleich.isChecked()
                 else self._film)
        bild = reihe[self._bild_nr % len(reihe)]
        if self._film_timer.isActive():
            self._bild_nr = (self._bild_nr + 1) % len(reihe)
        self._img_item.setImage(cv2.cvtColor(
            cv2.resize(bild, (self.img_w, self.img_h),
                       interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB))

    def _oval(self):
        pos, groesse = self.roi.pos(), self.roi.size()
        return (max(0.0, pos.x() / self.img_w), max(0.0, pos.y() / self.img_h),
                min(1.0, groesse.x() / self.img_w),
                min(1.0, groesse.y() / self.img_h))

    def _fest_geschoben(self, wert):
        self.fest = int(wert)
        self._film_verwerfen()
        self._beschriften()

    def _beschriften(self):
        if self.fest >= 100:
            self.lbl_fest.setText(
                "100 % \u2014 das Objekt steht still." if self._de
                else "100 % \u2014 the object stands still.")
        elif self.fest <= 0:
            self.lbl_fest.setText(
                "0 % \u2014 das Objekt darf wandern, aber ruhig." if self._de
                else "0 % \u2014 the object may drift, but calmly.")
        else:
            self.lbl_fest.setText(
                f"{self.fest} % \u2014 ein Teil seiner eigenen Bewegung "
                "bleibt stehen." if self._de else
                f"{self.fest} % \u2014 part of its own movement remains.")
        if self.unschaerfe <= 0:
            self.lbl_weich.setText("Aus \u2014 der Hintergrund bleibt scharf."
                                   if self._de else
                                   "Off \u2014 the background stays sharp.")
        elif self.unschaerfe >= 100:
            self.lbl_weich.setText(
                "100 % \u2014 alles außerhalb des Ovals verwischt stark."
                if self._de else
                "100 % \u2014 everything outside the oval streaks strongly.")
        else:
            self.lbl_weich.setText(
                f"{self.unschaerfe} % \u2014 je weiter vom Oval entfernt, "
                "desto mehr." if self._de else
                f"{self.unschaerfe} % \u2014 the further from the oval, "
                "the more.")

    def _weich_geschoben(self, wert):
        self.unschaerfe = int(wert)
        self._film_verwerfen()
        self._beschriften()
        self._anstossen()

    def _oval_gezogen(self, *_):
        """Ein verschobenes Oval macht den Probelauf ungueltig."""
        self._film_verwerfen()
        self._anstossen()

    def _anstossen(self, *_):
        """Waehrend des Ziehens hoechstens alle 30 ms rechnen, und grob.

        Der Zeitgeber wird bei jeder Bewegung neu gestartet, es bleibt
        also immer nur die letzte Lage ueber. Ohne das rechnet die
        Vorschau jede einzelne Mausbewegung voll durch, kommt nicht
        hinterher, und das Ziehen wird hakelig.
        """
        self._vorschau_timer.start()

    def _vorschau_grob(self):
        self._vorschau(grob=True)

    def _vorschau(self, grob=False):
        """Zeigt die Unschaerfe sofort - sonst stellt man sie blind ein."""
        self._vorschau_timer.stop()
        if self.unschaerfe <= 0:
            self._img_item.setImage(cv2.cvtColor(self._bild, cv2.COLOR_BGR2RGB))
            return
        x, y, b, h = self._oval()
        mx = (x + b / 2.0) * self.img_w
        my = (y + h / 2.0) * self.img_h
        hx, hy = b * self.img_w / 2.0, h * self.img_h / 2.0
        staerke = HYPERLAPSE_UNSCHAERFE_MAX * self.unschaerfe / 100.0
        if grob and self._grob_faktor < 1.0:
            f = self._grob_faktor
            # Stufenzahl nicht festnageln: Bei voller Staerke stuenden
            # fuenf Fassungen als einzelne Geisterbilder nebeneinander,
            # und die Vorschau loge ueber das Ergebnis. Auf dem kleinen
            # Bild kostet die volle Zahl wenig.
            klein = zoom_unschaerfe(self._grob, mx * f, my * f, staerke,
                                    kasten=(hx * f, hy * f))
            weich = cv2.resize(klein, (self.img_w, self.img_h),
                               interpolation=cv2.INTER_LINEAR)
        else:
            weich = zoom_unschaerfe(self._bild, mx, my, staerke,
                                    kasten=(hx, hy))
        self._img_item.setImage(cv2.cvtColor(weich, cv2.COLOR_BGR2RGB))

    def _ausschalten(self):
        self.anker = None
        self.unschaerfe = 0
        self.fest = 100
        self.accept()

    def done(self, ergebnis):
        self._film_timer.stop()
        self._probe_stoppen()
        super().done(ergebnis)

    def _uebernehmen(self):
        x, y, b, h = self._oval()
        # Ein Oval unter einem Fuenfzigstel der Bildbreite gibt zu wenige
        # verfolgbare Ecken her.
        if b * self.img_w < self.img_w / 50.0 or h * self.img_h < self.img_h / 50.0:
            QtWidgets.QMessageBox.warning(
                self, "Zu klein" if self._de else "Too small",
                "Das Oval ist zu klein, darin findet sich nichts zum "
                "Verfolgen. Zieh es gro\u00dfz\u00fcgig um das Objekt."
                if self._de else
                "The oval is too small, there is nothing to track in it. "
                "Draw it generously around the object.")
            return
        self.anker = (x, y, b, h)
        self.accept()


class CameraPathDialog(QtWidgets.QDialog):
    def __init__(self, img_path, current_kf, parent=None, lang='de',
                 grad=0.0, endbild=None):
        super().__init__(parent)
        de = (lang == 'de')
        self.setWindowTitle("Kamerafahrt und 16:9 Ausschnitt festlegen" if de
                            else "Define camera move and 16:9 crop")
        self.setMinimumSize(1000, 700)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        img = load_preview_image(img_path, max_width=1800)
        if img is None:
            raise ValueError(f"Bild konnte nicht gelesen werden: {img_path}" if de
                             else f"Could not read image: {img_path}")
        self.img_h, self.img_w = img.shape[:2]
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        layout = QtWidgets.QHBoxLayout(self)
        self.view = pg.PlotWidget()
        self.view.setAspectLocked(True)
        self.view.invertY(True)
        self.view.hideAxis('left')
        self.view.hideAxis('bottom')
        self._img_item = pg.ImageItem(img_rgb, axisOrder='row-major')
        self.view.addItem(self._img_item)
        self._bild = img                    # BGR, fuer die Messung
        self._endbild_pfad = endbild        # erst beim Umschalten geladen
        self._bild_ende = None
        anfang, ende = horizont_paar(grad)
        self._grade = {'start': anfang, 'end': ende}
        # Gestrichelte Waagerechte zum Vergleichen. Sie drehen sich NICHT
        # mit - nur das Bild dreht sich darunter weg, und genau daran
        # sieht man, ob der Horizont steht. Mehrere uebereinander, damit
        # immer eine in der Naehe der Kante liegt, auf die man schaut.
        self._hilfslinien = []
        for teil in range(1, HORIZONT_LINIEN):
            linie = pg.InfiniteLine(
                pos=self.img_h * teil / float(HORIZONT_LINIEN), angle=0,
                movable=False,
                pen=pg.mkPen((255, 255, 255, 90), width=1,
                             style=QtCore.Qt.DashLine))
            linie.setZValue(20)
            linie.setVisible(False)
            self.view.addItem(linie)
            self._hilfslinien.append(linie)
        self._linien_uhr = QtCore.QTimer(self)
        self._linien_uhr.setSingleShot(True)
        self._linien_uhr.setInterval(1500)
        self._linien_uhr.timeout.connect(self._hilfslinien_aus)
        layout.addWidget(self.view, stretch=4)
        self.roi = pg.ROI([0, 0], [160, 90], pen=pg.mkPen('#ffaa00', width=3))
        self.roi.maxBounds = QtCore.QRectF(0, 0, self.img_w, self.img_h)
        self.roi.addScaleHandle([1, 1], [0, 0], lockAspect=True)
        self.roi.addScaleHandle([0, 0], [1, 1], lockAspect=True)
        self.roi.addScaleHandle([1, 0], [0, 1], lockAspect=True)
        self.roi.addScaleHandle([0, 1], [1, 0], lockAspect=True)
        self.view.addItem(self.roi)
        right_panel = QtWidgets.QVBoxLayout()
        info = QtWidgets.QLabel(
            "<b>Ausschnitt bestimmen (16:9)</b><br><br>Passe den Rahmen für Start- und "
            "Endpunkt an. Das Video fährt dann weich von A nach B." if de else
            "<b>Choose the crop (16:9)</b><br><br>Adjust the frame for the start and end "
            "point. The video then moves smoothly from A to B.")
        info.setWordWrap(True)
        right_panel.addWidget(info)
        right_panel.addSpacing(20)
        self.rb_start = QtWidgets.QRadioButton(
            "📍 Start-Bild (erstes Bild)" if de else "📍 Start frame (first image)")
        self.rb_start.setChecked(True)
        self.rb_start.setStyleSheet("font-weight: bold; color: #ffaa00;")
        self.rb_end = QtWidgets.QRadioButton(
            "🏁 End-Bild (letztes Bild)" if de else "🏁 End frame (last image)")
        self.rb_end.setStyleSheet("font-weight: bold; color: #00aaff;")
        right_panel.addWidget(self.rb_start)
        right_panel.addWidget(self.rb_end)
        right_panel.addSpacing(15)
        btn_copy = QtWidgets.QPushButton(
            "Start auf Ende kopieren" if de else "Copy start to end")
        btn_copy.setToolTip(
            "Setzt einen festen 16:9 Ausschnitt ohne Kamerafahrt." if de else
            "Sets a fixed 16:9 crop without a camera move.")
        right_panel.addWidget(btn_copy)

        right_panel.addSpacing(18)
        right_panel.addWidget(QtWidgets.QLabel(
            "<b>Horizont begradigen</b>" if de else "<b>Straighten horizon</b>"))
        zeile_h = QtWidgets.QHBoxLayout()
        self.btn_horizont = QtWidgets.QPushButton("Automatik" if de else "Auto")
        self.btn_horizont.setToolTip(
            "Sucht Kanten im Bild und schätzt daraus, wie schief die Kamera "
            "stand.\n\nDie Bildmitte wiegt dabei schwerer als der Rand: Jedes "
            "Objektiv verzeichnet nach außen hin, eine Laterne am Bildrand "
            "steht dort krumm, obwohl sie gerade ist.\n\nGrün heißt: Die "
            "gefundenen Geraden waren sich einig. Gelb heißt: Sie waren es "
            "nicht - sieh dir das Ergebnis genau an und stelle von Hand nach."
            if de else
            "Finds edges in the image and estimates how far the camera was "
            "tilted.\n\nThe centre counts for more than the edges: every lens "
            "distorts towards the border, so a lamp post near the edge looks "
            "bent even though it is straight.\n\nGreen means the lines agreed. "
            "Yellow means they did not - look closely and adjust by hand.")
        zeile_h.addWidget(self.btn_horizont)
        self.btn_hor_reset = QtWidgets.QPushButton(
            "Zurücksetzen" if de else "Reset")
        self.btn_hor_reset.setToolTip(
            "Stellt den Winkel auf 0 zurück." if de else
            "Sets the angle back to 0.")
        zeile_h.addWidget(self.btn_hor_reset)
        right_panel.addLayout(zeile_h)
        self.sl_horizont = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        grenze = int(round(HORIZONT_MAX_GRAD * 10))
        self.sl_horizont.setRange(-grenze, grenze)
        self.sl_horizont.setValue(int(round(self._grade['start'] * 10)))
        self.sl_horizont.setToolTip(
            "Ein Schritt ist ein Zehntelgrad." if de else
            "One step is a tenth of a degree.")
        right_panel.addWidget(self.sl_horizont)
        self.lbl_horizont = QtWidgets.QLabel()
        self.lbl_horizont.setWordWrap(True)
        right_panel.addWidget(self.lbl_horizont)

        right_panel.addStretch()
        btn_box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        right_panel.addWidget(btn_box)
        layout.addLayout(right_panel, stretch=1)
        self.kf = current_kf or {}
        if not self.kf:
            w = self.img_w
            h = int(w * 9 / 16)
            if h > self.img_h:
                h = self.img_h
                w = int(h * 16 / 9)
            x = (self.img_w - w) / 2
            y = (self.img_h - h) / 2
            self.kf = {
                'start': [x / self.img_w, y / self.img_h, w / self.img_w, h / self.img_h],
                'end':   [x / self.img_w, y / self.img_h, w / self.img_w, h / self.img_h]
            }
        self._de = de
        self.active_state = 'start'
        self._set_roi_from_kf('start')
        self.roi.sigRegionChanged.connect(self._on_roi_changed)
        self.rb_start.toggled.connect(self._on_radio_toggled)
        btn_copy.clicked.connect(self._copy_start_to_end)
        self.sl_horizont.valueChanged.connect(self._horizont_geschoben)
        self.btn_horizont.clicked.connect(self._horizont_automatik)
        self.btn_hor_reset.clicked.connect(self._horizont_zurueck)
        self._horizont_anwenden()
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)

    # ---------------------------------------------------------- Horizont
    @property
    def _grad(self):
        """Der Winkel der gerade bearbeiteten Seite."""
        return self._grade[self.active_state]

    @property
    def grad(self):
        """[Start, Ende] in Grad - so liest es das Hauptfenster."""
        return [self._grade['start'], self._grade['end']]

    def _hilfslinien_zeigen(self, an):
        for linie in self._hilfslinien:
            linie.setVisible(bool(an))

    def _hilfslinien_aus(self):
        self._hilfslinien_zeigen(False)

    def _horizont_geschoben(self, wert):
        self._grade[self.active_state] = wert / 10.0
        # Beim Schieben die Waagerechten einblenden und kurz nach der
        # letzten Bewegung wieder ausblenden - stehen bleiben sollen sie
        # nicht, sie verdecken ja das Bild.
        self._hilfslinien_zeigen(True)
        self._linien_uhr.start()
        self._horizont_anwenden()

    def _horizont_zurueck(self):
        self.btn_horizont.setStyleSheet("")
        self._hilfslinien_zeigen(False)
        self._linien_uhr.stop()
        self._grade = {'start': 0.0, 'end': 0.0}
        self.sl_horizont.blockSignals(True)
        self.sl_horizont.setValue(0)
        self.sl_horizont.blockSignals(False)
        self._horizont_anwenden()

    def _horizont_anwenden(self):
        """Bild drehen, Rahmen nachfuehren, Beschriftung schreiben.

        Gedreht wird die Anzeige um das Gegenteil des Winkels: Beim
        Rendern wird schraeg abgetastet, das Ergebnis steht also gerade -
        und genau so soll es hier schon aussehen.
        """
        mx, my = self.img_w / 2.0, self.img_h / 2.0
        tr = QtGui.QTransform()
        tr.translate(mx, my)
        tr.rotate(-self._grad)
        tr.translate(-mx, -my)
        self._img_item.setTransform(tr)
        self._rahmen_nachfuehren()
        verhaeltnis = 16.0 / 9.0
        verlust = horizont_verlust(self._grad, verhaeltnis,
                                   self.img_w, self.img_h) * 100.0

        def zahl(g):
            s = f"{g:+.1f}\u00b0"
            return s.replace(".", ",") if self._de else s

        seite = (("Start" if self._de else "start") if self.active_state == 'start'
                 else ("Ende" if self._de else "end"))
        if abs(self._grad) < 0.05:
            kopf = (f"{seite}: 0,0\u00b0 \u00b7 Ausschnitt unver\u00e4ndert"
                    if self._de else f"{seite}: 0.0\u00b0 \u00b7 crop unchanged")
        elif self._de:
            kopf = (f"{seite}: {zahl(self._grad)} \u00b7 Ausschnitt \u2212"
                    + f"{verlust:.1f}".replace(".", ",") + " % schmaler")
        else:
            kopf = (f"{seite}: {zahl(self._grad)} \u00b7 crop {verlust:.1f} % narrower")
        # Unterscheiden sich die Seiten, wird dazwischen ueberblendet -
        # das soll man sehen, ohne umschalten zu muessen.
        andere = 'end' if self.active_state == 'start' else 'start'
        if abs(self._grade[andere] - self._grad) >= 0.05:
            wort = ("Ende" if andere == 'end' else "Start") if self._de else andere
            kopf += (f"\n{wort}: {zahl(self._grade[andere])} \u2014 wird "
                     "\u00fcberblendet" if self._de else
                     f"\n{wort}: {zahl(self._grade[andere])} \u2014 blended")
        self.lbl_horizont.setText(kopf)

    def _rahmen_nachfuehren(self):
        """Haelt beide Rahmen innerhalb des gedrehten Bildes."""
        for zustand in ('start', 'end'):
            r = self.kf.get(zustand)
            if not r:
                continue
            self.kf[zustand] = list(horizont_rahmen_anpassen(
                r, self._grade[zustand], self.img_w, self.img_h))
        self._set_roi_from_kf(self.active_state)

    def _horizont_automatik(self):
        """Winkel aus dem gezeigten Bild schaetzen; die Farbe sagt, wie sicher.

        Gemessen wird immer das Bild der Seite, die gerade bearbeitet
        wird - fuer das Ende also das letzte Bild. Ueber Start und Ende
        zu mitteln waere falsch, seit beide ihren eigenen Winkel haben.
        """
        grad, guete, _n = horizont_schaetzen(self._gezeigtes_bild())
        if grad is None:
            self.btn_horizont.setStyleSheet("color: #ffaa00; font-weight: bold;")
            self.lbl_horizont.setText(
                "Keine brauchbaren Geraden gefunden \u2014 von Hand einstellen."
                if self._de else
                "No usable straight lines found \u2014 please adjust by hand.")
            return
        sicher = guete >= HORIZONT_GUT
        self.btn_horizont.setStyleSheet(
            "color: #4caf50; font-weight: bold;" if sicher
            else "color: #ffaa00; font-weight: bold;")
        self.sl_horizont.setValue(int(round(max(-HORIZONT_MAX_GRAD,
                                                min(HORIZONT_MAX_GRAD, grad)) * 10)))
        if not sicher:
            self.lbl_horizont.setText(self.lbl_horizont.text() + (
                "  \u2014 die Geraden waren sich uneinig, bitte prüfen."
                if self._de else
                "  \u2014 the lines disagreed, please check."))

    def _drehen_um_mitte(self, x, y, grad):
        """Einen Punkt um die Bildmitte drehen."""
        mx, my = self.img_w / 2.0, self.img_h / 2.0
        bogen = math.radians(grad)
        kos, sin = math.cos(bogen), math.sin(bogen)
        dx, dy = x - mx, y - my
        return (mx + kos * dx - sin * dy, my + sin * dx + kos * dy)

    def _set_roi_from_kf(self, state):
        """Rahmen aus den gespeicherten Werten setzen.

        Gespeichert wird im Quellbild. Angezeigt wird das Bild gedreht,
        also sitzt der Rahmen auf dem Bildschirm woanders - um dieselbe
        Drehung zurueck um die Bildmitte.
        """
        try:
            self.roi.sigRegionChanged.disconnect(self._on_roi_changed)
        except TypeError:
            pass
        rx, ry, rw, rh = self.kf[state]
        bw, bh = rw * self.img_w, rh * self.img_h
        qx, qy = rx * self.img_w + bw / 2.0, ry * self.img_h + bh / 2.0
        px, py = self._drehen_um_mitte(qx, qy, -self._grade[state])
        self.roi.setPos([px - bw / 2.0, py - bh / 2.0])
        self.roi.setSize([bw, bh])
        self.roi.sigRegionChanged.connect(self._on_roi_changed)

    def _on_roi_changed(self):
        """Den gezogenen Rahmen zurueck ins Quellbild rechnen."""
        pos = self.roi.pos()
        size = self.roi.size()
        bw, bh = size.x(), size.y()
        px, py = pos.x() + bw / 2.0, pos.y() + bh / 2.0
        qx, qy = self._drehen_um_mitte(px, py, self._grad)
        rx = (qx - bw / 2.0) / self.img_w
        ry = (qy - bh / 2.0) / self.img_h
        self.kf[self.active_state] = list(horizont_rahmen_anpassen(
            (rx, ry, bw / self.img_w, bh / self.img_h),
            self._grad, self.img_w, self.img_h))

    def _bild_wechseln(self):
        """Zeigt das Bild der gerade bearbeiteten Seite.

        Den Winkel fuer das Ende kann man nur am letzten Bild beurteilen -
        am ersten waere es Raten. Hat die Serie nur ein Bild oder laesst
        sich das letzte nicht lesen, bleibt das erste stehen.
        """
        bild = self._bild
        if self.active_state == 'end' and self._endbild_pfad:
            if self._bild_ende is None:
                self._bild_ende = load_preview_image(self._endbild_pfad,
                                                     max_width=1800)
            if self._bild_ende is not None:
                bild = self._bild_ende
        if bild is None or bild.shape[:2] != (self.img_h, self.img_w):
            return
        self._img_item.setImage(cv2.cvtColor(bild, cv2.COLOR_BGR2RGB))

    def _gezeigtes_bild(self):
        if self.active_state == 'end' and self._bild_ende is not None:
            return self._bild_ende
        return self._bild

    def _on_radio_toggled(self):
        if self.rb_start.isChecked():
            self.active_state = 'start'
            self.roi.setPen(pg.mkPen('#ffaa00', width=3))
        else:
            self.active_state = 'end'
            self.roi.setPen(pg.mkPen('#00aaff', width=3))
        self._bild_wechseln()
        # Der Regler gehoert zur Seite, die gerade bearbeitet wird.
        self.sl_horizont.blockSignals(True)
        self.sl_horizont.setValue(int(round(self._grad * 10)))
        self.sl_horizont.blockSignals(False)
        self.btn_horizont.setStyleSheet("")
        self._horizont_anwenden()

    def _copy_start_to_end(self):
        self.kf['end'] = list(self.kf['start'])
        self._grade['end'] = self._grade['start']
        if self.active_state == 'end':
            self.sl_horizont.blockSignals(True)
            self.sl_horizont.setValue(int(round(self._grade['end'] * 10)))
            self.sl_horizont.blockSignals(False)
            self._horizont_anwenden()
        else:
            self._set_roi_from_kf(self.active_state)
        QtWidgets.QMessageBox.information(
            self, "Kopiert" if self._de else "Copied",
            "Der Start-Rahmen gilt jetzt auch für das Ende. Das Video zeigt damit "
            "einen festen 16:9 Ausschnitt ohne Bewegung." if self._de else
            "The start frame now also applies to the end. The video will show a "
            "fixed 16:9 crop without movement.")


class ResetDialog(QtWidgets.QDialog):
    """Arbeitsdateien im Bilderordner loeschen."""
    def __init__(self, target_dir, lang, parent=None):
        super().__init__(parent)
        self.target_dir = target_dir
        de = (lang == 'de')
        self.setWindowTitle("Zurücksetzen" if de else "Reset")
        self.setMinimumWidth(560)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        groups = self._scan()
        layout = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Wähle aus, was im Bilderordner gelöscht werden soll.<br>"
            "<b>Deine RAW- und JPG-Dateien werden nie angetastet.</b>" if de else
            "Choose what to delete in the image folder.<br>"
            "<b>Your RAW and JPG files are never touched.</b>")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addSpacing(8)
        self.boxes = {}
        labels = {
            'logs': ("Protokolle und Messdaten (CSV, LOG)",
                     "Logs and measurement data (CSV, LOG)"),
            'state': ("Betriebsdaten (Deflicker-Basiswerte, Kalibrierung)",
                      "Working data (deflicker base values, calibration)"),
            'output': ("Entwickelte Bilder im Ordner Purelapse/Deflickered_JPG",
                       "Developed images in the Purelapse/Deflickered_JPG folder"),
            # Generisch statt "ART"/".arp und .xmp" hart codiert, damit der
            # Text zur jeweils aktiven Engine (ART/RawTherapee/Darktable) passt.
            'sidecars': (f"Sidecars ({eng('ext')} und .xmp) - Löscht DEINE "
                         f"{eng('label').upper()}-BEARBEITUNGEN UND KEYFRAMES",
                         f"Sidecars ({eng('ext')} and .xmp) - DELETES YOUR "
                         f"{eng('label').upper()} EDITS AND KEYFRAMES"),
        }
        for key in ('logs', 'state', 'output', 'sidecars'):
            files = groups[key]
            cb = QtWidgets.QCheckBox(f"{labels[key][0 if de else 1]}   ({len(files)})")
            cb.setEnabled(bool(files))
            if key in ('logs', 'state'):
                cb.setChecked(bool(files))
            if key == 'sidecars':
                cb.setStyleSheet("color: #ff6666; font-weight: bold;")
            layout.addWidget(cb)
            self.boxes[key] = cb
        layout.addSpacing(6)
        hint = QtWidgets.QLabel(
            "Ohne Sidecars bleiben Keyframes und Bearbeitungen erhalten; es genügt dann,"
            " Pass 1 und Pass 2 erneut laufen zu lassen." if de else
            "Leaving the sidecars keeps your keyframes and edits; running pass 1 and"
            " pass 2 again is then enough.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888888; font-style: italic;")
        layout.addWidget(hint)
        btn = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok |
                                         QtWidgets.QDialogButtonBox.Cancel)
        btn.button(QtWidgets.QDialogButtonBox.Ok).setText("Löschen" if de else "Delete")
        btn.accepted.connect(self._confirm)
        btn.rejected.connect(self.reject)
        layout.addWidget(btn)
        self._groups = groups
        self._de = de
        self.deleted = 0

    def _scan(self):
        d = self.target_dir
        g = {'logs': [], 'state': [], 'output': [], 'sidecars': []}
        for name in PROTOKOLLE:
            p = pl_datei(d, name)
            if os.path.exists(p):
                g['logs'].append(p)
        for name in (DEFLICKER_DB, CALIB_DB):
            p = pl_datei(d, name)
            if os.path.exists(p):
                g['state'].append(p)
        out = zwischen_ordner(d)
        if os.path.isdir(out):
            g['output'] = sorted({p for ext in ZW_JPG + ZW_TIF
                                  for p in glob.glob(os.path.join(out, "*" + ext))})
        # Ueber ein Set gesammelt, damit .xmp (Darktable-Endung) nicht doppelt
        # gezaehlt wird, wenn eng('ext') bereits '.xmp' ist.
        sidecar_paths = set()
        for ext in ('*' + eng('ext'), '*' + eng('ext').upper(), "*.xmp", "*.XMP"):
            sidecar_paths.update(glob.glob(os.path.join(d, ext)))
        g['sidecars'] = sorted(sidecar_paths)
        return g

    def _confirm(self):
        chosen = [k for k, cb in self.boxes.items() if cb.isChecked()]
        if not chosen:
            self.reject()
            return
        n = sum(len(self._groups[k]) for k in chosen)
        if 'sidecars' in chosen:
            warn = ("Damit gehen alle vorgenommenen Bearbeitungen und alle "
                    "Keyframe-Markierungen unwiderruflich verloren.\n\n"
                    f"Insgesamt {n} Dateien löschen?" if self._de else
                    "This permanently removes every edit and all keyframe "
                    f"marks.\n\nDelete {n} files in total?")
        else:
            warn = (f"{n} Dateien löschen?" if self._de else f"Delete {n} files?")
        ok = QtWidgets.QMessageBox.warning(
            self, "Zurücksetzen" if self._de else "Reset", warn,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No)
        if ok != QtWidgets.QMessageBox.Yes:
            return
        for k in chosen:
            for p in self._groups[k]:
                try:
                    os.remove(p)
                    self.deleted += 1
                except OSError:
                    pass
        # Leer gewordene Ordner mit wegraeumen (rmdir loescht nur leere)
        for leer in (zwischen_ordner(self.target_dir), pl_ordner(self.target_dir)):
            try:
                os.rmdir(leer)
            except OSError:
                pass
        self.accept()


class CompareDialog(QtWidgets.QDialog):
    """Zwei fertige Videos gegenueberstellen."""
    def __init__(self, start_dir, lang, parent=None):
        super().__init__(parent)
        de = (lang == 'de')
        self._de = de
        self.start_dir = start_dir
        self.setWindowTitle("Vergleichsvideo" if de else "Comparison video")
        self.setMinimumWidth(640)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        lay = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Stellt zwei bereits erzeugte Videos gegenüber. Üblich ist die "
            "Rohfassung links und das bearbeitete Ergebnis rechts." if de else
            "Places two finished videos next to each other. Usually the untouched "
            "version on the left and the processed result on the right.")
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addSpacing(8)
        self.txt_a = self._row(lay, "Links (Rohfassung):" if de else "Left (untouched):")
        self.txt_b = self._row(lay, "Rechts (bearbeitet):" if de else "Right (processed):")
        lay.addSpacing(8)
        lay.addWidget(QtWidgets.QLabel("Darstellung:" if de else "Layout:"))
        self.cmb_style = QtWidgets.QComboBox()
        self.cmb_style.addItems(
            ["Nebeneinander (beide Videos vollständig)",
             "Geteiltes Bild (linke Hälfte / rechte Hälfte)",
             "Wandernde Grenze (die Grenze fährt hin und her)"] if de else
            ["Side by side (both videos in full)",
             "Split screen (left half / right half)",
             "Moving boundary (the boundary sweeps back and forth)"])
        lay.addWidget(self.cmb_style)
        # Nur fuer die wandernde Grenze: Bewegung, Dauer, Beschriftung
        self.box_wandern = QtWidgets.QWidget()
        gw = QtWidgets.QGridLayout(self.box_wandern)
        gw.setContentsMargins(0, 4, 0, 0)
        self.cmb_bewegung = QtWidgets.QComboBox()
        self.cmb_bewegung.addItems(
            ["Links \u2194 rechts", "Oben \u2195 unten", "Diagonal",
             "Kreisend (dreht sich um die Mitte)"] if de else
            ["Left \u2194 right", "Top \u2195 bottom", "Diagonal",
             "Rotating (turns around the centre)"])
        art = konfig_lesen('vergleich', 'bewegung', standard='lr')
        self.cmb_bewegung.setCurrentIndex(WANDER_ARTEN.index(art) if art in WANDER_ARTEN else 0)
        self.lbl_periode = QtWidgets.QLabel(
            "Eine Runde (hin und zurück bzw. eine Umdrehung):" if de else
            "One round (there and back, or one turn):")
        self.spn_periode = QtWidgets.QSpinBox()
        self.spn_periode.setRange(2, 60)
        try:
            self.spn_periode.setValue(int(konfig_lesen('vergleich', 'periode', standard=8)))
        except (TypeError, ValueError):
            self.spn_periode.setValue(8)
        self.spn_periode.setSuffix(" s")
        # Gemerkt wird auch eine leere Beschriftung (= keine)
        text_a = konfig_lesen('vergleich', 'text_a', standard=None)
        text_b = konfig_lesen('vergleich', 'text_b', standard=None)
        self.txt_text_a = QtWidgets.QLineEdit(
            ("Rohfassung" if de else "Untouched") if text_a is None else str(text_a))
        self.txt_text_b = QtWidgets.QLineEdit("Purelapse" if text_b is None else str(text_b))
        for feld in (self.txt_text_a, self.txt_text_b):
            feld.setMaxLength(40)
            feld.setPlaceholderText("leer: keine Beschriftung" if de else "empty: no label")
        gw.addWidget(QtWidgets.QLabel("Bewegung:" if de else "Movement:"), 0, 0)
        gw.addWidget(self.cmb_bewegung, 0, 1)
        gw.addWidget(self.lbl_periode, 1, 0)
        gw.addWidget(self.spn_periode, 1, 1)
        gw.addWidget(QtWidgets.QLabel("Beschriftung Video A (links/oben):" if de else
                                      "Label video A (left/top):"), 2, 0)
        gw.addWidget(self.txt_text_a, 2, 1)
        gw.addWidget(QtWidgets.QLabel("Beschriftung Video B (rechts/unten):" if de else
                                      "Label video B (right/bottom):"), 3, 0)
        gw.addWidget(self.txt_text_b, 3, 1)
        gw.setColumnStretch(1, 1)
        lay.addWidget(self.box_wandern)
        stil = konfig_lesen('vergleich', 'stil', standard='side')
        self.cmb_style.setCurrentIndex({'split': 1, 'wandern': 2}.get(stil, 0))
        self.cmb_style.currentIndexChanged.connect(self._stil_gewaehlt)
        self._stil_gewaehlt(self.cmb_style.currentIndex())
        hint = QtWidgets.QLabel(
            "Geteiltes Bild und wandernde Grenze setzen voraus, dass beide Videos "
            "denselben Bildausschnitt haben. Die wandernde Grenze kehrt 5 % vor dem "
            "Rand um; eine leere Beschriftung bleibt weg." if de else
            "Split screen and moving boundary require both videos to share the same "
            "framing. The moving boundary turns 5 % before the edge; an empty label "
            "is left out.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888888; font-style: italic;")
        lay.addWidget(hint)
        lay.addSpacing(8)
        self.txt_out = self._row(lay, "Ziel-Datei:" if de else "Output file:", save=True)
        btn = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok |
                                         QtWidgets.QDialogButtonBox.Cancel)
        btn.button(QtWidgets.QDialogButtonBox.Ok).setText("Erstellen" if de else "Create")
        btn.accepted.connect(self._check)
        btn.rejected.connect(self.reject)
        lay.addWidget(btn)

    def _row(self, lay, label, save=False):
        lay.addWidget(QtWidgets.QLabel(label))
        row = QtWidgets.QHBoxLayout()
        edit = QtWidgets.QLineEdit()
        edit.setReadOnly(not save)
        row.addWidget(edit, stretch=5)
        b = QtWidgets.QPushButton("...")
        b.setMaximumWidth(40)
        b.clicked.connect(lambda: self._pick(edit, save))
        row.addWidget(b, stretch=1)
        lay.addLayout(row)
        return edit

    def _pick(self, edit, save):
        flt = "Video (*.mp4 *.mov *.mkv);;" + ("Alle Dateien (*)" if self._de else "All files (*)")
        with BILDLEISTE_PAUSE.waehrend('dateiwahl'):
            if save:
                path, _ = QtWidgets.QFileDialog.getSaveFileName(
                    self, "Ziel-Datei" if self._de else "Output file",
                    os.path.join(self.start_dir, "Vergleich.mp4"), flt)
            else:
                path, _ = QtWidgets.QFileDialog.getOpenFileName(
                    self, "Video wählen" if self._de else "Select video", self.start_dir, flt)
        if path:
            edit.setText(path)
            if not self.txt_out.text():
                self.txt_out.setText(os.path.join(os.path.dirname(path), "Vergleich.mp4"))

    def _check(self):
        a, b, o = self.txt_a.text().strip(), self.txt_b.text().strip(), self.txt_out.text().strip()
        if not (os.path.isfile(a) and os.path.isfile(b)):
            QtWidgets.QMessageBox.warning(
                self, "Fehlt" if self._de else "Missing",
                "Bitte beide Videos auswählen." if self._de else "Please select both videos.")
            return
        if not o:
            QtWidgets.QMessageBox.warning(
                self, "Fehlt" if self._de else "Missing",
                "Bitte eine Ziel-Datei angeben." if self._de else "Please choose an output file.")
            return
        self.accept()

    def _stil_gewaehlt(self, idx):
        self.box_wandern.setVisible(idx == 2)

    def values(self):
        style = {1: 'split', 2: 'wandern'}.get(self.cmb_style.currentIndex(), 'side')
        return (self.txt_a.text().strip(), self.txt_b.text().strip(),
                style, self.txt_out.text().strip())

    def periode(self):
        """Sekunden fuer eine Runde (wandernde Grenze)."""
        return float(self.spn_periode.value())

    def wandern(self):
        """Einstellungen der wandernden Grenze fuer den Lauf - und gemerkt
        fuers naechste Mal."""
        art = WANDER_ARTEN[max(0, min(len(WANDER_ARTEN) - 1, self.cmb_bewegung.currentIndex()))]
        werte = {'compare_periode': self.periode(), 'compare_bewegung': art,
                 'compare_text_a': self.txt_text_a.text().strip(),
                 'compare_text_b': self.txt_text_b.text().strip()}
        konfig_setzen('vergleich', 'bewegung', art)
        konfig_setzen('vergleich', 'periode', int(self.periode()))
        konfig_setzen('vergleich', 'text_a', werte['compare_text_a'])
        konfig_setzen('vergleich', 'text_b', werte['compare_text_b'])
        return werte


class PreviewDialog(QtWidgets.QDialog):
    """Zeigt die Vorschaubilder nebeneinander mit Bildnummer."""
    def __init__(self, entries, lang, parent=None):
        super().__init__(parent)
        de = (lang == 'de')
        self.setWindowTitle("Vorschau der aktuellen Einstellungen" if de
                            else "Preview of the current settings")
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        self.resize(1100, 480)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(
            "So sehen die fertigen Videobilder aus. Ausschnitt, Belichtung und "
            "Keyframe-Look sind bereits angewendet." if de else
            "This is what the finished video frames look like. Crop, exposure and "
            "keyframe look are already applied."))
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(inner)
        for idx, path in entries:
            col = QtWidgets.QVBoxLayout()
            pic = QtWidgets.QLabel()
            pm = QtGui.QPixmap(path)
            if not pm.isNull():
                pic.setPixmap(pm.scaledToWidth(340, QtCore.Qt.SmoothTransformation))
            pic.setAlignment(QtCore.Qt.AlignCenter)
            col.addWidget(pic)
            cap = QtWidgets.QLabel(("Bild " if de else "Frame ") + str(idx + 1))
            cap.setAlignment(QtCore.Qt.AlignCenter)
            cap.setStyleSheet("color: #ffaa00; font-weight: bold;")
            col.addWidget(cap)
            row.addLayout(col)
        row.addStretch()
        scroll.setWidget(inner)
        lay.addWidget(scroll)
        btn = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btn.rejected.connect(self.reject)
        btn.accepted.connect(self.accept)
        lay.addWidget(btn)


# ==========================================================================
#  GALERIE-WORKER
# ==========================================================================
# ==========================================================================
#  ORDNERWAHL MIT VORSCHAU
#
#  Beim Oeffnen eines Bilderordners zeigt der Dialog rechts, was darin liegt:
#  Anzahl und Art der Bilder und ALLE Bilder als scrollbares Raster.
#  Geladen werden nur die Kacheln, die gerade zu sehen sind (plus eine Zeile
#  Vorlauf) - so bleibt das Durchklicken bei 50 wie bei 5000 Bildern
#  fluessig. Gelesen werden die eingebetteten Vorschaubilder der Kamera bzw.
#  JPGs in verkleinerter Aufloesung.
# ==========================================================================
ORDNER_KACHEL_B = 148      # Rasterzelle in logischen Pixeln
ORDNER_KACHEL_H = 104
ORDNER_BILD_KANTE = 280    # Vorschaubild doppelt so gross: scharf auf HiDPI


def ordner_bilder(ordner):
    """
    Die Bilder eines Ordners fuer die Ordnerwahl.
    Rueckgabe: (Liste der Bilder, Art) mit Art 'raw', 'jpg' oder None.
    RAW hat Vorrang - so arbeitet auch das Hauptfenster.
    """
    try:
        namen = sorted(os.listdir(ordner))
    except OSError:
        return [], None
    raw = [os.path.join(ordner, n) for n in namen if is_raw_file(n)]
    if raw:
        return raw, 'raw'
    jpg = [os.path.join(ordner, n) for n in namen if n.lower().endswith((".jpg", ".jpeg"))]
    return jpg, ('jpg' if jpg else None)


def raster_bereich(roll, hoehe, breite, anzahl, kachel_b=ORDNER_KACHEL_B,
                   kachel_h=ORDNER_KACHEL_H, vorlauf=1):
    """
    Welche Kacheln eines Rasters sind sichtbar?

    roll: Rollposition in Pixeln, hoehe/breite: sichtbarer Bereich.
    Rueckgabe: Liste der Indizes, die oben sichtbaren zuerst - in dieser
    Reihenfolge laedt der Hintergrundlader. Eine Zeile Vorlauf ober- und
    unterhalb, damit beim langsamen Scrollen kein Loch aufblitzt.
    """
    if anzahl <= 0 or hoehe <= 0:
        return []
    spalten = max(1, int(breite) // kachel_b)
    zeilen = (anzahl + spalten - 1) // spalten
    erste = max(0, int(roll) // kachel_h - vorlauf)
    letzte = min(zeilen - 1, (int(roll) + int(hoehe)) // kachel_h + vorlauf)
    return [i for z in range(erste, letzte + 1)
            for i in range(z * spalten, min(anzahl, (z + 1) * spalten))]


def ordner_vorschau_bild(pfad, kante=320):
    """Kleines Vorschaubild (BGR) - bei RAW das eingebettete der Kamera."""
    img = None
    try:
        if is_raw_file(pfad):
            with rawpy.imread(pfad) as raw:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        # Eingebettete Vorschauen sind meist nur 1 bis 2 MP gross
                        img = bild_dekodieren(thumb.data, cv2.IMREAD_COLOR)
                    else:
                        img = cv2.cvtColor(thumb.data, cv2.COLOR_RGB2BGR)
                except Exception:
                    # Ohne eingebettetes Bild: selbst entwickeln, halbe Groesse
                    rgb = raw.postprocess(use_camera_wb=True, half_size=True, no_auto_bright=True)
                    img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        else:
            img = bild_datei_lesen(pfad, cv2.IMREAD_REDUCED_COLOR_4)
    except Exception:
        img = None
    if img is None or img.size == 0:
        return None
    h, w = img.shape[:2]
    faktor = kante / float(max(h, w))
    if faktor < 1.0:
        img = cv2.resize(img, (max(1, int(w * faktor)), max(1, int(h * faktor))),
                         interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(img)


class OrdnerRasterLader(QtCore.QThread):
    """
    Laedt Vorschaubilder im Hintergrund, in der Reihenfolge einer
    Wunschliste, die der Dialog beim Scrollen jederzeit ersetzen kann.

    Ist die Liste leer, endet der Lader. Kommen danach neue Wuensche,
    legt der Dialog einen neuen an - wuenschen() sagt ihm, ob dieser hier
    noch annimmt. Beides geschieht unter derselben Sperre, damit kein
    Wunsch in einem gerade endenden Lader verloren geht.
    """
    bild = QtCore.pyqtSignal(int, int, object)

    def __init__(self, nummer, dateien, kante=ORDNER_BILD_KANTE):
        super().__init__()
        self.nummer = nummer
        self.dateien = list(dateien)
        self.kante = kante
        self._sperre = threading.Lock()
        self._wunsch = []
        self._nimmt_an = True
        self._abbruch = False

    def wuenschen(self, indizes):
        """Neue Wunschliste. False: dieser Lader ist schon fertig."""
        with self._sperre:
            if not self._nimmt_an:
                return False
            self._wunsch = [i for i in indizes if 0 <= i < len(self.dateien)]
            return True

    def abbrechen(self):
        with self._sperre:
            self._abbruch = True
            self._wunsch = []

    def run(self):
        while True:
            with self._sperre:
                if self._abbruch or not self._wunsch:
                    self._nimmt_an = False
                    return
                i = self._wunsch.pop(0)
            self.bild.emit(self.nummer, i, ordner_vorschau_bild(self.dateien[i], self.kante))


class OrdnerDialog(QtWidgets.QFileDialog):
    """Ordnerwahl, groesser als der Standard und mit allen Bildern als Raster."""

    def __init__(self, parent, titel, start, lang='de'):
        super().__init__(parent, titel, start)
        self._de = (lang != 'en')
        self.setFileMode(QtWidgets.QFileDialog.Directory)
        self.setOption(QtWidgets.QFileDialog.ShowDirsOnly, True)
        self.setOption(QtWidgets.QFileDialog.DontUseNativeDialog, True)
        self._nummer = 0
        self._lader = None
        self._alte_lader = []
        self._ordner = None
        self._bilder = []
        self._fertig = set()          # Kacheln, die schon ein Bild haben
        self._bau_vorschau()
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._laden)
        # Beim Scrollen kurz warten, bis die Position steht
        self._roll_timer = QtCore.QTimer(self)
        self._roll_timer.setSingleShot(True)
        self._roll_timer.setInterval(60)
        self._roll_timer.timeout.connect(self._sichtbare_laden)
        self.raster.verticalScrollBar().valueChanged.connect(lambda _w: self._roll_timer.start())
        self.currentChanged.connect(self._gewaehlt)
        self.directoryEntered.connect(self._gewaehlt)
        # Etwa die halbe Flaeche des Hauptfensters: 70 % Breite und Hoehe
        if parent is not None:
            self.resize(max(980, int(parent.width() * 0.7)),
                        max(600, int(parent.height() * 0.7)))
        self._gewaehlt(start)

    def _t(self, de, en):
        return de if self._de else en

    def _bau_vorschau(self):
        self.vorschau = QtWidgets.QFrame()
        self.vorschau.setObjectName("statuscard")
        # Platz fuer drei Spalten Kacheln samt Bildlaufleiste
        self.vorschau.setMinimumWidth(3 * ORDNER_KACHEL_B + 40)
        v = QtWidgets.QVBoxLayout(self.vorschau)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        self.lbl_v_titel = QtWidgets.QLabel(self._t("Vorschau", "Preview"))
        self.lbl_v_titel.setObjectName("statustitel")
        self.lbl_v_titel.setWordWrap(True)
        v.addWidget(self.lbl_v_titel)
        self.lbl_v_info = QtWidgets.QLabel("")
        self.lbl_v_info.setObjectName("hint")
        self.lbl_v_info.setWordWrap(True)
        v.addWidget(self.lbl_v_info)
        self.raster = QtWidgets.QListWidget()
        self.raster.setObjectName("ordnerraster")
        self.raster.setViewMode(QtWidgets.QListView.IconMode)
        self.raster.setMovement(QtWidgets.QListView.Static)
        self.raster.setResizeMode(QtWidgets.QListView.Adjust)
        self.raster.setUniformItemSizes(True)
        self.raster.setGridSize(QtCore.QSize(ORDNER_KACHEL_B, ORDNER_KACHEL_H))
        self.raster.setIconSize(QtCore.QSize(ORDNER_KACHEL_B - 8, ORDNER_KACHEL_H - 8))
        self.raster.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.raster.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.raster.verticalScrollBar().setSingleStep(ORDNER_KACHEL_H // 3)
        self.raster.setFocusPolicy(QtCore.Qt.NoFocus)
        v.addWidget(self.raster, 1)
        gitter = self.layout()
        if isinstance(gitter, QtWidgets.QGridLayout):
            gitter.addWidget(self.vorschau, 0, gitter.columnCount(), gitter.rowCount(), 1)

    def resizeEvent(self, ereignis):
        super().resizeEvent(ereignis)
        if hasattr(self, '_roll_timer'):
            self._roll_timer.start()       # breiter: mehr Spalten sichtbar

    def _gewaehlt(self, pfad):
        if pfad and os.path.isdir(pfad):
            self._ordner = pfad
            self._timer.start()

    def _anhalten(self):
        if self._lader is not None:
            self._lader.abbrechen()
            self._alte_lader.append(self._lader)
            self._lader = None
        self._alte_lader = [l for l in self._alte_lader if l.isRunning()]

    def _laden(self):
        ordner = self._ordner
        self._anhalten()
        self._nummer += 1
        self._fertig = set()
        self.raster.clear()
        bilder, art = ordner_bilder(ordner) if ordner else ([], None)
        self._bilder = bilder
        self.lbl_v_titel.setText(os.path.basename(os.path.normpath(ordner or "")) or (ordner or ""))
        if not bilder:
            unten, ganz = bilder_unten(ordner) if ordner else (0, True)
            if unten:
                wieviel = (f"{unten}" if ganz else f"mehr als {unten}")
                self.lbl_v_info.setText(self._t(
                    f"Keine Bilder in diesem Ordner - aber {wieviel} in den "
                    "Unterordnern.\nDiesen Ordner wählen und dann den Schalter "
                    "„Unterordner“ setzen.",
                    f"No images in this folder - but {wieviel} in the subfolders."
                    "\nChoose this folder and then set the “Subfolders” "
                    "switch."))
            else:
                self.lbl_v_info.setText(self._t("Keine Bilder in diesem Ordner.",
                                                "No images in this folder."))
            return
        endung = os.path.splitext(bilder[0])[1].lstrip(".").upper()
        anzahl = len(bilder)
        text = (self._t(f"{anzahl} Bilder ({endung})", f"{anzahl} images ({endung})"))
        text += "  ·  " + os.path.basename(bilder[0]) + " … " + os.path.basename(bilder[-1])
        if anzahl < 50:
            text += "\n" + self._t("Für einen Zeitraffer braucht Purelapse mindestens 50 Bilder.",
                                    "Purelapse needs at least 50 images for a timelapse.")
        self.lbl_v_info.setText(text)
        # Leere Kacheln fuer alle Bilder - die Bilder kommen beim Scrollen
        for i, pfad in enumerate(bilder):
            eintrag = QtWidgets.QListWidgetItem()
            eintrag.setToolTip(f"{i + 1}  ·  {os.path.basename(pfad)}")
            eintrag.setSizeHint(QtCore.QSize(ORDNER_KACHEL_B, ORDNER_KACHEL_H))
            self.raster.addItem(eintrag)
        self.raster.verticalScrollBar().setValue(0)
        self._sichtbare_laden()

    def _sichtbare_laden(self):
        """Laedt, was gerade zu sehen ist und noch kein Bild hat."""
        if not self._bilder:
            return
        sicht = self.raster.viewport()
        wunsch = [i for i in raster_bereich(self.raster.verticalScrollBar().value(),
                                            sicht.height(), sicht.width(), len(self._bilder))
                  if i not in self._fertig]
        if not wunsch:
            return
        if self._lader is not None and self._lader.wuenschen(wunsch):
            return
        if self._lader is not None:
            self._alte_lader.append(self._lader)
        self._lader = OrdnerRasterLader(self._nummer, self._bilder)
        self._lader.bild.connect(self._bild_da)
        self._lader.wuenschen(wunsch)
        self._lader.start()

    def _bild_da(self, nummer, index, img):
        if nummer != self._nummer or not (0 <= index < self.raster.count()):
            return
        self._fertig.add(index)
        if img is None:
            return
        h, w = img.shape[:2]
        rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        qimg = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        self.raster.item(index).setIcon(QtGui.QIcon(QtGui.QPixmap.fromImage(qimg)))

    def done(self, ergebnis):
        self._timer.stop()
        self._roll_timer.stop()
        self._anhalten()
        for l in self._alte_lader:
            l.wait(2000)
        super().done(ergebnis)

    def ordner(self):
        """Der gewaehlte Ordner nach exec_(), sonst ''."""
        wahl = self.selectedFiles()
        return wahl[0] if wahl else ""


class VorschauLader(QtCore.QThread):
    """
    Laedt das Vorschaubild einmalig im Hintergrund.

    Ein RAW zu entwickeln dauert auch in halber Aufloesung rund eine
    Sekunde. Im Hauptfaden wuerde der Dialog so lange einfrieren, noch
    bevor man den ersten Regler sieht.
    """
    fertig = QtCore.pyqtSignal(object)

    def __init__(self, pfad):
        super().__init__()
        self.pfad = pfad

    def run(self):
        try:
            bild, pegel = vorschau_basis_pegel(self.pfad)
        except Exception:
            bild, pegel = None, 0.0
        iso = 100
        try:
            iso = int(get_exif_data(self.pfad).get('iso', 100) or 100)
        except Exception:
            pass
        self.fertig.emit((bild, iso, pegel))


class ZoomBild(QtWidgets.QScrollArea):
    """
    Vorschaubild zum Hineinzoomen.

    Mausrad: zoomen, an der Stelle unter dem Mauszeiger. Ziehen mit der
    linken Maustaste: verschieben. Doppelklick: wieder das ganze Bild.
    Nimmt dieselben Aufrufe an wie das QLabel, das hier vorher stand
    (setPixmap, setText).
    """

    def __init__(self, parent=None, lang='de'):
        super().__init__(parent)
        self._pixmap = None
        self._zoom = 1.0
        self._zieh = None
        self.setWidgetResizable(False)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self._lbl = QtWidgets.QLabel()
        self._lbl.setAlignment(QtCore.Qt.AlignCenter)
        self.setWidget(self._lbl)
        self.viewport().installEventFilter(self)
        if lang == 'en':
            self.setToolTip("Mouse wheel: zoom  \u00b7  Drag: pan  "
                            "\u00b7  Double-click: whole image")
        else:
            self.setToolTip("Mausrad: zoomen  \u00b7  Ziehen: verschieben  "
                            "\u00b7  Doppelklick: ganzes Bild")

    def setText(self, text):
        self._pixmap = None
        self._lbl.setPixmap(QtGui.QPixmap())
        self._lbl.setText(text)
        self._lbl.adjustSize()

    def setPixmap(self, pixmap):
        self._pixmap = pixmap
        self._zeichnen()

    def zoom(self):
        return self._zoom

    def _passend(self):
        """Faktor, mit dem das ganze Bild gerade hineinpasst."""
        pm = self._pixmap
        if pm is None or pm.isNull() or pm.width() <= 0 or pm.height() <= 0:
            return 1.0
        vp = self.viewport()
        return min(max(1, vp.width()) / float(pm.width()),
                   max(1, vp.height()) / float(pm.height()))

    def _zeichnen(self):
        """
        Zeichnet das Bild in der aktuellen Vergroesserung.

        Zwei Vorkehrungen:

        Erstens laeuft das nie verschachtelt. Das neu gesetzte Bild
        aendert die Groesse des inneren Felds, davon haengt ab, ob
        Rollbalken erscheinen, und deren Erscheinen aendert wiederum die
        Groesse des Sichtfensters - also die Grundlage dieser Rechnung.
        An einer Stelle, an der ein Rollbalken gerade eben passt, schaukelt
        sich das endlos auf, und das Fenster steht.

        Zweitens wird nur beim Verkleinern geglaettet. Beim Hineinzoomen
        kostet das Glaetten ein Vielfaches - bei einem 1100 Pixel breiten
        Vorschaubild und achtfacher Vergroesserung sind das 20 Millionen
        Bildpunkte je Zoomschritt - und es verwischt genau das, was man
        sehen will: die einzelnen Bildpunkte.
        """
        if getattr(self, '_zeichnet', False):
            return
        pm = self._pixmap
        if pm is None or pm.isNull():
            return
        self._zeichnet = True
        try:
            f = self._passend() * self._zoom
            b = max(1, int(round(pm.width() * f)))
            h = max(1, int(round(pm.height() * f)))
            art = (QtCore.Qt.SmoothTransformation if f <= 1.0
                   else QtCore.Qt.FastTransformation)
            self._lbl.setPixmap(pm.scaled(b, h, QtCore.Qt.KeepAspectRatio, art))
            self._lbl.resize(b, h)
        finally:
            self._zeichnet = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._zeichnen()

    def zoom_setzen(self, neu, pos=None):
        """Zoomt auf 'neu' (1 = ganzes Bild); der Punkt unter 'pos' bleibt stehen."""
        neu = max(1.0, min(ZOOM_MAX, float(neu)))
        if abs(neu - self._zoom) < 1e-6:
            return
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        anteil = None
        if pos is not None and self._lbl.width() > 0 and self._lbl.height() > 0:
            p = self._lbl.mapFrom(self.viewport(), pos)
            anteil = (p.x() / float(self._lbl.width()), p.y() / float(self._lbl.height()))
        self._zoom = neu
        self._zeichnen()
        if anteil is not None:
            hb.setValue(int(anteil[0] * self._lbl.width() - pos.x()))
            vb.setValue(int(anteil[1] * self._lbl.height() - pos.y()))

    def eventFilter(self, obj, event):
        if obj is self.viewport():
            typ = event.type()
            if typ == QtCore.QEvent.Wheel:
                try:
                    delta = event.angleDelta().y()
                except Exception:
                    delta = 0
                if delta:
                    self.zoom_setzen(self._zoom * (1.25 if delta > 0 else 0.8),
                                     event.pos())
                return True
            if typ == QtCore.QEvent.MouseButtonDblClick:
                self.zoom_setzen(1.0)
                return True
            if (typ == QtCore.QEvent.MouseButtonPress
                    and event.button() == QtCore.Qt.LeftButton and self._zoom > 1.0):
                self._zieh = (event.pos(), self.horizontalScrollBar().value(),
                              self.verticalScrollBar().value())
                self.viewport().setCursor(QtCore.Qt.ClosedHandCursor)
                return True
            if typ == QtCore.QEvent.MouseMove and self._zieh is not None:
                start, h0, v0 = self._zieh
                d = event.pos() - start
                self.horizontalScrollBar().setValue(h0 - d.x())
                self.verticalScrollBar().setValue(v0 - d.y())
                return True
            if typ == QtCore.QEvent.MouseButtonRelease and self._zieh is not None:
                self._zieh = None
                self.viewport().unsetCursor()
                return True
        return super().eventFilter(obj, event)


ECHT_STIL = "font-size: 10px; font-weight: bold;"
PULS_FARBE = (241, 154, 58)       # Orange aus dem Logo
PULS_DAUER = 1.4                  # Sekunden fuer ein Auf und Ab


def unscharf_zeigen(rgb):
    """Das Bild fuer die Wartezeit: deutlich weichgezeichnet - man sieht
    die Richtung, aber auch, dass es noch nicht das fertige Bild ist."""
    h, w = rgb.shape[:2]
    sigma = max(2.0, max(h, w) / 110.0)
    return cv2.GaussianBlur(rgb, (0, 0), sigma)


# Faeden, deren Fenster schon zu ist, die aber noch einen Augenblick
# brauchen, bis die abgebrochene Engine wirklich fort ist. Hier gehalten,
# damit Python sie nicht wegraeumt, solange sie laufen (Qt stuerzte sonst ab).
NACHLAUFENDE_FAEDEN = []


def faden_nachlaufen(faden):
    """Laesst einen abgebrochenen Faden im Hintergrund zu Ende laufen."""
    if faden is None or not faden.isRunning():
        return
    if faden not in NACHLAUFENDE_FAEDEN:
        NACHLAUFENDE_FAEDEN.append(faden)
        faden.finished.connect(
            lambda f=faden: NACHLAUFENDE_FAEDEN.remove(f) if f in NACHLAUFENDE_FAEDEN else None)


class EngineVorschau(QtCore.QThread):
    """
    Laesst die Engine ein Bild mit einem bestimmten Profil entwickeln.

    Das ist die einzige Vorschau, die stimmt: dieselbe Engine, derselbe
    Aufruf und dasselbe Profil wie spaeter in Pass 2, nur kleiner
    ausgegeben. Gearbeitet wird in einem eigenen Ordner, der danach
    wieder verschwindet - die Begleitdatei des Bildes bleibt unberuehrt.
    """
    fertig = QtCore.pyqtSignal(object)

    def __init__(self, cli, bild, profil, kennung, kante=VORSCHAU_BREITE):
        super().__init__()
        self.cli = cli
        self.bild = bild
        self.profil = profil
        self.kennung = kennung
        self.kante = kante
        self._proc = None
        self._abbruch = False

    def abbrechen(self):
        """Die Regler stehen inzwischen anders - dieses Bild will keiner mehr."""
        self._abbruch = True
        prozess_beenden(self._proc)

    def run(self):
        start = time.time()
        erg = {'kennung': self.kennung, 'rgb': None, 'dauer': 0.0,
               'fehler': "", 'abgebrochen': False, 'faden': self}
        e = engine_einzelbild(self.cli, self.bild, self.profil, self.kante,
                              abbruch=lambda: self._abbruch,
                              prozess=lambda pr: setattr(self, '_proc', pr),
                              dt_ablage="darktable_vorschau")
        if e['bgr'] is not None:
            erg['rgb'] = np.ascontiguousarray(cv2.cvtColor(e['bgr'], cv2.COLOR_BGR2RGB))
        erg['fehler'], erg['abgebrochen'] = e['fehler'], e['abgebrochen']
        erg['dauer'] = time.time() - start
        self.fertig.emit(erg)


def engine_einzelbild(cli, bild, profil, kante, abbruch=None, prozess=None,
                      dt_ablage="darktable_vorschau", zeitlimit=240, pausiert=None):
    """
    Laesst die eingestellte Engine EIN Bild mit einem bestimmten Profil
    entwickeln, hoechstens 'kante' Pixel gross. Gearbeitet wird in einem
    eigenen Ordner, der danach wieder verschwindet - die Begleitdatei des
    Bildes bleibt unberuehrt. Fuer die echte Vorschau im Keyframe-Dialog
    und die Keyframes in der Bildleiste.

    abbruch()      True: das Bild will keiner mehr
    prozess(proc)  bekommt den gestarteten Prozess (zum Beenden von aussen)
    dt_ablage      eigener Konfigurationsordner fuer darktable-cli - zwei
                   gleichzeitige Aufrufe duerfen sich keine Datenbank teilen
    pausiert()     True: das Programm ist gerade angehalten - die Zeit
                   zaehlt nicht zum Zeitlimit
    Rueckgabe: {'bgr': Bild oder None, 'fehler': Text, 'abgebrochen': bool}
    """
    erg = {'bgr': None, 'fehler': "", 'abgebrochen': False}
    abbruch = abbruch or (lambda: False)
    ordner = tempfile.mkdtemp(prefix="purelapse_vorschau_")
    try:
        freigaben = ()
        if eng('kind') == 'darktable':
            slots, _q = dt_konfig_slots(1, os.path.join(cache_ordner(), dt_ablage),
                                         programm=cli)
            cmd, ziel = dt_vorschau_befehl(cli, bild, profil, ordner, kante,
                                           configdir=slots[0])
        elif eng('kind') == 'rapidraw':
            # RapidRAW gibt immer in voller Groesse aus; verkleinert wird unten
            cmd, ziel = rr_vorschau_befehl(cli, bild, profil, ordner)
            freigaben = (os.path.dirname(os.path.abspath(bild)),)
        else:
            profil_pfad = os.path.join(ordner, "vorschau" + eng('ext'))
            ziel = os.path.join(ordner, "vorschau.jpg")
            write_arp_dict_ini(profil_pfad, vorschau_profil(profil, kante))
            cmd = vorschau_befehl(cli, bild, profil_pfad, ziel)
        proc = subprocess.Popen(engine_befehl(cmd, freigaben=freigaben),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **OHNE_FENSTER)
        if prozess:
            prozess(proc)
        if abbruch():
            prozess_beenden(proc)
        gelaufen, zuletzt = 0.0, time.monotonic()
        while True:
            try:
                ausgabe, _ = proc.communicate(timeout=1.0 if pausiert else zeitlimit)
                break
            except subprocess.TimeoutExpired:
                jetzt = time.monotonic()
                if not (pausiert and pausiert()):
                    gelaufen += jetzt - zuletzt
                zuletzt = jetzt
                if pausiert is None or gelaufen > zeitlimit:
                    prozess_beenden(proc)
                    ausgabe, _ = proc.communicate()
                    erg['fehler'] = "Zeitueberschreitung"
                    break
        if abbruch():
            erg['abgebrochen'] = True
        elif os.path.exists(ziel):
            roh = bild_datei_lesen(ziel, cv2.IMREAD_COLOR)
            if roh is not None:
                h, w = roh.shape[:2]
                f = float(kante) / max(h, w)
                if f < 1.0:
                    roh = cv2.resize(roh, (max(1, int(round(w * f))), max(1, int(round(h * f)))),
                                     interpolation=cv2.INTER_AREA)
                erg['bgr'] = roh
        if erg['bgr'] is None and not erg['abgebrochen'] and not erg['fehler']:
            zeilen = [z.strip() for z in
                      (ausgabe or b"").decode("utf-8", "ignore").splitlines()
                      if z.strip()]
            erg['fehler'] = zeilen[-1][:200] if zeilen else "kein Bild erhalten"
    except Exception as e:
        erg['fehler'] = str(e)[:200]
    finally:
        # Nach einem Abbruch kann die Engine noch einen Augenblick an
        # ihren Dateien haengen - dann kurz warten und nachfassen.
        for _ in range(20):
            shutil.rmtree(ordner, ignore_errors=True)
            if not os.path.exists(ordner):
                break
            time.sleep(0.05)
    return erg


class BahnBildLader(QtCore.QThread):
    """
    Laedt die Vorschaubilder fuer die Ansicht "Maskenbahn" im Hintergrund:
    die Wunschliste (zuerst das gezeigte Bild, dann die naechsten in
    Abspielrichtung) kann der Dialog jederzeit ersetzen. Der Faden endet,
    wenn die Liste leer ist.
    """
    bild = QtCore.pyqtSignal(int, QtGui.QImage)

    def __init__(self, dateien, kante=1280):
        super().__init__()
        self.dateien = list(dateien)
        self.kante = kante
        self._sperre = threading.Lock()
        self._wunsch = []
        self._abort = False

    def wuensche(self, nummern):
        with self._sperre:
            self._wunsch = [n for n in nummern if 0 <= n < len(self.dateien)]

    def _naechster(self):
        with self._sperre:
            return self._wunsch.pop(0) if self._wunsch else None

    def run(self):
        while not self._abort:
            n = self._naechster()
            if n is None:
                return
            img = ordner_vorschau_bild(self.dateien[n], self.kante)
            if img is None or self._abort:
                continue
            rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            h, w = rgb.shape[:2]
            qimg = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
            self.bild.emit(n, qimg)


class MaskenBahnFlaeche(QtWidgets.QWidget):
    """Zeichenflaeche: Vorschaubild, darueber Bahn, Keyframe-Lagen und die
    Umrisse der Masken im gezeigten Bild."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hintergrund = None
        self.spuren = {}          # Schluessel -> {'spur': [...], 'keyframes': [...]}
        self.umrisse = []         # [(Name, [Linien], Keyframe?)]
        self.setMinimumSize(640, 400)

    def _bildrahmen(self):
        """Wo das Bild in der Flaeche steht (Seitenverhaeltnis bleibt)."""
        bw, bh = self.width(), self.height()
        if self.hintergrund is not None and not self.hintergrund.isNull():
            iw, ih = self.hintergrund.width(), self.hintergrund.height()
        else:
            iw, ih = 3, 2
        f = min(bw / float(iw), bh / float(ih))
        w, h = iw * f, ih * f
        return QtCore.QRectF((bw - w) / 2.0, (bh - h) / 2.0, w, h)

    def paintEvent(self, _e):
        maler = QtGui.QPainter(self)
        maler.setRenderHint(QtGui.QPainter.Antialiasing, True)
        maler.fillRect(self.rect(), QtGui.QColor(18, 18, 20))
        r = self._bildrahmen()
        if self.hintergrund is not None and not self.hintergrund.isNull():
            maler.drawImage(r, self.hintergrund)
        punkt = lambda u, v: QtCore.QPointF(r.x() + u * r.width(), r.y() + v * r.height())
        maler.setClipRect(r)
        # Bahnen: duenn, hell, halb durchsichtig; Keyframe-Lagen als Punkte
        for daten in self.spuren.values():
            stift = QtGui.QPen(QtGui.QColor(255, 255, 255, 150), 1.5)
            stift.setStyle(QtCore.Qt.DashLine)
            maler.setPen(stift)
            pkt = [punkt(u, v) for _b, (u, v) in daten['spur']]
            for a, b in zip(pkt, pkt[1:]):
                maler.drawLine(a, b)
            maler.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 200), 1.0))
            maler.setBrush(QtGui.QColor(*PULS_FARBE))
            for _b, (u, v) in daten['keyframes']:
                maler.drawEllipse(punkt(u, v), 5.0, 5.0)
        maler.setBrush(QtCore.Qt.NoBrush)
        for name, linien, kf in self.umrisse:
            farbe = QtGui.QColor(*PULS_FARBE)
            for breite, f in ((4.0, QtGui.QColor(0, 0, 0, 160)), (2.0, farbe)):
                maler.setPen(QtGui.QPen(f, breite))
                for linie in linien:
                    pkt = [punkt(u, v) for u, v in linie]
                    for a, b in zip(pkt, pkt[1:]):
                        maler.drawLine(a, b)
            if linien and linien[0]:
                u = sum(p[0] for p in linien[0]) / len(linien[0])
                v = sum(p[1] for p in linien[0]) / len(linien[0])
                maler.setPen(QtGui.QColor(255, 255, 255))
                maler.drawText(punkt(u, v) + QtCore.QPointF(8, -8), name + (" ★" if kf else ""))
        maler.end()


class MaskenBahnDialog(QtWidgets.QDialog):
    """
    Maskenbahn ansehen: zeigt vor Pass 2, wie die gefuehrten Masken ueber
    die Bilder wandern - Vorschaubild, Bahn, Keyframe-Lagen, Umriss im
    gezeigten Bild. Spulen mit dem Schieberegler oder den Pfeiltasten,
    Abspielen als kleiner Film, gerade/Bogen direkt umschaltbar. Gezeichnet
    werden nur Umrisse auf den Kamera-Vorschaubildern; entwickelt wird
    nichts.
    """
    TEMPI = (6, 12, 25)

    def __init__(self, parent, dateien, modus='bogen', lang='de'):
        super().__init__(parent)
        self._de = (lang != 'en')
        self.dateien = list(dateien)
        self.kf_idx = [i for i, f in enumerate(self.dateien) if check_is_keyframe(sidecar(f))]
        self.keyframes = [(i, strip_rank(read_arp_dict(sidecar(self.dateien[i]))))
                          for i in self.kf_idx]
        self.masse = bild_masse(self.dateien[0]) if self.dateien else None
        self.nummer = self.kf_idx[0] if self.kf_idx else 0
        self._bilder = {}            # Nummer -> QImage (die letzten paar)
        self._lader = None
        self._richtung = 1
        self.setWindowTitle(self._t("Maskenbahn ansehen", "View mask path"))
        self.resize(1100, 820)
        lay = QtWidgets.QVBoxLayout(self)
        kopf = QtWidgets.QHBoxLayout()
        kopf.addWidget(QtWidgets.QLabel(self._t("Führung:", "Guiding:")))
        self.cmb_modus = QtWidgets.QComboBox()
        self.cmb_modus.addItems([self._t("Gerade (ab 2 Keyframes)", "Straight (from 2 keyframes)"),
                                 self._t("Im Bogen (ab 3 Keyframes)", "Along an arc (from 3 keyframes)")])
        self.cmb_modus.setCurrentIndex(0 if modus == 'gerade' else 1)
        self.cmb_modus.currentIndexChanged.connect(self._planen)
        kopf.addWidget(self.cmb_modus)
        kopf.addStretch(1)
        self.lbl_bild = QtWidgets.QLabel()
        kopf.addWidget(self.lbl_bild)
        lay.addLayout(kopf)
        self.flaeche = MaskenBahnFlaeche(self)
        lay.addWidget(self.flaeche, 1)
        # Schieberegler zum Spulen ueber alle Bilder
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, max(0, len(self.dateien) - 1))
        self.slider.setValue(self.nummer)
        self.slider.valueChanged.connect(self.zeigen)
        lay.addWidget(self.slider)
        knoepfe = QtWidgets.QHBoxLayout()
        self.btn_kf_zurueck = QtWidgets.QPushButton(self._t("◆◀ Keyframe", "◆◀ keyframe"))
        self.btn_zurueck = QtWidgets.QPushButton("◀")
        self.btn_play = QtWidgets.QPushButton(self._t("▶ Abspielen", "▶ Play"))
        self.btn_vor = QtWidgets.QPushButton("▶")
        self.btn_kf_vor = QtWidgets.QPushButton(self._t("Keyframe ▶◆", "keyframe ▶◆"))
        self.btn_kf_zurueck.clicked.connect(lambda: self._keyframe(-1))
        self.btn_zurueck.clicked.connect(lambda: self.zeigen(self.nummer - 1))
        self.btn_play.clicked.connect(self._abspielen)
        self.btn_vor.clicked.connect(lambda: self.zeigen(self.nummer + 1))
        self.btn_kf_vor.clicked.connect(lambda: self._keyframe(1))
        for b in (self.btn_kf_zurueck, self.btn_zurueck, self.btn_play, self.btn_vor, self.btn_kf_vor):
            knoepfe.addWidget(b)
        knoepfe.addStretch(1)
        knoepfe.addWidget(QtWidgets.QLabel(self._t("Tempo:", "Speed:")))
        self.cmb_tempo = QtWidgets.QComboBox()
        self.cmb_tempo.addItems([f"{t} " + self._t("Bilder/s", "frames/s") for t in self.TEMPI])
        self.cmb_tempo.setCurrentIndex(1)
        self.cmb_tempo.currentIndexChanged.connect(self._tempo)
        knoepfe.addWidget(self.cmb_tempo)
        lay.addLayout(knoepfe)
        self.lbl_masken = QtWidgets.QLabel()
        self.lbl_masken.setWordWrap(True)
        lay.addWidget(self.lbl_masken)
        hinweis = QtWidgets.QLabel(self._t(
            "Gezeigt werden die Umrisse auf den Vorschaubildern der Kamera – ungefähr, ohne "
            "weiche Kanten. Die Wirkung der Maske siehst du nach Pass 2. Spulen: Schieberegler "
            "oder Pfeiltasten (mit Bild auf/ab von Keyframe zu Keyframe).",
            "The outlines are drawn on the camera's preview images – approximately, without "
            "feathering. You see the mask's effect after pass 2. Scrub: slider or arrow keys "
            "(page up/down jumps from keyframe to keyframe)."))
        hinweis.setWordWrap(True)
        hinweis.setStyleSheet("color: #888888; font-style: italic;")
        lay.addWidget(hinweis)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._schritt)
        self._tempo()
        self._planen()

    def _t(self, de, en):
        return de if self._de else en

    def modus(self):
        return 'gerade' if self.cmb_modus.currentIndex() == 0 else 'bogen'

    def _planen(self, *_):
        self.plan = masken_planen(self.keyframes, self.modus(), self.masse)
        self.flaeche.spuren = maskenbahn_spur(self.plan, self.masse,
                                              schritt=max(1, len(self.dateien) // 400))
        zeilen = []
        for z in self.plan['bericht']:
            if z['gefuehrt']:
                zeilen.append(self._t(f"✓ „{z['name']}“: {z['keyframes']} Keyframes",
                                      f"✓ “{z['name']}”: {z['keyframes']} keyframes"))
            else:
                zeilen.append(self._t(
                    f"– „{z['name']}“: nur {z['keyframes']} Keyframe(s) hintereinander – nicht geführt",
                    f"– “{z['name']}”: only {z['keyframes']} consecutive keyframe(s) – not guided"))
        if not zeilen:
            zeilen.append(self._t("In den Keyframes steht keine Formmaske, die sich führen lässt.",
                                  "The keyframes contain no shape mask that can be guided."))
        self.lbl_masken.setText("   ".join(zeilen))
        self.zeigen(self.nummer)

    def zeigen(self, nummer):
        """Bild 'nummer' zeigen: Umrisse sofort, das Vorschaubild sobald geladen."""
        if not self.dateien:
            return
        nummer = max(0, min(len(self.dateien) - 1, int(nummer)))
        self.nummer = nummer
        if self.slider.value() != nummer:
            self.slider.blockSignals(True)
            self.slider.setValue(nummer)
            self.slider.blockSignals(False)
        self.flaeche.umrisse = [(name, masken_umriss(form, self.masse), kf)
                                for _k, name, form, kf in
                                maskenbahn_bild(self.plan, self.keyframes, nummer, self.masse)]
        stern = " ★" if nummer in self.kf_idx else ""
        self.lbl_bild.setText(self._t(
            f"Bild {nummer + 1} von {len(self.dateien)} – {os.path.basename(self.dateien[nummer])}{stern}",
            f"Frame {nummer + 1} of {len(self.dateien)} – {os.path.basename(self.dateien[nummer])}{stern}"))
        if nummer in self._bilder:
            self.flaeche.hintergrund = self._bilder[nummer]
        self._laden()
        self.flaeche.update()

    def _laden(self):
        vorne = [self.nummer + self._richtung * k for k in range(0, 10)]
        fehlt = [n for n in vorne if 0 <= n < len(self.dateien) and n not in self._bilder]
        if not fehlt:
            return
        if self._lader is None:
            self._lader = BahnBildLader(self.dateien)
            self._lader.bild.connect(self._geladen)
        self._lader.wuensche(fehlt)
        if not self._lader.isRunning():
            self._lader.start()

    def _geladen(self, nummer, qimg):
        self._bilder[nummer] = qimg
        while len(self._bilder) > 60:
            weit = max(self._bilder, key=lambda n: abs(n - self.nummer))
            del self._bilder[weit]
        if nummer == self.nummer or self.flaeche.hintergrund is None:
            self.flaeche.hintergrund = qimg
            self.flaeche.update()

    def _keyframe(self, richtung):
        ziele = [i for i in self.kf_idx if (i - self.nummer) * richtung > 0]
        if ziele:
            self.zeigen(min(ziele, key=lambda i: abs(i - self.nummer)))

    def _tempo(self, *_):
        tempo = self.TEMPI[max(0, min(len(self.TEMPI) - 1, self.cmb_tempo.currentIndex()))]
        self.timer.setInterval(int(1000 / tempo))

    def _abspielen(self):
        if self.timer.isActive():
            self.timer.stop()
            self.btn_play.setText(self._t("▶ Abspielen", "▶ Play"))
            return
        if self.nummer >= len(self.dateien) - 1:
            self.zeigen(0)
        self._richtung = 1
        self.timer.start()
        self.btn_play.setText(self._t("⏸ Anhalten", "⏸ Pause"))

    def _schritt(self):
        if self.nummer >= len(self.dateien) - 1:
            self._abspielen()
            return
        self.zeigen(self.nummer + 1)

    def keyPressEvent(self, e):
        k = e.key()
        if k == QtCore.Qt.Key_Right:
            self._richtung = 1
            self.zeigen(self.nummer + 1)
        elif k == QtCore.Qt.Key_Left:
            self._richtung = -1
            self.zeigen(self.nummer - 1)
        elif k == QtCore.Qt.Key_PageDown:
            self._keyframe(1)
        elif k == QtCore.Qt.Key_PageUp:
            self._keyframe(-1)
        elif k == QtCore.Qt.Key_Space:
            self._abspielen()
        else:
            super().keyPressEvent(e)

    def _beenden(self):
        self.timer.stop()
        if self._lader is not None:
            self._lader._abort = True
            faden_nachlaufen(self._lader)

    def closeEvent(self, e):
        self._beenden()
        super().closeEvent(e)

    def reject(self):
        self._beenden()
        super().reject()


class QuickLookDialog(QtWidgets.QDialog):
    """
    Schnelleinstellungen fuer ein Keyframe-Bild, ohne ART oder
    RawTherapee zu oeffnen.

    Geschrieben wird in das Sidecar des Bildes. Die vorhandene
    Keyframe-Interpolation traegt die Werte danach auf die Nachbarbilder
    weiter - diese Funktion muss dafuer selbst nichts tun.

    Zwei Entwurfsentscheidungen, die man im Dialog sieht:

    Jeder Regler hat ein eigenes Haekchen. Ohne Haekchen wird der Wert im
    Profil nicht angefasst. Sonst wuerde das Oeffnen und Schliessen des
    Dialogs eine in ART gemachte Bearbeitung mit Neutralwerten
    ueberschreiben.

    Regler, deren Sektion im Profil fehlt, werden gesperrt und nicht
    stillschweigend geschrieben. Ein Schluessel, den die Engine nicht
    kennt, wuerde beim Entwickeln ohne Fehlermeldung verfallen.
    """

    def __init__(self, parent, bildname, profil, lang='de', bild_pfad=None,
                 andere=None, cli_pfad=None, sternspuren=None, reihe=None):
        super().__init__(parent)
        self.lang = lang
        # Star Trails: gilt fuer den Ordner, gesetzt an Keyframes
        self._stamm = datei_stamm(bildname)
        self._reihe = list(reihe or [])
        self._spuren = sternspuren_normal(sternspuren) or {}
        # Echte Vorschau: die Engine entwickelt selbst. Geht nur mit einem
        # RAW, einem auffindbaren Programm und einem INI-Profil.
        self._profil0 = {sec: dict(par) for sec, par in (profil or {}).items()}
        self._cli = None
        if (engine_vorhanden(cli_pfad) and eng('kind') in ('ini', 'darktable', 'rapidraw')
                and bild_pfad and is_raw_file(bild_pfad)
                and profile_is_complete(profil)):
            self._cli = cli_pfad
        self._echt_merker = {}       # Kennung -> Bild der Engine
        self._echt_fehlschlag = set()
        self._echt_faden = None      # laeuft gerade
        self._echt_alle = []         # alle je gestarteten, bis zum Schliessen
        self._echt_bild = None       # zuletzt gezeigtes Bild der Engine
        self._echt_zustand = None    # die Einstellungen dazu
        self._echt_lin = None        # dasselbe, linear und in Anzeigegroesse
        self._gezeigt_echt = False
        self._pegel = 1.0
        self._zu = False
        self._de = (lang != 'en')
        self.bild_pfad = bild_pfad
        self._basis_voll = None     # Vorschaubild in voller Ladegroesse
        self._basis = None          # auf die Anzeigebreite gebracht
        self._anzeige_breite = 0
        self._iso = 100
        self._lader = None
        # [(Bildnummer, Name, Sidecar-Pfad), ...] - die Nummer steht in der
        # Auswahlliste vorn, damit man den Keyframe in der Bildleiste
        # wiederfindet. Dateinamen aus der Kamera unterscheiden sich oft
        # erst in den letzten Ziffern.
        self._andere = list(andere or [])
        self.setWindowTitle(self._t(f"Schnelleinstellungen - {bildname}",
                                    f"Quick settings - {bildname}"))
        self.setMinimumWidth(620)
        self.setSizeGripEnabled(True)
        # Groesser starten, damit man auf dem Bild etwas erkennt; das
        # Fenster laesst sich darueber hinaus ziehen, die Vorschau waechst
        # bis zur geladenen Aufloesung mit.
        self.resize(940, 860)
        self.regler = {}          # id -> (QCheckBox, QSlider, QLabel, def)
        self._ursprung = {}       # id -> (Reglerstellung, Haken) beim Oeffnen
        self._knoepfe = {}        # id -> (-, +, neutral) neben dem Schieber
        vorhanden, fehlend = quick_available(profil)
        werte = quick_read(profil)
        # Steht der Weissabgleich auf "Kamera", ist die Temperatur in der
        # Datei nur ein Platzhalter (RawTherapee schreibt dort immer 6504).
        # Den als eigenen Weissabgleich zu uebernehmen, faerbte ein
        # Kunstlichtbild tieforange. Ausgangswert ist dann die Temperatur,
        # die die Kamera eingestellt hatte - aus dem RAW berechnet.
        self._wb_eigen = ((profil or {}).get('White Balance', {}).get('Setting')
                          == eng('wb_custom'))
        self._wb_geschaetzt = None
        if not self._wb_eigen and 'wb_temp' in werte:
            self._wb_geschaetzt = kamera_temperatur(self.bild_pfad)
            if self._wb_geschaetzt:
                werte['wb_temp'] = float(self._wb_geschaetzt)
            werte['wb_green'] = 1.0

        aussen = QtWidgets.QVBoxLayout(self)
        kopf = QtWidgets.QLabel(self._t(
            f"Die Werte gehen in das {eng('ext')}-Profil dieses Keyframes. "
            f"{eng('label')} entwickelt danach damit, und die Keyframe-"
            "Interpolation trägt sie weich auf die Nachbarbilder weiter.\n"
            "Die Belichtung bleibt ausgenommen - die gehört dem Deflicker.",
            f"The values go into this keyframe's {eng('ext')} profile. "
            f"{eng('label')} then develops with them, and keyframe "
            "interpolation carries them smoothly to the neighbouring "
            "frames.\nExposure is left out - that belongs to the "
            "deflicker."))
        kopf.setWordWrap(True)
        aussen.addWidget(kopf)

        # ---- Vorschau -------------------------------------------------
        self.lbl_vorschau = ZoomBild(lang=self.lang)
        self.lbl_vorschau.setAlignment(QtCore.Qt.AlignCenter)
        self.lbl_vorschau.setMinimumHeight(260)
        self.lbl_vorschau.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                        QtWidgets.QSizePolicy.Expanding)
        self.lbl_vorschau.setText(self._t("Vorschau wird geladen…",
                                          "Loading preview…"))
        # Bild und Histogramm nebeneinander: das Bild bekommt die ganze
        # Hoehe, das Histogramm steht rechts oben daneben.
        zeile_bild = QtWidgets.QHBoxLayout()
        zeile_bild.setSpacing(10)
        zeile_bild.addWidget(self.lbl_vorschau, stretch=1)
        spalte_hist = QtWidgets.QVBoxLayout()
        spalte_hist.setSpacing(4)
        aussen.addLayout(zeile_bild, stretch=1)
        self.lbl_histogramm = QtWidgets.QLabel()
        self.lbl_histogramm.setAlignment(QtCore.Qt.AlignCenter)
        self.lbl_histogramm.setFixedHeight(HISTOGRAMM_HOEHE)
        self.lbl_histogramm.setToolTip(self._t(
            "Verteilung von Rot, Grün und Blau im Vorschaubild.\n"
            "Ein blauer Streifen links heißt: Tiefen laufen zu.\n"
            "Ein roter Streifen rechts heißt: Lichter brennen aus.",
            "Distribution of red, green and blue in the preview.\n"
            "A blue bar on the left means shadows are being crushed.\n"
            "A red bar on the right means highlights are blowing out."))
        self.lbl_histogramm.setFixedWidth(HISTOGRAMM_BREITE)
        spalte_hist.addWidget(self.lbl_histogramm)
        spalte_hist.addStretch()
        zeile_bild.addLayout(spalte_hist)
        # Groesse der Anzeige nachfuehren, wenn das Fenster gezogen wird.
        self._groesse_timer = QtCore.QTimer(self)
        self._groesse_timer.setSingleShot(True)
        self._groesse_timer.setInterval(90)
        self._groesse_timer.timeout.connect(self._vorschau_neu_skalieren)
        zeile_v = QtWidgets.QHBoxLayout()
        self.chk_vorher = QtWidgets.QCheckBox(self._t("Vorher zeigen",
                                                      "Show before"))
        self.chk_vorher.setToolTip(self._t(
            "Zeigt das Bild ohne die hier gesetzten Werte, zum Vergleich.",
            "Shows the image without the values set here, for comparison."))
        self.chk_vorher.toggled.connect(self._vorschau_anfordern)
        zeile_v.addWidget(self.chk_vorher)
        self.chk_echt = QtWidgets.QCheckBox(self._t(
            f"Echte Vorschau ({eng('label')})",
            f"True preview ({eng('label')})"))
        self.chk_echt.setChecked(self._cli is not None)
        self.chk_echt.setEnabled(self._cli is not None)
        self.chk_echt.setToolTip(self._t(
            f"{eng('label')} entwickelt das Bild selbst, mit genau dem "
            "Profil, das beim Speichern geschrieben wird. Die Vorschau "
            "zeigt damit, was Pass 2 aus diesem Bild macht - auch Schärfe "
            "und Entrauschen.\n\n"
            "Das dauert je Änderung ein paar Sekunden. Während man einen "
            "Regler bewegt, steht kurz eine Näherung da; sobald der Regler "
            "ruht, kommt das echte Bild.\n\n"
            "Ohne Häkchen bleibt es bei der Näherung."
            + ("" if self._cli else
               f"\n\nNicht verfügbar: der Pfad zu {eng('bin')} fehlt, "
               "oder das Bild ist kein RAW."),
            f"{eng('label')} develops the image itself, with exactly the "
            "profile that is written on saving. The preview therefore "
            "shows what pass 2 makes of this frame - sharpening and "
            "denoising included.\n\n"
            "This takes a few seconds per change. While a slider moves an "
            "approximation is shown; once it rests the true image "
            "follows.\n\nWithout the tick the approximation stays."
            + ("" if self._cli else
               f"\n\nNot available: the path to {eng('bin')} is missing, "
               "or the image is not a RAW file.")))
        self.chk_echt.toggled.connect(self._vorschau_anfordern)
        zeile_v.addWidget(self.chk_echt)
        self.lbl_echt = QtWidgets.QLabel("")
        self.lbl_echt.setStyleSheet(ECHT_STIL)
        zeile_v.addWidget(self.lbl_echt)
        zeile_v.addStretch()
        # Solange die Engine rechnet, pulsiert der Hinweis sanft in Orange
        # (kein Blinken: die Deckkraft schwingt weich auf und ab)
        self._puls_timer = QtCore.QTimer(self)
        self._puls_timer.setInterval(40)
        self._puls_timer.timeout.connect(self._puls_schritt)
        self._puls_start = 0.0
        self._unscharf = False
        self._echt_timer = QtCore.QTimer(self)
        self._echt_timer.setSingleShot(True)
        self._echt_timer.setInterval(ECHT_WARTEZEIT_MS)
        self._echt_timer.timeout.connect(self._echt_starten)
        self.lbl_vorschau_hinweis = QtWidgets.QLabel(self._t(
            "Näherung: Weißabgleich, Helligkeit, Kontrast, Sättigung. "
            "Schärfe und Entrauschen zeigt sie nicht. Das endgültige "
            f"Aussehen bestimmt {eng('label')}."
            if self._cli is None else
            f"Das Bild entwickelt {eng('label')} selbst - so sieht es "
            "nach Pass 2 aus. Beim Schieben steht kurz eine Näherung da.",
            "Approximation: white balance, brightness, contrast, "
            "saturation. Sharpening and denoising are not shown. "
            f"{eng('label')} decides the final look."
            if self._cli is None else
            f"{eng('label')} develops the image itself - this is how it "
            "looks after pass 2. While sliding, an approximation is shown "
            "briefly."))
        self.lbl_vorschau_hinweis.setWordWrap(True)
        self.lbl_vorschau_hinweis.setStyleSheet("font-size: 10px;")
        zeile_v.addWidget(self.lbl_vorschau_hinweis, stretch=1)
        aussen.addLayout(zeile_v)

        # Neuzeichnen gebuendelt: beim Ziehen eines Reglers kommen viele
        # Ereignisse kurz hintereinander.
        self._v_timer = QtCore.QTimer(self)
        self._v_timer.setSingleShot(True)
        self._v_timer.setInterval(40)
        self._v_timer.timeout.connect(self._vorschau_zeichnen)

        # ---- Lichter-Rekonstruktion -----------------------------------
        self.cmb_hl = None
        self._hl_verfuegbar = hl_verfuegbar(profil)
        if self._hl_verfuegbar:
            zeile_hl = QtWidgets.QHBoxLayout()
            self.chk_hl = QtWidgets.QCheckBox(
                self._t("Lichter rekonstruieren", "Reconstruct highlights"))
            zeile_hl.addWidget(self.chk_hl)
            self.cmb_hl = QtWidgets.QComboBox()
            for schluessel, name_de, name_en, erkl_de, erkl_en in hl_optionen():
                if schluessel == "Off":
                    continue
                name = self._t(name_de, name_en)
                erklaerung = self._t(erkl_de, erkl_en)
                if schluessel == hl_empfohlen():
                    name += self._t(" (empfohlen)", " (recommended)")
                self.cmb_hl.addItem(name, schluessel)
                self.cmb_hl.setItemData(self.cmb_hl.count() - 1,
                                        f"{name}: {erklaerung}",
                                        QtCore.Qt.ToolTipRole)
            jetzt = hl_lesen(profil)
            if jetzt != "Off":
                idx = self.cmb_hl.findData(jetzt)
                if idx >= 0:
                    self.cmb_hl.setCurrentIndex(idx)
                self.chk_hl.setChecked(True)
            else:
                idx = self.cmb_hl.findData(hl_empfohlen())
                if idx >= 0:
                    self.cmb_hl.setCurrentIndex(idx)
            hinweis_hl = self._t(
                "Gegen ausgebrannte Lichter, die farbig statt weiß werden "
                "- der rosa Sonnenball.\n\n"
                "Grund: im Kern der Sonne steht Grün zuerst am Anschlag, "
                "und die Faktoren des Weißabgleichs heben Rot und Blau "
                "danach weiter an. Eine negative Belichtung hilft dagegen "
                "nicht, sie macht den Fleck nur dunkler.\n\n"
                "Die Rekonstruktion schätzt den fehlenden Kanal aus der "
                "Umgebung.",
                "Against blown highlights that turn coloured instead of "
                "white - the pink sun.\n\nReason: in the sun's core green "
                "saturates first, and the white balance factors then lift "
                "red and blue further. Negative exposure does not help, it "
                "only makes the patch darker.\n\nReconstruction estimates "
                "the missing channel from its surroundings.")
            self.chk_hl.setToolTip(hinweis_hl)
            self.cmb_hl.setToolTip(hinweis_hl)
            self.chk_hl.toggled.connect(self.cmb_hl.setEnabled)
            self.cmb_hl.setEnabled(self.chk_hl.isChecked())
            self.chk_hl.toggled.connect(self._vorschau_anfordern)
            self.cmb_hl.currentIndexChanged.connect(self._vorschau_anfordern)
            zeile_hl.addWidget(self.cmb_hl, stretch=1)
            self.lbl_hl_warnung = QtWidgets.QLabel()
            self.lbl_hl_warnung.setWordWrap(True)
            self.lbl_hl_warnung.setVisible(False)
            zeile_hl.addWidget(self.lbl_hl_warnung, stretch=2)
            aussen.addLayout(zeile_hl)
            self._hl_ursprung = (self.chk_hl.isChecked(),
                                 self.cmb_hl.currentIndex())

        if self._andere:
            zeile_u = QtWidgets.QHBoxLayout()
            zeile_u.addWidget(QtWidgets.QLabel(
                self._t("Von anderem Keyframe übernehmen:",
                        "Copy from another keyframe:")))
            self.cmb_uebernehmen = QtWidgets.QComboBox()
            self.cmb_uebernehmen.addItem(self._t("— auswählen —",
                                                 "— choose —"))
            for nummer, name, _pfad in self._andere:
                self.cmb_uebernehmen.addItem(f"{nummer} · {name}")
            self.cmb_uebernehmen.setToolTip(self._t(
                "Liest die Schnelleinstellungen aus dem Profil eines "
                "anderen Keyframes und setzt sie hier ein.\n\n"
                "Gespeichert wird dadurch nichts - das Ergebnis steht "
                "sofort in der Vorschau, und \u201eZurücksetzen\u201c "
                "nimmt es wieder zurück.",
                "Reads the quick settings from another keyframe's profile "
                "and applies them here.\n\nNothing is saved by this - the "
                "result appears in the preview straight away, and "
                "\u201cReset\u201d undoes it."))
            self.cmb_uebernehmen.currentIndexChanged.connect(self._uebernehmen)
            zeile_u.addWidget(self.cmb_uebernehmen, stretch=1)
            aussen.addLayout(zeile_u)

        gitter = QtWidgets.QGridLayout()
        gitter.setColumnStretch(2, 1)   # der Schieber bekommt den Platz
        gitter.setHorizontalSpacing(4)
        zeile = 0
        for d in vorhanden:
            chk = QtWidgets.QCheckBox(self._t(d['de'], d['en']))
            # Vorangekreuzt nur, wo das Profil schon vom Neutralwert
            # abweicht - dort ist bereits etwas eingestellt.
            abweichung = abs(werte[d['id']] - float(d['neutral']))
            toleranz = max(1e-6, abs(float(d['neutral'])) * 1e-6, 10 ** -(d['dezimal'] + 1))
            if d['id'] in ('wb_temp', 'wb_green'):
                # Weissabgleich: angehakt nur, wenn das Profil wirklich einen
                # eigenen hat - nicht, weil der Platzhalter von 5500 abweicht.
                chk.setChecked(self._wb_eigen)
            else:
                chk.setChecked(abweichung > toleranz)
            schl = ", ".join([d['key']] + [k for k, _f in d.get('mehr', ())])
            tipp_de = (f"Schreibt [{d['sec']}] {schl} in das Profil.\n"
                       "Ohne Häkchen bleibt der vorhandene Wert unberührt.")
            tipp_en = (f"Writes [{d['sec']}] {schl} into the profile.\n"
                       "Without the tick the existing value stays untouched.")
            if d['id'] == 'wb_temp' and not self._wb_eigen:
                if self._wb_geschaetzt:
                    tipp_de += (f"\n\nIm Profil steht der Weißabgleich der Kamera. "
                                f"Ausgangswert: ca. {self._wb_geschaetzt} K, aus dem "
                                "RAW berechnet - mit Häkchen wird daraus ein eigener.")
                    tipp_en += (f"\n\nThe profile uses the camera white balance. "
                                f"Starting value: approx. {self._wb_geschaetzt} K, "
                                "computed from the RAW - ticked, it becomes a custom one.")
                else:
                    tipp_de += ("\n\nIm Profil steht der Weißabgleich der Kamera; "
                                "deren Temperatur ließ sich nicht ermitteln.")
                    tipp_en += ("\n\nThe profile uses the camera white balance; its "
                                "temperature could not be determined.")
            chk.setToolTip(self._t(tipp_de, tipp_en))
            faktor = 10 ** d['dezimal']
            sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sl.setMinimum(int(round(d['ui_min'] * faktor)))
            sl.setMaximum(int(round(d['ui_max'] * faktor)))
            schritt = max(1, int(round(d['schritt'] * faktor)))
            sl.setSingleStep(schritt)
            sl.setPageStep(schritt * 10)
            start = max(d['ui_min'], min(d['ui_max'], werte[d['id']]))
            sl.setValue(int(round(start * faktor)))
            lbl = QtWidgets.QLabel()
            lbl.setMinimumWidth(78)
            lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            btn_neutral = QtWidgets.QPushButton(self._t("neutral", "neutral"))
            btn_neutral.setMaximumWidth(72)
            btn_neutral.setToolTip(self._t(
                f"Setzt den Regler auf {d['neutral']} - den Wert, bei dem "
                "die Engine nichts tut.",
                f"Sets the slider to {d['neutral']} - the value at which "
                "the engine does nothing."))
            # Feinschritt: ein Fuenftel des normalen Schritts, mindestens
            # die kleinste darstellbare Stufe. Mit der Maus trifft man auf
            # einem 300 Pixel breiten Schieber keine 10 Kelvin.
            fein = max(1, int(round(d['schritt'] * faktor)) // 5)
            fein_anzeige = fein / float(faktor)
            btn_minus = QtWidgets.QPushButton("\u2212")
            btn_plus = QtWidgets.QPushButton("+")
            for b in (btn_minus, btn_plus):
                b.setFixedWidth(30)
                b.setAutoRepeat(True)
                b.setAutoRepeatDelay(350)
                b.setAutoRepeatInterval(60)
            btn_minus.setToolTip(self._t(
                f"Eine Stufe kleiner ({fein_anzeige:g}). Gedrückt halten "
                "läuft weiter.",
                f"One step down ({fein_anzeige:g}). Hold to repeat."))
            btn_plus.setToolTip(self._t(
                f"Eine Stufe größer ({fein_anzeige:g}). Gedrückt halten "
                "läuft weiter.",
                f"One step up ({fein_anzeige:g}). Hold to repeat."))

            def schritt_machen(_=None, sl=sl, fein=fein, richtung=1):
                sl.setValue(sl.value() + richtung * fein)

            btn_minus.clicked.connect(
                lambda _=None, f=schritt_machen: f(richtung=-1))
            btn_plus.clicked.connect(
                lambda _=None, f=schritt_machen: f(richtung=1))

            def zeige(_=None, d=d, sl=sl, lbl=lbl, faktor=faktor):
                v = sl.value() / float(faktor)
                lbl.setText(f"{v:.{d['dezimal']}f}{d['einheit']}")

            def auf_neutral(_=None, d=d, sl=sl, faktor=faktor):
                ziel = max(d['ui_min'], min(d['ui_max'], float(d['neutral'])))
                sl.setValue(int(round(ziel * faktor)))

            sl.valueChanged.connect(zeige)
            sl.valueChanged.connect(self._vorschau_anfordern)
            chk.toggled.connect(self._vorschau_anfordern)
            btn_neutral.clicked.connect(auf_neutral)
            for w in (sl, btn_neutral, btn_minus, btn_plus):
                chk.toggled.connect(w.setEnabled)
                w.setEnabled(chk.isChecked())
            zeige()

            gitter.addWidget(chk, zeile, 0)
            gitter.addWidget(lbl, zeile, 1)
            gitter.addWidget(sl, zeile, 2)
            gitter.addWidget(btn_minus, zeile, 3)
            gitter.addWidget(btn_plus, zeile, 4)
            gitter.addWidget(btn_neutral, zeile, 5)
            self.regler[d['id']] = (chk, sl, lbl, d)
            self._knoepfe[d['id']] = (btn_minus, btn_plus, btn_neutral)
            self._ursprung[d['id']] = (sl.value(), chk.isChecked())
            zeile += 1
        aussen.addLayout(gitter)

        if fehlend:
            namen = ", ".join(self._t(d['de'], d['en']) for d in fehlend)
            sek = ", ".join(sorted({d['sec'] for d in fehlend}))
            hinweis = QtWidgets.QLabel(self._t(
                f"Nicht verfügbar: {namen}.\nDas Basisprofil enthält die "
                f"Sektion(en) [{sek}] nicht. Purelapse schreibt dort nichts "
                "hinein, weil die Engine einen unbekannten Schlüssel ohne "
                "Fehlermeldung verwerfen würde. Das Profil einmal in "
                f"{eng('label')} mit diesen Werkzeugen speichern, dann sind "
                "die Regler da.",
                f"Not available: {namen}.\nThe base profile does not contain "
                f"the section(s) [{sek}]. Purelapse writes nothing there, "
                "because the engine would discard an unknown key without "
                f"any error. Save the profile once in {eng('label')} with "
                "those tools and the sliders will appear."))
            hinweis.setWordWrap(True)
            hinweis.setStyleSheet("font-size: 11px;")
            aussen.addWidget(hinweis)

        if not vorhanden:
            leer = QtWidgets.QLabel(self._t(
                "Für dieses Profil stehen keine Schnelleinstellungen zur "
                "Verfügung.",
                "No quick settings are available for this profile."))
            leer.setWordWrap(True)
            aussen.addWidget(leer)

        # Ausgangswerte aus dem Profil - die Vorschau rechnet die
        # Differenz dazu, nicht einen absoluten Zustand.
        self._basis_temp = werte.get('wb_temp', 5500.0)
        self._basis_gruen = werte.get('wb_green', 1.0)
        if 'wb_rel' in werte:
            # RapidRAW schreibt keine Kelvin ins Profil. Damit der relative
            # Regler in der Vorschau richtig anpackt, ist der Ausgangswert
            # die Temperatur, die die Kamera eingestellt hatte.
            self._basis_temp = float(kamera_temperatur(self.bild_pfad) or 5500.0)
        if self.bild_pfad and os.path.exists(self.bild_pfad):
            self._lader = VorschauLader(self.bild_pfad)
            self._lader.fertig.connect(self._vorschau_geladen)
            self._lader.start()
        else:
            self.lbl_vorschau.setText(self._t("Keine Vorschau verfügbar.",
                                              "No preview available."))
            self.lbl_vorschau.setMinimumHeight(0)

        self._spuren_bauen(aussen)

        aussen.addStretch()
        knoepfe = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.btn_auto = knoepfe.addButton(
            self._t("Automatisch optimieren", "Auto-optimise"),
            QtWidgets.QDialogButtonBox.ActionRole)
        self.btn_auto.setToolTip(self._t(
            "Misst das Bild und schlägt Werte für ein knackiges, "
            "heutiges Ergebnis vor.\n\n"
            "Gesetzt werden nur die Regler, nichts wird gespeichert - das "
            "Ergebnis steht sofort in der Vorschau und lässt sich von "
            "Hand nachziehen.\n\n"
            "Der Weißabgleich bleibt unberührt: ob eine warme "
            "Farbstimmung gewollt ist, kann kein Programm aus einem Bild "
            "ablesen.",
            "Measures the image and proposes values for a crisp, modern "
            "result.\n\nOnly the sliders are set, nothing is saved - the "
            "result appears in the preview straight away and can be "
            "adjusted by hand.\n\nWhite balance is left alone: no "
            "program can tell from one image whether a warm mood is "
            "intended."))
        self.btn_auto.clicked.connect(self._automatisch)
        self.btn_auto.setEnabled(False)
        self.btn_ursprung = knoepfe.addButton(
            self._t("Zurücksetzen", "Reset"),
            QtWidgets.QDialogButtonBox.ResetRole)
        self.btn_ursprung.setToolTip(self._t(
            "Stellt alle Regler auf den Stand beim Öffnen zurück - also "
            "auf das, was im Profil steht.\n\nNicht zu verwechseln mit "
            "\u201eneutral\u201c: das setzt einen einzelnen Regler auf "
            "den Wert, bei dem die Engine nichts tut.",
            "Puts every slider back to how it was when the dialog opened, "
            "i.e. to what the profile holds.\n\nNot the same as "
            "\u201cneutral\u201d, which sets a single slider to the value "
            "at which the engine does nothing."))
        self.btn_ursprung.clicked.connect(self._auf_ursprung)
        knoepfe.accepted.connect(self.accept)
        knoepfe.rejected.connect(self.reject)
        aussen.addWidget(knoepfe)

    def _t(self, de, en):
        return de if self._de else en

    # ---- Star Trails --------------------------------------------------
    def _spuren_bauen(self, aussen):
        """Star Trails ab diesem Keyframe beginnen oder hier enden lassen."""
        self.box_spuren = QtWidgets.QGroupBox("Star Trails")
        g = QtWidgets.QGridLayout(self.box_spuren)
        self.btn_spur_start = QtWidgets.QPushButton(
            self._t("▶ Star Trails beginnen hier", "▶ Star trails start here"))
        self.btn_spur_ende = QtWidgets.QPushButton(
            self._t("■ Star Trails enden hier", "■ Star trails end here"))
        for b in (self.btn_spur_start, self.btn_spur_ende):
            b.setCheckable(True)
        self.btn_spur_start.setChecked(self._spuren.get('start') == self._stamm)
        self.btn_spur_ende.setChecked(bool(self._spuren.get('start'))
                                      and self._spuren.get('ende') == self._stamm)
        self.btn_spur_start.toggled.connect(self._spur_start)
        self.btn_spur_ende.toggled.connect(self._spur_ende)
        g.addWidget(self.btn_spur_start, 0, 0)
        g.addWidget(self.btn_spur_ende, 0, 1)
        g.addWidget(QtWidgets.QLabel(self._t("Art:", "Kind:")), 1, 0)
        self.cmb_spur_art = QtWidgets.QComboBox()
        self.cmb_spur_art.addItems([self._t("Wachsende Spuren", "Growing trails"),
                                    self._t("Kometenschweif", "Comet tail")])
        self.cmb_spur_art.setCurrentIndex(1 if self._spuren.get('art') == 'komet' else 0)
        self.cmb_spur_art.currentIndexChanged.connect(self._spur_geaendert)
        g.addWidget(self.cmb_spur_art, 1, 1)
        self.lbl_spur_schweif = QtWidgets.QLabel(self._t("Schweiflänge:", "Tail length:"))
        self.spn_spur_schweif = QtWidgets.QSpinBox()
        self.spn_spur_schweif.setRange(2, 1000)
        self.spn_spur_schweif.setValue(int(self._spuren.get('schweif', SPUR_SCHWEIF_STANDARD)))
        self.spn_spur_schweif.setSuffix(self._t(" Bilder", " frames"))
        self.spn_spur_schweif.valueChanged.connect(self._spur_geaendert)
        g.addWidget(self.lbl_spur_schweif, 2, 0)
        g.addWidget(self.spn_spur_schweif, 2, 1)
        g.addWidget(QtWidgets.QLabel(self._t("Nach dem Ende:", "After the end:")), 3, 0)
        self.cmb_spur_aus = QtWidgets.QComboBox()
        self.cmb_spur_aus.addItems(
            [self._t("sofort normal", "straight back to normal")]
            + [self._t(f"in {s:g} s ausklingen", f"fade out over {s:g} s") for s in SPUR_AUSKLINGEN[1:]])
        aus = self._spuren.get('ausklingen', 2.0)
        self.cmb_spur_aus.setCurrentIndex(
            min(range(len(SPUR_AUSKLINGEN)), key=lambda i: abs(SPUR_AUSKLINGEN[i] - aus)))
        self.cmb_spur_aus.currentIndexChanged.connect(self._spur_geaendert)
        g.addWidget(self.cmb_spur_aus, 3, 1)
        self.lbl_spur = QtWidgets.QLabel()
        self.lbl_spur.setWordWrap(True)
        g.addWidget(self.lbl_spur, 4, 0, 1, 2)
        self.box_spuren.setToolTip(self._t(
            "Star Trails: Ab einem Keyframe zieht jeder Stern eine Spur – das Video zeigt "
            "das Hellste aller Bilder seit dem Start.\n\n"
            "„Beginnen hier“ an einem Keyframe setzen. Ohne Ende laufen die Spuren bis "
            "zum letzten Bild; mit „Enden hier“ an einem späteren Keyframe hören sie dort "
            "auf, und das Video läuft normal weiter – wahlweise klingen die Spuren ein "
            "paar Sekunden aus.\n\n"
            "Wachsende Spuren werden immer länger. Beim Kometenschweif verblassen ältere "
            "Teile, die Spur hat eine feste Länge.\n\n"
            "Gilt für den ganzen Ordner und wird mit OK gespeichert. Am besten mit fester "
            "Kamera und ohne Kamerafahrt; Motion Blur wirkt im Spurbereich nicht.",
            "Star trails: from a keyframe on, every star draws a trail – the video shows the "
            "brightest of all frames since the start.\n\n"
            "Set “start here” on a keyframe. Without an end the trails run to the last "
            "frame; with “end here” on a later keyframe they stop there and the video "
            "continues normally – optionally fading the trails out over a few seconds.\n\n"
            "Growing trails keep getting longer. With a comet tail older parts fade, the "
            "trail has a fixed length.\n\n"
            "Applies to the whole folder and is saved with OK. Best with a fixed camera and "
            "no camera move; motion blur has no effect within the trail section."))
        aussen.addWidget(self.box_spuren)
        self._spur_zeigen()

    def _spur_start(self, an):
        if an:
            self._spuren = sternspuren_normal(dict(self._spuren, start=self._stamm)) or {}
            ende = self._spuren.get('ende')
            if ende and self._reihe and ende in self._reihe and self._stamm in self._reihe \
                    and self._reihe.index(ende) <= self._reihe.index(self._stamm):
                self._spuren['ende'] = None
            if self._spuren.get('ende') == self._stamm:
                self._spuren['ende'] = None
        elif self._spuren.get('start') == self._stamm:
            self._spuren = {}
        self._spur_zeigen()

    def _spur_ende(self, an):
        if an:
            start = self._spuren.get('start')
            vorne = (start and self._reihe and start in self._reihe and self._stamm in self._reihe
                     and self._reihe.index(self._stamm) > self._reihe.index(start))
            if not start or start == self._stamm or (self._reihe and not vorne):
                self.btn_spur_ende.blockSignals(True)
                self.btn_spur_ende.setChecked(False)
                self.btn_spur_ende.blockSignals(False)
                self._spur_zeigen(self._t(
                    "Ein Ende braucht zuerst einen Start an einem früheren Keyframe.",
                    "An end needs a start on an earlier keyframe first."))
                return
            self._spuren['ende'] = self._stamm
        elif self._spuren.get('ende') == self._stamm:
            self._spuren['ende'] = None
        self._spur_zeigen()

    def _spur_geaendert(self, *_):
        if self._spuren.get('start'):
            self._spuren['art'] = SPUR_ARTEN[self.cmb_spur_art.currentIndex()]
            self._spuren['schweif'] = self.spn_spur_schweif.value()
            self._spuren['ausklingen'] = SPUR_AUSKLINGEN[self.cmb_spur_aus.currentIndex()]
        self._spur_zeigen()

    def _spur_zeigen(self, hinweis=""):
        an = bool(self._spuren.get('start'))
        if an:
            self._spuren['art'] = SPUR_ARTEN[self.cmb_spur_art.currentIndex()]
            self._spuren['schweif'] = self.spn_spur_schweif.value()
            self._spuren['ausklingen'] = SPUR_AUSKLINGEN[self.cmb_spur_aus.currentIndex()]
        for w in (self.btn_spur_start, self.btn_spur_ende):
            w.blockSignals(True)
        self.btn_spur_start.setChecked(self._spuren.get('start') == self._stamm)
        self.btn_spur_ende.setChecked(an and self._spuren.get('ende') == self._stamm)
        for w in (self.btn_spur_start, self.btn_spur_ende):
            w.blockSignals(False)
        for w in (self.cmb_spur_art, self.cmb_spur_aus):
            w.setEnabled(an)
        komet = an and self.cmb_spur_art.currentIndex() == 1
        self.spn_spur_schweif.setEnabled(komet)
        self.lbl_spur_schweif.setEnabled(komet)
        text = sternspuren_text(self._spuren, self._reihe or [self._stamm], self._de)
        self.lbl_spur.setText((hinweis + "\n" if hinweis else "") + text)

    def sternspuren(self):
        """Die Star-Trails-Einstellung, wie sie mit OK gilt (None: keine)."""
        return sternspuren_normal(self._spuren)

    def _freigeben(self, kid, an):
        """
        Schieber und Knoepfe eines Reglers so schalten wie sein Haekchen.

        Normalerweise erledigt das das Signal des Haekchens. Wo es
        angehalten wird - damit die Vorschau nicht bei jedem Regler neu
        rechnet -, muss es hier nachgeholt werden; sonst bleiben -, + und
        "neutral" grau, obwohl der Regler angehakt ist.
        """
        _chk, sl, _lbl, _d = self.regler[kid]
        for w in (sl,) + tuple(self._knoepfe.get(kid, ())):
            w.setEnabled(bool(an))

    def _auf_ursprung(self):
        """
        Alle Regler auf den Stand beim Oeffnen.

        Die Signale werden dabei angehalten und die Vorschau erst danach
        einmal neu gerechnet - sonst zeichnet sie bei acht Reglern acht
        Mal hintereinander.
        """
        for kid, (chk, sl, _lbl, _d) in self.regler.items():
            wert, haken = self._ursprung.get(kid, (sl.value(), chk.isChecked()))
            for w in (chk, sl):
                w.blockSignals(True)
            chk.setChecked(haken)
            sl.setValue(wert)
            for w in (chk, sl):
                w.blockSignals(False)
            self._freigeben(kid, haken)
        if self.cmb_hl is not None:
            haken, idx = getattr(self, '_hl_ursprung', (False, 0))
            for w in (self.chk_hl, self.cmb_hl):
                w.blockSignals(True)
            self.chk_hl.setChecked(haken)
            self.cmb_hl.setCurrentIndex(idx)
            for w in (self.chk_hl, self.cmb_hl):
                w.blockSignals(False)
            self.cmb_hl.setEnabled(haken)
        # Beschriftungen und Knopfzustaende von Hand nachziehen, weil die
        # Signale eben abgeschaltet waren.
        for kid, (chk, sl, lbl, d) in self.regler.items():
            lbl.setText(f"{sl.value() / float(10 ** d['dezimal']):.{d['dezimal']}f}"
                        f"{d['einheit']}")
        self._vorschau_zeichnen()

    def _vorschau_geladen(self, ergebnis):
        """Das Bild ist da - ab jetzt kann gezeichnet werden."""
        if not isinstance(ergebnis, tuple):
            ergebnis = (ergebnis, 100, 1.0)
        bild, iso = ergebnis[0], ergebnis[1]
        self._pegel = float(ergebnis[2]) if len(ergebnis) > 2 else 1.0
        self._basis_voll = bild
        self._iso = iso
        if bild is None:
            self.lbl_vorschau.setText(self._t(
                "Dieses Bild konnte nicht gelesen werden.",
                "This image could not be read."))
            self.lbl_vorschau.setMinimumHeight(0)
            self.lbl_histogramm.setVisible(False)
            return
        self.btn_auto.setEnabled(True)
        self._vorschau_neu_skalieren()
        self._hl_pruefen()

    def _vorschau_neu_skalieren(self):
        """
        Bringt das geladene Bild auf die aktuelle Anzeigebreite.

        Gerechnet wird immer nur auf der Groesse, die auch zu sehen ist.
        Bei 1100 Pixeln dauerte ein Durchgang viermal so lang wie bei 520,
        ohne dass man mehr erkennt als das Fenster hergibt.
        """
        if self._basis_voll is None:
            return
        voll_h, voll_b = self._basis_voll.shape[:2]
        platz_b = max(320, self.lbl_vorschau.width() - 8)
        platz_h = max(200, self.lbl_vorschau.height() - 8)
        breite = int(min(voll_b, platz_b, platz_h * voll_b / float(voll_h)))
        breite = max(320, breite)
        if breite == self._anzeige_breite and self._basis is not None:
            return
        self._anzeige_breite = breite
        self._echt_lin = None
        if breite >= voll_b:
            self._basis = self._basis_voll
        else:
            hoehe = max(1, int(round(voll_h * breite / float(voll_b))))
            self._basis = cv2.resize(self._basis_voll, (breite, hoehe),
                                     interpolation=cv2.INTER_AREA)
        self._vorschau_zeichnen()

    def resizeEvent(self, event):
        """Fenster gezogen - Vorschau gebuendelt nachziehen."""
        super().resizeEvent(event)
        if self._basis_voll is not None:
            self._groesse_timer.start()

    def _uebernehmen(self, idx):
        """
        Holt die Schnelleinstellungen aus dem Profil eines anderen
        Keyframes.

        Uebernommen wird nur, was dieses Profil auch kennt, und nur Werte,
        die dort vom Neutralwert abweichen - sonst wuerde ein unbearbeitetes
        Keyframe die eigene Arbeit mit lauter Nullen ueberschreiben.
        """
        if idx <= 0 or idx > len(self._andere):
            return
        nummer, name, pfad = self._andere[idx - 1]
        name = f"{nummer} · {name}"

        try:
            fremd = read_arp_dict(pfad)
        except OSError:
            fremd = {}
        if not fremd:
            self.lbl_vorschau_hinweis.setText(self._t(
                f"{name}: kein lesbares Profil.",
                f"{name}: no readable profile."))
            return
        quelle = quick_read(fremd)
        gesetzt = []
        for kid, (chk, sl, lbl, d) in self.regler.items():
            if kid not in quelle:
                continue
            wert = float(quelle[kid])
            toleranz = max(1e-6, 10 ** -(d['dezimal'] + 1))
            if abs(wert - float(d['neutral'])) <= toleranz:
                continue
            faktor = 10 ** d['dezimal']
            wert = max(d['ui_min'], min(d['ui_max'], wert))
            for w in (chk, sl):
                w.blockSignals(True)
            sl.setValue(int(round(wert * faktor)))
            chk.setChecked(True)
            for w in (chk, sl):
                w.blockSignals(False)
            self._freigeben(kid, True)
            lbl.setText(f"{sl.value() / float(faktor):.{d['dezimal']}f}"
                        f"{d['einheit']}")
            gesetzt.append(self._t(d['de'], d['en']))
        if gesetzt:
            self.lbl_vorschau_hinweis.setText(
                self._t(f"Von {name} übernommen: ", f"Copied from {name}: ")
                + ", ".join(gesetzt))
        else:
            self.lbl_vorschau_hinweis.setText(self._t(
                f"{name} hat keine abweichenden Werte.",
                f"{name} holds no values that differ."))
        self._vorschau_zeichnen()

    def _automatisch(self):
        """
        Misst das Bild und setzt die vorgeschlagenen Werte.

        Gemessen wird nach Moeglichkeit am Bild der Engine - mit allem, was
        sie ohnehin tut (Belichtung aus dem Deflicker, Tonkurve, Farben),
        aber mit den Reglern der Automatik auf neutral. Die Naeherung aus
        dem RAW kennt davon nichts; an ihr gemessen, gerieten die
        Vorschlaege im echten Bild zu hell oder zu dunkel.
        """
        if self._basis is None:
            return
        if self._echt_an():
            profil = self._auto_ausgangsprofil()
            kennung = profil_kennung(profil)
            rgb = self._echt_merker.get(kennung)
            if rgb is not None:
                self._auto_anwenden(self._lin_aus_bild(rgb), True)
                return
            if kennung not in self._echt_fehlschlag:
                faden = EngineVorschau(self._cli, self.bild_pfad, profil, kennung,
                                       kante=ECHT_KANTE)
                self._echt_alle.append(faden)
                faden.fertig.connect(self._auto_engine_fertig)
                self.btn_auto.setEnabled(False)
                self.lbl_vorschau_hinweis.setText(self._t(
                    f"Automatik: {eng('label')} entwickelt das Ausgangsbild …",
                    f"Auto: {eng('label')} is developing the starting image …"))
                faden.start()
                return
        self._auto_anwenden(self._basis, False)

    def _auto_ausgangsprofil(self):
        """Das Profil, an dem die Automatik misst: ihre Regler auf neutral,
        Weissabgleich und Lichter-Rekonstruktion wie eingestellt."""
        werte = {k: v for k, v in self.werte().items() if k in ('wb_temp', 'wb_green')}
        for kid in AUTO_BEURTEILT:
            if kid in self.regler:
                werte[kid] = float(self.regler[kid][3]['neutral'])
        hl = self.hl_wert() if self.cmb_hl is not None else None
        return schnell_profil(self._profil0, werte, hl)[0]

    def _lin_aus_bild(self, rgb):
        """Bild der Engine (8 Bit) als lineares Bild in Messgroesse."""
        bild = np.asarray(rgb)
        h, w = bild.shape[:2]
        if w > VORSCHAU_BREITE:
            bild = cv2.resize(bild, (VORSCHAU_BREITE, max(1, int(round(h * VORSCHAU_BREITE / float(w))))),
                              interpolation=cv2.INTER_AREA)
        return np.asarray(srgb_to_linear(bild), dtype=np.float32)

    def _auto_engine_fertig(self, erg):
        """Das Ausgangsbild fuer die Automatik ist da (oder nicht)."""
        if self._zu:
            return
        self.btn_auto.setEnabled(True)
        if erg.get('abgebrochen'):
            return
        kennung = erg.get('kennung')
        rgb = erg.get('rgb')
        if rgb is None:
            self._echt_fehlschlag.add(kennung)
            self._auto_anwenden(self._basis, False)
            return
        while len(self._echt_merker) >= ECHT_MERKER_MAX:
            self._echt_merker.pop(next(iter(self._echt_merker)))
        self._echt_merker[kennung] = rgb
        self._auto_anwenden(self._lin_aus_bild(rgb), True)

    def _auto_anwenden(self, basis_linear, von_engine):
        """Rechnet den Vorschlag und setzt ihn in die Regler."""
        vorschlag, begruendung = auto_optimieren(
            basis_linear, iso=self._iso, erlaubt=set(self.regler.keys()),
            lang=self.lang)
        begruendung = [self._t(
            f"Gemessen am Bild von {eng('label')}, Regler auf neutral"
            if von_engine else "Gemessen an der Näherung aus dem RAW",
            f"Measured on the {eng('label')} image, sliders at neutral"
            if von_engine else "Measured on the approximation from the RAW")] + begruendung
        if not vorschlag:
            self.lbl_vorschau_hinweis.setText(self._t(
                "Nichts zu verbessern gefunden.", "Nothing found to improve."))
            return
        # Was die Automatik beurteilt, aber nicht verstellt, kommt auf den
        # Neutralwert. Sie misst das unbearbeitete Bild; ein Wert, der von
        # Hand oder aus dem Profil noch dasteht, gehoerte nicht zu ihrem
        # Vorschlag - und das Ergebnis hinge davon ab, was vorher eingestellt
        # war. Zweimal "Automatisch optimieren" muss dasselbe ergeben.
        ziel = dict(vorschlag)
        zurueck = []
        for kid in AUTO_BEURTEILT:
            if kid in ziel or kid not in self.regler:
                continue
            chk, sl, _lbl, d = self.regler[kid]
            faktor = 10 ** d['dezimal']
            if abs(sl.value() / float(faktor) - float(d['neutral'])) > 0.5 / faktor:
                ziel[kid] = float(d['neutral'])
                zurueck.append(self._t(d['de'], d['en']))
        for kid, (chk, sl, lbl, d) in self.regler.items():
            if kid not in ziel:
                continue
            faktor = 10 ** d['dezimal']
            wert = max(d['ui_min'], min(d['ui_max'], float(ziel[kid])))
            for w in (chk, sl):
                w.blockSignals(True)
            sl.setValue(int(round(wert * faktor)))
            chk.setChecked(True)
            for w in (chk, sl):
                w.blockSignals(False)
            self._freigeben(kid, True)
            lbl.setText(f"{sl.value() / float(faktor):.{d['dezimal']}f}"
                        f"{d['einheit']}")
        if vorschlag.get('_hl') and self.cmb_hl is not None:
            self.chk_hl.blockSignals(True)
            self.chk_hl.setChecked(True)
            self.chk_hl.blockSignals(False)
            self.cmb_hl.setEnabled(True)
            idx = self.cmb_hl.findData(hl_empfohlen())
            if idx >= 0:
                self.cmb_hl.blockSignals(True)
                self.cmb_hl.setCurrentIndex(idx)
                self.cmb_hl.blockSignals(False)
        if zurueck:
            begruendung = begruendung + [self._t(
                "Auf neutral gestellt: " + ", ".join(zurueck)
                + " - gehört nicht zum Vorschlag",
                "Set to neutral: " + ", ".join(zurueck)
                + " - not part of the proposal")]
        self._letzte_begruendung = begruendung
        kurz = "; ".join(b.split(":")[0] for b in begruendung[1:5])
        if zurueck:
            kurz += self._t("; neutral: ", "; neutral: ") + ", ".join(zurueck)
        self.lbl_vorschau_hinweis.setText(
            self._t("Vorschlag gesetzt: ", "Proposal applied: ") + kurz)
        self.lbl_vorschau_hinweis.setToolTip("\n".join(begruendung))
        self._vorschau_zeichnen()

    def begruendung(self):
        """Die Begruendungen des letzten Vorschlags, fuer das Protokoll."""
        return list(getattr(self, '_letzte_begruendung', []))

    def _vorschau_anfordern(self, *_):
        """Neuzeichnen anstossen, aber gebuendelt."""
        if self._basis is not None:
            self._v_timer.start()

    def _vorschau_zeichnen(self):
        """
        Bringt den aktuellen Stand der Regler ins Bild.

        Mit echter Vorschau: liegt fuer genau diese Einstellungen schon ein
        Bild der Engine vor, wird es gezeigt. Sonst steht eine Naeherung
        da, und die Engine wird losgeschickt, sobald die Regler ruhen.
        """
        if self._basis is None:
            return
        if self._echt_an():
            profil = self._profil_jetzt()
            kennung = profil_kennung(profil)
            rgb = self._echt_merker.get(kennung)
            if rgb is not None:
                self._echt_zeigen(rgb, profil)
                return
            try:
                rgb = self._naeherung(profil)
            except Exception:
                rgb = None
            # Unscharf nur, solange ein Bild der Engine kommt - ist sie
            # fuer diesen Stand gescheitert, bleibt die Naeherung stehen.
            self._unscharf = kennung not in self._echt_fehlschlag
            if rgb is not None:
                self._bild_setzen(rgb, echt=False)
            self._unscharf = False
            if kennung in self._echt_fehlschlag:
                return
            self.lbl_echt.setText(self._t("Näherung …", "approximation …"))
            self._puls_an()
            self._echt_timer.start()
            return
        self._puls_aus()
        self.lbl_echt.setText("")
        werte = {} if self.chk_vorher.isChecked() else self.werte()
        try:
            rgb = vorschau_rechnen(self._basis, self._basis_temp,
                                   self._basis_gruen, werte)
        except Exception:
            return
        self._bild_setzen(rgb, echt=False)

    def _bild_setzen(self, rgb, echt):
        """Zeigt ein fertiges Bild samt Histogramm an."""
        rgb = np.ascontiguousarray(rgb)
        zeigen = (np.ascontiguousarray(unscharf_zeigen(rgb))
                  if (not echt and self._unscharf) else rgb)
        h, w, ch = zeigen.shape
        bild = QtGui.QImage(zeigen.data, w, h, ch * w,
                            QtGui.QImage.Format_RGB888).copy()
        self.lbl_vorschau.setPixmap(QtGui.QPixmap.fromImage(bild))
        self._gezeigt_echt = bool(echt)
        # Das Histogramm zeigt das, was oben zu sehen ist - also mit allen
        # gesetzten Werten. Nur so sieht man beim Schieben, wann die
        # Lichter anlaufen.
        hb = max(200, self.lbl_histogramm.width() - 4)
        hist = np.ascontiguousarray(histogramm_bild(rgb, hb, HISTOGRAMM_HOEHE))
        hh, hw, hc = hist.shape
        self.lbl_histogramm.setPixmap(QtGui.QPixmap.fromImage(
            QtGui.QImage(hist.data, hw, hh, hc * hw,
                         QtGui.QImage.Format_RGB888).copy()))
        if echt:
            self._hl_pruefen(rgb)

    # ---- Echte Vorschau ----------------------------------------------
    def _echt_an(self):
        return (self._cli is not None and not self._zu
                and self.chk_echt.isChecked())

    def _profil_jetzt(self):
        """Das Profil, das ein Klick auf OK jetzt schreiben wuerde."""
        if self.chk_vorher.isChecked():
            return schnell_profil(self._profil0, {}, None)[0]
        hl = self.hl_wert() if self.cmb_hl is not None else None
        return schnell_profil(self._profil0, self.werte(), hl)[0]

    def _zustand_von(self, profil):
        """Die Einstellungen eines Profils, soweit die Naeherung sie kennt."""
        z = quick_read(profil)
        z['wb_eigen'] = (profil.get('White Balance', {}).get('Setting')
                         == eng('wb_custom'))
        z['hl'] = hl_lesen(profil)
        return z

    def _einpassen(self, rgb):
        """Bringt ein Bild der Engine auf die Anzeigebreite."""
        h, w = rgb.shape[:2]
        breite = min(w, max(320, self._anzeige_breite or w))
        if breite >= w:
            return rgb
        hoehe = max(1, int(round(h * breite / float(w))))
        return cv2.resize(rgb, (breite, hoehe), interpolation=cv2.INTER_AREA)

    def _naeherung(self, profil):
        """
        Das Bild fuer die Zeit, in der die Engine noch rechnet.

        Gibt es schon ein Bild der Engine, wird nur der UNTERSCHIED zu
        dessen Einstellungen daraufgerechnet. Das liegt viel naeher am
        Ergebnis als eine Rechnung von Grund auf, weil Tonkurve, Farben
        und Belichtung der Engine schon im Bild stecken.
        """
        werte = {} if self.chk_vorher.isChecked() else self.werte()
        if self._echt_bild is None or self._echt_zustand is None:
            return vorschau_rechnen(self._basis, self._basis_temp,
                                    self._basis_gruen, werte)
        alt, neu = self._echt_zustand, self._zustand_von(profil)
        klein = self._einpassen(self._echt_bild)
        if alt['wb_eigen'] != neu['wb_eigen']:
            # Von "Kamera" auf einen eigenen Weissabgleich oder zurueck:
            # welche Temperatur die Kamera meinte, weiss nur die Engine.
            return klein
        if self._echt_lin is None:
            self._echt_lin = np.asarray(srgb_to_linear(klein),
                                        dtype=np.float32)
        delta = {}
        for k in ('brightness', 'contrast', 'saturation', 'shadows',
                  'highlights', 'vibrance'):
            d = float(neu.get(k, 0.0)) - float(alt.get(k, 0.0))
            if d:
                delta[k] = d
        if neu['wb_eigen']:
            delta['wb_temp'] = neu.get('wb_temp', 5500.0)
            delta['wb_green'] = neu.get('wb_green', 1.0)
        if neu['hl'] != "Off" and alt['hl'] == "Off":
            delta['_hl_staerke'] = 1.0
        return vorschau_rechnen(self._echt_lin, alt.get('wb_temp', 5500.0),
                                alt.get('wb_green', 1.0), delta)

    def _echt_zeigen(self, rgb, profil):
        """Ein Bild der Engine ist da und gehoert zum jetzigen Stand."""
        self._echt_bild = rgb
        self._echt_zustand = self._zustand_von(profil)
        self._echt_lin = None
        self._bild_setzen(rgb, echt=True)
        self._puls_aus()
        self.lbl_echt.setText(self._t(
            f"\u2713 von {eng('label')} entwickelt",
            f"\u2713 developed by {eng('label')}"))
        self.lbl_echt.setToolTip("")

    # ---- Pulsierender Hinweis, solange die Engine rechnet -------------
    def _puls_an(self):
        if not self._puls_timer.isActive():
            self._puls_start = time.time()
            self._puls_timer.start()
        self._puls_schritt()

    def _puls_aus(self):
        self._puls_timer.stop()
        self.lbl_echt.setStyleSheet(ECHT_STIL)

    def _puls_schritt(self):
        """Deckkraft weich zwischen 35 und 100 Prozent (Sinus)."""
        phase = ((time.time() - self._puls_start) / PULS_DAUER) * 2.0 * math.pi
        deckung = 0.675 - 0.325 * math.cos(phase)
        r, g, b = PULS_FARBE
        self.lbl_echt.setStyleSheet(
            f"{ECHT_STIL} color: rgba({r}, {g}, {b}, {deckung:.3f});")

    def _echt_starten(self):
        """Die Regler ruhen - die Engine entwickelt den jetzigen Stand."""
        if not self._echt_an() or self._basis is None:
            return
        profil = self._profil_jetzt()
        kennung = profil_kennung(profil)
        if kennung in self._echt_merker:
            self._echt_zeigen(self._echt_merker[kennung], profil)
            return
        if kennung in self._echt_fehlschlag:
            return
        if self._echt_faden is not None:
            if self._echt_faden.kennung == kennung:
                return
            self._echt_faden.abbrechen()
        faden = EngineVorschau(self._cli, self.bild_pfad, profil, kennung,
                               kante=ECHT_KANTE)
        self._echt_faden = faden
        self._echt_alle.append(faden)
        faden.fertig.connect(self._echt_fertig)
        self.lbl_echt.setText(self._t(
            f"{eng('label')} entwickelt …", f"{eng('label')} is developing …"))
        self._puls_an()
        faden.start()

    def _echt_fertig(self, erg):
        """Die Engine meldet sich zurueck."""
        if self._zu:
            return
        aktuell = erg.get('faden') is self._echt_faden
        if aktuell:
            self._echt_faden = None
        if erg.get('abgebrochen'):
            return
        kennung = erg.get('kennung')
        rgb = erg.get('rgb')
        if rgb is None:
            self._echt_fehlschlag.add(kennung)
            if aktuell:
                self._puls_aus()
                # Die Naeherung bleibt stehen - jetzt scharf
                self._vorschau_zeichnen()
                self.lbl_echt.setText(self._t(
                    "\u26a0 echte Vorschau nicht möglich - Näherung",
                    "\u26a0 true preview failed - approximation"))
                fehler = erg.get('fehler', "")
                if self.lang == 'en':
                    fehler = {"Zeitueberschreitung": "Timeout",
                              "kein Bild erhalten": "no image received"}.get(fehler, fehler)
                self.lbl_echt.setToolTip(fehler)
            return
        while len(self._echt_merker) >= ECHT_MERKER_MAX:
            self._echt_merker.pop(next(iter(self._echt_merker)))
        self._echt_merker[kennung] = rgb
        profil = self._profil_jetzt()
        if profil_kennung(profil) == kennung and self._echt_an():
            self._echt_zeigen(rgb, profil)
            self.lbl_echt.setToolTip(self._t(
                f"Entwickelt in {erg.get('dauer', 0.0):.1f} s.",
                f"Developed in {erg.get('dauer', 0.0):.1f} s."))

    def _echt_beenden(self):
        """
        Beim Schliessen: die Engine abbrechen, aber nicht darauf warten.
        Bisher wartete das Fenster bis zu 5 s je Faden, bis die Engine fort
        war - der erste Klick auf "Abbrechen" schien nichts zu tun, man
        klickte ein zweites Mal. Jetzt schliesst es sofort; die Faeden
        laufen im Hintergrund zu Ende (faden_nachlaufen).
        """
        self._zu = True
        for t in (self._echt_timer, self._v_timer, self._puls_timer):
            t.stop()
        for faden in self._echt_alle:
            faden.abbrechen()
        for faden in self._echt_alle:
            faden_nachlaufen(faden)

    def done(self, ergebnis):
        self._echt_beenden()
        super().done(ergebnis)

    def closeEvent(self, event):
        """Den Ladethread nicht im Hintergrund weiterlaufen lassen."""
        if self._lader is not None and self._lader.isRunning():
            faden_nachlaufen(self._lader)
        super().closeEvent(event)

    def werte(self):
        """Nur die angekreuzten Regler, als {id: Zahl}."""
        out = {}
        for kid, (chk, sl, _lbl, d) in self.regler.items():
            if chk.isChecked():
                out[kid] = sl.value() / float(10 ** d['dezimal'])
        if self.hl_wert() != "Off":
            # Die Vorschau kennt nur eine Staerke, nicht das Verfahren -
            # sie naehert alle Verfahren gleich an.
            out['_hl_staerke'] = 1.0
        return out

    def hl_wert(self):
        """Gewaehltes Verfahren der Lichter-Rekonstruktion, sonst 'Off'."""
        if self.cmb_hl is None or not self.chk_hl.isChecked():
            return "Off"
        return self.cmb_hl.currentData() or "Off"

    def _hl_pruefen(self, rgb_echt=None):
        """
        Warnt, wenn die hellsten Stellen farbig statt weiss sind.

        Mit einem Bild der Engine wird an diesem gemessen - dann zaehlt,
        was wirklich herauskommt. Sonst an der Naeherung, und die nur,
        wenn die Lichter im RAW ueberhaupt am Anschlag liegen.
        """
        if self.cmb_hl is None:
            return
        if rgb_echt is not None:
            anteil, am_bild, richtung = lichter_farbstich(rgb_echt, linear=False)
        elif self._basis is None or self._gezeigt_echt:
            return
        elif self._pegel < HL_PEGEL_SCHWELLE:
            anteil, am_bild, richtung = 0.0, 0.0, ""
        else:
            anteil, am_bild, richtung = lichter_farbstich(self._basis)
        if anteil <= 0.15 or am_bild <= 0.0002:
            self.lbl_hl_warnung.setVisible(False)
            return
        t = THEMES[self.parent().theme] if hasattr(self.parent(), 'theme') \
            else {'warn': '#8d7100'}
        self.lbl_hl_warnung.setText(self._t(
            f"⚠ {100 * anteil:.0f} % der hellsten Stellen sind "
            "rosa verfärbt",
            f"⚠ {100 * anteil:.0f} % of the brightest areas are "
            "pink-tinted"))
        self.lbl_hl_warnung.setStyleSheet(
            f"color: {t.get('warn', '#8d7100')}; font-weight: bold;")
        self.lbl_hl_warnung.setToolTip(self._t(
            f"Gemessen an {100 * am_bild:.2f} % der Bildfläche. "
            "Das ist der ausgebrannte Sonnenball: dort steht ein Kanal am "
            "Anschlag, die anderen nicht.\n"
            "Abhilfe: \u201eLichter rekonstruieren\u201c einschalten.",
            f"Measured over {100 * am_bild:.2f} % of the frame. This is "
            "the blown sun disc: one channel is at its limit there, the "
            "others are not.\nRemedy: switch on \u201creconstruct "
            "highlights\u201d."))
        self.lbl_hl_warnung.setVisible(True)


def entwickelte_vorschau(target_dir, dateien):
    """
    Die schon entwickelten Bilder zu einer RAW-Serie: {RAW: Bilddatei}.

    Pass 2 legt die Zwischenbilder in Purelapse/Deflickered_JPG ab und
    merkt sich, mit welchem Profilstand jedes entstand. Nur Bilder, deren
    Profil seitdem unveraendert ist, zeigen also, wie das Bild jetzt
    aussieht. Bei Lightroom zaehlt der Export, sofern er juenger ist als
    die XMP.
    """
    out = {}
    if not dateien or not is_raw_file(dateien[0]):
        return out
    if eng('kind') == 'lightroom':
        ordner = lr_export_ordner(target_dir)
        for f in dateien:
            q = lr_export_datei(ordner, nur_name(f))
            if q is None:
                continue
            try:
                if os.path.getmtime(q) >= os.path.getmtime(sidecar(f)):
                    out[f] = q
            except OSError:
                continue
        return out
    ordner = zwischen_ordner(target_dir)
    index = load_dev_index(ordner)
    if not index:
        return out
    for f in dateien:
        stamm = datei_stamm(f)
        eintrag = index.get(stamm)
        if not eintrag:
            continue
        tief = eintrag.endswith("|16")
        q = zw_datei(ordner, stamm, tief)
        if q is not None and eintrag == _dev_kennung(f, tief):
            out[f] = q
    return out


BILDLEISTE_KANTE = 480
BILDLEISTE_SPERRE = threading.Lock()


class BildleistenPause:
    """
    Haelt die Bildleiste im Hintergrund an, solange etwas anderes Vorrang
    hat - etwa der Dialog zum Oeffnen eines Ordners, der selbst Vorschaubilder
    laedt. Die Engine im Hintergrund (RapidRAW mit acht Faeden, darktable ...)
    braeuchte sonst Prozessor, Platte und Grafikkarte und braechte das
    System ins Stocken.

    Angehalten wird wirklich: laufende Engine-Prozesse samt ihren Kindern
    stehen still (prozess_anhalten), neue starten nicht, und auch das
    Einlesen fertiger Bilder wartet. Danach geht es dort weiter, wo es
    stand - nichts wird verworfen oder doppelt entwickelt.

    Mehrere Gruende koennen gleichzeitig gelten; weiter geht es erst, wenn
    der letzte weg ist.
    """

    def __init__(self):
        self._sperre = threading.Lock()
        self._gruende = set()
        self._prozesse = []
        self._frei = threading.Event()
        self._frei.set()

    def aktiv(self):
        return not self._frei.is_set()

    def an(self, grund):
        with self._sperre:
            erster = not self._gruende
            self._gruende.add(grund)
            if erster:
                self._frei.clear()
                for pr in self._lebende():
                    prozess_anhalten(pr)

    def aus(self, grund):
        with self._sperre:
            self._gruende.discard(grund)
            if not self._gruende and not self._frei.is_set():
                for pr in self._lebende():
                    prozess_fortsetzen(pr)
                self._frei.set()

    @contextlib.contextmanager
    def waehrend(self, grund):
        self.an(grund)
        try:
            yield
        finally:
            self.aus(grund)

    def prozess(self, pr):
        """Ein Engine-Prozess der Bildleiste - wird mit angehalten."""
        with self._sperre:
            self._prozesse = self._lebende()
            self._prozesse.append(pr)
            if self._gruende:
                prozess_anhalten(pr)

    def warten(self, abbruch=None):
        """Blockiert, solange angehalten. False: abgebrochen."""
        while not self._frei.wait(0.2):
            if abbruch and abbruch():
                return False
        return not (abbruch and abbruch())

    def _lebende(self):
        return [pr for pr in self._prozesse if pr.poll() is None]


BILDLEISTE_PAUSE = BildleistenPause()


def bildleiste_cache(f):
    """Ablage des von der Engine entwickelten Vorschaubildes eines Bildes.
    Der Name haengt an Engine und Inhalt der Begleitdatei: eine Aenderung
    ergibt ein neues Bild, ein Engine-Wechsel auch."""
    kennung = hashlib.sha1((engine_key() + "|" + os.path.abspath(f) + "|"
                            + arp_fingerprint(sidecar(f))).encode("utf-8")).hexdigest()[:24]
    return os.path.join(cache_ordner(), "bildleiste", kennung + ".jpg")


def _bildleiste_ablegen(f, img):
    """Verkleinert ablegen; Rueckgabe: Pfad oder None."""
    if img is None:
        return None
    if img.dtype != np.uint8:
        img = (img // 257).astype(np.uint8)
    h, w = img.shape[:2]
    fak = float(BILDLEISTE_KANTE) / max(h, w)
    if fak < 1.0:
        img = cv2.resize(img, (max(1, int(w * fak)), max(1, int(h * fak))),
                         interpolation=cv2.INTER_AREA)
    ok, daten = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        return None
    ziel = bildleiste_cache(f)
    try:
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        datei_atomar(ziel, daten.tobytes())
    except OSError:
        return None
    return ziel


def bildleiste_engine_entwickeln(cli, dateien, abbruch=None, prozess=None,
                                 pause=BILDLEISTE_PAUSE):
    """
    ART, RawTherapee, darktable: jedes Bild einzeln und gleich verkleinert
    entwickeln lassen - so wie die echte Vorschau im Keyframe-Dialog.
    Vorhandene (unveraenderte) werden nicht neu entwickelt.
    Rueckgabe: {RAW: Vorschaubild}
    """
    out = {}

    def melden(pr):
        if pause is not None:
            pause.prozess(pr)
        if prozess:
            prozess(pr)

    for f in dateien:
        if abbruch and abbruch():
            break
        z = bildleiste_cache(f)
        if os.path.exists(z):
            out[f] = z
            continue
        if pause is not None and not pause.warten(abbruch):
            break
        profil = read_arp_dict(sidecar(f))
        if not profile_is_complete(profil):
            continue
        e = engine_einzelbild(cli, f, profil, BILDLEISTE_KANTE, abbruch=abbruch,
                              prozess=melden, dt_ablage="darktable_bildleiste",
                              pausiert=pause.aktiv if pause is not None else None)
        pfad = _bildleiste_ablegen(f, e['bgr'])
        if pfad:
            out[f] = pfad
    return out


def bildleiste_rr_entwickeln(cli, dateien, abbruch=None, pause=BILDLEISTE_PAUSE):
    """
    Laesst RapidRAW die Bilder fuer die Bildleiste entwickeln und legt sie
    verkleinert ab. Vorhandene (unveraenderte) werden nicht neu entwickelt.
    Rueckgabe: {RAW: Vorschaubild}
    """
    out, fehlt = {}, []
    for f in dateien:
        z = bildleiste_cache(f)
        (out.__setitem__(f, z) if os.path.exists(z) else fehlt.append(f))
    if not fehlt:
        return out
    ablage = os.path.dirname(bildleiste_cache(fehlt[0]))
    os.makedirs(ablage, exist_ok=True)
    arbeit = tempfile.mkdtemp(prefix="bildleiste_", dir=ablage)
    try:
        try:
            rr_export_lauf(cli, fehlt, arbeit, quality=90, abbruch=abbruch,
                           pausiert=pause.aktiv if pause is not None else None,
                           prozess=pause.prozess if pause is not None else None)
        except (RrAbbruch, RrStillstand, OSError):
            pass
        for f in fehlt:
            q = zw_datei(arbeit, nur_name(f))
            pfad = _bildleiste_ablegen(f, bild_lesen(q) if q else None)
            if pfad:
                out[f] = pfad
    finally:
        shutil.rmtree(arbeit, ignore_errors=True)
    return out


class BildleisteEntwickelt(QtCore.QThread):
    """
    Ersetzt in der Bildleiste das eingebettete Kamerabild durch das, was
    die Engine daraus macht:
      - nach Pass 2 die entwickelten Zwischenbilder (alle Engines; bei
        Lightroom der Export), solange das Profil unveraendert ist
      - die Keyframes, entwickelt von der Engine selbst (RapidRAW, ART,
        RawTherapee, darktable) - so sieht man den Look schon vor Pass 1.
        Lightroom laesst sich nicht aufrufen.
    """
    bild = QtCore.pyqtSignal(str, QtGui.QImage, str)
    # Bei einem Lauf ueber alle Bilder: die Namen, die ein Engine-Bild
    # behalten bzw. bekommen. Alle anderen gehen zurueck aufs Kamerabild -
    # etwa nach Pass 1, wenn die Zwischenbilder nicht mehr aktuell sind.
    bestand = QtCore.pyqtSignal(object)

    def __init__(self, target_dir, dateien, roi_rel=None, cli="", nur=None):
        super().__init__()
        self.target_dir = target_dir
        self.dateien = list(dateien)
        self.roi_rel = roi_rel
        self.cli = cli
        self.nur = set(nur) if nur else None
        self._abort = False
        self._proc = None

    def abbrechen(self):
        self._abort = True
        prozess_beenden(self._proc)

    def _senden(self, f, pfad, quelle):
        # Die Kachel ist 128 Pixel breit: ein JPG gleich verkleinert
        # einlesen (ein Achtel der Kantenlaenge, spart Zeit und Speicher)
        img = None
        if pfad.lower().endswith((".jpg", ".jpeg")):
            try:
                img = bild_datei_lesen(pfad, cv2.IMREAD_REDUCED_COLOR_8)
            except (OSError, ValueError):
                img = None
        if img is None:
            img = bild_lesen(pfad)
        if img is None or self._abort:
            return
        if img.dtype != np.uint8:
            img = (img // 257).astype(np.uint8)
        kachel = np.ascontiguousarray(kachel_bauen(img, self.roi_rel)[0])
        if not kachel_gueltig(kachel):
            return
        h, w, ch = kachel.shape
        qimg = QtGui.QImage(kachel.data, w, h, ch * w, QtGui.QImage.Format_RGB888).copy()
        self.bild.emit(bild_name(f), qimg, quelle)

    def run(self):
        try:
            dateien = [f for f in self.dateien
                       if self.nur is None or bild_name(f) in self.nur]
            fertig = entwickelte_vorschau(self.target_dir, dateien)
            art = eng('kind')
            kf = []
            if art in ('ini', 'darktable', 'rapidraw') and engine_vorhanden(self.cli):
                kf = [f for f in dateien if f not in fertig and check_is_keyframe(sidecar(f))]
                if art == 'rapidraw':
                    kf = [f for f in kf if rr_sidecar_bereit(sidecar(f))[0]]
                else:
                    kf = [f for f in kf if profile_is_complete(read_arp_dict(sidecar(f)))]
            if self.nur is None:
                self.bestand.emit({bild_name(f) for f in list(fertig) + kf})
            for f, pfad in fertig.items():
                if self._abort or not BILDLEISTE_PAUSE.warten(lambda: self._abort):
                    return
                self._senden(f, pfad, 'pass2')
            if not kf or self._abort:
                return
            # Nacheinander, nie zwei Laeufe gleichzeitig: ein neuer Stern
            # startet einen eigenen Faden, waehrend der erste vielleicht
            # noch entwickelt - darktable-cli vertraegt keine zwei Aufrufe
            # mit demselben Konfigurationsordner, und RapidRAW teilt sich
            # die Grafikkarte besser mit sich selbst.
            with BILDLEISTE_SPERRE:
                if self._abort or not BILDLEISTE_PAUSE.warten(lambda: self._abort):
                    return
                if art == 'rapidraw':
                    bilder = bildleiste_rr_entwickeln(self.cli, kf,
                                                      abbruch=lambda: self._abort)
                else:
                    bilder = bildleiste_engine_entwickeln(
                        self.cli, kf, abbruch=lambda: self._abort,
                        prozess=lambda pr: setattr(self, '_proc', pr))
            for f, pfad in bilder.items():
                if self._abort or not BILDLEISTE_PAUSE.warten(lambda: self._abort):
                    return
                self._senden(f, pfad, 'engine')
        except Exception:
            # Nur eine Ansicht: geht etwas schief, bleibt das Kamerabild
            pass


def kachel_gueltig(kachel):
    """
    Taugt dieses Bild fuer ein QImage?

    QImage liest die Bytes des Arrays unmittelbar aus dem Speicher. Stimmen
    Form, Typ oder Laenge nicht, liest es ueber den Puffer hinaus - und das
    Programm stuerzt ohne Fehlermeldung ab (Speicherzugriffsfehler). Bei
    Bildern aus dem Zwischenspeicher lohnt die Pruefung: Was dort steht,
    stammt moeglicherweise aus einer anderen Fassung.
    """
    try:
        return bool(kachel is not None and kachel.ndim == 3
                    and kachel.shape[0] > 0 and kachel.shape[1] > 0
                    and kachel.shape[2] == 3 and kachel.dtype == np.uint8
                    and kachel.flags['C_CONTIGUOUS']
                    and kachel.nbytes == kachel.shape[0] * kachel.shape[1] * 3)
    except AttributeError:
        return False


def vorschau_datei(target_dir):
    """Die Zwischenspeicher-Datei eines Bilderordners."""
    kennung = hashlib.sha1(os.path.abspath(target_dir).encode("utf-8")).hexdigest()[:24]
    return os.path.join(cache_ordner(), "vorschau", kennung + ".db")


def vorschau_cache_begrenzen(grenze=None):
    """Nur die zuletzt benutzten Ordner behalten - der Zwischenspeicher
    soll nicht unbegrenzt wachsen."""
    ordner = os.path.join(cache_ordner(), "vorschau")
    try:
        dateien = [os.path.join(ordner, n) for n in os.listdir(ordner)
                   if n.endswith(".db")]
    except OSError:
        return
    grenze = VorschauSpeicher.ORDNER_GRENZE if grenze is None else grenze
    if len(dateien) <= grenze:
        return
    def alter(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0
    for p in sorted(dateien, key=alter)[:len(dateien) - grenze]:
        for endung in ("", "-wal", "-shm"):
            try:
                os.remove(p + endung)
            except OSError:
                pass


class VorschauSpeicher:
    """
    Zwischenspeicher der Bildleiste, einer je Bilderordner.

    Zu jedem Bild merkt er sich das kleine Vorschaubild (128 x 85) und
    was daran gemessen wurde, dazu die Aufnahmedaten aus dem EXIF. Beim
    naechsten Oeffnen desselben Ordners muessen die RAW-Dateien nicht
    noch einmal angefasst werden - aus Minuten werden Sekunden.

    Die Datei liegt nicht beim Bilderordner, sondern im Zwischenspeicher
    von Purelapse (cache_ordner()): so entsteht beim blossen Ansehen kein
    Ordner neben den Bildern, und auch Bilder auf einer schreibgeschuetzten
    Speicherkarte lassen sich merken. Weggeworfen werden darf sie
    jederzeit - dann liest Purelapse die Bilder einmal neu.

    Ein Eintrag gilt, solange Groesse und Zeitstempel der Datei passen.
    Aendert sich der Messbereich, bleibt das kleine Bild gueltig; die
    Messwerte werden daraus neu gerechnet.

    Alles ist best effort: laesst sich die Datei nicht anlegen oder
    lesen, liest Purelapse die Bilder wie eh und je.
    """
    # Aufbau der Tabelle. Wird diese Zahl erhoeht, verwirft Purelapse jeden
    # vorhandenen Zwischenspeicher und liest die Bilder einmal neu. Das ist
    # immer dann noetig, wenn sich aendert, WAS in den Spalten steht - sonst
    # liest eine neue Fassung alte Eintraege falsch.
    STAND = 2
    BUENDEL = 64              # so viele Eintraege je Schreibvorgang
    ORDNER_GRENZE = 60        # so viele Ordner bleiben gemerkt

    def __init__(self, target_dir, schreiben=True):
        self.db = None
        self.offen = []
        self.ordner = target_dir
        self.schreiben = bool(schreiben)
        self._oeffnen(anlegen=False)

    def _oeffnen(self, anlegen):
        """Oeffnet die Datei; angelegt wird sie erst, wenn der erste
        Eintrag geschrieben wird - ein Ordner, den jemand nur ansieht,
        bekommt keinen Purelapse-Ordner."""
        if os.environ.get("PURELAPSE_OHNE_ZWISCHENSPEICHER"):
            # Notausgang: Purelapse liest die Bilder dann jedes Mal neu.
            # Langsamer, aber unabhaengig von allem, was gemerkt wurde.
            return False
        if self.db is not None:
            return self.db is not None
        try:
            pfad = vorschau_datei(self.ordner)
            if not anlegen and not os.path.exists(pfad):
                return False
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            self.db = sqlite3.connect(pfad)
            if not self.schreiben:
                # Diese Verbindung gehoert dem Fenster und liest nur
                # Vorschaubilder nach. Geschrieben wird gleichzeitig aus dem
                # Hintergrundlauf - also hier nichts anlegen, nichts verwerfen
                # und nichts aendern, sonst arbeiten zwei Verbindungen
                # gleichzeitig am Aufbau derselben Datei.
                self.db.execute("PRAGMA query_only=1")
                nr = self.db.execute("SELECT nr FROM stand").fetchone()
                if nr is None or nr[0] != self.STAND:
                    self.schliessen()
                return self.db is not None
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS stand (nr INTEGER)")
            nr = self.db.execute("SELECT nr FROM stand").fetchone()
            if nr is None or nr[0] != self.STAND:
                self.db.execute("DROP TABLE IF EXISTS bilder")
                self.db.execute("DELETE FROM stand")
                self.db.execute("INSERT INTO stand (nr) VALUES (?)", (self.STAND,))
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS bilder ("
                "name TEXT PRIMARY KEY, mtime REAL, groesse INTEGER, roi TEXT,"
                " luma REAL, wb REAL, clip REAL, hl_bunt REAL, klein BLOB,"
                " shutter REAL, iso INTEGER, blende REAL, zeit TEXT)")
            self.db.commit()
        except (sqlite3.Error, OSError):
            self.schliessen()
        return self.db is not None

    @staticmethod
    def _roi_text(roi_rel):
        return "" if not roi_rel else ",".join(f"{float(v):.4f}" for v in roi_rel)

    def _schluessel(self, pfad):
        """Der Name, unter dem ein Bild gemerkt wird - bei Unterordnern
        der Weg dorthin, sonst gaebe es zwei Bilder gleichen Namens."""
        try:
            rel = os.path.relpath(pfad, self.ordner)
        except ValueError:
            rel = os.path.basename(pfad)
        return rel.replace(os.sep, "/")

    @staticmethod
    def _stempel(pfad):
        try:
            s = os.stat(pfad)
            return float(s.st_mtime), int(s.st_size)
        except OSError:
            return None, None

    def lesen(self, files):
        """
        {Datei: Eintrag} fuer alle Bilder, die unveraendert sind - ohne die
        Vorschaubilder selbst. Die holt 'bilder_holen' spaeter in Haeppchen:
        bei 40.000 Bildern waeren es sonst einige hundert Megabyte auf
        einmal im Arbeitsspeicher.
        """
        if self.db is None:
            return {}
        gesucht = {self._schluessel(f): f for f in files}
        aus = {}
        try:
            for z in self.db.execute(
                    "SELECT name, mtime, groesse, roi, luma, wb, clip, hl_bunt,"
                    " shutter, iso, blende, zeit FROM bilder"):
                f = gesucht.get(z[0])
                if f is None:
                    continue
                mtime, groesse = self._stempel(f)
                if groesse is None or groesse != z[2] or abs(mtime - z[1]) > 0.001:
                    continue
                aus[f] = {'name': z[0], 'roi': z[3],
                          'werte': {'luma': z[4], 'wb': z[5],
                                    'clip': z[6], 'hl_bunt': z[7]},
                          'klein': None,
                          'exif': {'shutter': z[8] or 0.0, 'iso': z[9] or 0,
                                   'aperture': z[10] or 0.0, 'time': z[11] or ""}}
        except (sqlite3.Error, ValueError):
            return {}
        return aus

    def bild_holen(self, name):
        """Das gemerkte Vorschaubild eines Bildes (PNG-Bytes) oder None."""
        if self.db is None:
            return None
        try:
            z = self.db.execute("SELECT klein FROM bilder WHERE name = ?",
                                (name,)).fetchone()
        except sqlite3.Error:
            return None
        return z[0] if z else None

    def bilder_holen(self, eintraege):
        """Die Vorschaubilder zu einigen Eintraegen nachladen (siehe lesen)."""
        offen = [e for e in eintraege if e is not None and e.get('klein') is None]
        if self.db is None or not offen:
            return
        nach_namen = {}
        for e in offen:
            nach_namen.setdefault(e['name'], []).append(e)
        namen = list(nach_namen)
        try:
            for i in range(0, len(namen), 200):
                teil = namen[i:i + 200]
                frage = ",".join("?" * len(teil))
                for name, klein in self.db.execute(
                        f"SELECT name, klein FROM bilder WHERE name IN ({frage})", teil):
                    for e in nach_namen.get(name, ()):
                        e['klein'] = klein
        except sqlite3.Error:
            pass

    def merken(self, pfad, roi_rel, daten, klein, exif=None):
        """Einen Eintrag vormerken; geschrieben wird gebuendelt."""
        if not self.schreiben or klein is None or daten is None:
            return
        ok, kodiert = cv2.imencode(".png", klein, [cv2.IMWRITE_PNG_COMPRESSION, 6])
        if not ok:
            return
        mtime, groesse = self._stempel(pfad)
        if groesse is None:
            return
        e = exif or {}
        self.offen.append((self._schluessel(pfad), mtime, groesse,
                           self._roi_text(roi_rel), float(daten.get('luma', 0.0)),
                           float(daten.get('wb', 0.0)), float(daten.get('clip', 0.0)),
                           float(daten.get('hl_bunt', 0.0)), sqlite3.Binary(kodiert.tobytes()),
                           float(e.get('shutter', 0.0) or 0.0), int(e.get('iso', 0) or 0),
                           float(e.get('aperture', 0.0) or 0.0), str(e.get('time', "") or "")))
        if len(self.offen) >= self.BUENDEL:
            self.sichern()

    def sichern(self):
        if not self.offen:
            return
        if self.db is None and not self._oeffnen(anlegen=True):
            self.offen = []
            return
        try:
            self.db.executemany("INSERT OR REPLACE INTO bilder VALUES "
                                "(?,?,?,?,?,?,?,?,?,?,?,?,?)", self.offen)
            self.db.commit()
        except sqlite3.Error:
            pass
        self.offen = []

    def aufraeumen(self, files):
        """Eintraege von Bildern loeschen, die es nicht mehr gibt."""
        self.sichern()
        if self.db is None:
            return
        namen = {self._schluessel(f) for f in files}
        try:
            alt = [z[0] for z in self.db.execute("SELECT name FROM bilder")
                   if z[0] not in namen]
            if alt:
                self.db.executemany("DELETE FROM bilder WHERE name = ?",
                                    [(n,) for n in alt])
                self.db.commit()
        except sqlite3.Error:
            pass

    def schliessen(self):
        self.sichern()
        try:
            if self.db is not None:
                self.db.close()
        except sqlite3.Error:
            pass
        self.db = None


def vorschau_aus_speicher(eintrag, roi_rel, is_kf):
    """Kachel und Messwerte aus einem Eintrag des Zwischenspeichers."""
    try:
        klein = bild_dekodieren(eintrag['klein'], cv2.IMREAD_COLOR)
    except Exception:
        klein = None
    if klein is None:
        return None, None
    passt = eintrag.get('roi') == VorschauSpeicher._roi_text(roi_rel)
    return kachel_aus_klein(klein, roi_rel, is_kf,
                            eintrag['werte'] if passt else None)


class GalleryWorker(QtCore.QThread):
    scan_done = QtCore.pyqtSignal(int, int, list, list, int)
    # Die Bilder standen nach Namen in einer anderen Reihenfolge als nach
    # Aufnahmezeit - hier kommen sie richtig sortiert zurueck.
    reihenfolge = QtCore.pyqtSignal(list, list)
    gaps_found = QtCore.pyqtSignal(list, list)
    curves_ready = QtCore.pyqtSignal(dict)
    status = QtCore.pyqtSignal(str)
    progress = QtCore.pyqtSignal(int, int)
    image_ready = QtCore.pyqtSignal(int, str, QtGui.QImage, object)
    finished_loading = QtCore.pyqtSignal()

    def __init__(self, target_dir, roi_rel=None, lang='de', tief=False):
        super().__init__()
        self.target_dir = target_dir
        self.roi_rel = roi_rel
        self.lang = lang
        self.tief = bool(tief)
        self._abort = False
        # Gesetzt von der Oberflaeche: hoechstens so viele Bilder unterwegs,
        # wie sie Marken vergibt; jede fertige Kachel gibt eine zurueck.
        self.gegendruck = None

    def _warten_auf_platz(self):
        """Wartet, bis die Oberflaeche wieder Platz fuer ein Bild hat.
        Nach 5 s geht es trotzdem weiter - ein verlorenes Signal darf das
        Einlesen nicht anhalten."""
        takt = self.gegendruck
        if takt is None:
            return
        ende = time.monotonic() + 5.0
        while not takt.acquire(timeout=0.1):
            if self._abort or time.monotonic() > ende:
                return

    def run(self):
        d = self.target_dir
        jpg = find_jpg_files(d, self.tief)
        nef = find_raw_files(d, self.tief)
        if self._abort:
            return
        files = nef if len(nef) > 0 else jpg
        if len(files) == 0:
            self.scan_done.emit(len(jpg), len(nef), jpg, nef, 0)
            return
        # Keyframe-Sterne einmal lesen und weiterreichen, statt sie fuer
        # jedes Bild ein zweites Mal aus der Begleitdatei zu holen.
        sterne = [check_is_keyframe(sidecar(f)) for f in files]
        self.scan_done.emit(len(jpg), len(nef), jpg, nef, sum(sterne))
        # Was beim letzten Mal schon gelesen wurde
        speicher = VorschauSpeicher(d)
        bekannt = speicher.lesen(files)
        # EXIF fuer die Kurven und die Sonnenstands-Berechnung
        exif_neu = {}
        exif_kopf = ("Reading capture data" if self.lang == 'en'
                     else "Lese Aufnahmedaten")
        exif_start = time.time()

        def exif_melden(fertig, gesamt):
            # False heisst abbrechen - beim Schliessen des Fensters soll
            # das Lesen nicht noch Minuten weiterlaufen.
            if self._abort:
                return False
            self.status.emit(fortschritt_text(exif_kopf, fertig, gesamt,
                                              exif_start, lang=self.lang))
            self.progress.emit(fertig, gesamt)
            return True

        try:
            exif = scan_exif(files, bekannt={f: e['exif'] for f, e in bekannt.items()},
                             melden=exif_melden)
            exif_neu = exif.get('daten', {})
            # Reihenfolge der Aufnahme schlaegt Reihenfolge der Namen
            folge = reihenfolge_nach_zeit(exif['times'])
            if folge:
                files = [files[i] for i in folge]
                sterne = [sterne[i] for i in folge]
                exif = exif_umordnen(exif, folge)
                if files and files[0].lower().endswith((".jpg", ".jpeg")):
                    jpg = list(files)
                else:
                    nef = list(files)
                self.reihenfolge.emit(list(jpg), list(nef))
            self.curves_ready.emit({'ev': exif['ev'], 'interval': exif['interval'],
                                    'times': exif['times']})
            gaps, basis = find_sequence_gaps(exif['times'])
            if gaps or (basis[2] > 0 and basis[2] > basis[0] * 1.5):
                self.gaps_found.emit(gaps, basis)
        except Exception:
            pass
        if self._abort:
            speicher.schliessen()
            return
        en = self.lang == 'en'
        if len(bekannt) >= len(files):
            kopf = "Gallery from the cache" if en else "Bildleiste aus dem Zwischenspeicher"
        elif bekannt:
            kopf = (f"Reading images ({len(bekannt)} from the cache)" if en
                    else f"Lese Bilder ein ({len(bekannt)} aus dem Zwischenspeicher)")
        else:
            kopf = "Reading images" if en else "Lese Bilder ein"
        workers = max(1, multiprocessing.cpu_count() - 1)
        tasks = [[f, self.roi_rel, sterne[i], bekannt.get(f)]
                 for i, f in enumerate(files)]
        total = len(tasks)
        start_time = time.time()
        # Die gemerkten Vorschaubilder kommen haeppchenweise aus dem
        # Zwischenspeicher, immer ein Stueck vor der Bildleiste her.
        HAEPPCHEN = 256
        speicher.bilder_holen([a[3] for a in tasks[:HAEPPCHEN]])
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            results = executor.map(process_single_thumb, tasks)
            for i, (f, combined_img, daten, klein) in enumerate(results):
                if i % HAEPPCHEN == 0:
                    speicher.bilder_holen(
                        [a[3] for a in tasks[i + HAEPPCHEN:i + 2 * HAEPPCHEN]])
                    for a in tasks[max(0, i - HAEPPCHEN):max(0, i - 1)]:
                        if a[3] is not None:
                            a[3]['klein'] = None       # Speicher wieder freigeben
                if klein is not None:
                    speicher.merken(f, self.roi_rel, daten, klein, exif_neu.get(f))
                if self._abort:
                    # map() hat alle Bilder schon eingereiht. Ohne das
                    # Streichen wartete das Ende des with-Blocks, bis jedes
                    # gelesen ist - beim Schliessen des Fensters lief der
                    # Lader dann weiter, waehrend Python schon aufraeumte,
                    # und das Programm stuerzte beim Beenden ab.
                    executor.shutdown(wait=False, cancel_futures=True)
                    break
                if combined_img is not None and daten is not None:
                    combined_img = np.ascontiguousarray(combined_img)
                    if not kachel_gueltig(combined_img):
                        # Kommt aus dem Zwischenspeicher einer anderen
                        # Fassung: lieber ohne Bild weiter als abstuerzen.
                        continue
                    h, w, ch = combined_img.shape
                    bpl = ch * w
                    qimg = QtGui.QImage(combined_img.data, w, h, bpl, QtGui.QImage.Format_RGB888).copy()
                    name = bild_name(f, self.target_dir if self.tief else None)
                    self._warten_auf_platz()
                    self.image_ready.emit(i, name, qimg, daten)
                done = i + 1
                self.status.emit(fortschritt_text(kopf, done, total,
                                                  start_time, lang=self.lang))
                self.progress.emit(done, total)
        if not self._abort:
            speicher.aufraeumen(files)
        speicher.schliessen()
        vorschau_cache_begrenzen()
        self.finished_loading.emit()


# ==========================================================================
#  WORKER-THREAD  (Render-Prozess)
# ==========================================================================
class Worker(QtCore.QThread):
    log = QtCore.pyqtSignal(str)
    # Geht nur in die Protokolldatei, nicht ins Fenster: Einzelheiten,
    # die man beim Nachsehen braucht und beim Zuschauen nicht.
    nur_datei = QtCore.pyqtSignal(str)
    status = QtCore.pyqtSignal(str)
    progress = QtCore.pyqtSignal(int, int)
    finished_ok = QtCore.pyqtSignal(str)
    failed = QtCore.pyqtSignal(str)
    output_ready = QtCore.pyqtSignal(str)
    # Anzahl betroffener Bilder, Gesamtzahl, [(Index, Anteil), ...]
    clip_report = QtCore.pyqtSignal(int, int, list)

    def __init__(self, params):
        super().__init__()
        self.p = params
        self._abort = False
        # Entwickeln in mehreren Unterordnern: Stand und Gesamtzahl ueber
        # alle Gruppen (siehe _render_with_engine)
        self._dev_vorher = 0
        self._dev_gesamt = None
        self._dev_letzte = True

    def cancel(self):
        self._abort = True

    def _t(self, de, en):
        """Text in der Sprache der Oberflaeche - fuer Fehlermeldungen, die
        als Dialog beim Benutzer ankommen."""
        return en if self.p.get('lang') == 'en' else de

    def _check_abort(self):
        if self._abort:
            raise RuntimeError(self._t("Vom Benutzer abgebrochen.", "Cancelled by user."))

    def _anker_im_bild(self, breite, hoehe, zoom, idx=0):
        """Mitte und halbe Groesse des Rahmens nach der Stabilisierung.

        Er steht fest an seiner Stelle aus dem ersten Bild - das ist ja
        der Sinn der Sache. Der Zoom gegen die freien Raender zieht ihn
        noch von der Bildmitte weg und macht ihn ebenso groesser.
        """
        anker = self.p.get('hyper_anker')
        if not anker:
            return None
        # Wird nicht streng festgehalten, wandert das Objekt im Bild. Die
        # Unschaerfe muss ihm folgen, sonst liegt der scharfe Fleck bald
        # neben dem Objekt.
        wandern = getattr(self, '_hyper_wandern', None)
        return anker_lage(breite, hoehe, anker, zoom,
                          wandern[idx] if wandern and idx < len(wandern)
                          else (0.0, 0.0))

    def _stillstand_text(self, stand):
        """Was zu tun ist, wenn RapidRAW stehen bleibt.

        Zwei verschiedene Faelle, und der Unterschied ist der ganze
        Wert der Meldung. Kam ueberhaupt kein Bild, ist meist die
        Fassung zu alt. Blieb es mittendrin stehen, kann das gar nicht
        die Ursache sein - dann nuetzt der Hinweis auf die Fassung
        nichts und schickt nur in die falsche Richtung.
        """
        minuten = RR_STILLSTAND_SEK // 60
        kopf = self._t(
            f"RapidRAW hat seit {minuten} Minuten kein Bild geliefert und "
            "wurde beendet.",
            f"RapidRAW has not delivered an image for {minuten} minutes and "
            "was stopped.")
        if not stand.fertig:
            return kopf + self._t(
                "\n\nEs kam kein einziges Bild an. Entwickeln ohne Oberfläche "
                "(„RapidRAW export“) gibt es ab RapidRAW 1.6; hat sich ein "
                "RapidRAW-Fenster geöffnet, ist die Fassung zu alt.",
                "\n\nNot a single image arrived. Developing without the "
                "interface (“RapidRAW export”) exists from RapidRAW 1.6; if a "
                "RapidRAW window opened, the version is too old.")
        namen = ", ".join(stand.offen[:3])
        mehr = (self._t(f" (und {len(stand.offen) - 3} weitere)",
                        f" (and {len(stand.offen) - 3} more)")
                if len(stand.offen) > 3 else "")
        return kopf + self._t(
            f"\n\n{stand.fertig} von {stand.gesamt} Bildern waren fertig, "
            "es blieb also mittendrin stehen. An der RapidRAW-Fassung liegt "
            f"es damit nicht.\n\nAls Nächstes stand an: {namen}{mehr}. Öffne "
            "dieses Bild einmal von Hand in RapidRAW - bleibt es auch dort "
            "hängen, liegt es am Bild. Sonst ist meist der Arbeitsspeicher "
            "knapp geworden; dann hilft, weniger Bilder gleichzeitig "
            "entwickeln zu lassen.\n\nDie fertigen Bilder bleiben erhalten, "
            "der nächste Lauf setzt dort auf.",
            f"\n\n{stand.fertig} of {stand.gesamt} images were finished, so "
            "it stopped midway. The RapidRAW version is therefore not the "
            f"cause.\n\nNext in line was: {namen}{mehr}. Open that image in "
            "RapidRAW by hand - if it hangs there too, the image is the "
            "problem. Otherwise memory has usually run short; developing "
            "fewer images at a time helps.\n\nThe finished images are kept, "
            "the next run resumes there.")

    def _versatz_anwenden(self, img, stab_diffs, idx):
        """Schiebt ein Bild um den gemessenen Versatz und zoomt dabei.

        Eine Stelle fuer alle, die das brauchen: den Videobau und die
        Schnellvorschau. Die Rechnung hat eine Feinheit, die man leicht
        falsch macht (siehe unten), und die soll nicht zweimal im
        Programm stehen.

        Rueckgabe: (Bild, Ankerlage). Die Ankerlage braucht die
        Hintergrundunschaerfe, um dem Objekt zu folgen; ohne Hyperlapse
        ist sie None.
        """
        if stab_diffs is None or idx >= len(stab_diffs):
            return img, None
        dx, dy, da = stab_diffs[idx]
        # Die Stabilisierung nimmt feste 3 Prozent. Beim Hyperlapse
        # wandert das Bild viel weiter, dort wird aus der Spur
        # gerechnet - genau so viel wie noetig.
        zoom = float(getattr(self, '_stab_zoom', 1.03) or 1.03)
        h, w = img.shape[:2]
        return (versatz_anwenden(img, dx, dy, da, zoom),
                self._anker_im_bild(w, h, zoom, idx))

    def _versatz_bestimmen(self, video_files, lesen=None, immer=False):
        """Hyperlapse oder Stabilisierung - beide verschieben die Bilder.

        Eine Stelle fuer beide Renderstrecken, die JPG- und die
        RAW-Strecke. Vorher stand diese Entscheidung zweimal im
        Programm, und beim Einbau des Hyperlapse bekam nur die eine
        Strecke ihn ab: Wer RAW entwickelte, sah nichts davon und
        bekam nicht einmal eine Meldung. Kommt einmal eine dritte
        Strecke dazu, kann sie es nicht mehr vergessen.
        """
        p = self.p
        # 'immer' ist fuer die Schnellvorschau: Die baut ihr Video
        # unabhaengig davon, ob am Ende eines gerendert werden soll. Ohne
        # das bliebe sie bei abgeschaltetem Video wieder unstabilisiert -
        # und wieder ohne ein Wort darueber.
        if not (p['make_video'] or immer):
            return None
        if p.get('hyper_anker'):
            self.log.emit(self._t("\n> Hyperlapse: verfolge den Ankerpunkt...",
                                  "\n> Hyperlapse: tracking the anchor..."))
            versatz, verloren, masse, abgleich = hyperlapse_spur(
                video_files, p['hyper_anker'], self.status, self.progress,
                self._check_abort, lesen)
            versatz, self._hyper_wandern = hyperlapse_festigkeit(
                versatz, float(p.get('hyper_fest', 100)) / 100.0)
            self._hyper_melden(versatz, verloren, len(video_files), masse,
                               abgleich)
            return versatz
        if p['stabilize']:
            self.log.emit(self._t("\n> F\u00fchre Optische Stabilisierung durch...",
                                  "\n> Running optical stabilisation..."))
            return calculate_stabilization(video_files, self.status,
                                           self.progress, self._check_abort,
                                           lesen)
        return None

    def _marken_protokollieren(self, abgleich):
        """Schreibt jede einzelne Marke in die Protokolldatei.

        Im Fenster steht nur die Bilanz. Wandert der Anker im fertigen
        Video doch an einer Stelle, will man aber wissen, welche Marke
        dort was gemessen hat und ueber welche Stufe sie es gefunden
        hat - bei hundert Marken sind das hundert Zeilen, und die
        gehoeren in die Datei und nicht vor die Augen.
        """
        marken = abgleich.get('marken') or []
        if not marken:
            return
        kopf = self._t(
            "Marken der Driftkorrektur (Bild, Stufe, gemessene "
            "Berichtigung in Bildpunkten):",
            "Drift correction checks (frame, stage, measured adjustment "
            "in pixels):")
        stufe = {'erstes': self._t("erstes Bild", "first frame"),
                 'letzter': self._t("letzter Abgleich", "last check")}
        zeilen = [kopf]
        for nr, woher, dx, dy in marken:
            zeilen.append(f"    {nr:6d}  {stufe.get(woher, str(woher)):<16}"
                          f"{dx:+8.2f} {dy:+8.2f}")
        sprung = abgleich.get('sprung_roh', 0.0)
        if sprung:
            zeilen.append(self._t(
                f"    größter Unterschied zwischen zwei Marken vor dem "
                f"Glätten: {sprung:.2f} Bildpunkte",
                f"    largest difference between two checks before "
                f"smoothing: {sprung:.2f} pixels"))
        self.nur_datei.emit("\n".join(zeilen))

    def _hyper_melden(self, versatz, verloren, anzahl, masse, abgleich=None):
        """Sagt, wie weit das Bild wandert - und wo die Spur abriss."""
        self._stab_zoom = hyperlapse_zoom(versatz, *masse)
        weg = max((abs(v[0]) + abs(v[1])) for v in versatz) if versatz else 0
        beschnitt = (1.0 - 1.0 / self._stab_zoom) * 100.0
        self.log.emit(self._t(
            f"> Ankerpunkt verfolgt: größter Weg {weg:.0f} Bildpunkte, "
            f"dafür werden {beschnitt:.1f} % vom Rand beschnitten.",
            f"> Anchor tracked: largest shift {weg:.0f} pixels, "
            f"{beschnitt:.1f} % of the border is cropped for it."))
        if self._stab_zoom >= HYPERLAPSE_MAX_ZOOM - 1e-6:
            self.log.emit(self._t(
                "> ACHTUNG: Der Ankerpunkt wandert weiter, als sich ausgleichen "
                "lässt. Das Bild bleibt am Rand stehen - setze den Anker auf "
                "etwas, das sich weniger bewegt, oder nimm eine kuerzere Strecke.",
                "> WARNING: the anchor moves further than can be compensated. "
                "The image will stick at the border - pick an anchor that moves "
                "less, or use a shorter stretch."))
        # Was mit dem Hintergrund geschieht, gehoert ins Protokoll. Sonst
        # sucht man im fertigen Video nach einer Wirkung und weiss nicht,
        # ob sie ausblieb oder nie eingestellt war.
        if abgleich and abgleich.get('versuche'):
            if abgleich['punkte']:
                quelle = abgleich.get('quelle', {})
                woher = self._t(
                    f"{quelle.get('erstes', 0)} gegen das erste Bild, "
                    f"{quelle.get('letzter', 0)} gegen den letzten Abgleich",
                    f"{quelle.get('erstes', 0)} against the first frame, "
                    f"{quelle.get('letzter', 0)} against the last check")
                self.log.emit(self._t(
                    f"> Driftkorrektur: {abgleich['punkte']} von "
                    f"{abgleich['versuche']} Abgleichen haben gegriffen "
                    f"({woher}); größte Berichtigung "
                    f"{abgleich['korrektur']:.1f} Bildpunkte.",
                    f"> Drift correction: {abgleich['punkte']} of "
                    f"{abgleich['versuche']} checks succeeded ({woher}); "
                    f"largest adjustment {abgleich['korrektur']:.1f} pixels."))
                aus = abgleich.get('ausreisser', 0.0)
                if aus >= 0.5:
                    self.log.emit(self._t(
                        f"> Eine Marke lag {aus:.1f} Bildpunkte neben ihren "
                        f"Nachbarn und wurde von ihnen überstimmt.",
                        f"> One check was {aus:.1f} pixels away from its "
                        f"neighbours and was outvoted by them."))
                if abgleich.get('gebremst_bilder'):
                    self.log.emit(self._t(
                        f"> Die Korrektur wollte stellenweise "
                        f"{abgleich.get('gebremst_faktor', 0):.0f}-mal so "
                        f"schnell wandern wie erlaubt und wurde auf "
                        f"{abgleich['gebremst_bilder']} Bildern gebremst.",
                        f"> In places the correction tried to move "
                        f"{abgleich.get('gebremst_faktor', 0):.0f} times "
                        f"faster than allowed and was slowed down on "
                        f"{abgleich['gebremst_bilder']} frames."))
                self._marken_protokollieren(abgleich)
            else:
                self.log.emit(self._t(
                    "> Driftkorrektur: Keiner der Abgleiche hat gegriffen - "
                    "die Szene aendert sich wohl zu stark. Verfolgt wird wie "
                    "bisher von Bild zu Bild.",
                    "> Drift correction: none of the checks succeeded - the "
                    "scene probably changes too much. Tracking continues "
                    "frame by frame as before."))
        fest = int(self.p.get('hyper_fest', 100))
        if fest >= 100:
            self.log.emit(self._t(
                "> Der Ankerpunkt wird streng festgehalten - das Objekt "
                "steht still.",
                "> The anchor is held strictly - the object stands still."))
        elif fest <= 0:
            self.log.emit(self._t(
                "> Der Ankerpunkt wird nur beruhigt: Seine eigene Bewegung "
                "bleibt, das Zittern geht heraus.",
                "> The anchor is only calmed: its own movement remains, the "
                "jitter is taken out."))
        else:
            self.log.emit(self._t(
                f"> Der Ankerpunkt wird zu {fest} % festgehalten - ein Teil "
                "seiner eigenen Bewegung bleibt stehen.",
                f"> The anchor is held at {fest} % - part of its own movement "
                "remains."))
        prozent = int(self.p.get('hyper_unschaerfe') or 0)
        if prozent > 0:
            self.log.emit(self._t(
                f"> Hintergrund wird weichgezeichnet: {prozent} %. Innerhalb "
                "des Ovals bleibt alles scharf.",
                f"> Background blur: {prozent} %. Everything inside the oval "
                "stays sharp."))
        else:
            self.log.emit(self._t(
                "> Hintergrund bleibt scharf - der Regler im Fenster "
                "\u201eAnkerpunkt festlegen\u201c steht auf 0 %.",
                "> Background stays sharp - the slider in the "
                "\u201cset the anchor\u201d window is at 0 %."))
        if verloren:
            zeig = ", ".join(str(i + 1) for i in verloren[:8])
            mehr = f" (+{len(verloren) - 8})" if len(verloren) > 8 else ""
            self.log.emit(self._t(
                f"> ACHTUNG: Bei {len(verloren)} von {anzahl} Bildern war der "
                f"Ankerpunkt nicht wiederzufinden - Bild {zeig}{mehr}. Dort "
                "bleibt die Verschiebung stehen, wie sie war.",
                f"> WARNING: the anchor could not be found in {len(verloren)} of "
                f"{anzahl} frames - frame {zeig}{mehr}. The shift is held as it "
                "was for those."))

    def _hyper_weich(self, bild, anker, quelle, ziel):
        """Zoom-Unschaerfe um den Ankerpunkt, falls eingestellt.

        Gerechnet wird am fertigen, kleinen Ausgabebild - nicht am
        Rohbild. Das ist um ein Vielfaches billiger und sieht genauso
        aus, weil die Unschaerfe ohnehin erst nach der Verkleinerung
        sichtbar wird.
        """
        prozent = float(self.p.get('hyper_unschaerfe') or 0.0)
        if bild is None or anker is None or prozent <= 0:
            return bild
        (qx, qy, qb, qh) = quelle
        if qb <= 0 or qh <= 0:
            return bild
        # Vom stabilisierten Bild in das fertige, ausgeschnittene: Der
        # Rahmen schrumpft oder waechst dabei genauso wie das Bild.
        sx, sy = ziel[0] / qb, ziel[1] / qh
        mx = (anker[0] - qx) * sx
        my = (anker[1] - qy) * sy
        staerke = HYPERLAPSE_UNSCHAERFE_MAX * max(0.0, min(100.0, prozent)) / 100.0
        return zoom_unschaerfe(bild, mx, my, staerke,
                               kasten=(anker[2] * sx, anker[3] * sy))

    def _apply_camera_move(self, img, step, total_steps, width, calc_height,
                           anker=None):
        orig_h, orig_w = img.shape[:2]
        # Stand die Kamera schief, wird schraeg abgetastet. Die Drehung
        # steckt in derselben Matrix wie Ausschnitt und Massstab.
        g_start, g_ende = horizont_paar(self.p.get('horizont_grad'))
        t = kamera_verlauf(step / max(1, total_steps - 1))
        grad = g_start + (g_ende - g_start) * t
        if self.p.get('cam_keyframes'):
            kf = self.p['cam_keyframes']
            sx, sy, sw, sh = kf['start']
            ex, ey, ew, eh = kf['end']
            rechteck = (sx + (ex - sx) * t, sy + (ey - sy) * t,
                        sw + (ew - sw) * t, sh + (eh - sh) * t)
            if abs(grad) > 1e-6:
                # Start und Ende passen jeder fuer sich ins Bild; ein
                # Zwischenschritt muss es deshalb noch nicht. Einmal
                # nachrechnen kostet nichts und verhindert schwarze Ecken.
                rechteck = horizont_rahmen_anpassen(rechteck, grad,
                                                    orig_w, orig_h)
            rx, ry, rw, rh = rechteck
            fertig = ausschnitt_subpixel(
                img, rx * orig_w, ry * orig_h, rw * orig_w, rh * orig_h,
                width, calc_height, grad=grad)
            return self._hyper_weich(fertig, anker,
                                     (rx * orig_w, ry * orig_h,
                                      rw * orig_w, rh * orig_h),
                                     (width, calc_height))
        target_ratio = width / calc_height
        if abs(grad) > 1e-6:
            # Ohne Kamerafahrt: der groesste mittige Ausschnitt, der auch
            # gedreht noch ganz im Bild liegt.
            halb_b = horizont_halbbreite(orig_w / 2.0, orig_h / 2.0,
                                         target_ratio, grad, orig_w, orig_h)
            halb_h = halb_b / target_ratio
            if halb_b > 1 and halb_h > 1:
                fertig = ausschnitt_subpixel(
                    img, orig_w / 2.0 - halb_b, orig_h / 2.0 - halb_h,
                    halb_b * 2, halb_h * 2, width, calc_height, grad=grad)
                return self._hyper_weich(fertig, anker,
                                         (orig_w / 2.0 - halb_b,
                                          orig_h / 2.0 - halb_h,
                                          halb_b * 2, halb_h * 2),
                                         (width, calc_height))
        img_ratio = orig_w / orig_h
        if img_ratio > target_ratio:
            new_h = orig_h
            new_w = int(orig_h * target_ratio)
        else:
            new_w = orig_w
            new_h = int(orig_w / target_ratio)
        start_x = (orig_w - new_w) // 2
        start_y = (orig_h - new_h) // 2
        img_crop = img[start_y:start_y + new_h, start_x:start_x + new_w]
        fertig = cv2.resize(img_crop, (width, calc_height),
                            interpolation=cv2.INTER_AREA)
        return self._hyper_weich(fertig, anker,
                                 (start_x, start_y, new_w, new_h),
                                 (width, calc_height))

    def _fade(self, frame, step, total):
        """Blendet Anfang und Ende weich aus Schwarz auf bzw. nach Schwarz ab."""
        sec = float(self.p.get('fade_sec', 0.0))
        if sec <= 0 or total < 4:
            return frame
        try:
            fps = float(self.p['fps'])
        except (KeyError, ValueError):
            fps = 25.0
        span = max(1, int(round(sec * fps)))
        if step < span:
            f = (step + 1) / (span + 1)
        elif step >= total - span:
            f = (total - step) / (span + 1)
        else:
            return frame
        return (frame.astype(np.float32) * f + 0.5).astype(frame.dtype)

    def _start_encoder(self, ffmpeg_cmd):
        """
        Startet FFmpeg als Empfaenger der Bilddaten.

        Die Fehlerausgabe geht in eine temporaere Datei und nicht in eine
        Pipe: aus einer Pipe wird hier erst im Fehlerfall gelesen, und ein
        voller Pipe-Puffer laesst FFmpeg blockieren, waehrend Purelapse
        gleichzeitig auf das Schreiben des naechsten Bildes wartet - beide
        Prozesse stehen dann still.
        """
        self._enc_err = tempfile.TemporaryFile()
        return subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE,
                                stderr=self._enc_err, **OHNE_FENSTER)

    def _telefon_fassung(self, video, fps=30):
        """
        Eine zweite, kleine Fassung des fertigen Videos fuers Telefon.

        Nicht noch einmal gerendert, sondern das fertige Video umgewandelt:
        H.264 (High) in hoechstens 1080p, 30 Bilder je Sekunde, der Kopf der
        Datei vorne, damit sie beim Laden schon losspielt. Genau die Form,
        die jedes Telefon abspielt und die Dienste wie WhatsApp am wenigsten
        nachbearbeiten. Die Laenge bleibt gleich - es werden Bilder
        weggelassen, nicht langsamer abgespielt.

        Die Hauptfassung ist zu diesem Zeitpunkt fertig. Geht hier etwas
        schief, steht das im Protokoll, aber der Lauf gilt als gelungen.
        """
        if not video or not os.path.exists(video):
            return None
        ziel = os.path.splitext(video)[0] + TELEFON_ZUSATZ + ".mp4"
        ziel_fps = min(float(TELEFON_FPS), float(fps or TELEFON_FPS) or float(TELEFON_FPS))
        cmd = [FFMPEG_BIN, "-y", "-nostdin", "-loglevel", "error", "-i", video,
               "-vf", "scale='min(%d,iw)':-2" % TELEFON_BREITE,
               "-r", ("%g" % ziel_fps),
               "-c:v", "libx264", "-profile:v", "high", "-preset", "medium",
               "-crf", str(TELEFON_CRF), "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", "-an", ziel]
        self.log.emit(self._t("\n> Fassung fürs Telefon wird gebaut ...",
                              "\n> Building the version for the phone ..."))
        self.log.emit(" ".join(cmd))
        start = time.time()
        meldungen = tempfile.TemporaryFile()
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=meldungen, **OHNE_FENSTER)
        try:
            while proc.poll() is None:
                self._check_abort()
                time.sleep(0.3)
        except BaseException:
            prozesse_sanft_beenden([proc])
            raise
        try:
            meldungen.flush(); meldungen.seek(0)
            fehler = meldungen.read().decode('utf-8', errors='ignore').strip()
        except (OSError, ValueError):
            fehler = ""
        meldungen.close()
        if proc.returncode != 0 or not os.path.exists(ziel) or os.path.getsize(ziel) == 0:
            letzte = fehler.splitlines()[-1] if fehler else "FFmpeg endete mit einem Fehler."
            self.log.emit(self._t(
                f"! Die Fassung fürs Telefon ist fehlgeschlagen: {letzte}\n"
                "  Die Hauptfassung ist davon nicht betroffen.",
                f"! The version for the phone failed: {letzte}\n"
                "  The main version is not affected."))
            return None
        mb = os.path.getsize(ziel) / (1024.0 * 1024.0)
        self.log.emit(self._t(
            f"> Fürs Telefon: {os.path.basename(ziel)} "
            f"({mb:.0f} MB, {time.time() - start:.0f} s)",
            f"> For the phone: {os.path.basename(ziel)} "
            f"({mb:.0f} MB, {time.time() - start:.0f} s)"))
        # Gleich hier verschicken und nicht beim Aufrufer: Die Fassung
        # fuers Telefon wird an zwei Stellen gebaut, und eine davon zu
        # vergessen waere ein stiller Fehler.
        if self.p.get('telegram_video'):
            self._telefon_verschicken(ziel)
        return ziel

    def _telefon_verschicken(self, pfad):
        """Schickt die Fassung fuers Telefon ueber Telegram.

        Scheitert das, bleibt es bei einer Zeile im Protokoll: Das Video
        liegt ja fertig auf der Platte, und daran soll ein Bot nichts
        aendern.

        Darum faengt diese Methode *alles* ab, auch einen Programmierfehler
        in ihr selbst. Beim ersten Anlauf stand hier self.lang, das es am
        Arbeiter gar nicht gibt - und dieser Tippfehler hat einen Lauf
        abgebrochen, dessen Video laengst geschrieben war. Eine
        Bequemlichkeit am Ende darf drei Stunden Arbeit nicht wegwerfen.
        """
        try:
            self._telegram_schicken(pfad)
        except Exception as e:
            self.log.emit(self._t(
                f"! Das Verschicken an Telegram ist fehlgeschlagen: {e}\n"
                "  Das Video liegt im Ordner, der Lauf ist davon nicht "
                "betroffen.",
                f"! Sending to Telegram failed: {e}\n"
                "  The video is in the folder, the run is not affected."))

    def _telegram_schicken(self, pfad):
        zug = telegram_laden()
        token, chat = zug.get('token', ''), zug.get('chat', '')
        if not token or not chat:
            self.log.emit(self._t(
                "! Direkt an Telegram: Es sind kein Token und keine Chat-ID "
                "hinterlegt. Das Video liegt im Ordner.",
                "! Straight to Telegram: no token and chat ID are stored. "
                "The video is in the folder."))
            return
        self.log.emit(self._t("> Schicke die Fassung fürs Telefon an Telegram ...",
                              "> Sending the phone version to Telegram ..."))
        ok, antwort = telegram_video_senden(
            token, chat, pfad, os.path.basename(pfad),
            lang=self.p.get('lang', 'de'))
        if ok:
            self.log.emit(self._t("> An Telegram geschickt.",
                                  "> Sent to Telegram."))
        else:
            self.log.emit(self._t(
                f"! Telegram hat das Video nicht angenommen: {antwort}\n"
                "  Das Video liegt im Ordner.",
                f"! Telegram did not accept the video: {antwort}\n"
                "  The video is in the folder."))

    def _encoder_error(self):
        """Die gesammelten FFmpeg-Meldungen als Text."""
        try:
            self._enc_err.flush()
            self._enc_err.seek(0)
            return self._enc_err.read().decode('utf-8', errors='ignore').strip()
        except (OSError, ValueError, AttributeError):
            return ""

    def _finish_encoder(self, proc):
        """Schliesst die Eingabe, wartet und meldet einen Fehlschlag."""
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        proc.wait()
        if proc.returncode not in (0, None):
            raise RuntimeError(self._t(
                "Der Video-Encoder (FFmpeg) endete mit Fehlercode "
                f"{proc.returncode}.\nUrsache: {self._encoder_error()[:800]}",
                "The video encoder (FFmpeg) exited with code "
                f"{proc.returncode}.\nReason: {self._encoder_error()[:800]}"))

    def _build_ffmpeg_cmd(self, width, calc_height, out_video, tief=False):
        """Baut den FFmpeg-Aufruf aus der Codec-Tabelle (siehe VIDEO_CODECS)."""
        fps = str(self.p['fps'])
        crf_vals = ["16", "20", "23", "28"]
        crf = crf_vals[int(self.p['qual_idx'])]
        c = codec_def(self.p.get('codec_idx', 0))
        cmd = [FFMPEG_BIN, "-y", "-loglevel", "error"]
        cmd += codec_pre_args(c)
        cmd += ["-f", "rawvideo", "-vcodec", "rawvideo",
                "-s", f"{width}x{calc_height}", "-pix_fmt", "bgr48le" if tief else "bgr24",
                "-r", fps, "-i", "-"]
        cmd += ["-vf", codec_filter(c)]
        cmd += ["-c:v", c['enc']] + c['args'](crf)
        if c['pix']:
            cmd += ["-pix_fmt", c['pix']]
        cmd += FARBRAUM_ARGS
        cmd.append(out_video)
        return cmd

    def _get_output_video_path(self):
        p = self.p
        abs_target_dir = p['target_dir']
        parent_dir_name = os.path.basename(abs_target_dir)
        out_dir_mode = p['out_dir_mode']
        custom_dir = p.get('custom_out_dir', '')
        if out_dir_mode == 0:
            out_base = pl_ordner(abs_target_dir, anlegen=True)
        elif out_dir_mode == 1:
            out_base = os.path.dirname(abs_target_dir)
        elif out_dir_mode == 2:
            out_base = SCRIPT_DIR
        else:
            out_base = custom_dir if custom_dir else abs_target_dir
        # Kuerzel der Engine, die das Video entwickelt hat - nur bei RAW.
        # Rohfassung und Schnellvorschau kommen ohne Engine aus.
        engine_teil = ""
        if (p.get('format') == 'raw' and p.get('mode', 'normal') == 'normal'
                and not p.get('name_suffix')):
            kuerzel = {'lr': "LR", 'dt': "DT", 'rt': "RT", 'art': "AR", 'rr': "RR"}
            if p.get('engine') in kuerzel:
                engine_teil = "_" + kuerzel[p['engine']]
        base_filename = (f"{parent_dir_name}_Purelapse_{p['res_name']}_{p['fps']}fps"
                         + engine_teil + p.get('name_suffix', ''))
        # Die Endung bestimmt der Codec: ProRes liegt in .mov, alles
        # andere in .mp4. Mit .mp4 verweigert FFmpeg ProRes den Dienst.
        ext = codec_def(p.get('codec_idx', 0))['ext']
        self.output_ready.emit(out_base)
        out_video_path = os.path.join(out_base, base_filename + ext)
        if p['versioning']:
            counter = 1
            out_video_path = os.path.join(out_base, f"{base_filename}_v{counter}{ext}")
            while os.path.exists(out_video_path):
                counter += 1
                out_video_path = os.path.join(out_base, f"{base_filename}_v{counter}{ext}")
        return out_video_path

    def _video_bauen(self, eintraege, laden, exif_von, ffmpeg_proc, stab_diffs,
                     width, calc_height, speichern=None, entrauschen=False,
                     wurzel=None):
        """
        Die Bildstrecke vom geladenen Einzelbild bis zum Encoder - eine fuer
        den JPG-Ablauf und fuer RAW Pass 2 (vorher zweimal fast gleich).

        eintraege   Dateien in Abspielreihenfolge
        laden(f)    -> BGR-Bild (uint8) oder None; laeuft in Hilfsthreads
        exif_von(f) -> Datei, aus der Belichtungszeit und Telemetrie stammen
        speichern(bild, f)  legt das entflackerte Vollbild ab (JPG-Ablauf)

        Laden, Ablegen, Stabilisieren und Ausschnitt laufen in mehreren
        Threads voraus (OpenCV gibt dabei Pythons Sperre frei); was die
        Reihenfolge braucht - Astro-Clean, Bewegungsunschaerfe, Text,
        Blende, Encoder -, bleibt im eigenen Thread.
        """
        p = self.p
        mach_video = bool(p['make_video']) and ffmpeg_proc is not None
        astro = bool(p.get('astro_clean', False))
        max_blur, min_blur = max(1, int(p['max_blur'])), max(1, int(p['min_blur']))
        blur = deque(maxlen=max_blur)
        total = len(eintraege)
        threads = max(1, min(VIDEO_THREADS_MAX, int(p.get('cores', 1) or 1)))
        fenster = threads + 1
        # Die Kennungen der Serie: aus den Vorlagen, sonst aus den Eintraegen
        # (die im Ordner der Zwischenbilder liegen - daher 'wurzel').
        reihe = ([datei_stamm(f) for f in p['files']] if p.get('files')
                 else [datei_stamm(f, wurzel=wurzel) for f in eintraege])
        spuren = SternSpuren(p.get('sternspuren'), reihe, p.get('fps'))
        if spuren.aktiv and mach_video:
            self.log.emit("> " + sternspuren_text(p.get('sternspuren'), reihe,
                                                  self.p.get('lang') != 'en'))
        start_time = time.time()
        reverse = bool(p.get('reverse_play'))

        def geometrie(vollbild, idx, pfad):
            if speichern is not None:
                speichern(vollbild, pfad)
            exif = exif_gemerkt(exif_von(pfad))
            if not mach_video:
                return None, exif
            img = vollbild
            idx_stab = (total - 1 - idx) if reverse else idx
            img, anker_q = self._versatz_anwenden(img, stab_diffs, idx_stab)
            return self._apply_camera_move(img, idx, total, width, calc_height,
                                           anker=anker_q), exif

        fertig = [0]

        def ausgeben(klein, exif, idx, pfad):
            if mach_video:
                blur.append(klein)
                ss = exif['shutter']
                curr_blur = max_blur if ss < 1.0 else (
                    min_blur if ss >= 3.0
                    else int(round(max_blur - ((ss - 1.0) / 2.0) * (max_blur - min_blur))))
                curr_blur = max(min_blur, min(max_blur, curr_blur))
                frames = list(blur)[-curr_blur:]
                hoechst = bild_hoechstwert(frames[0])
                if len(frames) == 1:
                    # Kopie: Text und Blende duerfen nicht in das Bild im
                    # Puffer geraten - es geht noch in die naechsten
                    # gemittelten Bilder ein (vorher: Geisterschrift).
                    final = frames[0].copy()
                else:
                    summe = np.zeros(frames[0].shape, np.float32)
                    for fr in frames:
                        summe += fr
                    final = np.clip(summe / len(frames) + 0.5, 0, hoechst).astype(frames[0].dtype)
                if spuren.aktiv:
                    final = spuren.bild(klein, final, datei_stamm(pfad, wurzel=wurzel))
                    if final is klein:
                        final = klein.copy()
                if entrauschen and p['denoise'] and exif['iso'] >= 800 and final.dtype == np.uint8:
                    d = min(15, max(3, int((exif['iso'] - 400) / 250)))
                    final = cv2.bilateralFilter(final, d, d * 2, d / 2)
                if p['telemetry']:
                    zeit = exif.get('time', '')[11:19]
                    text = (f"{zeit} | " if zeit else "") + (
                        f"ISO {exif['iso']} | f/{exif['aperture']} | "
                        f"{format_shutter(exif['shutter'])}")
                    telemetrie_zeichnen(final, text, calc_height, hoechst)
                try:
                    final = self._fade(final, idx, total)
                    ffmpeg_proc.stdin.write(np.ascontiguousarray(final).tobytes())
                except BrokenPipeError:
                    err_out = self._encoder_error()
                    raise RuntimeError(self._t(
                        f"Der Video-Encoder (FFmpeg) ist abgestürzt!\nUrsache: {err_out.strip()}",
                        f"The video encoder (FFmpeg) crashed!\nReason: {err_out.strip()}"))
            fertig[0] += 1
            self._fortschritt("Rendere Video", fertig[0], total, start_time,
                              zusatz=os.path.basename(pfad))

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=threads)
        try:
            lade = deque()
            geo = deque()
            folge = iter(enumerate(eintraege))
            puffer = []          # Astro-Clean: die letzten geladenen Bilder

            def nachladen():
                while len(lade) < fenster:
                    try:
                        idx, f = next(folge)
                    except StopIteration:
                        return
                    lade.append((idx, f, pool.submit(laden, f)))

            def weiter(fertigbild, idx, f):
                while len(geo) >= fenster:
                    gi, gf, gfut = geo.popleft()
                    klein, exif = gfut.result()
                    ausgeben(klein, exif, gi, gf)
                geo.append((idx, f, pool.submit(geometrie, fertigbild, idx, f)))

            nachladen()
            while lade:
                self._check_abort()
                idx, f, fut = lade.popleft()
                bild = fut.result()
                nachladen()
                if bild is None:
                    continue
                if not astro:
                    weiter(bild, idx, f)
                    continue
                puffer.append((idx, f, bild))
                if len(puffer) == 1:
                    weiter(bild, idx, f)          # erstes Bild unveraendert
                elif len(puffer) == 3:
                    (_i0, _f0, b0), (i1, f1, b1), (_i2, _f2, b2) = puffer
                    weiter(self._remove_satellites(b0, b1, b2), i1, f1)
                    puffer.pop(0)
            if astro and len(puffer) >= 2:
                i_l, f_l, b_l = puffer[-1]
                weiter(b_l, i_l, f_l)             # letztes Bild unveraendert
            while geo:
                self._check_abort()
                gi, gf, fut = geo.popleft()
                klein, exif = fut.result()
                ausgeben(klein, exif, gi, gf)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        return fertig[0]

    def _remove_satellites(self, prev_img, curr_img, next_img, threshold=30):
        # Die Schwelle gilt fuer 8 Bit; bei 16-Bit-Zwischenbildern waeren
        # 30 von 65535 Stufen schon Rauschen - jeder Bildpunkt fiele raus.
        if curr_img.dtype == np.uint16:
            threshold = threshold * 257
        diff_prev = cv2.subtract(curr_img, prev_img)
        _, mask_prev = cv2.threshold(cv2.cvtColor(diff_prev, cv2.COLOR_BGR2GRAY), threshold, 255, cv2.THRESH_BINARY)
        diff_next = cv2.subtract(curr_img, next_img)
        _, mask_next = cv2.threshold(cv2.cvtColor(diff_next, cv2.COLOR_BGR2GRAY), threshold, 255, cv2.THRESH_BINARY)
        outlier_mask = cv2.bitwise_and(mask_prev, mask_next)
        avg_bg = cv2.addWeighted(prev_img, 0.5, next_img, 0.5, 0)
        clean_img = curr_img.copy()
        np.copyto(clean_img, avg_bg, where=(outlier_mask[:, :, None] == 255))
        return clean_img

    def run(self):
        # Die Engine gilt modulweit (ENGINE in purelapse_engines). Dieser
        # Faden stellt sie auf die des Auftrags - und muss sie danach
        # zuruecklegen. Sonst arbeitet die Oberflaeche mit der Engine des
        # letzten Auftrags weiter: Sie sucht dann .arp-Profile neben
        # RapidRAW-Bildern, findet dort keine Keyframes mehr (die Sterne
        # stehen bei RapidRAW in der .rrdata) und zeigt oben rechts die
        # falsche Engine an.
        vorher = engine_key()
        try:
            # Massen-Schreiben der Profile ohne Warten auf die Platte je Datei
            # (siehe ohne_fsync) - nur in diesem Faden
            with ohne_fsync():
                self._run()
        finally:
            if engine_key() != vorher:
                set_engine(vorher)

    def _run(self):
        try:
            # Kein Rueckfall auf 'art': Ein Auftrag ohne Engine-Angabe
            # (etwa ein alter Eintrag der Warteschlange) hat sonst die
            # ganze Oberflaeche auf ART umgestellt.
            set_engine(self.p.get('engine') or engine_key())
            # Kennungen beziehen sich auf den gewaehlten Ordner, sobald
            # Unterordner einbezogen werden (siehe datei_stamm)
            stamm_wurzel_setzen(self.p['target_dir'] if self.p.get('unterordner') else None)
            self._pruefe_doppelte(self.p.get('files') or ())
            # Auftraege aus der Warteschlange kommen ohne _set_folder hierher
            if self.p.get('target_dir'):
                verschoben, _ = alte_ablage_umraeumen(self.p['target_dir'])
                if verschoben:
                    self.log.emit(self._t(
                        f"> {len(verschoben)} Dateien aus einer älteren Version in den Ordner "
                        f"{PL_ORDNER} verschoben.",
                        f"> Moved {len(verschoben)} files from an older version into the "
                        f"{PL_ORDNER} folder."))
            mode = self.p.get('mode', 'normal')
            if mode in ('normal', 'schnell') and self.p.get('entflackern', True):
                self.log.emit(self._t(einstellungen_text(self.p),
                                      einstellungen_text(self.p, 'en')))
            if mode == 'plain':
                self._run_plain()
                return
            if mode == 'compare':
                self._run_compare()
                return
            if mode == 'preview':
                self._run_preview()
                return
            if mode == 'schnell':
                self._run_schnell()
                return
            fmt = self.p['format']
            if fmt == 'jpg':
                self._run_jpg()
            else:
                if self.p['raw_mode'] == 'pass1':
                    self._run_raw_pass1()
                else:
                    self._run_raw_pass2()
        except Exception as e:
            self.failed.emit(str(e))

    # ----------------------------------------------------------------------
    #  Rohfassung: Zeitraffer ohne jede Bildbearbeitung
    # ----------------------------------------------------------------------
    def _load_frame_plain(self, filepath, target_w):
        """Liest ein Bild so neutral wie moeglich ein."""
        if is_raw_file(filepath):
            try:
                with rawpy.imread(filepath) as raw:
                    rgb = raw.postprocess(use_camera_wb=True,
                                          half_size=(target_w <= 2560),
                                          no_auto_bright=True)
                return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            except Exception:
                return None
        return bild_datei_lesen(filepath, cv2.IMREAD_COLOR)

    def _pruefe_doppelte(self, files):
        """
        Gleiche Dateinamen in mehreren Unterordnern kann Purelapse selbst:
        jedes Bild wird ueber seinen Weg ab dem gewaehlten Ordner
        angesprochen, und jeder Unterordner wird in einen eigenen Ordner
        entwickelt (datei_stamm, _nach_unterordner).

        Nur Lightroom nicht: es exportiert alle Bilder in EINEN Ordner,
        benannt nach dem Dateinamen - dort wuerden sie einander
        ueberschreiben.
        """
        if eng('kind') != 'lightroom':
            return
        doppelt = doppelte_namen(files)
        if not doppelt:
            return
        beispiel = sorted(doppelt)[0]
        wo = "\n".join("    " + p for p in doppelt[beispiel][:4])
        raise RuntimeError(self._t(
            f"{len(doppelt)} Dateinamen kommen mehrfach vor. Lightroom "
            "exportiert alle Bilder in einen Ordner und benennt sie nach dem "
            "Dateinamen - sie würden einander überschreiben.\n\nZum "
            f"Beispiel „{beispiel}“:\n{wo}\n\nBitte die Bilder "
            "eindeutig benennen oder die Unterordner einzeln abarbeiten. Mit "
            "ART, RawTherapee, darktable oder RapidRAW ist das kein Problem.",
            f"{len(doppelt)} file names occur more than once. Lightroom "
            "exports all images into one folder and names them after the file "
            f"name - they would overwrite each other.\n\nFor example "
            f"“{beispiel}”:\n{wo}\n\nPlease give the images unique "
            "names, or work through the subfolders one at a time. With ART, "
            "RawTherapee, darktable or RapidRAW this is no problem."))

    def _fuer_messung(self, files):
        """
        Die Bilder, die gemessen und entwickelt werden: ohne den Kern der
        Nacht. Was nicht ins Video kommt, muss auch nicht durch die Engine
        - nur ein Saum an jedem Nachtrand laeuft mit, damit die Zielkurve
        in der Daemmerung stimmt (dateien_fuer_messung).
        """
        auslassen = self.p.get('nacht_auslassen') or ()
        if not auslassen:
            return list(files)
        # Keyframes niemals auslassen: ihr Look gilt fuer die Bilder
        # davor und danach.
        keys = {datei_stamm(f) for f in files
                if datei_stamm(f) in set(auslassen) and check_is_keyframe(sidecar(f))}
        noetig = dateien_fuer_messung(files, auslassen, behalten=keys)
        weg = len(files) - len(noetig)
        if weg:
            self.log.emit(self._t(
                f"> Nacht: {weg} von {len(files)} Bildern werden weder gemessen "
                f"noch entwickelt. Der Rand jeder Nachtstrecke "
                f"({NACHT_SAUM} Bilder) läuft mit, damit die Dämmerung stimmt.",
                f"> Night: {weg} of {len(files)} frames are neither measured nor "
                f"developed. The edge of every night stretch ({NACHT_SAUM} frames) "
                f"comes along so the dusk stays right."))
        return noetig

    def _ohne_nacht(self, files):
        """Die Dateien ohne die Nacht - und einmal ins Protokoll, wie viele."""
        auslassen = self.p.get('nacht_auslassen') or ()
        rest = ohne_nacht(files, auslassen)
        weg = len(files) - len(rest)
        if weg:
            self.log.emit(self._t(
                f"> Nacht entfernt: {weg} von {len(files)} Bildern kommen nicht ins Video.",
                f"> Night removed: {weg} of {len(files)} frames are left out of the video."))
            if len(rest) < 2:
                raise RuntimeError(self._t(
                    "Nach dem Entfernen der Nacht bleibt kein Video übrig. "
                    "Bitte die Grenze für \u201eNacht entfernen\u201c niedriger setzen.",
                    "After removing the night no video is left. Please set the "
                    "\u201cRemove night\u201d threshold lower."))
        return rest

    def _run_preview(self):
        """Entwickelt einige ueber die Sequenz verteilte Bilder mit den aktuellen Einstellungen."""
        p = self.p
        files = p['files']
        # Verteilt ueber das, was ins Video kommt - ohne die Nacht.
        weg = set(p.get('nacht_auslassen') or ())
        im_video = [i for i, f in enumerate(files) if datei_stamm(f) not in weg] \
            or list(range(len(files)))
        count = min(p.get('preview_count', 5), len(im_video))
        picks = sorted({im_video[int(round(k * (len(im_video) - 1) / max(1, count - 1)))]
                        for k in range(count)})
        rang = {i: r for r, i in enumerate(im_video)}
        out_dir = tempfile.mkdtemp(prefix="purelapse_preview_")
        width = p['width']
        calc_height = int(width * 9 / 16)
        results = []
        lightroom = p['format'] == 'raw' and eng('kind') == 'lightroom'
        if lightroom:
            # Lightroom laesst sich nicht aufrufen: was schon exportiert
            # ist, zeigt die Vorschau; sonst die eingebetteten Vorschaubilder.
            exp_dir = lr_export_ordner(p['target_dir'])
            for idx in picks:
                q = lr_export_datei(exp_dir, nur_name(files[idx]))
                if q is not None:
                    results.append((idx, q))
            if len(results) < len(picks):
                results = []
                self.log.emit(self._t(
                    "> Vorschau: Lightroom lässt sich nicht aufrufen und der Export "
                    "ist noch nicht vollständig - gezeigt werden die eingebetteten "
                    "Vorschaubilder mit dem Helligkeitsausgleich, ohne Keyframes.",
                    "> Preview: Lightroom cannot be called and the export is not "
                    "complete yet - showing the embedded previews with the brightness "
                    "correction, without keyframes."))
            else:
                self.log.emit(self._t("> Vorschau aus dem Lightroom-Export.",
                                      "> Preview from the Lightroom export."))
        if results:
            pass
        elif p['format'] == 'raw' and not lightroom:
            missing = [files[i] for i in picks if not os.path.exists(sidecar(files[i]))]
            if missing:
                raise RuntimeError(self._t(
                    f"Für die Vorschau fehlen die {eng('ext')}-Profile.\n\n"
                    "Bitte zuerst Pass 1 laufen lassen - die Vorschau zeigt, was die "
                    "Engine mit den dort berechneten Werten und deinen Keyframes macht.",
                    f"The preview needs the {eng('ext')} profiles.\n\n"
                    "Please run pass 1 first - the preview shows what the engine "
                    "makes of the values computed there and of your keyframes."))
            sel = [files[i] for i in picks]
            self.log.emit(self._t(f"> Vorschau: entwickle {len(sel)} Bilder mit {eng('label')}...",
                f"> Preview: developing {len(sel)} images with {eng('label')}..."))
            self._render_with_engine(sel, out_dir, "Vorschau", quality=92)
            for idx, f in zip(picks, sel):
                stem = nur_name(f)
                for ext in (".jpg", ".JPG"):
                    q = os.path.join(out_dir, stem + ext)
                    if os.path.exists(q):
                        results.append((idx, q))
                        break
        else:
            lum = np.asarray(p.get('luma_curve') or [], dtype=np.float64)
            gains = None
            if lum.size == len(files) and p.get('entflackern', True):
                lum = np.maximum(lum, 1e-3)
                tgt = two_pass_smooth(lum, p['scene_int'], p['smooth_val']) * (2 ** p['ev_val'])
                gains = np.clip(tgt / lum, 0.125, 8.0)
            self.log.emit(self._t(f"> Vorschau: bereite {len(picks)} Bilder auf...",
                f"> Preview: preparing {len(picks)} images..."))
            for k, idx in enumerate(picks):
                self._check_abort()
                img = load_preview_image(files[idx])
                if img is None:
                    continue
                if gains is not None:
                    img = np.clip(img.astype(np.float32) * float(gains[idx]),
                                  0, 255).astype(np.uint8)
                q = os.path.join(out_dir, f"prev_{idx:05d}.jpg")
                bild_datei_schreiben(q, img)
                results.append((idx, q))
                self.progress.emit(k + 1, len(picks))
        if not results:
            raise RuntimeError(self._t("Es konnte kein Vorschaubild erzeugt werden.",
                                       "No preview image could be created."))
        final = []
        total = len(im_video)
        for idx, q in results:
            img = bild_datei_lesen(q)
            if img is None:
                continue
            img = self._apply_camera_move(img, rang.get(idx, idx), total, width, calc_height)
            img = self._fade(img, idx, total)
            out = os.path.join(out_dir, f"final_{idx:05d}.jpg")
            bild_datei_schreiben(out, img, 92)
            final.append(f"{idx}|{out}")
        self.finished_ok.emit("PREVIEW::" + ";;".join(final))

    def _run_plain(self):
        """Erzeugt den Zeitraffer ohne Deflicker, ohne Keyframes, ohne Effekte."""
        p = self.p
        files = self._ohne_nacht(p['files'])
        width = p['width']
        calc_height = int(width * 9 / 16)
        self.log.emit(self._t(f"> Rohfassung ohne Bearbeitung ({len(files)} Bilder).",
                f"> Untouched version without processing ({len(files)} images)."))
        self.log.emit(self._t("> Deflicker, Keyframes, Motion Blur, Denoise und "
                      "Stabilisierung sind ausgeschaltet.",
                "> Deflicker, keyframes, motion blur, denoise and stabilisation are switched off."))
        out_video = self._get_output_video_path()
        ffmpeg_cmd = self._build_ffmpeg_cmd(width, calc_height, out_video)
        self.log.emit(self._t("\n> STARTE FFMPEG ENCODER:",
                "\n> STARTING FFMPEG ENCODER:"))
        self.log.emit(" ".join(ffmpeg_cmd) + "\n")
        ffmpeg_proc = self._start_encoder(ffmpeg_cmd)
        total = len(files)
        start_time = time.time()
        written = 0
        for step, f in enumerate(files):
            self._check_abort()
            img = self._load_frame_plain(f, width)
            if img is None:
                continue
            orig_h, orig_w = img.shape[:2]
            target_ratio = width / calc_height
            if orig_w / orig_h > target_ratio:
                new_h, new_w = orig_h, int(orig_h * target_ratio)
            else:
                new_w, new_h = orig_w, int(orig_w / target_ratio)
            sx, sy = (orig_w - new_w) // 2, (orig_h - new_h) // 2
            frame = cv2.resize(img[sy:sy + new_h, sx:sx + new_w],
                               (width, calc_height), interpolation=cv2.INTER_AREA)
            try:
                frame = self._fade(frame, step, total)
                ffmpeg_proc.stdin.write(frame.tobytes())
                written += 1
            except BrokenPipeError:
                err = self._encoder_error()
                raise RuntimeError(self._t("Der Video-Encoder (FFmpeg) ist abgestürzt!\n"
                                           f"Ursache: {err.strip()}",
                                           "The video encoder (FFmpeg) crashed!\n"
                                           f"Reason: {err.strip()}"))
            self._fortschritt("Rohfassung", step + 1, total, start_time,
                              zusatz=os.path.basename(f))
        self._finish_encoder(ffmpeg_proc)
        if written == 0:
            raise RuntimeError(self._t("Kein einziges Bild konnte gelesen werden.",
                                       "Not a single image could be read."))
        self.finished_ok.emit(self._t(f"Rohfassung fertig ({written} Bilder):\n{out_video}",
                                      f"Plain version done ({written} frames):\n{out_video}"))

    def _run_schnell(self):
        """
        Schnellvorschau: ein grobes Video in Minuten statt Stunden.

        Grundlage sind die eingebetteten Vorschaubilder der Kamera (bei
        JPG verkleinert gelesene Bilder). Die Helligkeit wird mit derselben
        Glaettung wie im Diagramm ausgeglichen; Bildausschnitt, Kamerafahrt,
        Horizont, optische Stabilisierung und Hyperlapse gelten. Keine
        Engine, keine Keyframes, keine Schnelleinstellungen, keine
        Effekte - nur zum ersten Eindruck.

        Stabilisierung und Hyperlapse werden auf denselben verkleinerten
        Bildern gemessen, die gleich auch verzerrt werden. Das ist nicht
        nur billiger, sondern auch richtig: So stehen die Verschiebungen
        von vornherein in deren Massstab.
        """
        p = self.p
        files = self._ohne_nacht(p['files'])
        width = int(min(int(p['width']), SCHNELL_BREITE_MAX))
        width -= width % 2
        calc_height = int(width * 9 / 16)
        calc_height -= calc_height % 2
        self.log.emit(self._t(f"> Schnellvorschau: {len(files)} Bilder, {width}x{calc_height}. "
                      "Nur zur Beurteilung - ohne Engine, Keyframes und Effekte.",
                f"> Quick preview: {len(files)} images, {width}x{calc_height}. For judging only - without engine, keyframes and effects."))
        start = time.time()
        threads = mess_threads(p.get('cores', 1))
        erg = parallel_messen(
            schnell_bild_laden, [(f, width, p.get('roi_rel')) for f in files],
            threads, self._check_abort,
            lambda fertig, anzahl: self._fortschritt(
                "Schnellvorschau lesen", fertig, anzahl, start))
        namen = [datei_stamm(f) for f, (b, l) in zip(files, erg) if b is not None and l and l > 0]
        bilder = [(b, l) for b, l in erg if b is not None and l and l > 0]
        if len(bilder) < 3:
            raise RuntimeError(self._t("Zu wenige Bilder für eine Schnellvorschau lesbar.",
                                       "Too few readable images for a quick preview."))
        self._schritt_fertig("Vorschaubilder gelesen", len(bilder), start)
        # Stabilisierung und Hyperlapse gelten auch hier. Frueher taten
        # sie es nicht, und die Schnellvorschau verschwieg das: Wer sie
        # ansah, um das Ergebnis zu beurteilen, bekam genau den Teil
        # nicht zu sehen, um den es ihm ging.
        #
        # Gemessen wird auf denselben verkleinerten Bildern, die gleich
        # auch verzerrt werden - damit sind die Verschiebungen von
        # vornherein in deren Massstab, und es muss nichts umgerechnet
        # werden. Die Bilder liegen als JPEG im Speicher, darum ein
        # eigener Leser statt des Umwegs ueber die Datei.
        stab_diffs = self._versatz_bestimmen(
            [daten for daten, _l in bilder],
            lesen=lambda d: bild_dekodieren(d, cv2.IMREAD_GRAYSCALE),
            immer=True)
        luma = np.asarray([l for _b, l in bilder], dtype=np.float64)
        if p.get('entflackern', True):
            ziel = two_pass_smooth(luma, p['scene_int'], p['smooth_val'])
            ziel = ziel * (2 ** p['ev_val'])
            faktoren = np.clip(ziel / np.maximum(luma, 1e-6), 0.125, 8.0)
        else:
            faktoren = np.ones(luma.size)
        p['name_suffix'] = '_Schnellvorschau'
        p['versioning'] = False
        if sternspuren_bereich(p.get('sternspuren'), [datei_stamm(f) for f in p['files']]):
            self.log.emit("> " + sternspuren_text(p.get('sternspuren'),
                                                  [datei_stamm(f) for f in p['files']],
                                                  p.get('lang') != 'en'))
        out_video = os.path.splitext(self._get_output_video_path())[0] + ".mp4"
        cmd = [FFMPEG_BIN, "-y", "-loglevel", "error",
               "-f", "rawvideo", "-vcodec", "rawvideo",
               "-s", f"{width}x{calc_height}", "-pix_fmt", "bgr24",
               "-r", str(p['fps']), "-i", "-",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
               "-pix_fmt", "yuv420p", out_video]
        self.log.emit(" ".join(cmd))
        proc = self._start_encoder(cmd)
        reihe = list(zip(bilder, faktoren, namen))
        if p.get('reverse_play'):
            reihe.reverse()
        gesamt = len(reihe)
        start = time.time()
        spuren = SternSpuren(p.get('sternspuren'), [datei_stamm(f) for f in p['files']], p.get('fps'))
        for i, ((daten, _l), faktor, stamm) in enumerate(reihe):
            self._check_abort()
            img = bild_dekodieren(daten, cv2.IMREAD_COLOR)
            if img is None:
                continue
            img = cv2.LUT(img, helligkeit_lut(faktor))
            idx_stab = (gesamt - 1 - i) if p.get('reverse_play') else i
            img, anker_q = self._versatz_anwenden(img, stab_diffs, idx_stab)
            frame = self._apply_camera_move(img, i, gesamt, width, calc_height,
                                            anker=anker_q)
            frame = spuren.bild(frame, frame, stamm)
            try:
                proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            except BrokenPipeError:
                raise RuntimeError(self._t("Der Video-Encoder (FFmpeg) ist abgestürzt:\n",
                                           "The video encoder (FFmpeg) crashed:\n")
                                   + self._encoder_error().strip())
            self._fortschritt("Schnellvorschau Video", i + 1, gesamt, start)
        self._finish_encoder(proc)
        self.finished_ok.emit("SCHNELL::" + out_video)

    def _run_compare(self):
        """Stellt zwei fertige Videos gegenueber."""
        p = self.p
        left, right = p['video_a'], p['video_b']
        out_video = p['compare_out']
        style = p.get('compare_style', 'side')
        if style == 'wandern':
            return self._run_compare_wandern(left, right, out_video,
                                             float(p.get('compare_periode', 8.0)))
        if style == 'split':
            fc = ("[0:v]crop=iw/2:ih:0:0[a];"
                  "[1:v]crop=iw/2:ih:iw/2:0[b];"
                  "[a][b]hstack=inputs=2[v]")
        else:
            fc = ("[0:v]scale=-2:720[a];[1:v]scale=-2:720[b];"
                  "[a][b]hstack=inputs=2[v]")
        cmd = [FFMPEG_BIN, "-y", "-loglevel", "error", "-i", left, "-i", right,
               "-filter_complex", fc, "-map", "[v]",
               "-c:v", "libx264", "-preset", "fast", "-crf", "18",
               "-pix_fmt", "yuv420p", out_video]
        self.output_ready.emit(os.path.dirname(out_video))
        self.log.emit(self._t("> Erzeuge Vergleichsvideo:",
                "> Creating comparison video:"))
        self.log.emit(" ".join(cmd) + "\n")
        self.status.emit("Vergleichsvideo wird erstellt...")
        self.progress.emit(0, 1)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                **OHNE_FENSTER)
        _, err = proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(self._t("FFmpeg konnte die Videos nicht zusammenfügen.\n",
                                       "FFmpeg could not combine the videos.\n")
                               + err.decode('utf-8', errors='ignore').strip()[:600])
        self.progress.emit(1, 1)
        self.finished_ok.emit(self._t(f"Vergleichsvideo fertig:\n{out_video}",
                                      f"Comparison video done:\n{out_video}"))

    def _run_compare_wandern(self, links, rechts, out_video, periode):
        """
        Vergleichsvideo mit wandernder Grenze: auf der einen Seite Video A
        (meist die Rohfassung), auf der anderen Video B (Purelapse). Wie die
        Grenze laeuft, sagt compare_bewegung (siehe wander_linie): links <->
        rechts, oben <-> unten, diagonal oder kreisend um die Mitte. Die
        Beschriftungen kommen aus compare_text_a / compare_text_b.

        Beide Videos werden Bild fuer Bild eingelesen (FFmpeg -> Rohdaten),
        an der Grenze zusammengesetzt und neu kodiert - schneller als ein
        FFmpeg-Filter mit einer Formel je Bildpunkt, auch bei 4K. Video B
        wird auf Groesse und Bildrate von A gebracht.
        """
        info_a = video_eckdaten(links)
        info_b = video_eckdaten(rechts)
        if not info_a or not info_b:
            fehlt = links if not info_a else rechts
            raise RuntimeError(self._t(f"Video nicht lesbar: {fehlt}",
                                       f"Video not readable: {fehlt}"))
        w, h, fps, dauer_a = info_a
        dauer = min(dauer_a or 0, info_b[3] or 0) or (dauer_a or info_b[3] or 0)
        gesamt = max(1, int(round(dauer * fps))) if dauer else 0
        self.output_ready.emit(os.path.dirname(out_video))
        self.log.emit(self._t("> Erzeuge Vergleichsvideo (wandernde Grenze):",
                              "> Creating comparison video (moving boundary):"))
        art = self.p.get('compare_bewegung', 'lr')
        if art not in WANDER_ARTEN:
            art = 'lr'
        texte = (self.p.get('compare_text_a', self._t("Rohfassung", "Untouched")),
                 self.p.get('compare_text_b', "Purelapse"))
        namen = {'lr': ("links <-> rechts", "left <-> right"),
                 'ou': ("oben <-> unten", "top <-> bottom"),
                 'diag': ("diagonal", "diagonal"),
                 'kreis': ("kreisend", "rotating")}[art]
        self.log.emit(f"  {w}x{h}, {fps:g} fps, " + self._t(
            f"{namen[0]}, eine Runde in {periode:g} s, Beschriftung: "
            f"„{texte[0]}“ / „{texte[1]}“",
            f"{namen[1]}, one round in {periode:g} s, labels: "
            f"“{texte[0]}” / “{texte[1]}”"))
        self.status.emit("Vergleichsvideo wird erstellt...")
        lesen = [FFMPEG_BIN, "-loglevel", "error", "-i"]
        roh = ["-an", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        cmd_a = lesen + [links, "-vf", f"scale={w}:{h}"] + roh
        cmd_b = lesen + [rechts, "-vf", f"fps={fps:g},scale={w}:{h}"] + roh
        cmd_enc = [FFMPEG_BIN, "-y", "-loglevel", "error",
                   "-f", "rawvideo", "-vcodec", "rawvideo", "-s", f"{w}x{h}",
                   "-pix_fmt", "bgr24", "-r", f"{fps:g}", "-i", "-",
                   "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                   "-pix_fmt", "yuv420p", out_video]
        self.log.emit(" ".join(cmd_enc) + "\n")
        fehler_a, fehler_b = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        dec_a = subprocess.Popen(cmd_a, stdout=subprocess.PIPE, stderr=fehler_a, **OHNE_FENSTER)
        dec_b = subprocess.Popen(cmd_b, stdout=subprocess.PIPE, stderr=fehler_b, **OHNE_FENSTER)
        enc = None
        groesse = w * h * 3
        start = time.time()
        n = 0
        gelesen = False
        try:
            enc = self._start_encoder(cmd_enc)
            while True:
                self._check_abort()
                ba = dec_a.stdout.read(groesse)
                bb = dec_b.stdout.read(groesse)
                if len(ba) < groesse or len(bb) < groesse:
                    break
                a = np.frombuffer(ba, np.uint8).reshape(h, w, 3)
                b = np.frombuffer(bb, np.uint8).reshape(h, w, 3)
                frame = wander_bild(a, b, wander_linie(art, n / fps, periode, w, h),
                                    texte, art)
                try:
                    enc.stdin.write(frame.tobytes())
                except BrokenPipeError:
                    raise RuntimeError(self._t("Der Video-Encoder (FFmpeg) ist abgestürzt:\n",
                                               "The video encoder (FFmpeg) crashed:\n")
                                       + self._encoder_error().strip())
                n += 1
                self._fortschritt("Vergleichsvideo", n, max(gesamt, n), start)
            gelesen = n > 0
        finally:
            for d_ in (dec_a, dec_b):
                prozess_beenden(d_)
                try:
                    d_.stdout.close()
                except OSError:
                    pass
                d_.wait()
            if not gelesen and enc is not None:
                # Abbruch, Fehler oder nichts gelesen: kein halbes Video
                prozess_beenden(enc)
                enc.wait()
                try:
                    os.remove(out_video)
                except OSError:
                    pass
        if n == 0:
            meldung = []
            for f_ in (fehler_a, fehler_b):
                f_.seek(0)
                meldung.append(f_.read().decode('utf-8', 'ignore').strip())
            raise RuntimeError(self._t("FFmpeg konnte die Videos nicht lesen.\n",
                                       "FFmpeg could not read the videos.\n")
                               + " ".join(m for m in meldung if m)[:600])
        self._finish_encoder(enc)
        self.progress.emit(1, 1)
        self.finished_ok.emit(self._t(f"Vergleichsvideo fertig:\n{out_video}",
                                      f"Comparison video done:\n{out_video}"))

    def _run_jpg(self):
        p = self.p
        abs_target_dir = p['target_dir']
        files = self._fuer_messung(p['files'])
        roi = p.get('roi_rel')
        entflackern = bool(p.get('entflackern', True))
        if entflackern:
            self.log.emit(self._t(f"> Starte JPG-Deflicker Workflow ({len(files)} Bilder).",
                    f"> Starting JPG deflicker workflow ({len(files)} images)."))
        else:
            self.log.emit(self._t(f"> JPG-Zeitraffer OHNE Entflackern ({len(files)} Bilder): "
                                  "die Helligkeit bleibt, wie sie ist.",
                                  f"> JPG timelapse WITHOUT deflickering ({len(files)} images): "
                                  "the brightness stays as it is."))
        luma_vals, b_vals, g_vals, r_vals, valid_files = [], [], [], [], []
        felder = []
        unlesbar = []
        start_time = time.time()
        for i, f in enumerate(files if entflackern else ()):
            self._check_abort()
            res = get_brightness_jpg(f, roi, mit_feldern=True)
            if res:
                felder.append(res[4])
                luma_vals.append(res[0])
                b_vals.append(res[1])
                g_vals.append(res[2])
                r_vals.append(res[3])
                valid_files.append(f)
            else:
                unlesbar.append(f)
            self._fortschritt("Lese Daten", i + 1, len(files), start_time,
                              zusatz=os.path.basename(f))
        if unlesbar:
            # Eine kaputte oder leere Datei beendet den Lauf nicht - sie wird
            # uebersprungen und hier benannt.
            namen = ", ".join(os.path.basename(x) for x in unlesbar[:5])
            mehr = f" (und {len(unlesbar) - 5} weitere)" if len(unlesbar) > 5 else ""
            mehr_en = f" (and {len(unlesbar) - 5} more)" if len(unlesbar) > 5 else ""
            self.log.emit(self._t(
                f"! {len(unlesbar)} Datei(en) ließen sich nicht lesen und bleiben "
                f"außen vor: {namen}{mehr}",
                f"! {len(unlesbar)} file(s) could not be read and are left out: "
                f"{namen}{mehr_en}"))
        if not entflackern:
            valid_files = list(files)
            fac_b = fac_g = fac_r = np.ones(len(valid_files))
            kennlinie = None
        else:
            if len(valid_files) < 3:
                raise RuntimeError(self._t("Zu wenige lesbare JPG-Dateien für die Analyse.",
                                           "Too few readable JPG files for the analysis."))
            self.status.emit(self._t("Vergleiche mit dem Hintergrund...",
                                     "Comparing with the background..."))
            mittel = np.maximum(np.array([b_vals, g_vals, r_vals],
                                         dtype=np.float64).T, 1e-3)
            verlauf, kennlinie = licht_messen(felder, np.log2(mittel), self._check_abort)
            b_vals, g_vals, r_vals = 2.0 ** verlauf.T
            felder = None
            if kennlinie is not None:
                self.log.emit(self._t(
                    "> Kennlinie der Kamera gemessen: Schatten, Mitten und Lichter "
                    "werden getrennt ausgeglichen.",
                    "> Camera response measured: shadows, midtones and highlights "
                    "are balanced separately."))
            a_luma = np.maximum(0.1140 * b_vals + 0.5870 * g_vals
                                + 0.2989 * r_vals, 1e-3)
            t_luma = two_pass_smooth(a_luma, p['scene_int'], p['smooth_val'])
            t_luma = t_luma * (2 ** p['ev_val'])

            def _channel_gain(values):
                a_c = np.maximum(np.asarray(values, dtype=np.float64), 1e-3)
                ratio = two_pass_smooth(a_c / a_luma, 0, p['smooth_val'])
                return np.clip((t_luma * ratio) / a_c, 0.125, 8.0)

            fac_b = _channel_gain(b_vals)
            fac_g = _channel_gain(g_vals)
            fac_r = _channel_gain(r_vals)
        # Gemessen und geglaettet wird ueber den Saum der Nacht hinweg
        # (_fuer_messung), damit der Verlauf in der Daemmerung stimmt. Ins
        # Video kommt die Nacht nicht.
        video_files = self._ohne_nacht(valid_files)
        hot_idx = None
        if p.get('hotpixel'):
            self.log.emit(self._t("> Suche defekte Sensorpixel über die gesamte Sequenz...",
                "> Searching for defective sensor pixels across the whole sequence..."))
            hot_idx = build_hotpixel_map(valid_files, self.status, self._check_abort)
            if hot_idx is None:
                self.log.emit(self._t("> Keine dauerhaft auffälligen Pixel gefunden.",
                "> No permanently conspicuous pixels found."))
            else:
                self.log.emit(self._t(f"> {hot_idx[0].size} defekte Bildpunkte werden korrigiert.",
                f"> {hot_idx[0].size} defective pixels are corrected."))
        stab_diffs = self._versatz_bestimmen(video_files)
        out_dir = zwischen_ordner(abs_target_dir)
        os.makedirs(out_dir, exist_ok=True)
        ffmpeg_proc, out_video = None, None
        render_sequence = list(video_files)
        if p['reverse_play']:
            render_sequence.reverse()
        verstaerkung = {f: (fb, fg, fr) for f, fb, fg, fr
                        in zip(valid_files, fac_b, fac_g, fac_r)}
        width = p['width']
        calc_height = int(width * 9 / 16)
        if p['make_video']:
            out_video = self._get_output_video_path()
            ffmpeg_cmd = self._build_ffmpeg_cmd(width, calc_height, out_video)
            self.log.emit(self._t("\n> STARTE FFMPEG ENCODER:",
                "\n> STARTING FFMPEG ENCODER:"))
            self.log.emit(" ".join(ffmpeg_cmd) + "\n")
            ffmpeg_proc = self._start_encoder(ffmpeg_cmd)

        def laden(f):
            roh = bild_datei_lesen(f, cv2.IMREAD_COLOR)
            if roh is None:
                return None
            img = cv2.LUT(roh, helligkeits_tabelle(
                verstaerkung[f], kennlinie, p['ev_val'] if entflackern else 0.0))
            if hot_idx is not None:
                img = apply_hotpixel_fix(img, hot_idx)
            return img

        def speichern(bild, f):
            # Ueber die Kennung, nicht ueber den blossen Dateinamen: mit
            # Unterordnern heissen die Bilder verschiedener Tage gleich
            # ("08-24-45.jpg") und ueberschrieben sich sonst gegenseitig
            # in einem flachen Ordner.
            ziel = kennung_datei(out_dir, datei_stamm(f), ".jpg")
            ok, daten = cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise RuntimeError(self._t(f"{os.path.basename(f)} ließ sich nicht kodieren.",
                                           f"{os.path.basename(f)} could not be encoded."))
            datei_atomar(ziel, daten.tobytes())

        start_time = time.time()
        anzahl = self._video_bauen(render_sequence, laden, lambda f: f, ffmpeg_proc,
                                   stab_diffs, width, calc_height, speichern=speichern,
                                   entrauschen=True)
        self._schritt_fertig("Video", anzahl, start_time)
        if p['make_video'] and ffmpeg_proc:
            self._finish_encoder(ffmpeg_proc)
            telefon = (self._telefon_fassung(out_video, p.get('fps'))
                       if p.get('telefon') else None)
            self.finished_ok.emit(self._t(
                f"Video fertig:\n{out_video}" + (f"\nFürs Telefon:\n{telefon}" if telefon else ""),
                f"Video done:\n{out_video}" + (f"\nFor the phone:\n{telefon}" if telefon else "")))
        else:
            self.finished_ok.emit(self._t(f"Entflackerte JPGs liegen in:\n{out_dir}",
                                          f"Deflickered JPGs are in:\n{out_dir}"))

    def _check_white_balance(self, meas):
        """Warnt, wenn der Kamera-Weissabgleich innerhalb der Sequenz schwankt."""
        rg = np.array([m.get('wb_rg', 0.0) for m in meas], dtype=np.float64)
        bg = np.array([m.get('wb_bg', 0.0) for m in meas], dtype=np.float64)
        if rg.size < 5 or not np.all(rg > 0) or not np.all(bg > 0):
            return

        def zappeln(v):
            ev = np.log2(v)
            m = ev.size
            h = np.array([ev[i] - np.median(ev[max(0, i - 4):min(m, i + 5)])
                          for i in range(m)])
            return float(h.std()), float(np.log2(v.max() / v.min()))

        r_hf, r_span = zappeln(rg)
        b_hf, b_span = zappeln(bg)
        hf = max(r_hf, b_hf)
        span = max(r_span, b_span)
        if hf < 0.004 and span < 0.02:
            self.log.emit(self._t("> Weißabgleich: konstant über die ganze Sequenz.",
                "> White balance: constant across the whole sequence."))
            return
        self.log.emit(self._t(f"> Weißabgleich schwankt: Zappeln {hf:.3f} EV, "
                      f"Gesamtspanne {span:.2f} EV (Rot/Grün und Blau/Grün).",
                f"> White balance varies: jitter {hf:.3f} EV, total span {span:.2f} EV (red/green and blue/green)."))
        if hf >= 0.004:
            self.log.emit(
                self._t("> WARNUNG: Die Kamera stand offenbar auf automatischem "
                "Weißabgleich. Der Deflicker korrigiert nur die Helligkeit - "
                "das Farbflackern bleibt im Video sichtbar.",
                "> WARNING: The camera apparently used automatic white balance. The deflicker only corrects brightness - the colour flicker stays visible in the video."))
            self.log.emit(
                self._t("> Abhilfe: im RAW-Programm das erste und das letzte Bild als "
                "Keyframe markieren und beiden denselben festen Weißabgleich "
                "geben. Purelapse schreibt ihn dann in alle Bilder dazwischen.",
                "> Remedy: mark the first and the last image as keyframes in the RAW program and give both the same fixed white balance. Purelapse then writes it into all images in between."))

    def _pruefe_darktable_xmp(self, files):
        """
        Darktable: Purelapse traegt die Belichtung in die XMP-Dateien ein,
        die Darktable beim Import anlegt - es erzeugt sie nicht selbst.
        Fehlen sie, scheiterte Pass 1 bisher erst nach der ganzen Messung
        an der ersten Datei. Jetzt wird vorher geprueft und erklaert.
        """
        fehlend = []
        for f in files:
            ok, grund = dt_sidecar_bereit(sidecar(f))
            if not ok:
                fehlend.append((os.path.basename(f), grund))
        if not fehlend:
            return
        en = self.p.get('lang') == 'en'
        gruende_en = {"fehlt": "missing", "nicht lesbar": "not readable",
                      "ohne Darktable-Bearbeitungsliste": "no darktable history"}
        beispiele = "\n".join(f"  {n}: {gruende_en.get(g, g) if en else g}"
                               for n, g in fehlend[:5])
        if len(fehlend) > 5:
            beispiele += (f"\n  ... and {len(fehlend) - 5} more" if en
                          else f"\n  ... und {len(fehlend) - 5} weitere")
        if en:
            raise RuntimeError(
                f"{len(fehlend)} of {len(files)} images have no darktable "
                "sidecar (.xmp) that Purelapse could write the correction into:\n"
                f"{beispiele}\n\n"
                "With darktable, Purelapse writes into the XMP files that "
                "darktable itself creates on import.\n\n"
                "Remedy - either of these:\n"
                "A) Import the folder once in darktable (lighttable → import → "
                "add to library). In darktable's preferences → storage, "
                "\u201cwrite sidecar file for each image\u201d must be set to "
                "\u201con import\u201d. Then start pass 1 again.\n"
                "B) In Purelapse's settings choose ART or RawTherapee as the "
                "engine - they create their profiles themselves.")
        raise RuntimeError(
            f"Für {len(fehlend)} von {len(files)} Bildern gibt es keine "
            "Darktable-Begleitdatei (.xmp), in die Purelapse die Korrektur "
            "eintragen könnte:\n"
            f"{beispiele}\n\n"
            "Purelapse schreibt bei Darktable in die XMP-Dateien, die Darktable "
            "selbst beim Import anlegt.\n\n"
            "Abhilfe - eines von beiden:\n"
            "A) Den Ordner einmal in Darktable importieren (Leuchttisch → "
            "Importieren → Ordner hinzufügen). In Darktable unter Einstellungen "
            "→ Speicherung muss \u201eXMP-Dateien schreiben\u201c auf "
            "\u201ebeim Import\u201c stehen. Danach Pass 1 erneut starten.\n"
            "B) In Purelapse unter Einstellungen als Engine ART oder RawTherapee "
            "wählen - die legen ihre Profile selbst an.")

    def _pruefe_lightroom_xmp(self, files):
        """
        Lightroom: Purelapse schreibt nur in XMP-Dateien, die Lightroom mit
        den Entwicklungseinstellungen angelegt hat. Eine selbst erzeugte
        Datei wuerde beim Einlesen in Lightroom alles, was im Katalog
        eingestellt ist (Zuschnitt, Profil, Objektivkorrektur ...), auf
        Grundwerte setzen.
        """
        dng = [f for f in files if f.lower().endswith('.dng')]
        if dng:
            raise RuntimeError(self._t(
                f"{len(dng)} Bilder sind DNG-Dateien. Lightroom speichert deren "
                "Einstellungen in der DNG-Datei selbst, nicht in einer XMP "
                "daneben - und in die Originale schreibt Purelapse nicht.\n\n"
                "Für DNG bitte ART, RawTherapee oder Darktable als Engine wählen.",
                f"{len(dng)} images are DNG files. Lightroom stores their settings "
                "inside the DNG file itself, not in an XMP next to it - and "
                "Purelapse does not write into the originals.\n\n"
                "For DNG please choose ART, RawTherapee or darktable as the engine."))
        fehlend = []
        for f in files:
            ok, grund = lr_sidecar_bereit(sidecar(f))
            if not ok:
                fehlend.append((os.path.basename(f), grund))
        if not fehlend:
            return
        en = self.p.get('lang') == 'en'
        gruende_en = {"fehlt": "missing", "nicht lesbar": "not readable",
                      "ohne Entwicklungseinstellungen": "no develop settings"}
        beispiele = "\n".join(f"  {n}: {gruende_en.get(g, g) if en else g}"
                               for n, g in fehlend[:5])
        if len(fehlend) > 5:
            beispiele += (f"\n  ... and {len(fehlend) - 5} more" if en
                          else f"\n  ... und {len(fehlend) - 5} weitere")
        if en:
            raise RuntimeError(
                f"{len(fehlend)} of {len(files)} images have no Lightroom XMP "
                f"with develop settings:\n{beispiele}\n\n"
                "In Lightroom Classic: select ALL frames of the sequence → "
                "Metadata → Save Metadata to File (Ctrl+S). Then start again.")
        raise RuntimeError(
            f"Für {len(fehlend)} von {len(files)} Bildern gibt es keine "
            f"Lightroom-XMP mit Entwicklungseinstellungen:\n{beispiele}\n\n"
            "In Lightroom Classic: ALLE Bilder der Serie auswählen → "
            "Metadaten → Metadaten in Datei speichern (Strg+S). Danach "
            "erneut starten.")

    def _pruefe_rapidraw(self, files):
        """
        RapidRAW: mindestens ein Bild der Serie muss dort bearbeitet sein.
        Aus ihm (bzw. den Keyframes) kommt der Look fuer alle anderen -
        Purelapse erfindet keinen eigenen.
        """
        vorlage, _quelle = find_arp_template(self.p['target_dir'], files)
        if vorlage is None:
            raise RuntimeError(self._t(RR_RRDATA_FEHLT['de'], RR_RRDATA_FEHLT['en']))

    def _pruefe_engine_dateien(self, files):
        """Darktable, Lightroom und RapidRAW: die Begleitdateien muessen von dort kommen."""
        if eng('kind') == 'darktable':
            self._pruefe_darktable_xmp(files)
        elif eng('kind') == 'lightroom':
            self._pruefe_lightroom_xmp(files)
        elif eng('kind') == 'rapidraw':
            self._pruefe_rapidraw(files)

    def _basisprofil(self, abs_target_dir, files, probe):
        """
        Das Basisprofil der Engine, aus dem fehlende Begleitdateien entstehen:
        aus dem Ordner, aus den Einstellungen oder einmalig von der Engine
        erzeugt. Ohne eines bricht der Lauf ab - siehe Meldung.
        """
        p = self.p
        template, tpl_src = find_arp_template(abs_target_dir, files)
        if template is None and p.get('art_cli_path'):
            self.log.emit(self._t(f"> Kein {eng('label')}-Basisprofil vorhanden. "
                          f"Lasse {eng('label')} einmalig eines erzeugen...",
                f"> No {eng('label')} base profile available. Letting {eng('label')} create one once..."))
            self.status.emit("Erzeuge einmalig ein Basisprofil...")
            template, tpl_src = bootstrap_arp_template(p['art_cli_path'], probe)
            if template is not None:
                self.log.emit(self._t("> Basisprofil erzeugt und dauerhaft gespeichert. "
                              "Dieser Schritt entfällt künftig.",
                "> Base profile created and stored permanently. This step is not needed again."))
        if template is None:
            if self.p.get('lang') == 'en':
                raise RuntimeError(
                    f"No valid {eng('label')} base profile found.\n\n"
                    "Purelapse must not create a sidecar file from nothing: a "
                    "profile consisting only of [Exposure] is discarded by some "
                    "engines, and the deflicker correction would have no effect.\n\n"
                    "Two ways, each needed only once:\n\n"
                    f"A) Enter a valid path to {eng('bin')} in the settings. "
                    "Purelapse then has the default profile created on the next "
                    "pass 1.\n\n"
                    f"B) Open an image in {eng('label')}, choose 'save profile' "
                    "and select that file as the base profile in the settings.")
            raise RuntimeError(
                f"Kein gültiges {eng('label')}-Basisprofil gefunden.\n\n"
                "Purelapse darf keine Sidecar-Datei aus dem Nichts erzeugen: ein Profil, "
                "das nur aus [Exposure] besteht, wird von manchen Engines verworfen und "
                "die Deflicker-Korrektur bleibt wirkungslos.\n\n"
                "Zwei Wege, beide nur ein einziges Mal nötig:\n\n"
                f"A) In den Einstellungen einen gültigen Pfad zu {eng('bin')} eintragen. "
                "Purelapse lässt sich das Standardprofil dann beim nächsten Pass 1 "
                "selbst erzeugen.\n\n"
                f"B) In {eng('label')} ein Bild öffnen, 'Profil speichern' wählen und "
                "die Datei in den Einstellungen als Basisprofil auswählen."
            )
        self.log.emit(self._t(f"> Basisprofil: {tpl_src}",
                f"> Base profile: {tpl_src}"))
        return template

    def _profile_ohne_entflackern(self, files):
        """
        Bereitet die Profile fuer einen Lauf OHNE Entflackern vor.

        Jedes Bild bekommt sein vollstaendiges Profil mit Belichtung 0 - die
        Helligkeit bleibt, wie die Kamera sie aufgenommen hat. Keyframes
        behalten, was der Nutzer an ihnen eingestellt hat: von ihrer
        Belichtung wird abgezogen, was ein frueherer Pass 1 und die
        Nachkalibrierung beigesteuert hatten.

        Mehrfach aufgerufen aendert sich nichts mehr - Pass 2 ruft das
        deshalb selbst noch einmal auf und braucht keinen Pass 1.
        """
        p = self.p
        d = p['target_dir']
        self._pruefe_engine_dateien(files)
        template = self._basisprofil(d, files, files[0])
        alt_basis = load_base_ev(d)
        alt_kalib = load_calib(d)
        neu_basis = {}
        geaendert = 0
        for i, f in enumerate(files):
            self._check_abort()
            name = bild_name(f)
            arp_path = sidecar(f)
            vorher = read_arp_dict(arp_path)
            belichtung = 0.0
            if check_is_keyframe(arp_path):
                exp = vorher.get('Exposure', {})
                if 'Compensation' in exp:
                    try:
                        belichtung = (float(exp.get('Compensation', 0.0))
                                      - float(alt_basis.get(name, 0.0))
                                      - float(alt_kalib.get(name, 0.0)))
                    except (TypeError, ValueError):
                        belichtung = 0.0
            write_arp_file(f, belichtung, template, hotpixel=p.get('hotpixel', False))
            if read_arp_dict(arp_path) != vorher:
                geaendert += 1
            neu_basis[name] = 0.0
            self.status.emit(f"Schreibe Sidecar: {name}")
            self.progress.emit(i + 1, len(files))
        save_base_ev(d, neu_basis)
        modus_schreiben(d, False)
        try:
            os.remove(pl_datei(d, CALIB_DB))
        except OSError:
            pass
        self.log.emit(self._t(
            f"> Profile ohne Entflackern: {len(files)} Bilder, {geaendert} davon angepasst.",
            f"> Profiles without deflickering: {len(files)} frames, {geaendert} of them adjusted."))

    def _run_raw_pass1(self):
        p = self.p
        abs_target_dir = p['target_dir']
        files = self._fuer_messung(p['files'])
        roi = p.get('roi_rel')
        luma_vals, valid_files, meas = [], [], []
        if not p.get('entflackern', True):
            self.log.emit(self._t(
                "> Pass 1 OHNE Entflackern: nichts wird vermessen, die Profile "
                "werden nur vorbereitet.",
                "> Pass 1 WITHOUT deflickering: nothing is measured, the "
                "profiles are only prepared."))
            self._profile_ohne_entflackern(files)
            self.finished_ok.emit(self._t(
                "Pass 1 abgeschlossen - ohne Entflackern. Die Profile sind "
                "vorbereitet, die Helligkeit bleibt, wie die Kamera sie "
                "aufgenommen hat.\n\nWeiter mit Pass 2 (Video rendern). "
                "Keyframes werden wie gewohnt überblendet.",
                "Pass 1 complete - without deflickering. The profiles are "
                "prepared, the brightness stays as the camera recorded it."
                "\n\nNext: pass 2 (render video). Keyframes are blended as "
                "usual."))
            return
        self.log.emit(self._t("> Starte RAW Pass 1 (Analyse)...",
                "> Starting RAW pass 1 (analysis)..."))
        self._pruefe_engine_dateien(files)
        start_time = time.time()
        threads = mess_threads(p.get('cores', 1))
        if threads > 1:
            self.log.emit(self._t(f"> Vermesse {threads} Bilder gleichzeitig.",
                f"> Measuring {threads} images at once."))
        gemessen = parallel_messen(
            measure_nef, [(f, roi) for f in files], threads, self._check_abort,
            lambda fertig, gesamt: self._fortschritt(
                "Analysiere RAWs", fertig, gesamt, start_time,
                zusatz=os.path.basename(files[fertig - 1])))
        for f, m in zip(files, gemessen):
            if m is not None and m['luma'] > 0:
                luma_vals.append(m['luma'])
                valid_files.append(f)
                meas.append(m)
        self._schritt_fertig("Analyse der RAWs", len(files), start_time)
        # Ausgefressene Lichter aus den Sensordaten - belastbarer als die
        # vorlaeufige Angabe aus den Vorschaubildern beim Einlesen.
        c_anzahl, c_gesamt, c_schlimmste = lichter_auswerten(
            [m['clip'] for m in meas], CLIP_SCHWELLE_RAW)
        self.clip_report.emit(c_anzahl, c_gesamt, list(c_schlimmste))
        if len(valid_files) < 3:
            raise RuntimeError(self._t("Zu wenige lesbare RAW-Dateien für die Analyse.",
                                       "Too few readable RAW files for the analysis."))
        template = self._basisprofil(abs_target_dir, files, valid_files[0])
        self.log.emit(self._t("> Berechne geglättete Luma-Zielkurve und schreibe Sidecar-Dateien.",
                "> Computing the smoothed luma target curve and writing sidecar files."))
        a_luma = np.array(luma_vals)
        target_luma = two_pass_smooth(a_luma, p['scene_int'], p['smooth_val'])
        target_luma = target_luma * (2 ** p['ev_val'])
        mev = np.log2(np.maximum(a_luma, 1e-6))
        hf = np.array([mev[i] - np.median(mev[max(0, i - 4):min(len(mev), i + 5)])
                       for i in range(len(mev))])
        need = np.log2(np.maximum(target_luma, 1e-6)) - mev - p['ev_val']
        self.log.emit(self._t(f"> Gemessenes Flackern: {hf.std():.3f} EV | "
                      f"verlangte Korrektur: {need.std():.3f} EV "
                      f"({need.min():+.2f} bis {need.max():+.2f})",
                f"> Measured flicker: {hf.std():.3f} EV | required correction: {need.std():.3f} EV ({need.min():+.2f} to {need.max():+.2f})"))
        self._check_white_balance(meas)
        if need.std() > max(0.15, 3.0 * hf.std()):
            mild = np.log2(two_pass_smooth(a_luma, 0, 25)) - mev
            grund, grund_en = [], []
            if p['smooth_val'] >= 85:
                grund.append(f"Deflicker-Stärke {p['smooth_val']}% (Richtung Gerade)")
                grund_en.append(f"deflicker strength {p['smooth_val']}% (towards a straight line)")
            elif p['smooth_val'] >= 60:
                grund.append(f"hohe Deflicker-Stärke {p['smooth_val']}%")
                grund_en.append(f"high deflicker strength {p['smooth_val']}%")
            if p['scene_int'] in (1, 2):
                grund.append("Szenario '" + ("Sunrise" if p['scene_int'] == 1 else "Sunset")
                             + "' (erzwingt monotonen Verlauf)")
                grund_en.append("scenario '" + ("Sunrise" if p['scene_int'] == 1 else "Sunset")
                                + "' (forces a monotonic course)")
            self.log.emit(
                self._t(f"> HINWEIS: Die Korrektur ({need.std():.2f} EV) ist deutlich größer "
                f"als das gemessene Flackern ({hf.std():.3f} EV). Der Deflicker formt "
                "damit den Lichtverlauf um, nicht nur das Flackern."
                + (" Ursache: " + " und ".join(grund) + "." if grund else "")
                + " Zum Vergleich: bei Stärke 25 und Szenario 'Constant' wären es "
                  f"{mild.std():.2f} EV. Ist die Umformung gewollt, kann der Hinweis "
                  "ignoriert werden.",
                f"> NOTE: The correction ({need.std():.2f} EV) is much larger than the measured flicker ({hf.std():.3f} EV). The deflicker therefore reshapes the course of the light, not just the flicker." + (" Cause: " + " and ".join(grund_en) + "." if grund_en else "") + f" For comparison: with strength 25 and scenario 'Constant' it would be {mild.std():.2f} EV. If the reshaping is intended, this note can be ignored."))
        old_base = load_base_ev(abs_target_dir)
        new_base = {}
        report = []
        for i, f in enumerate(valid_files):
            self._check_abort()
            name = bild_name(f)
            arp_path = sidecar(f)
            ev_offset = math.log2(max(float(target_luma[i]), 1e-6) / max(luma_vals[i], 1e-6))
            delta = 0.0
            if name in old_base and check_is_keyframe(arp_path):
                try:
                    current = float(read_arp_dict(arp_path).get('Exposure', {}).get('Compensation', 0.0))
                    delta = current - float(old_base[name])
                except (TypeError, ValueError):
                    delta = 0.0
            write_arp_file(f, ev_offset + delta, template,
                           hotpixel=p.get('hotpixel', False))
            new_base[name] = round(float(ev_offset), 4)
            check = read_arp_dict(arp_path)
            try:
                written = float(check.get('Exposure', {}).get('Compensation', 'nan'))
            except ValueError:
                written = float('nan')
            report.append({
                'idx': i, 'file': name,
                'measured_luma': round(luma_vals[i], 4),
                'target_luma': round(float(target_luma[i]), 4),
                'ev_offset': round(float(ev_offset), 4),
                'delta': round(delta, 4),
                'written_comp': written,
                'arp_sections': len(check),
                'exposure_enabled': check.get('Exposure', {}).get('Enabled', ''),
                'clip_frac': round(meas[i]['clip'], 5),
                'black_frac': round(meas[i]['black'], 5),
                'wb_rg': round(meas[i].get('wb_rg', 0.0), 5),
                'wb_bg': round(meas[i].get('wb_bg', 0.0), 5),
            })
            self.status.emit(f"Schreibe Sidecar: {name}")
            self.progress.emit(i + 1, len(valid_files))
        save_base_ev(abs_target_dir, new_base)
        modus_schreiben(abs_target_dir, True)
        # Die Nachkalibrierung von Pass 2 korrigiert die Abweichung zu DIESEN
        # Basiswerten. Nach einer neuen Messung gelten die alten Korrekturen
        # nicht mehr - sie wuerden sonst in jeden weiteren Lauf eingerechnet.
        try:
            os.remove(pl_datei(abs_target_dir, CALIB_DB))
            self.log.emit(self._t("> Alte Nachkalibrierung verworfen - sie gehörte zur vorigen Messung.",
                                  "> Old recalibration discarded - it belonged to the previous measurement."))
        except OSError:
            pass
        self._save_report("purelapse_pass1.csv", report)
        self._validate_profiles(valid_files, template, "nach Pass 1")
        clipped = sum(1 for r in report if r['clip_frac'] > 0.01)
        if clipped:
            self.log.emit(self._t(f"> HINWEIS: {clipped} von {len(report)} Bildern haben ausgefressene "
                          "Lichter. Die Messung lässt diese Stellen aus, der Deflicker "
                          "bleibt davon unberührt. Die Lichter selbst sind verloren - "
                          "wird die Sonne rosa, hilft 'Lichter rekonstruieren' in einem Keyframe.",
                f"> NOTE: {clipped} of {len(report)} images have blown highlights. The measurement leaves these areas out, the deflicker is not affected. The highlights themselves are lost - if the sun turns pink, 'reconstruct highlights' in a keyframe helps."))
        self.finished_ok.emit(self._t(
            "Pass 1 abgeschlossen - die Helligkeit ist vermessen, die "
            "Korrektur steht in den Profilen.\n\n"
            "Weiter mit Pass 2 (Video rendern).\n\n"
            "Wer den Bildern vorher einen Look geben will: ein Bild als "
            "Keyframe markieren und über \"Keyframe einstellen\" oder in "
            + eng('label') + " bearbeiten. Das ist freiwillig.",
            "Pass 1 complete - the brightness has been measured and the "
            "correction is in the profiles.\n\n"
            "Next: pass 2 (render video).\n\n"
            "To give the frames a look first: mark a frame as a keyframe "
            "and edit it with \"Edit keyframe\" or in "
            + eng('label') + ". This is optional."
        ))

    def _automatik_einfrieren(self, files):
        """
        Stellt in allen Profilen ab, was die Engine fuer jedes Bild neu
        berechnen wuerde (auto-angepasste Tonkurve, Log-Automatik).

        Solche Funktionen geben jedem Bild eine eigene Tonkurve. Die
        Belichtung kann Purelapse nachregeln, eine von Bild zu Bild andere
        Kurve nicht - das Video flackert dann trotz sauberer Messwerte.
        """
        if eng('kind') != 'ini':
            return
        zaehler = {}
        for f in files:
            self._check_abort()
            pfad = sidecar(f)
            if not os.path.exists(pfad):
                continue
            d = read_arp_dict(pfad)
            geaendert = automatik_einfrieren(d)
            if geaendert:
                write_arp_dict(pfad, d)
                for art in geaendert:
                    zaehler[art] = zaehler.get(art, 0) + 1
        if zaehler.get('tonkurve'):
            self.log.emit(
                self._t(f"> Auto-angepasste Tonkurve in {zaehler['tonkurve']} Profilen "
                f"abgeschaltet. {eng('label')} hätte sonst für jedes Bild eine "
                "eigene Tonkurve berechnet - das flackert. Alle Bilder bekommen "
                "jetzt dieselbe feste Kurve (Standard-Filmkurve, sofern das "
                "Profil keine eigene hat).",
                f"> Auto-matched tone curve switched off in {zaehler['tonkurve']} profiles. Otherwise {eng('label')} would have computed its own tone curve for every image - that flickers. All images now get the same fixed curve (standard film curve unless the profile has its own)."))
        if zaehler.get('tonkurve_fest'):
            self.log.emit(
                self._t(f"> {zaehler['tonkurve_fest']} Profile: Tonkurve unverändert "
                "übernommen, aber aus dem Auto-Modus gelöst - in diesem Modus "
                f"ignoriert {eng('label')} Helligkeit und Kontrast.",
                f"> {zaehler['tonkurve_fest']} profiles: tone curve kept, but released from auto mode - in that mode {eng('label')} ignores brightness and contrast."))
        if zaehler.get('log'):
            self.log.emit(
                self._t(f"> Log-Tone-Mapping: Automatik in {zaehler['log']} Profilen "
                "abgeschaltet, die eingetragenen Werte gelten jetzt für alle "
                "Bilder.",
                f"> Log tone mapping: automatic switched off in {zaehler['log']} profiles, the entered values now apply to all images."))

    def _wb_entkoppeln(self, kf_idx, arp_files):
        """
        Weissabgleich der Keyframes von der Kamera loesen, wenn er wandert.

        Steht er auf "Kamera", nimmt die Engine fuer jedes Bild den Wert,
        den die Kamera bei genau dieser Aufnahme gemessen hat. Bei fester
        Einstellung an der Kamera ist das in der ganzen Serie derselbe und
        alles ist gut. Stand die Kamera dagegen auf Automatik, ist er von
        Bild zu Bild ein anderer - Flackern, das kein Deflicker auffaengt.

        Fuer die Bilder zwischen zwei Keyframes schreibt Purelapse ihn
        ohnehin fest: anders liesse er sich nicht ueberblenden. Nur die
        Keyframes selbst blieben bisher auf "Kamera" - und genau dort fiel
        die Engine auf den Kamerawert zurueck. Der Weissabgleich machte an
        jedem Keyframe einen kleinen Satz, und niemand erfuhr, warum.

        Geaendert wird nur die Einstellung, nicht der Wert: Die Temperatur
        steht bereits im Profil (ART und RawTherapee fuehren sie auch bei
        "Kamera" mit). Das Bild sieht also gleich aus, es haengt nur nicht
        mehr an der einzelnen Aufnahme.
        """
        if eng('kind') != 'ini' or len(kf_idx) < 2:
            return
        profile = {i: read_arp_dict(arp_files[i]) for i in kf_idx}
        werte = {i: wb_wert(p) for i, p in profile.items()}
        bekannt = {w for w in werte.values() if w is not None}
        if len(bekannt) < 2:
            return          # ueberall derselbe Weissabgleich: nichts zu tun
        betroffen = []
        for i in kf_idx:
            if wb_kamerawert(profile[i]) is None:
                continue
            if wb_festschreiben(profile[i]):
                write_arp_dict(arp_files[i], profile[i])
                betroffen.append(i)
        if not betroffen:
            return
        temps = sorted(w[0] for i, w in werte.items() if w is not None)
        spanne = f"{temps[0]:.0f}" if temps[0] == temps[-1] else f"{temps[0]:.0f} bis {temps[-1]:.0f}"
        self.log.emit(self._t(
            f"> Weißabgleich: In {len(betroffen)} Keyframes stand er auf "
            f"\u201eKamera\u201c, und die Werte gehen auseinander ({spanne} K). "
            f"{eng('label')} hätte dort den Wert der einzelnen Aufnahme genommen, "
            "zwischen den Keyframes dagegen den überblendeten - der Weißabgleich "
            "wäre an jedem Keyframe gesprungen. Er ist jetzt auch in den "
            "Keyframes festgeschrieben; die eingetragene Temperatur bleibt, wie "
            "sie war.",
            f"> White balance: in {len(betroffen)} keyframes it was set to "
            f"\u201ccamera\u201d and the values differ ({spanne} K). {eng('label')} "
            "would have used each shot's own value there, but the blended one in "
            "between - the white balance would have jumped at every keyframe. It is "
            "now fixed in the keyframes as well; the stored temperature is unchanged."))

    def _prepare_keyframe_profiles(self, files):
        """Verteilt die im RAW-Programm bearbeiteten Keyframe-Profile auf alle Bilder."""
        arp_files = [sidecar(f) for f in files]
        base_map = load_base_ev(self.p['target_dir'])
        calib_map = load_calib(self.p['target_dir'])

        def _calib(idx):
            try:
                return float(calib_map.get(bild_name(files[idx]), 0.0))
            except (TypeError, ValueError):
                return 0.0

        def _base_ev(idx):
            value = base_map.get(bild_name(files[idx]))
            if value is None:
                try:
                    value = float(read_arp_dict(arp_files[idx]).get('Exposure', {}).get('Compensation', 0.0))
                except (TypeError, ValueError):
                    value = 0.0
            return float(value)

        def _kf_delta(idx):
            belichtung = read_arp_dict(arp_files[idx]).get('Exposure', {})
            if 'Compensation' not in belichtung:
                # Kein Belichtungswert im Keyframe (Darktable ohne
                # Belichtungsmodul): dann hat der Nutzer daran auch nichts
                # geaendert. 0 als Gesamtwert ergaebe sonst minus Pass 1.
                return 0.0
            try:
                total = float(belichtung.get('Compensation', 0.0))
            except (TypeError, ValueError):
                total = 0.0
            return total - _base_ev(idx) - _calib(idx)

        kf_idx = [i for i in range(len(files)) if check_is_keyframe(arp_files[i])]
        if not kf_idx:
            self.log.emit(self._t("> WARNUNG: Keine Keyframes gefunden. "
                          f"{eng('label')} entwickelt mit den unveränderten Pass-1-Profilen.",
                f"> WARNING: No keyframes found. {eng('label')} develops with the unchanged pass 1 profiles."))
            return
        if not base_map:
            self.log.emit(self._t(f"> HINWEIS: Keine Pass-1-Basiswerte gefunden ({DEFLICKER_DB}). "
                          "Für exakte Übergänge bitte Pass 1 erneut laufen lassen.",
                f"> NOTE: No pass 1 base values found ({DEFLICKER_DB}). For exact transitions please run pass 1 again."))
        self.log.emit(self._t(f"> {len(kf_idx)} Keyframes gefunden. Berechne weiche Übergänge...",
                f"> {len(kf_idx)} keyframes found. Computing smooth transitions..."))
        self._wb_entkoppeln(kf_idx, arp_files)
        first, last = kf_idx[0], kf_idx[-1]
        # Fortschritt zeigen - vorher stand hier die Oberflaeche bei vielen
        # Bildern eine Weile scheinbar still
        verteilt = [0]
        anzahl = len(files) - len(kf_idx)
        start_verteilen = time.time()
        titel = self._t("Keyframe-Übergänge schreiben", "Writing keyframe transitions")

        def schreiben(i, profil):
            write_arp_dict(arp_files[i], profil)
            verteilt[0] += 1
            if verteilt[0] % 20 == 0 or verteilt[0] == anzahl:
                self._fortschritt(titel, verteilt[0], anzahl, start_verteilen)
        first_arp = strip_rank(read_arp_dict(arp_files[first]))
        last_arp = strip_rank(read_arp_dict(arp_files[last]))
        d_first, d_last = _kf_delta(first), _kf_delta(last)
        masken_plan, masken_masse = self._masken_planen(files, arp_files, kf_idx)
        if eng('kind') == 'rapidraw':
            hinweise = set()
            for i in kf_idx:
                hinweise.update(rr_hinweise(read_arp_dict(arp_files[i])))
            if 'basic_aus' in hinweise:
                self.log.emit(self._t(
                    "> HINWEIS: In einem Keyframe waren die Grundeinstellungen von "
                    "RapidRAW ausgeschaltet. Darin sitzt die Belichtung - Purelapse "
                    "schaltet sie für den Deflicker ein.",
                    "> NOTE: A keyframe had RapidRAW's basic adjustments switched "
                    "off. The exposure lives there - Purelapse switches them on for "
                    "the deflicker."))
            if 'masken' in hinweise and masken_plan is None:
                self.log.emit(self._t(
                    "> HINWEIS: Keyframes mit Masken oder KI-Retusche: diese gehen "
                    "nicht weich über, sondern wechseln in der Mitte zwischen zwei "
                    "Keyframes. Auf Bilder vor dem ersten bzw. nach dem letzten "
                    "Keyframe werden sie unverändert übertragen.",
                    "> NOTE: Keyframes with masks or AI retouching: these do not "
                    "blend but switch halfway between two keyframes. Frames before "
                    "the first and after the last keyframe get them unchanged."))
        if eng('kind') == 'darktable':
            self._dt_stapel_melden([strip_rank(read_arp_dict(arp_files[i])) for i in kf_idx])
            if self.p.get('hotpixel'):
                for i in kf_idx:
                    d = read_arp_dict(arp_files[i])
                    if d and 'dt:hotpixels#0' not in d:
                        set_raw_hotpixel(d, True)
                        write_arp_dict(arp_files[i], d)
                first_arp = strip_rank(read_arp_dict(arp_files[first]))
                last_arp = strip_rank(read_arp_dict(arp_files[last]))
        for i in range(0, first):
            self._check_abort()
            new_arp = {sec: dict(params) for sec, params in first_arp.items()}
            set_exposure(new_arp, _base_ev(i) + d_first + _calib(i))
            set_raw_hotpixel(new_arp, self.p.get('hotpixel', False))
            schreiben(i, new_arp)
        for a in range(len(kf_idx) - 1):
            s_i, e_i = kf_idx[a], kf_idx[a + 1]
            s_arp = strip_rank(read_arp_dict(arp_files[s_i]))
            e_arp = strip_rank(read_arp_dict(arp_files[e_i]))
            d_s, d_e = _kf_delta(s_i), _kf_delta(e_i)
            harte = nicht_ueberblendbar(s_arp, e_arp)
            if masken_plan is not None:
                # Masken fuehrt die Maskenfuehrung - sie springen nicht mehr
                harte = [h for h in harte if h != (RR_SEK, 'masks') and h[1] != 'masks_history']
            if harte and e_i - s_i > 1:
                self.log.emit(
                    self._t("> ACHTUNG: Zwischen den Keyframes "
                    f"{os.path.basename(files[s_i])} und "
                    f"{os.path.basename(files[e_i])} lassen sich "
                    f"{len(harte)} Einstellungen nicht weich überblenden, "
                    "sie springen in der Mitte um: "
                    + ", ".join(f"[{sec}] {k}" for sec, k in harte[:4])
                    + (" ..." if len(harte) > 4 else "")
                    + ". Für einen weichen Verlauf diese Einstellung in "
                    "beiden Keyframes gleich wählen.",
                f"> WARNING: Between the keyframes {os.path.basename(files[s_i])} and {os.path.basename(files[e_i])} {len(harte)} settings cannot be blended smoothly, they switch over in the middle: " + ", ".join(f"[{sec}] {k}" for sec, k in harte[:4]) + (" ..." if len(harte) > 4 else "") + ". For a smooth transition choose the same setting in both keyframes."))
            for i in range(s_i + 1, e_i):
                self._check_abort()
                ratio = (i - s_i) / (e_i - s_i)
                new_arp = interpolate_arp_dicts(s_arp, e_arp, ratio)
                if masken_plan is not None:
                    masken_einsetzen(new_arp, masken_fuer_bild(masken_plan, i), masken_masse,
                                     s_arp, e_arp, ratio)
                set_exposure(new_arp, _base_ev(i) + d_s + (d_e - d_s) * ratio + _calib(i))
                set_raw_hotpixel(new_arp, self.p.get('hotpixel', False))
                schreiben(i, new_arp)
        for i in range(last + 1, len(files)):
            self._check_abort()
            new_arp = {sec: dict(params) for sec, params in last_arp.items()}
            set_exposure(new_arp, _base_ev(i) + d_last + _calib(i))
            set_raw_hotpixel(new_arp, self.p.get('hotpixel', False))
            schreiben(i, new_arp)
        prof = []
        for i, f in enumerate(files):
            d = read_arp_dict(arp_files[i])
            wb = d.get('White Balance', {})
            prof.append({
                'idx': i, 'file': bild_name(f),
                'keyframe': 1 if i in kf_idx else 0,
                'exposure': d.get('Exposure', {}).get('Compensation', ''),
                'wb_setting': wb.get('Setting', ''),
                'wb_temp': wb.get('Temperature', ''),
                'wb_green': wb.get('Green', ''),
                'wb_mult': wb.get('Multipliers', ''),
                'sections': len(d),
            })
        self._save_report("purelapse_profiles.csv", prof)
        self._validate_profiles(files, first_arp, "nach der Keyframe-Verteilung")

    def _masken_planen(self, files, arp_files, kf_idx):
        """
        Masken zwischen den Keyframes fuehren (Schalter im Schritt
        Keyframes): plant die Bahnen und sagt im Protokoll, welche Maske
        wie gefuehrt wird. Rueckgabe: (Plan oder None, Bildgroesse)
        """
        modus = self.p.get('masken_fuehrung', 'aus')
        if modus not in MASKEN_MINDEST:
            return None, None
        art = (self._t("auf einem Bogen", "along an arc") if modus == 'bogen'
               else self._t("auf einer Geraden", "along a straight line"))
        if not masken_unterstuetzt():
            self.log.emit(self._t(
                f"> Masken führen gibt es für alle Engines außer Lightroom - "
                f"bei {eng('label')} bleiben die Masken wie bisher.",
                f"> Guiding masks is available for all engines except Lightroom - "
                f"with {eng('label')} masks stay as before."))
            return None, None
        masse = bild_masse(files[0]) if engine_key() in ('rt', 'art', 'dt') else None
        plan = masken_planen([(i, strip_rank(read_arp_dict(arp_files[i]))) for i in kf_idx],
                             modus, masse)
        if not plan['bericht']:
            self.log.emit(self._t(
                f"> Masken {art} führen: In den Keyframes steht keine Formmaske, "
                f"die sich führen lässt ({MASKEN_ARTEN[engine_key()][0]}). Pinsel- "
                "und KI-Masken bleiben, wie sie sind.",
                f"> Guide masks {art}: the keyframes contain no shape mask that can "
                f"be guided ({MASKEN_ARTEN[engine_key()][1]}). Brush and AI masks "
                "stay as they are."))
            return plan, masse
        mindest = MASKEN_MINDEST[modus]
        for z in plan['bericht']:
            if z['gefuehrt']:
                self.log.emit(self._t(
                    f"> Maske „{z['name']}“: {z['keyframes']} Keyframes - wandert {art} mit."
                    + (" (Am Namen erkannt - in den Keyframes einzeln gezeichnet.)"
                       if z.get('am_namen') else "")
                    + (" (In jedem Keyframe die einzige Maske dieser Art - als dieselbe erkannt.)"
                       if z.get('an_art') else ""),
                    f"> Mask “{z['name']}”: {z['keyframes']} keyframes - moves {art}."
                    + (" (Matched by name - drawn separately in the keyframes.)"
                       if z.get('am_namen') else "")
                    + (" (The only mask of its kind in each keyframe - taken as the same.)"
                       if z.get('an_art') else "")))
            else:
                self.log.emit(self._t(
                    f"> Maske „{z['name']}“: nur in {z['keyframes']} Keyframe(s) "
                    f"hintereinander - {art} braucht mindestens {mindest}. Sie "
                    "bleibt wie ohne Führung.",
                    f"> Mask “{z['name']}”: only in {z['keyframes']} consecutive "
                    f"keyframe(s) - {art} needs at least {mindest}. It stays as "
                    "without guiding."))
        return plan, masse

    def _dt_stapel_melden(self, keyframes):
        """Sagt vor dem Verteilen, was aus den Darktable-Keyframes in die
        Bilder dazwischen geht - und was davon weich ueberblendet wird."""
        alle, weich = dt_stapel_uebersicht(keyframes)
        if not alle:
            self.log.emit(self._t(
                "> Darktable: In den Keyframes ist außer der Belichtung nichts "
                "eingestellt - es wird nur die Belichtung verteilt.",
                "> darktable: apart from exposure nothing is set in the "
                "keyframes - only exposure is distributed."))
            return
        self.log.emit(self._t(
            f"> Darktable: {len(alle)} Module aus den Keyframes gehen in alle "
            f"Bilder: {', '.join(alle)}.",
            f"> darktable: {len(alle)} modules from the keyframes go into all "
            f"frames: {', '.join(alle)}."))
        if weich:
            self.log.emit(self._t(
                "> In den Keyframes verschieden eingestellt und weich "
                f"überblendet: {', '.join(weich)}.",
                "> Set differently in the keyframes and blended smoothly: "
                f"{', '.join(weich)}."))

    def _diag(self):
        return bool(self.p.get('diag'))

    def _save_report(self, filename, rows):
        """Protokolldateien nur im Diagnose-Modus anlegen."""
        if self._diag():
            save_report(self.p['target_dir'], filename, rows)
            self.log.emit(self._t(f"> Diagnose: {filename} geschrieben",
                f"> Diagnostics: {filename} written"))

    def _validate_profiles(self, files, reference, label):
        """Prueft alle geschriebenen Sidecars gegen die Referenz."""
        if not reference:
            return
        issues, checked = [], 0
        for f in files:
            arp = sidecar(f)
            if not os.path.exists(arp):
                issues.append(self._t(f"{os.path.basename(f)}: Sidecar fehlt",
                                      f"{os.path.basename(f)}: sidecar missing"))
                continue
            checked += 1
            issues.extend(validate_arp(read_arp_dict(arp), reference, os.path.basename(f),
                                       lang=self.p.get('lang', 'de')))
        if self._diag():
            write_check_log(self.p['target_dir'], "purelapse_arp_check.log",
                            f"Purelapse {VERSION} - Formatprüfung der Sidecars ({label})",
                            issues, checked)
        if issues:
            self.log.emit(self._t(f"> ACHTUNG: {len(issues)} Formatabweichungen in den Profilen. "
                          f"{eng('label')} verwirft solche Profile stillschweigend."
                          + (" Details in purelapse_arp_check.log"
                             if self._diag() else
                             " Für die vollständige Liste den Diagnose-Modus einschalten."),
                f"> WARNING: {len(issues)} format deviations in the profiles. {eng('label')} silently discards such profiles." + (" Details in purelapse_arp_check.log" if self._diag() else " Switch on diagnostic mode for the full list.")))
            for line in issues[:3]:
                self.log.emit("    " + line)
        elif self._diag():
            self.log.emit(self._t(f"> Profilprüfung: {checked} Sidecars formal in Ordnung.",
                f"> Profile check: {checked} sidecars formally OK."))

    def _fortschritt(self, label, fertig, gesamt, start_zeit, zusatz=""):
        """Statuszeile und Fortschrittsbalken in einem Aufruf."""
        self.status.emit(fortschritt_text(label, fertig, gesamt, start_zeit,
                                          zusatz, lang=self.p.get('lang', 'de')))
        if gesamt:
            self.progress.emit(fertig, gesamt)

    def _l(self, label):
        """Name eines Arbeitsschritts fuers Protokoll. Intern bleibt er
        deutsch - daran erkennt die Ablaufanzeige die Phase (PHASEN)."""
        if self.p.get('lang') != 'en':
            return label
        for praefix, _k, _de, en in PHASEN:
            if str(label).startswith(praefix):
                return en + str(label)[len(praefix):]
        return label

    def _schritt_fertig(self, label, anzahl, start_zeit, einheit="Bilder"):
        """Meldet die tatsaechliche Dauer eines abgeschlossenen Schrittes."""
        dauer = max(0.0, time.time() - start_zeit)
        en = self.p.get('lang') == 'en'
        if en and einheit == "Bilder":
            einheit = "images"
        text = f"> {self._l(label)}: {anzahl} {einheit} in {dauer_text(dauer)}"
        if anzahl > 0 and dauer > 0:
            je = dauer / anzahl
            if en:
                text += (f" ({je:.2f} s per image)" if je >= 0.05
                         else f" ({anzahl / dauer:.0f} images per second)")
            else:
                text += (f" ({je:.2f} s je Bild)" if je >= 0.05
                         else f" ({anzahl / dauer:.0f} Bilder je Sekunde)")
        self.log.emit(text)

    def _count_rendered(self, out_dir, expected_stems):
        """Wie viele der erwarteten Zwischenbilder liegen schon im Ausgabeordner?"""
        tief = getattr(self, '_zw_render_tief', False)
        if expected_stems is None:
            return len({p for ext in zw_endungen(tief)
                        for p in glob.glob(os.path.join(out_dir, "*" + ext))})
        return sum(1 for st in expected_stems if zw_datei(out_dir, st, tief) is not None)

    def _platz_pruefen(self, todo, out_dir):
        """16-Bit-TIFFs sind gross: vor dem Entwickeln pruefen, ob sie Platz haben."""
        try:
            with rawpy.imread(todo[0]) as raw:
                breite, hoehe = raw.sizes.width, raw.sizes.height
        except Exception:
            breite, hoehe = 6000, 4000
        je_bild = breite * hoehe * 6 * 0.85          # 16 Bit x 3 Kanaele, leicht gepackt
        noetig = je_bild * len(todo) * 1.05
        try:
            frei = shutil.disk_usage(out_dir).free
        except OSError:
            return
        gb = lambda b: f"{b / 1024 ** 3:.0f} GB"
        self.log.emit(self._t(
            f"> 16-Bit-Zwischenbilder: etwa {gb(je_bild * len(todo))} für {len(todo)} Bilder, "
            f"frei {gb(frei)}.",
            f"> 16-bit intermediate images: about {gb(je_bild * len(todo))} for {len(todo)} "
            f"images, {gb(frei)} free."))
        if frei < noetig:
            raise RuntimeError(self._t(
                "Für die 16-Bit-Zwischenbilder reicht der Platz nicht: nötig etwa "
                f"{gb(noetig)}, frei {gb(frei)}.\n\nBitte Platz schaffen oder in den "
                "Einstellungen die 16-Bit-Zwischenbilder ausschalten.",
                "Not enough disk space for the 16-bit intermediate images: about "
                f"{gb(noetig)} needed, {gb(frei)} free.\n\nPlease free some space or switch "
                "off 16-bit intermediate images in the settings."))

    def _engine_warnungen_melden(self, logs, label):
        """
        Durchsucht die Ausgabe der Engine nach Hinweisen auf verworfene
        Profile und meldet sie ins Protokollfenster.

        Diese Zeilen sind der einzige Ort, an dem ART und RawTherapee
        sagen, dass sie ein Profil nicht laden konnten. Bisher gingen sie
        im Diagnose-Modus in eine Datei und sonst ins Leere.
        """
        # Nur echte Stoerungen. Das Wort "sidecar" allein taugt nicht als
        # Suchbegriff: die Engines schreiben bei JEDEM erfolgreich
        # geladenen Profil "Merging sidecar procparams." - damit schlug
        # die Warnung genau dann an, wenn alles in Ordnung war.
        schluessel = ("not found", "error", "warning", "cannot", "failed")
        treffer = []
        for lf in logs:
            if lf is None:
                continue
            try:
                lf.flush()
                lf.seek(0)
                text = lf.read().decode("utf-8", errors="ignore")
            except (OSError, ValueError):
                continue
            for zeile in text.splitlines():
                z = zeile.strip()
                if z and any(k in z.lower() for k in schluessel):
                    treffer.append(z)
        if not treffer:
            return
        # Gleiche Meldung nicht hundertmal wiederholen.
        gezaehlt = {}
        for z in treffer:
            gezaehlt[z] = gezaehlt.get(z, 0) + 1
        self.log.emit(self._t(f"> {eng('label')} meldet bei {label}:",
                f"> {eng('label')} reports for {self._l(label)}:"))
        for z, n in sorted(gezaehlt.items(), key=lambda t: -t[1])[:6]:
            self.log.emit(f"    {z}" + (f"   ({n}x)" if n > 1 else ""))
        # Je Bild schreibt die Engine bis zu zwei Zeilen (eine Warnung und,
        # mit -S, einen Fehler). Gezaehlt wird deshalb die groessere der
        # beiden Arten, nicht ihre Summe.
        gewarnt = sum(n for z, n in gezaehlt.items()
                      if "sidecar file requested but not found" in z.lower())
        verweigert = sum(n for z, n in gezaehlt.items()
                         if "no sidecar procparams" in z.lower())
        nicht_geladen = max(gewarnt, verweigert)
        if nicht_geladen:
            self.log.emit(
                self._t(f"> ACHTUNG: {nicht_geladen} Profil(e) konnte "
                f"{eng('label')} nicht laden. Diese Bilder wurden nicht "
                "entwickelt.",
                f"> WARNING: {eng('label')} could not load {nicht_geladen} profile(s). These images were not developed."))

    def _write_engine_log(self, cmds, procs, logs, label):
        """
        Haengt die Ausgaben aller Prozesse geordnet an purelapse_art.log.

        Jeder Prozess schreibt zunaechst in eine eigene temporaere Datei.
        Wuerden alle in dieselbe Datei schreiben, waere das Protokoll
        ineinander verschachtelt und nicht mehr lesbar.
        """
        # Mitgelesen wird immer (siehe _run_engine_cli), geschrieben nur
        # im Diagnose-Modus - im Normalbetrieb entstehen keine Dateien.
        if not self._diag() or not any(lf is not None for lf in logs):
            return
        pfad = pl_datei(self.p['target_dir'], "purelapse_art.log", anlegen=True)
        try:
            with open(pfad, "a", encoding="utf-8") as ziel:
                ziel.write(f"\n===== {label} - {time.strftime('%Y-%m-%d %H:%M:%S')}"
                           f" - {len(cmds)} Prozess(e) =====\n")
                for i, lf in enumerate(logs):
                    rc = procs[i].returncode if i < len(procs) else None
                    ziel.write(f"\n--- Prozess {i + 1}/{len(cmds)} "
                               f"(Rückgabewert {rc}) ---\n")
                    ziel.write(" ".join(cmds[i]) + "\n")
                    if lf is None:
                        continue
                    try:
                        lf.flush()
                        lf.seek(0)
                        ziel.write(lf.read().decode("utf-8", errors="ignore"))
                    except (OSError, ValueError):
                        pass
        except OSError:
            pass
        for lf in logs:
            try:
                if lf is not None:
                    lf.close()
            except OSError:
                pass

    def _run_engine_cli(self, cmds, art_env, out_dir, total_dev, label,
                        expected_stems=None, abschluss=True):
        """
        Startet einen oder mehrere ART-/RawTherapee-CLI-Prozesse und wartet
        mit Fortschrittsanzeige, bis alle fertig sind.
        NUR fuer die Engines vom Typ 'ini' (ART/RawTherapee).

        Der Fortschritt wird nicht aus der Ausgabe der Prozesse gelesen,
        sondern an den fertigen JPGs im Ausgabeordner gezaehlt. Das ist
        unabhaengig davon, wie viele Prozesse laufen.
        """
        logs, procs = [], []
        try:
            for cmd in cmds:
                # Immer mitlesen, nicht nur im Diagnose-Modus: ART und
                # RawTherapee melden ein nicht ladbares Profil nur hier,
                # und ohne diese Zeilen entwickeln sie stillschweigend mit
                # Standardwerten weiter.
                try:
                    lf = tempfile.TemporaryFile()
                except OSError:
                    lf = None
                logs.append(lf)
                procs.append(subprocess.Popen(
                    engine_befehl(cmd, art_env), env=art_env,
                    stdout=lf or subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if lf else subprocess.DEVNULL,
                    **OHNE_FENSTER))

            start_time = time.time()
            while any(pr.poll() is None for pr in procs):
                if self._abort:
                    # Samt allem, was die Engine gestartet hat: hinter
                    # "flatpak run" bzw. einer .cmd-Huelle rechnete sie
                    # sonst nach dem Abbruch weiter (prozesse_sanft_beenden)
                    prozesse_sanft_beenden(procs, warten=5.0)
                    raise RuntimeError(self._t("Vom Benutzer abgebrochen.",
                                               "Cancelled by user."))
                done = self._count_rendered(out_dir, expected_stems)
                self._dev_fortschritt(label, done, total_dev, start_time)
                time.sleep(1.0)
            fertig = self._count_rendered(out_dir, expected_stems)
            self.progress.emit(self._dev_vorher + fertig, self._dev_gesamt or total_dev)
            if abschluss:
                self._dev_fertig(label, fertig, start_time)
        finally:
            self._write_engine_log(cmds, procs, logs, label)

        self._engine_warnungen_melden(logs, label)
        fehler = [(i + 1, pr.returncode) for i, pr in enumerate(procs)
                  if pr.returncode not in (0, None)]
        if fehler:
            hinweis = (" - Details in purelapse_art.log" if self._diag()
                       else " - für Details den Diagnose-Modus einschalten")
            wo = ", ".join(f"Prozess {n}: {rc}" for n, rc in fehler)
            self.log.emit(self._t(f"> ACHTUNG: {eng('label')} endete mit Fehlercode "
                          f"({wo}){hinweis}",
                f"> WARNING: {eng('label')} ended with an error code ({wo}){hinweis}"))

    def _run_rapidraw_cli(self, files, out_dir, label, quality=100, tief=False):
        """Entwickelt mit "RapidRAW export" (ab RapidRAW 1.6), ohne dass
        sich RapidRAW oeffnet - siehe rr_export_lauf()."""
        if not files:
            return
        fehlend = [os.path.basename(f) for f in files
                   if not rr_sidecar_bereit(sidecar(f))[0]]
        if fehlend:
            namen = ", ".join(fehlend[:5]) + (" ..." if len(fehlend) > 5 else "")
            raise RuntimeError(self._t(
                f"{len(fehlend)} von {len(files)} Bildern haben keine "
                f"RapidRAW-Einstellungen (.rrdata): {namen}\n\n"
                "Bitte zuerst Pass 1 laufen lassen - er legt sie an.",
                f"{len(fehlend)} of {len(files)} images have no RapidRAW "
                f"settings (.rrdata): {namen}\n\n"
                "Please run pass 1 first - it creates them."))
        stems = [nur_name(f) for f in files]
        start_time = time.time()

        def beginn(art, cmds, gleichzeitig):
            # Bei einem Abbruch koennen so viele Bilder halb geschrieben
            # sein: RapidRAW exportiert mit bis zu acht Faeden.
            self._prozesse_zuletzt = 8 if art else gleichzeitig
            self.log.emit(self._t(
                f"\n> RAPIDRAW-EXPORT - {label}: {len(files)} Bilder",
                f"\n> RAPIDRAW EXPORT - {self._l(label)}: {len(files)} images"))
            if not art:
                self.log.emit(self._t(
                    "> Keine Verknüpfungen möglich (Laufwerk ohne Links?) - "
                    "RapidRAW entwickelt jedes Bild einzeln.",
                    "> No links possible (drive without links?) - RapidRAW "
                    "develops each image on its own."))
            self.log.emit(" ".join(cmds[0]) + "\n")

        bericht = {}
        try:
            rr_export_lauf(self.p['art_cli_path'], files, out_dir, tief, quality,
                           abbruch=lambda: self._abort,
                           takt=lambda anzahl: self._dev_fortschritt(label, anzahl, len(files),
                                                                     start_time),
                           beginn=beginn, bericht=bericht)
        except RrAbbruch:
            raise RuntimeError(self._t("Vom Benutzer abgebrochen.", "Cancelled by user."))
        except RrStillstand as stand:
            raise RuntimeError(self._stillstand_text(stand))
        finally:
            letzte_zeile = rr_letzte_zeile(bericht)
            self._write_engine_log(bericht.get('cmds', []), bericht.get('procs', []),
                                   bericht.get('logs', []), label)
        fertig = self._count_rendered(out_dir, stems)
        self.progress.emit(self._dev_vorher + fertig, self._dev_gesamt or len(files))
        self._dev_fertig(label, fertig, start_time)
        fehler = sum(1 for pr in bericht.get('procs', []) if pr.returncode not in (0, None))
        if fehler:
            self.log.emit(self._t(
                f"> ACHTUNG: RapidRAW meldete bei {fehler} Aufruf(en) einen Fehler"
                + (f": {letzte_zeile}" if letzte_zeile else "")
                + (" - Details in purelapse_art.log" if self._diag()
                   else " - für Details den Diagnose-Modus einschalten"),
                f"> WARNING: RapidRAW reported an error in {fehler} call(s)"
                + (f": {letzte_zeile}" if letzte_zeile else "")
                + (" - details in purelapse_art.log" if self._diag()
                   else " - switch on diagnostic mode for details")))

    def _run_darktable_cli(self, files, out_dir, label, quality=100, tief=False):
        """
        Rendert mit darktable-cli, das je Aufruf nur ein Bild entwickelt.

        Mehrere Prozesse laufen gleichzeitig, jeder mit eigenem
        Konfigurationsordner (siehe dt_konfig_slots). Jeder Prozess hat ein
        Zeitlimit, und ein Abbruch beendet die laufenden Prozesse sofort -
        bisher wartete Purelapse auf das gerade laufende Bild, und ein
        haengendes darktable-cli hielt den ganzen Lauf an.
        """
        dt_cli = self.p['art_cli_path']
        total = len(files)
        if not total:
            return
        start_time = time.time()
        kerne = max(1, int(self.p.get('cores', 1)))
        jobs = prozess_anzahl(total, kerne, self.p.get('procs', 0))
        frei = freier_speicher_gb()
        if frei:
            jobs = min(jobs, max(1, int(frei // DT_GB_PRO_PROZESS)))
        jobs = max(1, min(jobs, DT_MAX_PROZESSE))
        try:
            slots, quelle = dt_konfig_slots(jobs, os.path.join(cache_ordner(), "darktable"),
                                            programm=dt_cli)
        except OSError as e:
            raise RuntimeError(self._t(
                f"Arbeitsordner für darktable-cli nicht anlegbar: {e}",
                f"Could not create working folders for darktable-cli: {e}"))
        if quelle is None:
            self.log.emit(self._t(
                "> HINWEIS: darktable-Einstellungen nicht gefunden - darktable-cli "
                "arbeitet mit seinen Grundeinstellungen.",
                "> NOTE: darktable settings not found - darktable-cli uses its "
                "defaults."))
        if jobs > 1:
            self.log.emit(self._t(f"> darktable-cli: {jobs} Prozesse gleichzeitig.",
                                  f"> darktable-cli: {jobs} processes at once."))
        env = os.environ.copy()
        env["OMP_NUM_THREADS"] = str(max(1, kerne // jobs))
        log_path = pl_datei(self.p['target_dir'], "purelapse_art.log")
        dt_log = None
        if self._diag():
            try:
                dt_log = open(log_path, "a", encoding="utf-8")
                dt_log.write(f"\n===== {label} (darktable-cli, {jobs} Prozesse) - "
                             f"{time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
            except OSError:
                dt_log = None
        offen = list(files)
        laufend = []           # [proc, bild, ziel, start, slot, ausgabe-datei]
        frei_slots = list(slots)
        fertig = fehler = zeitueber = 0
        frueh = 0              # uebersprungene Bilder nach lauter Fehlstarts
        fehlerbilder = []

        def beenden(eintrag):
            proc, slot = eintrag[0], eintrag[4]
            prozess_beenden(proc)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            # Ein hart beendetes darktable-cli raeumt seine Sperren nicht weg.
            for sperre in ('data.db.lock', 'library.db.lock'):
                try:
                    os.remove(os.path.join(slot, sperre))
                except OSError:
                    pass

        def abschliessen(eintrag):
            proc, bild, ziel, _t0, slot, ausgabe = eintrag
            if ausgabe is not None:
                try:
                    ausgabe.seek(0)
                    text = ausgabe.read().decode("utf-8", errors="ignore")
                    ausgabe.close()
                    if dt_log and text.strip():
                        dt_log.write(text if text.endswith("\n") else text + "\n")
                except (OSError, ValueError):
                    pass
            frei_slots.append(slot)

        try:
            while offen or laufend:
                if self._abort:
                    for eintrag in laufend:
                        beenden(eintrag)
                        abschliessen(eintrag)
                    laufend = []
                    self._check_abort()
                while offen and frei_slots:
                    bild = offen.pop(0)
                    slot = frei_slots.pop(0)
                    ziel = os.path.join(out_dir, nur_name(bild)
                                        + (".tif" if tief else ".jpg"))
                    dt_sperren_loesen(slot)
                    cmd = dt_build_cli_cmd(dt_cli, bild, sidecar(bild), ziel,
                                           quality=quality, configdir=slot, tief=tief)
                    ausgabe = tempfile.TemporaryFile() if dt_log else None
                    if dt_log:
                        dt_log.write(" ".join(cmd) + "\n")
                    try:
                        proc = subprocess.Popen(
                            engine_befehl(cmd, env), env=env, stdin=subprocess.DEVNULL,
                            stdout=(ausgabe or subprocess.DEVNULL),
                            stderr=subprocess.STDOUT if ausgabe else subprocess.DEVNULL,
                            **OHNE_FENSTER)
                    except OSError as e:
                        frei_slots.append(slot)
                        raise RuntimeError(self._t(
                            f"darktable-cli ließ sich nicht starten: {e}",
                            f"darktable-cli could not be started: {e}"))
                    laufend.append([proc, bild, ziel, time.time(), slot, ausgabe])
                time.sleep(0.1)
                noch = []
                for eintrag in laufend:
                    proc, bild, ziel, t0 = eintrag[:4]
                    rc = proc.poll()
                    if rc is None:
                        if time.time() - t0 > DT_ZEITLIMIT_S:
                            beenden(eintrag)
                            zeitueber += 1
                            fehlerbilder.append(os.path.basename(bild))
                            try:
                                os.remove(ziel)
                            except OSError:
                                pass
                            abschliessen(eintrag)
                            fertig += 1
                        else:
                            noch.append(eintrag)
                        continue
                    if rc != 0 or not os.path.exists(ziel):
                        fehler += 1
                        fehlerbilder.append(os.path.basename(bild))
                    abschliessen(eintrag)
                    fertig += 1
                    self._dev_fortschritt(label, fertig, total, start_time,
                                      zusatz=os.path.basename(bild))
                    # Kein einziger Erfolg nach den ersten Versuchen: Das
                    # ist kein Problem einzelner Bilder. Weitermachen
                    # kostet nur Zeit und schreibt dieselbe Zeile tausendmal
                    # ins Protokoll.
                    if (fehler == fertig and fertig >= DT_FRUEH_ABBRUCH
                            and offen):
                        frueh = len(offen)
                        offen = []
                laufend = noch
        finally:
            for eintrag in laufend:
                beenden(eintrag)
                abschliessen(eintrag)
            if dt_log:
                try:
                    dt_log.close()
                except OSError:
                    pass
        if frueh:
            raise RuntimeError(self._kein_bild_grund(self._t(
                f"Die Entwicklung mit {eng('label')} ist fehlgeschlagen.",
                f"Developing with {eng('label')} failed.")) + "\n\n" + self._t(
                f"Abgebrochen nach {fertig} Fehlversuchen; {frueh} Bilder "
                "wurden gar nicht erst angefasst.",
                f"Stopped after {fertig} failed attempts; {frueh} images "
                "were not even tried."))
        self._dev_fertig(label, fertig - fehler - zeitueber, start_time)
        hinweis = self._t(" - Details in purelapse_art.log" if self._diag()
                          else " - für Details den Diagnose-Modus einschalten",
                          " - details in purelapse_art.log" if self._diag()
                          else " - switch on diagnostic mode for details")
        if zeitueber:
            self.log.emit(self._t(
                f"> ACHTUNG: darktable-cli brauchte bei {zeitueber} Bildern länger "
                f"als {DT_ZEITLIMIT_S // 60} Minuten und wurde beendet: "
                f"{', '.join(fehlerbilder[:5])}{hinweis}",
                f"> WARNING: darktable-cli took longer than {DT_ZEITLIMIT_S // 60} "
                f"minutes for {zeitueber} images and was stopped: "
                f"{', '.join(fehlerbilder[:5])}{hinweis}"))
        if fehler:
            self.log.emit(self._t(
                f"> ACHTUNG: darktable-cli meldete bei {fehler} von {total} "
                f"Bildern einen Fehler{hinweis}",
                f"> WARNING: darktable-cli reported an error for {fehler} of "
                f"{total} images{hinweis}"))

    def _sichere_teilstand(self, todo, out_dir):
        """
        Haelt nach einem Abbruch fest, was schon fertig entwickelt ist.

        Ohne das ginge beim Abbruch die ganze bisherige Arbeit verloren:
        der Merker wurde bisher erst nach dem regulaeren Ende der Engine
        geschrieben, also genau dann nicht, wenn man ihn braucht.

        Die juengsten Dateien werden dabei verworfen - je laufendem
        Prozess eine. Die Engine wurde mitten im Schreiben beendet, und
        ein halb geschriebenes JPG laesst sich oft trotzdem oeffnen; im
        Film waere es ein Bild mit grauem Balken.
        """
        vorhanden = []
        for f in todo:
            stamm = datei_stamm(f)
            pfad = zw_datei(out_dir, stamm, getattr(self, '_zw_tief', False))
            if pfad is not None:
                try:
                    vorhanden.append((os.path.getmtime(pfad), pfad, f))
                except OSError:
                    pass
        vorhanden.sort()
        unsicher = max(1, int(getattr(self, '_prozesse_zuletzt', 1)))
        for _zeit, pfad, _f in vorhanden[-unsicher:]:
            try:
                os.remove(pfad)
            except OSError:
                pass
        sicher = [f for _zeit, _pfad, f in vorhanden[:-unsicher]]
        if sicher:
            mark_developed(sicher, out_dir, getattr(self, '_zw_tief', False))
            self.log.emit(self._t(f"> Abbruch: {len(sicher)} fertig entwickelte Bilder "
                          "bleiben erhalten, der nächste Lauf setzt dort auf.",
                f"> Cancelled: {len(sicher)} fully developed images are kept, the next run continues from there."))

    def _entwickelte(self, files, out_dir):
        """
        Das entwickelte JPG zu jedem Bild, in Bildreihenfolge.

        Bewusst NICHT einfach alle JPGs des Ausgabeordners: dort koennen
        Reste eines frueheren Laufs liegen, und die gehoeren nicht in den
        Film. Umgekehrt faellt so auf, wenn ein erwartetes Bild fehlt.

        Rueckgabe: (Liste der JPG-Pfade, Namen der fehlenden Bilder)
        """
        gefunden, fehlend = [], []
        tief = getattr(self, '_zw_tief', False)
        for f in files:
            stamm = datei_stamm(f)
            pfad = zw_datei(out_dir, stamm, tief)
            if pfad is not None:
                gefunden.append(pfad)
            else:
                fehlend.append(os.path.basename(f))
        return gefunden, fehlend

    def _kein_bild_grund(self, kopf=None):
        """
        Warum kein einziges Bild herauskam - mit dem, was die Engine sagte.

        Kein einziges Bild heisst fast immer: Es lag nicht an den Bildern,
        sondern die Engine ist schon beim Start ausgestiegen. Der Grund
        steht dann im Engine-Protokoll, oft gleich in der ersten Zeile.
        Genau das blieb bisher ungelesen - zu sehen bekam der Benutzer nur
        "Keine entwickelten JPGs gefunden", waehrend 1440-mal dieselbe
        Erklaerung ins Protokoll geschrieben wurde.
        """
        lang = 'en' if self.p.get('lang') == 'en' else 'de'
        if kopf is None:
            kopf = self._t("Keine entwickelten JPGs gefunden.",
                           "No developed JPGs found.")
        try:
            pfad = pl_datei(self.p['target_dir'], "purelapse_art.log")
        except (KeyError, TypeError, OSError):
            return kopf
        zeilen = engine_erste_fehler(pfad)
        if not zeilen:
            return kopf
        teile = [kopf, "",
                 self._t(f"{eng('label')} meldet:", f"{eng('label')} reports:"),
                 zeilen]
        deutung = engine_fehler_deuten(zeilen, lang)
        if deutung:
            teile += ["", deutung]
        return "\n".join(teile)

    def _alle_entwickelt(self, files, out_dir):
        """Wie _entwickelte, bricht aber ab, wenn etwas fehlt."""
        gefunden, fehlend = self._entwickelte(files, out_dir)
        if not gefunden:
            raise RuntimeError(self._kein_bild_grund())
        if fehlend:
            namen = ", ".join(fehlend[:6]) + (" ..." if len(fehlend) > 6 else "")
            if self.p.get('lang') == 'en':
                raise RuntimeError(
                    f"{len(fehlend)} of {len(files)} images were not "
                    f"developed: {namen}\n\n"
                    f"{eng('label')} did not load the profile of these images "
                    "or could not read the file - the reason is in the log "
                    "above.\n\n"
                    "A video with missing frames would jump at these points, "
                    "so it stops here. The frames already developed are kept; "
                    "after the fix, pass 2 resumes from there.")
            raise RuntimeError(
                f"{len(fehlend)} von {len(files)} Bildern wurden nicht "
                f"entwickelt: {namen}\n\n"
                f"{eng('label')} hat das Profil dieser Bilder nicht geladen "
                "oder die Datei nicht lesen können - der Grund steht im "
                "Protokoll darüber.\n\n"
                "Ein Video mit fehlenden Bildern würde an diesen Stellen "
                "springen, deshalb wird hier angehalten. Die bereits "
                "entwickelten Bilder bleiben erhalten; nach der Korrektur "
                "setzt Pass 2 dort wieder auf.")
        return gefunden

    def _pruefe_sidecars(self, files):
        """
        Stellt vor dem Entwickeln sicher, dass die Profile da sind und
        etwas enthalten.

        Der haeufigste Fall, in dem ein Zeitraffer unentflackert aus dem
        Rechner kommt: Pass 1 lief mit einer anderen Engine. Die Profile
        liegen dann als .arp oder .xmp im Ordner, die eingestellte Engine
        sucht aber ihre eigene Endung, findet nichts - und entwickelt
        ohne jede Korrektur.
        """
        if eng('kind') != 'ini':
            return
        vorhanden, fehlend = [], []
        for f in files:
            (vorhanden if os.path.exists(sidecar(f)) else fehlend).append(f)

        if not vorhanden:
            fremd = []
            # Nicht ueber die globale ENGINE vergleichen: die steht in
            # diesem Modul als Kopie vom Importzeitpunkt und wechselt bei
            # set_engine() nicht mit. Die Endung ist eindeutig.
            for _key, cfg in ENGINES.items():
                if cfg['ext'] == eng('ext'):
                    continue
                treffer = [f for f in files[:50]
                           if os.path.exists(f + cfg['ext'])]
                if treffer:
                    fremd.append(cfg['label'])
            hinweis = ""
            if fremd:
                hinweis = ("\n\nIm Ordner liegen aber Profile von "
                           f"{' und '.join(fremd)}. Dieser Ordner wurde "
                           "offenbar damit vorbereitet, eingestellt ist "
                           f"aber {eng('label')}.\n"
                           "Entweder die Engine zurückstellen oder Pass 1 "
                           f"mit {eng('label')} erneut laufen lassen.")
            if not hinweis:
                hinweis = ("\n\nBitte zuerst Pass 1 laufen lassen - der "
                           "misst die Bilder und legt die Profile an.")
            if self.p.get('lang') == 'en':
                hinweis_en = (
                    "\n\nThe folder does contain profiles from "
                    f"{' and '.join(fremd)}. It was evidently prepared with "
                    f"that, but {eng('label')} is selected.\n"
                    "Either switch the engine back or run pass 1 again "
                    f"with {eng('label')}." if fremd else
                    "\n\nPlease run pass 1 first - it measures the images "
                    "and creates the profiles.")
                raise RuntimeError(
                    f"No {eng('ext')} profiles found in the folder.\n\n"
                    f"{eng('label')} would develop every image with its "
                    "default values - the result would be a timelapse "
                    "without any deflicker." + hinweis_en)
            raise RuntimeError(
                f"Keine {eng('ext')}-Profile im Ordner gefunden.\n\n"
                f"{eng('label')} würde jedes Bild mit seinen "
                "Standardwerten entwickeln - das Ergebnis wäre ein "
                "Zeitraffer ganz ohne Entflackerung." + hinweis)

        if fehlend:
            namen = ", ".join(os.path.basename(f) for f in fehlend[:5])
            if self.p.get('lang') == 'en':
                raise RuntimeError(
                    f"{len(fehlend)} of {len(files)} images have no "
                    f"{eng('ext')} profile, for example {namen}.\n\n"
                    "These images would be developed without correction and "
                    "stand out as a jump in the video.\n"
                    "Please run pass 1 again.")
            raise RuntimeError(
                f"{len(fehlend)} von {len(files)} Bildern haben kein "
                f"{eng('ext')}-Profil, zum Beispiel {namen}.\n\n"
                "Diese Bilder würden ohne Korrektur entwickelt und im "
                "Video als Sprung auffallen.\n"
                "Bitte Pass 1 erneut laufen lassen.")

        # Steht ueberhaupt eine Entflackerung drin?
        werte = []
        for f in vorhanden:
            try:
                v = read_arp_dict(sidecar(f)).get('Exposure', {}).get('Compensation')
                werte.append(float(v))
            except (TypeError, ValueError):
                pass
        if len(werte) >= 3:
            spanne = max(werte) - min(werte)
            if spanne < 0.002:
                self.log.emit(
                    self._t("> WARNUNG: Die Belichtungskorrektur ist in allen "
                    f"{len(werte)} Profilen gleich ({werte[0]:+.3f} EV). "
                    "Das Video wird genauso flackern wie das Rohmaterial.",
                f"> WARNING: The exposure correction is the same in all {len(werte)} profiles ({werte[0]:+.3f} EV). The video will flicker just like the raw material."))
                self.log.emit(
                    self._t("> Ursache ist fast immer: Pass 1 lief nicht, lief mit "
                    "einer anderen Engine, oder die Profile wurden "
                    "zwischendurch zurückgesetzt.",
                "> The cause is almost always: pass 1 did not run, ran with a different engine, or the profiles were reset in between."))
            elif not getattr(self, '_profile_berichtet', False):
                self.log.emit(self._t(f"> Profile geprüft: {len(werte)} Bilder, "
                              f"Korrektur spannt {spanne:.2f} EV.",
                f"> Profiles checked: {len(werte)} images, correction spans {spanne:.2f} EV."))
            self._profile_berichtet = True

    def _nach_unterordner(self, files):
        """
        [(Unterordner ab der Wurzel, Dateien)] - ohne Unterordner eine
        einzige Gruppe mit leerem Namen.

        Die Engines benennen ihr Ergebnis nach dem Dateinamen der Vorlage.
        Liegen die Bilder in Unterordnern, bekommt jeder Unterordner
        deshalb seinen eigenen Ordner fuer die Zwischenbilder - innerhalb
        eines Ordners ist jeder Name eindeutig.
        """
        gruppen = {}
        for f in files:
            gruppen.setdefault(os.path.dirname(datei_stamm(f)), []).append(f)
        return sorted(gruppen.items())

    def _dev_fortschritt(self, label, fertig, gesamt, start_time, **mehr):
        """Fortschritt ueber alle Unterordner hinweg, nicht nur ueber den
        gerade entwickelten."""
        self._fortschritt(label, self._dev_vorher + fertig,
                          self._dev_gesamt or gesamt, start_time, **mehr)

    def _dev_fertig(self, label, fertig, start_time):
        """Die Abschlusszeile erst nach dem letzten Unterordner."""
        if self._dev_letzte:
            self._schritt_fertig(label, self._dev_vorher + fertig, start_time)

    def _render_with_engine(self, files, out_dir, label, quality=100, tief=False):
        """
        Gemeinsamer Verteiler fuer Pass 2 und Vorschau. Liegen die Bilder in
        Unterordnern, entwickelt Purelapse einen Unterordner nach dem
        anderen - jeden in seinen eigenen Ordner (_nach_unterordner).
        """
        gruppen = self._nach_unterordner(files)
        if len(gruppen) > 1:
            self.log.emit(self._t(
                f"> {len(gruppen)} Unterordner - jeder wird in einen eigenen "
                "Ordner entwickelt.",
                f"> {len(gruppen)} subfolders - each is developed into a folder "
                "of its own."))
        fertig = 0
        for nr, (rel, teil) in enumerate(gruppen):
            ziel = os.path.join(out_dir, *rel.split("/")) if rel else out_dir
            os.makedirs(ziel, exist_ok=True)
            self._dev_vorher = fertig
            self._dev_gesamt = len(files)
            self._dev_letzte = (nr == len(gruppen) - 1)
            self._render_gruppe(teil, ziel, label + (f" · {rel}" if rel else ""),
                                quality=quality, tief=tief)
            fertig += len(teil)
        self._dev_vorher, self._dev_gesamt, self._dev_letzte = 0, None, True

    def _render_gruppe(self, files, out_dir, label, quality=100, tief=False):
        """Ein Schwung Bilder aus EINEM Ordner in EINEN Ausgabeordner."""
        self._zw_render_tief = tief
        if eng('kind') == 'darktable':
            self._run_darktable_cli(files, out_dir, label, quality=quality, tief=tief)
            return
        if eng('kind') == 'rapidraw':
            self._run_rapidraw_cli(files, out_dir, label, quality=quality, tief=tief)
            return
        self._pruefe_sidecars(files)
        kerne = max(1, int(self.p.get('cores', 1)))
        jobs = prozess_anzahl(len(files), kerne, self.p.get('procs', 0))
        teile = bilder_aufteilen(files, jobs)
        self._prozesse_zuletzt = len(teile)
        threads = max(1, kerne // len(teile))
        art_env = os.environ.copy()
        art_env["OMP_NUM_THREADS"] = str(threads)
        # "-S" statt "-s": ohne Sidecar bricht die Engine ab. Mit "-s"
        # wuerde sie mit ihrem Standardprofil weiterentwickeln, und das
        # Ergebnis waere ein unentflackertes Video ohne jede Fehlermeldung.
        grund = [self.p['art_cli_path'], "-S", "-Y", "-o", out_dir]
        # 16 Bit: gepacktes TIFF; sonst JPG in der gewuenschten Qualitaet
        grund += ["-tz", "-b16"] if tief else [f"-j{quality}"]
        wellen = befehls_wellen(grund + eng('extra') + ["-c"], teile, KOMMANDO_MAX)
        cmds = wellen[0]
        stems = [nur_name(f) for f in files]
        self.log.emit(self._t(f"\n> {eng('label').upper()}-CLI ENGINE - {label}: {len(files)} Bilder",
                f"\n> {eng('label').upper()}-CLI ENGINE - {self._l(label)}: {len(files)} images"))
        if len(cmds) > 1:
            self.log.emit(self._t(f"> {len(cmds)} Prozesse parallel, je {threads} Threads "
                          f"({', '.join(str(len(t)) + ' Bilder' for t in teile)})",
                f"> {len(cmds)} processes in parallel, {threads} threads each ({', '.join(str(len(t)) + ' images' for t in teile)})"))
            self.log.emit(" ".join(grund + eng('extra') + ["-c"]) + " <Bilderliste>\n")
        else:
            self.log.emit(" ".join(cmds[0]) + "\n")
        if len(wellen) > 1:
            self.log.emit(self._t(
                f"> Befehlszeile zu lang für Windows: {len(wellen)} Durchgänge nacheinander.",
                f"> Command line too long for Windows: {len(wellen)} passes one after another."))
        for nr, welle in enumerate(wellen):
            self._run_engine_cli(welle, art_env, out_dir, len(files), label,
                                 expected_stems=stems,
                                 abschluss=(nr == len(wellen) - 1))

    def _measure_and_correct(self, jpgs, files, apply_correction=True):
        """Misst das Rendering-Ergebnis und schreibt die Restabweichung in die Sidecars."""
        p = self.p
        arp_by_stem = {datei_stamm(f): f for f in files}
        zw_wurzel = zwischen_ordner(p['target_dir'])
        calib_map = load_calib(p['target_dir'])
        lin, valid = [], []
        roi = p.get('roi_rel')
        # Messwerte merken: in den Runden der Nachkalibrierung werden nur
        # die geaenderten Bilder neu entwickelt. Alle anderen JPGs sind
        # dieselben Dateien wie zuvor (gleiche Aenderungszeit und Groesse),
        # ihre Messung kaeme auf dieselbe Zahl.
        merker = self.__dict__.setdefault('_mess_merker', {})

        def _schluessel(pfad):
            try:
                st = os.stat(pfad)
                return (pfad, st.st_mtime_ns, st.st_size,
                        tuple(roi) if roi else None)
            except OSError:
                return None

        schluessel = [_schluessel(jf) for jf in jpgs]
        offen = [jf for jf, k in zip(jpgs, schluessel)
                 if k is None or k not in merker]
        start_mess = time.time()
        threads = mess_threads(p.get('cores', 1))
        neu = parallel_messen(
            jpg_bloecke, [(jf, roi) for jf in offen], threads,
            self._check_abort,
            lambda fertig, gesamt: self._fortschritt(
                "Messe Ergebnis", fertig, gesamt, start_mess))
        frisch = dict(zip(offen, neu))
        bloecke = []
        for jf, k in zip(jpgs, schluessel):
            if jf in frisch:
                b = frisch[jf]
                if k is not None:
                    merker[k] = b
            else:
                b = merker[k]
            bloecke.append(b)
        for jf, v in zip(jpgs, sequenz_helligkeit(bloecke)):
            if v is not None and v > 0:
                lin.append(v)
                valid.append(jf)
        uebernommen = len(jpgs) - len(offen)
        if offen:
            dauer = max(0.0, time.time() - start_mess)
            self.log.emit(
                self._t(f"> Messung: {len(offen)} Bilder in {dauer_text(dauer)}"
                + (f", {threads} gleichzeitig" if threads > 1 else "")
                + (f"; {uebernommen} unveränderte übernommen"
                   if uebernommen else ""),
                f"> Measurement: {len(offen)} images in {dauer_text(dauer)}" + (f", {threads} at once" if threads > 1 else "") + (f"; {uebernommen} unchanged reused" if uebernommen else "")))
        if len(lin) < 3:
            return None, [], []
        a = np.asarray(lin, dtype=np.float64)
        calib_smooth = min(int(p['smooth_val']), 15)
        target = two_pass_smooth(a, 0, calib_smooth)
        resid = np.log2(np.maximum(target, 1e-9) / np.maximum(a, 1e-9))
        resid = resid - float(np.median(resid))
        sigma = float(np.std(resid))
        if sigma < RESTFLACKERN_ZIEL:
            # Ziel erreicht: der Lauf endet hier. Eine jetzt noch
            # geschriebene Korrektur wuerde nicht mehr entwickelt - die
            # Profile waeren den Bildern voraus, und der naechste Lauf
            # entwickelte grundlos einen Teil der Bilder neu.
            apply_correction = False
        CALIB_LIMIT = 0.5
        rows = []
        clipped = 0
        changed = []
        STEP_MIN = 0.005
        for i, jf in enumerate(valid):
            stem = datei_stamm(jf, wurzel=zw_wurzel)
            nef = arp_by_stem.get(stem)
            arp_path = sidecar(nef) if nef else None
            comp = float('nan')
            secs = 0
            if arp_path and os.path.exists(arp_path):
                d = read_arp_dict(arp_path)
                secs = len(d)
                try:
                    comp = float(d.get('Exposure', {}).get('Compensation', 'nan'))
                except ValueError:
                    comp = float('nan')
                if apply_correction and not math.isnan(comp):
                    key = bild_name(nef)
                    total = float(calib_map.get(key, 0.0)) + float(resid[i])
                    if abs(total) > CALIB_LIMIT:
                        total = math.copysign(CALIB_LIMIT, total)
                        clipped += 1
                    step = total - float(calib_map.get(key, 0.0))
                    if abs(step) >= STEP_MIN:
                        set_exposure(d, comp + step)
                        write_arp_dict(arp_path, d)
                        calib_map[key] = round(total, 4)
                        changed.append(nef)
            rows.append({
                'idx': i, 'file': bild_name(jf, wurzel=zw_wurzel),
                'jpg_luma_linear': round(lin[i], 6),
                'target_linear': round(float(target[i]), 6),
                'residual_ev': round(float(resid[i]), 4),
                'arp_comp': comp, 'arp_sections': secs,
            })
        save_residuals(p['target_dir'],
                       {r['file']: r['residual_ev'] for r in rows})
        if apply_correction:
            save_calib(p['target_dir'], calib_map)
            self.log.emit(self._t("> Nachkalibrierung geschrieben, größte Anpassung "
                          f"{np.abs(resid).max():.3f} EV",
                f"> Recalibration written, largest adjustment {np.abs(resid).max():.3f} EV"))
            if clipped:
                self.log.emit(self._t(f"> WARNUNG: Bei {clipped} Bildern wurde die Kalibrierung "
                              f"auf {CALIB_LIMIT} EV begrenzt. Die Zielkurve aus Pass 1 "
                              "ist so nicht erreichbar - bitte Szenario und "
                              "Deflicker-Stärke prüfen.",
                f"> WARNING: For {clipped} images the calibration was limited to {CALIB_LIMIT} EV. The target curve from pass 1 cannot be reached this way - please check the scenario and the deflicker strength."))
        return sigma, rows, changed

    def _run_raw_pass2(self):
        p = self.p
        abs_target_dir = p['target_dir']
        files = self._fuer_messung(p['files'])
        max_blur, min_blur = p['max_blur'], p['min_blur']
        entflackern = bool(p.get('entflackern', True))
        self.log.emit(self._t("> Starte RAW Pass 2 (Rendern)...",
                "> Starting RAW pass 2 (rendering)..."))
        if entflackern and not modus_lesen(abs_target_dir):
            raise RuntimeError(self._t(
                "Pass 1 lief ohne Entflackern - die Profile enthalten keinen "
                "Helligkeitsausgleich.\n\nBitte Pass 1 mit eingeschaltetem "
                "\u201eEntflackern\u201c erneut laufen lassen, oder Pass 2 "
                "ohne Entflackern starten.",
                "Pass 1 ran without deflickering - the profiles contain no "
                "brightness correction.\n\nPlease run pass 1 again with "
                "\u201cDeflicker\u201d switched on, or start pass 2 without "
                "deflickering."))
        if eng('kind') == 'lightroom':
            self._run_lightroom_pass2(entflackern)
            return
        if not entflackern:
            self.log.emit(self._t(
                "> OHNE Entflackern: Belichtung bleibt, wie aufgenommen; keine "
                "Nachkalibrierung. Keyframes werden überblendet.",
                "> WITHOUT deflickering: exposure stays as recorded; no "
                "recalibration. Keyframes are blended."))
            # Ohne Messung braucht es die Nacht auch nicht zu entwickeln.
            files = self._ohne_nacht(files)
            self._profile_ohne_entflackern(files)
        # Zuerst: sind die Profile ueberhaupt da, und gehoeren sie zur
        # eingestellten Engine? Die Pruefung auf Vollstaendigkeit darunter
        # hielt fehlende Profile bisher fuer "unvollstaendig" und riet zu
        # einem Basisprofil - das fuehrt in die falsche Richtung, wenn in
        # Wahrheit Pass 1 fehlt oder mit einer anderen Engine lief.
        self._pruefe_sidecars(files)
        thin = sum(1 for f in files if not profile_is_complete(read_arp_dict(sidecar(f))))
        if thin and eng('kind') == 'rapidraw':
            raise RuntimeError(self._t(
                f"{thin} von {len(files)} Bildern haben noch keine "
                "RapidRAW-Einstellungen (.rrdata).\n\n"
                "Bitte zuerst Pass 1 laufen lassen - er überträgt den Look der "
                "in RapidRAW bearbeiteten Bilder auf alle anderen.",
                f"{thin} of {len(files)} images have no RapidRAW settings "
                "(.rrdata) yet.\n\nPlease run pass 1 first - it carries the "
                "look of the images edited in RapidRAW over to all others."))
        if thin:
            self.log.emit(self._t(f"> ACHTUNG: {thin} von {len(files)} Sidecar-Dateien enthalten kein "
                          f"vollständiges {eng('label')}-Profil. {eng('label')} verwirft solche "
                          "Sidecars, die Deflicker-Korrektur bliebe wirkungslos.",
                f"> WARNING: {thin} of {len(files)} sidecar files contain no complete {eng('label')} profile. {eng('label')} discards such sidecars, the deflicker correction would have no effect."))
            if thin == len(files) and eng('kind') != 'darktable':
                if p.get('lang') == 'en':
                    raise RuntimeError(
                        f"All {len(files)} sidecar files are incomplete (only "
                        "[Exposure], no [Version] block).\n\n"
                        f"{eng('label')} would ignore them and develop the RAWs "
                        "with the default profile - the video would keep "
                        "flickering.\n\n"
                        f"Please set a {eng('label')} base profile in the "
                        "settings and run pass 1 again.")
                raise RuntimeError(
                    f"Alle {len(files)} Sidecar-Dateien sind unvollständig (nur [Exposure], "
                    "kein [Version]-Block).\n\n"
                    f"{eng('label')} würde sie ignorieren und die RAWs mit dem "
                    "Standardprofil entwickeln - das Video flackert dann unverändert weiter.\n\n"
                    f"Bitte ein {eng('label')}-Basisprofil unter Punkt 4 hinterlegen und "
                    "Pass 1 erneut laufen lassen."
                )
        self._automatik_einfrieren(files)
        self._prepare_keyframe_profiles(files)
        out_dir = zwischen_ordner(abs_target_dir)
        os.makedirs(out_dir, exist_ok=True)
        tief = bool(p.get('tiff16'))
        self._zw_tief = tief
        max_rounds = 1 + max(0, int(p.get('calib_rounds', 2)))
        if not entflackern:
            max_rounds = 1
        processed_jpgs = []
        report_rows = []
        todo = pending_development(files, out_dir, tief)
        if tief and todo:
            self._platz_pruefen(todo, out_dir)
        uebersprungen = len(files) - len(todo)
        if uebersprungen:
            self.log.emit(self._t(f"> Fortsetzung: {uebersprungen} von {len(files)} Bildern "
                          "liegen bereits passend entwickelt vor.",
                f"> Resuming: {uebersprungen} of {len(files)} images are already developed and up to date."))
        if not todo:
            self.log.emit(self._t(f"> Alle Bilder sind aktuell, {eng('label')} wird übersprungen.",
                f"> All images are up to date, {eng('label')} is skipped."))
        for rnd in range(max_rounds):
            self._check_abort()
            stems = [datei_stamm(f) for f in todo]
            for s in stems:
                for ext in ZW_JPG + ZW_TIF:
                    try:
                        os.remove(os.path.join(out_dir, s + ext))
                    except OSError:
                        pass
            if not todo:
                processed_jpgs = self._alle_entwickelt(files, out_dir)
                if entflackern:
                    residual, report_rows, _ = self._measure_and_correct(
                        processed_jpgs, files, apply_correction=False)
                break
            label = "Entwicklung" if rnd == 0 else f"Nachkalibrierung {rnd}"
            try:
                self._render_with_engine(todo, out_dir, label, quality=100, tief=tief)
            except BaseException:
                self._sichere_teilstand(todo, out_dir)
                raise
            mark_developed(todo, out_dir, tief)
            processed_jpgs = self._alle_entwickelt(files, out_dir)
            if not entflackern:
                break
            residual, rows, changed = self._measure_and_correct(
                processed_jpgs, files, apply_correction=(rnd < max_rounds - 1))
            report_rows = rows
            if residual is None:
                break
            self.log.emit(self._t(f"> Restflackern nach {label}: {residual:.4f} EV (Sigma)",
                f"> Residual flicker after {self._l(label)}: {residual:.4f} EV (sigma)"))
            if residual < RESTFLACKERN_ZIEL:
                self.log.emit(self._t("> Ziel erreicht, keine weitere Nachkalibrierung nötig.",
                "> Target reached, no further recalibration needed."))
                break
            if rnd < max_rounds - 1:
                if not changed:
                    self.log.emit(self._t("> Keine nennenswerte Anpassung mehr nötig.",
                "> No significant adjustment needed any more."))
                    break
                todo = changed
        if report_rows:
            self._save_report("purelapse_pass2.csv", report_rows)
        if not entflackern:
            # Kein Restflackern zu zeigen - die Werte eines frueheren Laufs
            # mit Entflackern gelten fuer diese Bilder nicht mehr.
            save_residuals(abs_target_dir, {})
        # Entwickelt und vermessen ist alles bis auf den Kern der Nacht
        # (_fuer_messung); ins Video kommt auch ihr Saum nicht.
        file_list_for_video = (self._ohne_nacht(processed_jpgs) if entflackern
                               else processed_jpgs)
        self._pass2_video(file_list_for_video, tief, out_dir)

    def _run_lightroom_pass2(self, entflackern):
        """
        Pass 2 mit Lightroom - in zwei Schritten, weil Lightroom selbst
        entwickelt:

        1. Fehlt der Export oder ist er aelter als die XMP-Dateien:
           Keyframes in die Bilder dazwischen ueberblenden, XMP schreiben
           und sagen, was in Lightroom zu tun ist.
        2. Liegt der Export vollstaendig und aktuell vor: Feinabgleich der
           exportierten Bilder (Restflackern messen, als Helligkeitsfaktor
           ausgleichen) und das Video bauen.
        """
        p = self.p
        d = p['target_dir']
        files = p['files']
        noetig = self._fuer_messung(files) if entflackern else self._ohne_nacht(files)
        self._pruefe_lightroom_xmp(noetig)
        exp_dir = lr_export_ordner(d)
        os.makedirs(exp_dir, exist_ok=True)
        export, fehlend, veraltet = [], [], []
        for f in noetig:
            q = lr_export_datei(exp_dir, nur_name(f))
            if q is None:
                fehlend.append(f)
                continue
            try:
                alt = os.path.getmtime(q) < os.path.getmtime(sidecar(f))
            except OSError:
                alt = True
            (veraltet if alt else export).append(q)
        if veraltet or not export:
            self._lightroom_vorbereiten(files, noetig, entflackern, exp_dir,
                                        len(veraltet), len(export))
            return
        if fehlend:
            namen = ", ".join(os.path.basename(f) for f in fehlend[:6]) + (
                " ..." if len(fehlend) > 6 else "")
            raise RuntimeError(self._t(
                f"Im Lightroom-Export fehlen {len(fehlend)} von {len(noetig)} "
                f"Bildern: {namen}\n\nOrdner: {exp_dir}\n\n"
                "Bitte diese Bilder in Lightroom nachexportieren (Dateiname wie "
                "das Original) und Pass 2 erneut starten.",
                f"The Lightroom export is missing {len(fehlend)} of {len(noetig)} "
                f"images: {namen}\n\nFolder: {exp_dir}\n\n"
                "Please export these images from Lightroom (file name as the "
                "original) and start pass 2 again."))
        self.log.emit(self._t(
            f"> Lightroom-Export vollständig: {len(export)} Bilder in {exp_dir}",
            f"> Lightroom export complete: {len(export)} images in {exp_dir}"))
        tief = any(q.lower().endswith(('.tif', '.tiff')) for q in export)
        faktoren = {}
        if entflackern:
            sigma, rows, _ = self._measure_and_correct(export, noetig,
                                                       apply_correction=False)
            if sigma is not None:
                rest = {r['file']: float(r['residual_ev']) for r in rows}
                begrenzt = 0
                for q in export:
                    r = rest.get(os.path.basename(q), 0.0)
                    if abs(r) > LR_FEIN_MAX:
                        r = math.copysign(LR_FEIN_MAX, r)
                        begrenzt += 1
                    # Messung linear, Bild in Gamma: 2^(r/2.2) entspricht
                    # r Blenden im linearen Licht
                    faktoren[q] = 2.0 ** (r / 2.2)
                self._save_report("purelapse_pass2.csv", rows)
                self.log.emit(self._t(
                    f"> Feinabgleich: Restflackern im Export {sigma:.4f} EV (Sigma), "
                    f"größter Ausgleich {max(abs(r['residual_ev']) for r in rows):.3f} EV.",
                    f"> Fine adjustment: residual flicker in the export {sigma:.4f} EV "
                    f"(sigma), largest correction {max(abs(r['residual_ev']) for r in rows):.3f} EV."))
                if begrenzt:
                    self.log.emit(self._t(
                        f"> HINWEIS: Bei {begrenzt} Bildern war die Abweichung größer als "
                        f"{LR_FEIN_MAX} EV und wurde begrenzt. Wurde nach Pass 2 in "
                        "Lightroom noch einzeln nachbearbeitet?",
                        f"> NOTE: For {begrenzt} images the deviation exceeded "
                        f"{LR_FEIN_MAX} EV and was limited. Were frames edited "
                        "individually in Lightroom after pass 2?"))
        else:
            save_residuals(d, {})
        video = self._ohne_nacht(export) if entflackern else export
        speichern = None
        out_dir = exp_dir
        if faktoren and not p['make_video']:
            # Ohne Video sind die abgeglichenen Bilder das Ergebnis
            out_dir = zwischen_ordner(d)
            os.makedirs(out_dir, exist_ok=True)

            def speichern(bild, f):
                ziel = kennung_datei(out_dir, datei_stamm(f), ".jpg")
                acht = bild if bild.dtype == np.uint8 else (bild // 257).astype(np.uint8)
                ok, daten = cv2.imencode(".jpg", acht, [cv2.IMWRITE_JPEG_QUALITY, 95])
                if ok:
                    datei_atomar(ziel, daten.tobytes())
        self._pass2_video(video, tief, out_dir, faktoren=faktoren, speichern=speichern)

    def _lightroom_vorbereiten(self, files, noetig, entflackern, exp_dir,
                               n_veraltet, n_aktuell):
        """Schritt 1 von Pass 2 mit Lightroom: XMP schreiben, Anleitung."""
        if not entflackern:
            self._profile_ohne_entflackern(noetig)
        self._prepare_keyframe_profiles(files)
        hinweise = set()
        for f in files:
            if check_is_keyframe(sidecar(f)):
                hinweise.update(lr_hinweise(read_arp_dict(sidecar(f))))
        if 'wb_auto' in hinweise:
            self.log.emit(self._t(
                "> ACHTUNG: Ein Keyframe steht auf Weißabgleich \"Automatisch\". "
                "Lightroom berechnet ihn dann für jedes Bild neu - das flackert "
                "in der Farbe. Besser eine feste Temperatur einstellen.",
                "> WARNING: A keyframe uses white balance \"Auto\". Lightroom then "
                "computes it for every frame - that flickers in colour. Better set "
                "a fixed temperature."))
        if 'auto_tone' in hinweise:
            self.log.emit(self._t(
                "> ACHTUNG: Ein Keyframe hat \"Automatisch\" (Tonwerte) aktiv. "
                "Wird es in Lightroom erneut angewendet, rechnet es je Bild "
                "eigene Werte - das flackert.",
                "> WARNING: A keyframe has \"Auto\" (tone) enabled. If Lightroom "
                "applies it again, it computes values per frame - that flickers."))
        if n_veraltet:
            self.log.emit(self._t(
                f"> {n_veraltet} exportierte Bilder sind älter als ihre XMP - "
                "die Einstellungen haben sich seit dem Export geändert.",
                f"> {n_veraltet} exported images are older than their XMP - the "
                "settings have changed since the export."))
        self.finished_ok.emit(self._t(
            "Pass 2, Schritt 1 fertig: Belichtung und Keyframe-Übergänge stehen "
            f"in den XMP-Dateien von {len(files)} Bildern.\n\n"
            "Jetzt in Lightroom Classic:\n"
            "1. Alle Bilder der Serie auswählen.\n"
            "2. Metadaten → Metadaten aus Dateien lesen.\n"
            "3. Exportieren als JPG (Qualität 100) oder TIFF 16 Bit, "
            "Dateiname wie das Original, ohne Größenänderung, in den Ordner:\n"
            f"   {exp_dir}\n\n"
            "Danach Pass 2 noch einmal starten - Purelapse gleicht die "
            "exportierten Bilder fein ab und baut das Video.",
            "Pass 2, step 1 done: exposure and keyframe transitions are in the "
            f"XMP files of {len(files)} frames.\n\n"
            "Now in Lightroom Classic:\n"
            "1. Select all frames of the sequence.\n"
            "2. Metadata → Read Metadata from Files.\n"
            "3. Export as JPG (quality 100) or 16-bit TIFF, file name as the "
            "original, no resizing, into the folder:\n"
            f"   {exp_dir}\n\n"
            "Then start pass 2 once more - Purelapse fine-adjusts the exported "
            "images and builds the video."))

    def _pass2_video(self, file_list_for_video, tief, out_dir, faktoren=None,
                     speichern=None):
        """
        Aus den entwickelten Bildern das Video: Stabilisierung, Encoder,
        Bildstrecke. faktoren {Pfad: Helligkeitsfaktor} gleicht Reste aus
        (Lightroom-Feinabgleich), speichern legt die Bilder zusaetzlich ab.
        """
        p = self.p
        abs_target_dir = p['target_dir']
        stab_diffs = self._versatz_bestimmen(file_list_for_video)
        width = p['width']
        calc_height = int(width * 9 / 16)
        render_sequence = list(file_list_for_video)
        if p['reverse_play']:
            render_sequence = render_sequence[::-1]
        ffmpeg_proc = None
        out_video = None
        if p['make_video']:
            out_video = self._get_output_video_path()
            ffmpeg_cmd = self._build_ffmpeg_cmd(width, calc_height, out_video, tief=tief)
            self.log.emit(self._t("\n> STARTE FFMPEG ENCODER:",
                "\n> STARTING FFMPEG ENCODER:"))
            self.log.emit(" ".join(ffmpeg_cmd) + "\n")
            ffmpeg_proc = self._start_encoder(ffmpeg_cmd)
        start_time = time.time()

        def laden(f):
            img = bild_lesen(f)
            if img is None:
                return None
            if tief and img.dtype != np.uint16:
                img = img.astype(np.uint16) * 257
            elif not tief and img.dtype != np.uint8:
                img = (img // 257).astype(np.uint8)
            faktor = (faktoren or {}).get(f)
            if faktor and abs(faktor - 1.0) > 1e-4:
                grenze = 65535 if img.dtype == np.uint16 else 255
                img = np.clip(img.astype(np.float32) * faktor + 0.5,
                              0, grenze).astype(img.dtype)
            return img

        def exif_von(f):
            return find_original_raw(abs_target_dir,
                                     datei_stamm(f, wurzel=zwischen_ordner(abs_target_dir)))

        anzahl = self._video_bauen(render_sequence, laden, exif_von, ffmpeg_proc,
                                   stab_diffs, width, calc_height, speichern=speichern,
                                   wurzel=zwischen_ordner(abs_target_dir))
        self._schritt_fertig("Video", anzahl, start_time)
        if p['make_video'] and ffmpeg_proc:
            self._finish_encoder(ffmpeg_proc)
            telefon = (self._telefon_fassung(out_video, p.get('fps'))
                       if p.get('telefon') else None)
            self.finished_ok.emit(self._t(
                f"Fertiges Video:\n{out_video}" + (f"\nFürs Telefon:\n{telefon}" if telefon else ""),
                f"Finished video:\n{out_video}" + (f"\nFor the phone:\n{telefon}" if telefon else "")))
        else:
            self.finished_ok.emit(self._t(f"Entflackerte JPGs liegen in:\n{out_dir}",
                                          f"Deflickered JPGs are in:\n{out_dir}"))

# ==========================================================================
#  HAUPTFENSTER
# ==========================================================================
def zustand_setzen(widget, wert, name='zustand'):
    """Setzt eine Eigenschaft, nach der das Stylesheet unterscheidet, und
    laesst das Aussehen neu berechnen - von allein merkt Qt das nicht."""
    if widget.property(name) == wert:
        return
    widget.setProperty(name, wert)
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
    except Exception:
        pass


class AblaufLeiste(QtWidgets.QFrame):
    """
    Die Schritte eines Laufs nebeneinander: erledigt, laufend, ausstehend,
    jeweils mit Zeitangabe. Was drinsteht, bestimmt ein Ablauf-Objekt;
    diese Klasse zeichnet nur.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._zeile = QtWidgets.QHBoxLayout(self)
        self._zeile.setContentsMargins(0, 0, 0, 0)
        self._zeile.setSpacing(6)
        self._karten = []          # [(rahmen, strich, name, zeit)]
        self._schluessel = []
        # Durchsichtig: sonst malte die Leiste die Fensterfarbe zwischen
        # die Karten.
        self.setObjectName("ablauf")
        self.setVisible(False)

    def _aufbauen(self, schluessel):
        for rahmen, _strich, _name, _zeit in self._karten:
            self._zeile.removeWidget(rahmen)
            rahmen.setParent(None)
            rahmen.deleteLater()
        self._karten = []
        for _key in schluessel:
            rahmen = QtWidgets.QFrame(self)
            rahmen.setObjectName("phase")
            rahmen.setMinimumWidth(60)
            v = QtWidgets.QVBoxLayout(rahmen)
            v.setContentsMargins(10, 0, 10, 7)
            v.setSpacing(2)
            strich = QtWidgets.QFrame(rahmen)
            strich.setObjectName("phasenstrich")
            name = QtWidgets.QLabel("", rahmen)
            name.setObjectName("phasename")
            zeit = QtWidgets.QLabel("", rahmen)
            zeit.setObjectName("phasezeit")
            for lbl in (name, zeit):
                # Die Karten teilen sich die Breite gleichmaessig; ein
                # langer Text darf das Fenster nicht breiter machen.
                lbl.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                                  QtWidgets.QSizePolicy.Preferred)
            v.addWidget(strich)
            v.addWidget(name)
            v.addWidget(zeit)
            self._zeile.addWidget(rahmen, 1)
            self._karten.append((rahmen, strich, name, zeit))
        self._schluessel = list(schluessel)

    def zeige(self, ablauf, lang='de', jetzt=None):
        """Bringt die Anzeige auf den Stand des Ablaufs."""
        if ablauf is None or not ablauf.schritte:
            self.setVisible(False)
            return
        schluessel = [s['key'] for s in ablauf.schritte]
        if schluessel != self._schluessel:
            self._aufbauen(schluessel)
        for s, (rahmen, strich, name, zeit) in zip(ablauf.schritte, self._karten):
            titel, zeittext, tip = ablauf_texte(ablauf, s, lang, jetzt)
            if name.text() != titel:
                name.setText(titel)
            if zeit.text() != zeittext:
                zeit.setText(zeittext)
            rahmen.setToolTip(tip)
            for w in (rahmen, strich, name, zeit):
                zustand_setzen(w, s['zustand'])
        self.setVisible(True)

    def texte(self):
        """Was gerade zu lesen ist: [(Titel, Zeit, Zustand)] - fuer Tests."""
        return [(name.text(), zeit.text(), rahmen.property('zustand'))
                for rahmen, _strich, name, zeit in self._karten]


# ==========================================================================
#  TELEGRAM-BENACHRICHTIGUNG
#
#  Nach einem langen Lauf eine Nachricht aufs Handy: fertig oder Fehler,
#  mit Dauer, Restflackern und Dateiname. Gesendet wird ueber die Bot-API
#  von Telegram (eine einfache HTTPS-Anfrage, keine zusaetzliche
#  Bibliothek). Bot-Token und Chat-ID liegen in einer eigenen Datei, die
#  nur der Benutzer lesen darf.
# ==========================================================================
def version_schluessel(text):
    """Macht aus einer Versionsnummer etwas Vergleichbares.

    Nach den Regeln von Semantic Versioning, also so, dass
    2.52.0 > 2.51.0 > 2.51.0-rc.2 > 2.51.0-rc.1 > 2.51.0-beta
    herauskommt. Die fertige Fassung steht dabei ueber jeder
    Vorabfassung derselben Nummer - "2.51.0" ist mehr als
    "2.51.0-rc.1", obwohl es kuerzer ist.

    Ein fuehrendes "v" darf dabeistehen, wie es die Marken bei GitHub
    tun ("v2.51.0-rc.1").
    """
    kern, _strich, vorab = str(text or "").strip().lstrip("vV").partition("-")
    zahlen = []
    for stueck in kern.split("."):
        ziffern = "".join(c for c in stueck if c.isdigit())
        zahlen.append(int(ziffern) if ziffern else 0)
    while len(zahlen) < 3:
        zahlen.append(0)
    if not vorab:
        return (tuple(zahlen), 1, ())
    teile = []
    for stueck in vorab.split("."):
        # Zahlen zaehlen als Zahlen und stehen unter den Woertern:
        # "rc.2" ist mehr als "rc.1", und "rc" mehr als "beta".
        if stueck.isdigit():
            teile.append((0, int(stueck), ""))
        else:
            teile.append((1, 0, stueck.lower()))
    return (tuple(zahlen), 0, tuple(teile))


def version_neuer(a, b):
    """Ist a neuer als b?"""
    return version_schluessel(a) > version_schluessel(b)


def version_gueltig(text):
    """Sieht das ueberhaupt wie eine Versionsnummer aus?

    Eine Marke bei GitHub kann alles sein: ein Name, ein Datum, ein
    Tippfehler. Was nicht wie 1.2.3 aussieht, wird beim Suchen nach der
    neuesten Fassung uebergangen - sonst koennte eine Marke, die beim
    Vergleichen nur zufaellig gross herauskommt, ein Update
    vortaeuschen, das es gar nicht gibt.
    """
    kern = str(text or "").strip().lstrip("vV").partition("-")[0]
    stuecke = kern.split(".")
    return len(stuecke) >= 2 and all(s.isdigit() for s in stuecke)


def version_anker(text):
    """Der Sprungpunkt auf der Versionsseite: 2.51.0-rc.1 -> v2-51-0.

    Die Seite fuehrt je Nummer einen Abschnitt, und das Anhaengsel
    gehoert nicht dazu: Es gab noch nie zwei Abschnitte fuer dieselbe
    Nummer.
    """
    zahlen = version_schluessel(text)[0][:3]
    return "v" + "-".join(str(z) for z in zahlen)


def update_abfragen(url=None, timeout=None):
    """Holt die Liste der Veroeffentlichungen bei GitHub.

    Rueckgabe: die Liste, oder None, wenn nichts zu holen war. Kein
    Netz, eine Firewall, eine Stoerung bei GitHub: Das alles ist hier
    kein Fehler, ueber den jemand etwas lesen muesste. Purelapse sagt
    dann einfach nichts.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(
                url or GITHUB_RELEASES,
                headers={"Accept": "application/vnd.github+json",
                         "User-Agent": "Purelapse/" + VERSION}),
                timeout=timeout or UPDATE_TIMEOUT) as antwort:
            daten = json.loads(antwort.read().decode("utf-8", "ignore"))
    except Exception:
        return None
    return daten if isinstance(daten, list) else None


def update_auswerten(liste, jetzt=None):
    """Sucht aus den Veroeffentlichungen die neueste heraus.

    Rueckgabe: Angaben zur neueren Fassung, oder ein leeres Dict, wenn
    die eigene schon die neueste ist. Entwuerfe ('draft') bleiben
    aussen vor; Vorabfassungen nicht, denn von Purelapse gab es bisher
    ueberhaupt nur solche.
    """
    jetzt = jetzt or VERSION
    beste = None
    for release in liste or []:
        if not isinstance(release, dict) or release.get('draft'):
            continue
        marke = str(release.get('tag_name') or "").strip()
        if not version_gueltig(marke):
            continue
        if beste is None or version_neuer(marke, beste.get('tag_name') or ""):
            beste = release
    if beste is None:
        return {}
    marke = str(beste.get('tag_name') or "")
    if not version_neuer(marke, jetzt):
        return {}
    # Mehr als die Nummer wird nicht uebernommen: Heruntergeladen wird
    # auf purelapse.org, GitHub wird nur gefragt, was es Neues gibt.
    return {
        'version': marke.lstrip("vV"),
        'marke': marke,
        'vorab': bool(beste.get('prerelease')),
        'datum': str(beste.get('published_at') or "")[:10],
    }


def update_suchen(jetzt=None, url=None, timeout=None):
    """Sieht bei GitHub nach, ob es etwas Neueres gibt.

    Rueckgabe: None, wenn GitHub nicht erreichbar war; ein leeres Dict,
    wenn die eigene Fassung die neueste ist; sonst die Angaben zur
    neueren.
    """
    liste = update_abfragen(url, timeout)
    if liste is None:
        return None
    return update_auswerten(liste, jetzt)


def update_gemerkt():
    """Was beim letzten Nachsehen herauskam."""
    stand = konfig_lesen('update', standard={})
    return stand if isinstance(stand, dict) else {}


def update_faellig(stand=None, jetzt_zeit=None):
    """Ist seit dem letzten Nachsehen ein Tag vergangen?

    Gezaehlt wird der Versuch, nicht der Erfolg: Ohne Netz soll
    Purelapse nicht bei jedem Start aufs Neue in eine Zeitsperre
    laufen.
    """
    if not konfig_lesen('update_pruefen', standard=True):
        return False
    stand = update_gemerkt() if stand is None else stand
    try:
        zuletzt = float(stand.get('geprueft') or 0)
    except (TypeError, ValueError):
        zuletzt = 0.0
    jetzt_zeit = time.time() if jetzt_zeit is None else jetzt_zeit
    # Auch eine Uhr, die zurueckgestellt wurde, soll wieder fuehren:
    # liegt der Vermerk in der Zukunft, wird neu nachgesehen.
    return not (0 < jetzt_zeit - zuletzt < UPDATE_ABSTAND)


def update_merken(befund, jetzt_zeit=None):
    """Haelt fest, was herauskam - mitsamt dem Zeitpunkt.

    Drei Faelle, und sie sind nicht dasselbe:
    None heisst "GitHub war nicht zu erreichen" - dann bleibt stehen,
    was zuletzt bekannt war, und nur der Zeitpunkt wird neu gesetzt.
    Ein leeres Dict heisst "nachgesehen, es gibt nichts Neueres" -
    dann faellt ein frueherer Befund weg. Sonst wird er eingetragen.
    """
    alt = update_gemerkt()
    jetzt_zeit = float(time.time() if jetzt_zeit is None else jetzt_zeit)
    if befund is None:
        alt['geprueft'] = jetzt_zeit
        return konfig_setzen('update', alt)
    stand = {'geprueft': jetzt_zeit}
    weg = alt.get('weggeklickt')
    if befund:
        stand.update(befund)
    # Der Balken war fuer eine bestimmte Fassung weggeklickt. Kommt eine
    # neuere, meldet sich das Logo wieder; die alte Merkung verfaellt.
    if weg and (not befund or not version_neuer(befund.get('version') or "", weg)):
        stand['weggeklickt'] = weg
    return konfig_setzen('update', stand)


def update_wegklicken(version):
    """Merkt, dass der Balken fuer diese Fassung geschlossen wurde."""
    stand = update_gemerkt()
    stand['weggeklickt'] = str(version or "")
    return konfig_setzen('update', stand)


def update_zu_melden(stand=None):
    """Gibt es etwas, das dem Benutzer gezeigt werden sollte?

    Nur, wenn eine neuere Fassung bekannt ist und sie nicht schon
    weggeklickt wurde.
    """
    stand = update_gemerkt() if stand is None else stand
    version = str(stand.get('version') or "")
    if not version or not version_neuer(version, VERSION):
        return {}
    weg = str(stand.get('weggeklickt') or "")
    if weg and not version_neuer(version, weg):
        return {}
    return stand


TELEGRAM_API = "https://api.telegram.org/bot{token}/{methode}"


def telegram_laden():
    d = konfig_lesen('telegram', standard={})
    if isinstance(d, dict):
        return {'an': bool(d.get('an')), 'token': str(d.get('token', "")).strip(),
                'chat': str(d.get('chat', "")).strip()}
    return {'an': False, 'token': "", 'chat': ""}


def telegram_speichern(an, token, chat):
    # Die Konfigurationsdatei ist nur fuer den Benutzer lesbar (0600).
    konfig_setzen('telegram', {'an': bool(an), 'token': token.strip(), 'chat': chat.strip()})


# Telegram nimmt von einem Bot Videos bis 50 MB an ("Bots can currently
# send video files of up to 50 MB in size"). Darueber lehnt die Bot-API
# ab, und zwar erst nach dem vollstaendigen Hochladen - deshalb wird die
# Groesse vorher geprueft und nicht erst die Fehlermeldung abgewartet.
TELEGRAM_MAX_MB = 50


def telegram_anfrage(token, methode, daten=None, timeout=15, lang='de',
                     rumpf=None, kopf=None):
    """
    Eine Anfrage an die Bot-API. Rueckgabe: (True, Antwort-Dict) oder
    (False, Fehlertext). Der Token erscheint nie in einer Fehlermeldung.
    Die eigenen Fehlertexte folgen der Sprache der Oberflaeche; was die
    Bot-API selbst meldet ('description'), kommt von Telegram auf Englisch.
    """
    en = (lang == 'en')
    import urllib.request
    import urllib.parse
    import urllib.error
    if not token:
        return False, ("No bot token entered." if en else "Kein Bot-Token eingetragen.")
    url = TELEGRAM_API.format(token=token, methode=methode)
    if rumpf is None:
        rumpf = urllib.parse.urlencode(daten or {}).encode("utf-8")
    try:
        with urllib.request.urlopen(
                urllib.request.Request(url, data=rumpf, headers=kopf or {}),
                timeout=timeout) as antwort:
            d = json.loads(antwort.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8", "ignore"))
            return False, str(d.get('description') or f"HTTP {e.code}")
        except Exception:
            return False, f"HTTP {e.code}"
    except Exception as e:
        text = str(getattr(e, 'reason', e)).replace(token, "***")
        return False, (f"No connection to Telegram ({text})" if en
                       else f"Keine Verbindung zu Telegram ({text})")
    if not d.get('ok'):
        return False, str(d.get('description') or ("Telegram rejected the message." if en
                                                   else "Telegram hat die Nachricht abgelehnt."))
    return True, d


def telegram_senden(token, chat, text, timeout=15, lang='de'):
    """Schickt eine Textnachricht. Rueckgabe wie telegram_anfrage()."""
    if not chat:
        return False, ("No chat ID entered." if lang == 'en' else "Keine Chat-ID eingetragen.")
    return telegram_anfrage(token, "sendMessage",
                            {'chat_id': chat, 'text': text[:4000],
                             'disable_web_page_preview': 'true'}, timeout, lang)


def multipart_rumpf(felder, feld, dateiname, daten, typ="video/mp4"):
    """Baut einen multipart/form-data-Rumpf von Hand.

    Die Bot-API nimmt eine Datei nur so entgegen, und Purelapse soll
    dafuer keine zusaetzliche Bibliothek brauchen. Rueckgabe:
    (Rumpf, Kopfzeilen).
    """
    grenze = "----purelapse" + os.urandom(12).hex()
    teile = []
    for name, wert in felder.items():
        # Der Zeichensatz muss je Feld dabeistehen. Ohne ihn liest die
        # Gegenseite die Bytes als ASCII, und aus "Zeitraffer Köln" im
        # Bildtext wird "Zeitraffer KÃ¶ln".
        teile.append(
            f"--{grenze}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n"
            f"\r\n{wert}\r\n".encode("utf-8"))
    teile.append(
        f"--{grenze}\r\nContent-Disposition: form-data; name=\"{feld}\"; "
        f"filename=\"{os.path.basename(dateiname)}\"\r\n"
        f"Content-Type: {typ}\r\n\r\n".encode("utf-8"))
    teile.append(daten)
    teile.append(f"\r\n--{grenze}--\r\n".encode("utf-8"))
    rumpf = b"".join(teile)
    return rumpf, {"Content-Type": f"multipart/form-data; boundary={grenze}",
                   "Content-Length": str(len(rumpf))}


def telegram_video_senden(token, chat, pfad, bildtext="", timeout=300,
                          lang='de'):
    """Schickt ein Video an den Chat. Rueckgabe wie telegram_anfrage()."""
    en = (lang == 'en')
    if not chat:
        return False, ("No chat ID entered." if en else "Keine Chat-ID eingetragen.")
    try:
        groesse = os.path.getsize(pfad)
    except OSError as e:
        return False, str(e)
    mb = groesse / (1024.0 * 1024.0)
    if mb > TELEGRAM_MAX_MB:
        return False, (
            f"The video is {mb:.0f} MB; Telegram accepts at most "
            f"{TELEGRAM_MAX_MB} MB from a bot." if en else
            f"Das Video ist {mb:.0f} MB groß; Telegram nimmt von einem Bot "
            f"höchstens {TELEGRAM_MAX_MB} MB an.")
    try:
        with open(pfad, "rb") as f:
            daten = f.read()
    except OSError as e:
        return False, str(e)
    rumpf, kopf = multipart_rumpf(
        {'chat_id': str(chat), 'caption': bildtext[:1000],
         'supports_streaming': 'true'},
        'video', pfad, daten)
    return telegram_anfrage(token, "sendVideo", timeout=timeout, lang=lang,
                            rumpf=rumpf, kopf=kopf)


def telegram_chat_finden(token, lang='de'):
    """
    Liest die Chat-ID aus der letzten Nachricht, die an den Bot ging.
    Rueckgabe: (Chat-ID, Name) oder (None, Fehlertext).
    """
    ok, d = telegram_anfrage(token, "getUpdates", lang=lang)
    if not ok:
        return None, d
    for eintrag in reversed(d.get('result', [])):
        nachricht = eintrag.get('message') or eintrag.get('channel_post') or {}
        chat = nachricht.get('chat') or {}
        if 'id' in chat:
            name = chat.get('first_name') or chat.get('title') or chat.get('username') or ""
            return str(chat['id']), name
    if lang == 'en':
        return None, ("No message to the bot found yet. Please send the bot any "
                      "message in Telegram first.")
    return None, ("Noch keine Nachricht an den Bot gefunden. Bitte dem Bot in "
                  "Telegram zuerst eine beliebige Nachricht schicken.")


def telegram_bericht(erfolg, ordner, art, ablauf, meldung, restflackern=None, lang='de'):
    """Der Text der Benachrichtigung."""
    en = (lang == 'en')
    kopf = (("\u2705 Purelapse: finished" if en else "\u2705 Purelapse: fertig") if erfolg
            else ("\u274c Purelapse: error" if en else "\u274c Purelapse: Fehler"))
    zeilen = [kopf, ""]
    zeilen.append(("Folder: " if en else "Ordner: ") + (os.path.basename(ordner or "") or "-"))
    if art:
        zeilen.append(("Task: " if en else "Arbeitsgang: ") + art)
    if ablauf is not None:
        zeilen.append(("Time: " if en else "Zeit: ") + ablauf_kopf(ablauf, lang))
        erledigt = [s for s in ablauf.schritte if s['zustand'] in ('fertig', 'fehler')]
        for s_ in erledigt:
            zeichen = "\u2713" if s_['zustand'] == 'fertig' else "\u2715"
            zeilen.append(f"  {zeichen} {phase_titel(s_['key'], lang)}: "
                          f"{dauer_text(ablauf.dauer(s_))}")
    if restflackern:
        zeilen.append(("Residual flicker: " if en else "Restflackern: ") + restflackern)
    text = str(meldung or "").strip()
    if text:
        zeilen += ["", text[:1500]]
    return "\n".join(zeilen)


def workflow_stand(ordner, lang='de'):
    """
    Kurzbeschreibung eines Arbeitsordners fuer den Startdialog: wie viele
    Bilder, wie weit der Arbeitsgang ist, wann zuletzt daran gearbeitet
    wurde. Liest nur Dateinamen, keine Bilder - der Dialog soll sofort da
    sein.
    """
    en = (lang == 'en')
    try:
        namen = os.listdir(ordner)
    except OSError:
        return None
    raw = [n for n in namen if is_raw_file(n)]
    jpg = [n for n in namen if n.lower().endswith((".jpg", ".jpeg"))]
    teile = []
    if raw:
        teile.append(f"{len(raw)} RAW")
    if jpg:
        teile.append(f"{len(jpg)} JPG")
    if not teile:
        teile.append("no images" if en else "keine Bilder")
    schritte = []
    # Neue Ablage im Purelapse-Ordner, aeltere Ordner noch lose daneben
    try:
        im_pl = os.listdir(pl_ordner(ordner))
    except OSError:
        im_pl = []
    if (os.path.exists(pl_datei(ordner, DEFLICKER_DB))
            or os.path.exists(os.path.join(ordner, DEFLICKER_DB))):
        schritte.append("pass 1 done" if en else "Pass 1 erledigt")
    if (os.path.isdir(zwischen_ordner(ordner))
            or os.path.isdir(os.path.join(ordner, ZWISCHEN_ORDNER))):
        schritte.append("frames developed" if en else "Bilder entwickelt")
    videos = [n for n in namen + im_pl if ist_purelapse_video(n)]
    if videos:
        schritte.append((f"{len(videos)} video(s)" if en else f"{len(videos)} Video(s)"))
    try:
        zuletzt = max(os.path.getmtime(os.path.join(ordner, n)) for n in namen) if namen \
            else os.path.getmtime(ordner)
        wann = datetime.datetime.fromtimestamp(zuletzt).strftime("%d.%m.%Y %H:%M")
    except (OSError, ValueError):
        wann = ""
    zeile = " \u00b7 ".join(teile + schritte)
    if wann:
        zeile += (f"  \u00b7  last changed {wann}" if en else f"  \u00b7  zuletzt geändert {wann}")
    return zeile


def mittig_auf(dialog, eltern, bereich):
    """
    Position (x, y) fuer ein Fenster der Groesse dialog=(b, h), mittig ueber
    eltern=(x, y, b, h) und ganz innerhalb von bereich=(x, y, b, h) - dem
    nutzbaren Teil des Bildschirms, auf dem das Elternfenster steht.
    """
    db, dh = dialog
    ex, ey, eb, eh = eltern
    bx, by, bb, bh = bereich
    x = ex + (eb - db) // 2
    y = ey + (eh - dh) // 2
    x = max(bx, min(x, bx + bb - db))
    y = max(by, min(y, by + bh - dh))
    return x, y


class DateiDialogPause(QtCore.QObject):
    """
    Haelt die Bildleiste an, solange ein Dateidialog offen ist (Ordner
    oeffnen, Datei waehlen). Der Dialog liest selbst Ordner und
    Vorschaubilder ein; liefe daneben noch eine Engine fuer die Bildleiste,
    stockte das System. Als Ereignisfilter der Anwendung erfasst er jeden
    Qt-eigenen Dateidialog; die Dialoge des Systems (getOpenFileName ...)
    halten die Bildleiste an ihrer Aufrufstelle an.
    """

    def __init__(self, parent=None, pause=None):
        super().__init__(parent)
        self.pause = pause if pause is not None else BILDLEISTE_PAUSE

    def eventFilter(self, obj, event):
        try:
            if isinstance(obj, QtWidgets.QFileDialog):
                grund = ('dateidialog', id(obj))
                if event.type() == QtCore.QEvent.Show:
                    self.pause.an(grund)
                    if not getattr(obj, '_pause_verbunden', False):
                        obj._pause_verbunden = True
                        obj.destroyed.connect(lambda *_a, g=grund: self.pause.aus(g))
                elif event.type() == QtCore.QEvent.Hide:
                    self.pause.aus(grund)
        except Exception:
            pass
        return False


class DialogPlatzierer(QtCore.QObject):
    """
    Haelt Dialoge auf dem Bildschirm ihres Hauptfensters.

    Bei zwei Bildschirmen legt die Fensterverwaltung einen Dialog sonst
    gern auf den Hauptbildschirm oder dorthin, wo die Maus steht - etwa den
    Startdialog, der aufgeht, bevor das Hauptfenster seinen Platz hat.
    Steht ein Dialog auf einem anderen Bildschirm als sein Elternfenster,
    rueckt er mittig darueber. Auf demselben Bildschirm bleibt er, wo die
    Fensterverwaltung ihn hinstellt.
    """

    def eventFilter(self, obj, event):
        try:
            if (event.type() == QtCore.QEvent.Show
                    and isinstance(obj, QtWidgets.QDialog) and obj.isWindow()
                    and obj.parentWidget() is not None):
                self._setzen(obj)
                # Nach dem Anzeigen noch einmal: manche Fensterverwaltung
                # setzt den Dialog erst beim Abbilden um.
                QtCore.QTimer.singleShot(0, lambda d=obj: self._setzen(d))
        except Exception:
            pass
        return False

    @staticmethod
    def _setzen(dlg):
        try:
            if not dlg.isVisible():
                return
            haupt = dlg.parentWidget().window()
            eltern = haupt.frameGeometry()
            if not eltern.isValid() or eltern.width() < 50:
                return
            schirm_e = QtWidgets.QApplication.screenAt(eltern.center())
            if schirm_e is None:
                return
            schirm_d = QtWidgets.QApplication.screenAt(dlg.frameGeometry().center())
            if schirm_d is not None and schirm_d.name() == schirm_e.name():
                return
            g = schirm_e.availableGeometry()
            x, y = mittig_auf((dlg.frameGeometry().width(), dlg.frameGeometry().height()),
                              (eltern.x(), eltern.y(), eltern.width(), eltern.height()),
                              (g.x(), g.y(), g.width(), g.height()))
            dlg.move(x, y)
        except Exception:
            pass


class StartDialog(QtWidgets.QDialog):
    """Beim Programmstart: den letzten Arbeitsgang fortsetzen oder neu beginnen."""

    def __init__(self, parent, letzter, lang='de'):
        super().__init__(parent)
        self.wahl = None            # 'weiter', 'neu' oder None
        de = (lang != 'en')
        t = (lambda a, b: a if de else b)
        self.setWindowTitle("Purelapse")
        self.setMinimumWidth(560)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(12)
        titel = QtWidgets.QLabel(t("Willkommen bei Purelapse", "Welcome to Purelapse"))
        titel.setObjectName("statustitel")
        v.addWidget(titel)
        if letzter:
            karte = QtWidgets.QFrame()
            karte.setObjectName("statuscard")
            vk = QtWidgets.QVBoxLayout(karte)
            vk.setContentsMargins(14, 12, 14, 12)
            vk.setSpacing(4)
            kopf = QtWidgets.QLabel(t("Letzter Arbeitsgang", "Last workflow"))
            kopf.setObjectName("hint")
            vk.addWidget(kopf)
            name = QtWidgets.QLabel(os.path.basename(letzter) or letzter)
            name.setStyleSheet("font-size: 14px; font-weight: bold;")
            vk.addWidget(name)
            pfad = QtWidgets.QLabel(letzter)
            pfad.setObjectName("hint")
            pfad.setWordWrap(True)
            vk.addWidget(pfad)
            stand = QtWidgets.QLabel(workflow_stand(letzter, lang) or "")
            stand.setWordWrap(True)
            vk.addWidget(stand)
            v.addWidget(karte)
        zeile = QtWidgets.QHBoxLayout()
        zeile.setSpacing(8)
        if letzter:
            self.btn_weiter = QtWidgets.QPushButton(t(" Letzten Arbeitsgang laden", " Load last workflow"))
            self.btn_weiter.setObjectName("primary")
            self.btn_weiter.clicked.connect(lambda _=False: self._waehle('weiter'))
            zeile.addWidget(self.btn_weiter, 2)
        self.btn_neu = QtWidgets.QPushButton(t(" Neuen Arbeitsgang beginnen\u2026", " Start new workflow\u2026"))
        if not letzter:
            self.btn_neu.setObjectName("primary")
        self.btn_neu.clicked.connect(lambda _=False: self._waehle('neu'))
        zeile.addWidget(self.btn_neu, 2)
        self.btn_leer = QtWidgets.QPushButton(t(" Ohne Ordner", " No folder"))
        self.btn_leer.clicked.connect(lambda _=False: self._waehle(None))
        zeile.addWidget(self.btn_leer, 1)
        v.addLayout(zeile)

    def _waehle(self, wahl):
        self.wahl = wahl
        self.accept()


class LadeSchirm(QtWidgets.QWidget):
    """
    Liegt waehrend des Einlesens ueber dem Hauptfenster: Ordner, Zaehler,
    Fortschritt. Die Oberflaeche darunter ist gesperrt, bis alle Bilder da
    sind - es sei denn, man laesst im Hintergrund weiterladen.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("ladeschirm")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        aussen = QtWidgets.QVBoxLayout(self)
        aussen.addStretch()
        zeile = QtWidgets.QHBoxLayout()
        zeile.addStretch()
        self.karte = QtWidgets.QFrame()
        self.karte.setObjectName("statuscard")
        self.karte.setFixedWidth(460)
        vk = QtWidgets.QVBoxLayout(self.karte)
        vk.setContentsMargins(22, 18, 22, 18)
        vk.setSpacing(10)
        self.lbl_titel = QtWidgets.QLabel("Bilder werden geladen \u2026")
        self.lbl_titel.setObjectName("statustitel")
        vk.addWidget(self.lbl_titel)
        self.lbl_ordner = QtWidgets.QLabel("")
        self.lbl_ordner.setObjectName("hint")
        self.lbl_ordner.setWordWrap(True)
        vk.addWidget(self.lbl_ordner)
        self.balken = QtWidgets.QProgressBar()
        self.balken.setTextVisible(False)
        self.balken.setRange(0, 0)          # laeuft, bis die Anzahl bekannt ist
        vk.addWidget(self.balken)
        self.lbl_stand = QtWidgets.QLabel("")
        vk.addWidget(self.lbl_stand)
        zeile.addWidget(self.karte)
        zeile.addStretch()
        aussen.addLayout(zeile)
        aussen.addStretch()
        self.hide()

    def zeige(self, ordner, lang='de'):
        self._lang = lang
        en = (lang == 'en')
        self.lbl_titel.setText("Loading images \u2026" if en else "Bilder werden geladen \u2026")
        self.lbl_ordner.setText(ordner)
        self.lbl_stand.setText("")
        self.balken.setRange(0, 0)
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()

    def stand(self, fertig, gesamt, text=""):
        if gesamt > 0:
            self.balken.setRange(0, gesamt)
            self.balken.setValue(fertig)
        if text:
            lang = getattr(self, '_lang', 'de')
            self.lbl_stand.setText(status_kurz(text, lang) if " | " in text
                                   else status_sprache(text, lang))


class Schleier(QtWidgets.QWidget):
    """Halbdurchsichtige Flaeche ueber dem Hauptfenster. Zeichnet sich
    selbst, damit sich die Deckkraft weich einblenden laesst."""

    def __init__(self, parent):
        super().__init__(parent)
        self.farbe = (0, 0, 0, 140)
        self.anteil = 1.0
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(QtCore.Qt.NoFocus)

    def paintEvent(self, event):
        r, g, b, a = self.farbe
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(r, g, b, int(round(a * self.anteil))))
        p.end()


# --------------------------------------------------------------------------
#  Logo, Farbspur und Schrittmarken
# --------------------------------------------------------------------------
def logo_malen(p, cx, cy, groesse, farbwinkel=0.0):
    """Zeichnet das Purelapse-Logo mit dem Maler p, Mitte (cx, cy),
    Kantenlaenge groesse. Das Logo steht; farbwinkel dreht nur den
    Farbverlauf darin um die Mitte (0: Violett oben, Orange unten).
    Vektoriell - scharf in jeder Groesse und auf HiDPI-Bildschirmen."""
    p.save()
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.translate(QtCore.QPointF(cx, cy))
    s = groesse / 256.0
    p.scale(s, s)
    p.translate(-128.0, -128.0)
    (ax, ay), (ex, ey) = logo_verlauf(farbwinkel)
    verlauf = QtGui.QLinearGradient(QtCore.QPointF(ax, ay), QtCore.QPointF(ex, ey))
    verlauf.setColorAt(0.0, QtGui.QColor(LOGO_OBEN))
    verlauf.setColorAt(1.0, QtGui.QColor(LOGO_UNTEN))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QBrush(verlauf))
    p.drawRoundedRect(QtCore.QRectF(0.0, 0.0, 256.0, 256.0), LOGO_RADIUS, LOGO_RADIUS)
    p.setBrush(QtGui.QColor("#ffffff"))
    for x, y, r in logo_punkte(groesse):
        p.drawEllipse(QtCore.QPointF(x, y), r, r)
    x0, x1, y, h = logo_linie(groesse)
    stift_ = QtGui.QPen(QtGui.QColor("#ffffff"))
    stift_.setWidthF(2.0 * h)
    stift_.setCapStyle(QtCore.Qt.RoundCap)
    p.setPen(stift_)
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawLine(QtCore.QPointF(x0, y), QtCore.QPointF(x1, y))
    p.restore()


def logo_bild(groesse, dpr=1.0):
    """Das Logo als Bild (QPixmap), z. B. fuer das Fenstersymbol."""
    n = max(1, int(round(groesse * dpr)))
    bild = QtGui.QPixmap(n, n)
    bild.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(bild)
    logo_malen(p, n / 2.0, n / 2.0, n)
    p.end()
    bild.setDevicePixelRatio(dpr)
    return bild


def logo_symbol():
    """Fenstersymbol in mehreren Groessen."""
    symbol = QtGui.QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        symbol.addPixmap(logo_bild(n))
    return symbol


_MARKEN = {}


def schritt_marke(t, farbe, zustand, nummer, dpr=1.0, groesse=18):
    """
    Runde Marke vor einem Schritt der Schrittleiste (als QIcon):
    erledigt - gefuellter Kreis in der Schrittfarbe mit Haken,
    aktiv - Ring mit Nummer in der Schrittfarbe, offen - grauer Ring.
    """
    fuellung, ring, zeichen = schritt_marke_farben(t, farbe, zustand)
    schluessel = (fuellung, ring, zeichen, zustand, nummer, round(float(dpr), 2), groesse)
    vorhanden = _MARKEN.get(schluessel)
    if vorhanden is not None:
        return vorhanden
    n = max(1, int(round(groesse * dpr)))
    bild = QtGui.QPixmap(n, n)
    bild.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(bild)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
    p.scale(float(dpr), float(dpr))
    g = float(groesse)
    kreis = QtCore.QRectF(1.0, 1.0, g - 2.0, g - 2.0)
    if fuellung:
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(fuellung))
        p.drawEllipse(kreis)
        haken = QtGui.QPen(QtGui.QColor(zeichen))
        haken.setWidthF(max(1.6, g * 0.11))
        haken.setCapStyle(QtCore.Qt.RoundCap)
        haken.setJoinStyle(QtCore.Qt.RoundJoin)
        p.setPen(haken)
        p.setBrush(QtCore.Qt.NoBrush)
        pfad = QtGui.QPainterPath(QtCore.QPointF(g * 0.29, g * 0.52))
        pfad.lineTo(QtCore.QPointF(g * 0.44, g * 0.67))
        pfad.lineTo(QtCore.QPointF(g * 0.72, g * 0.36))
        p.drawPath(pfad)
    else:
        rand = QtGui.QPen(QtGui.QColor(ring))
        rand.setWidthF(2.0 if zustand == 'aktiv' else 1.4)
        p.setPen(rand)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawEllipse(kreis.adjusted(0.5, 0.5, -0.5, -0.5))
        schrift = p.font()
        schrift.setPixelSize(max(8, int(round(g * 0.55))))
        schrift.setBold(True)
        p.setFont(schrift)
        p.setPen(QtGui.QColor(zeichen))
        p.drawText(kreis, int(QtCore.Qt.AlignCenter), str(nummer))
    p.end()
    bild.setDevicePixelRatio(float(dpr))
    symbol = QtGui.QIcon(bild)
    _MARKEN.update({schluessel: symbol})
    return symbol


class FarbSpur(QtWidgets.QWidget):
    """
    Schmaler Balken am linken Fensterrand ueber die ganze Hoehe: der
    Arbeitsablauf in den Farben der Schritte, von oben nach unten - der
    Verlauf des Logos. Der aktive Schritt ist breiter und verjuengt sich
    oben und unten in einem weichen Schwung (spur_form). Ein Klick auf
    einen Abschnitt wechselt den Schritt.
    """
    geklickt = QtCore.pyqtSignal(str)
    SCHMAL = 5
    BREITE = 10             # aktiver Schritt in der Mitte
    UEBERGANG = 40          # Laenge des Schwungs oben und unten
    LUECKE = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(self.BREITE)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setAttribute(QtCore.Qt.WA_OpaquePaintEvent, False)
        self.segmente = []          # (Schluessel, Farbe, Gewicht)
        self.hintergrund = "#1a1a1a"

    def setzen(self, segmente, hintergrund=None):
        segmente = list(segmente)
        if hintergrund:
            self.hintergrund = hintergrund
        if segmente != self.segmente:
            self.segmente = segmente
            self.update()

    def _abschnitte(self):
        """(Schluessel, Farbe, y, Hoehe) je Abschnitt in Bildpunkten."""
        if not self.segmente:
            return []
        hoehe = float(self.height())
        summe = sum(g for _k, _f, g in self.segmente) or 1.0
        frei = max(0.0, hoehe - self.LUECKE * (len(self.segmente) - 1))
        y, aus = 0.0, []
        for key, farbe, gewicht in self.segmente:
            h = frei * gewicht / summe
            aus.append((key, farbe, y, h))
            y += h + self.LUECKE
        return aus

    def paintEvent(self, ereignis):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(self.hintergrund))
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.setPen(QtCore.Qt.NoPen)
        aktiv = next((k for k, _f, g in self.segmente if g > 1.0), None)
        for key, farbe, y, h in self._abschnitte():
            pfad = QtGui.QPainterPath()
            for teil in spur_form(y, h, key == aktiv,
                                  self.SCHMAL, self.BREITE, self.UEBERGANG):
                if teil[0] == 'M':
                    pfad.moveTo(teil[1], teil[2])
                elif teil[0] == 'L':
                    pfad.lineTo(teil[1], teil[2])
                elif teil[0] == 'C':
                    pfad.cubicTo(*teil[1:])
                else:
                    pfad.closeSubpath()
            p.setBrush(QtGui.QColor(farbe))
            p.drawPath(pfad)
        p.end()

    def schritt_bei(self, y):
        for key, _farbe, y0, h in self._abschnitte():
            if y0 <= y < y0 + h + self.LUECKE:
                return key
        return None

    def mouseReleaseEvent(self, ereignis):
        if ereignis.button() == QtCore.Qt.LeftButton:
            key = self.schritt_bei(ereignis.pos().y())
            if key:
                self.geklickt.emit(key)


class SchrittVerbinder(QtWidgets.QWidget):
    """Kurze Linie zwischen zwei Schritten der Schrittleiste - in der
    Farbe des Schritts davor, sobald er erledigt ist."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(14)
        self.farbe = "#3b3b3b"

    def setzen(self, farbe):
        if farbe != self.farbe:
            self.farbe = farbe
            self.update()

    def paintEvent(self, ereignis):
        p = QtGui.QPainter(self)
        y = self.height() // 2 - 1
        p.fillRect(QtCore.QRect(1, y, max(1, self.width() - 2), 2), QtGui.QColor(self.farbe))
        p.end()


class SchrittKarten(QtWidgets.QWidget):
    """
    Die Linie unter der Schrittleiste - sie schliesst den aktiven Schritt
    oben ein wie die Lasche einer Registerkarte.

    Die Linie laeuft durch die ganze Breite, steigt am aktiven Schritt im
    selben weichen Schwung auf wie die Farbspur am linken Fensterrand
    (karte_form), fuehrt ueber den Text hinweg und faellt rechts wieder auf
    die Linie zurueck. Linie und Lasche tragen die Farbe des Schritts.
    """
    HOCH = KARTE_HOCH        # Hoehe der Zeile und damit der Lasche
    SCHWUNG = KARTE_SCHWUNG  # Laenge des Schwungs links und rechts
    LINIE = KARTE_LINIE      # Staerke der durchgehenden Linie

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.HOCH + self.LINIE)
        self.knoepfe = []          # [(Schluessel, Knopf)] in Reihenfolge
        self.thema = THEMES['dark']
        self.aktiv = None
        self.erledigt = set()

    def setzen(self, thema, knoepfe, aktiv, erledigt):
        self.thema = thema
        self.knoepfe = list(knoepfe)
        self.aktiv = aktiv
        self.erledigt = set(erledigt)
        self.update()

    @staticmethod
    def _pfad(teile):
        pfad = QtGui.QPainterPath()
        for teil in teile:
            if teil[0] == 'M':
                pfad.moveTo(teil[1], teil[2])
            elif teil[0] == 'L':
                pfad.lineTo(teil[1], teil[2])
            elif teil[0] == 'C':
                pfad.cubicTo(*teil[1:])
            else:
                pfad.closeSubpath()
        return pfad

    def _lasche(self):
        """Der Knopf des aktiven Schritts, falls er sichtbar ist."""
        for key, knopf in self.knoepfe:
            if key == self.aktiv and knopf.isVisible():
                return knopf
        return None

    def paintEvent(self, ereignis):
        t = self.thema
        farbe = QtGui.QColor(t['steps'].get(self.aktiv, t['accent'])
                             if self.aktiv else t['accent'])
        grund = float(self.HOCH)                 # Hoehe der durchgehenden Linie
        knopf = self._lasche()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        teile = []
        if knopf is not None:
            g = knopf.geometry()
            form = karte_form(float(g.x()), float(g.width()), True,
                              niedrig=0.0, hoch=grund,
                              uebergang=float(self.SCHWUNG))
            # Die Flaeche der Lasche leicht in der Farbe des Schritts
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(farbe_mischen(t['panel2'], farbe.name(), 0.14)))
            p.drawPath(self._pfad(form))
            # Linie: von links an die Lasche heran, um sie herum, weiter nach rechts
            teile = ([('M', 0.0, grund)] + list(form[1:-2])
                     + [('L', float(self.width()), grund)])
        else:
            teile = [('M', 0.0, grund), ('L', float(self.width()), grund)]
        stift = QtGui.QPen(farbe)
        stift.setWidthF(float(self.LINIE))
        stift.setJoinStyle(QtCore.Qt.RoundJoin)
        stift.setCapStyle(QtCore.Qt.FlatCap)
        p.setPen(stift)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawPath(self._pfad(teile))
        p.end()


class LogoKnopf(QtWidgets.QWidget):
    """
    Das Logo oben rechts. Ein Klick zeigt die Info. Solange Purelapse
    arbeitet oder Bilder einliest, steht das Logo, aber sein Farbverlauf
    kreist weich um die Mitte - auch ueber dem abgedunkelten Fenster.
    """
    clicked = QtCore.pyqtSignal()
    GROESSE = 30            # Flaeche wie die Symbolknoepfe daneben
    LOGO = 24
    BLITZ_DAUER = 0.6       # Sekunden, die ein Blitz braucht
    BLITZ_PAUSE = 2.4       # Sekunden Ruhe bis zum naechsten
    # Wie hell es auf dem Hoehepunkt wird. Ueber 1.0 wird das Logo
    # mehrfach daraufaddiert - einmal ganz, der Rest anteilig.
    BLITZ_STAERKE = 1.8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.GROESSE, self.GROESSE)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent;")
        self.drehung = LogoDrehung()
        self._takt = QtCore.QTimer(self)
        self._takt.setInterval(16)
        self._takt.timeout.connect(self._weiter)
        self._winkel = 0.0
        # Blitzen, wenn es etwas Neueres gibt. Gerechnet wird nur
        # waehrend eines Blitzes; dazwischen laeuft ein einzelner
        # Zeitgeber, damit ein wartender Hinweis keine Rechenzeit kostet.
        self._hinweis = False
        self._blitz = 0.0
        self._blitz_start = 0.0
        self._blitz_takt = QtCore.QTimer(self)
        self._blitz_takt.setInterval(33)
        self._blitz_takt.timeout.connect(self._blitz_weiter)
        self._blitz_pause = QtCore.QTimer(self)
        self._blitz_pause.setSingleShot(True)
        self._blitz_pause.timeout.connect(self._blitz_beginnen)

    def hinweis_an(self):
        """Blitzen: Es liegt eine neuere Fassung bereit."""
        if self._hinweis:
            return
        self._hinweis = True
        self._blitz_beginnen()

    def hinweis_aus(self):
        """Wieder ruhig werden - der Balken ist gesehen."""
        self._hinweis = False
        self._blitz_pause.stop()
        self._blitz_takt.stop()
        if self._blitz:
            self._blitz = 0.0
            self.update()

    def _blitz_beginnen(self):
        self._blitz_start = time.perf_counter()
        if not self._blitz_takt.isActive():
            self._blitz_takt.start()

    def _blitz_weiter(self):
        anteil = (time.perf_counter() - self._blitz_start) / self.BLITZ_DAUER
        if anteil >= 1.0:
            self._blitz = 0.0
            self._blitz_takt.stop()
            if self._hinweis:
                self._blitz_pause.start(int(self.BLITZ_PAUSE * 1000))
        else:
            # Auf und wieder ab, ohne Kante an beiden Enden.
            self._blitz = math.sin(math.pi * anteil) ** 2
        self.update()

    def starten(self):
        self.drehung.starten(time.perf_counter())
        if not self._takt.isActive():
            self._takt.start()

    def anhalten(self):
        self.drehung.anhalten(time.perf_counter())

    def _weiter(self):
        # perf_counter, nicht monotonic: unter Windows zaehlt monotonic bis
        # Python 3.12 nur in Schritten von rund 16 ms. Start und Halt in
        # derselben Stufe waeren derselbe Zeitpunkt - das Logo bliebe ohne
        # Bremsweg stehen, und die Drehung liefe in Stufen statt rund.
        self._winkel = self.drehung.winkel(time.perf_counter())
        if not self.drehung.bewegt():
            self._winkel = 0.0
            self._takt.stop()
        self.update()

    def paintEvent(self, ereignis):
        p = QtGui.QPainter(self)
        logo_malen(p, self.width() / 2.0, self.height() / 2.0, self.LOGO, self._winkel)
        if self._blitz > 0.0:
            # Dasselbe Logo noch einmal daraufaddiert: Es hellt genau
            # seine eigenen Punkte auf und bleibt in seiner Form - ein
            # Schleier ueber dem ganzen Feld waere ein heller Kasten.
            p.setCompositionMode(QtGui.QPainter.CompositionMode_Plus)
            uebrig = self._blitz * self.BLITZ_STAERKE
            while uebrig > 0.001:
                p.setOpacity(min(1.0, uebrig))
                logo_malen(p, self.width() / 2.0, self.height() / 2.0,
                           self.LOGO, self._winkel)
                uebrig -= 1.0
            p.setOpacity(1.0)
            p.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
        p.end()

    def mouseReleaseEvent(self, ereignis):
        if ereignis.button() == QtCore.Qt.LeftButton and self.rect().contains(ereignis.pos()):
            self.clicked.emit()


class LogoBild(QtWidgets.QWidget):
    """Das Logo gross, fuer die Info."""

    def __init__(self, groesse, parent=None):
        super().__init__(parent)
        self.setFixedSize(groesse, groesse)

    def paintEvent(self, ereignis):
        p = QtGui.QPainter(self)
        logo_malen(p, self.width() / 2.0, self.height() / 2.0, min(self.width(), self.height()))
        p.end()


class UpdatePruefer(QtCore.QThread):
    """Fragt im Hintergrund bei GitHub nach.

    Als eigener Faden, damit der Start nicht auf das Netz wartet:
    Steht die Leitung, dauert es Millisekunden; steht sie nicht, laeuft
    die Anfrage in ihre Zeitgrenze, und davon darf im Fenster nichts zu
    merken sein. Was herauskam, steht danach in der Konfiguration -
    beim naechsten Start weiss Purelapse es also schon, ohne noch
    einmal zu fragen.
    """
    fertig = QtCore.pyqtSignal(dict)

    def run(self):
        try:
            update_merken(update_suchen())
            zu_melden = update_zu_melden()
        except Exception:
            # Hier darf nichts hochkommen: Ein Fehler beim Nachsehen,
            # ob es etwas Neues gibt, ist kein Grund, jemandem den Lauf
            # zu verderben.
            zu_melden = {}
        self.fertig.emit(zu_melden or {})


class UpdateBalken(QtWidgets.QFrame):
    """Der Balken unter der Ordnerzeile: Es gibt etwas Neueres.

    Er erscheint nicht von selbst. Das Logo blitzt, und erst ein Klick
    darauf holt ihn hervor - ein Hinweis, der sich ueber die Arbeit
    legt, ohne dass jemand danach gefragt hat, waere eine Zumutung.
    """
    herunterladen = QtCore.pyqtSignal()
    versionen = QtCore.pyqtSignal()
    geschlossen = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("updatebalken")
        self.setVisible(False)
        reihe = QtWidgets.QHBoxLayout(self)
        reihe.setContentsMargins(10, 6, 6, 6)
        reihe.setSpacing(10)
        self.lbl = QtWidgets.QLabel()
        self.lbl.setObjectName("updatetext")
        self.lbl.setTextFormat(QtCore.Qt.RichText)
        # Nicht setOpenExternalLinks: Der Klick soll durch dieselbe
        # Stelle laufen wie alle anderen Verweise im Programm.
        self.lbl.linkActivated.connect(lambda _u: self.versionen.emit())
        reihe.addWidget(self.lbl, stretch=1)
        self.btn_laden = QtWidgets.QPushButton()
        # Eigener Name statt "primary": Der Hauptknopf traegt die Farbe
        # des Themas, und die passt auf dem gelben Zettel nicht.
        self.btn_laden.setObjectName("updateladen")
        self.btn_laden.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_laden.clicked.connect(self.herunterladen.emit)
        reihe.addWidget(self.btn_laden)
        self.btn_zu = QtWidgets.QPushButton("\u00d7")
        self.btn_zu.setObjectName("updatezu")
        self.btn_zu.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_zu.setFixedWidth(26)
        self.btn_zu.clicked.connect(self._schliessen)
        reihe.addWidget(self.btn_zu)

    def _schliessen(self):
        self.setVisible(False)
        self.geschlossen.emit()

    def setzen(self, neu, lang='de'):
        """Traegt die Angaben aus update_gemerkt() ein."""
        de = lang != 'en'
        version = html.escape(str(neu.get('version') or ""))
        eigen = html.escape(VERSION)
        vorab = (" " + ("(Testversion)" if de else "(pre-release)")
                 if neu.get('vorab') else "")
        self.lbl.setText(
            ("Purelapse {v} ist da{t}." if de else "Purelapse {v} is out{t}.")
            .format(v=version, t=vorab)
            + " <a href='versionen'>" + eigen + " \u2192 " + version + "</a>")
        self.lbl.setToolTip(
            "Zeigt die Liste aller Versionen auf purelapse.org." if de else
            "Opens the list of all versions on purelapse.org.")
        self.btn_laden.setText("Herunterladen" if de else "Download")
        self.btn_laden.setToolTip(
            "Öffnet die Downloadseite auf purelapse.org." if de else
            "Opens the download page on purelapse.org.")
        self.btn_zu.setToolTip(
            "Nicht mehr an diese Fassung erinnern." if de else
            "Stop reminding me about this version.")


def info_html(lang='de', engine="", technik="", farbe=None):
    """Inhalt des Info-Fensters (Rich Text).

    Die Verweise bekommen ihre Farbe mitgegeben. Ohne das nimmt Qt
    seine eigene - ein dunkles Blau, das auf dunklem Grund kaum zu
    lesen ist. Ein Stilblatt hilft hier nicht: In Rich Text greift es
    nicht bis zu den Verweisen durch.
    """
    de = lang != 'en'
    thema = THEMES.get(get_theme(), THEMES['dark'])
    farbe = farbe or lesbar(thema['accent'], thema['bg'])
    stil = f" style='color:{farbe}; text-decoration:none;'"
    # "?von=app" haengt nur daran, damit in der Besuchszaehlung zu sehen
    # ist, wie oft die Anleitung aus dem Programm heraus geoeffnet wird.
    # Es ist fuer jeden gleich: keine Kennung, nichts Wiedererkennbares.
    # Die Seite selbst beachtet den Zusatz nicht.
    aus_app = "?von=app"
    seite = "https://purelapse.org/" + ("" if de else "en.html") + aus_app
    anleitung = ("https://purelapse.org/"
                 + ("anleitung.html" if de else "guide.html") + aus_app)
    versionen = ("https://purelapse.org/"
                 + ("versionen.html" if de else "versions.html") + aus_app)
    zeilen = [
        f"<div style='font-size:20px; font-weight:bold;'>Purelapse</div>",
        f"<div>Version {html.escape(VERSION)}</div>",
        "<p>" + ("Zeitraffer ohne Flackern. Entflackert RAW- und JPG-Serien, steuert ART, "
                 "RawTherapee, darktable, RapidRAW und Lightroom Classic und rendert das Video."
                 if de else
                 "Timelapses without flicker. Deflickers RAW and JPG sequences, drives ART, "
                 "RawTherapee, darktable, RapidRAW and Lightroom Classic and renders the video.")
        + "</p>",
    ]
    if engine:
        zeilen.append("<p>" + ("Eingestellte Engine: " if de else "Selected engine: ")
                      + html.escape(engine) + "</p>")
    zeilen.append(
        f"<p><a href='{seite}'{stil}>purelapse.org</a> &nbsp;·&nbsp; "
        f"<a href='{anleitung}'{stil}>{'Anleitung' if de else 'Guide'}</a> &nbsp;·&nbsp; "
        f"<a href='{versionen}'{stil}>{'Versionen' if de else 'Versions'}</a> &nbsp;·&nbsp; "
        f"<a href='https://github.com/purelapse/purelapse'{stil}>"
        f"{'Quelltext' if de else 'Source code'}</a></p>")
    zeilen.append("<p>" + ("Freie Software unter der GNU General Public License, Version 3 "
                           "oder später. Kostenlos, ohne Gewähr." if de else
                           "Free software under the GNU General Public License, version 3 "
                           "or later. Free of charge, without warranty.") + "</p>")
    if technik:
        zeilen.append(f"<p style='font-size:11px;'>{html.escape(technik)}</p>")
    return "\n".join(zeilen)


def technik_text():
    """Versionen der Bausteine - hilfreich bei Fehlermeldungen."""
    teile = [f"Python {sys.version.split()[0]}"]
    for name, wert in (("Qt", getattr(QtCore, 'QT_VERSION_STR', "")),
                       ("PyQt", getattr(QtCore, 'PYQT_VERSION_STR', "")),
                       ("OpenCV", getattr(cv2, '__version__', "")),
                       ("NumPy", getattr(np, '__version__', ""))):
        if isinstance(wert, str) and wert:
            teile.append(f"{name} {wert}")
    teile.append(sys.platform)
    return " · ".join(teile)


class InfoDialog(QtWidgets.QDialog):
    """Ueber Purelapse: Logo, Version, Links, Lizenz."""

    def __init__(self, parent=None, lang='de', engine="", neu=None):
        super().__init__(parent)
        de = lang != 'en'
        self.setWindowTitle("Über Purelapse" if de else "About Purelapse")
        self.setModal(True)
        aussen = QtWidgets.QHBoxLayout(self)
        aussen.setContentsMargins(22, 22, 22, 18)
        aussen.setSpacing(20)
        links = QtWidgets.QVBoxLayout()
        links.addWidget(LogoBild(88))
        links.addStretch()
        aussen.addLayout(links)
        rechts = QtWidgets.QVBoxLayout()
        self.lbl_text = QtWidgets.QLabel(info_html(lang, engine, technik_text()))
        self.lbl_text.setTextFormat(QtCore.Qt.RichText)
        self.lbl_text.setOpenExternalLinks(True)
        self.lbl_text.setWordWrap(True)
        self.lbl_text.setTextInteractionFlags(QtCore.Qt.TextBrowserInteraction)
        self.lbl_text.setMinimumWidth(380)
        rechts.addWidget(self.lbl_text)
        # Liegt etwas Neues bereit, steht es hier - unter allem, was
        # ueber Purelapse zu sagen ist, und ueber dem Schliessen-Knopf.
        self.balken = UpdateBalken()
        self.balken.versionen.connect(self._versionen)
        self.balken.herunterladen.connect(self._laden)
        self.balken.geschlossen.connect(self._wegklicken)
        rechts.addWidget(self.balken)
        self._neu = dict(neu or {})
        self._lang = lang
        if self._neu:
            self.balken.setzen(self._neu, lang)
            self.balken.setVisible(True)
        rechts.addStretch()
        knoepfe = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        knoepfe.button(QtWidgets.QDialogButtonBox.Close).setText("Schließen" if de else "Close")
        knoepfe.rejected.connect(self.reject)
        rechts.addWidget(knoepfe)
        aussen.addLayout(rechts)

    def _laden(self):
        """Fuehrt auf die Downloadseite von purelapse.org.

        Nicht auf GitHub: Dort wird nur nachgesehen, welche Fassung die
        neueste ist. Heruntergeladen wird da, wo es auch sonst jeder
        tut - mit der Anleitung daneben, die zum Ausfuehrbarmachen und
        Starten dazugehoert.
        """
        seite = "" if self._lang != 'en' else "en.html"
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(
            "https://purelapse.org/" + seite + "?von=app#download"))

    def _versionen(self):
        """Fuehrt auf die Versionsseite, zum Abschnitt der neuen Fassung."""
        seite = "versionen.html" if self._lang != 'en' else "versions.html"
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(
            "https://purelapse.org/" + seite + "?von=app#"
            + version_anker(self._neu.get('version') or VERSION)))

    def _wegklicken(self):
        """Der Balken wurde geschlossen: fuer diese Fassung ist Ruhe."""
        update_wegklicken(self._neu.get('version') or "")


class Abdunkler(QtCore.QObject):
    """
    Dunkelt das Hauptfenster ab, solange ein modales Fenster davor steht:
    Startdialog, Rueckfragen, Einstellungen, Keyframe-Dialog, Meldungen.
    Der Blick geht so zum Dialog, und man sieht sofort, dass das Fenster
    dahinter gerade nicht bedienbar ist.

    Ein Ereignisfilter der Anwendung zaehlt die sichtbaren modalen
    Fenster. Verschwindet das letzte, geht der Schleier wieder weg.
    Native Dateidialoge erscheinen nicht als Qt-Fenster - um sie herum
    haelt halten() den Schleier von Hand.
    """

    def __init__(self, fenster, schon_dunkel=None):
        super().__init__(fenster)
        self.fenster = fenster
        self._schon_dunkel = schon_dunkel or (lambda: False)
        self._offen = []
        self._halten = 0
        self.schleier = Schleier(fenster)
        self.schleier.setObjectName("abdunkler")
        self._einblenden = QtCore.QVariantAnimation(self)
        self._einblenden.setDuration(140)
        self._einblenden.setStartValue(0.0)
        self._einblenden.setEndValue(1.0)
        self._einblenden.valueChanged.connect(self._anteil_setzen)
        self.schleier.hide()

    def farbe_setzen(self, farbe):
        self.schleier.farbe = tuple(farbe)
        self.schleier.update()

    def _anteil_setzen(self, wert):
        try:
            self.schleier.anteil = max(0.0, min(1.0, float(wert)))
        except (TypeError, ValueError):
            self.schleier.anteil = 1.0
        self.schleier.update()

    def _ist_modal(self, w):
        if w is self.fenster or w is self.schleier or not isinstance(w, QtWidgets.QWidget):
            return False
        try:
            return bool(w.isWindow() and (w.isModal()
                                          or w.windowModality() != QtCore.Qt.NonModal))
        except RuntimeError:
            # Das Qt-Objekt ist schon abgebaut
            return False

    def eventFilter(self, obj, event):
        try:
            typ = event.type()
        except (AttributeError, RuntimeError):
            return False
        if typ == QtCore.QEvent.Show:
            if not any(o is obj for o in self._offen) and self._ist_modal(obj):
                self._offen.append(obj)
                self.aktualisieren()
        elif typ == QtCore.QEvent.Hide:
            if any(o is obj for o in self._offen):
                self._offen = [o for o in self._offen if o is not obj]
                self.aktualisieren()
        return False

    @contextlib.contextmanager
    def halten(self):
        """Schleier fuer die Dauer eines Blocks, etwa um einen nativen
        Dateidialog, den der Ereignisfilter nicht zu sehen bekommt."""
        self._halten += 1
        self.aktualisieren()
        try:
            yield
        finally:
            self._halten -= 1
            self.aktualisieren()

    def aktiv(self):
        return bool(self._offen or self._halten > 0)

    def aktualisieren(self):
        # Ueber dem Ladeschirm liegt schon ein Schleier - nicht doppelt.
        soll = self.aktiv() and self.fenster.isVisible() and not self._schon_dunkel()
        if soll:
            self.schleier.setGeometry(self.fenster.rect())
            self.schleier.raise_()
            if not self.schleier.isVisible():
                self.schleier.anteil = 0.0
                self.schleier.show()
                self._einblenden.start()
        elif self.schleier.isVisible():
            self._einblenden.stop()
            self.schleier.hide()


class MainWindow(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Purelapse v{VERSION}")
        self.setMinimumSize(900, 560)
        self.resize(1150, 850)
        self.lang = get_lang()
        self.theme = get_theme()
        self._last_gaps = None
        self._last_clip = None
        self._busy = False
        self._sel_row = -1
        self._hl_werte = []
        self.last_output_dir = ""
        self.queue = load_queue()
        self.batch_running = False
        self.batch_index = -1
        self.worker = None
        self.gallery_worker = None
        self.target_dir = ""
        self.custom_out_dir = ""
        self.roi_rel = None
        self.cam_keyframes = None  # Speichert den 16:9 Start/End-Crop
        # Begradigung als [Start, Ende] - dazwischen wird ueberblendet,
        # wie beim Ausschnitt auch.
        self.horizont_grad = [0.0, 0.0]
        # Hyperlapse: eingerahmtes Objekt (x, y, b, h in Anteilen) und
        # wie stark der Hintergrund weichgezeichnet wird (0 bis 100).
        self.hyper_anker = None
        self.hyper_unschaerfe = 0
        # Wie streng festgehalten wird: 100 = stillstehen,
        # 0 = nur beruhigen.
        self.hyper_fest = 100
        self._jpg_files = []
        self._nef_files = []
        self.luma_history = []
        self.frames_x = []
        self.tiles = []
        self._kachel_warte = []     # fertige Kacheln, noch nicht gebaut
        self._thema_laeuft = False
        self._tile_last = 0
        self.curves = {'wb': [], 'clip': [], 'ev': [], 'interval': [], 'residual': [], 'sun': []}
        self._exif_times = []
        self.sun_marker = []
        self.sun_h_marker = []
        self._sun_crossings = []
        self.res_map = {0: (1280, "720p"), 1: (1920, "1080p"), 2: (2560, "1440p"), 3: (3840, "4K"), 4: (7680, "8K")}
        self.blur_options = [
            ("Aus (1 Bild)", 1, 1), ("3 Bilder", 3, 2), ("4 Bilder", 4, 2), ("5 Bilder", 5, 3),
            ("6 Bilder", 6, 3), ("7 Bilder", 7, 4), ("8 Bilder", 8, 4), ("9 Bilder", 9, 5),
            ("10 Bilder", 10, 5), ("12 Bilder", 12, 6), ("15 Bilder", 15, 7), ("18 Bilder", 18, 9),
            ("20 Bilder", 20, 10), ("25 Bilder", 25, 12)
        ]
        self._build_ui()
        self.lade_schirm = LadeSchirm(self)
        # Abdunkeln bei Dialogen; der Filter sitzt an der Anwendung, damit
        # er jedes modale Fenster sieht, auch QMessageBox und Dateidialoge.
        self.abdunkler = Abdunkler(self, lambda: self.lade_schirm.isVisible())
        self.abdunkler.farbe_setzen(THEMES[self.theme].get('schleier', (0, 0, 0, 140)))
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.installEventFilter(self.abdunkler)
        # Logo oben rechts: Info per Klick, dreht sich, solange gearbeitet wird
        self.setWindowIcon(logo_symbol())
        self.logo = LogoKnopf(self)
        self.logo.setToolTip(self._t("Über Purelapse", "About Purelapse"))
        self.logo.clicked.connect(self._zeige_info)
        self._logo_stapel = None
        self._update_faden = None
        self._logo_takt = QtCore.QTimer(self)
        self._logo_takt.setInterval(200)
        self._logo_takt.timeout.connect(self._logo_pruefen)
        self._logo_takt.start()
        # Ob der letzte Ordner geladen wird, entscheidet der Startdialog
        # (_startauswahl), sobald das Fenster steht.

    def _startauswahl(self):
        """Beim Start fragen: letzten Arbeitsgang laden oder neu beginnen."""
        letzter = get_last_path()
        if not (letzter and os.path.isdir(letzter)):
            letzter = None
        dlg = StartDialog(self, letzter, self.lang)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        if dlg.wahl == 'weiter' and letzter:
            self._set_folder(letzter)
        elif dlg.wahl == 'neu':
            self._browse()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        schirm = getattr(self, 'lade_schirm', None)
        if schirm is not None and schirm.isVisible():
            schirm.setGeometry(self.rect())
        dunkel = getattr(self, 'abdunkler', None)
        if dunkel is not None and dunkel.schleier.isVisible():
            dunkel.schleier.setGeometry(self.rect())
        if getattr(self, 'logo', None) is not None:
            self._logo_pruefen()

    # ------------------------------------------------------------------
    #  Logo oben rechts
    # ------------------------------------------------------------------
    def _arbeitet(self):
        """Laeuft gerade etwas, worauf man wartet? Dann dreht das Logo."""
        if getattr(self, '_busy', False) or getattr(self, 'batch_running', False):
            return True
        schirm = getattr(self, 'lade_schirm', None)
        if schirm is not None and schirm.isVisible():
            return True
        galerie = getattr(self, 'gallery_worker', None)
        try:
            return bool(galerie is not None and galerie.isRunning())
        except RuntimeError:
            return False

    def _logo_pruefen(self):
        """Lage, Drehung und Stapelung des Logos nachziehen (alle 200 ms und
        bei Groessenaenderung). Das Logo liegt frei ueber dem Fenster auf
        seinem Platz in der Ordnerzeile; solange es sich dreht, ueber dem
        Schleier, sonst darunter wie alles andere."""
        logo = getattr(self, 'logo', None)
        if logo is None:
            return
        try:
            lage = self._logo_platz.mapTo(self, QtCore.QPoint(0, 0))
            if lage != logo.pos():
                logo.move(lage)
        except (RuntimeError, TypeError):
            pass
        arbeitet = self._arbeitet()
        if arbeitet and not logo.drehung.laeuft():
            logo.starten()
        elif not arbeitet and logo.drehung.laeuft():
            logo.anhalten()
        decken = [w for w in (getattr(self, 'lade_schirm', None),
                              getattr(getattr(self, 'abdunkler', None), 'schleier', None))
                  if w is not None]
        stapel = (logo.drehung.bewegt(),) + tuple(bool(w.isVisible()) for w in decken)
        if stapel != self._logo_stapel:
            self._logo_stapel = stapel
            logo.raise_()
            if not logo.drehung.bewegt():
                for w in decken:
                    if w.isVisible():
                        w.raise_()

    def _zeige_info(self):
        """Das Info-Fenster - mit dem Hinweis darin, wenn es einen gibt.

        Es aufzuschlagen heisst, den Hinweis gesehen zu haben: Das Logo
        hoert danach auf zu blitzen. Dauerhaft still wird es erst, wenn
        jemand den Balken darin zumacht.
        """
        neu = update_zu_melden()
        if neu and getattr(self, 'logo', None) is not None:
            self.logo.hinweis_aus()
        InfoDialog(self, self.lang, eng('label'), neu).exec_()

    def _on_update_pruefen_changed(self, an):
        """Der Schalter in den Einstellungen.

        Ausgeschaltet verschwindet auch ein schon gefundener Hinweis:
        Wer nicht erinnert werden will, soll nicht erinnert werden.
        """
        konfig_setzen('update_pruefen', bool(an))
        if not an and getattr(self, 'logo', None) is not None:
            self.logo.hinweis_aus()

    def _update_pruefen_starten(self):
        """Sieht nach, ob es etwas Neueres gibt - oder weiss es schon.

        Was beim letzten Mal herauskam, steht in der Konfiguration und
        wird sofort gezeigt. Nachgefragt wird hoechstens einmal am Tag,
        und zwar in einem eigenen Faden.
        """
        bekannt = update_zu_melden()
        if bekannt and getattr(self, 'logo', None) is not None:
            self.logo.hinweis_an()
        if not update_faellig():
            return
        faden = UpdatePruefer(self)
        faden.fertig.connect(self._update_befund)
        self._update_faden = faden
        faden.start()

    def _update_befund(self, neu):
        """Was der Faden gefunden hat: blitzen oder nichts tun."""
        self._update_faden = None
        if neu and getattr(self, 'logo', None) is not None:
            self.logo.hinweis_an()

    # Workflow-Schritte der Schrittleiste. 'load' und 'keys' sind reine
    # Hinweis-Seiten; 'smooth' und 'render' entsprechen bei RAW Pass 1 bzw.
    # Pass 2 (cmb_rawmode). Bei JPG entfaellt 'keys'.
    STEPS = ('load', 'smooth', 'keys', 'render')

    def _build_ui(self):
        self.step = 'load'
        self._kf_count = 0
        # Ladezustand hoechstens alle 150 ms anzeigen (_status_zeigen)
        self._status_neu = None
        self._status_takt = QtCore.QTimer(self)
        self._status_takt.setSingleShot(True)
        self._status_takt.timeout.connect(self._status_zeigen)
        self._last_run = None
        self._auto_step = False
        # Ergebnis des Encoder-Selbsttests je Codec-Index: True/False.
        # Einmal pro Programmlauf getestet, damit die Warteschlange nicht
        # vor jedem Auftrag erneut FFmpeg startet.
        self._codec_probe = {}
        # Ganz links ueber die volle Hoehe die Farbspur des Arbeitsablaufs,
        # rechts daneben das ganze Fenster wie bisher.
        aussen = QtWidgets.QHBoxLayout(self)
        aussen.setContentsMargins(0, 0, 0, 0)
        aussen.setSpacing(0)
        self.farbspur = FarbSpur(self)
        self.farbspur.geklickt.connect(self._go_step)
        aussen.addWidget(self.farbspur)
        inhalt = QtWidgets.QWidget()
        aussen.addWidget(inhalt, 1)
        main_layout = QtWidgets.QVBoxLayout(inhalt)
        main_layout.setSpacing(6)

        # --------------------------------------------------------------
        # Zeitraffer-Ordner
        # --------------------------------------------------------------
        # Ohne Gruppentitel: das Pfadfeld sagt selbst, was es ist, und der
        # Titel kostete eine ganze Zeile Hoehe.
        box_folder = QtWidgets.QFrame()
        box_folder.setObjectName("statuscard")
        vf = QtWidgets.QVBoxLayout(box_folder)
        vf.setContentsMargins(10, 8, 10, 8)
        vf.setSpacing(6)
        row_folder = QtWidgets.QHBoxLayout()
        self.lbl_path = QtWidgets.QLineEdit()
        self.lbl_path.setReadOnly(True)
        self.lbl_path.setPlaceholderText("Bitte Zeitraffer-Ordner wählen…")
        row_folder.addWidget(self.lbl_path, stretch=5)
        # Unterordner einbeziehen - der Schalter gehoert zum Ordner und
        # wird je Ordner gemerkt (ordner_optionen).
        self.chk_unter = QtWidgets.QCheckBox("Unterordner")
        self.chk_unter.toggled.connect(self._on_unterordner_changed)
        row_folder.addWidget(self.chk_unter)
        # Symbolknoepfe: das Bild kommt aus dem Stylesheet (_ikon_regeln),
        # der Name steht im Hinweis beim Darueberfahren.
        def ikon_knopf(name, aktion):
            k = QtWidgets.QPushButton()
            k.setObjectName(name)
            k.setProperty("ikon", True)
            k.setCursor(QtCore.Qt.PointingHandCursor)
            k.clicked.connect(aktion)
            row_folder.addWidget(k)
            return k
        btn_browse = ikon_knopf("ikon_ordner", self._browse)
        btn_refresh = ikon_knopf("ikon_neu", self._refresh_preview)
        self.btn_reset = ikon_knopf("ikon_reset", self._open_reset_dialog)
        self.btn_settings = ikon_knopf("ikon_einst", self._open_settings)
        # Platz fuer das Logo. Das Logo selbst liegt frei ueber dem Fenster
        # (siehe _logo_pruefen), damit es sich beim Arbeiten auch ueber dem
        # abgedunkelten Fenster zeigen kann.
        self._logo_platz = QtWidgets.QWidget()
        self._logo_platz.setFixedSize(LogoKnopf.GROESSE, LogoKnopf.GROESSE)
        row_folder.addWidget(self._logo_platz)
        vf.addLayout(row_folder)
        self.btn_browse = btn_browse
        self.btn_refresh = btn_refresh
        row_info = QtWidgets.QHBoxLayout()
        self.lbl_count = QtWidgets.QLabel("Kein Ordner gewählt.")
        row_info.addWidget(self.lbl_count)
        self.lbl_doppelt = QtWidgets.QLabel()
        self.lbl_doppelt.setVisible(False)
        row_info.addWidget(self.lbl_doppelt)
        self.lbl_gaps = QtWidgets.QLabel()
        self.lbl_gaps.setVisible(False)
        row_info.addWidget(self.lbl_gaps)
        self.lbl_clip = QtWidgets.QLabel()
        self.lbl_clip.setVisible(False)
        row_info.addWidget(self.lbl_clip)
        self.lbl_farbstich = QtWidgets.QLabel()
        self.lbl_farbstich.setVisible(False)
        row_info.addWidget(self.lbl_farbstich)
        row_info.addStretch()
        # Die eingestellte Engine steht immer sichtbar rechts in der
        # Infozeile - vorher nur in den Einstellungen und in der
        # Zusammenfassung ueber den Knoepfen. Ein Klick oeffnet die
        # Einstellungen.
        self.btn_engine = QtWidgets.QPushButton()
        self.btn_engine.setObjectName("enginechip")
        self.btn_engine.setCursor(QtCore.Qt.PointingHandCursor)
        self.btn_engine.clicked.connect(self._open_settings)
        row_info.addWidget(self.btn_engine)
        vf.addLayout(row_info)
        main_layout.addWidget(box_folder)

        # --------------------------------------------------------------
        # Schrittleiste: zeigt den Arbeitsablauf und schaltet die Seiten um
        # --------------------------------------------------------------
        self.schritt_karten = SchrittKarten()
        row_steps = QtWidgets.QHBoxLayout(self.schritt_karten)
        row_steps.setContentsMargins(0, 0, 0, SchrittKarten.LINIE)
        row_steps.setSpacing(4)
        self.step_group = QtWidgets.QButtonGroup(self)
        self.step_group.setExclusive(True)
        self.step_buttons = {}
        self.step_arrows = {}
        for i, key in enumerate(self.STEPS):
            if i:
                # Linie statt Pfeil: faerbt sich, sobald der Schritt davor
                # erledigt ist
                pfeil = SchrittVerbinder()
                row_steps.addWidget(pfeil)
                self.step_arrows[key] = pfeil
            b = QtWidgets.QPushButton()
            b.setObjectName("step")
            b.setIconSize(QtCore.QSize(18, 18))
            b.setProperty("schritt", key)     # fuer die Farbe je Schritt
            b.setCheckable(True)
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._go_step(k))
            self.step_group.addButton(b)
            row_steps.addWidget(b, stretch=1)
            self.step_buttons[key] = b
        main_layout.addWidget(self.schritt_karten)
        # Durchgehender Streifen in der Farbe des aktiven Schritts.
        self.step_line = QtWidgets.QFrame()
        self.step_line.setObjectName("stepline")
        self.step_line.setFixedHeight(0)
        self.step_line.setVisible(False)   # die Linie malt SchrittKarten

        # SPLITTER (Galerie links, Kurve + Schritt-Seite rechts)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setViewMode(QtWidgets.QListView.IconMode)
        self.list_widget.setResizeMode(QtWidgets.QListView.Adjust)
        self.list_widget.setMovement(QtWidgets.QListView.Static)
        self.list_widget.setSpacing(4)
        self.list_widget.viewport().installEventFilter(self)
        self.list_widget.currentRowChanged.connect(self._on_tile_selected)
        self._tile_timer = QtCore.QTimer(self)
        self._tile_timer.setSingleShot(True)
        self._tile_timer.timeout.connect(self._relayout_gallery)
        self.list_widget.setMinimumWidth(160)
        # Bildleiste bekommt eine eigene Knopfzeile; der Splitter nimmt
        # deshalb den Behaelter statt der Liste selbst.
        left_container = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left_container)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(4)
        row_gal = QtWidgets.QHBoxLayout()
        row_gal.setSpacing(4)
        self.btn_kf_filter = QtWidgets.QPushButton("★ nur Keyframes")
        self.btn_kf_filter.setCheckable(True)
        self.btn_kf_filter.toggled.connect(self._on_filter_keyframes)
        row_gal.addWidget(self.btn_kf_filter)
        self.btn_kf_edit = QtWidgets.QPushButton("Keyframe einstellen…")
        self.btn_kf_edit.clicked.connect(self._open_quick_dialog)
        self.btn_kf_edit.setEnabled(False)
        row_gal.addWidget(self.btn_kf_edit)
        self.btn_erstes = QtWidgets.QPushButton("\u23ee")
        self.btn_letztes = QtWidgets.QPushButton("\u23ed")
        for knopf, ziel in ((self.btn_erstes, 0), (self.btn_letztes, -1)):
            knopf.setObjectName("mini")
            knopf.setFixedWidth(34)
            knopf.clicked.connect(lambda _=False, z=ziel: self._springe_zu(z))
            row_gal.addWidget(knopf)
        left_layout.addLayout(row_gal)
        # Startbild / Endbild: grenzt den Arbeitsgang auf einen Teil der
        # Bilder ein.
        row_ber = QtWidgets.QHBoxLayout()
        row_ber.setSpacing(4)
        self.btn_start_hier = QtWidgets.QPushButton("\u21e4 Startbild")
        self.btn_start_hier.clicked.connect(lambda _=False: self._setze_bereich('start'))
        row_ber.addWidget(self.btn_start_hier)
        self.btn_ende_hier = QtWidgets.QPushButton("Endbild \u21e5")
        self.btn_ende_hier.clicked.connect(lambda _=False: self._setze_bereich('ende'))
        row_ber.addWidget(self.btn_ende_hier)
        left_layout.addLayout(row_ber)
        self.lbl_bereich = QtWidgets.QLabel("")
        self.lbl_bereich.setObjectName("hint")
        self.lbl_bereich.setVisible(False)
        left_layout.addWidget(self.lbl_bereich)
        self._bereich = (None, None)
        self._nacht_staemme = set()   # Dateistaemme, die als Nacht wegfallen
        self._optionen_laden = False  # beim Einlesen nichts zurueckschreiben
        left_layout.addWidget(self.list_widget)
        self.splitter.addWidget(left_container)
        right_container = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.graph = pg.PlotWidget(title='<span style="color: #ffaa00;">Live-Deflicker-Graph ● (Warte auf Ordner)</span>')
        # Das Gitter ordnet, es soll nicht mitreden: deutlich blasser
        # als die Kurven, die darueber liegen.
        self.graph.showGrid(x=True, y=True, alpha=0.18)
        # Ohne Rand liegt eine Marke bei Bild 0 genau auf der Achse und
        # wird von ihr verdeckt.
        try:
            self.graph.getViewBox().setDefaultPadding(0.02)
        except (AttributeError, TypeError):
            pass
        self.graph.setMaximumHeight(190)
        self.graph.setMinimumHeight(100)
        # Vier Linien statt zwei, und die Reihenfolge ist die Tiefe:
        # Unter der duennen Messkurve liegt dieselbe Kurve noch einmal,
        # breit und durchscheinend - das Flackern wird so zur Wolke, deren
        # Dicke man auf einen Blick sieht. Unter der Zielkurve liegt
        # derselbe Verlauf als weicher Schein, damit sie sich aus der
        # Wolke heraushebt, ohne dicker gezeichnet zu sein.
        self.plot_band = self.graph.plot(pen=stift(blass('#a8b0bb', 0.16), 11))
        self.plot_raw = self.graph.plot(pen=stift('#555', 1), symbol='o',
                                        symbolSize=4, symbolBrush='#777',
                                        name="Original")
        self.plot_raw.sigPointsClicked.connect(self._on_graph_clicked)
        self.plot_schein = self.graph.plot(pen=stift(blass('#ffaa00', 0.13), 7))
        self.plot_smooth = self.graph.plot(pen=stift('#ffaa00', 2),
                                           name="Zielkurve")
        # Bei langen Sequenzen nur noch jeden sichtbaren Pixel zeichnen.
        # 'peak' behaelt dabei die Ausschlaege - ein einzelner Ausreisser
        # darf beim Ausduennen nicht verschwinden, der ist ja der
        # interessante Teil.
        for kurve in (self.plot_raw, self.plot_smooth):
            try:
                kurve.setDownsampling(auto=True, method='peak')
                kurve.setClipToView(True)
            except (AttributeError, TypeError):
                pass
        self.plot_wb = None
        self.extra_plots = {}
        try:
            p1 = self.graph.plotItem
            self.vb_wb = pg.ViewBox()
            p1.showAxis('right')
            p1.scene().addItem(self.vb_wb)
            p1.getAxis('right').linkToView(self.vb_wb)
            p1.getAxis('right').setLabel('EV / Anteil', color='#aaaaaa')
            self.vb_wb.setXLink(p1)
            self.plot_wb = pg.PlotCurveItem(pen=stift('#00d0ff', 2))
            self.vb_wb.addItem(self.plot_wb)
            for name in ('ev', 'interval', 'clip', 'residual', 'sun'):
                k = pg.PlotCurveItem(pen=stift('#888888', 2))
                self.vb_wb.addItem(k)
                self.extra_plots[name] = k
            self.extra_plots['wb'] = self.plot_wb

            def _sync_wb():
                self.vb_wb.setGeometry(p1.vb.sceneBoundingRect())
                self.vb_wb.linkedViewChanged(p1.vb, self.vb_wb.XAxis)
            p1.vb.sigResized.connect(_sync_wb)
            _sync_wb()
        except Exception:
            self.plot_wb = None
            self.vb_wb = None
        # Nacht entfernen: Szenenhelligkeit auf der rechten Achse, die
        # Grenze als verschiebbare waagrechte Linie, die Nacht grau hinterlegt.
        self.plot_szene = None
        self.nacht_linie = None
        self._nacht_baender = []
        if getattr(self, 'vb_wb', None) is not None:
            try:
                self.plot_szene = pg.PlotCurveItem(pen=stift('#9a8cff', 2))
                self.vb_wb.addItem(self.plot_szene)
                self.nacht_linie = pg.InfiniteLine(
                    pos=NACHT_STANDARD, angle=0, movable=True,
                    pen=stift('#9a8cff', 2, QtCore.Qt.DashLine),
                    label="Nacht", labelOpts={'position': 0.04, 'color': '#9a8cff',
                                              'fill': (0, 0, 0, 0), 'movable': False})
                self.nacht_linie.setVisible(False)
                self.nacht_linie.sigPositionChangeFinished.connect(self._nacht_linie_gezogen)
                self.vb_wb.addItem(self.nacht_linie)
            except Exception:
                self.plot_szene = None
                self.nacht_linie = None
        self.kf_marker = []
        # Senkrechte Linie am in der Bildleiste gewaehlten Bild
        self.sel_marker = pg.InfiniteLine(pos=0, angle=90, pen=stift('#4a9eff', 2))
        self.sel_marker.setZValue(5)
        self.sel_marker.setVisible(False)
        self.graph.addItem(self.sel_marker)
        # Aufgehellter Streifen ueber den Bildern, die links in der
        # Bildleiste gerade zu sehen sind. Er wandert beim Rollen mit.
        self.sicht_band = None
        try:
            self.sicht_band = pg.LinearRegionItem(values=(0, 1), movable=False)
            self.sicht_band.setZValue(-20)        # hinter allen Kurven
            self.sicht_band.setVisible(False)
            # ignoreBounds: der Streifen darf die Achsen nicht verschieben
            self.graph.addItem(self.sicht_band, ignoreBounds=True)
        except Exception:
            self.sicht_band = None
        self._band_timer = QtCore.QTimer(self)
        self._band_timer.setSingleShot(True)
        self._band_timer.setInterval(30)
        self._band_timer.timeout.connect(self._update_sicht_band)
        try:
            self.list_widget.verticalScrollBar().valueChanged.connect(
                self._gallerie_einrasten)
            self.list_widget.verticalScrollBar().valueChanged.connect(
                lambda _v=0: self._band_timer.start())
            # Bilder der sichtbaren Kacheln nachladen, entfernte freigeben -
            # nicht bei jedem Rollschritt, sondern wenn es kurz ruhig ist.
            self._fenster_timer = QtCore.QTimer(self)
            self._fenster_timer.setSingleShot(True)
            self._fenster_timer.setInterval(80)
            self._fenster_timer.timeout.connect(self._kachel_fenster)
            self.list_widget.verticalScrollBar().valueChanged.connect(
                lambda _v=0: self._fenster_timer.start())
            self.list_widget.horizontalScrollBar().valueChanged.connect(
                lambda _v=0: self._fenster_timer.start())
        except Exception:
            pass
        # Muss laufen, darf also nicht in einem try stecken.
        self._muell_einsammeln()
        # Klick irgendwo ins Diagramm waehlt das Bild an dieser Stelle.
        # Bisher hing das an den Punktsymbolen der Messkurve - und die
        # gibt es bei langen Sequenzen nicht mehr.
        try:
            self.graph.scene().sigMouseClicked.connect(self._on_graph_scene_clicked)
        except Exception:
            pass
        right_layout.addWidget(self.graph)
        row_curves = QtWidgets.QHBoxLayout()
        row_curves.setContentsMargins(4, 0, 4, 0)
        # Legende der drei festen Kurven; Farben setzt _apply_theme()
        self.lbl_legend = QtWidgets.QLabel()
        self.lbl_legend.setTextFormat(QtCore.Qt.RichText)
        row_curves.addWidget(self.lbl_legend)
        row_curves.addSpacing(14)
        self.lbl_more_curves = QtWidgets.QLabel("Weitere Kurven:")
        self.lbl_more_curves.setObjectName("hint")
        row_curves.addWidget(self.lbl_more_curves)
        self.curve_toggles = {}
        for name, text, an in (('wb', "Weißabgleich", True),
                               ('ev', "Belichtung (EXIF)", False),
                               ('interval', "Intervall", False),
                               ('clip', "Clipping", False),
                               ('residual', "Restflackern", False),
                               ('sun', "Sonnenstand", False)):
            cb = QtWidgets.QCheckBox(text)
            cb.setChecked(an)
            cb.toggled.connect(self._draw_extra_curves)
            row_curves.addWidget(cb)
            self.curve_toggles[name] = cb
        row_curves.addStretch()
        right_layout.addLayout(row_curves)

        # Eine Seite je Workflow-Schritt
        self.pages = QtWidgets.QStackedWidget()
        self.step_hints = {}

        def _seite(key):
            host = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(host)
            lay.setContentsMargins(6, 6, 6, 6)
            hinweis = QtWidgets.QLabel()
            hinweis.setObjectName("hint")
            hinweis.setWordWrap(True)
            lay.addWidget(hinweis)
            self.step_hints[key] = hinweis
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            scroll.setWidget(host)
            self.pages.addWidget(scroll)
            return lay

        load_col = _seite('load')
        smooth_col = _seite('smooth')
        keys_col = _seite('keys')
        render_col = _seite('render')

        # --------------------------------------------------------------
        # Schritt "Bilder laden": Format und Aufnahmeort
        # --------------------------------------------------------------
        box_fmt = QtWidgets.QGroupBox("Format")
        gf = QtWidgets.QGridLayout(box_fmt)
        self.rb_jpg = QtWidgets.QRadioButton("JPG (Direkt-Workflow)")
        self.rb_raw = QtWidgets.QRadioButton("NEF / RAW (RAW-Workflow)")
        self.rb_jpg.setChecked(True)
        self.rb_jpg.toggled.connect(self._on_format_changed)
        gf.addWidget(self.rb_jpg, 0, 0, 1, 2)
        gf.addWidget(self.rb_raw, 1, 0, 1, 2)
        load_col.addWidget(box_fmt)
        # Pass 1 / Pass 2 waehlt jetzt die Schrittleiste. Die Auswahlliste
        # bleibt unsichtbar bestehen, weil Einstellungen, Warteschlange und
        # _collect_params() weiterhin ihren Index lesen.
        self.cmb_rawmode = QtWidgets.QComboBox(self)
        self.cmb_rawmode.addItems(["Pass 1 – Anti-Flacker", "Pass 2 – Rendern"])
        self.cmb_rawmode.currentIndexChanged.connect(self._update_visibility)
        self.cmb_rawmode.hide()

        self.box_sun = QtWidgets.QGroupBox("Aufnahmeort für die Sonnenstand-Kurve (optional)")
        gs = QtWidgets.QGridLayout(self.box_sun)
        gs.addWidget(QtWidgets.QLabel("Breitengrad:"), 0, 0)
        self.txt_lat = QtWidgets.QLineEdit()
        self.txt_lat.setPlaceholderText("52.5")
        self.txt_lat.setMaximumWidth(140)
        gs.addWidget(self.txt_lat, 0, 1)
        gs.addWidget(QtWidgets.QLabel("Längengrad:"), 0, 2)
        self.txt_lon = QtWidgets.QLineEdit()
        self.txt_lon.setPlaceholderText("13.4")
        self.txt_lon.setMaximumWidth(140)
        gs.addWidget(self.txt_lon, 0, 3)
        gs.addWidget(QtWidgets.QLabel("Zeitzone (UTC+):"), 0, 4)
        self.txt_utc = QtWidgets.QLineEdit("0")
        self.txt_utc.setPlaceholderText("2")
        self.txt_utc.setMaximumWidth(70)
        gs.addWidget(self.txt_utc, 0, 5)
        self.btn_gps_from_exif = QtWidgets.QPushButton("GPS aus Bild")
        self.btn_gps_from_exif.clicked.connect(lambda: self._gps_from_exif())
        gs.addWidget(self.btn_gps_from_exif, 0, 6)
        gs.setColumnStretch(7, 1)
        for w in (self.txt_lat, self.txt_lon, self.txt_utc):
            w.editingFinished.connect(self._recompute_sun_curve)
        load_col.addWidget(self.box_sun)
        load_col.addStretch()

        # --------------------------------------------------------------
        # Schritt "Helligkeit glaetten": Deflicker
        # --------------------------------------------------------------
        # Grundschalter: ohne Haken baut Purelapse den Zeitraffer, ohne die
        # Helligkeit anzufassen - Bewegung, Telemetrie und Effekte bleiben.
        self.chk_entflackern = QtWidgets.QCheckBox("Entflackern")
        self.chk_entflackern.setChecked(True)
        self.chk_entflackern.setObjectName("entflackern")
        self.chk_entflackern.toggled.connect(self._on_entflackern_changed)
        smooth_col.addWidget(self.chk_entflackern)
        self.box_deflicker = QtWidgets.QGroupBox("Helligkeit und Deflicker")
        gd = QtWidgets.QGridLayout(self.box_deflicker)
        gd.addWidget(QtWidgets.QLabel("Lichtverlauf:"), 0, 0)
        self.cmb_scene = QtWidgets.QComboBox()
        self.cmb_scene.addItems(["Sonnenaufgang (heller werdend)", "Sonnenuntergang (dunkler werdend)", "Gleichbleibend"])
        self.cmb_scene.setCurrentIndex(2)
        self.cmb_scene.currentIndexChanged.connect(self._redraw_graph)
        gd.addWidget(self.cmb_scene, 0, 1, 1, 2)
        gd.addWidget(QtWidgets.QLabel("Deflicker-Stärke:"), 1, 0)
        self.slider_smooth = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider_smooth.setRange(1, 100)
        self.slider_smooth.setValue(50)
        self.lbl_smooth_val = QtWidgets.QLabel("50%")
        self.lbl_smooth_val.setMinimumWidth(150)
        self.slider_smooth.valueChanged.connect(self._on_smooth_changed)
        gd.addWidget(self.slider_smooth, 1, 1)
        gd.addWidget(self.lbl_smooth_val, 1, 2)
        gd.addWidget(QtWidgets.QLabel("Belichtung (EV):"), 2, 0)
        self.slider_ev = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider_ev.setRange(-30, 30)
        self.slider_ev.setValue(0)
        self.lbl_ev_val = QtWidgets.QLabel("0.0 EV")
        self.slider_ev.valueChanged.connect(self._on_ev_changed)
        gd.addWidget(self.slider_ev, 2, 1)
        gd.addWidget(self.lbl_ev_val, 2, 2)
        self.btn_roi = QtWidgets.QPushButton(" [+] Messbereich (ROI) festlegen")
        self.btn_roi.clicked.connect(self._select_roi)
        gd.addWidget(self.btn_roi, 3, 0, 1, 3)
        smooth_col.addWidget(self.box_deflicker)

        # Nacht entfernen: zu dunkle Bilder kommen nicht ins Video
        self.box_nacht = QtWidgets.QGroupBox("Nacht entfernen")
        gn = QtWidgets.QGridLayout(self.box_nacht)
        self.chk_nacht = QtWidgets.QCheckBox("Zu dunkle Bilder auslassen")
        self.chk_nacht.toggled.connect(self._on_nacht_changed)
        gn.addWidget(self.chk_nacht, 0, 0, 1, 3)
        gn.addWidget(QtWidgets.QLabel("Dunkler als:"), 1, 0)
        self.slider_nacht = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider_nacht.setRange(int(NACHT_BEREICH[0] * 10), int(NACHT_BEREICH[1] * 10))
        self.slider_nacht.setSingleStep(5)
        self.slider_nacht.setPageStep(10)
        self.slider_nacht.setValue(int(NACHT_STANDARD * 10))
        self.slider_nacht.valueChanged.connect(self._on_nacht_changed)
        gn.addWidget(self.slider_nacht, 1, 1)
        self.lbl_nacht_val = QtWidgets.QLabel()
        self.lbl_nacht_val.setMinimumWidth(150)
        gn.addWidget(self.lbl_nacht_val, 1, 2)
        self.lbl_nacht_info = QtWidgets.QLabel()
        self.lbl_nacht_info.setObjectName("hint")
        self.lbl_nacht_info.setWordWrap(True)
        gn.addWidget(self.lbl_nacht_info, 2, 0, 1, 3)
        for w in (self.slider_nacht, self.lbl_nacht_val):
            w.setEnabled(False)
        smooth_col.addWidget(self.box_nacht)
        smooth_col.addStretch()

        # --------------------------------------------------------------
        # Schritt "Keyframes bearbeiten" (nur RAW): Hinweis und Zaehler
        # --------------------------------------------------------------
        self.box_keys = QtWidgets.QGroupBox("Keyframes")
        gk = QtWidgets.QVBoxLayout(self.box_keys)
        self.lbl_keys_status = QtWidgets.QLabel()
        self.lbl_keys_status.setWordWrap(True)
        gk.addWidget(self.lbl_keys_status)
        # Masken zwischen den Keyframes fuehren (gerade oder im Bogen)
        row_masken = QtWidgets.QHBoxLayout()
        self.lbl_masken_titel = QtWidgets.QLabel("Masken zwischen Keyframes:")
        self.cmb_masken = QtWidgets.QComboBox()
        self.cmb_masken.addItems(["Nicht führen", "Gerade führen (ab 2 Keyframes)",
                                  "Im Bogen führen (ab 3 Keyframes)"])
        self.cmb_masken.currentIndexChanged.connect(self._on_masken_changed)
        row_masken.addWidget(self.lbl_masken_titel)
        row_masken.addWidget(self.cmb_masken, 1)
        self.btn_maskenbahn = QtWidgets.QPushButton("Maskenbahn ansehen…")
        self.btn_maskenbahn.clicked.connect(self._maskenbahn_ansehen)
        row_masken.addWidget(self.btn_maskenbahn)
        gk.addLayout(row_masken)
        self.lbl_masken = QtWidgets.QLabel()
        self.lbl_masken.setWordWrap(True)
        self.lbl_masken.setVisible(False)
        gk.addWidget(self.lbl_masken)
        # Star Trails (gesetzt in "Keyframe einstellen…")
        self.lbl_sternspuren = QtWidgets.QLabel()
        self.lbl_sternspuren.setWordWrap(True)
        self.lbl_sternspuren.setVisible(False)
        gk.addWidget(self.lbl_sternspuren)
        row_keys = QtWidgets.QHBoxLayout()
        self.btn_keys_refresh = QtWidgets.QPushButton(" Bilder neu einlesen")
        self.btn_keys_refresh.clicked.connect(self._refresh_preview)
        row_keys.addWidget(self.btn_keys_refresh)
        row_keys.addStretch()
        gk.addLayout(row_keys)
        keys_col.addWidget(self.box_keys)
        keys_col.addStretch()

        # --------------------------------------------------------------
        # Schritt "Video rendern": Video, Bild und Effekte, Speicherort
        # --------------------------------------------------------------
        row_out = QtWidgets.QHBoxLayout()
        self.box_video = QtWidgets.QGroupBox("Video")
        gv = QtWidgets.QGridLayout(self.box_video)
        self.chk_video = QtWidgets.QCheckBox("Video erstellen")
        self.chk_video.setChecked(True)
        self.chk_video.toggled.connect(self._update_visibility)
        gv.addWidget(self.chk_video, 0, 0, 1, 2)
        gv.addWidget(QtWidgets.QLabel("Framerate (fps):"), 1, 0)
        self.cmb_fps = QtWidgets.QComboBox()
        self.cmb_fps.addItems(["23.976", "24", "25", "29.97", "30", "50", "59.94", "60", "120"])
        self.cmb_fps.setCurrentText("25")
        self.cmb_fps.currentIndexChanged.connect(self._update_filesize_estimate)
        gv.addWidget(self.cmb_fps, 1, 1)
        gv.addWidget(QtWidgets.QLabel("16:9-Auflösung:"), 2, 0)
        self.cmb_res = QtWidgets.QComboBox()
        self.cmb_res.addItems(["720p (HD Ready)", "1080p (FHD)", "1440p (2.5K)", "2160p (4K)", "4320p (8K)"])
        self.cmb_res.setCurrentIndex(3)
        self.cmb_res.currentIndexChanged.connect(self._update_filesize_estimate)
        gv.addWidget(self.cmb_res, 2, 1)
        gv.addWidget(QtWidgets.QLabel("Video-Codec:"), 3, 0)
        self.cmb_codec = QtWidgets.QComboBox()
        self.cmb_codec.addItems([c['label'] for c in VIDEO_CODECS])
        # Die Liste bleibt vollstaendig - gespeicherte Einstellungen und
        # Auftraege merken sich den Index. Was es auf diesem System nicht
        # gibt, ist gesperrt statt entfernt.
        for i, c in enumerate(VIDEO_CODECS):
            if not codec_verfuegbar(c):
                try:
                    self.cmb_codec.model().item(i).setEnabled(False)
                except AttributeError:
                    pass
        self.cmb_codec.currentIndexChanged.connect(self._update_filesize_estimate)
        self.cmb_codec.currentIndexChanged.connect(self._on_codec_changed)
        gv.addWidget(self.cmb_codec, 3, 1)
        gv.addWidget(QtWidgets.QLabel("Render-Qualität:"), 4, 0)
        self.cmb_quality = QtWidgets.QComboBox()
        self.cmb_quality.addItems(["Visuell Verlustfrei (CRF 16)", "Hoch (CRF 20) (empfohlen)", "Standard (CRF 23)", "Niedrig (CRF 28)"])
        self.cmb_quality.setCurrentIndex(1)
        self.cmb_quality.currentIndexChanged.connect(self._update_filesize_estimate)
        gv.addWidget(self.cmb_quality, 4, 1)
        gv.addWidget(QtWidgets.QLabel("Ein-/Ausblenden:"), 5, 0)
        self.cmb_fade = QtWidgets.QComboBox()
        self.cmb_fade.addItems(["Aus", "0,5 Sekunden", "1 Sekunde", "2 Sekunden", "3 Sekunden"])
        gv.addWidget(self.cmb_fade, 5, 1)
        # 16 Bit gehoert zum Rendern: hier sieht man ihn, wenn man das Video
        # einstellt - und vergisst nicht, dass er noch an ist.
        self.chk_tiff16 = QtWidgets.QCheckBox("16-Bit-Zwischenbilder (TIFF)")
        self.chk_tiff16.toggled.connect(self._tiff16_hinweis)
        gv.addWidget(self.chk_tiff16, 6, 0, 1, 2)
        self.lbl_tiff16 = QtWidgets.QLabel("")
        self.lbl_tiff16.setWordWrap(True)
        gv.addWidget(self.lbl_tiff16, 7, 0, 1, 2)
        # Zusaetzlich eine kleine Fassung fuers Telefon - dieselbe Laenge,
        # hoechstens 1080p und 30 Bilder je Sekunde.
        self.chk_telefon = QtWidgets.QCheckBox("Zusätzlich fürs Telefon (1080p, 30 fps)")
        self.chk_telefon.toggled.connect(self._telegram_video_pruefen)
        gv.addWidget(self.chk_telefon, 8, 0, 1, 2)
        # Eingerueckt darunter: dieselbe Fassung gleich aufs Telefon.
        zeile_tgv = QtWidgets.QHBoxLayout()
        zeile_tgv.addSpacing(22)
        self.chk_telegram_video = QtWidgets.QCheckBox(
            "… und direkt an Telegram schicken")
        zeile_tgv.addWidget(self.chk_telegram_video)
        zeile_tgv.addStretch()
        gv.addLayout(zeile_tgv, 9, 0, 1, 2)
        self.lbl_size_est = QtWidgets.QLabel("Geschätzte Dateigröße: -- MB")
        gv.addWidget(self.lbl_size_est, 10, 0, 1, 2)
        gv.setRowStretch(11, 1)
        # Beide Gruppen dieser Zeile im selben Raster: Beschriftung links
        # in fester Breite, das Bedienelement fuellt den Rest.
        for gitter in (gv,):
            gitter.setColumnMinimumWidth(0, 130)
            gitter.setColumnStretch(1, 1)
            gitter.setHorizontalSpacing(12)
            gitter.setVerticalSpacing(8)
        row_out.addWidget(self.box_video, stretch=1)
        self.box_effects = QtWidgets.QGroupBox("Bild und Effekte")
        ge = QtWidgets.QGridLayout(self.box_effects)
        ge.setColumnMinimumWidth(0, 130)
        ge.setColumnStretch(1, 1)
        ge.setHorizontalSpacing(12)
        ge.setVerticalSpacing(8)
        # Oben die beiden Einstellungen mit Beschriftung, wie in der
        # Gruppe "Video" daneben ...
        ge.addWidget(QtWidgets.QLabel("Motion Blur:"), 0, 0)
        self.cmb_blur = QtWidgets.QComboBox()
        self.cmb_blur.addItems([b[0] for b in self.blur_options])
        ge.addWidget(self.cmb_blur, 0, 1)
        ge.addWidget(QtWidgets.QLabel("Bildausschnitt:"), 1, 0)
        zeile_cam = QtWidgets.QHBoxLayout()
        zeile_cam.setSpacing(10)
        self.btn_cam_path = QtWidgets.QPushButton(" 16:9 Kamerafahrt / Crop \u2026")
        self.btn_cam_path.clicked.connect(self._open_camera_path_dialog)
        zeile_cam.addWidget(self.btn_cam_path, 1)
        # Der Zustand als kleines Schild neben dem Knopf statt als lose
        # farbige Schrift.
        self.lbl_cam_status = QtWidgets.QLabel("Standard (Mitte)")
        self.lbl_cam_status.setObjectName("badge")
        self.lbl_cam_status.setFixedHeight(20)
        zeile_cam.addWidget(self.lbl_cam_status, 0, QtCore.Qt.AlignVCenter)
        ge.addLayout(zeile_cam, 1, 1)
        ge.addWidget(QtWidgets.QLabel("Hyperlapse:"), 2, 0)
        zeile_hyper = QtWidgets.QHBoxLayout()
        zeile_hyper.setSpacing(10)
        self.btn_hyper = QtWidgets.QPushButton(" Ankerpunkt festlegen \u2026")
        self.btn_hyper.clicked.connect(self._open_hyperlapse_dialog)
        zeile_hyper.addWidget(self.btn_hyper, 1)
        self.lbl_hyper_status = QtWidgets.QLabel("Aus")
        self.lbl_hyper_status.setObjectName("badge")
        self.lbl_hyper_status.setFixedHeight(20)
        zeile_hyper.addWidget(self.lbl_hyper_status, 0, QtCore.Qt.AlignVCenter)
        ge.addLayout(zeile_hyper, 2, 1)
        trenner = QtWidgets.QFrame()
        trenner.setObjectName("trenner")
        ge.addWidget(trenner, 3, 0, 1, 2)
        # ... darunter die Schalter in zwei gleich breiten Spalten. Links,
        # was das Bild veraendert, rechts, was den Ablauf betrifft.
        # "Denoise" gibt es nur fuer JPG und steht deshalb zuletzt: ist es
        # ausgeblendet, bleibt keine Luecke.
        g_schalter = QtWidgets.QGridLayout()
        g_schalter.setHorizontalSpacing(12)
        g_schalter.setVerticalSpacing(8)
        g_schalter.setColumnStretch(0, 1)
        g_schalter.setColumnStretch(1, 1)
        self.chk_stab = QtWidgets.QCheckBox("Optische Stabilisierung")
        g_schalter.addWidget(self.chk_stab, 0, 0)
        self.chk_reverse = QtWidgets.QCheckBox("Rückwärts rendern")
        g_schalter.addWidget(self.chk_reverse, 0, 1)
        self.chk_hotpix = QtWidgets.QCheckBox("Tote / heiße Pixel entfernen")
        g_schalter.addWidget(self.chk_hotpix, 1, 0)
        self.chk_astro = QtWidgets.QCheckBox("Astro-Clean (Satelliten entfernen)")
        g_schalter.addWidget(self.chk_astro, 1, 1)
        self.chk_tel = QtWidgets.QCheckBox("Telemetrie-Overlay")
        g_schalter.addWidget(self.chk_tel, 2, 0)
        self.chk_denoise = QtWidgets.QCheckBox("Denoise")
        self.chk_denoise.setChecked(True)
        g_schalter.addWidget(self.chk_denoise, 2, 1)
        ge.addLayout(g_schalter, 4, 0, 1, 2)
        ge.setRowStretch(5, 1)
        self.spalte_rechts = QtWidgets.QVBoxLayout()
        self.spalte_rechts.setSpacing(row_out.spacing() if row_out.spacing() >= 0 else 6)
        self.spalte_rechts.addWidget(self.box_effects, stretch=1)
        row_out.addLayout(self.spalte_rechts, stretch=1)
        render_col.addLayout(row_out)

        self.box_export = QtWidgets.QGroupBox("Speicherort und Dateinamen")
        gexp = QtWidgets.QGridLayout(self.box_export)
        gexp.addWidget(QtWidgets.QLabel("Speichern in:"), 0, 0)
        self.cmb_export_dir = QtWidgets.QComboBox()
        self.cmb_export_dir.addItems(["1. Purelapse-Ordner im Bilderordner (empfohlen)", "2. Übergeordneter Ordner", "3. Programmverzeichnis (purelapse)", "4. Eigener Ordner wählen..."])
        self.cmb_export_dir.currentIndexChanged.connect(self._on_export_dir_changed)
        gexp.addWidget(self.cmb_export_dir, 0, 1)
        self.btn_custom_dir = QtWidgets.QPushButton("...")
        self.btn_custom_dir.setVisible(False)
        self.btn_custom_dir.setMaximumWidth(40)
        self.btn_custom_dir.clicked.connect(self._choose_custom_dir)
        gexp.addWidget(self.btn_custom_dir, 0, 2)
        gexp.addWidget(QtWidgets.QLabel("Wenn Datei existiert:"), 1, 0)
        self.cmb_versioning = QtWidgets.QComboBox()
        self.cmb_versioning.addItems(["Neue Version anlegen (_v1, _v2) (empfohlen)", "Datei überschreiben"])
        gexp.addWidget(self.cmb_versioning, 1, 1, 1, 2)
        gexp.setColumnMinimumWidth(0, 130)
        gexp.setColumnStretch(1, 1)
        gexp.setHorizontalSpacing(12)
        gexp.setVerticalSpacing(8)
        # Rechte Spalte: "Bild und Effekte" ist kuerzer als "Video"
        # daneben; der Speicherort fuellt die Luecke darunter. Bisher stand
        # er in einer eigenen Zeile, und auf einem Bildschirm mit 1080
        # Zeilen musste man zum Ende der Seite rollen.
        self.spalte_rechts.addWidget(self.box_export)
        render_col.addStretch()

        right_layout.addWidget(self.pages)
        self.splitter.addWidget(right_container)
        self.splitter.setSizes([250, 900])
        # Der waagerechte Teiler (Bildleiste | Seiten) steckt in einem
        # senkrechten: Darunter liegen Aktionen, Status und Protokoll als
        # ein Block, dessen Hoehe man am Griff ziehen kann. Vorher nahm
        # das Protokoll genau die Hoehe der Statuskarte daneben - fuer
        # eine lange Fehlermeldung zu wenig, und mehr ging nicht.
        self.teiler_hoch = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.teiler_hoch.setObjectName("hochteiler")
        self.teiler_hoch.setChildrenCollapsible(False)
        self.teiler_hoch.setHandleWidth(8)
        oben_w = QtWidgets.QWidget()
        l_oben = QtWidgets.QVBoxLayout(oben_w)
        l_oben.setContentsMargins(0, 0, 0, 0)
        l_oben.addWidget(self.splitter)
        self.teiler_hoch.addWidget(oben_w)
        self.unten_w = QtWidgets.QWidget()
        self.l_unten = QtWidgets.QVBoxLayout(self.unten_w)
        self.l_unten.setContentsMargins(0, 0, 0, 0)
        self.l_unten.setSpacing(6)
        self.teiler_hoch.addWidget(self.unten_w)
        self.teiler_hoch.setStretchFactor(0, 1)
        self.teiler_hoch.setStretchFactor(1, 0)
        main_layout.addWidget(self.teiler_hoch)

        # --------------------------------------------------------------
        # Einstellungen (eigenes Fenster): Darstellung, Engine und Leistung
        # --------------------------------------------------------------
        self.dlg_settings = QtWidgets.QDialog(self)
        self.dlg_settings.setMinimumWidth(620)
        vset = QtWidgets.QVBoxLayout(self.dlg_settings)
        self.box_look = QtWidgets.QGroupBox("Darstellung")
        gl = QtWidgets.QGridLayout(self.box_look)
        self.lbl_theme = QtWidgets.QLabel("Design:")
        gl.addWidget(self.lbl_theme, 0, 0)
        self.cmb_theme = QtWidgets.QComboBox()
        self.cmb_theme.addItems(["Dunkel", "Hell"])
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        gl.addWidget(self.cmb_theme, 0, 1)
        self.lbl_lang = QtWidgets.QLabel("Sprache:")
        gl.addWidget(self.lbl_lang, 0, 2)
        self.cmb_lang = QtWidgets.QComboBox()
        self.cmb_lang.addItems(["Deutsch", "English"])
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_changed)
        gl.addWidget(self.cmb_lang, 0, 3)
        # Nach einer neueren Fassung sehen. Das geht uebers Netz, und
        # deshalb steht hier ein Schalter: Wer nicht will, dass
        # Purelapse von sich aus irgendwo anfragt, schaltet es ab.
        # Gefragt wird ohnehin nur bei GitHub, hoechstens einmal am Tag
        # und ohne irgendetwas mitzuteilen.
        self.chk_update = QtWidgets.QCheckBox(
            "Beim Start nach einer neueren Version sehen")
        self.chk_update.setChecked(bool(konfig_lesen('update_pruefen',
                                                     standard=True)))
        self.chk_update.toggled.connect(self._on_update_pruefen_changed)
        gl.addWidget(self.chk_update, 1, 0, 1, 4)
        gl.setColumnStretch(1, 1)
        gl.setColumnStretch(3, 1)
        vset.addWidget(self.box_look)

        self.box_perf = QtWidgets.QGroupBox("Engine und Leistung")
        gperf = QtWidgets.QGridLayout(self.box_perf)
        gperf.addWidget(QtWidgets.QLabel("Entwicklungs-Engine:"), 0, 0)
        self.cmb_engine = QtWidgets.QComboBox()
        # Reihenfolge = ENGINE_REIHE. Gespeichert wird die Stelle in der
        # Liste - neue Engines deshalb nur hinten anfuegen.
        self.cmb_engine.addItems([ENGINES[k]['label'] + (" (XMP)" if k == 'lr' else "")
                                  for k in ENGINE_REIHE])
        self.cmb_engine.currentIndexChanged.connect(self._on_engine_changed)
        gperf.addWidget(self.cmb_engine, 0, 1, 1, 2)
        self.lbl_art_path = QtWidgets.QLabel("ART-Programm:")
        gperf.addWidget(self.lbl_art_path, 1, 0)
        self.txt_art_path = QtWidgets.QLineEdit()
        self.txt_art_path.setReadOnly(True)
        self.txt_art_path.setText(get_art_path())
        gperf.addWidget(self.txt_art_path, 1, 1)
        self.btn_art_browse = QtWidgets.QPushButton("...")
        self.btn_art_browse.setMaximumWidth(40)
        self.btn_art_browse.clicked.connect(self._browse_art_cli)
        gperf.addWidget(self.btn_art_browse, 1, 2)
        # Basisprofil-Zeile - bei Darktable nicht relevant, wird von
        # _on_engine_changed() ein-/ausgeblendet (siehe Block 7).
        self.lbl_arp_tpl = QtWidgets.QLabel("ART-Basisprofil:")
        gperf.addWidget(self.lbl_arp_tpl, 2, 0)
        self.txt_arp_template = QtWidgets.QLineEdit()
        self.txt_arp_template.setReadOnly(True)
        self.txt_arp_template.setText(get_arp_template_path())
        self.txt_arp_template.setPlaceholderText("wird im Bilderordner gesucht")
        gperf.addWidget(self.txt_arp_template, 2, 1)
        self.btn_arp_browse = QtWidgets.QPushButton("...")
        self.btn_arp_browse.setMaximumWidth(40)
        self.btn_arp_browse.clicked.connect(self._browse_arp_template)
        gperf.addWidget(self.btn_arp_browse, 2, 2)
        # Hinweiszeile, die nur bei Darktable sichtbar ist.
        self.lbl_dt_note = QtWidgets.QLabel(DT_HINWEIS_KURZ['de'])
        self.lbl_dt_note.setWordWrap(True)
        self.lbl_dt_note.setVisible(False)
        gperf.addWidget(self.lbl_dt_note, 2, 0, 1, 3)
        gperf.addWidget(QtWidgets.QLabel("Nachkalibrierung:"), 3, 0)
        self.cmb_calib = QtWidgets.QComboBox()
        self.cmb_calib.addItems(["Aus (1 Lauf)", "1 Durchgang (2 Läufe) (empfohlen)",
                                 "2 Durchgänge (3 Läufe)", "3 Durchgänge (4 Läufe)"])
        self.cmb_calib.setCurrentIndex(1)
        self.cmb_calib.setToolTip(
            "Purelapse misst nach dem Entwickeln das Ergebnis und schreibt die\n"
            "verbleibende Abweichung in die Sidecars zurück, dann wird erneut entwickelt.\n"
            "Das gleicht Unterschiede zwischen der Analyse und dem Rendering aus.\n"
            "Wird abgebrochen, sobald das Restflackern unter 0.008 EV liegt.")
        gperf.addWidget(self.cmb_calib, 3, 1, 1, 2)
        gperf.addWidget(QtWidgets.QLabel("CPU-Kerne:"), 4, 0)
        self.cmb_cores = QtWidgets.QComboBox()
        max_cores = multiprocessing.cpu_count()
        for i in range(1, max_cores + 1):
            self.cmb_cores.addItem(f"{i} Kern{'e' if i>1 else ''}")
        self.cmb_cores.setCurrentIndex(max(0, max_cores - 2))
        gperf.addWidget(self.cmb_cores, 4, 1, 1, 2)
        gperf.addWidget(QtWidgets.QLabel("Parallele Prozesse:"), 5, 0)
        self.cmb_procs = QtWidgets.QComboBox()
        self.cmb_procs.addItems(["Automatisch (empfohlen)", "1 (seriell)", "2", "3",
                                 "4", "6", "8"])
        gperf.addWidget(self.cmb_procs, 5, 1, 1, 2)
        self.chk_diag = QtWidgets.QCheckBox("Diagnose-Modus (Protokolldateien schreiben)")
        gperf.addWidget(self.chk_diag, 6, 0, 1, 3)
        vset.addWidget(self.box_perf)
        self.box_telegram = QtWidgets.QGroupBox("Benachrichtigung (Telegram)")
        gtg = QtWidgets.QGridLayout(self.box_telegram)
        gtg.setColumnStretch(1, 1)
        self.chk_telegram = QtWidgets.QCheckBox(
            "Nach jedem Lauf eine Nachricht schicken (fertig oder Fehler)")
        gtg.addWidget(self.chk_telegram, 0, 0, 1, 3)
        gtg.addWidget(QtWidgets.QLabel("Bot-Token:"), 1, 0)
        self.txt_tg_token = QtWidgets.QLineEdit()
        self.txt_tg_token.setEchoMode(QtWidgets.QLineEdit.Password)
        self.txt_tg_token.setPlaceholderText("123456789:ABC…  (von @BotFather)")
        gtg.addWidget(self.txt_tg_token, 1, 1, 1, 2)
        gtg.addWidget(QtWidgets.QLabel("Chat-ID:"), 2, 0)
        self.txt_tg_chat = QtWidgets.QLineEdit()
        self.txt_tg_chat.setPlaceholderText("wird mit \u201eChat-ID ermitteln\u201c eingetragen")
        gtg.addWidget(self.txt_tg_chat, 2, 1)
        self.btn_tg_chat = QtWidgets.QPushButton(" Chat-ID ermitteln")
        self.btn_tg_chat.clicked.connect(self._telegram_chat_ermitteln)
        gtg.addWidget(self.btn_tg_chat, 2, 2)
        self.btn_tg_test = QtWidgets.QPushButton(" Testnachricht senden")
        self.btn_tg_test.clicked.connect(self._telegram_test)
        gtg.addWidget(self.btn_tg_test, 3, 2)
        hilfe_tg = QtWidgets.QLabel(
            "So geht es: in Telegram @BotFather anschreiben, /newbot senden und "
            "einen Namen vergeben - er antwortet mit dem Bot-Token. Dann dem "
            "neuen Bot eine beliebige Nachricht schicken und hier "
            "\u201eChat-ID ermitteln\u201c drücken.")
        hilfe_tg.setObjectName("hint")
        hilfe_tg.setWordWrap(True)
        gtg.addWidget(hilfe_tg, 3, 0, 1, 2)
        tg = telegram_laden()
        self.chk_telegram.setChecked(tg['an'])
        self.txt_tg_token.setText(tg['token'])
        self.txt_tg_chat.setText(tg['chat'])
        self.chk_telegram.toggled.connect(lambda *_: self._telegram_merken())
        self.txt_tg_token.editingFinished.connect(self._telegram_merken)
        self.txt_tg_chat.editingFinished.connect(self._telegram_merken)
        vset.addWidget(self.box_telegram)
        vset.addStretch()
        row_set = QtWidgets.QHBoxLayout()
        row_set.addStretch()
        self.btn_settings_close = QtWidgets.QPushButton(" Schließen")
        self.btn_settings_close.clicked.connect(self.dlg_settings.accept)
        row_set.addWidget(self.btn_settings_close)
        vset.addLayout(row_set)

        # --------------------------------------------------------------
        # Warteschlange (eigenes Fenster)
        # --------------------------------------------------------------
        self.dlg_queue = QtWidgets.QDialog(self)
        self.dlg_queue.setMinimumSize(560, 320)
        gq = QtWidgets.QVBoxLayout(self.dlg_queue)
        self.lbl_queue_hint = QtWidgets.QLabel(
            "Jeder Auftrag merkt sich Ordner, Schritt und alle Einstellungen. "
            "Neue Aufträge legst du im Hauptfenster mit „Zur Warteschlange“ an.")
        self.lbl_queue_hint.setObjectName("hint")
        self.lbl_queue_hint.setWordWrap(True)
        gq.addWidget(self.lbl_queue_hint)
        self.list_queue = QtWidgets.QListWidget()
        self.list_queue.setMinimumHeight(120)
        gq.addWidget(self.list_queue, stretch=1)
        rowq = QtWidgets.QHBoxLayout()
        self.btn_q_del = QtWidgets.QPushButton(" Entfernen")
        self.btn_q_del.clicked.connect(self._queue_remove)
        rowq.addWidget(self.btn_q_del)
        self.btn_q_clear = QtWidgets.QPushButton(" Leeren")
        self.btn_q_clear.clicked.connect(self._queue_clear)
        rowq.addWidget(self.btn_q_clear)
        rowq.addStretch()
        self.btn_q_run = QtWidgets.QPushButton(" Stapel abarbeiten")
        self.btn_q_run.setObjectName("primary")
        self.btn_q_run.clicked.connect(self._queue_start)
        rowq.addWidget(self.btn_q_run)
        gq.addLayout(rowq)

        # --------------------------------------------------------------
        # Aktionen: Zusammenfassung + Knoepfe des aktuellen Schritts
        # --------------------------------------------------------------
        box_actions = QtWidgets.QFrame()
        box_actions.setObjectName("statuscard")
        self.box_actions = box_actions
        vact = QtWidgets.QVBoxLayout(box_actions)
        vact.setContentsMargins(10, 8, 10, 8)
        vact.setSpacing(6)
        # Kopfzeile: das Ergebnis in einem Satz, daneben die drei Angaben,
        # die man vor dem Start wirklich prueft. Alles Weitere steht eine
        # Zeile tiefer und gedaempft. Bisher standen zehn gleich laute
        # Angaben in zwei Zeilen hintereinander - das las niemand zu Ende,
        # und das Wichtigste (wie lang wird das Video?) ging darin unter.
        row_kopf = QtWidgets.QHBoxLayout()
        row_kopf.setSpacing(10)
        self.lbl_summary = QtWidgets.QLabel("Noch nicht gestartet.")
        self.lbl_summary.setObjectName("ergebnis")
        # Kein Umbruch: Die Ueberschrift soll sich in die Breite legen.
        # Mit Umbruch schaetzt Qt die Breite einer Zeile und brach den
        # Satz mitten im Fenster um, obwohl rechts die halbe Leiste frei
        # war. Die laengste Ueberschrift ist der Satz zu Pass 1.
        self.lbl_summary.setWordWrap(False)
        row_kopf.addWidget(self.lbl_summary)
        self.lbl_summary_neben = QtWidgets.QLabel("")
        self.lbl_summary_neben.setObjectName("ergebnisneben")
        self.lbl_summary_neben.setWordWrap(False)
        row_kopf.addWidget(self.lbl_summary_neben)
        row_kopf.addStretch()
        vact.addLayout(row_kopf)
        self.lbl_details = QtWidgets.QLabel("")
        self.lbl_details.setObjectName("ergebnisdetail")
        self.lbl_details.setWordWrap(True)
        vact.addWidget(self.lbl_details)
        row_btn = QtWidgets.QHBoxLayout()
        self.btn_start = QtWidgets.QPushButton(" Start")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._primary_action)
        row_btn.addWidget(self.btn_start, stretch=3)
        self.btn_preview = QtWidgets.QPushButton(" Vorschau (5 Bilder)")
        self.btn_preview.clicked.connect(self._start_preview)
        row_btn.addWidget(self.btn_preview, stretch=1)
        self.btn_schnell = QtWidgets.QPushButton(" \u26a1 Schnellvorschau")
        self.btn_schnell.clicked.connect(self._start_schnell)
        row_btn.addWidget(self.btn_schnell, stretch=1)
        self.btn_q_add = QtWidgets.QPushButton(" Zur Warteschlange")
        self.btn_q_add.clicked.connect(self._queue_add)
        row_btn.addWidget(self.btn_q_add, stretch=1)
        # Der Ordner mit dem Ergebnis wird oft gebraucht und ging in der
        # Reihe gleich aussehender Knoepfe unter: Er traegt jetzt die
        # Akzentfarbe als Rahmen und Schrift - sichtbar, ohne dem
        # Hauptknopf Konkurrenz zu machen.
        self.btn_open_dir = QtWidgets.QPushButton(" Ordner öffnen")
        self.btn_open_dir.setObjectName("zweitrang")
        self.btn_open_dir.clicked.connect(self._open_output_dir)
        row_btn.addWidget(self.btn_open_dir, stretch=1)
        # Seltener gebrauchte Werkzeuge liegen im Menue "Weitere". Die Namen
        # btn_plain / btn_compare / btn_queue_open bleiben, es sind jetzt
        # aber Menue-Eintraege.
        self.btn_more = QtWidgets.QPushButton(" Weitere")
        self.menu_more = QtWidgets.QMenu(self.btn_more)
        self.menu_more.setToolTipsVisible(True)
        self.btn_queue_open = self.menu_more.addAction(" Warteschlange…")
        self.btn_queue_open.triggered.connect(lambda _=False: self._open_queue())
        self.btn_plain = self.menu_more.addAction(" Rohfassung")
        self.btn_plain.triggered.connect(lambda _=False: self._start_plain())
        self.btn_compare = self.menu_more.addAction(" Vergleich…")
        self.btn_compare.triggered.connect(lambda _=False: self._open_compare_dialog())
        self.btn_more.setMenu(self.menu_more)
        row_btn.addWidget(self.btn_more)
        # Abbrechen gibt es nur, solange etwas laeuft. Ein dauerhaft
        # ausgegrauter Knopf nimmt Platz und sagt nichts.
        self.btn_cancel = QtWidgets.QPushButton(" Abbrechen")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel)
        row_btn.addWidget(self.btn_cancel, stretch=1)
        vact.addLayout(row_btn)
        self.l_unten.addWidget(box_actions)

        # --------------------------------------------------------------
        # Status: was laeuft gerade, was ist erledigt, was kommt noch
        # --------------------------------------------------------------
        self.status_card = QtWidgets.QFrame()
        self.status_card.setObjectName("statuscard")
        v_status = QtWidgets.QVBoxLayout(self.status_card)
        v_status.setContentsMargins(12, 10, 12, 12)
        v_status.setSpacing(8)
        row_status = QtWidgets.QHBoxLayout()
        row_status.setSpacing(12)
        self.lbl_status = QtWidgets.QLabel("Bereit.")
        self.lbl_status.setObjectName("statustitel")
        self.lbl_status.setWordWrap(True)
        fm = self.lbl_status.fontMetrics()
        self.lbl_status.setMaximumHeight(fm.height() * 2 + 12)
        self.lbl_status.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                      QtWidgets.QSizePolicy.Fixed)
        row_status.addWidget(self.lbl_status, stretch=1)
        # Beginn und Dauer des Laufs, rechts neben dem Status.
        self.lbl_lauf = QtWidgets.QLabel("")
        self.lbl_lauf.setObjectName("statuszeit")
        row_status.addWidget(self.lbl_lauf)
        # Das Protokoll ist eingeklappt, bis man es braucht; bei einem
        # Fehler klappt _on_fail() es von selbst auf.
        self.btn_log = QtWidgets.QPushButton(" Protokoll anzeigen")
        self.btn_log.setObjectName("toggle")
        self.btn_log.setCheckable(True)
        self.btn_log.toggled.connect(self._on_log_toggled)
        row_status.addWidget(self.btn_log)
        v_status.addLayout(row_status)
        self.ablauf_leiste = AblaufLeiste()
        v_status.addWidget(self.ablauf_leiste)
        row_bar = QtWidgets.QHBoxLayout()
        row_bar.setSpacing(10)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        row_bar.addWidget(self.progress, stretch=1)
        self.lbl_prozent = QtWidgets.QLabel("")
        self.lbl_prozent.setObjectName("prozent")
        self.lbl_prozent.setMinimumWidth(44)
        self.lbl_prozent.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        row_bar.addWidget(self.lbl_prozent)
        self.progress.valueChanged.connect(self._prozent_zeigen)
        v_status.addLayout(row_bar)
        # Status und Protokoll nebeneinander: das eingeblendete Protokoll
        # nimmt die Breite neben dem Status und genau dessen Hoehe. Unter
        # dem Status stehend draengte es die Seiten darueber zusammen, und
        # "Video rendern" brauchte wieder einen Rollbalken.
        self.row_unten = QtWidgets.QHBoxLayout()
        self.row_unten.setSpacing(6)
        self.row_unten.addWidget(self.status_card, 1)
        # Die Statuskarte behaelt ihre Hoehe, wenn der Bereich waechst -
        # der gewonnene Platz gehoert dem Protokoll daneben.
        self.row_unten.setAlignment(self.status_card, QtCore.Qt.AlignTop)
        self.l_unten.addLayout(self.row_unten)
        self.l_unten.setStretchFactor(self.row_unten, 1)
        self._ablauf = None
        self._ablauf_timer = QtCore.QTimer(self)
        self._ablauf_timer.setInterval(1000)
        self._ablauf_timer.timeout.connect(self._ablauf_zeigen)
        self._log_eintraege = []          # [(Zeitpunkt, Meldung)]
        self.txt_log = QtWidgets.QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(0)
        self.txt_log.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        # Hoehe bestimmt allein der Status daneben.
        self.txt_log.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                   QtWidgets.QSizePolicy.Ignored)
        self.txt_log.setVisible(False)
        self.row_unten.addWidget(self.txt_log, 1)
        verwaist = [n for n in ("btn_start", "btn_plain", "btn_compare", "btn_cancel",
                                "btn_reset", "btn_roi", "btn_cam_path", "cmb_lang",
                                "btn_preview", "cmb_fade", "lbl_gaps", "lbl_clip",
                                "list_queue", "btn_q_add", "btn_q_run", "btn_open_dir",
                                "pages", "lbl_summary", "cmb_engine", "box_effects",
                                "cmb_theme", "btn_settings", "btn_log",
                                "chk_hotpix", "chk_diag", "cmb_calib", "progress",
                                "txt_log", "lbl_status", "list_widget", "graph",
                                "btn_kf_filter", "btn_kf_edit", "lbl_clip",
                                "lbl_farbstich",
                                "cmb_procs")
                    if getattr(self, n, None) is not None
                    and getattr(self, n).parentWidget() is None]
        if verwaist:
            print(f"WARNUNG: nicht im Layout verankert: {', '.join(verwaist)}")
        main_layout.setStretchFactor(self.teiler_hoch, 1)
        self._unten_ziehbar()
        QtCore.QTimer.singleShot(0, self._unten_einpassen)
        # Zusammenfassung folgt jeder Aenderung an den Ausgabe-Einstellungen
        for w in (self.cmb_fps, self.cmb_res, self.cmb_codec, self.cmb_quality,
                  self.cmb_blur, self.cmb_fade, self.cmb_export_dir, self.cmb_engine):
            w.currentIndexChanged.connect(lambda *_: self._update_summary())
        for w in (self.chk_stab, self.chk_denoise, self.chk_hotpix, self.chk_reverse,
                  self.chk_tel, self.chk_astro):
            w.toggled.connect(lambda *_: self._update_summary())
        self._update_visibility()
        self._queue_refresh()
        self._load_settings()
        self.cmb_theme.blockSignals(True)
        self.cmb_theme.setCurrentIndex(1 if self.theme == 'light' else 0)
        self.cmb_theme.blockSignals(False)
        self._apply_theme(self.theme)
        self.cmb_lang.blockSignals(True)
        self.cmb_lang.setCurrentIndex(1 if self.lang == 'en' else 0)
        self.cmb_lang.blockSignals(False)
        self._apply_language(self.lang)
        self._go_step('load')
        # Zuletzt: Das Fenster stellt sich dorthin, wo es beendet wurde.
        self._fenster_herstellen()
        self.btn_start.setFocus()

    # ------------------------------------------------------------------
    #  Schrittleiste
    # ------------------------------------------------------------------
    def _is_busy(self):
        # Eigener Merker statt worker.isRunning(): das Fertig-Signal kommt an,
        # waehrend der Thread noch auslaeuft.
        return getattr(self, '_busy', False)

    def _on_format_changed(self, *_):
        """JPG <-> RAW: 'Keyframes bearbeiten' gibt es nur im RAW-Workflow."""
        if not self.rb_raw.isChecked() and self.step == 'keys':
            self._go_step('render')
        else:
            self._go_step(self.step)

    def _go_step(self, key):
        """Wechselt die Seite. Bei RAW waehlt der Schritt zugleich Pass 1/2."""
        is_raw = self.rb_raw.isChecked()
        if key == 'keys' and not is_raw:
            key = 'render'
        self.step = key
        if is_raw:
            pass_idx = 0 if key in ('load', 'smooth') else 1
            if self.cmb_rawmode.currentIndex() != pass_idx:
                self.cmb_rawmode.blockSignals(True)
                self.cmb_rawmode.setCurrentIndex(pass_idx)
                self.cmb_rawmode.blockSignals(False)
        self.pages.setCurrentIndex(self.STEPS.index(key))
        self.step_buttons[key].setChecked(True)
        self._update_visibility()
        # Die Farbe des Schritts tragen die Registerkarten oben und die
        # Farbspur links - beide zeichnet Purelapse selbst, ein Neuzeichnen
        # kostet nichts. Die Bedienelemente bleiben neutral: Das Stilblatt
        # der Anwendung neu zu setzen faerbt jedes einzelne Element neu ein,
        # bei tausend Kacheln dauert das Sekunden. Genau das war der Grund,
        # warum der Wechsel zwischen den Schritten zaeh war.
        self._schritt_marken()

    def _schritt_marken(self):
        """Runde Marken der Schrittleiste, Verbinder und Farbspur nach dem
        Stand des Arbeitsablaufs."""
        if not all(hasattr(self, n) for n in ('step_buttons', 'farbspur', 'rb_raw')):
            return
        t = THEMES.get(self.theme, THEMES['dark'])
        is_raw = self.rb_raw.isChecked()
        sichtbar = [k for k in self.STEPS if is_raw or k != 'keys']
        erledigt = {k for k in sichtbar if self._step_done(k)}
        try:
            dpr = float(self.devicePixelRatioF()) or 1.0
        except (AttributeError, TypeError, RuntimeError):
            dpr = 1.0
        zeichen = []
        for nr, key in enumerate(sichtbar, 1):
            zustand = 'fertig' if key in erledigt else ('aktiv' if key == self.step else 'offen')
            farbe = t['steps'][key]
            self.step_buttons[key].setIcon(schritt_marke(t, farbe, zustand, nr, dpr))
            zeichen.append(("✓ " if key in erledigt else ("● " if key == self.step else "○ "))
                           + self.step_buttons[key].text().strip())
        for i in range(1, len(sichtbar)):
            davor = sichtbar[i - 1]
            self.step_arrows[sichtbar[i]].setzen(
                verbinder_farbe(t, t['steps'][davor], davor in erledigt))
        self.farbspur.setzen(spur_segmente(t, sichtbar, self.step, erledigt), t['bg'])
        if hasattr(self, 'schritt_karten'):
            self.schritt_karten.setzen(
                t, [(k, self.step_buttons[k]) for k in sichtbar], self.step, erledigt)
        self.farbspur.setToolTip(
            self._t("Arbeitsablauf – ein Klick wechselt den Schritt:\n",
                    "Workflow – click to switch steps:\n") + "\n".join(zeichen))

    def _pick_step_for_folder(self):
        """Nach dem Einlesen eines neuen Ordners den naechsten sinnvollen
        Schritt anzeigen. Alle Schritte bleiben frei anklickbar."""
        files = self._nef_files if self.rb_raw.isChecked() else self._jpg_files
        if not files:
            self._go_step('load')
        elif not self.rb_raw.isChecked():
            self._go_step('smooth')
        elif not self._step_done('smooth'):
            self._go_step('smooth')
        elif self._kf_count == 0:
            self._go_step('keys')
        else:
            self._go_step('render')

    def _step_done(self, key):
        is_raw = self.rb_raw.isChecked()
        files = self._nef_files if is_raw else self._jpg_files
        if key == 'load':
            return bool(files)
        if not files or not self.target_dir:
            return False
        if key == 'smooth':
            # Erledigt nur, wenn Pass 1 so lief, wie es jetzt eingestellt ist:
            # mit oder ohne Entflackern.
            return (is_raw and os.path.exists(pl_datei(self.target_dir, DEFLICKER_DB))
                    and modus_lesen(self.target_dir) == self._entflackern_an())
        if key == 'keys':
            return self._kf_count > 0
        return os.path.exists(pl_datei(self.target_dir, RESULT_DB))

    def _update_steps(self):
        """Beschriftet Schrittleiste, Hinweistexte und den Hauptknopf neu."""
        is_raw = self.rb_raw.isChecked()
        files = self._nef_files if is_raw else self._jpg_files
        engine = eng('label')
        titel = {
            'load': self._t("Bilder laden", "Load images"),
            'smooth': ((self._t("Helligkeit glätten (Pass 1)", "Smooth brightness (pass 1)")
                        if self._entflackern_an() else
                        self._t("Profile vorbereiten (Pass 1)", "Prepare profiles (pass 1)"))
                       if is_raw else
                       (self._t("Helligkeit glätten", "Smooth brightness")
                        if self._entflackern_an() else
                        self._t("Helligkeit (Entflackern aus)", "Brightness (deflicker off)"))),
            'keys': self._t("Keyframes bearbeiten", "Edit keyframes"),
            'render': (self._t("Video rendern (Pass 2)", "Render video (pass 2)")
                       if is_raw else self._t("Video rendern", "Render video")),
        }
        tips = {
            'load': self._t("Ordner wählen und Format festlegen.",
                            "Choose the folder and the format."),
            'smooth': (self._t("Pass 1 misst die Helligkeit und legt die Korrektur in den Begleitdateien ab.",
                               "Pass 1 measures the brightness and stores the correction in the sidecar files.")
                       if is_raw else
                       self._t("Stärke der Glättung und Zielhelligkeit einstellen.",
                               "Set smoothing strength and target brightness.")),
            'keys': self._t(f"Einzelne Bilder in {engine} bearbeiten; Purelapse blendet dazwischen über.",
                            f"Edit individual frames in {engine}; Purelapse blends between them."),
            'render': ((self._t("Pass 2 schreibt die Keyframe-Übergänge in die XMP-Dateien. "
                                "Nach dem Export aus Lightroom baut ein zweiter Start "
                                "von Pass 2 daraus das Video.",
                                "Pass 2 writes the keyframe transitions into the XMP files. "
                                "After the export from Lightroom, starting pass 2 again "
                                "builds the video from it.")
                        if eng('kind') == 'lightroom' else
                        self._t(f"Pass 2 lässt {engine} entwickeln, verteilt die Keyframe-Profile und baut das Video.",
                                f"Pass 2 lets {engine} develop, spreads the keyframe profiles and builds the video."))
                       if is_raw else
                       self._t("Video-Format, Effekte und Speicherort festlegen.",
                               "Set video format, effects and location.")),
        }
        nr = 0
        for key in self.STEPS:
            sichtbar = is_raw or key != 'keys'
            self.step_buttons[key].setVisible(sichtbar)
            if key in self.step_arrows:
                self.step_arrows[key].setVisible(sichtbar)
            if not sichtbar:
                continue
            nr += 1
            fertig = self._step_done(key)
            b = self.step_buttons[key]
            # Nummer bzw. Haken stehen in der runden Marke (_schritt_marken)
            b.setText(f" {titel[key]}")
            b.setToolTip(tips[key])
            if b.property("done") != fertig:
                b.setProperty("done", fertig)   # faerbt erledigte Schritte
                b.style().unpolish(b)
                b.style().polish(b)
        self._schritt_marken()
        hints = {
            'load': self._t(
                "Wähle oben den Ordner mit den Einzelbildern. Purelapse erkennt JPG und RAW "
                "selbst; liegen beide im Ordner, legst du hier fest, womit gearbeitet wird.",
                "Choose the folder with the frames above. Purelapse detects JPG and RAW on its "
                "own; if the folder holds both, you decide here which one to work with."),
            'smooth': (self._t(
                "Pass 1 misst die Helligkeit jedes Bildes und schreibt die Korrektur in die "
                f"{engine}-Begleitdateien. Es entsteht noch kein Video. Die Zielkurve im "
                "Diagramm zeigt das Ergebnis schon jetzt.",
                "Pass 1 measures the brightness of every frame and writes the correction to "
                f"the {engine} sidecar files. No video is created yet. The target curve in "
                "the chart already shows the result.") if is_raw else self._t(
                "Stelle ein, wie stark die Helligkeit geglättet wird. Die Zielkurve im "
                "Diagramm zeigt das Ergebnis schon jetzt.",
                "Set how strongly the brightness is smoothed. The target curve in the chart "
                "already shows the result.")),
            'keys': self._t(
                "Dieser Schritt ist freiwillig. Setze links in der Bildleiste bei den Bildern, "
                f"die du gestalten willst, den Stern ★ und bearbeite sie in {engine}. "
                "Beim Rendern blendet Purelapse zwischen den Keyframes weich über.",
                "This step is optional. In the filmstrip on the left, click the star ★ on the "
                f"frames you want to grade and edit them in {engine}. When rendering, Purelapse "
                "blends smoothly between the keyframes."),
            'render': (self._t(
                f"Pass 2 lässt {engine} alle Bilder entwickeln, verteilt die Keyframe-"
                "Bearbeitungen auf die Bilder dazwischen und erzeugt das Video.",
                f"Pass 2 lets {engine} develop all frames, spreads the keyframe edits across "
                "the frames in between and creates the video.") if is_raw else self._t(
                "Lege Format, Effekte und Speicherort des Videos fest.",
                "Set the format, effects and location of the video.")),
        }
        if not self._entflackern_an():
            hints['smooth'] = (self._t(
                "Entflackern ist aus: Pass 1 misst nichts, sondern bereitet nur die "
                f"{engine}-Profile vor. Die Helligkeit bleibt, wie die Kamera sie "
                "aufgenommen hat; Keyframes, Bewegung, Telemetrie und Effekte wirken "
                "wie gewohnt.",
                "Deflickering is off: pass 1 measures nothing, it only prepares the "
                f"{engine} profiles. The brightness stays as the camera recorded it; "
                "keyframes, motion, telemetry and effects work as usual.") if is_raw else self._t(
                "Entflackern ist aus: Die Bilder kommen mit ihrer Helligkeit ins Video. "
                "Bewegung, Telemetrie und Effekte wirken wie gewohnt.",
                "Deflickering is off: the frames go into the video with their own "
                "brightness. Motion, telemetry and effects work as usual."))
        if eng('kind') == 'darktable':
            hints['keys'] += ("\n\n" + DT_KEYFRAME_HINWEIS['en' if self.lang == 'en' else 'de']
                              + "\n\n" + DT_STERNE_HINWEIS['en' if self.lang == 'en' else 'de'])
        elif eng('kind') == 'rapidraw':
            hints['keys'] += "\n\n" + RR_KEYFRAME_HINWEIS['en' if self.lang == 'en' else 'de']
        for key, lbl in self.step_hints.items():
            lbl.setText(hints[key])
        if self._kf_count > 0:
            self.lbl_keys_status.setText(self._t(
                f"★ {self._kf_count} Keyframes markiert. Im Diagramm stehen sie als "
                "gestrichelte Linien. Nach dem Bearbeiten in der Engine die Bilder neu einlesen.",
                f"★ {self._kf_count} keyframes marked. The chart shows them as dashed lines. "
                "Re-read the images after editing in the engine."))
        else:
            self.lbl_keys_status.setText(self._t(
                f"Noch keine Keyframes markiert. Ohne Keyframes entwickelt {engine} alle "
                "Bilder mit den Profilen aus Pass 1.",
                f"No keyframes marked yet. Without keyframes {engine} develops all frames "
                "with the profiles from pass 1."))
        # Hauptknopf: sagt, was ein Klick im aktuellen Schritt tut
        if not files:
            text = self._t(" Ordner wählen…", " Choose folder…")
        elif self.step == 'load':
            text = self._t(" Weiter: Helligkeit glätten", " Next: smooth brightness")
        elif self.step == 'keys' or (self.step == 'smooth' and not is_raw):
            text = self._t(" Weiter: Video rendern", " Next: render video")
        elif is_raw and self.step == 'smooth':
            text = self._t(" Pass 1 starten: Helligkeit analysieren",
                           " Start pass 1: analyse brightness")
        elif is_raw:
            text = self._t(" Pass 2 starten: Video rendern", " Start pass 2: render video")
        elif self.chk_video.isChecked():
            text = self._t(" Zeitraffer erstellen", " Create timelapse")
        else:
            text = self._t(" Bilder entflackern (ohne Video)", " Deflicker images (no video)")
        self.btn_start.setText(text)
        self._apply_action_state()

    def _apply_action_state(self):
        """Sperrt Knoepfe, die im aktuellen Schritt nichts tun koennen, und
        nennt im Tooltip den Grund."""
        table = TRANSLATIONS_TT_EN if self.lang == 'en' else TRANSLATIONS
        busy = self._is_busy()
        hat_bilder = bool(self._nef_files if self.rb_raw.isChecked() else self._jpg_files)
        laeuft = self._t("Es läuft gerade ein Arbeitsschritt. Warten oder abbrechen.",
                         "A task is running. Wait or cancel.")
        ohne = self._t("Erst einen Ordner mit Bildern wählen.",
                       "Choose a folder with images first.")
        for btn, key, erlaubt in (
                (self.btn_preview, 'TT_PREVIEW', self.step != 'load'),
                (self.btn_q_add, 'TT_QADD', self.step in ('smooth', 'render')),
                (self.btn_plain, 'TT_PLAIN', True),
                (self.btn_compare, 'TT_COMPARE', None)):
            if busy:
                btn.setEnabled(False)
                btn.setToolTip(laeuft)
            elif erlaubt is None:
                btn.setEnabled(True)
                btn.setToolTip(table.get(key, ""))
            elif not hat_bilder:
                btn.setEnabled(False)
                btn.setToolTip(ohne)
            elif not erlaubt:
                btn.setEnabled(False)
                btn.setToolTip(self._t(
                    "In diesem Schritt nicht verfügbar. Wechsle zu „Helligkeit glätten“ "
                    "oder „Video rendern“.",
                    "Not available in this step. Switch to “Smooth brightness” or "
                    "“Render video”."))
            else:
                btn.setEnabled(True)
                btn.setToolTip(table.get(key, ""))
        self.btn_start.setEnabled(not busy)
        self.btn_start.setToolTip(laeuft if busy else table.get('TT_START', ""))

    def _primary_action(self):
        files = self._nef_files if self.rb_raw.isChecked() else self._jpg_files
        if not files:
            self._browse()
        elif self.step == 'load':
            self._go_step('smooth')
        elif self.step == 'keys':
            self._go_step('render')
        elif self.step == 'smooth' and not self.rb_raw.isChecked():
            # JPG kennt keinen eigenen Pass 1: Glaetten und Rendern sind
            # ein Lauf. Erst zur Seite "Video rendern", damit Format,
            # Effekte und Speicherort eingestellt werden koennen.
            self._go_step('render')
        else:
            self._start()

    def _engine_anzeigen(self):
        """
        Schild rechts in der Infozeile: welche Engine eingestellt ist.
        Bei JPG wird keine gebraucht; fehlt bei RAW das Programm der Engine,
        steht das gleich dort - Pass 2 und die Vorschau braeuchten es.
        """
        k = getattr(self, 'btn_engine', None)
        if k is None:
            return
        t = THEMES[self.theme]
        raw = self.rb_raw.isChecked() if hasattr(self, 'rb_raw') else True
        name = eng('label')
        feld = getattr(self, 'txt_art_path', None)
        cli = (feld.text() if feld is not None else get_art_path()).strip()
        if not raw:
            text = self._t("JPG · ohne Engine", "JPG · no engine")
            tip = self._t(f"JPG-Serien rechnet Purelapse selbst, ohne Engine.\n"
                          f"Für RAW eingestellt: {name}.\n\nKlick: Einstellungen",
                          f"Purelapse processes JPG sequences itself, without an engine.\n"
                          f"Set for RAW: {name}.\n\nClick: settings")
            farbe, rand = t['dim'], t['border2']
        elif eng('kind') == 'lightroom':
            text = "Engine: Lightroom (XMP)"
            tip = self._t("Purelapse schreibt die XMP-Dateien, Lightroom Classic "
                          "entwickelt und exportiert nach Purelapse/"
                          f"{LR_EXPORT_ORDNER}; daraus entsteht das Video.\n\n"
                          "Klick: Einstellungen",
                          "Purelapse writes the XMP files, Lightroom Classic "
                          "develops and exports to Purelapse/"
                          f"{LR_EXPORT_ORDNER}; the video is built from that.\n\n"
                          "Click: settings")
            farbe, rand = t['text'], t['border2']
        elif not engine_vorhanden(cli):
            text = self._t(f"⚠ Engine: {name} – Programm fehlt",
                           f"⚠ Engine: {name} – program missing")
            tip = self._t(f"Für Pass 2 und die Vorschau braucht Purelapse {eng('bin')}.\n\n"
                          "Installiert als Programm oder als Flatpak (Flathub).\n"
                          "Klick: in den Einstellungen den Pfad eintragen.",
                          f"Pass 2 and the preview need {eng('bin')}.\n\n"
                          "Installed as a program or as a Flatpak (Flathub).\n"
                          "Click: enter its path in the settings.")
            farbe = rand = t['warn']
        else:
            text = f"Engine: {name}" + (" (Flatpak)" if ist_flatpak(cli) else "")
            tip = self._t(f"RAW-Entwicklung mit {name}\n{cli}\n\nKlick: Einstellungen",
                          f"RAW development with {name}\n{cli}\n\nClick: settings")
            farbe, rand = t['text'], t['border2']
        k.setText(text)
        k.setToolTip(tip)
        k.setStyleSheet(
            f"QPushButton#enginechip {{ color: {farbe}; background: transparent;"
            f" border: 1px solid {rand}; border-radius: 7px; padding: 3px 12px;"
            " min-height: 0px; font-weight: bold; }"
            f" QPushButton#enginechip:hover {{ border-color: {t['accent']}; }}")

    def _update_summary(self):
        """Eine Zeile ueber den Knoepfen: was der naechste Klick bewirkt."""
        self._engine_anzeigen()
        if not hasattr(self, 'lbl_summary') or self._is_busy():
            return
        is_raw = self.rb_raw.isChecked()
        files = self._arbeitsdateien(is_raw)
        n = len(files)
        engine = eng('label')
        if n == 0:
            text = self._t("Noch keine Bilder geladen.", "No images loaded yet.")
        elif self.step == 'load':
            text = self._t(f"{n} {'RAW' if is_raw else 'JPG'}-Bilder geladen.",
                           f"{n} {'RAW' if is_raw else 'JPG'} images loaded.")
        elif is_raw and self.step == 'smooth' and not self._entflackern_an():
            text = self._t(
                f"Pass 1 ohne Entflackern: {n} {engine}-Profile vorbereiten, nichts messen. Kein Video.",
                f"Pass 1 without deflickering: prepare {n} {engine} profiles, measure nothing. No video.")
        elif is_raw and self.step == 'smooth':
            text = self._t(
                f"Pass 1: {n} Bilder messen, Korrektur in die {engine}-Begleitdateien schreiben. Kein Video.",
                f"Pass 1: measure {n} frames, write the correction to the {engine} sidecars. No video.")
        elif self.step == 'keys':
            text = self._t(f"{self._kf_count} Keyframes markiert.",
                           f"{self._kf_count} keyframes marked.")
        elif not is_raw and self.step == 'smooth' and not self._entflackern_an():
            text = self._t(f"{n} Bilder, Entflackern aus. Weiter zu Format und Effekten.",
                           f"{n} images, deflickering off. Continue to format and effects.")
        elif not is_raw and self.step == 'smooth':
            text = self._t(f"{n} Bilder. Glättung einstellen, dann weiter zu Format und Effekten.",
                           f"{n} images. Set the smoothing, then continue to format and effects.")
        elif not is_raw and not self.chk_video.isChecked():
            text = self._t(f"{n} Bilder entflackern, kein Video.",
                           f"Deflicker {n} images, no video.")
        else:
            n_video = len(self._videodateien(is_raw))
            try:
                dauer = n_video / float(self.cmb_fps.currentText())
            except ValueError:
                dauer = 0.0
            _, res_name = self.res_map[self.cmb_res.currentIndex()]
            # Die Kopfzeile beantwortet die eine Frage, die man vor dem
            # Start hat: Was kommt heraus? Daneben stehen Format und
            # Engine, der technische Rest eine Zeile tiefer.
            kopf = (self._t(f"{n_video} Bilder", f"{n_video} images")
                    + self._t(f" → {dauer:.0f} s Video", f" → {dauer:.0f} s video"))
            neben = f"{res_name}  ·  {self.cmb_fps.currentText()} fps"
            if is_raw:
                neben += f"  ·  {engine}"
            teile = [self.cmb_codec.currentText(), self.cmb_quality.currentText()]
            zeile2 = [self._t("Schnitt: eigene 16:9-Kamerafahrt", "Crop: custom 16:9 camera move")
                      if self.cam_keyframes else self._t("Schnitt: 16:9 Mitte", "Crop: 16:9 centre")]
            if self._horizont_text():
                zeile2.append(self._horizont_text())
            if self.hyper_anker:
                zeile2.append(self._t("Hyperlapse", "Hyperlapse")
                              + (f" \u00b7 {self.hyper_unschaerfe} %"
                                 if self.hyper_unschaerfe else ""))
            if self.cmb_blur.currentIndex() > 0:
                zeile2.append(f"Motion Blur: {self.cmb_blur.currentText()}")
            for chk in (self.chk_stab, self.chk_hotpix, self.chk_reverse, self.chk_tel,
                        self.chk_astro):
                if chk.isChecked():
                    zeile2.append(chk.text())
            if not is_raw and self.chk_denoise.isChecked():
                zeile2.append(self.chk_denoise.text())
            if self.roi_rel and self._entflackern_an():
                zeile2.append(self._t("Messbereich aktiv", "Measuring area active"))
            if not self._entflackern_an():
                zeile2.append(self._t("ohne Entflackern", "without deflickering"))
            if is_raw and self.chk_tiff16.isChecked():
                zeile2.append(self._t("16-Bit-Zwischenbilder", "16-bit intermediate images"))
            if n_video < n:
                zeile2.append(self._t(f"Nacht entfernt ({n - n_video} Bilder)",
                                      f"night removed ({n - n_video} frames)"))
            zeile2.append(self._t("Ziel: ", "To: ") + (self._current_target_label()))
            self._summary_setzen(kopf, neben, "  ·  ".join(teile + zeile2))
            return
        self._summary_setzen(text, "", "")

    def _summary_setzen(self, kopf, neben, details):
        """
        Die drei Zeilen ueber den Knoepfen: Ergebnis, Format, Einzelheiten.

        Die Einzelheiten blenden sich aus, wo es keine gibt - sonst
        bliebe eine leere Zeile stehen und die Knopfreihe rutschte
        je nach Arbeitsschritt auf und ab.
        """
        self.lbl_summary.setText(kopf)
        self.lbl_summary.setStyleSheet("")
        self.lbl_summary_neben.setText(neben)
        self.lbl_summary_neben.setVisible(bool(neben))
        self.lbl_details.setText(details)
        self.lbl_details.setVisible(bool(details))
        self._unten_ziehbar()

    def zusammenfassung(self):
        """Alle drei Zeilen als ein Text - fuer Pruefungen und Protokoll."""
        return "  ·  ".join(x for x in (self.lbl_summary.text(),
                                        self.lbl_summary_neben.text(),
                                        self.lbl_details.text()) if x)

    def _current_target_label(self):
        idx = self.cmb_export_dir.currentIndex()
        if idx == 3 and self.custom_out_dir:
            return self.custom_out_dir
        text = self.cmb_export_dir.currentText()
        return text.split(". ", 1)[-1] if ". " in text else text

    def _open_settings(self):
        self.dlg_settings.setWindowTitle(self._t("Einstellungen", "Settings"))
        self.dlg_settings.exec_()
        self._update_steps()
        self._update_summary()

    def _open_queue(self):
        self.dlg_queue.setWindowTitle(self._t("Warteschlange", "Queue"))
        self.dlg_queue.show()
        self.dlg_queue.raise_()
        self.dlg_queue.activateWindow()

    def _on_log_toggled(self, offen):
        self.txt_log.setVisible(offen)
        self.btn_log.setText(self._t(" Protokoll ausblenden", " Hide log") if offen
                             else self._t(" Protokoll anzeigen", " Show log"))
        self._unten_ziehbar()
        if offen:
            sb = self.txt_log.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _unten_ziehbar(self):
        """
        Haelt den unteren Block auf seiner gebundenen Hoehe - und laesst
        ihn nur bei offenem Protokoll darueber hinaus wachsen.

        Nach unten ist die Hoehe festgenagelt, sonst drueckt der Teiler
        den Block zusammen: Die Zeilen haben umgebrochen und die
        Knopfreihe klebte an der Unterkante, bis man von Hand hochzog.
        Nach oben ist nur frei, was den Platz auch fuellen kann - bei
        geschlossenem Protokoll hinterliesse der Griff eine leere
        Flaeche, also ist die Hoehe dann in beide Richtungen fest.
        """
        try:
            # Die Untergrenze gehoert an die Karten selbst, nicht nur an
            # den Block darum: Sonst gibt der Teiler nach unten weiter,
            # bis die Phasenkaesten zu einem blauen Streifen werden.
            # Erst auf null zuruecksetzen, dann messen - sonst waechst
            # die Grenze mit jedem Aufruf und faellt nie wieder.
            for karte in (self.box_actions, self.status_card):
                karte.setMinimumHeight(0)
                karte.setMinimumHeight(max(1, karte.sizeHint().height()))
            self.unten_w.setMinimumHeight(0)
            noetig = max(1, self.unten_w.sizeHint().height())
            self.unten_w.setMinimumHeight(noetig)
            self.unten_w.setMaximumHeight(
                16777215 if self.txt_log.isVisible() else noetig)
        except (AttributeError, TypeError, RuntimeError):
            pass

    def _unten_einpassen(self):
        """
        Gibt dem unteren Block beim Start genau seine Hoehe.

        Ein Teiler verteilt den Platz nach eigenem Gutduenken, wenn man
        ihm nichts sagt - und begann unten zu knapp.
        """
        try:
            self._unten_ziehbar()
            if isinstance(getattr(self, '_fenster_stand', None), dict) and \
                    self._fenster_stand.get('teiler_hoch'):
                return      # die gemerkte Aufteilung hat Vorrang
            noetig = self.unten_w.sizeHint().height()
            gesamt = self.teiler_hoch.height()
            if noetig and gesamt and gesamt > noetig + 120:
                self.teiler_hoch.setSizes([gesamt - noetig, noetig])
        except (AttributeError, TypeError, RuntimeError):
            pass

    def _on_filter_keyframes(self, an):
        """
        Blendet Nicht-Keyframes aus.

        Ausgeblendet, nicht entfernt: Diagramm und Bildleiste sind ueber die
        Zeilennummer gekoppelt (_on_tile_selected liest frames_x[row], ein
        Klick im Diagramm setzt setCurrentRow(index)). Wuerden Zeilen
        verschwinden, zeigte das Diagramm auf das falsche Bild.
        """
        sichtbar = 0
        for t in self.tiles:
            chk = t.get('chk')
            ist_kf = bool(chk.isChecked()) if chk is not None else False
            t['item'].setHidden(an and not ist_kf)
            if not t['item'].isHidden():
                sichtbar += 1
        if an:
            self.btn_kf_filter.setText(self._t(f"★ nur Keyframes ({sichtbar})",
                                               f"★ keyframes only ({sichtbar})"))
            if sichtbar == 0:
                self.lbl_status.setText(self._t(
                    "Kein Keyframe markiert - Filter zeigt nichts an.",
                    "No keyframe marked - the filter shows nothing."))
        else:
            self.btn_kf_filter.setText(self._t("★ nur Keyframes",
                                               "★ keyframes only"))
        self._relayout_gallery()
        self._band_timer.start()

    def _keyframe_zeilen(self):
        """Zeilennummern aller Kacheln, deren Keyframe-Haken gesetzt ist."""
        return [i for i, t in enumerate(self.tiles)
                if t.get('chk') is not None and t['chk'].isChecked()]

    def _ziel_keyframe(self):
        """
        Auf welches Bild wirkt "Keyframe einstellen"?

        Die gewaehlte Kachel - ob sie schon ein Keyframe ist oder nicht.
        Ohne Auswahl das erste Keyframe der Sequenz.

        Dass ein Bild erst einen Stern braucht, ehe man es einstellen
        kann, war verwirrend: Der Knopf wirkte dann auf ein anderes Bild
        als das angeklickte. Jetzt wirkt er immer auf das gewaehlte Bild
        und setzt den Stern selbst, wenn er noch fehlt.

        Der Knopf haengt damit nicht mehr daran, ob die Auswahl in der
        Bildleiste zustande gekommen ist. Die Kacheln liegen als eigene
        Widgets ueber den Listeneintraegen und fangen Mausklicks ab; dass
        die Liste davon erfaehrt, ist nachgeruestet und soll keine
        Voraussetzung fuer eine Funktion sein, die auch ohne sie
        eindeutig ist.
        """
        row = self.list_widget.currentRow()
        if (0 <= row < len(self.tiles)
                and self.tiles[row].get('chk') is not None):
            return row
        kfs = self._keyframe_zeilen()
        return kfs[0] if kfs else None

    def _update_kf_buttons(self):
        """Gibt den Einstellknopf frei, sobald ein Bild gewaehlt ist."""
        ziel = self._ziel_keyframe() if self.tiles else None
        passende_engine = (eng('kind') in ('ini', 'darktable', 'lightroom', 'rapidraw'))
        moeglich = (ziel is not None and passende_engine
                    and not getattr(self, '_busy', False))
        self.btn_kf_edit.setEnabled(moeglich)
        if not passende_engine:
            self.btn_kf_edit.setToolTip(self._t(
                "Schnelleinstellungen gibt es für ART, RawTherapee, Darktable, "
                "Lightroom und RapidRAW.",
                "Quick settings exist for ART, RawTherapee, darktable, Lightroom "
                "and RapidRAW."))
        elif ziel is None:
            self.btn_kf_edit.setToolTip(self._t(
                "Noch kein Bild gewählt. In der Bildleiste ein Bild "
                "anklicken - es wird dann zum Keyframe, von dem die "
                "Einstellungen auf die Nachbarbilder weitergetragen "
                "werden.",
                "No image selected yet. Click an image in the gallery - "
                "it then becomes the keyframe from which the settings are "
                "carried to the neighbouring frames."))
        else:
            kachel = self.tiles[ziel]
            name = kachel.get('name', '?')
            # Fehlt der Stern noch, dann sagt der Knopf das vorher - sonst
            # wundert man sich, dass sich die Bildleiste mitaendert.
            chk = kachel.get('chk')
            schon = chk is not None and chk.isChecked()
            self.btn_kf_edit.setToolTip(self._t(
                ("" if schon else
                 f"Macht {name} zum Keyframe ★ und stellt es ein: ")
                + (f"Stellt {name} ein: " if schon else "")
                + "Weißabgleich, Helligkeit, Kontrast, "
                "Sättigung, Schärfe und Entrauschen - ohne die Engine zu "
                "öffnen.\n\nEin anderes Bild: dessen Kachel "
                "anklicken oder doppelklicken.",
                ("" if schon else
                 f"Makes {name} a keyframe ★ and edits it: ")
                + (f"Edits {name}: " if schon else "")
                + "white balance, brightness, contrast, "
                "saturation, sharpening and denoising - without opening "
                "the engine.\n\nFor a different image: click or "
                "double-click its tile."))

    def _open_quick_dialog(self):
        """Schnelleinstellungen fuer das Ziel-Keyframe."""
        ziel = self._ziel_keyframe()
        if ziel is None or not self.target_dir:
            return
        t = self.tiles[ziel]
        # Das bearbeitete Bild sichtbar machen - sonst weiss man hinterher
        # nicht, welches es war.
        if self.list_widget.currentRow() != ziel:
            self.list_widget.setCurrentRow(ziel)
        self.list_widget.scrollToItem(t['item'])
        bild = os.path.join(self.target_dir, t['name'])
        pfad = sidecar(bild)
        profil = read_arp_dict(pfad) if os.path.exists(pfad) else {}
        if eng('kind') == 'lightroom' and not lr_sidecar_bereit(pfad)[0]:
            QtWidgets.QMessageBox.information(
                self, self._t("Noch keine Lightroom-Einstellungen",
                              "No Lightroom settings yet"),
                self._t(LR_XMP_FEHLT['de'], LR_XMP_FEHLT['en']))
            return
        if not profile_is_complete(profil):
            # Ohne vollstaendiges Profil waere jeder geschriebene Wert ein
            # Schuss ins Leere: die Engine verwirft ein duennes Profil.
            dateien = self._nef_files or self._jpg_files
            vorlage, quelle = find_arp_template(self.target_dir, dateien)
            if vorlage is None and eng('kind') == 'rapidraw':
                # Pass 1 hilft hier nicht: auch er braucht ein in RapidRAW
                # bearbeitetes Bild, aus dem der Look kommt.
                QtWidgets.QMessageBox.information(
                    self, self._t("Noch keine RapidRAW-Bearbeitung",
                                  "No RapidRAW edit yet"),
                    self._t(RR_RRDATA_FEHLT['de'], RR_RRDATA_FEHLT['en']))
                return
            if vorlage is None:
                QtWidgets.QMessageBox.information(
                    self, self._t("Noch kein Profil", "No profile yet"),
                    self._t(
                        "Für dieses Bild gibt es noch kein vollständiges "
                        f"{eng('ext')}-Profil, und es ist auch kein "
                        "Basisprofil vorhanden.\n\n"
                        "Einmal Pass 1 laufen lassen - der legt die Profile "
                        "an. Danach stehen die Schnelleinstellungen zur "
                        "Verfügung.",
                        "There is no complete "
                        f"{eng('ext')} profile for this image yet, and no "
                        "base profile either.\n\nRun pass 1 once - it "
                        "creates the profiles. The quick settings are "
                        "available afterwards."))
                return
            antwort = QtWidgets.QMessageBox.question(
                self, self._t("Profil anlegen", "Create profile"),
                self._t(
                    f"Für dieses Bild gibt es noch kein {eng('ext')}-Profil.\n\n"
                    "Soll eines aus dem Basisprofil angelegt werden?\n"
                    f"Quelle: {quelle}\n\n"
                    "Pass 1 ergänzt darin später nur die Belichtung und "
                    "lässt die übrigen Werte unangetastet.",
                    f"There is no {eng('ext')} profile for this image yet.\n\n"
                    f"Create one from the base profile?\nSource: {quelle}\n\n"
                    "Pass 1 will later only add the exposure and leave the "
                    "other values untouched."),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.Yes)
            if antwort != QtWidgets.QMessageBox.Yes:
                return
            zusammen = {sec: dict(par) for sec, par in vorlage.items()}
            for sec, par in profil.items():
                zusammen.setdefault(sec, {}).update(par)
            profil = zusammen

        # Jetzt steht fest, dass der Dialog aufgeht: Ist das Bild noch
        # kein Keyframe, wird es hier eines. Der Haken geht den normalen
        # Weg, schreibt also die Bewertung in die Begleitdatei und zeigt
        # das entwickelte Bild - genau wie ein Klick auf den Stern.
        if not t['chk'].isChecked():
            t['chk'].setChecked(True)
            self._on_log("> " + self._t(
                f"Bild {ziel + 1} ({t['name']}) ist jetzt ein Keyframe \u2605",
                f"Image {ziel + 1} ({t['name']}) is now a keyframe \u2605"))

        # Die uebrigen Keyframes, damit man deren Einstellungen
        # uebernehmen kann.
        andere = []
        for i in self._keyframe_zeilen():
            if i == ziel:
                continue
            nachbar = self.tiles[i].get('name')
            if not nachbar:
                continue
            sc = sidecar(os.path.join(self.target_dir, nachbar))
            if os.path.exists(sc):
                # Die Nummer ist die, die unter der Kachel steht.
                andere.append((i + 1, nachbar, sc))
        dlg = QuickLookDialog(self, t['name'], profil, lang=self.lang,
                              bild_pfad=bild, andere=andere,
                              cli_pfad=self.txt_art_path.text().strip(),
                              sternspuren=sternspuren_laden(self.target_dir),
                              reihe=self._spur_reihe())
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        # Star Trails gelten fuer den Ordner - auch ohne angekreuzte Regler
        neu_spuren = dlg.sternspuren()
        spuren_neu = neu_spuren != sternspuren_laden(self.target_dir)
        if spuren_neu:
            try:
                sternspuren_speichern(self.target_dir, neu_spuren)
            except OSError as e:
                self._on_log("> " + self._t(f"FEHLER: Star Trails nicht gespeichert: {e}",
                                            f"ERROR: star trails not saved: {e}"))
            self._on_log("purelapse@engine:~$ " + sternspuren_text(
                neu_spuren, self._spur_reihe(), self.lang != 'en'))
            self._spuren_status()
        # Derselbe Weg wie in der Vorschau des Dialogs - was dort zu
        # sehen war, steht danach im Profil.
        hl = dlg.hl_wert() if dlg.cmb_hl is not None else None
        profil, geschrieben, eingefroren = schnell_profil(
            profil, dlg.werte(), hl)
        if not geschrieben:
            if spuren_neu:
                return
            self._on_log("purelapse@engine:~$ " + self._t(
                "Schnelleinstellungen: nichts angekreuzt, Profil unverändert.",
                "Quick settings: nothing ticked, profile unchanged."))
            return
        try:
            write_arp_dict(pfad, profil)
        except OSError as e:
            QtWidgets.QMessageBox.critical(
                self, self._t("Fehler", "Error"),
                self._t(f"Das Profil konnte nicht geschrieben werden:\n{e}",
                        f"The profile could not be written:\n{e}"))
            return
        self._entwickelte_zeigen(nur=[t['name']])
        # Nachlesen statt vertrauen: ein stiller Fehlschlag beim Schreiben
        # waere sonst erst Stunden spaeter im Video zu sehen.
        kontrolle = read_arp_dict(pfad)
        fehlgeschlagen = [f"[{sec}] {key}" for sec, key, wert in geschrieben
                          if kontrolle.get(sec, {}).get(key) != wert]
        self._on_log("purelapse@engine:~$ " + self._t(
            f"Schnelleinstellungen in {os.path.basename(pfad)} geschrieben:",
            f"Quick settings written to {os.path.basename(pfad)}:"))
        for sec, key, wert in geschrieben:
            self._on_log(f"    [{sec}] {key} = {wert}")
        if 'tonkurve' in eingefroren or 'tonkurve_fest' in eingefroren:
            self._on_log("> " + self._t(
                "Auto-angepasste Tonkurve abgeschaltet: sie würde für jedes "
                "Bild neu berechnet und ließe das Video flackern.",
                "Auto-matched tone curve switched off: it would be computed "
                "anew for every frame and make the video flicker."))
        if fehlgeschlagen:
            self._on_log(self._t("> ACHTUNG: ", "> WARNING: ") + self._t(
                "nicht im Profil wiedergefunden: ", "not found in profile: ")
                + ", ".join(fehlgeschlagen))
        else:
            self._on_log("> " + self._t(
                "Nachgelesen und bestätigt. Pass 2 trägt die Werte auf die "
                "Nachbarbilder weiter.",
                "Read back and confirmed. Pass 2 carries the values to the "
                "neighbouring frames."))
        self.lbl_status.setText(self._t(
            f"{len(geschrieben)} Wert(e) im Keyframe gesetzt.",
            f"{len(geschrieben)} value(s) set in the keyframe."))

    def _on_tile_selected(self, row):
        """Markiert das in der Bildleiste gewaehlte Bild im Diagramm."""
        self._markiere_auswahl(row)
        self._update_kf_buttons()
        if 0 <= row < len(self.frames_x):
            self.sel_marker.setPos(self.frames_x[row])
            self.sel_marker.setVisible(True)
        else:
            self.sel_marker.setVisible(False)

    # ------------------------------------------------------------------
    #  Hinweistexte und Sprache
    # ------------------------------------------------------------------
    def _t(self, de, en):
        return en if self.lang == 'en' else de

    def _tab(self, de):
        """Ein Text aus der Uebersetzungstabelle in der aktuellen Sprache -
        fuer Beschriftungen, die zur Laufzeit neu gesetzt werden."""
        return TRANSLATIONS.get(de, de) if self.lang == 'en' else de

    def _on_theme_changed(self, idx=None):
        self._apply_theme('light' if self.cmb_theme.currentIndex() == 1 else 'dark')

    def _farben(self):
        """Das Farbschema, eingefaerbt nach dem aktiven Arbeitsschritt."""
        return thema_mit_schritt(self.theme, getattr(self, 'step', 'load'))

    def _apply_theme(self, name):
        """
        Das Farbschema auf die ganze Oberflaeche anwenden.

        Neutral, ohne die Farbe des Arbeitsschritts: Diese Arbeit faerbt
        jedes Bedienelement neu ein - bei tausend Kacheln dauert sie
        Sekunden und darf deshalb nur beim Wechsel des Farbschemas
        anfallen, nicht bei jedem Schrittwechsel. Die Schrittfarbe tragen
        die Registerkarten oben und die Farbspur links, beide selbst
        gezeichnet.
        """
        self.theme = name if name in THEMES else 'dark'
        t = THEMES.get(self.theme, THEMES['dark'])
        self._thema_bereit = True
        app = QtWidgets.QApplication.instance()
        if app:
            # Nur wenn sich etwas geaendert hat: das Setzen faerbt jedes
            # Bedienelement neu ein, bei 1000 Kacheln mehrere Sekunden, in
            # denen das Fenster steht - etwa am Ende des Einlesens.
            qss = build_stylesheet(t)
            if qss != getattr(self, '_qss_gesetzt', None):
                # Waehrend Qt das Stilblatt auf alle Bedienelemente anwendet,
                # darf keine Kachel gebaut werden - siehe _on_image_ready.
                self._thema_laeuft = True
                self.list_widget.setUpdatesEnabled(False)
                try:
                    app.setStyleSheet(qss)
                finally:
                    self.list_widget.setUpdatesEnabled(True)
                    self._thema_laeuft = False
                self._qss_gesetzt = qss
        if getattr(self, 'abdunkler', None) is not None:
            self.abdunkler.farbe_setzen(THEMES[self.theme].get('schleier', (0, 0, 0, 140)))
        self._schritt_marken()
        # Ein Stilblatt auf der Liste faerbt auch jede Kachel darin neu ein.
        # Es haengt nicht am Schritt - also nur setzen, wenn es sich wirklich
        # geaendert hat (Farbschema), nicht bei jedem Schrittwechsel.
        qss_liste = (
            f"QListWidget {{ background: {t['gallery']}; border: 1px solid {t['border']};"
            f" border-radius: 8px; }}"
            f"QListWidget::item:selected {{ background: {t['sel']}; border-radius: 6px; }}")
        if qss_liste != getattr(self, '_qss_liste', None):
            self.list_widget.setStyleSheet(qss_liste)
            self._qss_liste = qss_liste
        self.list_queue.setStyleSheet(
            f"QListWidget {{ background: {t['gallery']}; border: 1px solid {t['border']};"
            f" border-radius: 6px; }}")
        self.txt_log.setStyleSheet(
            f"QPlainTextEdit {{ background: {t['log_bg']}; color: {t['log_fg']};"
            f" border: 1px solid {t['border']}; border-radius: 8px;"
            " font-family: 'DejaVu Sans Mono', 'Ubuntu Mono', monospace;"
            f" font-size: 11px; padding: 6px; }}")
        # Die Farben stecken in den Zeilen des Protokolls - nach einem
        # Wechsel des Farbschemas werden sie neu geschrieben.
        self._log_neu_zeichnen()
        for feld in (self.txt_art_path, self.txt_arp_template):
            feld.setStyleSheet(f"color: {t['dim']}; font-size: 10px;")
        self.chk_diag.setStyleSheet(f"color: {t['dim']};")
        self._engine_anzeigen()
        if hasattr(self, 'lbl_tiff16'):
            self._tiff16_hinweis()
        self.lbl_size_est.setStyleSheet(f"color: {t['dim']}; font-style: italic;")
        self._style_gaps()
        if not self._is_busy():
            self.lbl_summary.setStyleSheet("")
        try:
            self.graph.setBackground(t['graph_bg'])
            for achse in ('left', 'bottom', 'right'):
                ax = self.graph.getAxis(achse)
                ax.setPen(pg.mkPen(t['border']))
                ax.setTextPen(pg.mkPen(t['dim']))
            c = t['curves']
            self.plot_band.setPen(stift(blass(c['raw'], 0.16), 11))
            self.plot_raw.setPen(stift(blass(c['raw'], 0.55), 1))
            self.plot_raw.setSymbolBrush(blass(c['raw'], 0.65))
            self.plot_schein.setPen(stift(blass(c['target'], 0.13), 7))
            self.plot_smooth.setPen(stift(c['target'], 2))
            for name, kurve in (self.extra_plots or {}).items():
                kurve.setPen(stift(c.get(name, c['raw']), 2))
            for m in self.kf_marker:
                m.setPen(stift(blass(c['kf'], 0.32), 2))
                try:
                    m.label.setColor(c['kf'])
                except (AttributeError, TypeError):
                    pass
            for name, cb in (self.curve_toggles or {}).items():
                cb.setStyleSheet(f"color: {c.get(name, t['dim'])}; font-size: 11px;")
            self.sel_marker.setPen(stift(t['accent'], 2))
            self._style_sicht_band()
            # Der Diagrammtitel dient nur noch als Ladeanzeige; die Legende
            # steht als eigene Zeile unter dem Diagramm.
            self.graph.setTitle(None)
            self.graph.setLabel('bottom', self._t("Bild-Nr.", "Frame no."),
                                **{'color': t['dim'], 'font-size': '10px'})
            self.graph.setLabel('left', self._t("Helligkeit", "Brightness"),
                                **{'color': t['dim'], 'font-size': '10px'})
            self.lbl_legend.setText(
                f'<span style="color:{c["raw"]};">●━ ' + self._t("Gemessen", "Measured")
                + '</span>&nbsp;&nbsp;&nbsp;'
                f'<span style="color:{c["target"]};">━━ ' + self._t("Zielkurve", "Target curve")
                + '</span>&nbsp;&nbsp;&nbsp;'
                f'<span style="color:{c["kf"]};">┆ ' + self._t("Keyframe", "Keyframe")
                + '</span>')
        except Exception:
            pass
        if hasattr(self, 'curve_toggles'):
            self._update_sun_markers()
        save_theme(self.theme)

    def _apply_tooltips(self):
        mapping = {
            'lbl_path': 'TT_FOLDER', 'btn_browse': 'TT_BROWSE', 'btn_refresh': 'TT_IREFRESH',
            'rb_jpg': 'TT_FORMAT', 'rb_raw': 'TT_FORMAT',
            'btn_settings': 'TT_ISETTINGS', 'btn_queue_open': 'TT_QOPEN',
            'btn_log': 'TT_LOG', 'btn_more': 'TT_MORE',
            'btn_keys_refresh': 'TT_REFRESH', 'btn_gps_from_exif': 'TT_SUN',
            'cmb_scene': 'TT_SCENE', 'slider_smooth': 'TT_SMOOTH', 'slider_ev': 'TT_EV',
            'btn_roi': 'TT_ROI', 'cmb_cores': 'TT_CORES', 'txt_art_path': 'TT_ARTCLI',
            'cmb_procs': 'TT_PROCS',
            'btn_kf_filter': 'TT_KFFILTER',
            'cmb_engine': 'TT_ENGINE', 'cmb_calib': 'TT_CALIB', 'btn_cam_path': 'TT_CAMPATH', 'cmb_blur': 'TT_BLUR',
            'cmb_fade': 'TT_FADE',
            'chk_stab': 'TT_STAB', 'chk_denoise': 'TT_DENOISE', 'chk_reverse': 'TT_REVERSE',
            'chk_tel': 'TT_TEL', 'chk_astro': 'TT_ASTRO', 'btn_reset': 'TT_IRESET',
            'chk_hotpix': 'TT_HOTPIX',
            'cmb_lang': 'TT_LANG', 'btn_start': 'TT_START',
            'btn_plain': 'TT_PLAIN', 'btn_compare': 'TT_COMPARE',
            'btn_preview': 'TT_PREVIEW', 'btn_q_add': 'TT_QADD', 'btn_q_run': 'TT_QRUN',
            'btn_open_dir': 'TT_OPENDIR',
            'txt_lat': 'TT_SUN', 'txt_lon': 'TT_SUN', 'txt_utc': 'TT_SUN',
            'btn_erstes': 'TT_ERSTES', 'btn_letztes': 'TT_LETZTES',
            'btn_start_hier': 'TT_STARTBILD', 'btn_ende_hier': 'TT_ENDBILD',
            'txt_arp_template': 'TT_ARPTPL', 'chk_diag': 'TT_DIAG',
            'chk_tiff16': 'TT_TIFF16', 'chk_telefon': 'TT_TELEFON',
            'btn_schnell': 'TT_SCHNELL',
            'chk_entflackern': 'TT_ENTFLACKERN', 'chk_nacht': 'TT_NACHT',
            'chk_unter': 'TT_UNTER',
            'cmb_masken': 'TT_MASKEN', 'lbl_masken_titel': 'TT_MASKEN',
            'btn_maskenbahn': 'TT_MASKENBAHN',
            'lbl_masken': 'TT_MASKEN',
            'slider_nacht': 'TT_NACHT',
        }
        table = TRANSLATIONS_TT_EN if self.lang == 'en' else TRANSLATIONS
        for attr, key in mapping.items():
            w = getattr(self, attr, None)
            if w is not None and key in table:
                w.setToolTip(table[key])
        # Symbolknoepfe haben keinen Text: Name fuer Bildschirmleser
        for attr, de, en in (('btn_browse', "Ordner wählen", "Choose folder"),
                             ('btn_refresh', "Aktualisieren", "Refresh"),
                             ('btn_reset', "Zurücksetzen", "Reset"),
                             ('btn_settings', "Einstellungen", "Settings")):
            w = getattr(self, attr, None)
            if w is not None:
                w.setAccessibleName(de if self.lang != 'en' else en)

    def _apply_language(self, lang):
        fwd = {k: v for k, v in TRANSLATIONS.items() if not k.startswith("TT_")}
        table = fwd if lang == 'en' else {v: k for k, v in fwd.items()}
        self.lang = lang
        for w in self.findChildren(QtWidgets.QWidget):
            w.blockSignals(True)
            try:
                for getter, setter in (('text', 'setText'), ('title', 'setTitle'),
                                       ('placeholderText', 'setPlaceholderText')):
                    if hasattr(w, getter) and hasattr(w, setter):
                        try:
                            cur = getattr(w, getter)()
                        except (TypeError, RuntimeError):
                            continue
                        if cur in table:
                            getattr(w, setter)(table[cur])
                if isinstance(w, QtWidgets.QComboBox):
                    for i in range(w.count()):
                        t = w.itemText(i)
                        if t in table:
                            w.setItemText(i, table[t])
            finally:
                w.blockSignals(False)
        for act in self.findChildren(QtWidgets.QAction):
            if act.text() in table:
                act.setText(table[act.text()])
        self._apply_tooltips()
        # Texte, die nicht aus der Tabelle kommen, neu aufbauen
        self._update_steps()
        self._update_summary()
        self._queue_refresh()
        self._on_log_toggled(self.btn_log.isChecked())
        save_lang(lang)
        self._on_smooth_changed(self.slider_smooth.value())
        self._on_ev_changed(self.slider_ev.value())
        self._update_filesize_estimate()
        self._tiff16_hinweis()
        self._telegram_video_pruefen()
        if self._jpg_files or self._nef_files:
            self._recount_keyframes()
        else:
            self.lbl_count.setText(self._t("Kein Ordner gewählt.", "No folder selected."))
        if getattr(self, '_last_gaps', None):
            self._on_gaps_found(*self._last_gaps)
        if getattr(self, '_last_clip', None):
            self._zeige_lichter(*self._last_clip)
        if getattr(self, '_hl_werte', None):
            self._pruefe_farbstich()
        if getattr(self, 'btn_kf_filter', None) is not None:
            # Die Beschriftung traegt im Filterbetrieb einen Zaehler und
            # steht deshalb nicht in der Uebersetzungstabelle.
            self._on_filter_keyframes(self.btn_kf_filter.isChecked())
        self._update_kf_buttons()
        if getattr(self, 'lbl_summary', None) is not None:
            # Die Zusammenfassung in der Aktionsleiste wird aus dem
            # Zustand zusammengesetzt ("Pass 1: 1155 Bilder messen ...")
            # und steht deshalb nicht in der Uebersetzungstabelle. Ohne
            # diesen Aufruf bleibt sie nach einem Sprachwechsel in der
            # alten Sprache stehen, bis sich der Schritt aendert - mitten
            # in einer sonst englischen Oberflaeche.
            self.zusammenfassung()
        self._apply_theme(self.theme)

    def _on_lang_changed(self, idx):
        self._apply_language('en' if idx == 1 else 'de')

    def _open_reset_dialog(self):
        if not self.target_dir or not os.path.isdir(self.target_dir):
            QtWidgets.QMessageBox.warning(
                self, "Kein Ordner" if self.lang == 'de' else "No folder",
                "Bitte zuerst einen Zeitraffer-Ordner wählen."
                if self.lang == 'de' else "Please select a timelapse folder first.")
            return
        dlg = ResetDialog(self.target_dir, self.lang, self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self._on_log(self._t(f"purelapse@engine:~$ RESET - {dlg.deleted} Dateien gelöscht",
                                 f"purelapse@engine:~$ RESET - {dlg.deleted} files deleted"))
            self.cam_keyframes = None
            self.horizont_grad = [0.0, 0.0]
            self.hyper_anker = None
            self.hyper_unschaerfe = 0
            self.hyper_fest = 100
            self.lbl_cam_status.setText("Standard (Mitte)" if self.lang == 'de'
                                        else "Default (centred)")
            zustand_setzen(self.lbl_cam_status, "", 'art')
            self._refresh_preview()

    def _browse(self):
        start = self.target_dir or get_last_path() or os.path.expanduser("~")
        dlg = OrdnerDialog(self, self._t("Zeitraffer-Ordner wählen", "Choose timelapse folder"),
                           start, self.lang)
        # Waehrend der Ordnerwahl ruht die Bildleiste (DateiDialogPause
        # erfasst den Dialog auch selbst - hier zusaetzlich, falls er nie
        # sichtbar wird)
        with BILDLEISTE_PAUSE.waehrend('ordnerwahl'):
            angenommen = dlg.exec_() == QtWidgets.QDialog.Accepted
        d = dlg.ordner() if angenommen else ""
        if d:
            self._set_folder(d)

    def _alte_ablage_melden(self, verschoben, geblieben):
        """Meldet im Protokoll, was beim Oeffnen umgeraeumt wurde."""
        if verschoben:
            self._on_log(self._t(
                f"purelapse@engine:~$ {len(verschoben)} Dateien aus einer älteren Version "
                f"in den Ordner {PL_ORDNER} verschoben: " + ", ".join(verschoben[:6])
                + (" ..." if len(verschoben) > 6 else ""),
                f"purelapse@engine:~$ Moved {len(verschoben)} files from an older version "
                f"into the {PL_ORDNER} folder: " + ", ".join(verschoben[:6])
                + (" ..." if len(verschoben) > 6 else "")))
        if geblieben:
            self._on_log(self._t(
                f"> HINWEIS: {len(geblieben)} ältere Dateien blieben im Bilderordner, weil im "
                f"Ordner {PL_ORDNER} schon gleichnamige liegen: " + ", ".join(geblieben[:6]),
                f"> NOTE: {len(geblieben)} older files stayed in the image folder because the "
                f"{PL_ORDNER} folder already holds files of the same name: " + ", ".join(geblieben[:6])))

    def _set_folder(self, path):
        self.target_dir = os.path.abspath(path)
        self.lbl_path.setText(self.target_dir)
        stamm_wurzel_setzen(self.target_dir if self._tief() else None)
        # Aus diesem Zwischenspeicher holt die Bildleiste die Bilder zurueck,
        # die sie freigegeben hat (_kachel_laden).
        alt = getattr(self, '_kachel_cache', None)
        if alt is not None:
            alt.schliessen()
        self._kachel_cache = VorschauSpeicher(self.target_dir, schreiben=False)
        # Das Video des letzten Laufs gehoert zum alten Ordner - sonst oeffnete
        # "Ordner oeffnen" nach einem Ordnerwechsel weiter den alten.
        self.last_output_dir = ""
        self._alte_ablage_melden(*alte_ablage_umraeumen(self.target_dir))
        save_last_path(self.target_dir)
        b_alt = lade_bereiche().get(self.target_dir) or ["", ""]
        self._bereich = (b_alt[0] or None, (b_alt[1] if len(b_alt) > 1 else "") or None)
        self._nacht_staemme = set()
        self._optionen_anwenden()
        # Der Ablauf des letzten Laufs gehoert zum alten Ordner.
        if not self._is_busy():
            self._ablauf = None
            self._ablauf_zeigen()
        self.roi_rel = None
        self.cam_keyframes = None
        self.horizont_grad = [0.0, 0.0]
        self.hyper_anker = None
        self.hyper_unschaerfe = 0
        self.hyper_fest = 100
        self._hyper_status_setzen()
        self.lbl_cam_status.setText("Standard (Mitte)")
        zustand_setzen(self.lbl_cam_status, "", 'art')
        self.btn_roi.setText(self._tab(" [+] Messbereich (ROI) festlegen"))
        self.btn_roi.setStyleSheet("")
        # Die Engine nur dann umstellen, wenn die eingestellte in diesem
        # Ordner nichts vorfindet. Vorher wurde gegen eine Modul-globale
        # verglichen, die seit dem Import auf 'art' stand - dadurch
        # wechselte die Engine auch dann, wenn sie schon richtig stand.
        erkannt = detect_engine(self.target_dir)
        aktuell = engine_key()
        eigene = [p for p in glob.glob(os.path.join(self.target_dir,
                                                    "*" + ENGINES[aktuell]['ext']))
                  + glob.glob(os.path.join(self.target_dir,
                                           "*" + ENGINES[aktuell]['ext'].upper()))
                  if ENGINES[aktuell]['ext'] != '.xmp' or xmp_herkunft(p) == aktuell]
        if erkannt and erkannt != aktuell and not eigene:
            idx = ENGINE_REIHE.index(erkannt) if erkannt in ENGINE_REIHE else 0
            self.cmb_engine.setCurrentIndex(idx)
            self._on_log(self._t(
                f"purelapse@engine:~$ Nur {ENGINES[erkannt]['label']}-"
                "Begleitdateien gefunden, Engine von "
                f"{ENGINES[aktuell]['label']} auf "
                f"{ENGINES[erkannt]['label']} umgestellt.",
                f"purelapse@engine:~$ Only {ENGINES[erkannt]['label']} "
                "sidecars found, engine switched from "
                f"{ENGINES[aktuell]['label']} to "
                f"{ENGINES[erkannt]['label']}."))
        jpg = find_jpg_files(self.target_dir, self._tief())
        nef = find_raw_files(self.target_dir, self._tief())
        self.lbl_count.setText(self._t(f"Ordner gewählt: {len(jpg)} JPG(s) und {len(nef)} NEF(s) gefunden.",
                                       f"Folder selected: {len(jpg)} JPG(s) and {len(nef)} NEF(s) found."))
        self._gps_from_exif(files=(nef if nef else jpg), silent=True)
        self._auto_step = True   # nach dem Einlesen den passenden Schritt zeigen
        self._refresh_preview()

    def _on_engine_changed(self, idx=None):
        # 3-Wege-Zuordnung statt vorher nur 2 (art/rt).
        key = engine_aus_index(self.cmb_engine.currentIndex())
        set_engine(key)
        self._doppelte_melden()
        self.txt_art_path.setText(get_art_path())
        self.txt_arp_template.setText(get_arp_template_path())
        self.lbl_art_path.setText(self._t(f"{eng('label')}-Programm:",
                                          f"{eng('label')} program:"))
        self.lbl_arp_tpl.setText(self._t(f"{eng('label')}-Basisprofil:",
                                         f"{eng('label')} base profile:"))
        # Basisprofil-Zeile blendet sich bei Darktable aus, dafuer erscheint
        # der Hinweistext.
        ist_dt = (key == 'dt')
        ist_lr = (key == 'lr')
        ist_rr = (key == 'rr')
        for w in (self.lbl_arp_tpl, self.txt_arp_template, self.btn_arp_browse):
            w.setVisible(not (ist_dt or ist_lr or ist_rr))
        # Lightroom: kein Programm, das Purelapse starten koennte
        for w in (self.lbl_art_path, self.txt_art_path, self.btn_art_browse):
            w.setVisible(not ist_lr)
        self.lbl_dt_note.setText(self._t(LR_HINWEIS_KURZ['de'], LR_HINWEIS_KURZ['en'])
                                 if ist_lr else
                                 self._t(RR_HINWEIS_KURZ['de'], RR_HINWEIS_KURZ['en'])
                                 if ist_rr else self._t(DT_HINWEIS_KURZ['de'],
                                                        DT_HINWEIS_KURZ['en']))
        self.lbl_dt_note.setVisible(ist_dt or ist_lr or ist_rr)
        self._masken_status()
        if self.target_dir:
            anders = self._sterne_abgleichen()
            if anders:
                self._on_log("> " + self._t(
                    f"HINWEIS: Mit {eng('label')} gelten {anders} Bilder anders als bisher "
                    "angezeigt als Keyframe - die Sterne in der Bildleiste sind angepasst.",
                    f"NOTE: With {eng('label')}, {anders} images count differently as keyframes "
                    "than shown so far - the stars in the gallery have been updated."))
            self._recount_keyframes()
            # Bilder der vorigen Engine gelten nicht mehr
            if getattr(self, 'tiles', None):
                self._kamerabilder_zurueck()
                self._entwickelte_zeigen()
        # Das Schild rechts in der Infozeile zeigt die Engine an - es muss
        # hier nachgezogen werden. Bisher geschah das nur nebenbei beim
        # Einfaerben der Oberflaeche; seit die Oberflaeche beim Schritt-
        # wechsel nicht mehr neu eingefaerbt wird, stand dort sonst noch
        # tagelang die alte Engine.
        self._engine_anzeigen()
        if hasattr(self, 'btn_start'):
            self._update_steps()
            self._update_summary()

    def _browse_art_cli(self):
        fp = flatpak_suchen()
        if fp and self.txt_art_path.text().strip() != fp:
            with self.abdunkler.halten():
                antwort = QtWidgets.QMessageBox.question(
                    self, eng('label'),
                    self._t(f"{eng('label')} ist als Flatpak installiert.\n\n"
                            f"Dieses verwenden? (Nein: eine Programmdatei wählen)",
                            f"{eng('label')} is installed as a Flatpak.\n\n"
                            f"Use it? (No: choose a program file)"),
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No |
                    QtWidgets.QMessageBox.Cancel)
            if antwort == QtWidgets.QMessageBox.Cancel:
                return
            if antwort == QtWidgets.QMessageBox.Yes:
                self.txt_art_path.setText(fp)
                save_art_path(fp)
                self._engine_anzeigen()
                return
        start_dir = os.path.dirname(self.txt_art_path.text()) if os.path.exists(self.txt_art_path.text()) else os.path.expanduser("~")
        with self.abdunkler.halten(), BILDLEISTE_PAUSE.waehrend('dateiwahl'):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, self._t(f"{eng('bin')} ausführbare Datei wählen",
                              f"Choose the {eng('bin')} executable"),
                start_dir)
        if path and os.path.isfile(path):
            self.txt_art_path.setText(path)
            save_art_path(path)
            self._engine_anzeigen()

    def _browse_arp_template(self):
        if eng('kind') in ('darktable', 'lightroom', 'rapidraw'):
            return  # Basisprofil-Konzept gibt es dort nicht
        start_dir = self.target_dir or os.path.expanduser("~")
        with self.abdunkler.halten(), BILDLEISTE_PAUSE.waehrend('dateiwahl'):
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, self._t("Basisprofil wählen", "Choose base profile"), start_dir,
                self._t(f"{eng('label')}-Profile (*{eng('ext')});;Alle Dateien (*)",
                        f"{eng('label')} profiles (*{eng('ext')});;All files (*)"))
        if not path or not os.path.isfile(path):
            return
        if not profile_is_complete(read_arp_dict(path)):
            QtWidgets.QMessageBox.warning(
                self, self._t("Unbrauchbares Profil", "Unusable profile"),
                self._t("Diese Datei enthält kein vollständiges Profil (kein [Version]-Block).\n\n"
                        f"Bitte in {eng('label')} ein Bild öffnen und über 'Profil speichern' "
                        "eine Vorlage anlegen.",
                        "This file does not contain a complete profile (no [Version] block).\n\n"
                        f"Please open an image in {eng('label')} and create a template via "
                        "'save profile'."))
            return
        self.txt_arp_template.setText(path)
        save_arp_template_path(path)

    def _on_export_dir_changed(self, idx):
        if idx == 3:
            self.btn_custom_dir.setVisible(True)
            self._choose_custom_dir()
        else:
            self.btn_custom_dir.setVisible(False)

    def _choose_custom_dir(self):
        start = self.custom_out_dir or self.target_dir or os.path.expanduser("~")
        options = QtWidgets.QFileDialog.Options()
        options |= QtWidgets.QFileDialog.DontUseNativeDialog
        with BILDLEISTE_PAUSE.waehrend('dateiwahl'):
            d = QtWidgets.QFileDialog.getExistingDirectory(
                self, self._t("Export-Ordner wählen", "Choose export folder"), start,
                options=options)
        if d:
            self.custom_out_dir = os.path.abspath(d)
        else:
            self.cmb_export_dir.setCurrentIndex(0)

    def _referenzbild(self):
        """
        Das Bild, an dem Messbereich und Bildausschnitt eingestellt werden:
        das in der Bildleiste gewaehlte, sofern es im Arbeitsbereich liegt,
        sonst das Startbild. Nie ein Bild ausserhalb des Bereichs - die
        Bilder davor sind oft gerade die unbrauchbaren.
        """
        files = self._arbeitsdateien()
        if not files:
            return None
        zeile = self.list_widget.currentRow()
        if 0 <= zeile < len(self.tiles):
            name = self.tiles[zeile].get('name')
            for f in files:
                if bild_name(f) == name:
                    return f
        return files[0]

    def _hyper_status_setzen(self):
        """Schild am Knopf, und die Stabilisierung sperren.

        Beide verschieben die Bilder gegeneinander. Zusammen wuerden sie
        sich bekaempfen: Die Stabilisierung glaettet langsame Bewegungen
        weg, der Hyperlapse will genau diese Bewegung ausgleichen.
        """
        an = bool(self.hyper_anker)
        if an:
            text = self._t("Ankerpunkt gesetzt", "anchor set")
            if self.hyper_fest < 100:
                text += f" \u00b7 {self.hyper_fest} %"
            if self.hyper_unschaerfe > 0:
                text += self._t(f" \u00b7 Unsch\u00e4rfe {self.hyper_unschaerfe} %",
                                f" \u00b7 blur {self.hyper_unschaerfe} %")
        else:
            text = self._t("Aus", "Off")
        self.lbl_hyper_status.setText(text)
        zustand_setzen(self.lbl_hyper_status, "aktiv" if an else "", 'art')
        if an and self.chk_stab.isChecked():
            self.chk_stab.setChecked(False)
        self.chk_stab.setEnabled(not an)
        self.chk_stab.setToolTip(self._t(
            "Beim Hyperlapse nicht möglich: Beide verschieben die Bilder, "
            "und die Stabilisierung würde genau die Bewegung wieder "
            "glaetten, die der Ankerpunkt ausgleichen soll."
            if an else "",
            "Not available with Hyperlapse: both shift the frames, and "
            "stabilisation would smooth away the very movement the anchor "
            "is meant to compensate." if an else ""))

    def _open_hyperlapse_dialog(self):
        dateien = self._arbeitsdateien()
        if not dateien:
            QtWidgets.QMessageBox.warning(
                self, self._t("Fehler", "Error"),
                self._t("Bitte w\u00e4hle zuerst einen Ordner mit Bildern aus.",
                        "Please choose a folder with images first."))
            return
        try:
            dlg = HyperlapseDialog(self._referenzbild() or dateien[0],
                                   self.hyper_anker, self.hyper_unschaerfe,
                                   self.hyper_fest, self._videodateien(),
                                   self, self.lang)
        except (ValueError, cv2.error) as e:
            QtWidgets.QMessageBox.warning(
                self, self._t("Fehler", "Error"),
                self._t("Das Bild konnte nicht geladen werden.\n\n",
                        "The image could not be loaded.\n\n") + str(e))
            return
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self.hyper_anker = dlg.anker
            self.hyper_unschaerfe = dlg.unschaerfe if dlg.anker else 0
            self.hyper_fest = dlg.fest if dlg.anker else 100
            self._hyper_status_setzen()
            self.zusammenfassung()

    def _horizont_text(self):
        """Die Begradigung in einer Zeile - oder "" wenn es keine gibt.

        Sind Start und Ende gleich, steht nur eine Zahl da. Unterscheiden
        sie sich, wird dazwischen ueberblendet, und das soll man sehen.
        """
        anfang, ende = horizont_paar(getattr(self, 'horizont_grad', None))
        if abs(anfang) < 0.05 and abs(ende) < 0.05:
            return ""
        wort = "Horizont" if self.lang == 'de' else "Horizon"

        def zahl(g):
            s = f"{g:+.1f}\u00b0"
            return s.replace(".", ",") if self.lang == 'de' else s

        if abs(anfang - ende) < 0.05:
            return f"{wort} {zahl(anfang)}"
        return f"{wort} {zahl(anfang)} \u2192 {zahl(ende)}"

    def _open_camera_path_dialog(self):
        files = self._arbeitsdateien()
        if not files:
            QtWidgets.QMessageBox.warning(self, self._t("Fehler", "Error"),
                                          self._t("Bitte wähle zuerst einen Ordner mit Bildern aus.",
                                                  "Please choose a folder with images first."))
            return
        try:
            dlg = CameraPathDialog(self._referenzbild() or files[0], self.cam_keyframes,
                                   self, self.lang, grad=self.horizont_grad,
                                   endbild=files[-1] if len(files) > 1 else None)
        except (ValueError, cv2.error) as e:
            QtWidgets.QMessageBox.warning(
                self, "Fehler" if self.lang == 'de' else "Error",
                ("Das erste Bild konnte nicht geladen werden.\n\n" if self.lang == 'de'
                 else "The first image could not be loaded.\n\n") + str(e))
            return
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self.cam_keyframes = dlg.kf
            self.horizont_grad = dlg.grad
            def r(values):
                return [round(x, 3) for x in values]
            schief = f"  ·  {self._horizont_text()}" if self._horizont_text() else ""
            if r(self.cam_keyframes['start']) == r(self.cam_keyframes['end']):
                self.lbl_cam_status.setText(self._t("Statisch (Festgelegter 16:9 Crop)",
                                                    "Static (fixed 16:9 crop)") + schief)
                zustand_setzen(self.lbl_cam_status, "fest", 'art')
            else:
                self.lbl_cam_status.setText(self._t("Dynamisch (Start \u2192 Ende)",
                                                    "Dynamic (start \u2192 end)") + schief)
                zustand_setzen(self.lbl_cam_status, "aktiv", 'art')

    def _select_roi(self):
        if not self._jpg_files and not self._nef_files:
            return
        f = self._referenzbild()
        if f is None:
            return
        bgr = load_preview_image(f, max_width=1000)
        if bgr is None:
            QtWidgets.QMessageBox.warning(
                self, "Fehler" if self.lang == 'de' else "Error",
                "Das Bild konnte nicht geladen werden." if self.lang == 'de'
                else "The image could not be loaded.")
            return
        img = np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        h, w, ch = img.shape
        bpl = ch * w
        qimg = QtGui.QImage(img.data, w, h, bpl, QtGui.QImage.Format_RGB888).copy()
        dlg = ROIDialog(qimg, self, self.lang)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            if dlg.roi_rel and dlg.roi_rel[2] > 0.05 and dlg.roi_rel[3] > 0.05:
                self.roi_rel = dlg.roi_rel
                self.btn_roi.setText(self._tab(" [✔] Messbereich (ROI) ist AKTIV! (Klick = ändern oder aufheben)"))
                t_roi = self._farben()
                self.btn_roi.setStyleSheet(
                    f"border: 1px solid {t_roi['accent']}; color: {t_roi['accent']};")
            else:
                self.roi_rel = None
                self.btn_roi.setText(self._tab(" [+] Messbereich (ROI) festlegen"))
                self.btn_roi.setStyleSheet("")
            self._refresh_preview()

    def _refresh_preview(self):
        if not self.target_dir or not os.path.isdir(self.target_dir):
            return
        t = THEMES[self.theme]
        self.graph.setTitle(f'<span style="color:{t["warn"]};">'
                            + self._t("Lese Bilder ein…", "Reading images…") + '</span>')
        self.list_widget.clear()
        self.tiles = []
        # Was vom vorigen Lauf noch wartet, gehoert nicht mehr hierher.
        self._kachel_warte = []
        self._status_neu = None
        self._sel_row = -1
        self._hl_werte = []
        if getattr(self, 'sicht_band', None) is not None:
            self.sicht_band.setVisible(False)
        self._tile_last = 0
        self.luma_history.clear()
        for v in self.curves.values():
            v.clear()
        self.curves['residual'] = load_residuals(self.target_dir)
        self.frames_x.clear()
        for m in getattr(self, 'kf_marker', []):
            self.graph.removeItem(m)
        self.kf_marker = []
        for m in self.sun_marker:
            self.graph.removeItem(m)
        self.sun_marker = []
        if getattr(self, 'vb_wb', None) is not None:
            for m in self.sun_h_marker:
                self.vb_wb.removeItem(m)
        self.sun_h_marker = []
        self._exif_times = []
        self._sun_crossings = []
        if self.plot_wb is not None:
            self.plot_wb.setData([], [])
        self.plot_raw.setData([], [])
        self.plot_smooth.setData([], [])
        if self.gallery_worker and self.gallery_worker.isRunning():
            # Nicht unbegrenzt warten: ein gerade dekodiertes RAW kann eine
            # Sekunde dauern, und so lange stand die Oberflaeche. Laeuft der
            # alte Lader noch, wird er stummgeschaltet und darf im
            # Hintergrund zu Ende laufen - seine Bilder gehoeren zum alten
            # Ordner und duerfen nicht mehr ankommen.
            self.gallery_worker._abort = True
            if not self.gallery_worker.wait(300):
                self.gallery_worker.blockSignals(True)
                rest = [w for w in getattr(self, '_alte_lader', []) if w.isRunning()]
                self._alte_lader = rest + [self.gallery_worker]
        self.lbl_gaps.setVisible(False)
        self.lbl_clip.setVisible(False)
        self.lbl_farbstich.setVisible(False)
        self._last_clip = None
        if self.btn_kf_filter.isChecked():
            self.btn_kf_filter.blockSignals(True)
            self.btn_kf_filter.setChecked(False)
            self.btn_kf_filter.blockSignals(False)
            self.btn_kf_filter.setText(self._t("★ nur Keyframes",
                                               "★ keyframes only"))
        self.btn_kf_edit.setEnabled(False)
        self.progress.setValue(0)
        if getattr(self, 'lade_schirm', None) is not None:
            self.lade_schirm.zeige(self.target_dir, self.lang)
            self._logo_pruefen()
        for faden in getattr(self, '_bl_faeden', []):
            faden.abbrechen()       # gehoert zum vorigen Ordner
        self.gallery_worker = GalleryWorker(self.target_dir, self.roi_rel, lang=self.lang,
                                            tief=self._tief())
        # Jeder Ladelauf bekommt eine Nummer. Signale, die ein abgeloester
        # Lader schon abgeschickt hatte, kommen sonst noch nach dem Leeren
        # der Bildleiste an - und haengen alte Kacheln vor die neuen: aus
        # 2 Keyframes wurden kurz 4, und die Zeilen passten nicht mehr zum
        # Diagramm. blockSignals() hilft dagegen nicht, es haelt nur kuenftige
        # Signale auf, keine, die schon in der Warteschlange stehen.
        self._galerie_lauf = getattr(self, '_galerie_lauf', 0) + 1
        lauf = self._galerie_lauf

        def nur_aktuell(slot):
            return lambda *a: slot(*a) if lauf == self._galerie_lauf else None
        w = self.gallery_worker
        w.gegendruck = threading.Semaphore(self.KACHELN_UNTERWEGS)
        w.scan_done.connect(nur_aktuell(self._on_scan_done))
        w.reihenfolge.connect(nur_aktuell(self._on_reihenfolge))
        w.gaps_found.connect(nur_aktuell(self._on_gaps_found))
        w.curves_ready.connect(nur_aktuell(self._on_curves_ready))
        w.status.connect(nur_aktuell(self._on_gallery_status))
        w.progress.connect(nur_aktuell(self._on_gallery_progress))
        w.image_ready.connect(nur_aktuell(self._on_image_ready))
        w.finished_loading.connect(nur_aktuell(self._on_finished_loading))
        w.start()

    def _on_gallery_status(self, text):
        """Zeigt Zaehlerstand und ETA waehrend des Einlesens an - hoechstens
        alle 150 ms: der Titel des Diagramms ordnet bei jeder Aenderung das
        ganze Diagramm neu an, und das je Bild kostete merklich Zeit."""
        self._status_neu = text
        if not self._status_takt.isActive():
            self._status_takt.start(150)

    def _status_zeigen(self):
        text = getattr(self, '_status_neu', None)
        if text is None:
            return
        self._status_neu = None
        t = THEMES[self.theme]
        self.graph.setTitle(f'<span style="color:{t["warn"]};">{text}</span>')
        self.lbl_status.setText(text)

    def _on_gallery_progress(self, done, total):
        if getattr(self, 'lade_schirm', None) is not None and self.lade_schirm.isVisible():
            self.lade_schirm.stand(done, total, self.lbl_status.text())
        if total > 0:
            self.progress.setMaximum(total)
            self.progress.setValue(done)

    def _on_reihenfolge(self, jpg, nef):
        """Die Bildleiste hat die Bilder nach Aufnahmezeit sortiert."""
        self._jpg_files = list(jpg)
        self._nef_files = list(nef)
        n = len(jpg) + len(nef)
        self._on_log(self._t(
            f"> Reihenfolge nach Aufnahmezeit: Die Namen der {n} Bilder ergeben "
            "eine andere Reihenfolge als die Aufnahmezeit (etwa, weil sie nur "
            "die Uhrzeit nennen und mehrere Tage zusammenliegen). Purelapse "
            "nimmt die Aufnahmezeit.",
            f"> Order by capture time: the names of the {n} images give a "
            "different order than the capture time (for instance because they "
            "only carry the time of day and several days lie together). "
            "Purelapse goes by the capture time."))

    def _on_scan_done(self, num_jpg, num_nef, jpg, nef, num_keys):
        self._jpg_files = jpg
        self._nef_files = nef
        if not jpg and not nef and getattr(self, 'lade_schirm', None) is not None:
            self.lade_schirm.hide()          # leerer Ordner: nichts zu laden
        key_text = (self._t(f" | ★ {num_keys} bearbeitete Keyframes",
                            f" | ★ {num_keys} edited keyframes") if num_keys > 0
                    else self._t(" | Keine Keyframes gefunden", " | No keyframes found"))
        self.lbl_count.setText(self._t(f"Gefunden: {num_jpg} JPG(s) und {num_nef} NEF(s)",
                                       f"Found: {num_jpg} JPG(s) and {num_nef} NEF(s)") + key_text)
        # Nichts hier, aber etwas darunter? Dann auf den Schalter hinweisen,
        # statt den Ordner leer aussehen zu lassen.
        unten = 0
        if not jpg and not nef and not self._tief():
            unten, ganz = bilder_unten(self.target_dir)
            if unten:
                wieviel = (f"{unten}" if ganz else f"mehr als {unten}")
                self.lbl_count.setText(self._t(
                    f"Keine Bilder in diesem Ordner - aber {wieviel} in den "
                    "Unterordnern. Schalter „Unterordner“ setzen.",
                    f"No images in this folder - but {wieviel} in the subfolders. "
                    "Set the “Subfolders” switch."))
        self.chk_unter.setStyleSheet(
            f"color: {THEMES[self.theme]['warn']}; font-weight: bold;" if unten else "")
        self._kf_count = num_keys
        if num_nef > 0 and num_jpg == 0:
            self.rb_raw.setChecked(True)
        elif num_jpg > 0 and num_nef == 0:
            self.rb_jpg.setChecked(True)   # reiner JPG-Ordner: RAW waere leer
        # Erst jetzt kennt Purelapse die Bilder des Ordners. Vorher (beim
        # Uebernehmen der Ordner-Einstellungen) war die Liste noch leer, und
        # die Zeile unter "Masken zwischen Keyframes" behauptete, in den
        # Keyframes stehe keine Formmaske.
        self._masken_status()
        self._spuren_status()
        self._doppelte_melden(nef if nef else jpg)
        self._update_filesize_estimate()
        if self._auto_step:
            self._auto_step = False
            self._pick_step_for_folder()
        else:
            self._update_steps()
            self._update_summary()

    def _on_curves_ready(self, daten):
        """Nimmt die aus den EXIF-Daten gewonnenen Kurven entgegen."""
        for schluessel in ('ev', 'interval'):
            if schluessel in daten:
                self.curves[schluessel] = list(daten[schluessel])
        self._exif_times = daten.get('times', [])
        self._recompute_sun_curve()
        self._redraw_graph()

    def _on_gaps_found(self, gaps, basis):
        self._last_gaps = (gaps, basis)
        lo, mid, hi = basis
        if hi > lo * 1.5:
            intervall = self._t(
                f"Intervall läuft von {lo:.0f}s auf {hi:.0f}s (bei Holy Grail normal)",
                f"Interval ramps from {lo:.0f}s to {hi:.0f}s (normal for holy grail)")
        else:
            intervall = self._t(f"Intervall {mid:.0f}s", f"Interval {mid:.0f}s")
        if not gaps:
            text = self._t(f"{intervall} - keine fehlenden Bilder.",
                           f"{intervall} - no missing frames.")
            kurz, tip = "·  " + text, ""
            self._gaps_warn = False
        else:
            fehlend = sum(g[2] for g in gaps)
            # find_sequence_gaps zaehlt von null und meint mit dem Index das
            # spaetere der beiden Bilder. In der Bildleiste wird ab eins
            # gezaehlt, also ist das spaetere Bild i+1 und das fruehere i.
            # Frueher stand hier "vor Bild {i}" mit dem rohen Index: Bei
            # einer Luecke zwischen dem ersten und zweiten Bild las man
            # "vor Bild 1", und davor gibt es nichts. Beide Nachbarn zu
            # nennen laesst die Frage gar nicht erst aufkommen.
            teile = [self._t(f"zwischen Bild {i} und {i + 1}: "
                             + (f"{k} fehlt" if k == 1 else f"{k} fehlen"),
                             f"between frame {i} and {i + 1}: {k} missing")
                     + f" ({d:.0f}s)"
                     for i, d, k in gaps[:25]]
            liste = "; ".join(teile)
            if len(gaps) > 25:
                liste += self._t(f"; ... und {len(gaps) - 25} weitere Stellen",
                                 f"; ... and {len(gaps) - 25} more places")
            text = self._t(
                f"⚠ {fehlend} fehlende Aufnahme(n) an {len(gaps)} Stelle(n). "
                f"{intervall}. {liste}",
                f"⚠ {fehlend} missing frame(s) at {len(gaps)} place(s). "
                f"{intervall}. {liste}")
            # Kurze Warnmarke; die Einzelheiten stehen im Tooltip und im Protokoll.
            kurz = self._t(f"⚠ {fehlend} Bild fehlt" if fehlend == 1 else
                           f"⚠ {fehlend} Bilder fehlen",
                           f"⚠ {fehlend} frame missing" if fehlend == 1 else
                           f"⚠ {fehlend} frames missing")
            tip = self._t(f"{fehlend} fehlende Aufnahme(n) an {len(gaps)} Stelle(n). {intervall}.",
                          f"{fehlend} missing frame(s) at {len(gaps)} place(s). {intervall}.") \
                + "\n" + liste.replace("; ", "\n")
            self._gaps_warn = True
        self.lbl_gaps.setText(kurz)
        self.lbl_gaps.setToolTip(tip)
        self._style_gaps()
        self.lbl_gaps.setVisible(True)
        self._on_log("purelapse@engine:~$ " + text)
        self._style_clip()

    def _style_gaps(self):
        t = THEMES[self.theme]
        if hasattr(self, 'lbl_doppelt'):
            self.lbl_doppelt.setStyleSheet(
                f"color: {t['err']}; border: 1px solid {t['err']};"
                " border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        if getattr(self, '_gaps_warn', False):
            self.lbl_gaps.setStyleSheet(
                f"color: {t['warn']}; border: 1px solid {t['warn']};"
                " border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        else:
            self.lbl_gaps.setStyleSheet(f"color: {t['dim']};")

    def _style_tile(self, widget, is_keyframe, ausgewaehlt=False):
        """
        Rahmen und Hintergrund einer Kachel.

        Keyframes bekommen einen farbigen Rahmen. Die ausgewaehlte Kachel
        bekommt zusaetzlich einen eingefaerbten Hintergrund - ohne den
        waere die Auswahl unsichtbar, weil das Kachel-Widget ueber dem
        Listeneintrag liegt und dessen Markierung verdeckt.
        """
        # Nur zwei Eigenschaften setzen; die Farben (t['curves']['kf'] fuer
        # Keyframes, t['accent'] und t['sel'] fuer die Auswahl) stehen im
        # Stilblatt der Anwendung. Ein eigenes Stilblatt je Kachel muesste
        # Qt bei jeder Aenderung einzeln neu aufbauen - bei tausend Kacheln
        # dauert ein Schrittwechsel dann Sekunden.
        widget.setProperty('kf', 'true' if is_keyframe else 'false')
        widget.setProperty('sel', 'true' if ausgewaehlt else 'false')
        stil = widget.style()
        if stil is not None:
            stil.unpolish(widget)
            stil.polish(widget)

    def _markiere_auswahl(self, row):
        """
        Faerbt die gewaehlte Kachel um.

        Nur die vorher und die jetzt gewaehlte Kachel werden angefasst;
        bei tausend Bildern waere ein Durchlauf ueber alle Kacheln bei
        jedem Klick traege.
        """
        vorher = getattr(self, '_sel_row', -1)
        for i in {vorher, row}:
            if 0 <= i < len(self.tiles):
                t = self.tiles[i]
                chk = t.get('chk')
                self._style_tile(t['widget'],
                                 bool(chk.isChecked()) if chk is not None else False,
                                 i == row)
        self._sel_row = row

    def _arbeitsdateien(self, is_raw=None):
        """Die Bilder, mit denen gearbeitet wird: Startbild bis Endbild."""
        if is_raw is None:
            is_raw = self.rb_raw.isChecked()
        files = self._nef_files if is_raw else self._jpg_files
        start, ende = getattr(self, '_bereich', (None, None))
        return bereich_anwenden(files, start, ende)[0]

    def _videodateien(self, is_raw=None):
        """Was ins Video kommt: der Arbeitsbereich ohne die Nacht."""
        return ohne_nacht(self._arbeitsdateien(is_raw), self._nacht_auslassen())

    def _nacht_auslassen(self):
        """Dateistaemme, die als Nacht aus dem Video fallen (leer, wenn aus)."""
        if not getattr(self, 'chk_nacht', None) or not self.chk_nacht.isChecked():
            return set()
        return set(self._nacht_staemme)

    def _entflackern_an(self):
        return not hasattr(self, 'chk_entflackern') or self.chk_entflackern.isChecked()

    def _tief(self):
        """Sollen die Bilder auch in den Unterordnern gesucht werden?"""
        return bool(getattr(self, 'chk_unter', None) and self.chk_unter.isChecked())

    def _on_unterordner_changed(self, *_):
        self._optionen_merken()
        stamm_wurzel_setzen(self.target_dir if self._tief() else None)
        if self._optionen_laden or not self.target_dir:
            return
        if self._is_busy():
            self.chk_unter.blockSignals(True)
            self.chk_unter.setChecked(not self.chk_unter.isChecked())
            self.chk_unter.blockSignals(False)
            self.lbl_status.setText(self._t(
                "Erst nach dem Lauf - die Bilderliste darf sich dabei nicht ändern.",
                "Only after the run - the list of images must not change meanwhile."))
            return
        self._on_log("purelapse@engine:~$ " + (self._t(
            "Unterordner werden einbezogen (außer dem Purelapse-Ordner).",
            "Subfolders are included (except the Purelapse folder).")
            if self._tief() else self._t(
            "Nur die Bilder im gewählten Ordner.",
            "Only the images in the selected folder.")))
        self._bereich = (None, None)
        self._set_folder(self.target_dir)

    def _doppelte_melden(self, files=None):
        """
        Gleiche Dateinamen in mehreren Unterordnern sind kein Problem:
        Purelapse spricht jedes Bild ueber seinen Weg ab dem gewaehlten
        Ordner an. Nur Lightroom exportiert alles in einen Ordner, benannt
        nach dem Dateinamen - dort muss gewarnt werden.
        """
        if not hasattr(self, 'lbl_doppelt'):
            return
        if files is not None:
            self._doppelte = doppelte_namen(files) if self._tief() else {}
        doppelt = getattr(self, '_doppelte', {})
        zeigen = bool(doppelt) and engine_key() == 'lr'
        self.lbl_doppelt.setVisible(zeigen)
        if not zeigen:
            return
        beispiel = sorted(doppelt)[0]
        wo = ", ".join(os.path.basename(os.path.dirname(p))
                       for p in doppelt[beispiel][:3])
        self.lbl_doppelt.setText(self._t(
            f"⚠ {len(doppelt)} Dateinamen mehrfach – mit Lightroom nicht möglich",
            f"⚠ {len(doppelt)} file names twice – not possible with Lightroom"))
        self.lbl_doppelt.setToolTip(self._t(
            f"Lightroom exportiert alle Bilder in einen Ordner und benennt sie "
            f"nach dem Dateinamen – gleich benannte Bilder aus verschiedenen "
            f"Unterordnern würden einander überschreiben.\n\n"
            f"Zum Beispiel „{beispiel}“ in: {wo}\n\n"
            f"Mit ART, RawTherapee, darktable oder RapidRAW ist das kein "
            f"Problem: dort bekommt jeder Unterordner seinen eigenen Ordner "
            f"für die entwickelten Bilder.",
            f"Lightroom exports all images into one folder and names them "
            f"after the file name – images with the same name from different "
            f"subfolders would overwrite each other.\n\n"
            f"For example “{beispiel}” in: {wo}\n\n"
            f"With ART, RawTherapee, darktable or RapidRAW this is no problem: "
            f"there every subfolder gets its own folder for the developed "
            f"images."))

    def _optionen_merken(self):
        if self._optionen_laden or not self.target_dir:
            return
        ordner_optionen_setzen(
            self.target_dir, self._entflackern_an(),
            self.slider_nacht.value() / 10.0 if self.chk_nacht.isChecked() else None,
            MASKEN_MODI[max(0, min(2, self.cmb_masken.currentIndex()))]
            if hasattr(self, 'cmb_masken') else 'aus',
            self._tief())

    def _optionen_anwenden(self):
        """Die gemerkten Einstellungen des Ordners in die Oberflaeche."""
        o = ordner_optionen(self.target_dir)
        self._optionen_laden = True
        try:
            self.chk_entflackern.setChecked(o['entflackern'])
            if hasattr(self, 'chk_unter'):
                self.chk_unter.setChecked(o['unterordner'])
                stamm_wurzel_setzen(self.target_dir if o['unterordner'] else None)
            self.chk_nacht.setChecked(o['nacht'] is not None)
            self.slider_nacht.setValue(int(round(
                (o['nacht'] if o['nacht'] is not None else NACHT_STANDARD) * 10)))
            if hasattr(self, 'cmb_masken'):
                self.cmb_masken.setCurrentIndex(MASKEN_MODI.index(o['masken']))
            self._on_entflackern_changed()
            self._on_nacht_changed()
        finally:
            self._optionen_laden = False

    def _on_entflackern_changed(self, *_):
        """Grundschalter: ohne Entflackern bleibt die Helligkeit, wie sie ist."""
        an = self._entflackern_an()
        for w in (self.box_deflicker, self.cmb_calib):
            w.setEnabled(an)
        if getattr(self, 'plot_smooth', None) is not None:
            self.plot_smooth.setVisible(an)
        self._optionen_merken()
        if hasattr(self, 'btn_start'):
            self._update_steps()
            self._update_summary()

    def _on_nacht_changed(self, *_):
        an = self.chk_nacht.isChecked()
        for w in (self.slider_nacht, self.lbl_nacht_val):
            w.setEnabled(an)
        grenze = self.slider_nacht.value() / 10.0
        self.lbl_nacht_val.setText(self._t(
            f"{abs(grenze):.1f} EV unter Tageslicht".replace(".", ","),
            f"{abs(grenze):.1f} EV below daylight"))
        self._optionen_merken()
        self._nacht_aktualisieren()

    def _nacht_linie_gezogen(self, *_):
        """Die Grenzlinie im Diagramm wurde verschoben."""
        if self.nacht_linie is None:
            return
        try:
            wert = float(self.nacht_linie.value())
        except (TypeError, ValueError):
            return
        lo, hi = NACHT_BEREICH
        self.slider_nacht.setValue(int(round(max(lo, min(hi, wert)) * 10)))

    def _nacht_aktualisieren(self):
        """
        Rechnet aus, welche Bilder als Nacht wegfallen, und zeigt es:
        Szenenkurve und Grenze im Diagramm, Nachtstrecken grau, die Kacheln
        abgeblendet, dazu Anzahl und Videolaenge.
        """
        if not hasattr(self, 'chk_nacht'):
            return
        an = self.chk_nacht.isChecked()
        grenze = self.slider_nacht.value() / 10.0
        n = min(len(self.tiles), len(self.luma_history))
        szene = None
        maske = np.zeros(n, dtype=bool)
        if an and n >= 3:
            szene = szenen_helligkeit(self.luma_history[:n], self.curves.get('ev'))
            maske = nacht_maske(szene, grenze)
        self._nacht_staemme = {datei_stamm(self.tiles[i]['name'])
                               for i in np.flatnonzero(maske)}
        # Diagramm
        if self.plot_szene is not None:
            if szene is not None:
                self.plot_szene.setData(np.asarray(self.frames_x[:n], dtype=np.float64), szene)
            else:
                self.plot_szene.setData([], [])
        if self.nacht_linie is not None:
            self.nacht_linie.setVisible(an)
            self.nacht_linie.setPos(grenze)
            try:
                self.nacht_linie.label.setFormat(self._t("Nacht", "Night"))
            except Exception:
                pass
        for band in self._nacht_baender:
            try:
                self.graph.removeItem(band)
            except Exception:
                pass
        self._nacht_baender = []
        for a, b in nacht_strecken(maske):
            try:
                band = pg.LinearRegionItem(values=(a - 0.5, b + 0.5), movable=False)
                band.setBrush(pg.mkBrush(120, 120, 120, 70))
                band.setZValue(-15)
                self.graph.addItem(band, ignoreBounds=True)
                self._nacht_baender.append(band)
            except Exception:
                pass
        # Zahlen
        if not an:
            self.lbl_nacht_info.setText(self._t(
                "Für 24-Stunden-Zeitraffer: die Nacht fällt aus dem Video, "
                "der Tag bleibt. Gemessen wird die Helligkeit der Szene - auch "
                "wenn die Kamera nachts länger belichtet hat.",
                "For 24-hour timelapses: the night drops out of the video, the "
                "day stays. Measured is the brightness of the scene - even if "
                "the camera exposed longer at night."))
        elif n < 3:
            self.lbl_nacht_info.setText(self._t("Noch keine Bilder geladen.",
                                                "No images loaded yet."))
        else:
            alle = self._arbeitsdateien()
            rest = ohne_nacht(alle, self._nacht_staemme)
            weg = len(alle) - len(rest)
            try:
                fps = float(self.cmb_fps.currentText())
            except (ValueError, AttributeError):
                fps = 25.0
            strecken = len(nacht_strecken(maske))
            if weg:
                self.lbl_nacht_info.setText(self._t(
                    f"{weg} von {len(alle)} Bildern fallen weg ({strecken} "
                    f"Nachtstrecke{'n' if strecken != 1 else ''}). Video "
                    f"{videolaenge_text(len(rest) / fps)} statt "
                    f"{videolaenge_text(len(alle) / fps)}. Die Grenze lässt "
                    "sich auch im Diagramm verschieben.",
                    f"{weg} of {len(alle)} frames drop out ({strecken} night "
                    f"stretch{'es' if strecken != 1 else ''}). Video "
                    f"{videolaenge_text(len(rest) / fps, 'en')} instead of "
                    f"{videolaenge_text(len(alle) / fps, 'en')}. The threshold "
                    "can also be dragged in the chart."))
            else:
                self.lbl_nacht_info.setText(self._t(
                    "Kein Bild liegt unter der Grenze - es fällt nichts weg.",
                    "No frame lies below the threshold - nothing drops out."))
        self._bereich_zeigen()
        self._update_filesize_estimate()
        if hasattr(self, 'btn_start'):
            self._update_summary()

    def _setze_bereich(self, welches):
        """Macht das gewaehlte Bild zum Start- oder Endbild."""
        zeile = self.list_widget.currentRow()
        if not self.target_dir or not (0 <= zeile < len(self.tiles)) or self._is_busy():
            return
        namen = [t['name'] for t in self.tiles]
        start, ende = self._bereich
        if welches == 'start':
            start = None if zeile == 0 else namen[zeile]
        else:
            ende = None if zeile == len(namen) - 1 else namen[zeile]
        a = namen.index(start) if start in namen else 0
        b = namen.index(ende) if ende in namen else len(namen) - 1
        if a > b:
            self.lbl_status.setText(self._t(
                "Das Startbild muss vor dem Endbild liegen.",
                "The start frame must come before the end frame."))
            return
        self._bereich = (start, ende)
        speichere_bereich(self.target_dir, start, ende)
        self._bereich_zeigen()
        self._update_filesize_estimate()
        self._update_summary()
        self._on_log("purelapse@engine:~$ " + self._t(
            f"Arbeitsbereich: Bild {a + 1} bis {b + 1} von {len(namen)} "
            f"({b - a + 1} Bilder). Bitte Pass 1 neu laufen lassen.",
            f"Working range: frame {a + 1} to {b + 1} of {len(namen)} "
            f"({b - a + 1} frames). Please run pass 1 again."))

    def _bereich_zeigen(self):
        """Blendet die ausgeschlossenen Kacheln ab und nennt den Bereich."""
        if not hasattr(self, 'lbl_bereich'):
            return
        namen = [t['name'] for t in self.tiles]
        start, ende = getattr(self, '_bereich', (None, None))
        a = namen.index(start) if start in namen else 0
        b = namen.index(ende) if ende in namen else len(namen) - 1
        if a > b:
            a, b = 0, len(namen) - 1
        nacht = self._nacht_auslassen()
        for i, t in enumerate(self.tiles):
            draussen = i < a or i > b or datei_stamm(t['name']) in nacht
            if draussen == bool(t.get('draussen', False)):
                continue
            t['draussen'] = draussen
            if draussen:
                effekt = QtWidgets.QGraphicsOpacityEffect(t['widget'])
                effekt.setOpacity(0.28)
                t['widget'].setGraphicsEffect(effekt)
            else:
                t['widget'].setGraphicsEffect(None)
        if namen and (a > 0 or b < len(namen) - 1):
            self.lbl_bereich.setText(self._t(
                f"Arbeitsbereich: Bild {a + 1} \u2013 {b + 1} von {len(namen)}",
                f"Working range: frame {a + 1} \u2013 {b + 1} of {len(namen)}"))
            self.lbl_bereich.setVisible(True)
        else:
            self.lbl_bereich.setVisible(False)

    def _springe_zu(self, ziel):
        """Waehlt das erste (0) oder letzte (-1) sichtbare Bild und rollt
        die Bildleiste dorthin."""
        sichtbar = [i for i, t in enumerate(self.tiles)
                    if not t['item'].isHidden()]
        if not sichtbar:
            return
        zeile = sichtbar[0] if ziel == 0 else sichtbar[-1]
        self.list_widget.setCurrentRow(zeile)
        self.list_widget.scrollToItem(self.tiles[zeile]['item'])

    def _row_of_widget(self, obj):
        """
        Zu welcher Kachel gehoert das angeklickte Widget?

        Der Klick landet je nach Stelle auf dem Vorschaubild, der
        Beschriftung, dem Kaestchen oder der Kachel selbst. Deshalb wird
        von dort aus nach oben gesucht, bis die Kachel mit ihrer
        hinterlegten Zeilennummer gefunden ist.
        """
        w = obj if isinstance(obj, QtWidgets.QWidget) else None
        for _ in range(6):
            if w is None:
                break
            r = w.property("tile_row")
            if r is not None:
                try:
                    return int(r)
                except (TypeError, ValueError):
                    return None
            w = w.parentWidget()
        return None

    # Hoechstens so viele Bilder duerfen auf ihre Kachel warten. Der Lader
    # liest schneller, als Kacheln entstehen; Qt arbeitet aufgestaute
    # Signale am Stueck ab, und das Fenster stand dann bis zu Sekunden
    # still - das Logo hoerte auf, sich zu drehen, als waere Purelapse
    # abgestuerzt. Mit der Grenze wartet der Lader, bis wieder Platz ist
    # (GalleryWorker._warten_auf_platz); das Lesen der Bilder laeuft im
    # Hintergrund weiter, und zwischen den Kacheln kommt das Fenster dran:
    # Zeichnen, Logo, Klicks. Bildleiste und Zaehler bleiben gleichauf.
    KACHELN_UNTERWEGS = 4

    def _on_image_ready(self, index, filename, qimg, daten):
        """
        Nimmt eine fertige Kachel entgegen - und baut sie nicht sofort.

        Gebaut wird gleich darauf aus einem Zeitgeber heraus. Der Grund:
        Dieses Signal kommt eingereiht aus dem Hintergrundlauf, und Qt
        arbeitet eingereihte Ereignisse auch mitten in anderen Arbeiten ab -
        etwa waehrend das Stilblatt auf alle Bedienelemente angewendet wird.
        Dabei entstuenden neue Widgets, waehrend Qt gerade seine Widget-Liste
        durchlaeuft: ein Absturz ohne Fehlermeldung. Mit gefuelltem
        Zwischenspeicher kommen die Kacheln so schnell, dass genau das
        regelmaessig zusammentraf.

        Ein Zeitgeber laeuft nicht aus dieser Abarbeitung heraus los,
        sondern erst wieder in der Ereignisschleife - dann ist Qt mit sich
        im Reinen.
        """
        self._kachel_warte.append((index, filename, qimg, daten))
        takt = getattr(self, '_kachel_takt', None)
        if takt is None:
            takt = self._kachel_takt = QtCore.QTimer(self)
            takt.setSingleShot(True)
            takt.timeout.connect(self._kacheln_abarbeiten)
        if not takt.isActive():
            takt.start(0)

    def _kacheln_abarbeiten(self):
        """Baut die inzwischen eingetroffenen Kacheln - in der Ruhe der
        Ereignisschleife, nicht verschachtelt in einer anderen Arbeit."""
        if getattr(self, '_thema_laeuft', False):
            self._kachel_takt.start(0)    # gleich noch einmal versuchen
            return
        warte, self._kachel_warte = self._kachel_warte, []
        for index, filename, qimg, daten in warte:
            try:
                self._kachel_bauen(index, filename, qimg, daten)
            finally:
                platz = getattr(self.gallery_worker, 'gegendruck', None)
                if platz is not None:
                    platz.release()

    def _kachel_bauen(self, index, filename, qimg, daten):
        luma = float(daten.get('luma', 0.0))
        is_keyframe = bool(daten.get('kf', False))
        widget = QtWidgets.QWidget()
        widget.setObjectName("tile")
        widget.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self._style_tile(widget, is_keyframe)
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setContentsMargins(4, 4, 4, 3)
        layout.setSpacing(1)
        lbl_img = QtWidgets.QLabel()
        lbl_img.setAlignment(QtCore.Qt.AlignCenter)
        layout.addWidget(lbl_img)
        lbl_txt = QtWidgets.QLabel(os.path.basename(filename))
        lbl_txt.setAlignment(QtCore.Qt.AlignCenter)
        lbl_txt.setWordWrap(True)
        # Der Stern ist das Keyframe-Kaestchen: anklicken markiert das Bild.
        chk_kf = QtWidgets.QCheckBox("")
        chk_kf.setObjectName("stern")
        chk_kf.setToolTip(self._t("Als Keyframe markieren", "Mark as keyframe"))
        if is_keyframe:
            chk_kf.setStyleSheet("color: #ffcc00; font-weight: bold; font-size: 10px;")
            lbl_txt.setStyleSheet("color: #ffcc00; font-weight: bold; font-size: 10px;")
        else:
            chk_kf.setStyleSheet("color: #888888; font-size: 10px;")
            lbl_txt.setStyleSheet("color: #cccccc; font-size: 10px;")
        chk_kf.setChecked(is_keyframe)
        chk_kf.toggled.connect(lambda checked, f=filename, l=lbl_txt, c=chk_kf: self._toggle_keyframe_status(checked, f, l, c))
        # Die Zeilennummer steht erst weiter unten an der Kachel; sie wird
        # deshalb beim Umschalten aus dem Widget gelesen, nicht hier
        # eingefangen - sonst waere sie zum Zeitpunkt dieser Zeile noch
        # gar nicht vergeben.
        chk_kf.toggled.connect(
            lambda checked, w=widget:
            self._style_tile(w, checked,
                             w.property("tile_row") == getattr(self, '_sel_row', -1)))
        chk_kf.toggled.connect(lambda _c: self._update_kf_buttons())
        chk_kf.toggled.connect(
            lambda _c: self._on_filter_keyframes(True)
            if self.btn_kf_filter.isChecked() else None)
        layout.addWidget(lbl_txt)
        # Unter dem Namen: links die Warnzeichen dieses Bildes, rechts der
        # Stern.
        fuss = QtWidgets.QHBoxLayout()
        fuss.setContentsMargins(2, 0, 2, 0)
        fuss.setSpacing(4)
        nummer = QtWidgets.QLabel(str(index + 1))
        nummer.setStyleSheet(f"color: {THEMES[self.theme]['dim']}; font-size: 10px;")
        nummer.setToolTip(self._t(f"Bild {index + 1}", f"Frame {index + 1}"))
        fuss.addWidget(nummer)
        t_k = THEMES[self.theme]
        if float(daten.get('clip', 0.0)) > CLIP_SCHWELLE_VORSCHAU:
            m = QtWidgets.QLabel("\u25b2")
            m.setStyleSheet(f"color: {t_k['warn']}; font-size: 11px;")
            if self.rb_raw.isChecked():
                m.setToolTip(self._t("Ausgefressene Lichter (vorläufig, aus dem "
                                     "Vorschaubild)", "Blown highlights "
                                     "(preliminary, from the preview)"))
            else:
                m.setToolTip(self._t("Ausgefressene Lichter", "Blown highlights"))
            fuss.addWidget(m)
        if float(daten.get('hl_bunt', 0.0)) > 0.15:
            m = QtWidgets.QLabel("\u25cf")
            m.setStyleSheet(f"color: {t_k['curves']['ev']}; font-size: 11px;")
            m.setToolTip(self._t("Verfärbte Lichter - Abhilfe: im Keyframe "
                                 "'Lichter rekonstruieren' einschalten",
                                 "Tinted highlights - remedy: switch on "
                                 "'reconstruct highlights' in a keyframe"))
            fuss.addWidget(m)
        fuss.addStretch()
        fuss.addWidget(chk_kf)
        layout.addLayout(fuss)
        item = QtWidgets.QListWidgetItem(self.list_widget)
        self.list_widget.addItem(item)
        self.list_widget.setItemWidget(item, widget)
        # Zeilennummer an der Kachel hinterlegen und alle ihre Teile
        # abhoeren, damit ein Klick die Zeile auswaehlt. Ohne das bliebe
        # currentRow() bei -1 und die Kachelknoepfe waeren immer gesperrt.
        zeile = len(self.tiles)
        widget.setProperty("tile_row", zeile)
        widget.installEventFilter(self)
        for kind in widget.findChildren(QtWidgets.QWidget):
            kind.installEventFilter(self)
        self.tiles.append({'item': item, 'widget': widget,
                           'img': lbl_img, 'qimg': qimg, 'qimg_kamera': qimg,
                           'chk': chk_kf, 'name': filename,
                           'engine_bild': None, 'quelle': 'kamera'})
        self._resize_tile(self.tiles[-1], self._tile_width())
        # Bei langen Serien halten nicht alle Kacheln ihr Bild im Speicher:
        # eine Kachel kostet samt Pixmap bis zu einem viertel Megabyte, bei
        # 40.000 Bildern waeren das mehrere Gigabyte (siehe _kachel_fenster).
        if len(self.tiles) > self.KACHEL_FENSTER:
            self._kachel_freigeben(self.tiles[-1 - self.KACHEL_FENSTER])
        self.frames_x.append(index)
        self.luma_history.append(luma)
        self.curves['wb'].append(float(daten.get('wb', 0.0)))
        self.curves['clip'].append(float(daten.get('clip', 0.0)))
        self._hl_werte.append(float(daten.get('hl_bunt', 0.0)))
        if is_keyframe:
            line = self._kf_linie(index)
            self.graph.addItem(line)
            self.kf_marker.append(line)
        if index % 25 == 0:
            self.plot_raw.setData(self.frames_x, self.luma_history)

    TILE_MIN = 104
    TILE_MAX = 240

    def _tile_width(self):
        rand = self.list_widget.spacing()
        breite = max(self.TILE_MIN, self.list_widget.viewport().width() - 4)
        spalten = max(1, int((breite - rand) // (self.TILE_MIN + rand)))
        kachel = int((breite - rand * (spalten + 1)) / spalten)
        return max(self.TILE_MIN, min(self.TILE_MAX, kachel))

    # So viele Kacheln halten ihr Bild im Arbeitsspeicher: das sichtbare
    # Fenster und ein Vorrat darum herum. Der Rest wird aus dem
    # Zwischenspeicher nachgeladen, sobald er in Sicht kommt.
    KACHEL_FENSTER = 150

    def _resize_tile(self, eintrag, breite, bild=True):
        """
        Bringt eine Kachel auf die neue Breite.

        bild=False setzt nur die Masse und laesst das Vorschaubild, wie es
        ist: Das Skalieren eines Bildes kostet ein Vielfaches davon, und
        bei tausend Kacheln sieht man ohnehin nur ein Dutzend. Die
        uebrigen holen es nach, sobald sie ins Fenster rollen
        (_kachel_fenster).
        """
        qimg = eintrag['qimg']
        bild_b = max(16, breite - 12)
        if qimg is None:
            # Noch nicht geladen: Platz freihalten, damit die Kachel beim
            # Nachladen nicht springt (Kachelbild ist 128 x 115).
            bild_h = int(bild_b * KACHEL_HOEHE_GESAMT / KACHEL_BREITE)
            eintrag['img'].setPixmap(QtGui.QPixmap())
            eintrag['img'].setFixedHeight(bild_h)
        elif qimg.width() > 0:
            bild_h = int(bild_b * qimg.height() / qimg.width())
        else:
            bild_h = bild_b
        if qimg is not None and bild:
            eintrag['img'].setPixmap(QtGui.QPixmap.fromImage(qimg).scaled(
                bild_b, bild_h, QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation))
        eintrag['breite'] = breite if (bild or qimg is None) else None
        gesamt = bild_h + 48
        eintrag['widget'].setFixedSize(breite, gesamt)
        eintrag['item'].setSizeHint(QtCore.QSize(breite, gesamt))

    @staticmethod
    def _kachel_zeigt_nichts(eintrag):
        """Ist die Bildflaeche dieser Kachel gerade leer?"""
        try:
            pm = eintrag['img'].pixmap()
        except (KeyError, AttributeError, RuntimeError):
            return False
        if pm is None:
            return True
        return bool(getattr(pm, 'isNull', bool)())

    def _kachel_freigeben(self, eintrag):
        """Gibt das Bild einer Kachel frei - es kommt bei Bedarf aus dem
        Zwischenspeicher zurueck (_kachel_laden). Engine-Bilder bleiben:
        es gibt nur wenige, und sie liegen nicht im Zwischenspeicher."""
        if eintrag is None or eintrag['qimg'] is None or eintrag['quelle'] == 'engine':
            return
        if not self._kachel_nachladbar(eintrag):
            return
        eintrag['qimg'] = None
        eintrag['qimg_kamera'] = None
        eintrag['img'].setPixmap(QtGui.QPixmap())
        # Die Kachel zeigt jetzt nichts mehr - das muss auch dort stehen,
        # wo nachgehalten wird, was schon gezeichnet ist. Sonst meldet sie
        # beim Zurueckrollen "fertig in dieser Breite" und bleibt leer.
        eintrag['breite'] = None

    def _kachel_nachladbar(self, eintrag):
        """Laesst sich das Kamerabild dieser Kachel wiederbeschaffen?"""
        speicher = getattr(self, '_kachel_cache', None)
        return speicher is not None and speicher.db is not None

    def _kachel_laden(self, eintrag):
        """Holt das Kamerabild einer Kachel aus dem Zwischenspeicher."""
        if eintrag is None or eintrag['qimg'] is not None:
            return
        speicher = getattr(self, '_kachel_cache', None)
        if speicher is None:
            return
        daten = speicher.bild_holen(speicher._schluessel(
            os.path.join(self.target_dir, *str(eintrag['name']).split("/"))))
        if not daten:
            return
        klein = bild_dekodieren(daten, cv2.IMREAD_COLOR)
        if klein is None:
            return
        kachel = np.ascontiguousarray(kachel_bauen(klein, self.roi_rel)[0])
        if not kachel_gueltig(kachel):
            return
        h, w, ch = kachel.shape
        qimg = QtGui.QImage(kachel.data, w, h, ch * w,
                            QtGui.QImage.Format_RGB888).copy()
        eintrag['qimg_kamera'] = qimg
        if eintrag['quelle'] == 'kamera':
            eintrag['qimg'] = qimg
            self._resize_tile(eintrag, self._tile_width())

    def _muell_einsammeln(self):
        """
        Aufraeumen nur im Hauptfaden - sonst stirbt ein Fenster im falschen.

        Python raeumt Ringe (Objekte, die sich gegenseitig halten) mit dem
        zyklischen Mülleinsammler weg, und der springt dort an, wo gerade
        viel erzeugt wird: auch mitten im Hintergrundlauf der Bildleiste,
        besonders beim Lesen aus dem Zwischenspeicher. Qt-Bedienelemente
        duerfen aber nur im Hauptfaden sterben. Ein Dialog, der ueber seine
        Lambdas einen Ring bildet - der Startdialog etwa -, wuerde sonst im
        Hintergrundfaden aufgeloest; danach steht in Qts Widget-Liste ein
        Zeiger ins Leere, und das naechste Anwenden des Stilblatts stuerzt
        ohne jede Fehlermeldung ab.

        Deshalb: automatisches Einsammeln aus, und regelmaessig von hier
        aus aufraeumen. Alles ohne Ring verschwindet weiterhin sofort,
        sobald niemand mehr hinsieht - daran aendert sich nichts.

        Im Pruefstand bleibt das Einsammeln an: Dort laeuft keine
        Ereignisschleife, der Zeitgeber kaeme also nie wieder dran, und
        die Ringe wuerden sich bis zum Ende des Laufs anhaeufen.
        """
        if not getattr(QtCore, 'PRUEFSTAND', False):
            gc.disable()
        self._muell_runde = 0
        self._muell_takt = QtCore.QTimer(self)
        self._muell_takt.timeout.connect(self._muell_runde_laufen)
        self._muell_takt.start(2000)

    def _muell_runde_laufen(self):
        """
        Alle zwei Sekunden die juengsten Objekte, einmal je Minute alles.

        Ein vollstaendiger Durchgang geht durch jedes Objekt im Programm.
        Bei einer langen Serie sind das Millionen, und er dauert dann
        hunderte Millisekunden - alle zwei Sekunden waere das ein
        regelmaessiges Stocken der Oberflaeche. Die juengste Generation
        kostet dagegen fast nichts und holt das meiste weg, auch die Ringe
        gerade geschlossener Dialoge.
        """
        self._muell_runde += 1
        if self._muell_runde % 30 == 0:
            gc.collect()
        else:
            gc.collect(0)

    def _fenster_bereich(self):
        """Von welcher bis zu welcher Kachel reicht das Sichtfenster samt
        Rand? (None, None), wenn es keine Kacheln gibt."""
        if not self.tiles:
            return None, None
        a, b = self._sichtbare_zeilen()
        if a is None:
            a, b = 0, min(len(self.tiles) - 1, 60)
        if b is None or b < a:
            b = min(len(self.tiles) - 1, a + 60)
        rand = max(20, self.KACHEL_FENSTER // 3)
        return max(0, a - rand), min(len(self.tiles) - 1, b + rand)

    def _kachel_fenster(self):
        """
        Haelt die Bilder der sichtbaren Kacheln im Speicher und gibt die
        weit entfernten frei. So bleibt die Bildleiste auch bei 40.000
        Bildern im Rahmen - und fuehlt sich beim Rollen gleich an.

        Hier wird auch nachgeholt, was eine Breitenaenderung an den nicht
        sichtbaren Kacheln ausgelassen hat.
        """
        if not self.tiles:
            return
        von, bis = self._fenster_bereich()
        breite = getattr(self, '_tile_last', 0)
        if breite:
            for i in range(von, bis + 1):
                eintrag = self.tiles[i]
                # Nachgezeichnet wird, was die falsche Breite hat - und was
                # ein Bild hat, aber keines zeigt. Der zweite Fall liess
                # sich frueher nur durch eine Breitenaenderung loesen: Die
                # Buchfuehrung sagte "fertig", die Kachel war leer, und
                # Hoch- und Runterrollen aenderte daran nichts.
                if (eintrag.get('breite') != breite
                        or (eintrag['qimg'] is not None
                            and self._kachel_zeigt_nichts(eintrag))):
                    self._resize_tile(eintrag, breite)
        if not self._kachel_nachladbar(self.tiles[0]):
            return
        for i in range(von, bis + 1):
            self._kachel_laden(self.tiles[i])
        weite = self.KACHEL_FENSTER
        for i in list(range(max(0, von - weite - 60), max(0, von - weite))) + \
                list(range(min(len(self.tiles), bis + weite),
                           min(len(self.tiles), bis + weite + 60))):
            self._kachel_freigeben(self.tiles[i])

    def _relayout_gallery(self):
        if not self.tiles:
            return
        breite = self._tile_width()
        if breite == getattr(self, '_tile_last', 0):
            return
        self._tile_last = breite
        # Nur was man sieht, bekommt gleich ein neu skaliertes Bild; der
        # Rest nur die Masse. Das Nachziehen uebernimmt _kachel_fenster.
        von, bis = self._fenster_bereich()
        self.list_widget.setUpdatesEnabled(False)
        try:
            for i, eintrag in enumerate(self.tiles):
                self._resize_tile(eintrag, breite, bild=(von <= i <= bis))
        finally:
            self.list_widget.setUpdatesEnabled(True)
        # Erst anordnen, dann nach dem Sichtfenster fragen: Vorher stehen
        # die Kacheln noch an ihren alten Plaetzen, und bei geaenderter
        # Spaltenzahl waeren es die falschen, die ein Bild bekommen.
        self.list_widget.doItemsLayout()
        self._kachel_fenster()
        self._band_timer.start()

    def _zeilen_abstand(self):
        """
        Abstand von einer Kachelreihe zur naechsten, in Pixeln.

        Aus der Lage der ersten Kachel und der ersten Kachel, die tiefer
        liegt - so stimmt er auch mit Rand und Zwischenraum.
        """
        oben = None
        for t in self.tiles:
            if t['item'].isHidden():
                continue
            r = self.list_widget.visualItemRect(t['item'])
            if oben is None:
                oben = r.top()
            elif r.top() > oben:
                return int(r.top() - oben)
        return 0

    def _gallerie_einrasten(self, wert=None):
        """
        Laesst die Bildleiste nur um ganze Reihen rollen.

        Die Kacheln stehen dadurch immer an denselben Plaetzen, beim Rollen
        wechselt nur ihr Inhalt - wie beim Daumenkino sieht man den Verlauf
        der Sequenz, statt die Bilder vorbeiziehen zu sehen.
        """
        if getattr(self, '_rastet', False):
            return
        sb = self.list_widget.verticalScrollBar()
        schritt = self._zeilen_abstand()
        if schritt <= 0:
            return
        wert = sb.value() if wert is None else int(wert)
        hoechst = sb.maximum()
        if wert >= hoechst:
            return
        ziel = min(hoechst, int(round(wert / float(schritt))) * schritt)
        if ziel != wert:
            self._rastet = True
            try:
                sb.setValue(ziel)
            finally:
                self._rastet = False

    def _gallerie_rad(self, delta):
        """Mausrad: eine Raste = eine Kachelreihe. Feine Schritte eines
        Touchpads werden gesammelt, bis eine ganze Raste voll ist."""
        schritt = self._zeilen_abstand()
        if schritt <= 0:
            return False
        self._rad_rest = getattr(self, '_rad_rest', 0) + int(delta)
        rasten = int(self._rad_rest / 120)
        if rasten:
            self._rad_rest -= rasten * 120
            sb = self.list_widget.verticalScrollBar()
            sb.setValue(sb.value() - rasten * schritt)
        return True

    def eventFilter(self, obj, event):
        if obj is self.list_widget.viewport() and event.type() == QtCore.QEvent.Resize:
            self._tile_timer.start(80)
        if (obj is self.list_widget.viewport()
                and event.type() == QtCore.QEvent.Wheel):
            try:
                delta = event.angleDelta().y()
            except Exception:
                delta = 0
            if delta and self._gallerie_rad(delta):
                return True
        typ = event.type()
        if typ in (QtCore.QEvent.MouseButtonPress,
                   QtCore.QEvent.MouseButtonDblClick):
            row = self._row_of_widget(obj)
            if row is not None:
                if row != self.list_widget.currentRow():
                    self.list_widget.setCurrentRow(row)
                else:
                    # Gleiche Zeile: currentRowChanged feuert nicht, die
                    # Knoepfe muessen trotzdem stimmen.
                    self._update_kf_buttons()
                if (typ == QtCore.QEvent.MouseButtonDblClick
                        and self.btn_kf_edit.isEnabled()):
                    QtCore.QTimer.singleShot(0, self._open_quick_dialog)
        # Nicht abfangen: das Kaestchen und die Kachel sollen den Klick
        # weiterhin bekommen.
        return super().eventFilter(obj, event)

    def _toggle_keyframe_status(self, checked, filename, lbl_txt, chk_kf):
        full_path = os.path.join(self.target_dir, filename)
        arp_path = sidecar(full_path)
        if checked:
            lbl_txt.setStyleSheet("color: #ffcc00; font-weight: bold; font-size: 10px;")
            chk_kf.setStyleSheet("color: #ffcc00; font-weight: bold; font-size: 10px;")
        else:
            lbl_txt.setStyleSheet("color: #cccccc; font-size: 10px;")
            chk_kf.setStyleSheet("color: #888888; font-size: 10px;")
        if getattr(self, '_sterne_sync', False):
            return      # nur Anzeige nachziehen - die Dateien stimmen schon
        # Rank im INI-Profil nur bei ART/RawTherapee. Bei Darktable wuerde
        # write_arp_dict ein Belichtungsmodul in den Verlauf schreiben.
        if eng('kind') == 'ini' and os.path.exists(arp_path):
            arp_data = read_arp_dict(arp_path)
            for sec in arp_data:
                arp_data[sec].pop('Rank', None)
                arp_data[sec].pop('Rating', None)
            arp_data.setdefault('General', {})['Rank'] = '5' if checked else '0'
            try:
                write_arp_dict(arp_path, arp_data)
            except OSError as fehler:
                self._on_log("> " + self._t(f"FEHLER: {fehler}", f"ERROR: {fehler}"))
        # Die Bewertung in die .xmp des Bildes - bei Darktable ist das die
        # Begleitdatei selbst, sonst eine Zusatzdatei. bewertung_schreiben
        # aendert in einer vorhandenen Datei nur die Bewertung.
        # Lightroom: die Bewertung gehoert in dessen XMP (BILD.xmp) - dort
        # sieht Lightroom sie, und dort sucht Purelapse den Keyframe.
        try:
            if eng('kind') == 'rapidraw':
                # RapidRAW fuehrt die Sterne in seiner .rrdata
                rr_bewertung_schreiben(arp_path, 5 if checked else 0)
            else:
                bewertung_schreiben(arp_path if eng('kind') == 'lightroom'
                                    else f"{full_path}.xmp", 5 if checked else 0)
        except OSError as fehler:
            self._on_log("> " + self._t(f"FEHLER: {fehler}", f"ERROR: {fehler}"))
        if checked:
            # Neues Keyframe: zeigen, was die Engine daraus macht
            self._entwickelte_zeigen(nur=[filename])
        if eng('kind') == 'darktable' and not getattr(self, '_dt_stern_gemeldet', False):
            # Einmal je Programmlauf: sonst wundert man sich, warum die
            # Sterne in Darktable nicht auftauchen.
            self._dt_stern_gemeldet = True
            self._on_log("> " + self._t("HINWEIS: ", "NOTE: ")
                         + DT_STERNE_HINWEIS['en' if self.lang == 'en' else 'de'])
        self._recount_keyframes()

    def _sterne_abgleichen(self):
        """
        Liest die Keyframe-Sterne der Bildleiste neu aus den Begleitdateien.

        Ob ein Bild Keyframe ist, haengt von der Engine ab: bei RawTherapee
        und ART zaehlt auch "Rank=5" im Profil, bei Darktable nur die .xmp.
        Nach einem Engine-Wechsel zeigte die Bildleiste sonst noch die alten
        Sterne, waehrend Zaehler und Entwicklung schon die neuen nahmen -
        oben "8 Keyframes", im Filter 4. Geschrieben wird dabei nichts.
        Rueckgabe: Zahl der geaenderten Sterne.
        """
        if not self.target_dir or not self.tiles:
            return 0
        anders = 0
        self._sterne_sync = True
        try:
            for t in self.tiles:
                chk, name = t.get('chk'), t.get('name')
                if chk is None or not name:
                    continue
                ist = check_is_keyframe(sidecar(os.path.join(self.target_dir, name)))
                if chk.isChecked() != ist:
                    chk.setChecked(ist)
                    anders += 1
        finally:
            self._sterne_sync = False
        return anders

    def _kf_linien_neu(self):
        """
        Zeichnet die Keyframe-Linien im Diagramm nach dem Stand der Sterne
        in der Bildleiste neu.

        Bisher entstanden die Linien nur beim Einlesen. Ein Stern, der
        danach gesetzt oder entfernt wurde, erschien im Diagramm erst nach
        "Aktualisieren" - oder gar nicht, wenn das Einlesen zwischendurch
        auf einen Teil der Bilder beschraenkt war.
        """
        if not hasattr(self, 'graph'):
            return
        for m in getattr(self, 'kf_marker', []):
            try:
                self.graph.removeItem(m)
            except Exception:
                pass
        self.kf_marker = []
        for i, t in enumerate(getattr(self, 'tiles', [])):
            chk = t.get('chk')
            if chk is None or not chk.isChecked() or i >= len(self.frames_x):
                continue
            line = self._kf_linie(self.frames_x[i])
            self.graph.addItem(line)
            self.kf_marker.append(line)

    def _recount_keyframes(self):
        self._kf_linien_neu()
        count = 0
        files = self._nef_files if self.rb_raw.isChecked() else self._jpg_files
        for f in files:
            if check_is_keyframe(sidecar(f)):
                count += 1
        num_jpg = len(self._jpg_files)
        num_nef = len(self._nef_files)
        key_text = (self._t(f" | ★ {count} bearbeitete Keyframes",
                            f" | ★ {count} edited keyframes") if count > 0
                    else self._t(" | Keine Keyframes ausgewählt", " | No keyframes selected"))
        self.lbl_count.setText(self._t(f"Gefunden: {num_jpg} JPG(s) und {num_nef} NEF(s)",
                                       f"Found: {num_jpg} JPG(s) and {num_nef} NEF(s)") + key_text)
        self._kf_count = count
        self._masken_status()
        self._spuren_status()
        if hasattr(self, 'btn_start'):
            self._update_steps()
            self._update_summary()

    def _spur_reihe(self):
        """Dateistaemme der Arbeitsbilder in Serienreihenfolge."""
        try:
            return [datei_stamm(f) for f in self._arbeitsdateien(self.rb_raw.isChecked())]
        except Exception:
            return [datei_stamm(f) for f in (self._nef_files or self._jpg_files or [])]

    def _spuren_status(self):
        """Zeile im Kasten Keyframes: wo Star Trails beginnen und enden."""
        if not hasattr(self, 'lbl_sternspuren'):
            return
        d = sternspuren_laden(self.target_dir)
        self.lbl_sternspuren.setVisible(d is not None)
        if d is not None:
            self.lbl_sternspuren.setText(sternspuren_text(d, self._spur_reihe(), self.lang != 'en'))
            self.lbl_sternspuren.setToolTip(self._t(
                "Star Trails setzen oder entfernen: den Start- bzw. End-Keyframe wählen und "
                "„Keyframe einstellen…“ öffnen.",
                "Set or remove star trails: select the start or end keyframe and open "
                "“Edit keyframe…”."))

    def _masken_modus(self):
        """Gewaehlte Maskenfuehrung - 'aus', wenn die Engine sie nicht kann."""
        if not hasattr(self, 'cmb_masken') or not masken_unterstuetzt(engine_key()):
            return 'aus'
        return MASKEN_MODI[max(0, min(len(MASKEN_MODI) - 1, self.cmb_masken.currentIndex()))]

    def _maskenbahn_ansehen(self):
        """Zeigt, wie die Masken ueber die Bilder wandern (vor Pass 2)."""
        dateien = self._nef_files if self.rb_raw.isChecked() else []
        if not dateien or self._masken_modus() == 'aus':
            return
        dlg = MaskenBahnDialog(self, dateien, self._masken_modus(), self.lang)
        dlg.exec_()

    def _on_masken_changed(self, *_):
        self._optionen_merken()
        self._masken_status()
        if hasattr(self, 'btn_start'):
            self._update_summary()

    def _masken_status(self):
        """
        Unter dem Schalter: welche Masken in den Keyframes stehen und ob sie
        so gefuehrt werden, wie gewaehlt. Bei Engines ohne Maskenfuehrung
        ist der Schalter ausgegraut.
        """
        if not hasattr(self, 'cmb_masken'):
            return
        kann = masken_unterstuetzt(engine_key())
        for w in (self.cmb_masken, self.lbl_masken_titel):
            w.setEnabled(kann)
        self.btn_maskenbahn.setEnabled(False)
        if not kann:
            self.lbl_masken.setText(self._t(
                f"Für alle Engines außer Lightroom – bei {eng('label')} "
                "bleiben die Masken wie bisher.",
                f"For all engines except Lightroom – with {eng('label')} "
                "masks stay as before."))
            self.lbl_masken.setVisible(self.cmb_masken.currentIndex() > 0)
            return
        modus = self._masken_modus()
        if modus == 'aus':
            self.lbl_masken.setVisible(False)
            return
        dateien = self._nef_files if self.rb_raw.isChecked() else []
        kf = [(i, strip_rank(read_arp_dict(sidecar(f)))) for i, f in enumerate(dateien)
              if check_is_keyframe(sidecar(f))]
        masse = bild_masse(dateien[0]) if (kf and engine_key() in ('rt', 'art', 'dt')) else None
        plan = masken_planen(kf, modus, masse) if kf else {'bericht': []}
        mindest = MASKEN_MINDEST[modus]
        if not dateien:
            text = self._t("Die Bilder werden eingelesen …", "Reading the images …")
        elif not kf:
            text = self._t("Noch keine Keyframes markiert – Masken werden von Keyframe zu "
                           "Keyframe geführt.",
                           "No keyframes marked yet – masks are guided from keyframe "
                           "to keyframe.")
        elif not plan['bericht']:
            text = self._t(
                "In den Keyframes steht noch keine Formmaske. Geführt werden: "
                f"{MASKEN_ARTEN[engine_key()][0]}.",
                "The keyframes contain no shape mask yet. Guided are: "
                f"{MASKEN_ARTEN[engine_key()][1]}.")
        else:
            zeilen = []
            for z in plan['bericht']:
                if z['gefuehrt']:
                    zeilen.append(self._t(
                        f"✓ „{z['name']}“: {z['keyframes']} Keyframes – "
                        + ("folgt einem Bogen" if modus == 'bogen' else "wandert gerade mit")
                        + (" (am Namen erkannt)" if z.get('am_namen') else "")
                        + (" (einzige Maske dieser Art)" if z.get('an_art') else ""),
                        f"✓ “{z['name']}”: {z['keyframes']} keyframes – "
                        + ("follows an arc" if modus == 'bogen' else "moves in a straight line")
                        + (" (matched by name)" if z.get('am_namen') else "")
                        + (" (only mask of its kind)" if z.get('an_art') else "")))
                else:
                    zeilen.append(self._t(
                        f"– „{z['name']}“: nur {z['keyframes']} Keyframe(s) hintereinander – "
                        f"braucht mindestens {mindest}, bleibt wie ohne Führung",
                        f"– “{z['name']}”: only {z['keyframes']} consecutive keyframe(s) – "
                        f"needs at least {mindest}, stays as without guiding"))
            text = "\n".join(zeilen)
        self.lbl_masken.setText(text)
        self.lbl_masken.setVisible(True)
        self.btn_maskenbahn.setEnabled(any(z['gefuehrt'] for z in plan['bericht']))

    def _entwickelte_zeigen(self, nur=None):
        """
        Zeigt in der Bildleiste, was die Engine aus den Bildern macht (siehe
        BildleisteEntwickelt). Laeuft im Hintergrund; bis ein Bild fertig
        ist, bleibt das Kamerabild stehen. nur: Dateinamen, sonst alle.
        """
        if not self.target_dir or not getattr(self, 'tiles', None):
            return
        if not self.rb_raw.isChecked() or not self._nef_files:
            return
        faeden = [f for f in getattr(self, '_bl_faeden', []) if f.isRunning()]
        if nur is None:
            for f in faeden:
                f.abbrechen()
        lauf = getattr(self, '_galerie_lauf', 0)
        faden = BildleisteEntwickelt(self.target_dir, self._nef_files, self.roi_rel,
                                     cli=self.txt_art_path.text().strip(), nur=nur)
        faden.bild.connect(
            lambda name, qimg, quelle: self._on_entwickelt_bild(name, qimg, quelle)
            if lauf == getattr(self, '_galerie_lauf', 0) else None)
        faden.bestand.connect(
            lambda namen: self._kamerabilder_zurueck(namen)
            if lauf == getattr(self, '_galerie_lauf', 0) else None)
        faeden.append(faden)
        self._bl_faeden = faeden
        faden.start()

    def _kamerabilder_zurueck(self, behalten=()):
        """Kacheln, deren Engine-Bild nicht mehr gilt, zeigen wieder das
        Kamerabild (behalten: Namen, die ein aktuelles Engine-Bild haben)."""
        von, bis = self._fenster_bereich()
        for nr, eintrag in enumerate(self.tiles):
            if eintrag.get('name') in behalten:
                continue
            if eintrag.get('quelle') != 'engine':
                continue
            eintrag['quelle'] = 'kamera'
            eintrag['engine_bild'] = None
            eintrag['qimg'] = eintrag.get('qimg_kamera')
            if eintrag['qimg'] is None:
                self._kachel_laden(eintrag)
            self._resize_tile(eintrag, self._tile_width(),
                              bild=(von is not None and von <= nr <= bis))
            eintrag['img'].setToolTip("")

    def _on_entwickelt_bild(self, name, qimg, quelle):
        """Ein Bild der Engine ersetzt das Kamerabild in seiner Kachel."""
        for eintrag in self.tiles:
            if eintrag.get('name') != name:
                continue
            eintrag['engine_bild'] = qimg
            eintrag['quelle'] = 'engine'
            eintrag['qimg'] = qimg
            self._resize_tile(eintrag, self._tile_width())
            eintrag['img'].setToolTip(
                self._t("Entwickelt in Pass 2 (aktueller Stand)",
                        "Developed in pass 2 (current state)")
                if quelle == 'pass2' else
                self._t(f"Von {eng('label')} entwickelt (Keyframe)",
                        f"Developed by {eng('label')} (keyframe)"))
            break

    def _on_finished_loading(self):
        self._status_zeigen()
        # Der Lader hat gerade seine Eintraege geschrieben - jetzt sieht die
        # Oberflaeche sie auch.
        if getattr(self, '_kachel_cache', None) is not None:
            self._kachel_cache.schliessen()
        self._kachel_cache = VorschauSpeicher(self.target_dir, schreiben=False)
        self._kachel_fenster()
        if getattr(self, 'lade_schirm', None) is not None:
            self.lade_schirm.hide()
        self._apply_theme(self.theme)
        self._redraw_graph()
        self._pruefe_lichter()
        self._update_kf_buttons()
        self._kf_linien_neu()
        self._bereich_zeigen()
        self._band_timer.start()
        self.progress.setValue(0)
        self.lbl_status.setText(self._t("Bereit.", "Ready."))
        self._entwickelte_zeigen()

    def _pruefe_lichter(self):
        """Vorlaeufige Lichterwarnung aus den Vorschaubildern."""
        anzahl, gesamt, schlimmste = lichter_auswerten(
            self.curves.get('clip', []), CLIP_SCHWELLE_VORSCHAU)
        self._zeige_lichter(anzahl, gesamt, schlimmste, quelle='vorschau')
        self._pruefe_farbstich()

    def _pruefe_farbstich(self):
        """
        Meldet verfaerbte Lichter ueber die ganze Sequenz.

        Ein rosa Sonnenball ist kein Einzelfall - wenn er in einem Bild
        auftritt, steht er meist in Dutzenden. Deshalb gehoert die Zahl
        neben die Lueckenmeldung und nicht nur in den Keyframe-Dialog.
        """
        werte = getattr(self, '_hl_werte', [])
        betroffen = [i for i, v in enumerate(werte) if v > 0.15]
        self._last_farbstich = (len(betroffen), len(werte), betroffen[:25])
        if not werte or not betroffen:
            self.lbl_farbstich.setVisible(False)
            return
        n, ges = len(betroffen), len(werte)
        self.lbl_farbstich.setText(self._t(
            f"⚠ {n} Bilder mit verfärbten Lichtern",
            f"⚠ {n} frames with tinted highlights"))
        self.lbl_farbstich.setToolTip(self._t(
            f"In {n} von {ges} Bildern sind die hellsten Stellen farbig "
            "statt weiß - der rosa Sonnenball.\n\n"
            "Im Kern der Sonne steht Grün zuerst am Anschlag, und die "
            "Faktoren des Weißabgleichs heben Rot und Blau danach weiter "
            "an. Eine negative Belichtungskorrektur hilft dagegen nicht.\n\n"
            "Abhilfe: ein Bild als Keyframe markieren, "
            "\u201eKeyframe einstellen\u201c öffnen und dort "
            "\u201eLichter rekonstruieren\u201c einschalten. Die "
            "Interpolation trägt das auf die ganze Sequenz.\n\n"
            f"Betroffen ab Bild: {', '.join(str(i) for i in betroffen[:25])}"
            + (" ..." if n > 25 else ""),
            f"In {n} of {ges} frames the brightest areas are coloured "
            "instead of white - the pink sun disc.\n\nIn the sun's core "
            "green saturates first, and the white balance factors then "
            "lift red and blue further. Negative exposure compensation "
            "does not help.\n\nRemedy: mark a frame as a keyframe, open "
            "\u201cEdit keyframe\u201d and switch on \u201creconstruct "
            "highlights\u201d. Interpolation carries it across the "
            "sequence.\n\n"
            f"Affected from frame: {', '.join(str(i) for i in betroffen[:25])}"
            + (" ..." if n > 25 else "")))
        t = THEMES[self.theme]
        self.lbl_farbstich.setStyleSheet(
            f"color: {t['warn']}; border: 1px solid {t['warn']};"
            " border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        self.lbl_farbstich.setVisible(True)
        self._on_log("purelapse@engine:~$ " + self._t(
            f"{n} von {ges} Bildern haben verfärbte Lichter. Abhilfe: in "
            "einem Keyframe 'Lichter rekonstruieren' einschalten.",
            f"{n} of {ges} frames have tinted highlights. Remedy: switch "
            "on 'reconstruct highlights' in a keyframe."))

    def _on_clip_report(self, anzahl, gesamt, schlimmste):
        """Genaue Lichterwarnung aus den Messwerten von Pass 1."""
        self._zeige_lichter(anzahl, gesamt, [tuple(x) for x in schlimmste],
                            quelle='raw')

    def _zeige_lichter(self, anzahl, gesamt, schlimmste, quelle):
        """
        Fuellt das Infofeld neben der Lueckenmeldung.

        quelle='vorschau' kommt aus dem eingebetteten JPEG und ist nur ein
        Hinweis; quelle='raw' kommt aus der Messung der Sensordaten und ist
        belastbar. Der Unterschied steht im Hinweistext, damit eine
        vorlaeufige Warnung nicht fuer eine Diagnose gehalten wird.
        """
        self._last_clip = (anzahl, gesamt, schlimmste, quelle)
        if not gesamt:
            self.lbl_clip.setVisible(False)
            return
        anteil = 100.0 * anzahl / gesamt
        genau = (quelle == 'raw')
        # Eine reine JPG-Serie hat weder Sensordaten noch einen Pass 1: Was
        # hier gemessen wird, ist schon das Endgueltige.
        nur_jpg = not genau and not self.rb_raw.isChecked()
        if anzahl == 0:
            kurz = self._t("·  Lichter in Ordnung", "·  highlights fine")
            tip = self._t(
                "Kein Bild hat nennenswert ausgefressene Lichter."
                + ("\nGemessen an den Sensordaten in 16 Bit." if genau else
                   "\nGemessen an den JPGs selbst." if nur_jpg else
                   "\nGemessen an den Vorschaubildern der Kamera."),
                "No frame has noticeably blown highlights."
                + ("\nMeasured on the 16-bit sensor data." if genau else
                   "\nMeasured on the JPGs themselves." if nur_jpg else
                   "\nMeasured on the camera preview images."))
            self._clip_warn = False
        else:
            kurz = self._t(
                (f"⚠ {anzahl} Bild mit ausgefressenen Lichtern" if anzahl == 1
                 else f"⚠ {anzahl} Bilder mit ausgefressenen Lichtern"),
                (f"⚠ {anzahl} frame with blown highlights" if anzahl == 1
                 else f"⚠ {anzahl} frames with blown highlights"))
            if not genau and not nur_jpg:
                kurz += self._t(" (vorläufig)", " (provisional)")
            liste = "\n".join(
                self._t(f"Bild {i}: {100.0 * v:.1f} % der Pixel geklippt",
                        f"frame {i}: {100.0 * v:.1f} % of pixels clipped")
                for i, v in schlimmste)
            if genau:
                erklaerung = self._t(
                    f"{anzahl} von {gesamt} Bildern ({anteil:.0f} %) haben mehr als "
                    f"{100 * CLIP_SCHWELLE_RAW:.1f} % geklippte Pixel.\n"
                    "Gemessen an den Sensordaten in 16 Bit und linearem Licht - "
                    "diese Lichter sind wirklich verloren und lassen sich auch "
                    "durch eine negative Belichtungskorrektur nicht "
                    "zurückholen.\n"
                    "Für den Deflicker ist das unschädlich: die Messung "
                    "lässt ausgebrannte Stellen samt schmalem Saum aus, "
                    "solange mindestens ein Fünftel des Bildes übrig bleibt.",
                    f"{anzahl} of {gesamt} frames ({anteil:.0f} %) have more than "
                    f"{100 * CLIP_SCHWELLE_RAW:.1f} % clipped pixels.\n"
                    "Measured on the 16-bit sensor data in linear light - these "
                    "highlights are genuinely lost and cannot be brought back "
                    "by negative exposure compensation.\n"
                    "For the deflicker this is harmless: the measurement leaves "
                    "clipped areas out, together with a narrow seam, as long as "
                    "at least a fifth of the frame remains.")
            elif nur_jpg:
                erklaerung = self._t(
                    f"{anzahl} von {gesamt} Bildern ({anteil:.0f} %) haben mehr als "
                    f"{100 * CLIP_SCHWELLE_VORSCHAU:.0f} % geklippte Pixel.\n"
                    "Gemessen an den JPGs selbst - was dort weiß ist, hat keine "
                    "Zeichnung mehr und lässt sich nicht zurückholen.\n"
                    "Für den Deflicker ist das unschädlich: Die Messung lässt "
                    "ausgebrannte Stellen aus.",
                    f"{anzahl} of {gesamt} frames ({anteil:.0f} %) have more than "
                    f"{100 * CLIP_SCHWELLE_VORSCHAU:.0f} % clipped pixels.\n"
                    "Measured on the JPGs themselves - what is white there has no "
                    "detail left and cannot be brought back.\n"
                    "For the deflicker this is harmless: the measurement leaves "
                    "clipped areas out.")
            else:
                erklaerung = self._t(
                    f"{anzahl} von {gesamt} Bildern ({anteil:.0f} %) haben mehr als "
                    f"{100 * CLIP_SCHWELLE_VORSCHAU:.0f} % geklippte Pixel im "
                    "Vorschaubild.\n"
                    "Gemessen am eingebetteten JPEG der Kamera. Das ist die "
                    "Kamera-Entwicklung und klippt früher als die Sensordaten - "
                    "im RAW steckt oft noch Zeichnung.\n"
                    "Pass 1 misst es genau und ersetzt diese Angabe.",
                    f"{anzahl} of {gesamt} frames ({anteil:.0f} %) have more than "
                    f"{100 * CLIP_SCHWELLE_VORSCHAU:.0f} % clipped pixels in the "
                    "preview image.\n"
                    "Measured on the camera's embedded JPEG, which clips earlier "
                    "than the sensor data - the RAW often still holds detail.\n"
                    "Pass 1 measures it precisely and replaces this figure.")
            tip = erklaerung + "\n\n" + self._t("Stärkste Fälle:",
                                                 "Worst cases:") + "\n" + liste
            self._clip_warn = True
            self._on_log("purelapse@engine:~$ " + kurz.replace("⚠ ", "") +
                         " - " + erklaerung.replace("\n", " "))
        self.lbl_clip.setText(kurz)
        self.lbl_clip.setToolTip(tip)
        self._style_clip()
        self.lbl_clip.setVisible(True)

    def _style_clip(self):
        t = THEMES[self.theme]
        if getattr(self, '_clip_warn', False):
            self.lbl_clip.setStyleSheet(
                f"color: {t['warn']}; border: 1px solid {t['warn']};"
                " border-radius: 9px; padding: 1px 9px; font-weight: bold;")
        else:
            self.lbl_clip.setStyleSheet(f"color: {t['dim']};")

    def _on_smooth_changed(self, val):
        lin = max(0, min(100, int(round((val - 85) / 15.0 * 100))))
        if lin >= 100:
            self.lbl_smooth_val.setText(self._t("100% · reine Gerade", "100% · straight line"))
        elif lin > 0:
            self.lbl_smooth_val.setText(f"{val}% · " + self._t(f"Gerade zu {lin}%", f"{lin}% straight line"))
        else:
            self.lbl_smooth_val.setText(f"{val}%")
        self._redraw_graph()

    def _on_ev_changed(self, val):
        ev = val / 10.0
        self.lbl_ev_val.setText(f"{ev:+.1f} EV")
        self._redraw_graph()

    def _redraw_graph(self):
        if len(self.luma_history) < 2:
            return
        # Ein Kreis je Messpunkt ergibt bei langen Sequenzen ein breites
        # Band statt einer Kurve. Ab SYMBOL_GRENZE nur noch die Linie -
        # die Punkte liegen dann ohnehin dichter als ein Pixel.
        self._setze_symbole(len(self.luma_history) <= SYMBOL_GRENZE)
        self.plot_raw.setData(self.frames_x, self.luma_history)
        self.plot_band.setData(self.frames_x, self.luma_history)
        scene_int = self.cmb_scene.currentIndex() + 1
        smooth_val = self.slider_smooth.value()
        ev_val = self.slider_ev.value() / 10.0
        smoothed = two_pass_smooth(np.array(self.luma_history), is_sunset_sunrise_mode=scene_int, smooth_amount=smooth_val)
        smoothed = smoothed * (2 ** ev_val)
        self.plot_smooth.setData(self.frames_x, smoothed)
        self.plot_schein.setData(self.frames_x, smoothed)
        self._draw_extra_curves()
        self._nacht_aktualisieren()

    def _kf_linie(self, index):
        """
        Senkrechte Marke fuer ein Keyframe.

        Zwei Pixel breit statt einem und mit einem Stern am oberen Rand:
        eine duenne gestrichelte Linie geht zwischen Gitternetz und
        Kurven unter, besonders im hellen Farbschema.
        """
        farbe = THEMES[self.theme]['curves']['kf']
        return pg.InfiniteLine(
            pos=index, angle=90, pen=stift(blass(farbe, 0.32), 2),
            label="★", labelOpts={'position': 0.96, 'color': farbe,
                                  'fill': blass(farbe, 0.18), 'movable': False})

    def _setze_symbole(self, an):
        """Punktsymbole der Messkurve ein- oder ausschalten."""
        if getattr(self, '_symbole_an', None) == an:
            return
        self._symbole_an = an
        farbe = THEMES[self.theme]['curves']['raw']
        try:
            if an:
                self.plot_raw.setSymbol('o')
                self.plot_raw.setSymbolSize(4)
                self.plot_raw.setSymbolBrush(blass(farbe, 0.65))
            else:
                self.plot_raw.setSymbol(None)
        except (AttributeError, TypeError):
            pass

    def _draw_extra_curves(self):
        if not self.extra_plots:
            return
        x = self.frames_x
        n = len(x)

        def vorbereiten(name):
            werte = self.curves.get(name) or []
            if len(werte) < 2:
                return None
            v = np.array(werte[:n], dtype=np.float64)
            if v.size < n:
                v = np.concatenate([v, np.full(n - v.size, np.nan)])
            if name in ('ev', 'interval'):
                gut = v[np.isfinite(v)]
                if gut.size < 2:
                    return None
                if name == 'interval':
                    v = np.log2(np.maximum(v, 1e-6) / max(np.median(gut), 1e-6))
                else:
                    v = v - np.median(gut)
            return v

        for name, kurve in self.extra_plots.items():
            sichtbar = self.curve_toggles[name].isChecked()
            v = vorbereiten(name) if sichtbar else None
            if v is None:
                kurve.setData([], [])
            else:
                kurve.setData(np.asarray(x[:v.size], dtype=np.float64), v)
        self._update_sun_markers()

    def _sichtbare_zeilen(self):
        """
        Erste und letzte Zeile, die in der Bildleiste gerade zu sehen ist.

        Die Kacheln liegen in Bildreihenfolge; es genuegt deshalb, von vorn
        zu gehen und aufzuhoeren, sobald eine Kachel unterhalb des
        sichtbaren Ausschnitts liegt. Ausgeblendete Kacheln (Keyframe-
        Filter) zaehlen nicht.
        """
        try:
            hoehe = int(self.list_widget.viewport().height())
        except (TypeError, ValueError):
            return None, None
        erste = letzte = None
        for i, t in enumerate(self.tiles):
            eintrag = t['item']
            if eintrag.isHidden():
                continue
            r = self.list_widget.visualItemRect(eintrag)
            if r.bottom() < 0:
                continue
            if r.top() > hoehe:
                break
            if erste is None:
                erste = i
            letzte = i
        return erste, letzte

    def _update_sicht_band(self):
        """Schiebt den Streifen im Diagramm auf den sichtbaren Bereich."""
        if self.sicht_band is None:
            return
        erste, letzte = self._sichtbare_zeilen()
        n = len(self.frames_x)
        if erste is None or n == 0:
            self.sicht_band.setVisible(False)
            return
        a = self.frames_x[min(erste, n - 1)] - 0.5
        b = self.frames_x[min(letzte, n - 1)] + 0.5
        self.sicht_band.setRegion((a, b))
        self.sicht_band.setVisible(True)

    def _style_sicht_band(self):
        """Faerbt den Streifen passend zum Farbschema."""
        if self.sicht_band is None:
            return
        t = THEMES[self.theme]
        # Im dunklen Schema heller, im hellen dunkler als der Grund -
        # jeweils die Schriftfarbe, stark durchscheinend.
        r, g, b = _rgb(t['text'])
        try:
            self.sicht_band.setBrush(pg.mkBrush(r, g, b, 34))
            for linie in self.sicht_band.lines:
                linie.setPen(pg.mkPen((r, g, b, 90), width=1))
        except Exception:
            pass

    def _on_graph_scene_clicked(self, ereignis):
        """Klick ins Diagramm: das Bild an dieser Stelle auswaehlen."""
        try:
            vb = self.graph.plotItem.vb
            pos = ereignis.scenePos()
            if not vb.sceneBoundingRect().contains(pos):
                return
            x = float(vb.mapSceneToView(pos).x())
        except Exception:
            return
        n = len(self.frames_x)
        if n == 0:
            return
        # naechstgelegenes Bild; frames_x ist aufsteigend
        idx = min(range(n), key=lambda i: abs(self.frames_x[i] - x))
        if 0 <= idx < self.list_widget.count():
            eintrag = self.list_widget.item(idx)
            if eintrag is not None and eintrag.isHidden():
                return        # durch den Keyframe-Filter ausgeblendet
            self.list_widget.setCurrentRow(idx)
            self.list_widget.scrollToItem(eintrag)

    def _on_graph_clicked(self, item, points):
        if not points:
            return
        idx = int(points[0].pos().x())
        if 0 <= idx < self.list_widget.count():
            self.list_widget.setCurrentRow(idx)
            self.list_widget.scrollToItem(self.list_widget.item(idx))

    def _codec_available(self, idx):
        """Fragt den Selbsttest, mit Zwischenspeicher je Programmlauf."""
        if idx in self._codec_probe:
            return self._codec_probe[idx]
        crf = ["16", "20", "23", "28"][max(0, min(3, self.cmb_quality.currentIndex()))]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            ok, grund = probe_encoder(idx, crf=crf)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._codec_probe[idx] = (ok, grund)
        return ok, grund

    def _codec_ausweich(self, idx):
        """
        Der beste Codec, der statt des gescheiterten wirklich laeuft.

        Jeder Kandidat wird vorher geprueft - sonst wuerde das Fenster
        einen Ausweg anbieten, der genauso wenig funktioniert. Antwortet
        keiner, bleibt der eingetragene Rueckfall auf den Prozessor.
        """
        for kandidat in codec_ausweichkette(idx):
            if not codec_def(kandidat)['hw']:
                return kandidat          # Prozessor laeuft immer
            if self._codec_available(kandidat)[0]:
                return kandidat
        return codec_def(idx)['fb']

    def _codec_fallback_text(self, idx, grund, fb_idx=None):
        """Meldung, die den Fehlschlag erklaert, ohne FFmpeg zu zitieren."""
        grund = probe_grund_text(grund, self.lang)
        c = codec_def(idx)
        fb = codec_def(c['fb'] if fb_idx is None else fb_idx)
        art = {'nvenc': self._t("die NVIDIA-Grafikkarte", "the NVIDIA graphics card"),
               'qsv': self._t("Intel QuickSync", "Intel QuickSync"),
               'vaapi': self._t("die Grafikkarte (VAAPI)", "the graphics card (VAAPI)")}
        wer = art.get(c['hw'], self._t("die Grafikkarte", "the graphics card"))
        ursache = self._t("Häufigste Ursache ist ein Grafiktreiber, der nicht zur "
                          "FFmpeg-Fassung passt.",
                          "The usual cause is a graphics driver that does not match "
                          "this FFmpeg build.")
        gefunden = treiber_diagnose(c['hw'], lang=self.lang)
        if gefunden:
            # Konkret nachgesehen schlaegt jede Vermutung.
            ursache = gefunden
        elif dri_rechte_fehlen(c['hw']):
            # Die Karte ist da, die Geraetedatei auch - nur aufmachen darf
            # dieser Benutzer sie nicht. Das sieht in FFmpegs Meldung
            # genauso aus wie eine fehlende Laufzeit.
            ursache = self._t(
                "Die Grafikeinheit ist vorhanden, aber dieser Benutzer darf ihre "
                "Gerätedatei unter /dev/dri nicht öffnen. Dafür braucht es die "
                "Gruppe \u201erender\u201c (auf älteren Systemen \u201evideo\u201c); "
                "nach dem Eintragen ist eine neue Anmeldung nötig.",
                "The graphics chip is there, but this user is not allowed to open its "
                "device file under /dev/dri. That needs the \u201crender\u201d group "
                "(\u201cvideo\u201d on older systems); log out and in again afterwards.")
        elif c['hw'] == 'qsv' and MFX_MELDUNG.search(grund or ""):
            # "Error creating a MFX session" heisst nicht Treiber: QuickSync
            # braucht ueber den Grafiktreiber hinaus eine eigene Laufzeit.
            ursache = self._t(
                "QuickSync braucht neben dem Grafiktreiber eine eigene Laufzeit, "
                "und genau die fehlt hier. Sie steckt in einem eigenen Paket: "
                "libvpl zusammen mit vpl-gpu-rt (Intel Tiger Lake und neuer) "
                "bzw. intel-media-sdk/libmfx für ältere Intel-Einheiten. "
                "Unter Debian und Ubuntu heißt das Paket libmfx-gen1.2.",
                "Beyond the graphics driver, QuickSync needs a runtime of its own, "
                "and that is what is missing here. It comes in a separate package: "
                "libvpl together with vpl-gpu-rt (Intel Tiger Lake and newer), or "
                "intel-media-sdk/libmfx for older Intel chips. On Debian and Ubuntu "
                "the package is called libmfx-gen1.2.")
        if fb['hw']:
            folge = self._t("Das Rendern bleibt damit auf der Grafikeinheit.",
                            "Rendering then stays on the graphics chip.")
        else:
            folge = self._t("Das Ergebnis ist gleichwertig, das Rendern dauert länger.",
                            "The result is equivalent, encoding just takes longer.")
        return (self._t(f"Der Codec \u201e{c['label']}\u201c läuft auf diesem Rechner nicht.\n\n"
                        f"FFmpeg kann {wer} nicht ansprechen. {ursache}\n\n"
                        f"Meldung von FFmpeg:\n{grund}\n\n"
                        f"Soll stattdessen \u201e{fb['label']}\u201c verwendet werden? {folge}",
                        f"The codec \u201c{c['label']}\u201d does not work on this machine.\n\n"
                        f"FFmpeg cannot reach {wer}. {ursache}\n\n"
                        f"FFmpeg says:\n{grund}\n\n"
                        f"Use \u201c{fb['label']}\u201d instead? {folge}"))

    def _on_codec_changed(self, idx):
        """Prueft einen Hardware-Codec sofort bei der Auswahl."""
        c = codec_def(idx)
        if not c['hw'] or idx == c['fb']:
            return
        ok, grund = self._codec_available(idx)
        if ok:
            return
        ausweich = self._codec_ausweich(idx)
        antwort = QtWidgets.QMessageBox.question(
            self, self._t("Codec nicht verfügbar", "Codec not available"),
            self._codec_fallback_text(idx, grund, ausweich),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.Yes)
        if antwort == QtWidgets.QMessageBox.Yes:
            self.cmb_codec.setCurrentIndex(ausweich)

    def _preflight_codec(self, params):
        """
        Testet den Encoder, bevor die eigentliche Arbeit beginnt.

        Ohne diesen Test faellt ein untauglicher Hardware-Encoder erst beim
        Rendern auf - bei Pass 2 also nach Stunden Entwicklungsarbeit.

        Rueckgabe: True = weitermachen. params wird bei Bedarf umgestellt.
        """
        mode = params.get('mode', 'normal')
        if mode in ('preview', 'compare', 'schnell'):
            return True
        idx = params.get('codec_idx')
        if not isinstance(idx, int):
            return True
        if params.get('format') == 'jpg' and not params.get('make_video', True):
            return True
        c = codec_def(idx)
        if not c['hw']:
            return True
        ok, grund = self._codec_available(idx)
        if ok:
            return True
        ausweich = self._codec_ausweich(idx)
        fb = codec_def(ausweich)
        # Im Stapelbetrieb steht niemand vor dem Rechner: umstellen und
        # protokollieren, statt auf eine Antwort zu warten.
        if self.batch_running:
            params['codec_idx'] = ausweich
            erst = probe_grund_text(grund, self.lang).splitlines()[0] if grund else '?'
            self._on_log(self._t(f"> ACHTUNG: {c['label']} läuft hier nicht ({erst})",
                                 f"> WARNING: {c['label']} does not work here ({erst})"))
            self._on_log(self._t(f"> Es wird auf {fb['label']} umgestellt.",
                                 f"> Switching to {fb['label']}."))
            return True
        antwort = QtWidgets.QMessageBox.question(
            self, self._t("Codec nicht verfügbar", "Codec not available"),
            self._codec_fallback_text(idx, grund, ausweich),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.Yes)
        if antwort != QtWidgets.QMessageBox.Yes:
            return False
        params['codec_idx'] = ausweich
        self.cmb_codec.blockSignals(True)
        self.cmb_codec.setCurrentIndex(ausweich)
        self.cmb_codec.blockSignals(False)
        self._update_filesize_estimate()
        return True

    def _update_filesize_estimate(self):
        # Gezaehlt wird, was ins Video kommt: Startbild bis Endbild, ohne Nacht.
        num_frames = len(self._videodateien())
        if num_frames == 0 or not self.chk_video.isChecked():
            self.lbl_size_est.setText(self._t("Geschätzte Dateigröße: -- MB",
                                              "Estimated file size: -- MB"))
            return
        try:
            fps = float(self.cmb_fps.currentText())
        except ValueError:
            fps = 25.0
        duration = num_frames / fps
        res_mult = [0.4, 1.0, 1.8, 4.0, 16.0][self.cmb_res.currentIndex()]
        qual_mult = [2.5, 1.5, 1.0, 0.6][self.cmb_quality.currentIndex()]
        codec_mult = codec_def(self.cmb_codec.currentIndex())['mult']
        base_mbps = 1.25
        fps_mult = fps / 25.0
        mb_per_sec = base_mbps * res_mult * qual_mult * codec_mult * fps_mult
        total_mb = duration * mb_per_sec
        groesse = (f"{total_mb/1024:.2f} GB" if total_mb > 1024 else f"{total_mb:.0f} MB")
        fps_text = f"{fps:g}".replace(".", ",") if self.lang != 'en' else f"{fps:g}"
        self.lbl_size_est.setText(self._t(
            f"Videolänge: {videolaenge_text(duration)} ({num_frames} Bilder bei "
            f"{fps_text} fps)  \u00b7  Geschätzte Dateigröße: ~ {groesse}",
            f"Video length: {videolaenge_text(duration, 'en')} ({num_frames} frames at "
            f"{fps_text} fps)  \u00b7  Estimated file size: ~ {groesse}"))

    def _tiff16_masse(self):
        """(Bildbreite, -hoehe) des ersten RAW, je Ordner gemerkt."""
        dateien = getattr(self, '_nef_files', None) or []
        if not dateien:
            return None
        merker = getattr(self, '_tiff16_merker', None)
        if merker and merker[0] == dateien[0]:
            return merker[1]
        masse = None
        try:
            with rawpy.imread(dateien[0]) as raw:
                masse = (raw.sizes.width, raw.sizes.height)
        except Exception:
            masse = None
        self._tiff16_merker = (dateien[0], masse)
        return masse

    def _telegram_video_pruefen(self, *_):
        """Der zweite Haken gilt nur, wenn es etwas zu schicken gibt.

        Ohne die Fassung fuers Telefon gaebe es kein Video dafuer, und
        ohne Token und Chat-ID niemanden, an den es gehen koennte. Dann
        ist der Haken aus und sagt im Hinweistext, woran es liegt.
        """
        zug = telegram_laden()
        hinterlegt = bool(zug.get('token')) and bool(zug.get('chat'))
        an = self.chk_telefon.isChecked() and hinterlegt
        self.chk_telegram_video.setEnabled(an)
        if not self.chk_telefon.isChecked():
            self.chk_telegram_video.setChecked(False)
        if not hinterlegt:
            self.chk_telegram_video.setChecked(False)
        self.chk_telegram_video.setToolTip(self._t(
            "Schickt die fertige Fassung fürs Telefon gleich in deinen "
            "Telegram-Chat.\n\nTelegram nimmt von einem Bot höchstens "
            f"{TELEGRAM_MAX_MB} MB an; ist das Video größer, bleibt es "
            "im Ordner und das Protokoll sagt es."
            if hinterlegt else
            "Dafür müssen unter „Benachrichtigung (Telegram)“ ein "
            "Bot-Token und eine Chat-ID hinterlegt sein.",
            "Sends the finished phone version straight to your Telegram "
            f"chat.\n\nTelegram accepts at most {TELEGRAM_MAX_MB} MB from a "
            "bot; if the video is larger it stays in the folder and the log "
            "says so."
            if hinterlegt else
            "This needs a bot token and a chat ID under “Notification "
            "(Telegram)”."))

    def _tiff16_hinweis(self, *_):
        """
        Hinweis unter dem Schalter. Aus: wofuer er gut ist (meist nicht
        noetig). An: deutlich markiert, mit dem Platzbedarf - damit er nicht
        aus Versehen fuer jede Serie an bleibt.
        """
        lbl = getattr(self, 'lbl_tiff16', None)
        if lbl is None:
            return
        t = THEMES[self.theme]
        if not self.chk_tiff16.isChecked():
            lbl.setText(self._t(
                "In der Regel nicht nötig. Hilft, wenn feine Verläufe – etwa ein "
                "klarer Himmel – Stufen zeigen, vor allem mit HEVC 10 Bit oder ProRes.",
                "Usually not needed. Helps when smooth gradients – a clear sky, "
                "say – show banding, especially with HEVC 10-bit or ProRes."))
            lbl.setStyleSheet(f"color: {t['dim']};")
        else:
            n = len(getattr(self, '_nef_files', None) or [])
            masse = self._tiff16_masse()
            if n and masse:
                gb = masse[0] * masse[1] * 6 * 0.85 * n / 1024 ** 3
                menge = self._t(f" – rund {gb:.0f} GB für {n} Bilder",
                                f" – about {gb:.0f} GB for {n} frames")
            else:
                menge = ""
            lbl.setText(self._t(
                f"⚠ An: Zwischenbilder werden etwa sechsmal so groß wie JPG{menge}. "
                "Für normale Serien wieder ausschalten.",
                f"⚠ On: intermediate images are about six times the size of JPG{menge}. "
                "Switch off again for normal sequences."))
            lbl.setStyleSheet(f"color: {t['warn']};")
        if hasattr(self, 'btn_start'):
            self._update_summary()

    def _update_visibility(self):
        # Welche Gruppen zu sehen sind, bestimmt die Schrittleiste
        # (_go_step); hier geht es nur noch um JPG/RAW-Unterschiede.
        is_raw = self.rb_raw.isChecked()
        # 16 Bit gibt es nur fuer RAW (JPG-Serien sind schon 8 Bit)
        for w in (self.chk_tiff16, self.lbl_tiff16):
            w.setVisible(is_raw)
        self._tiff16_hinweis()
        self.chk_video.setVisible(not is_raw)
        video_on = self.chk_video.isChecked() or is_raw
        for w in (self.cmb_fps, self.cmb_res, self.cmb_blur, self.cmb_codec, self.cmb_quality,
                  self.btn_cam_path, self.chk_reverse, self.chk_stab, self.chk_astro,
                  self.chk_hotpix, self.cmb_fade, self.chk_telefon):
            w.setEnabled(video_on)
        self.chk_denoise.setVisible(not is_raw)
        self.box_export.setVisible(video_on)
        if not video_on:
            self.lbl_size_est.setText(self._t("Geschätzte Dateigröße: -- MB",
                                              "Estimated file size: -- MB"))
        else:
            self._update_filesize_estimate()
        if hasattr(self, 'btn_start'):
            self._update_steps()
            self._update_summary()

    def _collect_params(self):
        is_raw = self.rb_raw.isChecked()
        files = self._arbeitsdateien(is_raw)
        if len(files) < 50:
            QtWidgets.QMessageBox.warning(self, self._t("Zu wenige Bilder", "Too few images"),
                                          self._t(f"Nur {len(files)} Bilder gefunden (mind. 50).",
                                                  f"Only {len(files)} images found (at least 50)."))
            return None
        _, max_blur, min_blur = self.blur_options[self.cmb_blur.currentIndex()]
        width, res_name = self.res_map[self.cmb_res.currentIndex()]
        p = {
            'target_dir': self.target_dir, 'files': files,
            'format': 'raw' if is_raw else 'jpg',
            'scene_int': self.cmb_scene.currentIndex() + 1,
            'smooth_val': self.slider_smooth.value(),
            'ev_val': self.slider_ev.value() / 10.0,
            'roi_rel': self.roi_rel,
            'fps': self.cmb_fps.currentText(),
            'width': width, 'res_name': res_name, 'res_idx': self.cmb_res.currentIndex(),
            'max_blur': max_blur, 'min_blur': min_blur,
            'cam_keyframes': self.cam_keyframes,
            'horizont_grad': self.horizont_grad,
            'hyper_anker': self.hyper_anker,
            'hyper_unschaerfe': self.hyper_unschaerfe,
            'hyper_fest': self.hyper_fest,
            'reverse_play': self.chk_reverse.isChecked(),
            'stabilize': self.chk_stab.isChecked(),
            'denoise': self.chk_denoise.isChecked(),
            'astro_clean': self.chk_astro.isChecked(),
            'hotpixel': self.chk_hotpix.isChecked(),
            'fade_sec': [0.0, 0.5, 1.0, 2.0, 3.0][self.cmb_fade.currentIndex()],
            'telemetry': self.chk_tel.isChecked(),
            'make_video': (self.chk_video.isChecked() or is_raw),
            # 3-Wege-Zuordnung statt vorher nur 2 (art/rt).
            'engine': engine_aus_index(self.cmb_engine.currentIndex()),
            'cores': self.cmb_cores.currentIndex() + 1,
            'procs': PROZESS_WAHL[max(0, min(len(PROZESS_WAHL) - 1,
                                             self.cmb_procs.currentIndex()))],
            'codec_idx': self.cmb_codec.currentIndex(),
            'qual_idx': self.cmb_quality.currentIndex(),
            'calib_rounds': self.cmb_calib.currentIndex(),
            'diag': self.chk_diag.isChecked(),
            'tiff16': self.chk_tiff16.isChecked(),
            'telefon': self.chk_telefon.isChecked(),
            'telegram_video': (self.chk_telegram_video.isChecked()
                               and self.chk_telefon.isChecked()),
            'out_dir_mode': self.cmb_export_dir.currentIndex(),
            'custom_out_dir': self.custom_out_dir,
            'versioning': self.cmb_versioning.currentIndex() == 0,
            'entflackern': self._entflackern_an(),
            'masken_fuehrung': self._masken_modus(),
            'unterordner': self._tief(),
            'sternspuren': sternspuren_laden(self.target_dir),
            # Nur Staemme aus dem Arbeitsbereich - die Liste reist mit dem
            # Auftrag in die Warteschlange.
            'nacht_auslassen': sorted(self._nacht_auslassen()
                                      & {datei_stamm(f) for f in files}),
        }
        if is_raw:
            p['raw_mode'] = 'pass1' if self.cmb_rawmode.currentIndex() == 0 else 'pass2'
            art = self.txt_art_path.text().strip()
            if p['raw_mode'] == 'pass1':
                p['make_video'] = False
                p['art_cli_path'] = art if engine_vorhanden(art) else ''
            elif eng('kind') == 'lightroom':
                p['art_cli_path'] = ''      # Lightroom entwickelt selbst
            else:
                if not engine_vorhanden(art):
                    QtWidgets.QMessageBox.warning(self, self._t("Fehler", "Error"), self._t(f"Bitte zuerst {eng('bin')} in den Einstellungen auswählen.",
                            f"Please select {eng('bin')} in the settings first."))
                    return None
                p['art_cli_path'] = art
        return p

    def _start(self):
        if not self.target_dir or not os.path.isdir(self.target_dir):
            return
        params = self._collect_params()
        if not params:
            return
        # Die Zusammenfassung ueber den Knoepfen zeigt bereits, was jetzt
        # laeuft; waehrend des Laufs wird sie nur hervorgehoben.
        self._update_summary()
        self.lbl_summary.setStyleSheet(
            f"color: {self._farben()['accent']}; font-weight: bold;")
        self._save_settings()
        self._launch(params, "INIT PROCESS")
        self._last_run = params.get('raw_mode') or 'jpg'
        self._on_log(f"purelapse@engine:~$ TARGET DIR = {self.target_dir}")

    def _launch(self, params, banner):
        # Erst pruefen, ob der Video-Encoder ueberhaupt arbeitet.
        if not self._preflight_codec(params):
            self.lbl_status.setText(self._t("Abgebrochen - Codec nicht verfügbar",
                                            "Cancelled - codec not available"))
            return
        self._log_leeren()
        self.progress.setValue(0)
        self._last_run = None
        self._busy = True
        self._logo_pruefen()
        self._vom_benutzer_abgebrochen = False
        modus = params.get('mode', 'normal')
        anzahl = len(params.get('files') or [])
        self._lauf_art = {
            'plain': self._t("Rohfassung", "Plain version"),
            'compare': self._t("Vergleichsvideo", "Comparison video"),
            'preview': self._t("Vorschau", "Preview"),
            'schnell': self._t("Schnellvorschau", "Quick preview"),
        }.get(modus) or (
            ("Pass 1" if params.get('raw_mode') == 'pass1' else
             self._t("Pass 2 (Video)", "Pass 2 (video)"))
            if params.get('format') == 'raw' else self._t("JPG-Zeitraffer", "JPG timelapse"))
        if anzahl:
            self._lauf_art += self._t(f", {anzahl} Bilder", f", {anzahl} frames")
        self._lauf_modus = modus
        # Der Ablauf beginnt mit dem Plan dieses Laufs und fuellt sich mit
        # jeder Statuszeile des Workers.
        self._ablauf = Ablauf(ablauf_plan(params))
        self._ablauf_zeigen()
        self._ablauf_timer.start()
        for b in (self.btn_start, self.btn_plain, self.btn_preview, self.btn_compare,
                  self.btn_q_add, self.btn_q_del, self.btn_q_clear, self.btn_q_run,
                  self.btn_schnell):
            b.setEnabled(False)
        # Die Engine darf waehrend eines Laufs nicht wechseln: Worker und
        # Galerie lesen dieselbe globale Einstellung, ein Umschalten
        # mitten im Lauf wuerde die Endung der Sidecars verdrehen.
        self.cmb_engine.setEnabled(False)
        self.btn_kf_edit.setEnabled(False)
        self._apply_action_state()
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setVisible(True)
        self._on_log(f"purelapse@engine:~$ {banner} (v{VERSION})")
        params['lang'] = self.lang
        try:
            self.worker = Worker(params)
            self.worker.log.connect(self._on_log)
            self.worker.nur_datei.connect(self._on_log_datei)
            self.worker.status.connect(self._on_status)
            self.worker.progress.connect(self._on_progress)
            self.worker.finished_ok.connect(self._on_done)
            self.worker.output_ready.connect(self._on_output_ready)
            self.worker.clip_report.connect(self._on_clip_report)
            self.worker.failed.connect(self._on_fail)
            self.worker.start()
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.worker = None
            self.batch_running = False
            self._ablauf_ende(False)
            self._enable_buttons()
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setVisible(False)
            self.lbl_status.setText(self._t("Start fehlgeschlagen", "Start failed"))
            self._on_log(f"[FEHLER] {type(e).__name__}: {e}")
            QtWidgets.QMessageBox.critical(
                self, self._t("Fehler", "Error"),
                self._t("Der Arbeitsschritt konnte nicht gestartet werden.\n\n",
                        "The task could not be started.\n\n") + f"{type(e).__name__}: {e}")

    def _start_plain(self):
        if not self.target_dir or not os.path.isdir(self.target_dir):
            return
        is_raw = self.rb_raw.isChecked()
        files = self._arbeitsdateien(is_raw)
        if not files:
            QtWidgets.QMessageBox.warning(
                self, "Keine Bilder" if self.lang == 'de' else "No images",
                "Im gewählten Ordner sind keine passenden Bilder."
                if self.lang == 'de' else "No matching images in the selected folder.")
            return
        width, res_name = self.res_map[self.cmb_res.currentIndex()]
        p = {
            'mode': 'plain', 'target_dir': self.target_dir, 'files': files,
            'format': 'raw' if is_raw else 'jpg',
            'fps': self.cmb_fps.currentText(),
            'width': width, 'res_name': res_name,
            'codec_idx': self.cmb_codec.currentIndex(),
            'qual_idx': self.cmb_quality.currentIndex(),
            'out_dir_mode': self.cmb_export_dir.currentIndex(),
            'custom_out_dir': self.custom_out_dir,
            'versioning': self.cmb_versioning.currentIndex() == 0,
            'name_suffix': '_Original',
            'cam_keyframes': None, 'horizont_grad': [0.0, 0.0],
            'hyper_anker': None, 'hyper_unschaerfe': 0,
            'hyper_fest': 100, 'diag': False,
            'nacht_auslassen': sorted(self._nacht_auslassen()
                                      & {datei_stamm(f) for f in files}),
        }
        self.lbl_summary.setText(
            f"Rohfassung: {len(files)} Bilder | {res_name} @ {p['fps']} fps\n"
            "Ohne Deflicker, ohne Keyframes, ohne Effekte"
            if self.lang == 'de' else
            f"Untouched version: {len(files)} images | {res_name} @ {p['fps']} fps\n"
            "No deflicker, no keyframes, no effects")
        self.lbl_summary.setStyleSheet(
            f"color: {self._farben()['accent']}; font-weight: bold;")
        self._launch(p, "INIT ROHFASSUNG")

    # ------------------------------------------------------------------
    #  Warteschlange
    # ------------------------------------------------------------------
    STATUS_SYMBOL = {'pending': '•', 'running': '▶', 'done': '✔', 'failed': '✗'}

    def _on_output_ready(self, path):
        if path and os.path.isdir(path):
            self.last_output_dir = path

    def _current_output_dir(self):
        if self.last_output_dir and os.path.isdir(self.last_output_dir):
            return self.last_output_dir
        idx = self.cmb_export_dir.currentIndex()
        if idx == 1 and self.target_dir:
            return os.path.dirname(self.target_dir)
        if idx == 2:
            return SCRIPT_DIR
        if idx == 3 and self.custom_out_dir:
            return self.custom_out_dir
        if self.target_dir:
            # Standard: der Ordner "Purelapse" im Bilderordner - solange es ihn
            # noch nicht gibt, der Bilderordner selbst.
            pl = pl_ordner(self.target_dir)
            return pl if os.path.isdir(pl) else self.target_dir
        return ""

    def _open_output_dir(self):
        d = self._current_output_dir()
        if not d or not os.path.isdir(d):
            QtWidgets.QMessageBox.information(
                self, self._t("Kein Ordner", "No folder"),
                self._t("Es gibt noch keinen Ausgabeordner. Bitte zuerst einen "
                        "Zeitraffer-Ordner wählen oder ein Video erzeugen.",
                        "There is no output folder yet. Please select a timelapse "
                        "folder or create a video first."))
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(d))
        self._on_log(self._t(f"purelapse@engine:~$ Ordner geöffnet: {d}",
                             f"purelapse@engine:~$ Folder opened: {d}"))

    def _enable_buttons(self):
        self._busy = False
        for b in (self.btn_start, self.btn_plain, self.btn_preview, self.btn_compare,
                  self.btn_q_add, self.btn_q_del, self.btn_q_clear, self.btn_schnell):
            b.setEnabled(True)
        self.cmb_engine.setEnabled(True)
        self._update_kf_buttons()
        self._queue_refresh()
        self._update_steps()      # Haken der Schrittleiste + Sperren je Schritt
        self._update_summary()

    def _queue_refresh(self):
        self.list_queue.clear()
        for job in self.queue:
            sym = self.STATUS_SYMBOL.get(job.get('status', 'pending'), '•')
            item = QtWidgets.QListWidgetItem(f" {sym}  {job.get('label', '?')}")
            st = job.get('status', 'pending')
            t_q = THEMES[self.theme]
            item.setForeground(QtGui.QColor(
                {'done': t_q['ok'], 'failed': t_q['err'],
                 'running': t_q['warn']}.get(st, t_q['text'])))
            self.list_queue.addItem(item)
        offen = sum(1 for j in self.queue if j.get('status') in ('pending', 'running'))
        self.btn_q_run.setText(
            self._t(f" Stapel abarbeiten ({offen} offen)", f" Run queue ({offen} pending)")
            if self.queue else self._t(" Stapel abarbeiten", " Run queue"))
        self.btn_q_run.setEnabled(bool(offen) and not self.batch_running)
        self.btn_queue_open.setText(
            self._t(f" Warteschlange… ({offen})", f" Queue… ({offen})") if offen
            else self._t(" Warteschlange…", " Queue…"))

    def _queue_add(self):
        params = self._collect_params()
        if not params:
            return
        speicher = {k: v for k, v in params.items() if k != 'files'}
        schritt = (self._t("Pass 1", "Pass 1") if params.get('raw_mode') == 'pass1'
                   else self._t("Pass 2", "Pass 2") if params.get('raw_mode') == 'pass2'
                   else "JPG")
        label = f"{os.path.basename(self.target_dir)}  [{schritt}]  {len(params['files'])} " + \
                self._t("Bilder", "images")
        self.queue.append({'dir': self.target_dir, 'label': label,
                           'status': 'pending', 'params': speicher})
        save_queue(self.queue)
        self._queue_refresh()
        self._on_log(self._t(f"purelapse@engine:~$ Auftrag eingereiht: {label}",
                             f"purelapse@engine:~$ Job queued: {label}"))

    def _queue_remove(self):
        r = self.list_queue.currentRow()
        if 0 <= r < len(self.queue) and not self.batch_running:
            del self.queue[r]
            save_queue(self.queue)
            self._queue_refresh()

    def _queue_clear(self):
        if self.batch_running or not self.queue:
            return
        if QtWidgets.QMessageBox.question(
                self, self._t("Warteschlange leeren", "Clear queue"),
                self._t(f"Alle {len(self.queue)} Aufträge verwerfen?",
                        f"Discard all {len(self.queue)} jobs?"),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return
        self.queue = []
        save_queue(self.queue)
        self._queue_refresh()

    def _queue_start(self):
        if self.batch_running:
            return
        for job in self.queue:
            if job.get('status') == 'running':
                job['status'] = 'pending'
        self.batch_running = True
        self._on_log(self._t("purelapse@engine:~$ STAPELVERARBEITUNG GESTARTET",
                             "purelapse@engine:~$ BATCH PROCESSING STARTED"))
        self._queue_next()

    def _queue_next(self):
        self.batch_index = next((i for i, j in enumerate(self.queue)
                                 if j.get('status') == 'pending'), -1)
        if self.batch_index < 0:
            self.batch_running = False
            save_queue(self.queue)
            self._queue_refresh()
            fertig = sum(1 for j in self.queue if j.get('status') == 'done')
            fehler = sum(1 for j in self.queue if j.get('status') == 'failed')
            msg = self._t(f"Stapel abgeschlossen: {fertig} erledigt, {fehler} fehlgeschlagen.",
                          f"Batch finished: {fertig} done, {fehler} failed.")
            self._on_log("\npurelapse@engine:~$ " + msg)
            self._telegram_melden(fehler == 0, msg,
                                  self._t(f"Warteschlange, {len(self.queue)} Aufträge",
                                          f"Queue, {len(self.queue)} jobs"))
            QtWidgets.QMessageBox.information(self, self._t("Stapel fertig", "Batch done"), msg)
            return
        job = self.queue[self.batch_index]
        params = dict(job['params'])
        d = job['dir']
        if not os.path.isdir(d):
            job['status'] = 'failed'
            self._on_log(f"[FEHLER] {self._t('Ordner fehlt', 'Folder missing')}: {d}")
            self._queue_refresh()
            self._queue_next()
            return
        tief = ordner_optionen(d)['unterordner']
        if params.get('format') == 'raw':
            files = find_raw_files(d, tief)
        else:
            files = find_jpg_files(d, tief)
        if not files:
            job['status'] = 'failed'
            self._on_log(f"[FEHLER] {self._t('Keine Bilder in', 'No images in')} {d}")
            self._queue_refresh()
            self._queue_next()
            return
        params['files'] = files
        params['target_dir'] = d
        job['status'] = 'running'
        save_queue(self.queue)
        self._queue_refresh()
        self._launch(params, f"BATCH {self.batch_index + 1}/{len(self.queue)}: {job['label']}")

    def _queue_finish(self, status):
        if 0 <= self.batch_index < len(self.queue):
            self.queue[self.batch_index]['status'] = status
            save_queue(self.queue)
            self._queue_refresh()
        self._queue_next()

    def _start_preview(self):
        params = self._collect_params()
        if not params:
            return
        params['mode'] = 'preview'
        params['preview_count'] = 5
        params['luma_curve'] = list(self.luma_history)
        params['diag'] = False
        if (params['format'] == 'raw' and not params.get('art_cli_path')
                and eng('kind') != 'lightroom'):
            art = self.txt_art_path.text().strip()
            if not engine_vorhanden(art):
                QtWidgets.QMessageBox.warning(
                    self, "Fehler" if self.lang == 'de' else "Error",
                    self._t(f"Für die RAW-Vorschau wird {eng('bin')} benötigt (siehe Einstellungen).",
                            f"The RAW preview needs {eng('bin')} (see settings)."))
                return
            params['art_cli_path'] = art
        self._launch(params, "INIT VORSCHAU")

    def _start_schnell(self):
        params = self._collect_params()
        if not params:
            return
        params['mode'] = 'schnell'
        params['diag'] = False
        self._launch(params, "INIT SCHNELLVORSCHAU")

    def _open_compare_dialog(self):
        start = self.custom_out_dir or self.target_dir or os.path.expanduser("~")
        dlg = CompareDialog(start, self.lang, self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        a, b, style, out = dlg.values()
        if not (a and b and out):
            return
        params = {'mode': 'compare', 'target_dir': self.target_dir or start,
                  'video_a': a, 'video_b': b, 'compare_style': style,
                  'lang': self.lang, 'compare_out': out, 'diag': False}
        konfig_setzen('vergleich', 'stil', style)
        if style == 'wandern':
            params.update(dlg.wandern())
        self._launch(params,
                     "INIT VERGLEICH")

    # ------------------------------------------------------------------
    #  Telegram
    # ------------------------------------------------------------------
    def _telegram_merken(self):
        telegram_speichern(self.chk_telegram.isChecked(),
                           self.txt_tg_token.text(), self.txt_tg_chat.text())
        # Erst jetzt sind Token und Chat-ID hinterlegt - der zweite Haken
        # beim Telefon darf also jetzt freigegeben werden.
        self._telegram_video_pruefen()

    def _telegram_chat_ermitteln(self):
        self._telegram_merken()
        chat, info = telegram_chat_finden(self.txt_tg_token.text().strip(), self.lang)
        if chat:
            self.txt_tg_chat.setText(chat)
            self._telegram_merken()
            QtWidgets.QMessageBox.information(
                self.dlg_settings, "Telegram",
                self._t(f"Chat gefunden: {info or chat}\nChat-ID {chat} ist eingetragen.",
                        f"Chat found: {info or chat}\nChat ID {chat} has been set."))
        else:
            QtWidgets.QMessageBox.warning(self.dlg_settings, "Telegram", info)

    def _telegram_test(self):
        self._telegram_merken()
        ok, info = telegram_senden(
            self.txt_tg_token.text().strip(), self.txt_tg_chat.text().strip(),
            self._t("\U0001f44b Purelapse: Testnachricht. Die Benachrichtigung funktioniert.",
                    "\U0001f44b Purelapse: test message. Notifications work."),
            lang=self.lang)
        if ok:
            QtWidgets.QMessageBox.information(
                self.dlg_settings, "Telegram",
                self._t("Testnachricht gesendet.", "Test message sent."))
        else:
            QtWidgets.QMessageBox.warning(self.dlg_settings, "Telegram", info)

    def _telegram_melden(self, erfolg, meldung, art=None):
        """
        Schickt den Bericht zu einem beendeten Lauf - im Hintergrund, damit
        eine langsame Verbindung das Fenster nicht anhaelt. Ein Fehler beim
        Senden landet im Protokoll, aber nie als Dialog.
        """
        tg = telegram_laden()
        if not (tg['an'] and tg['token'] and tg['chat']):
            return
        rest = None
        for _wann, zeile in reversed(getattr(self, '_log_eintraege', [])):
            if "Restflackern" in zeile or "Residual flicker" in zeile:
                m = re.search(r"([0-9]+[.,][0-9]+)\s*EV", zeile)
                if m:
                    rest = m.group(1) + " EV"
                break
        text = telegram_bericht(erfolg, self.target_dir,
                                art or getattr(self, '_lauf_art', ""),
                                getattr(self, '_ablauf', None), meldung, rest, self.lang)
        ergebnis = {}
        lang = self.lang

        def senden():
            ergebnis['wert'] = telegram_senden(tg['token'], tg['chat'], text, lang=lang)

        faden = threading.Thread(target=senden, daemon=True)
        faden.start()
        self._telegram_faden = faden

        def pruefen(versuch=0):
            if 'wert' in ergebnis:
                ok, info = ergebnis['wert']
                if not ok:
                    self._on_log(self._t(f"> WARNUNG: Telegram-Nachricht nicht gesendet: {info}",
                                         f"> WARNING: Telegram message not sent: {info}"))
            elif versuch < 40:
                QtCore.QTimer.singleShot(500, lambda: pruefen(versuch + 1))
        QtCore.QTimer.singleShot(500, pruefen)

    def _cancel(self):
        self._vom_benutzer_abgebrochen = True
        if self.worker:
            self.worker.cancel()
            self._on_log("\npurelapse@engine:~$ ABBRUCH DURCH BENUTZER ANGEFORDERT...")
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setVisible(False)

    def _on_log(self, msg):
        """Nimmt eine Meldung ins Protokoll, mit Datum und Uhrzeit."""
        wann = datetime.datetime.now()
        self._log_eintraege.append((wann, str(msg)))
        if len(self._log_eintraege) > 5000:
            del self._log_eintraege[:1000]
        self._log_schreiben(wann, msg)
        self._protokoll_sichern(wann, msg)
        sb = self.txt_log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_log_datei(self, msg):
        """Nimmt eine Meldung nur in die Protokolldatei auf.

        Die Marken der Driftkorrektur sind bei einer langen Serie
        hundert Zeilen. Im Fenster waeren sie Laerm und schoeben alles
        Wichtige nach oben weg; beim Nachsehen, warum der Anker an
        einer Stelle gewandert ist, sind sie genau das, was man
        braucht.
        """
        self._protokoll_sichern(datetime.datetime.now(), msg)

    def _protokoll_sichern(self, wann, msg):
        """Haengt eine Zeile an das Protokoll im Bilderordner.

        Im Fenster steht das Protokoll nur, solange Purelapse laeuft.
        Nach einem Lauf von einer halben Stunde will man aber noch
        wissen, was passiert ist - und bei einem Fehler soll man es
        weiterreichen koennen. Darum liegt es als Textdatei neben dem
        Video, zu dem es gehoert.

        Ein Fehler beim Schreiben bleibt folgenlos: Das Protokoll ist
        eine Beigabe und kein Grund, einen Lauf zu stoeren.
        """
        ordner = getattr(self, 'target_dir', '')
        if not ordner or not os.path.isdir(ordner):
            return
        try:
            pfad = pl_datei(ordner, LAUF_PROTOKOLL, anlegen=True)
            if (os.path.exists(pfad)
                    and os.path.getsize(pfad) > LAUF_PROTOKOLL_MAX):
                self._protokoll_kuerzen(pfad)
            with open(pfad, "a", encoding="utf-8") as f:
                for zeile in (str(msg).splitlines() or [""]):
                    f.write(f"{wann:%d.%m. %H:%M:%S}  {zeile}\n")
        except OSError:
            pass

    @staticmethod
    def _protokoll_kuerzen(pfad):
        """Behaelt die juengere Haelfte und sagt im Text, dass gekuerzt wurde."""
        try:
            with open(pfad, "r", encoding="utf-8", errors="replace") as f:
                zeilen = f.readlines()
        except OSError:
            return
        rest = zeilen[len(zeilen) // 2:]
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(f"--- gekürzt am {datetime.datetime.now():%d.%m.%Y %H:%M}, "
                    f"{len(zeilen) - len(rest)} ältere Zeilen entfernt ---\n")
            f.writelines(rest)

    def _log_schreiben(self, wann, msg):
        zeilen = log_html(msg, wann, self._farben())
        if zeilen:
            self.txt_log.appendHtml(zeilen)

    def _log_leeren(self):
        self._log_eintraege = []
        self.txt_log.clear()

    def _log_neu_zeichnen(self):
        """Schreibt das Protokoll in den Farben des jetzigen Schemas neu."""
        eintraege = getattr(self, '_log_eintraege', None)
        if not eintraege:
            return
        self.txt_log.clear()
        for wann, msg in eintraege:
            self._log_schreiben(wann, msg)
        sb = self.txt_log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_status(self, text):
        """
        Statuszeile des Workers.

        Oben steht die Kurzfassung (Schritt und Zaehlerstand). Die Zeiten
        wandern in den Ablauf darunter, wo sie neben den erledigten und
        den ausstehenden Schritten stehen.
        """
        if self._ablauf is not None and self._ablauf.ende is None:
            label, fertig, gesamt, _zusatz = status_zerlegen(text)
            self._ablauf.melde(label, fertig, gesamt)
            self._ablauf_zeigen()
        self.lbl_status.setText(status_kurz(text, self.lang))

    def _ablauf_zeigen(self):
        """Bringt Ablauf-Leiste und Laufzeit auf den aktuellen Stand."""
        if not hasattr(self, 'ablauf_leiste'):
            return
        ablauf = getattr(self, '_ablauf', None)
        self.ablauf_leiste.zeige(ablauf, self.lang)
        self.lbl_lauf.setText(ablauf_kopf(ablauf, self.lang))
        # Mit den Phasenkaesten waechst die Statuskarte - ihre Untergrenze
        # muss mitwachsen, sonst sind sie das Erste, was der Teiler
        # zusammendrueckt.
        self._unten_ziehbar()

    def _ablauf_ende(self, erfolg):
        # Nach jedem Auftrag wieder die Engine aus dem Menue - der
        # Arbeitsfaden kann eine andere eingestellt haben (siehe Worker.run).
        try:
            schluessel = engine_aus_index(self.cmb_engine.currentIndex())
            if engine_key() != schluessel:
                set_engine(schluessel)
                self._engine_anzeigen()
                self._sterne_abgleichen()
        except Exception:
            pass
        self._ablauf_timer.stop()
        if getattr(self, '_ablauf', None) is not None:
            self._ablauf.abschliessen(erfolg)
            self._ablauf_zeigen()

    def _prozent_zeigen(self, *_):
        """Die Zahl neben dem Fortschrittsbalken."""
        try:
            hoechst = int(self.progress.maximum())
            wert = int(self.progress.value())
        except (TypeError, ValueError):
            return
        if hoechst <= 0 or wert <= 0:
            self.lbl_prozent.setText("")
        else:
            self.lbl_prozent.setText(f"{min(100, wert * 100 // hoechst)} %")

    def _on_progress(self, cur, total):
        if total > 0:
            self.progress.setMaximum(total)
            self.progress.setValue(cur)

    def _on_done(self, msg):
        self._ablauf_ende(True)
        if msg.startswith("SCHNELL::"):
            pfad = msg[len("SCHNELL::"):]
            self.lbl_status.setText(self._t("Schnellvorschau fertig \u2714",
                                            "Quick preview done \u2714"))
            self._on_log("> " + self._t("Schnellvorschau: ", "Quick preview: ") + pfad)
            self._enable_buttons()
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setVisible(False)
            try:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(pfad))
            except Exception:
                pass
            return
        if msg.startswith("PREVIEW::"):
            entries = []
            for part in msg[len("PREVIEW::"):].split(";;"):
                if "|" in part:
                    i, path = part.split("|", 1)
                    entries.append((int(i), path))
            self.lbl_status.setText(self._t("Vorschau bereit", "Preview ready"))
            self._enable_buttons()
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setVisible(False)
            if entries:
                PreviewDialog(entries, self.lang, self).exec_()
            return
        self.lbl_status.setText(self._t("Fertig ✔", "Done ✔"))
        self._on_log("\n" + msg)
        self._enable_buttons()
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setVisible(False)
        self._entwickelte_zeigen()      # nach Pass 2: die entwickelten Bilder
        if self.batch_running:
            self._queue_finish('done')
            return
        if getattr(self, '_lauf_modus', 'normal') in ('normal', 'plain'):
            self._telegram_melden(True, msg)
        if self._last_run == 'pass1':
            self._go_step('keys')     # nach Pass 1 geht es mit den Keyframes weiter
        QtWidgets.QMessageBox.information(self, self._t("Fertig", "Done"), msg)

    def _on_fail(self, msg):
        self._ablauf_ende(False)
        if (not getattr(self, '_vom_benutzer_abgebrochen', False)
                and getattr(self, '_lauf_modus', 'normal') in ('normal', 'plain')):
            self._telegram_melden(False, msg)
        self.lbl_status.setText(self._t("Fehler / Abbruch", "Error / cancelled"))
        self._on_log("\n" + self._t("[FEHLER] ", "[ERROR] ") + msg)
        self.btn_log.setChecked(True)     # bei Fehlern das Protokoll zeigen
        self._enable_buttons()
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setVisible(False)
        if self.batch_running:
            abgebrochen = "abgebrochen" in msg.lower() or "cancel" in msg.lower()
            if 0 <= self.batch_index < len(self.queue):
                self.queue[self.batch_index]['status'] = 'pending' if abgebrochen else 'failed'
                save_queue(self.queue)
            self.batch_running = False
            self._queue_refresh()
            self._on_log(self._t("purelapse@engine:~$ STAPEL ANGEHALTEN",
                                 "purelapse@engine:~$ BATCH PAUSED"))
            return
        QtWidgets.QMessageBox.critical(self, self._t("Fehler", "Error"), msg)

    # ------------------------------------------------------------------
    #  Sonnenstand
    # ------------------------------------------------------------------
    def _parse_coord(self, text):
        try:
            return float(text.strip().replace(',', '.'))
        except (ValueError, AttributeError):
            return None

    def _recompute_sun_curve(self):
        """Berechnet die Sonnenstands-Kurve neu und meldet Grenzuebergaenge."""
        if not self._exif_times:
            self.curves['sun'] = []
            self._sun_crossings = []
            self._update_sun_markers()
            return
        lat = self._parse_coord(self.txt_lat.text())
        lon = self._parse_coord(self.txt_lon.text())
        if lat is None or lon is None:
            self.curves['sun'] = []
            self._sun_crossings = []
            self._draw_extra_curves()
            return
        try:
            tz = float(self.txt_utc.text().strip().replace(',', '.'))
        except (ValueError, AttributeError):
            tz = 0.0
        grad = compute_sun_elevation(self._exif_times, lat, lon, tz)
        self.curves['sun'] = [v / 15.0 if v == v else float('nan') for v in grad]
        neu = self._find_sun_crossings(grad)
        if neu != self._sun_crossings:
            self._sun_crossings = neu
            self._report_sun_crossings(neu)
        self._draw_extra_curves()

    def _find_sun_crossings(self, grad):
        """Findet die Bildindizes, an denen der Sonnenstand eine Daemmerungsgrenze ueberschreitet."""
        grenzen = [(0.0, self._t("Sonnenuntergang/-aufgang", "Sunset/sunrise")),
                  (-6.0, self._t("bürgerliche Dämmerung", "civil twilight")),
                  (-12.0, self._t("nautische Dämmerung", "nautical twilight")),
                  (-18.0, self._t("astronomische Dämmerung", "astronomical twilight"))]
        out = []
        g = np.asarray(grad, dtype=np.float64)
        for grenze, label in grenzen:
            for i in range(1, g.size):
                a, b = g[i - 1], g[i]
                if not (a == a and b == b):
                    continue
                if a >= grenze > b:
                    out.append((i, grenze, label, self._t("dunkler werdend", "getting darker")))
                elif a < grenze <= b:
                    out.append((i, grenze, label, self._t("heller werdend", "getting brighter")))
        out.sort(key=lambda t: t[0])
        return out

    def _report_sun_crossings(self, crossings):
        """Meldet im Log, an welchen Bildern eine Daemmerungsgrenze ueberschritten wird."""
        if not crossings:
            return
        zeilen = []
        for idx, grenze, label, richtung in crossings[:15]:
            zeilen.append(self._t(
                f"  Bild {idx + 1}: {label} beginnt ({richtung}, Elevation kreuzt {grenze:g}°)",
                f"  frame {idx + 1}: {label} begins ({richtung}, elevation crosses {grenze:g}°)"))
        if len(crossings) > 15:
            zeilen.append(self._t(f"  ... und {len(crossings) - 15} weitere Übergänge",
                                  f"  ... and {len(crossings) - 15} more transitions"))
        self._on_log(self._t("purelapse@engine:~$ Sonnenstand:",
                             "purelapse@engine:~$ Sun elevation:") + "\n" + "\n".join(zeilen))

    def _update_sun_markers(self):
        """Zeigt/versteckt die Daemmerungs-Linien: waagerecht als Referenz und
        senkrecht dort, wo die Sequenz eine Grenze tatsaechlich ueberschreitet."""
        if getattr(self, 'vb_wb', None) is not None:
            for m in self.sun_h_marker:
                self.vb_wb.removeItem(m)
        self.sun_h_marker = []
        for m in self.sun_marker:
            self.graph.removeItem(m)
        self.sun_marker = []
        if getattr(self, 'vb_wb', None) is None or not self.curve_toggles['sun'].isChecked():
            return
        farbe = THEMES[self.theme]['curves'].get('sun', '#ba68c8')
        for grad in (-6, -12, -18):
            line = pg.InfiniteLine(pos=grad / 15.0, angle=0,
                                   pen=pg.mkPen(farbe, width=1, style=QtCore.Qt.DotLine))
            self.vb_wb.addItem(line)
            self.sun_h_marker.append(line)
        kuerzel = {0.0: "☼", -6.0: "C", -12.0: "N", -18.0: "A"}
        for idx, grenze, label, richtung in self._sun_crossings:
            line = pg.InfiniteLine(
                pos=idx, angle=90,
                pen=pg.mkPen(farbe, width=1, style=QtCore.Qt.DashLine),
                label=kuerzel.get(grenze, "?"),
                labelOpts={'color': farbe, 'position': 0.9})
            self.graph.addItem(line)
            self.sun_marker.append(line)

    def _gps_from_exif(self, files=None, silent=False):
        """Versucht, GPS-Koordinaten aus dem EXIF des ersten Bildes zu lesen."""
        if files is None:
            files = self._nef_files if self.rb_raw.isChecked() else self._jpg_files
        if not files:
            return False

        def _to_deg(vals, ref):
            d = float(vals[0].num) / float(vals[0].den)
            m = float(vals[1].num) / float(vals[1].den)
            s = float(vals[2].num) / float(vals[2].den)
            deg = d + m / 60.0 + s / 3600.0
            return -deg if ref in ('S', 'W') else deg

        try:
            with open(files[0], 'rb') as f:
                tags = exifread.process_file(f, details=False)
            lat_tag = tags.get('GPS GPSLatitude')
            lon_tag = tags.get('GPS GPSLongitude')
            if not (lat_tag and lon_tag):
                raise ValueError("keine GPS-Tags")
            lat_ref = str(tags.get('GPS GPSLatitudeRef', 'N'))
            lon_ref = str(tags.get('GPS GPSLongitudeRef', 'E'))
            self.txt_lat.setText(f"{_to_deg(lat_tag.values, lat_ref):.5f}")
            self.txt_lon.setText(f"{_to_deg(lon_tag.values, lon_ref):.5f}")
            self._recompute_sun_curve()
            return True
        except Exception:
            if not silent:
                QtWidgets.QMessageBox.information(
                    self, self._t("Keine GPS-Daten", "No GPS data"),
                    self._t("Das erste Bild enthält keine GPS-EXIF-Daten. Bitte "
                            "Breite/Länge manuell eingeben.",
                            "The first image has no GPS EXIF data. Please enter "
                            "latitude/longitude manually."))
            return False

    # ------------------------------------------------------------------
    #  Einstellungen merken
    # ------------------------------------------------------------------
    def _settings_widgets(self):
        return {
            'scene': self.cmb_scene, 'rawmode': self.cmb_rawmode,
            'fps': self.cmb_fps, 'res': self.cmb_res, 'codec': self.cmb_codec,
            'quality': self.cmb_quality, 'blur': self.cmb_blur,
            'cores': self.cmb_cores, 'calib': self.cmb_calib, 'fade': self.cmb_fade,
            'procs': self.cmb_procs,
            'engine': self.cmb_engine,
            'export_dir': self.cmb_export_dir, 'versioning': self.cmb_versioning,
            'smooth': self.slider_smooth, 'ev': self.slider_ev,
            'video': self.chk_video, 'stab': self.chk_stab,
            'denoise': self.chk_denoise, 'reverse': self.chk_reverse,
            'telemetry': self.chk_tel, 'astro': self.chk_astro,
            'hotpix': self.chk_hotpix, 'diag': self.chk_diag, 'tiff16': self.chk_tiff16,
            'telefon': self.chk_telefon,
            'telegram_video': self.chk_telegram_video,
            'curve_wb': self.curve_toggles['wb'],
            'curve_ev': self.curve_toggles['ev'],
            'curve_interval': self.curve_toggles['interval'],
            'curve_clip': self.curve_toggles['clip'],
            'curve_residual': self.curve_toggles['residual'],
            'curve_sun': self.curve_toggles['sun'],
            'lat': self.txt_lat, 'lon': self.txt_lon, 'utc': self.txt_utc,
            'log_open': self.btn_log,
        }

    def _fenster_merken(self):
        """
        Haelt fest, wie das Fenster beim Beenden stand.

        Gemerkt wird die Groesse im nicht maximierten Zustand: Ein
        maximiertes Fenster meldet die Masse des Bildschirms, und beim
        naechsten Verkleinern waere es wieder bildschirmgross. Ob es
        maximiert war, steht als eigener Schalter daneben.
        """
        try:
            g = self.normalGeometry()
            konfig_setzen('fenster', {
                'x': int(g.x()), 'y': int(g.y()),
                'breite': int(g.width()), 'hoehe': int(g.height()),
                'voll': bool(self.isMaximized()),
                'teiler_quer': [int(x) for x in self.splitter.sizes()],
                'teiler_hoch': [int(x) for x in self.teiler_hoch.sizes()],
                'protokoll': bool(self.txt_log.isVisible()),
            })
        except Exception:
            pass

    def _fenster_herstellen(self):
        """
        Stellt Groesse, Platz und Aufteilung des letzten Mals wieder her.

        Angenommen wird nur, was auf einen angeschlossenen Bildschirm
        passt. Sonst stuende das Fenster nach dem Abziehen des zweiten
        Monitors irgendwo im Nichts - sichtbar waere es nicht und mit
        der Maus nicht mehr zu holen. Die Aufteilung der Teiler wartet,
        bis das Fenster seine Groesse kennt.
        """
        d = konfig_lesen('fenster', standard=None)
        if not isinstance(d, dict):
            return
        try:
            breite = int(d.get('breite', 0))
            hoehe = int(d.get('hoehe', 0))
            x, y = int(d.get('x', 0)), int(d.get('y', 0))
        except (TypeError, ValueError):
            return
        schirme = [s.availableGeometry() for s in QtWidgets.QApplication.screens()]
        if breite >= 900 and hoehe >= 560:
            if schirme:
                breite = min(breite, max(s.width() for s in schirme))
                hoehe = min(hoehe, max(s.height() for s in schirme))
            self.resize(breite, hoehe)
            # Die Titelleiste muss erreichbar bleiben: Es genuegt nicht,
            # dass irgendeine Ecke auf einem Bildschirm liegt.
            kopf = QtCore.QRect(x, y, breite, 40)
            if any(s.intersects(kopf) and s.contains(QtCore.QPoint(x + 60, y + 10))
                   for s in schirme):
                self.move(x, y)
        if d.get('protokoll') is not None:
            an = bool(d.get('protokoll'))
            self.btn_log.setChecked(an)
            self._on_log_toggled(an)
        self._fenster_stand = d
        QtCore.QTimer.singleShot(0, self._teiler_herstellen)
        if d.get('voll'):
            QtCore.QTimer.singleShot(0, self.showMaximized)

    def _teiler_herstellen(self):
        """Legt die gemerkte Aufteilung an - erst wenn das Fenster steht."""
        d = getattr(self, '_fenster_stand', None)
        if not isinstance(d, dict):
            return
        for teiler, schluessel in ((self.splitter, 'teiler_quer'),
                                   (self.teiler_hoch, 'teiler_hoch')):
            masse = d.get(schluessel)
            if (isinstance(masse, list) and len(masse) == teiler.count()
                    and all(isinstance(m, int) and m >= 0 for m in masse)
                    and sum(masse) > 0):
                teiler.setSizes(masse)

    def _save_settings(self):
        data = {}
        for key, w in self._settings_widgets().items():
            if isinstance(w, QtWidgets.QComboBox):
                data[key] = w.currentIndex()
            elif isinstance(w, QtWidgets.QSlider):
                data[key] = w.value()
            elif isinstance(w, QtWidgets.QLineEdit):
                data[key] = w.text()
            else:
                data[key] = w.isChecked()
        data['raw_mode_selected'] = self.rb_raw.isChecked()
        data['custom_out_dir'] = self.custom_out_dir
        konfig_setzen('einstellungen', data)

    def _load_settings(self):
        data = konfig_lesen('einstellungen', standard=None)
        if not isinstance(data, dict):
            return
        for key, w in self._settings_widgets().items():
            if key not in data:
                continue
            v = data[key]
            try:
                w.blockSignals(True)
                if isinstance(w, QtWidgets.QComboBox):
                    if 0 <= int(v) < w.count():
                        w.setCurrentIndex(int(v))
                elif isinstance(w, QtWidgets.QSlider):
                    w.setValue(int(v))
                elif isinstance(w, QtWidgets.QLineEdit):
                    w.setText(str(v))
                else:
                    w.setChecked(bool(v))
            except (TypeError, ValueError):
                pass
            finally:
                w.blockSignals(False)
        self.custom_out_dir = data.get('custom_out_dir', '')
        self._on_engine_changed()
        if data.get('raw_mode_selected'):
            self.rb_raw.blockSignals(True)
            self.rb_raw.setChecked(True)
            self.rb_raw.blockSignals(False)
        self._on_smooth_changed(self.slider_smooth.value())
        self._on_ev_changed(self.slider_ev.value())
        self.btn_custom_dir.setVisible(self.cmb_export_dir.currentIndex() == 3)
        self._on_log_toggled(self.btn_log.isChecked())
        self._update_visibility()
        self._recompute_sun_curve()

    def closeEvent(self, event):
        self._save_settings()
        self._fenster_merken()
        # Abgebrochene Vorschauen, die noch auf ihre Engine warten
        for faden in list(NACHLAUFENDE_FAEDEN):
            faden.wait(3000)
        if self.gallery_worker and self.gallery_worker.isRunning():
            self.gallery_worker._abort = True
            # Nur noch die Bilder, die gerade gelesen werden, laufen zu Ende
            # (der Rest ist gestrichen) - meist Sekundenbruchteile.
            self.gallery_worker.wait(15000)
        # Bildleiste: RapidRAW wird dabei beendet, der Faden endet gleich
        for faden in getattr(self, '_bl_faeden', []):
            faden.abbrechen()
        for faden in getattr(self, '_bl_faeden', []):
            faden.wait(15000)
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            # Lange genug, dass der Lauf seine Engines selbst beendet
            # (freundlich, nach 5 s hart) - sonst endete Purelapse vorher,
            # und die Engines rechneten ohne Ende weiter.
            self.worker.wait(12000)
        # Die Nachfrage bei GitHub haengt hoechstens an ihrer Zeitgrenze;
        # ohne dieses Warten koennte Qt den Faden unter sich wegraeumen.
        faden = getattr(self, '_update_faden', None)
        if faden is not None and faden.isRunning():
            faden.wait(UPDATE_TIMEOUT * 1000 + 2000)
        event.accept()
def main():
    multiprocessing.freeze_support()
    # Fuer die Startprobe beim Bauen: alle Module sind geladen, Qt laeuft -
    # damit ist gezeigt, dass das Paket vollstaendig ist. Kein Fenster.
    if "--version" in sys.argv[1:]:
        print(f"Purelapse {VERSION}")
        return
    app_instance.setStyle("Fusion")
    platzierer = DialogPlatzierer(app_instance)
    app_instance.installEventFilter(platzierer)
    dateidialog_pause = DateiDialogPause(app_instance)
    app_instance.installEventFilter(dateidialog_pause)
    win = MainWindow()
    win.show()
    # Der Startdialog erst, wenn das Hauptfenster seinen Platz hat - sonst
    # weiss niemand, auf welchem Bildschirm er erscheinen soll.
    QtCore.QTimer.singleShot(150, win._startauswahl)
    # Erst deutlich spaeter nach einer neueren Fassung sehen: Der Start
    # gehoert dem Fenster und dem Ordner, nicht dem Netz.
    QtCore.QTimer.singleShot(2500, win._update_pruefen_starten)
    sys.exit(app_instance.exec_())


if __name__ == "__main__":
    main()
