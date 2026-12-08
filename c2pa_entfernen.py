#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
C2PA-Herkunftsnachweise aus Mediendateien loesen.

    python3 c2pa_entfernen.py docs/assets        # nur nachsehen
    python3 c2pa_entfernen.py --raeumen docs/assets

Wer eine Datei durch eine Werkzeugkette schickt, die C2PA unterstuetzt,
bekommt sie mit einem angehaengten Herkunftsnachweis zurueck: einem
JUMBF-Block mit Text darueber, welches Programm sie wann angefasst hat.
Fuer die Internetseite ist das Beiwerk - es steht Text in den Dateien,
der nicht von dort stammt, und jede Datei traegt rund 5,8 kB mehr mit
sich herum.

Entfernt wird nur dieser eine Block. Bild und Ton bleiben Bit fuer Bit,
wie sie waren; neu berechnet wird nichts.

  WebP   Ein RIFF-Abschnitt "C2PA" auf oberster Ebene. Er wird
         herausgeschnitten und die Groessenangabe im Dateikopf
         berichtigt - die Datei wird dadurch wirklich kleiner.

  MP4    Ein "uuid"-Kasten auf oberster Ebene mit der C2PA-Kennung. Der
         wird NICHT herausgeschnitten, sondern in einen leeren
         "free"-Kasten derselben Laenge umgewandelt.
         Der Grund steht in "moov": Dort fuehrt die Tabelle stco bzw.
         co64 die Videodaten mit ihrer absoluten Position in der Datei.
         Verschwaende der Kasten, ruecken alle Daten dahinter nach vorn,
         die Tabelle zeigte ins Leere und kein Abspielprogramm faende
         das Bild mehr. Ein "free"-Kasten wird dagegen von jedem
         Abspielprogramm uebersprungen: Der Nachweis ist weg, die
         Laengen bleiben, wie sie sind.

  JPEG   Die APP11-Abschnitte, die den JUMBF-Block tragen.

  PNG    Ein Abschnitt "caBX". PNG-Abschnitte tragen ihre eigene
         Pruefsumme und kennen keine Positionsangaben untereinander -
         der Abschnitt faellt einfach weg, die Datei wird kleiner.

  SVG    Dort steht kein Block, sondern XML: die Namensraum-Angabe
         xmlns:c2pa und die Attribute, die sie benutzen. Entfernt werden
         genau diese; der Rest der Datei bleibt Zeichen fuer Zeichen,
         wie er war. Ein vollstaendiges Neuschreiben des XML wuerde
         Formatierung und Reihenfolge durcheinanderbringen.

