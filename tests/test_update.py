# -*- coding: utf-8 -*-
"""
Nachsehen, ob es eine neuere Fassung gibt.

Purelapse fragt hoechstens einmal am Tag bei GitHub nach. Findet sich
etwas, blitzt das Logo oben rechts; ein Klick darauf holt den Balken
hervor. Hier wird das Rechnen dahinter geprueft, gegen einen
nachgebauten Server statt gegen GitHub selbst.
"""
import os, sys, json, re, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
from PyQt5 import _basis
import purelapse_engines as pe
import purelapse_design as design

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)


def release(marke, vorab=True, dateien=("AppImage", "exe"), entwurf=False,
            datum="2026-12-09T09:41:53Z"):
    anhang = []
    if "AppImage" in dateien:
        anhang.append({'name': f"Purelapse-{marke}-x86_64.AppImage",
                       'browser_download_url': f"https://dl/{marke}.AppImage"})
    if "exe" in dateien:
        anhang.append({'name': f"Purelapse-{marke}-windows-x64.exe",
                       'browser_download_url': f"https://dl/{marke}.exe"})
    r = {'tag_name': "v" + marke, 'prerelease': vorab, 'published_at': datum,
         'html_url': f"https://github.com/purelapse/purelapse/releases/tag/v{marke}",
         'assets': anhang}
    if entwurf:
        r['draft'] = True
    return r


print("=== 1. Versionsnummern vergleichen ===")
# Nach Semantic Versioning. Der heikle Teil: Die fertige Fassung steht
# ueber jeder Vorabfassung derselben Nummer, obwohl sie kuerzer ist.
for a, b, soll in (
        ("2.52.0", "2.51.0-rc.1", True),
        ("2.51.0", "2.51.0-rc.1", True),
        ("2.51.0-rc.2", "2.51.0-rc.1", True),
        ("2.51.0-rc.10", "2.51.0-rc.9", True),
        ("2.51.0-rc.1", "2.51.0-beta", True),
        ("2.51.0-rc.1", "2.51.0-rc", True),
        ("2.51.0-rc.1", "2.51.0-rc.1", False),
        ("2.51.0-rc.1", "2.51.0", False),
        ("2.50.0", "2.51.0-rc.1", False),
        ("2.9.0", "2.10.0", False),
        ("3.0.0", "2.99.99", True),
        ("v2.52.0", "2.51.0-rc.1", True),
        ("2.51.1-beta", "2.51.0", True)):
    pruef(pm.version_neuer(a, b) is soll, f"{a} > {b} soll {soll} sein")
# Unsinn darf nicht hochkommen, sondern muss hinten landen.
for murks in ("", None, "keine Nummer", "v"):
    pruef(not pm.version_neuer(murks, "0.0.1"),
          f"aus {murks!r} darf keine neue Fassung werden")
# Und was gar nicht wie eine Nummer aussieht, wird gar nicht erst
# verglichen - sonst koennte eine Marke wie "2..x" oder "release-2026"
# ein Update vortaeuschen, das es nicht gibt.
for gut in ("2.51.0", "v2.51.0-rc.1", "2.51", "10.0.3-beta.2"):
    pruef(pm.version_gueltig(gut), f"{gut} soll gelten")
for schlecht in ("", None, "v", "2..x", "release-2026", "zwei.fuenf", "2"):
    pruef(not pm.version_gueltig(schlecht), f"{schlecht!r} darf nicht gelten")
pruef(pm.version_schluessel("2.51.0") > pm.version_schluessel("2.51.0-rc.1"),
      "fertig schlaegt vorab")

print("\n=== 2. Der Sprungpunkt auf der Versionsseite ===")
# Die Seite fuehrt je Nummer einen Abschnitt: id="v2-51-0".
for text, soll in (("2.51.0-rc.1", "v2-51-0"), ("v2.46.1-beta", "v2-46-1"),
                   ("3.0.0", "v3-0-0"), ("2.51", "v2-51-0")):
    pruef(pm.version_anker(text) == soll,
          f"Anker fuer {text}: {pm.version_anker(text)} statt {soll}")
