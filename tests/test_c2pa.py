#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os  # fuer die Pfade der Pruefumgebung
"""
Pruefungen fuer c2pa_entfernen.py: Der Herkunftsnachweis muss weg, das
Bild muss Bit fuer Bit bleiben. Laeuft ohne Qt.
"""
import io, os, sys, struct, shutil, tempfile, subprocess

BASIS = os.environ.get("PURELAPSE_PROJEKT",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASIS)
import c2pa_entfernen as cz
import numpy as np

ok_n = fail_n = 0
def pruef(b, text):
    global ok_n, fail_n
    if b:
        ok_n += 1
    else:
        fail_n += 1
        print(f"  FEHLER: {text}")

ARBEIT = tempfile.mkdtemp(prefix="purelapse_c2pa_")
NACHWEIS = b"jumbfc2pa Claude provided this file at the request of a user" * 40


def riff_chunks(pfad):
    d = open(pfad, "rb").read()
    aus, i = [], 12
    while i + 8 <= len(d):
        n = struct.unpack("<I", d[i + 4:i + 8])[0]
        aus.append((d[i:i + 4], n))
        i += 8 + n + (n & 1)
    return aus


def mp4_boxen(pfad):
    d = open(pfad, "rb").read()
    aus, i = [], 0
    while i + 8 <= len(d):
        n = struct.unpack(">I", d[i:i + 4])[0]
        aus.append((d[i + 4:i + 8], n))
        if n <= 0:
            break
        i += n
    return aus


print("=== 1. WebP ===")
import cv2
bild = (np.random.default_rng(7).integers(0, 255, (60, 90, 3))).astype(np.uint8)
sauber = os.path.join(ARBEIT, "sauber.webp")
cv2.imwrite(sauber, bild)
roh = open(sauber, "rb").read()
# Einen C2PA-Abschnitt anhaengen, genau wie ihn eine Werkzeugkette schreibt
nutz = NACHWEIS + (b"\0" if len(NACHWEIS) % 2 else b"")
chunk = b"C2PA" + struct.pack("<I", len(NACHWEIS)) + nutz
dreckig = roh[:4] + struct.pack("<I", len(roh) - 8 + len(chunk)) + roh[8:] + chunk
pfad = os.path.join(ARBEIT, "mit.webp")
open(pfad, "wb").write(dreckig)
pruef(b"C2PA" in open(pfad, "rb").read(), "Vorbereitung: kein C2PA eingebaut")
pruef(cv2.imread(pfad) is not None, "Vorbereitung: die Datei ist unlesbar")

weg = cz.datei_saeubern(pfad, raeumen=True)
pruef(weg == len(chunk), f"entfernt {weg} statt {len(chunk)} Bytes")
pruef(b"C2PA" not in open(pfad, "rb").read(), "der Abschnitt steht noch drin")
pruef(open(pfad, "rb").read() == roh, "die Datei ist nicht wieder wie vorher")
pruef(np.array_equal(cv2.imread(pfad), cv2.imread(sauber)), "die Bildpunkte haben sich geaendert")
# Die Groessenangabe im Kopf muss stimmen, sonst halten manche Leser die Datei fuer kaputt
d = open(pfad, "rb").read()
pruef(struct.unpack("<I", d[4:8])[0] == len(d) - 8, "RIFF-Groesse im Kopf falsch")
pruef([k for k, _ in riff_chunks(pfad)] == [k for k, _ in riff_chunks(sauber)],
      f"Abschnitte stimmen nicht: {riff_chunks(pfad)}")
pruef(cz.datei_saeubern(pfad, raeumen=True) == 0, "zweiter Durchgang aendert noch etwas")
pruef(cz.datei_saeubern(sauber, raeumen=True) == 0, "saubere Datei wird angefasst")

print("=== 2. JPEG ===")
sj = os.path.join(ARBEIT, "sauber.jpg")
cv2.imwrite(sj, bild)
roh_j = open(sj, "rb").read()
# APP11 direkt hinter SOI einsetzen
app11 = b"\xff\xeb" + struct.pack(">H", len(NACHWEIS) + 2) + NACHWEIS
pj = os.path.join(ARBEIT, "mit.jpg")
open(pj, "wb").write(roh_j[:2] + app11 + roh_j[2:])
pruef(cv2.imread(pj) is not None, "Vorbereitung: JPEG unlesbar")
weg = cz.datei_saeubern(pj, raeumen=True)
pruef(weg == len(app11), f"JPEG: entfernt {weg} statt {len(app11)} Bytes")
pruef(open(pj, "rb").read() == roh_j, "JPEG ist nicht wieder wie vorher")
pruef(cz.datei_saeubern(pj, raeumen=True) == 0, "JPEG: zweiter Durchgang aendert etwas")

print("=== 3. MP4 ===")
ffmpeg = shutil.which("ffmpeg")
if not ffmpeg:
    print("  (uebersprungen: kein FFmpeg)")