Geschrieben wird ueber eine Nachbardatei und dann umbenannt, damit bei
einem Abbruch nie eine halbe Datei stehen bleibt.
"""
import os
import re
import struct
import sys
import tempfile

# Kennung des C2PA-Kastens in MP4 (C2PA-Spezifikation, "BMFF hash")
C2PA_UUID = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")
ENDUNGEN = (".webp", ".jpg", ".jpeg", ".mp4", ".m4v", ".mov", ".png", ".svg")
# Was in einer SVG-Datei von C2PA stammt: die Namensraum-Angabe selbst,
# Attribute aus diesem Namensraum und ganze Elemente daraus.
SVG_TEILE = (re.compile(rb'\s+xmlns:c2pa\s*=\s*"[^"]*"'),
             re.compile(rb"\s+xmlns:c2pa\s*=\s*'[^']*'"),
             re.compile(rb'\s+c2pa:[A-Za-z0-9_.\-]+\s*=\s*"[^"]*"'),
             re.compile(rb"\s+c2pa:[A-Za-z0-9_.\-]+\s*=\s*'[^']*'"),
             re.compile(rb'<c2pa:([A-Za-z0-9_.\-]+)\b[^>]*/>'),
             re.compile(rb'<c2pa:([A-Za-z0-9_.\-]+)\b.*?</c2pa:\1>', re.S))


def _schreiben(pfad, daten):
    """Ueber eine Nachbardatei schreiben und dann umbenennen."""
    ordner = os.path.dirname(os.path.abspath(pfad))
    fd, tmp = tempfile.mkstemp(prefix=".c2pa_", dir=ordner)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(daten)
        os.chmod(tmp, os.stat(pfad).st_mode & 0o7777)
        os.replace(tmp, pfad)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def webp_saeubern(daten):
    """(neue Daten, entfernte Bytes) - oder (None, 0), wenn nichts drin war."""
    if len(daten) < 12 or daten[:4] != b"RIFF" or daten[8:12] != b"WEBP":
        return None, 0
    stuecke, i, weg = [daten[:12]], 12, 0
    while i + 8 <= len(daten):
        kennung = daten[i:i + 4]
        try:
            n = struct.unpack("<I", daten[i + 4:i + 8])[0]
        except struct.error:
            return None, 0
        ganz = 8 + n + (n & 1)              # Abschnitte stehen auf geraden Grenzen
        if i + ganz > len(daten):
            return None, 0                  # abgeschnitten: lieber nicht anfassen
        if kennung == b"C2PA":
            weg += ganz
        else:
            stuecke.append(daten[i:i + ganz])
        i += ganz
    if not weg:
        return None, 0
    neu = b"".join(stuecke)
    # Die Groesse im Kopf zaehlt alles ab Byte 8.
    return neu[:4] + struct.pack("<I", len(neu) - 8) + neu[8:], weg


def mp4_saeubern(daten):
    """Den C2PA-Kasten in einen leeren "free"-Kasten umwandeln."""
    neu, i, weg = bytearray(daten), 0, 0
    while i + 8 <= len(neu):
        try:
            n = struct.unpack(">I", bytes(neu[i:i + 4]))[0]
        except struct.error:
            break
        typ = bytes(neu[i + 4:i + 8])
        kopf = 8
        if n == 1:
            if i + 16 > len(neu):
                break
            n = struct.unpack(">Q", bytes(neu[i + 8:i + 16]))[0]
            kopf = 16
        elif n == 0:
            n = len(neu) - i
        if n < kopf or i + n > len(neu):
            break
        if typ == b"uuid" and bytes(neu[i + kopf:i + kopf + 16]) == C2PA_UUID:
            neu[i + 4:i + 8] = b"free"
            neu[i + kopf:i + n] = b"\0" * (n - kopf)
            weg += n - kopf
        i += n
    return (bytes(neu), weg) if weg else (None, 0)


def jpeg_saeubern(daten):
    """Die APP11-Abschnitte herausnehmen, die den JUMBF-Block tragen."""
    if daten[:2] != b"\xff\xd8":
        return None, 0
    stuecke, i, weg = [daten[:2]], 2, 0
    while i + 4 <= len(daten):
        if daten[i] != 0xFF:
            break                           # ab hier kommen die Bilddaten
        marke = daten[i + 1]
        if marke == 0xDA:                   # Start of Scan: der Rest bleibt
            break
        n = struct.unpack(">H", daten[i + 2:i + 4])[0]
        ganz = 2 + n
        if i + ganz > len(daten):
            return None, 0
        if marke == 0xEB:                   # APP11
            weg += ganz
        else:
            stuecke.append(daten[i:i + ganz])
        i += ganz
    if not weg:
        return None, 0
    stuecke.append(daten[i:])
    return b"".join(stuecke), weg


def png_saeubern(daten):
    """Den Abschnitt "caBX" herausnehmen."""
    if daten[:8] != b"\x89PNG\r\n\x1a\n":
        return None, 0
    stuecke, i, weg = [daten[:8]], 8, 0
    while i + 8 <= len(daten):
        n = struct.unpack(">I", daten[i:i + 4])[0]
        typ = daten[i + 4:i + 8]
        ganz = 12 + n                      # Laenge, Art, Daten, Pruefsumme
        if i + ganz > len(daten):
            return None, 0
        if typ == b"caBX":
            weg += ganz
        else:
            stuecke.append(daten[i:i + ganz])
        i += ganz
        if typ == b"IEND":
            break
    if not weg:
        return None, 0
    return b"".join(stuecke) + daten[i:], weg


def svg_saeubern(daten):
    """Namensraum und Attribute von C2PA aus dem XML nehmen."""
    neu, weg = daten, 0
    for muster in SVG_TEILE:
        neu, n = muster.subn(b"", neu)
        if n:
            weg += len(daten) - len(neu) if weg == 0 else 0
    if neu == daten:
        return None, 0
    return neu, len(daten) - len(neu)


def datei_saeubern(pfad, raeumen=False):
    """
    Rueckgabe: entfernte Bytes (0 = nichts gefunden).
    Ohne 'raeumen' wird nur nachgesehen, nicht geschrieben.
    """
    endung = os.path.splitext(pfad)[1].lower()
    try:
        with open(pfad, "rb") as f:
            daten = f.read()
    except OSError:
        return 0
    if endung == ".webp":
        neu, weg = webp_saeubern(daten)
    elif endung in (".mp4", ".m4v", ".mov"):
        neu, weg = mp4_saeubern(daten)
    elif endung in (".jpg", ".jpeg"):
        neu, weg = jpeg_saeubern(daten)
    elif endung == ".png":
        neu, weg = png_saeubern(daten)
    elif endung == ".svg":
        neu, weg = svg_saeubern(daten)
    else:
        return 0
    if weg and raeumen and neu is not None:
        _schreiben(pfad, neu)
    return weg


def ordner_saeubern(wurzel, raeumen=False):
    """Alle Mediendateien unter 'wurzel'. Rueckgabe: (Dateien, Bytes)."""
    dateien, bytes_weg = [], 0
    if os.path.isfile(wurzel):
        kandidaten = [wurzel]
    else:
        kandidaten = []
        for ordner, _, namen in os.walk(wurzel):
            kandidaten.extend(os.path.join(ordner, n) for n in sorted(namen)
                              if n.lower().endswith(ENDUNGEN))
    for pfad in sorted(kandidaten):
        weg = datei_saeubern(pfad, raeumen)
        if weg:
            dateien.append((pfad, weg))
            bytes_weg += weg
    return dateien, bytes_weg


def main(argv):
    raeumen = "--raeumen" in argv
    orte = [a for a in argv[1:] if not a.startswith("--")] or ["docs"]
    gesamt_dateien, gesamt_bytes = [], 0
    gefunden = [o for o in orte if os.path.exists(o)]
    if not gefunden:
        print("nicht gefunden: " + ", ".join(orte))
        return 1
    for ort in gefunden:
        # Ein Ort, den es nicht gibt, ist kein Fehler: der Aufruf im
        # Hochladen-Skript nennt mehrere, und nicht jeder Zweig hat alle.
        dateien, bytes_weg = ordner_saeubern(ort, raeumen)
        gesamt_dateien += dateien
        gesamt_bytes += bytes_weg
    if not gesamt_dateien:
        print("Kein C2PA-Block gefunden.")
        return 0
    for pfad, weg in gesamt_dateien:
        print(f"  {weg:7} Bytes  {pfad}")
    wort = "entfernt aus" if raeumen else "gefunden in"
    print(f"{gesamt_bytes} Bytes {wort} {len(gesamt_dateien)} Dateien.")
    if not raeumen:
        print("Zum Entfernen:  python3 c2pa_entfernen.py --raeumen " + " ".join(orte))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
