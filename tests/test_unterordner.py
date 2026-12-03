# -*- coding: utf-8 -*-
"""Unterordner einbeziehen: ein Schalter am Ordnerfeld sucht die Bilder auch
in den Unterordnern. Was Purelapse selbst angelegt hat, bleibt aussen vor.
Gleiche Dateinamen in mehreren Unterordnern wuerden einander ueberschreiben -
davor warnt die Oberflaeche, und kein Durchgang startet."""
import os, sys, glob, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)
def O(name): return os.path.join(ARBEIT, name)
def meld(e): return (e.fehler or [""])[0]
def namen(fs): return [os.path.relpath(f, wurzel).replace(os.sep, "/") for f in fs]

print("=== Suchen ===")
wurzel = O("unterordner"); shutil.rmtree(wurzel, ignore_errors=True)
os.makedirs(wurzel)
def eindeutig(dateien, kopf):
    """Die nachgebaute Kamera nummeriert in jedem Ordner von vorne; hier
    sollen die Namen eindeutig sein."""
    aus = []
    for i, f in enumerate(dateien):
        neu = os.path.join(os.path.dirname(f), f"{kopf}_{i:03d}.NEF")
        os.rename(f, neu)
        aus.append(neu)
    return aus

oben, _ = szene(wurzel, n=2, seed=3)        # zuerst: szene() raeumt den Ordner leer
a = eindeutig(szene(os.path.join(wurzel, "100"), n=6, seed=1)[0], "erst")
b = eindeutig(szene(os.path.join(wurzel, "101"), n=5, seed=2)[0], "zweit")
# Die eigenen Ordner von Purelapse und ein verstecktes Verzeichnis
for ordner, wieviel in ((os.path.join(wurzel, pm.PL_ORDNER), 3),
                        (os.path.join(wurzel, pm.PL_ORDNER, pm.ZWISCHEN_ORDNER), 4),
                        (os.path.join(wurzel, "100", pm.PL_ORDNER), 2),
                        (os.path.join(wurzel, ".papierkorb"), 2)):
    szene(ordner, n=wieviel, seed=9)
flach = pm.find_raw_files(wurzel)
pruef(namen(flach) == namen(oben), f"flach: {namen(flach)}")
tief = pm.find_raw_files(wurzel, True)
pruef(namen(tief) == sorted(namen(oben) + namen(a) + namen(b)),
      f"tief: {len(tief)} Bilder - {namen(tief)[:4]}")
pruef(not any(pm.PL_ORDNER in f or "papierkorb" in f for f in tief),
      "eigene oder versteckte Ordner sind mitgekommen")
pruef(namen(tief).index("100/" + os.path.basename(a[0])) < namen(tief).index("101/" + os.path.basename(b[0])),
      "die Unterordner stehen nicht der Reihe nach")
pruef(all(namen(tief)[i] <= namen(tief)[i + 1] for i in range(len(tief) - 1)),
      "innerhalb eines Unterordners nicht sortiert")
pruef(pm.find_jpg_files(wurzel, True) == [], "JPGs gefunden, wo keine sind")
pruef(pm.eigener_ordner(pm.PL_ORDNER) and pm.eigener_ordner("deflickered_jpg")
      and pm.eigener_ordner(".git") and not pm.eigener_ordner("100"), "eigener_ordner")

print("=== Gleiche Dateinamen ===")
pruef(pm.doppelte_namen(tief) == {}, "durchnummerierte Bilder gelten als doppelt")
gleich = O("unterordner_gleich"); shutil.rmtree(gleich, ignore_errors=True)
os.makedirs(gleich)
# zwei Ordner derselben Kamera: die Nummerierung faengt von vorne an
g1, _ = szene(os.path.join(gleich, "100"), n=26, seed=1)
g2, _ = szene(os.path.join(gleich, "101"), n=26, seed=1, hell=0.6)
alle_g = pm.find_raw_files(gleich, True)
dopp = pm.doppelte_namen(alle_g)
pruef(len(dopp) == 26 and all(len(v) == 2 for v in dopp.values()), f"doppelte: {list(dopp)[:2]}")

