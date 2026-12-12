# -*- coding: utf-8 -*-
"""
Die Fassung fuers Telefon direkt an Telegram schicken.

Geprueft wird hier ohne Netz: Der Rumpf einer multipart-Anfrage laesst
sich vollstaendig nachrechnen, und ob die Groessengrenze greift, auch.
Was der Bot-API-Server daraus macht, ist nicht Sache dieser Reihe.
"""
import os, sys, io, email
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *

OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

import purelapse_main as pm

print("=== 1. Der multipart-Rumpf ===")
daten = b"\x00\x01\x02MP4-Inhalt\xff" * 50
rumpf, kopf = pm.multipart_rumpf(
    {'chat_id': '-100123', 'caption': 'Zeitraffer Köln', 'supports_streaming': 'true'},
    'video', "/pfad/zum/Mein Video_Telefon.mp4", daten)

pruef(kopf['Content-Type'].startswith("multipart/form-data; boundary=----purelapse"),
      f"falscher Kopf: {kopf['Content-Type']}")
pruef(kopf['Content-Length'] == str(len(rumpf)),
      "die angegebene Laenge passt nicht zum Rumpf")
grenze = kopf['Content-Type'].split("boundary=")[1]
pruef(rumpf.endswith(f"--{grenze}--\r\n".encode()),
      "der Rumpf endet nicht mit der Schlussgrenze")
pruef(rumpf.count(f"--{grenze}".encode()) == 5,
      "falsche Anzahl Abschnitte (drei Felder, eine Datei, ein Schluss)")
pruef(rumpf.count(b"charset=utf-8") == 3,
      "ohne Zeichensatz je Feld wird aus Köln ein KÃ¶ln")
# Dateinamen mit Umlaut kommen hier dauernd vor ("Zeitraffer Köln").
r2, _k2 = pm.multipart_rumpf({'chat_id': '1'}, 'video',
                             "/x/Zeitraffer Köln_Telefon.mp4", b"abc")
pruef("Zeitraffer Köln_Telefon.mp4".encode("utf-8") in r2,
      "ein Dateiname mit Umlaut kommt nicht unveraendert durch")

# Mit der Standardbibliothek gegenlesen: Was ankommt, muss sich wieder
# in dieselben Felder zerlegen lassen.
roh = (b"Content-Type: " + kopf['Content-Type'].encode() + b"\r\nMIME-Version: 1.0\r\n\r\n"
       + rumpf)
nachricht = email.message_from_bytes(roh)
teile = {t.get_param('name', header='content-disposition'): t
         for t in nachricht.get_payload()}
pruef(set(teile) == {'chat_id', 'caption', 'supports_streaming', 'video'},
      f"die Felder kommen nicht an: {sorted(teile)}")
if 'chat_id' in teile:
    pruef(teile['chat_id'].get_payload() == '-100123', "die Chat-ID kommt falsch an")
if 'caption' in teile:
    pruef(teile['caption'].get_payload(decode=True).decode("utf-8") == "Zeitraffer Köln",
          "Umlaute im Bildtext ueberleben die Uebertragung nicht")
if 'video' in teile:
    pruef(teile['video'].get_payload(decode=True) == daten,
          "die Videodaten kommen nicht unveraendert an")
    pruef(teile['video'].get_filename() == "Mein Video_Telefon.mp4",
          f"der Dateiname stimmt nicht: {teile['video'].get_filename()}")
    pruef(teile['video'].get_content_type() == "video/mp4",
          "der Inhaltstyp stimmt nicht")

print("\n=== 2. Die Groessengrenze ===")
pruef(pm.TELEGRAM_MAX_MB == 50, f"Telegram nimmt 50 MB, eingestellt sind {pm.TELEGRAM_MAX_MB}")
gross = os.path.join(ARBEIT, "zu_gross.mp4")
os.makedirs(ARBEIT, exist_ok=True)
with open(gross, "wb") as f:
    f.truncate(int((pm.TELEGRAM_MAX_MB + 1) * 1024 * 1024))
ok, text = pm.telegram_video_senden("geheim", "123", gross)
pruef(not ok, "ein zu grosses Video darf nicht losgeschickt werden")
pruef("51 MB" in text and "50 MB" in text,
      f"die Meldung nennt nicht beide Groessen: {text}")
pruef("geheim" not in text, "der Token darf in keiner Meldung auftauchen")
ok_en, text_en = pm.telegram_video_senden("geheim", "123", gross, lang='en')
pruef("at most 50 MB" in text_en, f"die englische Meldung stimmt nicht: {text_en}")
os.remove(gross)