else:
    sm = os.path.join(ARBEIT, "sauber.mp4")
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc=size=160x120:rate=10:duration=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", sm],
                   check=True, stdout=subprocess.DEVNULL)
    roh_m = open(sm, "rb").read()
    kasten = (struct.pack(">I", 8 + 16 + len(NACHWEIS)) + b"uuid"
              + cz.C2PA_UUID + NACHWEIS)
    pm = os.path.join(ARBEIT, "mit.mp4")
    # Hinten anhaengen. Ein Kasten weiter vorn wuerde alles dahinter
    # verschieben, und damit zeigten die Positionen in moov ins Leere -
    # ein echtes C2PA-Werkzeug rechnet sie beim Einsetzen mit um. Fuer die
    # Pruefung ist die Stelle gleichgueltig: das Werkzeug geht die Kaesten
    # der obersten Ebene durch, egal in welcher Reihenfolge sie stehen.
    open(pm, "wb").write(roh_m + kasten)

    def strom_md5(p):
        r = subprocess.run([ffmpeg, "-v", "error", "-i", p, "-map", "0:v",
                            "-f", "md5", "-"], capture_output=True, text=True)
        return r.stdout.strip()

    vorher_md5 = strom_md5(pm)
    pruef(vorher_md5.startswith("MD5="), f"Vorbereitung: MP4 unlesbar ({vorher_md5})")
    pruef(cz.C2PA_UUID in open(pm, "rb").read(), "Vorbereitung: kein C2PA eingebaut")
    gross_vorher = os.path.getsize(pm)
    weg = cz.datei_saeubern(pm, raeumen=True)
    # Geleert wird der ganze Inhalt des Kastens, die Kennung eingeschlossen
    pruef(weg == len(NACHWEIS) + 16, f"MP4: {weg} statt {len(NACHWEIS) + 16} Bytes geleert")
    pruef(cz.C2PA_UUID not in open(pm, "rb").read(), "die Kennung steht noch drin")
    pruef(b"Claude provided" not in open(pm, "rb").read(), "der Text steht noch drin")
    # Die Laenge MUSS gleich bleiben: in moov stehen absolute Positionen
    pruef(os.path.getsize(pm) == gross_vorher,
          "die Datei ist kuerzer geworden - damit zeigen die Positionen in moov ins Leere")
    typen = [t for t, _ in mp4_boxen(pm)]
    pruef(b"free" in typen and b"uuid" not in typen, f"Kaesten: {typen}")
    pruef(strom_md5(pm) == vorher_md5, "der dekodierte Videostrom hat sich geaendert")
    pruef(strom_md5(pm) == strom_md5(sm), "Strom weicht von der sauberen Datei ab")
    pruef(cz.datei_saeubern(pm, raeumen=True) == 0, "MP4: zweiter Durchgang aendert etwas")

    # Und derselbe Kasten mitten in der Datei, so wie ihn echte Werkzeuge
    # setzen: hinter ftyp, vor moov. Hier zaehlt nur der Aufbau.
    n0 = struct.unpack(">I", roh_m[:4])[0]
    mitte = roh_m[:n0] + kasten + roh_m[n0:]
    sauber_bytes, weg2 = cz.mp4_saeubern(mitte)
    pruef(weg2 == len(NACHWEIS) + 16, f"Kasten in der Mitte: {weg2} Bytes")
    pruef(sauber_bytes is not None and len(sauber_bytes) == len(mitte),
          "Kasten in der Mitte: Laenge veraendert")
    pruef(sauber_bytes is not None and cz.C2PA_UUID not in sauber_bytes,
          "Kasten in der Mitte: Kennung steht noch drin")
    pruef(sauber_bytes is not None and sauber_bytes[n0 + 4:n0 + 8] == b"free",
          "Kasten in der Mitte: nicht zu 'free' geworden")

print("=== 3b. PNG und SVG ===")
import zlib
sp = os.path.join(ARBEIT, "sauber.png")
cv2.imwrite(sp, bild)
roh_p = open(sp, "rb").read()
# caBX hinter IHDR einsetzen, mit eigener Pruefsumme wie bei PNG ueblich
ca = (struct.pack(">I", len(NACHWEIS)) + b"caBX" + NACHWEIS
      + struct.pack(">I", zlib.crc32(b"caBX" + NACHWEIS) & 0xffffffff))
pp = os.path.join(ARBEIT, "mit.png")
open(pp, "wb").write(roh_p[:33] + ca + roh_p[33:])
pruef(cv2.imread(pp) is not None, "Vorbereitung: PNG unlesbar")
weg = cz.datei_saeubern(pp, raeumen=True)
pruef(weg == len(ca), f"PNG: {weg} statt {len(ca)} Bytes")
pruef(open(pp, "rb").read() == roh_p, "PNG ist nicht wieder wie vorher")
pruef(np.array_equal(cv2.imread(pp), cv2.imread(sp)), "PNG: Bildpunkte geaendert")
pruef(cz.datei_saeubern(pp, raeumen=True) == 0, "PNG: zweiter Durchgang aendert etwas")
pruef(cz.datei_saeubern(sp, raeumen=True) == 0, "saubere PNG wird angefasst")