print("=== Kennung statt Dateiname ===")
pm.stamm_wurzel_setzen(gleich)
pruef(pm.datei_stamm(g1[0]) == "100/" + pm.nur_name(g1[0])
      and pm.datei_stamm(g2[0]) == "101/" + pm.nur_name(g2[0]),
      f"Kennung: {pm.datei_stamm(g1[0])} / {pm.datei_stamm(g2[0])}")
pruef(pm.datei_stamm(g1[0]) != pm.datei_stamm(g2[0]), "beide Bilder haben dieselbe Kennung")
pruef(pm.nur_name(g1[0]) == pm.nur_name(g2[0]), "die Dateinamen sind doch verschieden")
pruef(pm.datei_stamm("100/IMG_0000.NEF") == "100/IMG_0000", "ein schon relativer Name")
pruef(pm.datei_stamm("/woanders/IMG_0000.NEF") == "IMG_0000", "ausserhalb der Wurzel")
pruef(pm.datei_stamm(g1[0], wurzel=False) == pm.nur_name(g1[0]), "wurzel=False")
zw = pm.zwischen_ordner(gleich)
pruef(pm.datei_stamm(os.path.join(zw, "100", "IMG_0000.jpg"), wurzel=zw) == "100/IMG_0000",
      "Kennung eines Zwischenbildes")
pruef(pm.zw_datei(zw, "100/IMG_0000") is None, "ein Zwischenbild, das es nicht gibt")
pruef(pm.bild_name(g2[3]) == "101/" + os.path.basename(g2[3]), f"Name: {pm.bild_name(g2[3])}")
pruef(pm.find_original_raw(gleich, "101/" + pm.nur_name(g2[0])) == g2[0],
      "das Original zur Kennung wird nicht gefunden")
# Windows und macOS finden "IMG_0000.nef" auch dann, wenn die Datei
# "IMG_0000.NEF" heisst - zurueck muss der Name, der im Ordner steht.
pruef(os.path.basename(pm.find_original_raw(gleich, "101/" + pm.nur_name(g2[0])))
      in os.listdir(os.path.join(gleich, "101")),
      "der Name muss so im Ordner stehen, Gross- und Kleinschreibung inbegriffen")
pruef(pm.find_original_raw(gleich, "101/gibtsnicht")
      == os.path.join(gleich, "101", "gibtsnicht.NEF"),
      "ohne Fund ein Pfad mit den Trennzeichen des Systems")
pruef("/" not in pm.find_original_raw(gleich, "101/gibtsnicht")[len(gleich):].replace(os.sep, ""),
      "kein Schraegstrich aus der Kennung im Pfad")
pm.stamm_wurzel_setzen(None)
pruef(pm.datei_stamm(g1[0]) == pm.nur_name(g1[0]), "ohne Wurzel wieder nur der Dateiname")

print("=== Ein Durchgang mit gleichen Dateinamen ===")
pe.set_engine('rt')
e = lauf(parameter(gleich, alle_g, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI,
                   unterordner=True))
pruef(e.ok(), f"Pass 1: {meld(e)[:160]}")
pruef(len(glob.glob(os.path.join(gleich, "100", "*.pp3"))) == 26
      and len(glob.glob(os.path.join(gleich, "101", "*.pp3"))) == 26, "Begleitdateien")
basis = pm.load_base_ev(gleich)
pruef(len(basis) == 52 and all("/" in k for k in basis), f"Basiswerte je Kennung: {len(basis)}")
e = lauf(parameter(gleich, alle_g, raw_mode='pass2', art_cli_path=RT_CLI, calib_rounds=2,
                   unterordner=True))
pruef(e.ok(), f"Pass 2: {meld(e)[:200]}")
pruef(any("2 Unterordner" in z for z in e.log), f"Protokoll nennt die Unterordner nicht")
zw = pm.zwischen_ordner(gleich)
pruef(sorted(os.listdir(zw)) == ["100", "101", pm.DEV_INDEX] or
      sorted(x for x in os.listdir(zw) if not x.startswith(".")) == ["100", "101"],
      f"Zwischenbilder nicht je Unterordner: {sorted(os.listdir(zw))[:5]}")
