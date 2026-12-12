# -*- coding: utf-8 -*-
"""Die Zugabe fuers Telefon: eine zweite, kleine Fassung des Videos.

Gleiche Laenge, hoechstens 1080p, 30 Bilder je Sekunde, H.264 (High) -
die Form, die jedes Telefon abspielt. Das Hauptvideo bleibt unberuehrt,
und wenn die Umwandlung scheitert, gilt der Lauf trotzdem als gelungen."""
import os, sys, shutil, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pruefstand"))
from stand import *
OK = FEHL = 0
def pruef(b, t):
    global OK, FEHL
    if b: OK += 1
    else: FEHL += 1; print("  FEHLER:", t)

src = open(pm.__file__, encoding='utf-8').read()

print("=== Der Schalter ===")
pruef(pm.TELEFON_ZUSATZ == "_Telefon" and pm.TELEFON_BREITE == 1920
      and pm.TELEFON_FPS == 30, "Masse der Telefon-Fassung")
pruef('self.chk_telefon = QtWidgets.QCheckBox(' in src, "Schalter in der Oberfläche")
pruef("'telefon': self.chk_telefon," in src, "Einstellung wird gemerkt")
pruef("'telefon': self.chk_telefon.isChecked()," in src, "und an den Lauf weitergereicht")
pruef("'chk_telefon': 'TT_TELEFON'" in src, "Erklaerung am Schalter")
texte = open(os.path.join(os.path.dirname(pm.__file__), "purelapse_texte.py"),
             encoding='utf-8').read()
pruef('"Zusätzlich fürs Telefon (1080p, 30 fps)": "Also a version for the phone' in texte,
      "Beschriftung ist uebersetzt")
pruef(texte.count('"TT_TELEFON"') == 2, "Erklaerung auf Deutsch und Englisch")
sicht = src.split("self.chk_video.setVisible(not is_raw)")[1].split("\n\n")[0]
pruef("self.chk_telefon" in sicht,
      "der Schalter erscheint und verschwindet mit den übrigen Video-Einstellungen")

print("=== Der FFmpeg-Befehl ===")
teil = src.split("    def _telefon_fassung")[1].split("\n    def ")[0]
for muss in ('"-c:v", "libx264"', '"-profile:v", "high"', '"-pix_fmt", "yuv420p"',
             '"-movflags", "+faststart"', '"-an"', 'TELEFON_CRF'):
    pruef(muss in teil, f"im Befehl fehlt {muss}")
pruef("scale='min(%d,iw)':-2" in teil, "kleiner machen ja, größer nie")
pruef("min(float(TELEFON_FPS)" in teil, "eine langsamere Bildrate bleibt, wie sie ist")
pruef("self._check_abort()" in teil and "prozesse_sanft_beenden" in teil,
      "ein Abbruch beendet auch diesen FFmpeg")
pruef("tempfile.TemporaryFile()" in teil,
      "die Meldungen gehen in eine Datei - eine volle Pipe ließe FFmpeg stehen")

print("=== Zwei Ausgaenge im Programm ===")
pruef(src.count("self._telefon_fassung(out_video, p.get('fps'))") == 2,
      "beide Wege (JPG und RAW) legen die Fassung an")
pruef(src.count("if p.get('telefon') else None") == 2, "und nur, wenn der Schalter an ist")
pruef(src.count('Fürs Telefon:\\n{telefon}') == 2
      and src.count('For the phone:\\n{telefon}') == 2,
      "die Schlussmeldung nennt die zweite Datei")
pruef("Die Hauptfassung ist davon nicht betroffen" in teil
      and "return None" in teil, "ein Fehlschlag beendet den Lauf nicht")

print("=== Echte Umwandlung ===")
if shutil.which("ffmpeg"):
    o = os.path.join(ARBEIT, "telefon"); shutil.rmtree(o, ignore_errors=True); os.makedirs(o)
    gross = os.path.join(o, "Zeitraffer_2160p_120fps.mp4")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=d=1:s=3840x2160:r=120",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", gross], check=True)

    class W:
        # 'p' ist der Auftrag. Leer heisst hier: nicht an Telegram
        # schicken - das hat seine eigene Pruefreihe.
        p = {}
        _t = staticmethod(lambda d, e: d)
        log = type("S", (), {"emit": staticmethod(lambda *_a: None)})()
        _check_abort = staticmethod(lambda: None)
        _telefon_fassung = pm.Worker._telefon_fassung
    ziel = W()._telefon_fassung(gross, 120)
    pruef(ziel == os.path.join(o, "Zeitraffer_2160p_120fps_Telefon.mp4"),
          f"Name der zweiten Datei: {ziel}")

    # Ohne den Haken darf nichts verschickt werden, mit ihm genau einmal.
    class WT(W):
        p = {'telegram_video': True}
        geschickt = []
        _telefon_verschicken = lambda self, pfad: WT.geschickt.append(pfad)
    ziel2 = WT()._telefon_fassung(gross, 120)
    pruef(WT.geschickt == [ziel2],
          f"mit Haken muss genau einmal verschickt werden: {WT.geschickt}")

    class WO(W):
        p = {}
        geschickt = []
        _telefon_verschicken = lambda self, pfad: WO.geschickt.append(pfad)
    WO()._telefon_fassung(gross, 120)
    pruef(WO.geschickt == [],
          "ohne Haken darf nichts an Telegram gehen")
    pruef(ziel and os.path.getsize(ziel) > 0, "die Datei ist da und nicht leer")
    if ziel:
        aus = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v",
                              "-show_entries", "stream=width,height,r_frame_rate,profile",
                              "-of", "default=nw=1", ziel],
                             capture_output=True, text=True).stdout
        pruef("width=1920" in aus and "height=1080" in aus, f"auf 1080p gebracht: {aus!r}")
        pruef("r_frame_rate=30/1" in aus, f"30 Bilder je Sekunde: {aus!r}")
        pruef("profile=High" in aus, f"H.264 High: {aus!r}")
        pruef(os.path.getsize(ziel) < os.path.getsize(gross), "kleiner als das Original")
    # Eine kaputte Quelle beendet den Lauf nicht
    kaputt = os.path.join(o, "kaputt.mp4"); open(kaputt, 'wb').write(b"kein Video")
    pruef(W()._telefon_fassung(kaputt, 30) is None, "kaputte Quelle: None statt Absturz")
    pruef(W()._telefon_fassung(os.path.join(o, "gibtsnicht.mp4"), 30) is None,
          "fehlende Quelle: None")
else:
    print("  (ohne FFmpeg übersprungen)")

print(f"\n{OK} Pruefungen bestanden, {FEHL} fehlgeschlagen")
sys.exit(1 if FEHL else 0)