seite = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "docs", "versionen.html"), encoding="utf-8").read()
pruef(f'id="{pm.version_anker(pm.VERSION)}"' in seite,
      f"die Versionsseite kennt {pm.version_anker(pm.VERSION)} nicht - "
      "dann ginge der Verweis aus dem Balken ins Leere")

print("\n=== 4. Die neueste heraussuchen ===")
liste = [release("2.50.0-beta"), release("2.51.0-rc.1"), release("2.49.0-beta")]
fund = pm.update_auswerten(liste, "2.50.0-beta")
pruef(fund.get('version') == "2.51.0-rc.1",
      f"die neueste wird nicht gefunden: {fund}")
pruef(fund.get('marke') == "v2.51.0-rc.1" and fund.get('vorab') is True
      and fund.get('datum') == "2026-12-09",
      f"die Angaben stimmen nicht: {fund}")
# Aus GitHub wird nur die Nummer uebernommen. Keine Adresse von dort
# soll im Programm landen - heruntergeladen wird auf purelapse.org.
pruef(not any("github" in str(w).lower() for w in fund.values()),
      f"eine GitHub-Adresse ist im Befund gelandet: {fund}")
pruef(pm.update_auswerten(liste, "2.51.0-rc.1") == {},
      "wer schon die neueste hat, bekommt nichts gemeldet")
pruef(pm.update_auswerten(liste, "2.52.0") == {},
      "wer eine neuere hat als GitHub, auch nicht")
# Entwuerfe sind nicht veroeffentlicht und zaehlen nicht mit.
pruef(pm.update_auswerten(liste + [release("3.0.0", entwurf=True)],
                          "2.51.0-rc.1") == {},
      "ein Entwurf wird als Fassung gemeldet")
# Die Reihenfolge der Liste darf nichts entscheiden.
pruef(pm.update_auswerten(list(reversed(liste)), "2.50.0-beta").get('version')
      == "2.51.0-rc.1", "die Reihenfolge der Liste entscheidet mit")
pruef(pm.update_auswerten([], "2.0.0") == {} and pm.update_auswerten(None, "2.0.0") == {},
      "eine leere Liste")
pruef(pm.update_auswerten([{'tag_name': ''}, None, "Unsinn"], "2.0.0") == {},
      "kaputte Eintraege duerfen nicht hochkommen")

print("\n=== 5. Gegen einen nachgebauten Server ===")
ANTWORT = {'inhalt': liste, 'code': 200}
class GitHub(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(ANTWORT['code'])
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(ANTWORT['inhalt']).encode())
    def log_message(self, *a):
        pass
srv = HTTPServer(("127.0.0.1", 0), GitHub)
threading.Thread(target=srv.serve_forever, daemon=True).start()
pm.GITHUB_RELEASES = f"http://127.0.0.1:{srv.server_port}/releases"

geholt = pm.update_abfragen()
pruef(isinstance(geholt, list) and len(geholt) == 3, f"die Liste kommt an: {type(geholt)}")
pruef(pm.update_suchen("2.50.0-beta").get('version') == "2.51.0-rc.1",
      "der ganze Weg vom Server bis zum Befund")
pruef(pm.update_suchen("2.51.0-rc.1") == {}, "nichts Neues ist ein leeres Dict")
# Nicht erreichbar ist etwas anderes als "nichts Neues": None.
pruef(pm.update_abfragen("http://127.0.0.1:1/x", timeout=2) is None,
      "ein toter Anschluss muss None geben")
pruef(pm.update_suchen(url="http://127.0.0.1:1/x", timeout=2) is None,
      "und das muss bis oben durchkommen")
ANTWORT['code'] = 404
pruef(pm.update_abfragen() is None, "ein Fehlercode gibt None")
ANTWORT['code'] = 200
ANTWORT['inhalt'] = {'message': 'Not Found'}
pruef(pm.update_abfragen() is None, "ein Dict statt einer Liste gibt None")
ANTWORT['inhalt'] = liste