import xml.etree.ElementTree as ET
rein = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        b'<path d="M1 1h2"/></svg>')
dreck = (b'<svg xmlns="http://www.w3.org/2000/svg" '
         b'xmlns:c2pa="http://c2pa.org/manifest" c2pa:manifest="xyz" '
         b'viewBox="0 0 10 10"><c2pa:claim>wer auch immer</c2pa:claim>'
         b'<path d="M1 1h2"/></svg>')
ps = os.path.join(ARBEIT, "mit.svg")
open(ps, "wb").write(dreck)
pruef(cz.datei_saeubern(ps, raeumen=True) == len(dreck) - len(rein),
      "SVG: falsche Zahl Bytes")
pruef(open(ps, "rb").read() == rein,
      f"SVG stimmt nicht: {open(ps, 'rb').read()!r}")
ET.fromstring(open(ps, "rb").read())          # muss parsen
pruef(cz.datei_saeubern(ps, raeumen=True) == 0, "SVG: zweiter Durchgang aendert etwas")
# Nur die Namensraum-Angabe, ohne Attribute - so sieht es in welt.svg aus
ps2 = os.path.join(ARBEIT, "nur_ns.svg")
open(ps2, "wb").write(b'<svg xmlns="http://www.w3.org/2000/svg" '
                      b'xmlns:c2pa="http://c2pa.org/manifest"><g/></svg>')
pruef(cz.datei_saeubern(ps2, raeumen=True) > 0, "SVG: blosse Namensraum-Angabe nicht erkannt")
pruef(b"c2pa" not in open(ps2, "rb").read(), "SVG: Namensraum steht noch drin")
ps3 = os.path.join(ARBEIT, "sauber.svg")
open(ps3, "wb").write(rein)
pruef(cz.datei_saeubern(ps3, raeumen=True) == 0, "saubere SVG wird angefasst")

print("=== 4. Nur nachsehen, nicht anfassen ===")
p2 = os.path.join(ARBEIT, "nochmal.webp")
open(p2, "wb").write(dreckig)
vorher = open(p2, "rb").read()
pruef(cz.datei_saeubern(p2, raeumen=False) == len(chunk), "Nachsehen meldet nichts")
pruef(open(p2, "rb").read() == vorher, "ohne --raeumen wurde trotzdem geschrieben")

print("=== 5. Ordner und Aufruf ===")
unter = os.path.join(ARBEIT, "tief", "tiefer")
os.makedirs(unter)
shutil.copy(p2, os.path.join(unter, "a.webp"))
shutil.copy(p2, os.path.join(unter, "b.webp"))
open(os.path.join(unter, "egal.txt"), "w").write("kein Medium")
dateien, bytes_weg = cz.ordner_saeubern(os.path.join(ARBEIT, "tief"), raeumen=True)
pruef(len(dateien) == 2 and bytes_weg == 2 * len(chunk),
      f"Unterordner: {len(dateien)} Dateien, {bytes_weg} Bytes")
pruef(cz.ordner_saeubern(os.path.join(ARBEIT, "tief"), raeumen=True) == ([], 0),
      "zweiter Durchgang ueber den Ordner findet noch etwas")
# Ein Ort, den es nicht gibt, darf den Aufruf nicht scheitern lassen -
# hochladen.sh nennt mehrere, und nicht jeder Zweig hat alle.
pruef(cz.main(["x", ARBEIT, os.path.join(ARBEIT, "gibtsnicht")]) == 0,
      "ein fehlender Ort laesst den Aufruf scheitern")
pruef(cz.main(["x", os.path.join(ARBEIT, "gibtsnicht")]) == 1,
      "gibt es gar nichts, muss es scheitern")

print("=== 6. Kaputte Dateien unangetastet lassen ===")
for name, inhalt in (("halb.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 \xff\xff\xff\xff"),
                     ("leer.webp", b""),
                     ("kein.jpg", b"nicht wirklich ein JPEG"),
                     ("leer.mp4", b"")):
    p = os.path.join(ARBEIT, name)
    open(p, "wb").write(inhalt)
    vorher = open(p, "rb").read()
    cz.datei_saeubern(p, raeumen=True)
    pruef(open(p, "rb").read() == vorher, f"{name} wurde veraendert")

print("=== 7. Im Hochladen-Skript verankert ===")
skript = io.open(os.path.join(BASIS, "hochladen.sh"), encoding="utf-8").read()
pruef("c2pa_entfernen.py --raeumen" in skript,
      "hochladen.sh raeumt die Medien nicht auf")
pruef(skript.index("c2pa_entfernen.py") < skript.index("git add -A"),
      "das Aufraeumen steht hinter 'git add' - dann landet es nicht im Commit")

shutil.rmtree(ARBEIT, ignore_errors=True)
print(f"\n{ok_n} Pruefungen bestanden, {fail_n} fehlgeschlagen")
sys.exit(1 if fail_n else 0)
