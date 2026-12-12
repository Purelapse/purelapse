# -*- coding: utf-8 -*-
"""
Einmalwerkzeug: setzt in den deutschen Anzeigetexten die Umlaute ein.

    python3 tests/umlaute_einbauen.py --zeigen     nur anzeigen, nichts aendern
    python3 tests/umlaute_einbauen.py --machen     schreiben

Geaendert wird ausschliesslich der Inhalt von Zeichenketten, und auch
dort nur, was in tests/umlaute.py steht. Angefasst wird eine
Zeichenkette nur, wenn sie wirklich in der Oberflaeche landet:

  a) sie steckt in einem f-String (dort ist jeder Textteil Anzeige),
  b) sie ist mindestens zehn Zeichen lang und enthaelt ein Leerzeichen
     (Namen im Quelltext und Schluessel sind kuerzer und haben keine),
  c) sie steht hinter de= (die deutschen Namen der Regler),
  d) sie ist ein Wert in DT_MODULNAMEN (die Modulnamen von darktable),
  e) sie steht in einem setText()-Aufruf.

Nie angefasst werden Docstrings, SQL-Befehle und die Feldlisten der
darktable-Module (_DT_LAYOUT_*, _RR_*) - dort stehen Feldnamen, keine
Saetze.
"""
import ast
import os
import re
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
from umlaute import ersetze, anzeigetexte

WURZEL = os.path.dirname(HIER)
DATEIEN = ("purelapse_main.py", "purelapse_texte.py", "purelapse_engines.py",
           "purelapse_design.py")


def spannen(pfad):
    """(Anfang, Ende) in Bytes je Zeichenkette, die sich aendern soll.

    Welche das sind, entscheidet anzeigetexte() in umlaute.py - dieselbe
    Stelle, aus der auch die Pruefreihe liest. Zwei getrennte Regelwerke
    hatten wir schon: Der Wandler fasste "Zuruecksetzen" nicht an, und
    die Pruefreihe sah es ebenso wenig.
    """
    rohdaten = open(pfad, 'rb').read()
    quelle = rohdaten.decode('utf-8')
    # Byte-Anfang jeder Zeile: ast rechnet Spalten in Bytes.
    zeilenanfang = [0]
    for zeile in quelle.splitlines(keepends=True):
        zeilenanfang.append(zeilenanfang[-1] + len(zeile.encode('utf-8')))
    treffer = []
    for _zeile, s, k in anzeigetexte(pfad):
        if ersetze(s) == s:
            continue
        a = zeilenanfang[k.lineno - 1] + k.col_offset
        b = zeilenanfang[k.end_lineno - 1] + k.end_col_offset
        treffer.append((a, b))
    return rohdaten, treffer


def lauf(schreiben):
    gesamt = 0
    for name in DATEIEN:
        pfad = os.path.join(WURZEL, name)
        rohdaten, treffer = spannen(pfad)
        if not treffer:
            print(f"{name}: nichts zu tun")
            continue
        neu = rohdaten
        # von hinten nach vorne, damit die Stellen davor gueltig bleiben
        for a, b in sorted(treffer, reverse=True):
            stueck = neu[a:b].decode('utf-8')
            neu = neu[:a] + ersetze(stueck).encode('utf-8') + neu[b:]
        # Gegenprobe: Der Baum darf sich nur in den Texten unterscheiden
        alt_baum = ast.parse(rohdaten.decode('utf-8'), name)
        neu_baum = ast.parse(neu.decode('utf-8'), name)
        alt_namen = [n.id for n in ast.walk(alt_baum) if isinstance(n, ast.Name)]
        neu_namen = [n.id for n in ast.walk(neu_baum) if isinstance(n, ast.Name)]
        assert alt_namen == neu_namen, f"{name}: Namen haben sich geaendert!"
        alt_attr = [n.attr for n in ast.walk(alt_baum) if isinstance(n, ast.Attribute)]
        neu_attr = [n.attr for n in ast.walk(neu_baum) if isinstance(n, ast.Attribute)]
        assert alt_attr == neu_attr, f"{name}: Attribute haben sich geaendert!"
        alt_text = [n.value for n in ast.walk(alt_baum)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        neu_text = [n.value for n in ast.walk(neu_baum)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        assert len(alt_text) == len(neu_text), f"{name}: Anzahl der Texte!"
        anders = sum(1 for a, b in zip(alt_text, neu_text) if a != b)
        print(f"{name}: {len(treffer)} Zeichenketten, {anders} Texte geaendert")
        gesamt += anders
        if schreiben:
            open(pfad, 'wb').write(neu)
    print(f"\nzusammen {gesamt} Texte" + (" geschrieben" if schreiben else
                                          " (nur angezeigt)"))


if __name__ == '__main__':
    if '--machen' in sys.argv:
        lauf(True)
    else:
        lauf(False)