print("\n=== 6. Was gemerkt wird ===")
pe.konfig_setzen('update', None)
pe.konfig_setzen('update_pruefen', None)
pruef(pm.update_gemerkt() == {} and pm.update_zu_melden() == {},
      "ohne Vermerk gibt es nichts zu melden")
pruef(pm.update_faellig(), "ohne Vermerk wird nachgesehen")

pm.update_merken(pm.update_auswerten(liste, "2.50.0-beta"))
stand = pm.update_gemerkt()
pruef(stand.get('version') == "2.51.0-rc.1" and stand.get('geprueft'),
      f"der Befund wird nicht gemerkt: {stand}")
pruef(not pm.update_faellig(), "gleich danach wird nicht noch einmal gefragt")
pruef(pm.update_faellig(jetzt_zeit=time.time() + pm.UPDATE_ABSTAND + 1),
      "nach einem Tag wird wieder gefragt")
# Eine zurueckgestellte Uhr darf die Nachfrage nicht fuer immer sperren.
pruef(pm.update_faellig(jetzt_zeit=time.time() - 10 * pm.UPDATE_ABSTAND),
      "ein Vermerk aus der Zukunft sperrt das Nachsehen")

# Nicht erreichbar: Der Zeitpunkt wandert, der Befund bleibt stehen.
pm.update_merken(None)
pruef(pm.update_gemerkt().get('version') == "2.51.0-rc.1",
      "ein Aussetzer loescht den letzten Befund")
pruef(not pm.update_faellig(), "auch ein Aussetzer zaehlt als Nachfrage")
# Nachgesehen und nichts gefunden: Der alte Befund faellt weg.
pm.update_merken({})
pruef(not pm.update_gemerkt().get('version'),
      f"ein ueberholter Befund bleibt stehen: {pm.update_gemerkt()}")

print("\n=== 7. Weggeklickt ===")
pe.konfig_setzen('update', None)
pm.update_merken({'version': "9.9.9", 'vorab': False, 'marke': "v9.9.9"})
pruef(pm.update_zu_melden().get('version') == "9.9.9", "9.9.9 muss gemeldet werden")
pm.update_wegklicken("9.9.9")
pruef(pm.update_zu_melden() == {}, "nach dem Wegklicken ist Ruhe")
pruef(pm.update_gemerkt().get('version') == "9.9.9",
      "der Befund selbst bleibt - nur gemeldet wird er nicht mehr")
# Eine noch neuere meldet sich wieder.
pm.update_merken({'version': "9.9.10", 'vorab': False, 'marke': "v9.9.10"})
pruef(pm.update_zu_melden().get('version') == "9.9.10",
      "eine neuere Fassung muss sich wieder melden")
pruef(not pm.update_gemerkt().get('weggeklickt'),
      "eine ueberholte Merkung wird nicht mehr gebraucht und faellt weg")
# Dieselbe noch einmal gefunden: weiter Ruhe.
pm.update_wegklicken("9.9.10")
pm.update_merken({'version': "9.9.10", 'vorab': False, 'marke': "v9.9.10"})
pruef(pm.update_zu_melden() == {}, "dieselbe Fassung darf nicht wiederkommen")
# Eine aeltere als die eigene wird nie gemeldet.
pe.konfig_setzen('update', None)
pm.update_merken({'version': "0.1.0", 'vorab': False})
pruef(pm.update_zu_melden() == {}, "eine aeltere Fassung darf nichts melden")

print("\n=== 8. Der Schalter ===")
pe.konfig_setzen('update', None)
pruef(pm.update_faellig(), "eingeschaltet wird nachgesehen")
pe.konfig_setzen('update_pruefen', False)
pruef(not pm.update_faellig(), "ausgeschaltet wird nicht nachgesehen")
pe.konfig_setzen('update_pruefen', True)
pruef(pm.update_faellig(), "wieder eingeschaltet")