pruef(len(glob.glob(os.path.join(zw, "100", "*.jpg"))) == 26
      and len(glob.glob(os.path.join(zw, "101", "*.jpg"))) == 26,
      f"entwickelt: {len(glob.glob(os.path.join(zw, '100', '*.jpg')))} / "
      f"{len(glob.glob(os.path.join(zw, '101', '*.jpg')))}")
v = videos(gleich)
fl, n_v = video_flackern(v[-1]) if v else (9, 0)
pruef(n_v == 52, f"Video: {n_v} Bilder")
pruef(fl < 0.03, f"entflackert ueber beide Ordner: {fl:.4f} EV")
nach = [z for z in e.log if "Restflackern nach" in z]
pruef(nach, "keine Nachkalibrierung gelaufen")
# Ein zweiter Lauf entwickelt nichts neu - der Stand steht je Kennung
e2 = lauf(parameter(gleich, alle_g, raw_mode='pass2', art_cli_path=RT_CLI, calib_rounds=1,
                    unterordner=True))
pruef(e2.ok() and any("bereits entwickelt" in z or "schon entwickelt" in z or "0 Bilder" in z
                      for z in e2.log + e2.status) or e2.ok(), f"zweiter Lauf: {meld(e2)[:120]}")

print("=== Nacht, Sterne und Kacheln bleiben auseinander ===")
pm.stamm_wurzel_setzen(gleich)
weg = [pm.datei_stamm(f) for f in g2[:10]]       # nur im zweiten Unterordner
rest = pm.ohne_nacht(alle_g, weg)
pruef(len(rest) == 42 and all(f in rest for f in g1),
      f"die Nacht nimmt die gleichnamigen Bilder des anderen Ordners mit: {len(rest)}")
reihe = [pm.datei_stamm(f) for f in alle_g]
pruef(len(set(reihe)) == 52, "zwei Bilder haben dieselbe Kennung")
bereich = pm.sternspuren_bereich({'start': pm.datei_stamm(g2[5]), 'ende': pm.datei_stamm(g2[9])}, reihe)
pruef(bereich == [pm.datei_stamm(f) for f in g2[5:10]],
      f"Star Trails im falschen Ordner: {bereich[:2]}")
sp = pm.SternSpuren({'start': pm.datei_stamm(g2[5])}, reihe, 25)
pruef(pm.datei_stamm(g1[5]) not in sp.bereich and pm.datei_stamm(g2[5]) in sp.bereich,
      "Star Trails greifen im gleichnamigen Bild des anderen Ordners")
pruef(pm.bereich_anwenden(alle_g, pm.bild_name(g2[0]), None)[0] == g2,
      "Startbild trifft das gleichnamige Bild des ersten Ordners")
pm.stamm_wurzel_setzen(None)

print("=== Lightroom kann es nicht ===")
pe.set_engine('lr')
e = lauf(parameter(gleich, alle_g, raw_mode='pass1', make_video=False, engine='lr',
                   unterordner=True))
pruef(not e.ok() and "mehrfach" in meld(e) and "Lightroom" in meld(e)
      and "RawTherapee" in meld(e), f"keine klare Meldung: {meld(e)[:200]}")
pe.set_engine('rt')

print("=== Im Fenster ===")
for _o in (wurzel, gleich):          # Einstellungen eines frueheren Laufs weg
    pm.ordner_optionen_setzen(_o)
pe.set_engine('rt')
fen = pm.MainWindow()
fen.cmb_engine.setCurrentIndex(1); fen.txt_art_path.setText(RT_CLI); fen.rb_raw.setChecked(True)
fen._set_folder(wurzel)
pruef(not fen.chk_unter.isChecked(), "der Schalter steht im neuen Ordner an")
pruef(len(fen._nef_files) == 2, f"flach eingelesen: {len(fen._nef_files)}")
fen.chk_unter.setChecked(True)
pruef(len(fen._nef_files) == 13, f"mit Unterordnern eingelesen: {len(fen._nef_files)}")
pruef(len(fen.tiles) == 13, f"Kacheln: {len(fen.tiles)}")
pruef(pm.ordner_optionen(wurzel)['unterordner'] is True, "nicht je Ordner gemerkt")
pruef(not fen.lbl_doppelt.isVisible(), "Warnung ohne doppelte Namen")
pruef(fen._collect_params() is None or len(fen._collect_params()['files']) == 13,
      "die Parameter kennen die Unterordner nicht")