fehlt = os.path.join(ARBEIT, "gibtsnicht.mp4")
ok, text = pm.telegram_video_senden("geheim", "123", fehlt)
pruef(not ok and "geheim" not in text, "eine fehlende Datei muss sauber scheitern")
ok, text = pm.telegram_video_senden("geheim", "", fehlt)
pruef(not ok and "Chat-ID" in text, "ohne Chat-ID muss das danebengehen")

print("\n=== 3. Nichts davon darf den Lauf abbrechen ===")
# Hier lag ein echter Fehler: In _telefon_verschicken stand self.lang,
# das es am Arbeiter nicht gibt - der nimmt die Sprache aus dem Auftrag.
# Dieser Tippfehler hat einen Lauf abgebrochen, dessen Video laengst
# geschrieben war. Eine Bequemlichkeit am Ende darf drei Stunden Arbeit
# nicht wegwerfen, also faengt die Methode jetzt alles ab.


class _Arbeiter:
    def __init__(self, fehler=None):
        self.p = {'lang': 'de'}
        self.zeilen = []
        self._fehler = fehler
        self.log = type("S", (), {"emit": self.zeilen.append})()

    def _t(self, de, en):
        return en if self.p.get('lang') == 'en' else de

    def _telegram_schicken(self, pfad):
        raise self._fehler

    _telefon_verschicken = pm.Worker._telefon_verschicken


for ausnahme in (AttributeError("'Worker' object has no attribute 'lang'"),
                 OSError("Netz weg"), ValueError("irgendwas"),
                 RuntimeError("Bot kaputt")):
    a = _Arbeiter(ausnahme)
    a._telefon_verschicken("/x/video.mp4")        # darf nicht fliegen
    pruef(len(a.zeilen) == 1,
          f"es muss genau eine Zeile ins Protokoll: {a.zeilen}")
    pruef("Das Video liegt im Ordner" in a.zeilen[0],
          f"der Hinweis auf das fertige Video fehlt: {a.zeilen[0]}")
    pruef(str(ausnahme) in a.zeilen[0],
          f"der Grund fehlt im Protokoll: {a.zeilen[0]}")
    pruef("Lauf ist davon nicht betroffen" in a.zeilen[0],
          "es muss dastehen, dass der Lauf nicht betroffen ist")

# Die Sprache kommt aus dem Auftrag, nicht von einem Feld 'lang'.
quelle_v = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()
kern = quelle_v.split("def _telegram_schicken")[1].split("\n    def ")[0]
pruef("self.p.get('lang', 'de')" in kern,
      "die Sprache wird nicht aus dem Auftrag genommen")
pruef("self.lang" not in kern,
      "self.lang gibt es am Arbeiter nicht - genau das war der Fehler")

print("\n=== 4. Einbau in die Oberfläche ===")
quelle = io.open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "purelapse_main.py"), encoding='utf-8').read()

pruef("self.chk_telegram_video = QtWidgets.QCheckBox" in quelle,
      "der zweite Haken fehlt")
pruef("self.chk_telefon.toggled.connect(self._telegram_video_pruefen)" in quelle,
      "der Haken fuers Telefon gibt den zweiten nicht frei")
pruef("self.chk_telegram_video.setEnabled(an)" in quelle,
      "der zweite Haken wird nie freigegeben oder gesperrt")
# Ohne Telefonfassung und ohne Zugangsdaten darf er nicht gesetzt bleiben.
pruef(quelle.count("self.chk_telegram_video.setChecked(False)") == 2,
      "ein gesetzter Haken bleibt stehen, auch wenn er nicht mehr gelten kann")
pruef("'telegram_video': (self.chk_telegram_video.isChecked()" in quelle
      and "and self.chk_telefon.isChecked())" in quelle,
      "der Auftrag darf das Schicken nicht ohne Telefonfassung verlangen")
pruef("'telegram_video': self.chk_telegram_video," in quelle,
      "die Einstellung wird nicht gemerkt")
pruef("self._telegram_video_pruefen()" in quelle.split("def _telegram_merken")[1][:400],
      "nach dem Eintragen der Zugangsdaten bleibt der Haken gesperrt")
# Verschickt wird in der Funktion, die die Fassung baut - es gibt zwei
# Aufrufer, und einen zu vergessen waere ein stiller Fehler.
pruef(quelle.count("self._telefon_verschicken(") == 1,
      "das Verschicken haengt nicht an einer einzigen Stelle")
pruef("if self.p.get('telegram_video'):" in quelle.split("def _telefon_fassung")[1][:4000],
      "verschickt wird nicht dort, wo die Fassung entsteht")
pruef("Das Video liegt im Ordner." in quelle,
      "scheitert der Versand, muss das Protokoll sagen, wo das Video ist")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