print("\n=== 9. Der Balken ===")
balken = pm.UpdateBalken()
pruef(not balken.isVisible(), "der Balken ist zu Anfang verborgen")
neu = {'version': "2.52.0", 'marke': "v2.52.0", 'vorab': False}
balken.setzen(neu, 'de')
text = balken.lbl.text()
pruef("2.52.0" in text and pm.VERSION in text,
      f"beide Versionsnummern muessen dastehen: {text}")
pruef("<a href=" in text, f"die Nummern muessen anklickbar sein: {text}")
pruef("Testversion" not in text, "eine fertige Fassung ist keine Testversion")
pruef(balken.btn_laden.text() == "Herunterladen", balken.btn_laden.text())
balken.setzen(dict(neu, vorab=True), 'de')
pruef("Testversion" in balken.lbl.text(),
      f"eine Vorabfassung muss als solche dastehen: {balken.lbl.text()}")
balken.setzen(neu, 'en')
pruef("is out" in balken.lbl.text() and balken.btn_laden.text() == "Download"
      and "ist da" not in balken.lbl.text(),
      f"die englische Fassung: {balken.lbl.text()}")
# Die drei Signale
gesehen = []
balken.versionen.connect(lambda: gesehen.append('versionen'))
balken.herunterladen.connect(lambda: gesehen.append('laden'))
balken.geschlossen.connect(lambda: gesehen.append('zu'))
balken.lbl.linkActivated.emit("versionen")
balken.btn_laden.clicked.emit()
balken.setVisible(True)
balken.btn_zu.clicked.emit()
pruef(gesehen == ['versionen', 'laden', 'zu'], f"die Signale: {gesehen}")
pruef(not balken.isVisible(), "der Schliessen-Knopf macht den Balken zu")

print("\n=== 10. Das Logo blitzt ===")
class _Takt:
    """Schreibt auf, statt zu laufen: Die Attrappe von QTimer loest
    sofort aus und kennt kein isActive()."""
    def __init__(self):
        self.an = False
        self.timeout = _basis.Sig()
    def setInterval(self, ms): pass
    def setSingleShot(self, b): pass
    def start(self, *a): self.an = True
    def stop(self): self.an = False
    def isActive(self): return self.an


knopf = pm.LogoKnopf()
knopf._blitz_takt, knopf._blitz_pause = _Takt(), _Takt()
pruef(knopf._blitz == 0.0 and not knopf._hinweis, "zu Anfang blitzt nichts")
knopf.hinweis_an()
pruef(knopf._hinweis and knopf._blitz_takt.isActive(), "nach hinweis_an blitzt es")
# Der Blitz geht auf und wieder ab, ohne Kante an beiden Enden.
werte = []
for anteil in (0.0, 0.25, 0.5, 0.75, 0.999):
    knopf._blitz_start = time.perf_counter() - anteil * knopf.BLITZ_DAUER
    knopf._blitz_weiter()
    werte.append(knopf._blitz)
pruef(werte[0] < werte[1] < werte[2] and werte[2] > werte[3] > werte[4],
      f"der Blitz soll auf- und wieder abschwellen: "
      f"{[round(w, 3) for w in werte]}")
pruef(max(werte) <= 1.0 and min(werte) >= 0.0, f"zwischen 0 und 1: {werte}")
# Ist er vorbei, ruht der Takt bis zum naechsten Mal.
knopf._blitz_start = time.perf_counter() - 2 * knopf.BLITZ_DAUER
knopf._blitz_weiter()
pruef(knopf._blitz == 0.0 and not knopf._blitz_takt.isActive()
      and knopf._blitz_pause.isActive(),
      "zwischen zwei Blitzen darf nicht gerechnet werden")
knopf.hinweis_aus()
pruef(not knopf._hinweis and not knopf._blitz_takt.isActive()
      and not knopf._blitz_pause.isActive() and knopf._blitz == 0.0,
      "hinweis_aus muss alles anhalten")

print("\n=== 11. Im Info-Fenster ===")
pe.konfig_setzen('update', None)
pe.konfig_setzen('update_pruefen', True)
f = pm.MainWindow()
# Nicht hasattr: Die Attrappe gibt auf jeden Namen etwas zurueck.
pruef(not isinstance(getattr(f, 'balken_update', None), pm.UpdateBalken),
      "der Balken gehoert ins Info-Fenster, nicht ins Hauptfenster")