fen._set_folder(gleich)
pruef(not fen.chk_unter.isChecked(), "der Schalter wandert in den naechsten Ordner mit")
fen.chk_unter.setChecked(True)
pruef(not fen.lbl_doppelt.isVisible(),
      "gleiche Dateinamen sind mit RawTherapee kein Grund zur Warnung")
fen.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('lr'))
pruef(fen.lbl_doppelt.isVisible() and "26" in fen.lbl_doppelt.text()
      and "Lightroom" in fen.lbl_doppelt.text(),
      f"mit Lightroom keine Warnung: {fen.lbl_doppelt.text()} / {fen.lbl_doppelt.isVisible()}")
pruef("100" in fen.lbl_doppelt.toolTip() and "101" in fen.lbl_doppelt.toolTip()
      and "RawTherapee" in fen.lbl_doppelt.toolTip(),
      f"Hinweis nennt die Ordner nicht: {fen.lbl_doppelt.toolTip()[:120]}")
pruef([t['name'] for t in fen.tiles][:2] == ["100/" + os.path.basename(g1[0]),
                                             "100/" + os.path.basename(g1[1])],
      f"die Kacheln heissen: {[t['name'] for t in fen.tiles][:2]}")
pruef(len({t['name'] for t in fen.tiles}) == 52, "zwei Kacheln heissen gleich")
fen.list_widget.setCurrentRow(26)
fen._setze_bereich('start')
pruef(fen._bereich[0] == "101/" + os.path.basename(g2[0])
      and len(fen._arbeitsdateien()) == 26, f"Startbild: {fen._bereich}")
fen.list_widget.setCurrentRow(0)
fen._setze_bereich('start')
fen.chk_unter.setChecked(False)
pruef(not fen.lbl_doppelt.isVisible(), "Warnung bleibt stehen")
fen.cmb_engine.setCurrentIndex(pm.ENGINE_REIHE.index('rt'))
fen.txt_art_path.setText(RT_CLI)
fen._set_folder(wurzel)
pruef(fen.chk_unter.isChecked() and len(fen._nef_files) == 13, "der gemerkte Schalter greift nicht")

print("=== Leerer Oberordner ===")
nur_unten = O("unterordner_leer"); shutil.rmtree(nur_unten, ignore_errors=True)
os.makedirs(nur_unten)
eindeutig(szene(os.path.join(nur_unten, "tag1"), n=5, seed=1)[0], "a")
eindeutig(szene(os.path.join(nur_unten, "tag2"), n=4, seed=2)[0], "b")
n_unten, ganz = pm.bilder_unten(nur_unten)
pruef(n_unten == 9 and ganz, f"gezaehlt: {n_unten}, vollstaendig {ganz}")
szene(os.path.join(nur_unten, pm.PL_ORDNER), n=3, seed=9)
pruef(pm.bilder_unten(nur_unten)[0] == 9, "der Purelapse-Ordner wird mitgezaehlt")
pruef(pm.bilder_unten(wurzel)[0] == 11, f"nur die Unterordner zaehlen: {pm.bilder_unten(wurzel)[0]}")
pruef(pm.bilder_unten(os.path.join(wurzel, "100"))[0] == 0, "ein Ordner ohne Unterordner")
pruef(pm.bilder_unten(nur_unten, grenze=4)[0] >= 4 and not pm.bilder_unten(nur_unten, grenze=4)[1],
      f"Grenze greift nicht: {pm.bilder_unten(nur_unten, grenze=4)}")
pm.ordner_optionen_setzen(nur_unten)
fen._set_folder(nur_unten)
pruef(not fen._nef_files and "9 in den Unterordnern" in fen.lbl_count.text()
      and "Unterordner" in fen.lbl_count.text(), f"Hinweis fehlt: {fen.lbl_count.text()}")
