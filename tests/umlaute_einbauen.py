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
from umlaute import ersetze

WURZEL = os.path.dirname(HIER)
DATEIEN = ("purelapse_main.py", "purelapse_texte.py", "purelapse_engines.py",
           "purelapse_design.py")


def docstring_zeilen(baum):
    raus = set()
    for k in ast.walk(baum):
        if isinstance(k, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef)):
            if ast.get_docstring(k) is not None and k.body:
                e = k.body[0].value
                for z in range(e.lineno, getattr(e, 'end_lineno', e.lineno) + 1):
                    raus.add(z)
    return raus


def tabu_zeilen(baum):
    """Zeilen der Feldlisten - dort stehen Namen, keine Anzeigetexte."""
    raus = set()
    for k in ast.walk(baum):
        if isinstance(k, ast.Assign):
            for ziel in k.targets:
                name = getattr(ziel, 'id', '')
                if name.startswith(('_DT_LAYOUT', '_RR_', 'DT_HOCHSTUFEN')):
                    for z in range(k.lineno,
                                   getattr(k, 'end_lineno', k.lineno) + 1):
                        raus.add(z)
    return raus


QUELLTEXT = re.compile(r"\bdef \b|\bclass \b|self\.|_[a-zA-Z]+_|^\s*def\b")


def zeigt_auf_quelltext(s):
    """Nennt die Zeichenkette einen Namen aus dem Quelltext?

    In den Pruefreihen stehen Zeilen wie "    def _naeherung" - damit
    wird im Quelltext gesucht. Die Namen im Programm bekommen keine
    Umlaute, also darf auch die Suche danach keine bekommen.
    """
    return bool(QUELLTEXT.search(s))


def anzeige(k, eltern, de_werte, modulnamen, settext):
    """Landet diese Zeichenkette in der Oberflaeche?"""
    if zeigt_auf_quelltext(k.value):
        return False
    if isinstance(eltern, ast.JoinedStr):
        return True
    s = k.value
    if len(s) >= 10 and ' ' in s:
        return True
    return id(k) in de_werte or id(k) in modulnamen or id(k) in settext


def spannen(pfad):
    """(Anfang, Ende) in Bytes je Zeichenkette, die sich aendern soll."""
    rohdaten = open(pfad, 'rb').read()
    quelle = rohdaten.decode('utf-8')
    baum = ast.parse(quelle, pfad)

    # Byte-Anfang jeder Zeile: ast rechnet Spalten in Bytes.
    zeilenanfang = [0]
    for zeile in quelle.splitlines(keepends=True):
        zeilenanfang.append(zeilenanfang[-1] + len(zeile.encode('utf-8')))

    raus = docstring_zeilen(baum) | tabu_zeilen(baum)

    de_werte, modulnamen, settext = set(), set(), set()
    for k in ast.walk(baum):
        if isinstance(k, ast.keyword) and k.arg == 'de':
            if isinstance(k.value, ast.Constant):
                de_werte.add(id(k.value))
        if isinstance(k, ast.Assign) and isinstance(k.value, ast.Dict):
            if any(getattr(z, 'id', '') == 'DT_MODULNAMEN' for z in k.targets):
                for w in k.value.values:
                    if isinstance(w, ast.Constant):
                        modulnamen.add(id(w))
        if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute) \
                and k.func.attr in ('setText', 'setToolTip'):
            for t in ast.walk(k):
                if isinstance(t, ast.Constant):
                    settext.add(id(t))

    for e in ast.walk(baum):
        for kind in ast.iter_child_nodes(e):
            kind._eltern = e

    treffer = []
    for k in ast.walk(baum):
        if not (isinstance(k, ast.Constant) and isinstance(k.value, str)):
            continue
        if k.lineno in raus:
            continue
        s = k.value
        if ersetze(s) == s:
            continue
        if 'CREATE TABLE' in s or s.strip().upper().startswith(
                ('SELECT ', 'INSERT ', 'UPDATE ', 'DELETE ')):
            continue
        if not anzeige(k, getattr(k, '_eltern', None), de_werte, modulnamen,
                       settext):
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