quelle_f = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
pruef("balken_update" not in quelle_f,
      "im Hauptfenster steht noch ein Balken herum")

# Ohne Befund ist das Info-Fenster wie immer, nur ohne Balken.
gesehen = []
echt_exec = pm.InfoDialog.exec_
pm.InfoDialog.exec_ = lambda self: gesehen.append(self) or 0
f.logo.clicked.emit()
pruef(len(gesehen) == 1, "der Klick aufs Logo zeigt die Info")
pruef(not gesehen[-1].balken.isVisible(),
      "ohne Befund darf kein Balken im Fenster stehen")
pruef(pm.VERSION in gesehen[-1].lbl_text.text(),
      "die eigene Version steht im Info-Fenster")

# Mit Befund steht er drin.
pm.update_merken({'version': "9.9.9", 'marke': "v9.9.9", 'vorab': False})
f.logo.hinweis_an()
f.logo.clicked.emit()
dlg = gesehen[-1]
pruef(dlg.balken.isVisible(), "mit Befund muss der Balken im Fenster stehen")
pruef("9.9.9" in dlg.balken.lbl.text() and pm.VERSION in dlg.balken.lbl.text(),
      f"beide Nummern im Balken: {dlg.balken.lbl.text()}")
pruef(not f.logo._hinweis,
      "das Info-Fenster aufzuschlagen heisst, den Hinweis gesehen zu haben")

# Die Verweise aus dem Balken
offen = pm.QtGui.QDesktopServices.geoeffnet
del offen[:]
dlg.balken.herunterladen.emit()
pruef(offen and offen[-1] == "https://purelapse.org/?von=app#download",
      f"der Knopf fuehrt nicht auf die Downloadseite: {offen[-1:]}")
dlg.balken.versionen.emit()
pruef(offen[-1].startswith("https://purelapse.org/versionen.html")
      and offen[-1].endswith("#v9-9-9"),
      f"die Nummern fuehren nicht zur Versionsseite: {offen[-1:]}")
en = pm.InfoDialog(None, 'en', "", {'version': "9.9.9"})
en.balken.versionen.emit()
pruef("versions.html" in offen[-1], f"auf Englisch die englische Seite: {offen[-1:]}")
en.balken.herunterladen.emit()
pruef(offen[-1] == "https://purelapse.org/en.html?von=app#download",
      f"auf Englisch die englische Downloadseite: {offen[-1:]}")
# GitHub ist nur fuer den Abgleich da. Aus dem Balken fuehrt kein Weg
# dorthin - heruntergeladen wird auf purelapse.org.
pruef(not any("github" in a.lower() for a in offen),
      f"ein Verweis aus dem Balken fuehrt zu GitHub: "
      f"{[a for a in offen if 'github' in a.lower()]}")
# Und auf der Seite, die aufgeht, gibt es den Abschnitt auch wirklich.
basis = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for datei, adresse in (("index.html", "https://purelapse.org/?von=app#download"),
                       ("en.html", "https://purelapse.org/en.html?von=app#download")):
    anker = adresse.split("#")[1]
    seite_html = io.open(os.path.join(basis, "docs", datei), encoding="utf-8").read()
    pruef(f'id="{anker}"' in seite_html,
          f"{datei} hat keinen Abschnitt '{anker}' - der Knopf liefe ins Leere")

# Zumachen heisst: fuer diese Fassung ist Ruhe.
dlg.balken.btn_zu.clicked.emit()
pruef(pm.update_gemerkt().get('weggeklickt') == "9.9.9",
      f"das Wegklicken wird nicht gemerkt: {pm.update_gemerkt()}")
pruef(pm.update_zu_melden() == {}, "danach darf nichts mehr gemeldet werden")
pm.InfoDialog.exec_ = echt_exec