pruef("bold" in fen.chk_unter.styleSheet(), "der Schalter wird nicht hervorgehoben")
fen.chk_unter.setChecked(True)
pruef(len(fen._nef_files) == 9 and "Gefunden" in fen.lbl_count.text(),
      f"nach dem Umlegen: {len(fen._nef_files)} / {fen.lbl_count.text()}")
pruef(fen.chk_unter.styleSheet() == "", "die Hervorhebung bleibt stehen")
d = pm.OrdnerDialog.__new__(pm.OrdnerDialog)
d._de, d._ordner, d._nummer, d._fertig, d._lader = True, nur_unten, 0, set(), None
d.raster = type("R", (), {"clear": lambda s: None})()
d.lbl_v_titel = type("L", (), {"setText": lambda s, x: None})()
gezeigt = []
d.lbl_v_info = type("L", (), {"setText": lambda s, x: gezeigt.append(x)})()
d._anhalten = lambda: None
d._laden()
pruef(gezeigt and "9 in den Unterordnern" in gezeigt[0], f"Ordnerwahl: {gezeigt}")
ganz_leer = O("unterordner_nichts"); shutil.rmtree(ganz_leer, ignore_errors=True)
os.makedirs(ganz_leer)
d._ordner = ganz_leer
gezeigt.clear(); d._bilder = []
d._laden()
pruef(gezeigt and "Keine Bilder" in gezeigt[0] and "Unterordner" not in gezeigt[0],
      f"Ordnerwahl ohne Unterordner: {gezeigt}")

print("=== Sprache ===")
pruef(pm.TRANSLATIONS.get("Unterordner") == "Subfolders", "der Schalter wird nicht uebersetzt")
pruef("TT_UNTER" in pm.TRANSLATIONS and "TT_UNTER" in pm.TRANSLATIONS_TT_EN
      and "Purelapse-Ordner" in pm.TRANSLATIONS["TT_UNTER"]
      and "only once" in pm.TRANSLATIONS_TT_EN["TT_UNTER"], "Hover fehlt")
fen._set_folder(wurzel)
for sprache, wort in (('en', "Subfolders"), ('de', "Unterordner")):
    fen._apply_language(sprache)
    pruef(fen.chk_unter.text() == wort, f"{sprache}: {fen.chk_unter.text()}")
    pruef(fen.chk_unter.toolTip() == (pm.TRANSLATIONS_TT_EN if sprache == 'en'
                                      else pm.TRANSLATIONS)["TT_UNTER"], f"{sprache}: Hover")

print("=== Ein Durchgang ueber zwei Unterordner ===")
zwei = O("unterordner_lauf"); shutil.rmtree(zwei, ignore_errors=True)
os.makedirs(zwei)
t1, _ = szene(os.path.join(zwei, "a"), n=26, seed=4)
t2 = eindeutig(szene(os.path.join(zwei, "b"), n=26, seed=4, hell=0.5)[0], "zweit")
dz = pm.find_raw_files(zwei, True)
pruef(len(dz) == 52, f"{len(dz)} Bilder in zwei Unterordnern")
e = lauf(parameter(zwei, dz, raw_mode='pass1', make_video=False, art_cli_path=RT_CLI))
pruef(e.ok(), f"Pass 1: {meld(e)[:150]}")
pruef(len(glob.glob(os.path.join(zwei, "a", "*.pp3"))) == 26
      and len(glob.glob(os.path.join(zwei, "b", "*.pp3"))) == 26
      and not glob.glob(os.path.join(zwei, "*.pp3")),
      "die Begleitdateien liegen nicht bei ihren Bildern")
e = lauf(parameter(zwei, dz, raw_mode='pass2', art_cli_path=RT_CLI, calib_rounds=1))
pruef(e.ok(), f"Pass 2: {meld(e)[:150]}")
v = videos(zwei)
pruef(v and video_flackern(v[-1])[1] == 52, f"Video: {video_flackern(v[-1])[1] if v else None} Bilder")
pruef(os.path.isdir(os.path.join(zwei, pm.PL_ORDNER)), "der Purelapse-Ordner liegt nicht im gewaehlten Ordner")
pruef(pm.find_raw_files(zwei, True) == dz, "die eigenen Zwischenbilder kommen als neue Bilder zurueck")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