# Der Schalter in den Einstellungen
f.logo.hinweis_an()
f.chk_update.setChecked(False)
pruef(not pe.konfig_lesen('update_pruefen', standard=True),
      "der Schalter schreibt nicht in die Konfiguration")
pruef(not f.logo._hinweis,
      "ausgeschaltet muss auch der laufende Hinweis verschwinden")
f.chk_update.setChecked(True)
pruef(pe.konfig_lesen('update_pruefen', standard=False), "und wieder an")

print("\n=== 11b. Lesbar ===")
# Das Werkzeug dahinter: Eine Farbe, die als Schrift zu schwach ist,
# wird gerade so weit nachgezogen, bis man sie lesen kann.
pruef(design.lesbar("#5b9cf6", "#1a1a1a") == "#5b9cf6",
      "was schon lesbar ist, darf nicht angefasst werden")
for farbe, grund in (("#1f7ad4", "#ffffff"), ("#5b9cf6", "#eef1f6"),
                     ("#eacc56", "#fdf2c0"), ("#333333", "#1a1a1a"),
                     ("#6b4e00", "#fdf2c0")):
    neu_f = design.lesbar(farbe, grund)
    pruef(design.kontrast(neu_f, grund) >= 4.49,
          f"{farbe} auf {grund} bleibt bei "
          f"{design.kontrast(neu_f, grund):.2f}:1 ({neu_f})")
    heller = design.leuchtdichte(neu_f) > design.leuchtdichte(farbe)
    pruef(heller == (design.leuchtdichte(grund) <= 0.5),
          f"{farbe} auf {grund} wurde in die falsche Richtung gezogen")
# Auf mittlerem Grau sind 4,5:1 gar nicht zu erreichen - nicht einmal
# mit Weiss. Dann kommt das Beste heraus, was geht, und nicht der
# Ausgangswert.
unmoeglich = design.lesbar("#888888", "#777777")
pruef(design.kontrast(unmoeglich, "#777777")
      >= design.kontrast("#ffffff", "#777777") - 0.01,
      f"wo 4,5:1 nicht geht, muss das Beste herauskommen: {unmoeglich}")
# Und es bleibt dieselbe Farbe: Blau wird nicht zu Grau.
blau = design.lesbar("#1f7ad4", "#ffffff")
r, g, b_ = design._rgb(blau)
pruef(b_ > g > r, f"aus dem Blau ist etwas anderes geworden: {blau}")

# Der Anlass: Die Verweise im Info-Fenster standen in Qts eigener
# Linkfarbe - einem dunklen Blau, das auf dunklem Grund kaum zu lesen
# ist. Ein Stilblatt greift in Rich Text nicht bis zu den Verweisen
# durch, die Farbe muss also im HTML stehen.
for thema in ('dark', 'light'):
    pe.konfig_setzen('design', thema)
    roh = pm.info_html('de', "RapidRAW", "Python 3")
    verweise = re.findall(r"<a href='[^']*'([^>]*)>", roh)
    pruef(verweise and all("color:" in v for v in verweise),
          f"{thema}: ein Verweis ohne eigene Farbe: {verweise}")
    farbe = re.search(r"color:(#[0-9a-fA-F]{6})", roh).group(1)
    grund = design.THEMES[thema]['bg']
    pruef(design.kontrast(farbe, grund) >= 4.5,
          f"{thema}: Verweise {farbe} auf {grund} haben nur "
          f"{design.kontrast(farbe, grund):.1f}:1 Kontrast")
pe.konfig_setzen('design', None)

# Der Balken ist hellgelb und traegt seine Farben selbst - in beiden
# Themen gleich, denn er ist ein Zettel, der auf der Flaeche liegt.
stil = design.build_stylesheet(design.THEMES['dark'])
regel = stil.split("QFrame#updatebalken")[1].split("}")[0]
grund = re.search(r"background: (#[0-9a-fA-F]{6})", regel).group(1)
pruef(design.leuchtdichte(grund) > 0.75, f"der Balken ist nicht hell: {grund}")
r, g, b = design._rgb(grund)
pruef(r > 200 and g > 200 and b < 200 and r >= g > b,
      f"der Balken ist nicht gelb: {grund}")
pruef(design.build_stylesheet(design.THEMES['light'])
      .split("QFrame#updatebalken")[1].split("}")[0] == regel,
      "der Balken muss in beiden Themen gleich aussehen")
for name, mindest in (("QLabel#updatetext", 7.0), ("QLabel#updatetext a", 4.5)):
    farbe = re.search(r"color: (#[0-9a-fA-F]{6})",
                      stil.split(name + " {")[1].split("}")[0]).group(1)
    pruef(design.kontrast(farbe, grund) >= mindest,
          f"{name}: {farbe} auf {grund} hat nur "
          f"{design.kontrast(farbe, grund):.1f}:1")
laden = stil.split("QPushButton#updateladen {")[1].split("}")[0]
lf = re.search(r"color: (#[0-9a-fA-F]{6})", laden).group(1)
lb = re.search(r"background: (#[0-9a-fA-F]{6})", laden).group(1)
pruef(design.kontrast(lf, lb) >= 4.5,
      f"der Laden-Knopf: {lf} auf {lb} hat nur {design.kontrast(lf, lb):.1f}:1")
pruef("primary" not in pm.UpdateBalken().btn_laden.objectName(),
      "der Knopf darf nicht die Themenfarbe des Hauptknopfs tragen")

print("\n=== 12. Verdrahtung ===")
quelle = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
pruef("QtCore.QTimer.singleShot(2500, win._update_pruefen_starten)" in quelle,
      "beim Start wird nicht nachgesehen")
pruef("api.github.com/repos/purelapse/purelapse" in quelle,
      "die Adresse von GitHub fehlt")
pm.GITHUB_RELEASES = quelle.split("GITHUB_RELEASES = (")[1].split(")")[0]
pm.GITHUB_RELEASES = "".join(
    z.strip().strip('"') for z in pm.GITHUB_RELEASES.splitlines())
# Nicht die Adresse im Flattertext suchen - der Kommentar daneben
# erklaert ja gerade, warum es "/releases/latest" nicht sein darf.
pruef("/releases/latest" not in pm.GITHUB_RELEASES,
      f"'/releases/latest' laesst Vorabfassungen aus und antwortet mit 404, "
      f"solange es ueberhaupt nur solche gibt: {pm.GITHUB_RELEASES}")
pruef(pm.GITHUB_RELEASES.startswith("https://"),
      f"die Abfrage muss verschluesselt laufen: {pm.GITHUB_RELEASES}")
kern = quelle.split("class UpdatePruefer")[1].split("\nclass ")[0]
pruef("def run" in kern and "except Exception" in kern,
      "der Faden muss alles abfangen")
pruef("QtCore.QThread" in quelle.split("class UpdatePruefer")[1][:60],
      "die Abfrage muss in einem eigenen Faden laufen")
# Eine Adresse bei GitHub steht im Programm nur noch an zwei Stellen:
# die Abfrage nach den Veroeffentlichungen und der Verweis auf den
# Quelltext im Info-Fenster. Heruntergeladen wird auf purelapse.org.
stellen = [z.strip() for z in quelle.splitlines()
           if "github.com" in z.lower() and not z.lstrip().startswith("#")]
pruef(len(stellen) == 2, "eine Adresse bei GitHub steht an mehr Stellen "
      "als erwartet:\n  " + "\n  ".join(stellen))
pruef(any("api.github.com/repos/purelapse" in z for z in stellen),
      f"die Abfrage fehlt: {stellen}")
pruef(any("github.com/purelapse/purelapse'" in z for z in stellen),
      f"der Verweis auf den Quelltext fehlt: {stellen}")
pruef('"https://purelapse.org/" + seite + "?von=app#download"' in quelle,
      "der Weg zum Herunterladen fuehrt nicht auf purelapse.org")
zu = quelle.split("    def closeEvent")[-1]
pruef("_update_faden" in zu and "faden.wait(" in zu,
      "beim Beenden muss auf die laufende Nachfrage gewartet werden")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
