#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os  # fuer die Pfade der Pruefumgebung
"""
Pruefungen für die Auswahl in der Bildleiste.

Hintergrund: die Kacheln werden mit setItemWidget gesetzt. Ein solches
Widget verdeckt den Listeneintrag und faengt die Mausklicks ab - ohne
eigenes Zutun erfaehrt die Liste nichts davon, currentRow() bleibt -1,
und alles, was an der Auswahl haengt, bleibt tot.

Dazu ein allgemeiner Waechter gegen Namen, die in einer Funktion benutzt
werden, bevor sie zugewiesen sind. Genau so ein Fehler ist beim Einbau
dieser Auswahl entstanden.
"""
import io, ast, sys, builtins, collections

BASIS = os.environ.get("PURELAPSE_PROJEKT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src = io.open(f"{BASIS}/purelapse_main.py", encoding="utf-8").read()

ok_n = fail_n = 0
def pruef(b, text):
    global ok_n, fail_n
    if b: ok_n += 1
    else:
        fail_n += 1
        print(f"  FEHLER: {text}")

def schnitt(txt, von, bis):
    return txt[txt.index(von):txt.index(bis)]


# ======================================================================
#  Waechter: Name benutzt, bevor er zugewiesen ist
# ======================================================================
def namen_vor_zuweisung(quelltext):
    """
    Sucht lokale Namen, die in einer Funktion gelesen werden, bevor sie
    dort zugewiesen werden.

    Bewusst vorsichtig, um Fehlalarme zu vermeiden: betrachtet werden nur
    Namen mit genau EINER Zuweisung in der Funktion, und nur Lesestellen
    ausserhalb von Schleifen - in einer Schleife darf eine Zuweisung am
    Ende des Rumpfes vor der Lesestelle des naechsten Durchlaufs liegen.
    """
    treffer = []
    baum = ast.parse(quelltext)

    def schleifenbereiche(fn):
        raum = []
        for k in ast.walk(fn):
            if isinstance(k, (ast.For, ast.While, ast.AsyncFor)):
                anfang = getattr(k, 'lineno', 0)
                ende = max((getattr(x, 'lineno', anfang) for x in ast.walk(k)),
                           default=anfang)
                raum.append((anfang, ende))
        return raum

    for fn in ast.walk(baum):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # Namen, die als Parameter hereinkommen, sind immer da
        args = fn.args
        bekannt = {a.arg for a in list(args.args) + list(args.kwonlyargs)
                   + list(getattr(args, 'posonlyargs', []))}
        if args.vararg:
            bekannt.add(args.vararg.arg)
        if args.kwarg:
            bekannt.add(args.kwarg.arg)
        # globale und nicht-lokale Namen aussen vor lassen
        for k in ast.walk(fn):
            if isinstance(k, (ast.Global, ast.Nonlocal)):
                bekannt.update(k.names)
        zuweisungen = collections.defaultdict(list)
        for k in ast.walk(fn):
            ziele = []
            if isinstance(k, ast.Assign):
                ziele = k.targets
            elif isinstance(k, (ast.AugAssign, ast.AnnAssign)):
                ziele = [k.target]
            elif isinstance(k, (ast.For, ast.AsyncFor, ast.comprehension)):
                # Schleifen- und Abstraktionsvariablen zaehlen als immer
                # vorhanden. Ein mehrzeiliger Ausdruck wie
                #     [f(i) for i in liste]
                # liest i in einer frueheren Zeile als das "for", und eine
                # Schleife laeuft ohnehin mehrfach - beides sind keine
                # Hinweise auf den gesuchten Fehler, sondern Fehlalarme.
                for n in ast.walk(k.target):
                    if isinstance(n, ast.Name):
                        bekannt.add(n.id)
                ziele = []
            elif isinstance(k, ast.withitem):
                ziele = [k.optional_vars] if k.optional_vars else []
            elif isinstance(k, ast.ExceptHandler) and k.name:
                bekannt.add(k.name)
            elif isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef)) and k is not fn:
                bekannt.add(k.name)
            elif isinstance(k, (ast.Import, ast.ImportFrom)):
                for a in k.names:
                    bekannt.add((a.asname or a.name).split('.')[0])
            for z in ziele:
                for n in ast.walk(z):
                    # Nur echte Bindungen zaehlen. In "kasten[0] = x" und
                    # "obj.feld = x" wird der Name davor GELESEN, nicht
                    # gesetzt - oft ist es eine Liste aus der umgebenden
                    # Funktion, die eine innere Funktion fuellt. Als
                    # Zuweisung gezaehlt, meldete der Waechter dort einen
                    # Fehler, den es nicht gibt.
                    if isinstance(n, (ast.Subscript, ast.Attribute)):
                        continue
                    if isinstance(n, ast.Name) and not any(
                            isinstance(v, (ast.Subscript, ast.Attribute))
                            and n in ast.walk(v) for v in ast.walk(z)
                            if v is not n):
                        zuweisungen[n.id].append(n.lineno)
        schleifen = schleifenbereiche(fn)

        def in_schleife(zeile):
            return any(a <= zeile <= e for a, e in schleifen)

        for k in ast.walk(fn):
            if not (isinstance(k, ast.Name) and isinstance(k.ctx, ast.Load)):
                continue
            name = k.id
            if name in bekannt or name in dir(builtins):
                continue
            stellen = zuweisungen.get(name)
            if not stellen or len(stellen) != 1:
                continue
            if k.lineno < stellen[0] and not in_schleife(k.lineno):
                treffer.append((fn.name, name, k.lineno, stellen[0]))
    return treffer


print("=== 1. Waechter prüft sich selbst ===")
# Der Fehler, der tatsaechlich passiert ist, nachgestellt
kaputt = '''
def baue_kachel(self, widget, chk):
    chk.toggled.connect(lambda c, z=zeile: self.style(widget, c, z))
    zeile = len(self.tiles)
    widget.setProperty("tile_row", zeile)
'''
gefunden = namen_vor_zuweisung(kaputt)
pruef(len(gefunden) == 1 and gefunden[0][1] == 'zeile',
      f"der Waechter findet den nachgestellten Fehler nicht: {gefunden}")
# Und schlaegt nicht bei harmlosem Code an
sauber = '''
def baue_kachel(self, widget, chk):
    zeile = len(self.tiles)
    chk.toggled.connect(lambda c, z=zeile: self.style(widget, c, z))
    for i in range(3):
        summe = summe + i if i else 0
'''
pruef(namen_vor_zuweisung(sauber) == [],
      f"Fehlalarm bei sauberem Code: {namen_vor_zuweisung(sauber)}")
# Eine Liste aus der umgebenden Funktion, die eine innere Funktion fuellt:
# "zuletzt[0] = x" ist ein Lesen von "zuletzt", keine Zuweisung. Frueher
# zaehlte der Waechter es als Zuweisung und meldete die Zeile davor.
kasten = '''
def lese(self, melden):
    zuletzt = [0.0]
    def _melde(n):
        if n - zuletzt[0] < 1:
            return
        zuletzt[0] = n
    return _melde
'''
pruef(namen_vor_zuweisung(kasten) == [],
      f"Fehlalarm bei einer Liste aus der umgebenden Funktion: {namen_vor_zuweisung(kasten)}")
felder = '''
def f(self):
    self.stand = 1
    return self.stand
'''
pruef(namen_vor_zuweisung(felder) == [], f"Fehlalarm bei einem Feld: {namen_vor_zuweisung(felder)}")
# Mehrzeilige Abstraktion: haeufigster Fehlalarm, darf nicht anschlagen
mehrzeilig = """
def f(self, liste):
    teile = [self._t(f"Bild {i}: {v}",
                     f"frame {i}: {v}")
             for i, v in liste]
    return teile
"""
pruef(namen_vor_zuweisung(mehrzeilig) == [],
      f"Fehlalarm bei mehrzeiliger Abstraktion: {namen_vor_zuweisung(mehrzeilig)}")
# Schleife, deren Variable am Ende des Rumpfes gesetzt wird
schleife = """
def f(self, n):
    for i in range(n):
        if i:
            self.tu(vorher)
        vorher = i
"""
pruef(namen_vor_zuweisung(schleife) == [],
      f"Fehlalarm bei einer Schleife: {namen_vor_zuweisung(schleife)}")
# Aber der echte Fall mit einem Lambda-Standardwert bleibt erkannt
lam = """
def f(self, w):
    w.sig.connect(lambda c, z=nummer: self.tu(c, z))
    nummer = 7
"""
pruef(len(namen_vor_zuweisung(lam)) == 1,
      f"der echte Fall wird nicht mehr erkannt: {namen_vor_zuweisung(lam)}")

print("=== 2. Waechter läuft über das Programm ===")
treffer = namen_vor_zuweisung(src)
for fn, name, gelesen, gesetzt in treffer:
    print(f"  {fn}(): '{name}' in Zeile {gelesen} gelesen, erst in {gesetzt} gesetzt")
pruef(not treffer, f"{len(treffer)} Name(n) vor ihrer Zuweisung benutzt")

print("=== 2b. Jedes Bedienelement wird auch angelegt ===")
# Ein Feld wie self.lbl_hyper_status, das irgendeine Methode benutzt, das
# aber niemand anlegt, faellt beim Uebersetzen nicht auf: Python merkt es
# erst, wenn die Zeile laeuft. Steht sie in _set_folder, laedt das
# Programm ab dann keine Bilder mehr - und kein Pruefstand sagt etwas,
# weil die Oberflaeche selbst nicht gestartet wird. Genau so ist es
# passiert, als ein halb durchgelaufenes Umbauskript den Knopf und sein
# Schild aus der Oberflaeche verschwinden liess.
#
# Darum: Jedes self.<name> mit einem der Namensanfaenge, die dieses
# Programm fuer Bedienelemente benutzt, muss irgendwo auch zugewiesen
# werden. Nur eigene Namensanfaenge - was von QMainWindow geerbt ist,
# kann hier niemand sehen.
PRAEFIXE = ("btn_", "lbl_", "chk_", "cmb_", "txt_", "box_", "list_",
            "sl_", "row_", "spalte_", "teiler_", "zeile_")


def felder_ohne_zuweisung(code):
    baum = ast.parse(code)
    gelesen, gesetzt = {}, set()

    class Gang(ast.NodeVisitor):
        def visit_Attribute(self, knoten):
            if (isinstance(knoten.value, ast.Name)
                    and knoten.value.id == 'self'
                    and knoten.attr.startswith(PRAEFIXE)):
                if isinstance(knoten.ctx, (ast.Store, ast.Del)):
                    gesetzt.add(knoten.attr)
                else:
                    gelesen.setdefault(knoten.attr, knoten.lineno)
            self.generic_visit(knoten)

    Gang().visit(baum)
    return sorted((n, z) for n, z in gelesen.items() if n not in gesetzt)


gut = """
class F:
    def bauen(self):
        self.btn_los = Knopf()
        self.btn_los.setText("los")
"""
pruef(felder_ohne_zuweisung(gut) == [],
      f"Fehlalarm bei einem angelegten Knopf: {felder_ohne_zuweisung(gut)}")
# Zuweisung in einer anderen Methode zaehlt auch - so ist es ueberall.
getrennt = """
class F:
    def bauen(self):
        self.lbl_a = Schild()
    def nutzen(self):
        self.lbl_a.setText("x")
"""
pruef(felder_ohne_zuweisung(getrennt) == [],
      "Fehlalarm, wenn Anlegen und Benutzen in verschiedenen Methoden stehen")
fehlt = """
class F:
    def nutzen(self):
        self.lbl_weg.setText("x")
        self.btn_weg.setEnabled(False)
"""
pruef(len(felder_ohne_zuweisung(fehlt)) == 2,
      f"der echte Fall wird nicht erkannt: {felder_ohne_zuweisung(fehlt)}")
# Ein Name ohne bekannten Anfang gehoert nicht hierher: er koennte von
# QMainWindow kommen.
fremd = """
class F:
    def nutzen(self):
        self.statusBar().showMessage("x")
"""
pruef(felder_ohne_zuweisung(fremd) == [],
      "ein geerbter Name darf nicht angeschlagen werden")

for datei in ("purelapse_main.py", "purelapse_design.py"):
    offen = felder_ohne_zuweisung(
        io.open(f"{BASIS}/{datei}", encoding="utf-8").read())
    for name, zeile in offen:
        print(f"  {datei}: self.{name} in Zeile {zeile} benutzt, nie angelegt")
    pruef(not offen,
          f"{datei}: {len(offen)} Bedienelement(e) benutzt, aber nie angelegt")

print("=== 2c. Der Arbeiter kennt seine Sprache nur aus dem Auftrag ===")
# Worker._t liest self.p['lang']. Ein self.lang gibt es dort nicht - in
# anderen Klassen dieser Datei dagegen schon, und deshalb liest sich die
# Zeile voellig harmlos. Genau so ist ein Tippfehler in den Telegram-
# Versand gelangt und hat einen Lauf abgebrochen, dessen Video laengst
# geschrieben war.
baum = ast.parse(io.open(f"{BASIS}/purelapse_main.py", encoding="utf-8").read())
for knoten in baum.body:
    if not (isinstance(knoten, ast.ClassDef) and knoten.name == "Worker"):
        continue
    treffer = [k.lineno for k in ast.walk(knoten)
               if isinstance(k, ast.Attribute) and k.attr == "lang"
               and isinstance(k.value, ast.Name) and k.value.id == "self"]
    for zeile in treffer:
        print(f"  purelapse_main.py: self.lang in Zeile {zeile} - "
              "der Arbeiter hat kein solches Feld")
    pruef(not treffer,
          f"Worker benutzt self.lang ({len(treffer)}x) statt self.p['lang']")
    pruef("self.p.get('lang')" in ast.get_source_segment(
        io.open(f"{BASIS}/purelapse_main.py", encoding="utf-8").read(), knoten),
        "Worker liest die Sprache nirgends aus dem Auftrag - stimmt die Annahme noch?")

print("=== 2d. Jedes Signal des Arbeiters ist auch angeschlossen ===")
# Ein Signal anzulegen kostet nichts und faellt nicht auf, wenn es
# niemand entgegennimmt: Der Lauf laeuft durch, die Meldungen kommen
# nur nirgends an. Also wird hier nachgesehen, dass zu jedem Signal
# am Arbeiter auch ein .connect( im Programm steht.
quelle_g = io.open(f"{BASIS}/purelapse_main.py", encoding="utf-8").read()
baum_g = ast.parse(quelle_g)
for knoten in baum_g.body:
    if not (isinstance(knoten, ast.ClassDef) and knoten.name == "Worker"):
        continue
    signale = []
    for k in knoten.body:
        if not (isinstance(k, ast.Assign) and isinstance(k.value, ast.Call)):
            continue
        ruf = k.value.func
        name = ruf.attr if isinstance(ruf, ast.Attribute) else getattr(
            ruf, 'id', '')
        if name == "pyqtSignal":
            signale += [z.id for z in k.targets if isinstance(z, ast.Name)]
    pruef(len(signale) >= 7,
          f"so wenige Signale? Die Suche greift wohl nicht: {signale}")
    for s in signale:
        pruef(f".{s}.connect(" in quelle_g,
              f"das Signal '{s}' wird nirgends entgegengenommen")

print("=== 3. Kachel-Klicks ===")
ef = schnitt(src[src.index("class MainWindow"):], "    def eventFilter", "    def _toggle_keyframe_status")
pruef("MouseButtonPress" in ef, "Mausklicks werden nicht ausgewertet")
pruef("MouseButtonDblClick" in ef, "Doppelklick wird nicht ausgewertet")
pruef("setCurrentRow(row)" in ef, "der Klick setzt die Zeile nicht")
pruef("_row_of_widget(obj)" in ef, "Zuordnung Widget -> Zeile fehlt")
pruef("return super().eventFilter(obj, event)" in ef,
      "der Filter muss den Klick weiterreichen, sonst geht das Kaestchen nicht")
pruef("return True" not in ef.split("QEvent.Wheel")[-1].split("typ = event.type()", 1)[-1]
      and ef.count("return True") <= 1, "der Filter darf den Klick nicht schlucken")
pruef("self._update_kf_buttons()" in ef,
      "bei gleichbleibender Zeile würden die Knoepfe nicht nachgezogen")

bau = schnitt(src, "    def _on_image_ready", "    TILE_MIN =")
pruef('widget.setProperty("tile_row", zeile)' in bau,
      "die Kachel trägt keine Zeilennummer")
pruef("widget.installEventFilter(self)" in bau, "Kachel wird nicht abgehoert")
pruef("for kind in widget.findChildren(QtWidgets.QWidget):" in bau,
      "die Teile der Kachel werden nicht abgehoert - ein Klick auf das "
      "Vorschaubild kaeme nie an")
pruef(bau.index("zeile = len(self.tiles)") < bau.index("self.tiles.append("),
      "die Zeilennummer muss VOR dem Anhaengen bestimmt werden")

print("=== 4. Sichtbare Auswahl ===")
st = schnitt(src, "    def _style_tile", "    def _markiere_auswahl")
pruef("ausgewaehlt=False" in st, "_style_tile kennt keinen Auswahlzustand")
# Die Farben stehen im Stilblatt der Anwendung, die Kachel traegt nur zwei
# Eigenschaften - tausend eigene Stilblaetter machten jeden Schrittwechsel zaeh.
pruef("setProperty('kf'" in st and "setProperty('sel'" in st,
      "_style_tile setzt die beiden Eigenschaften")
pruef("setStyleSheet" not in st, "eine Kachel bekommt kein eigenes Stilblatt mehr")
pruef("unpolish" in st and "polish" in st, "die eine Kachel wird neu eingefaerbt")
import importlib.util as _iu
_sp = _iu.spec_from_file_location("_pd", f"{BASIS}/purelapse_design.py")
_pd = _iu.module_from_spec(_sp); _sp.loader.exec_module(_pd)
blatt = _pd.build_stylesheet(_pd.thema_mit_schritt("dark", "load"))
t_dark = _pd.thema_mit_schritt("dark", "load")
pruef('QWidget#tile[sel="true"]' in blatt and t_dark['sel'] in blatt,
      "die Auswahl bekommt keinen eigenen Hintergrund")
pruef(t_dark['accent'] in blatt.split('QWidget#tile[sel="true"]')[1][:120],
      "die Auswahl bekommt keinen eigenen Rahmen")
pruef('QWidget#tile[kf="true"]' in blatt
      and t_dark['curves']['kf'] in blatt.split('QWidget#tile[kf="true"]')[1][:80],
      "Keyframes bekommen keinen farbigen Rahmen")
ma = schnitt(src, "    def _markiere_auswahl", "    def _row_of_widget")
pruef("{vorher, row}" in ma,
      "es werden nicht genau die beiden betroffenen Kacheln umgefaerbt")
pruef("for i in range(len(self.tiles))" not in ma,
      "ein Durchlauf über alle Kacheln wäre bei tausend Bildern traege")
pruef("self._markiere_auswahl(row)" in src, "Auswahl wird nie eingefaerbt")
pruef(src.count("self._sel_row = -1") == 2,
      "der Auswahlzustand wird nicht ueberall zurückgesetzt")
# Alle Aufrufe von _style_tile passen zur Signatur
baum = ast.parse(src)
for k in ast.walk(baum):
    if (isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)
            and k.func.attr == "_style_tile"):
        pruef(2 <= len(k.args) <= 3,
              f"_style_tile in Zeile {k.lineno} mit {len(k.args)} Argumenten")

print("=== 5. Knopf-Freigabe ===")
ub = schnitt(src, "    def _update_kf_buttons", "    def _open_quick_dialog")
pruef("_ziel_keyframe()" in ub, "der Knopf fragt nicht nach einem Ziel")
pruef("getattr(self, '_busy', False)" in ub, "_busy ungesichert")
pruef("eng('kind') in ('ini', 'darktable', 'lightroom', 'rapidraw')" in ub, "Knopf nicht für alle Engines freigegeben")
pruef("currentRow" not in ub,
      "der Knopf darf nicht mehr an der Auswahl haengen")
pruef(ub.count("setToolTip(") == 3,
      f"nicht jeder Fall erklaert sich ({ub.count('setToolTip(')} Hinweistexte)")
pruef("def _aktuelle_kachel" not in src,
      "die alte, auswahlabhaengige Hilfsmethode ist noch da")

# Die Zielbestimmung in Reinform nachstellen
class Haken:
    def __init__(self, an): self.an = an
    def isChecked(self): return self.an

class Liste:
    def __init__(self, row): self.row = row
    def currentRow(self): return self.row

ns = {}
exec("class M:\n"
     + schnitt(src, "    def _keyframe_zeilen", "    def _update_kf_buttons"), ns)
def mach(haken, row):
    m = ns["M"]()
    m.tiles = [{'chk': Haken(h), 'name': f"IMG_{i}"} for i, h in enumerate(haken)]
    m.list_widget = Liste(row)
    return m

pruef(mach([0, 0, 0], -1)._ziel_keyframe() is None, "ohne Keyframe kein Ziel")
pruef(mach([], -1)._ziel_keyframe() is None, "leere Galerie")
pruef(mach([0, 1, 0, 1], -1)._ziel_keyframe() == 1,
      "ohne Auswahl muss das erste Keyframe genommen werden")
pruef(mach([0, 1, 0, 1], 3)._ziel_keyframe() == 3,
      "ein ausgewaehltes Keyframe hat Vorrang")
# Ein gewaehltes Bild ohne Stern ist jetzt selbst das Ziel: Der Knopf
# setzt den Stern. Vorher wirkte er auf ein anderes Bild als das
# angeklickte - das war nicht zu erraten.
pruef(mach([0, 1, 0, 1], 2)._ziel_keyframe() == 2,
      "die Auswahl ohne Stern muss selbst zum Ziel werden")
pruef(mach([0, 0, 0], 1)._ziel_keyframe() == 1,
      "ganz ohne Keyframe muss die Auswahl das Ziel sein")
pruef(mach([0, 1], 9)._ziel_keyframe() == 1,
      "eine Zeile ausserhalb der Galerie darf nicht genommen werden")
pruef(mach([1], 0)._ziel_keyframe() == 0, "einzelnes Keyframe, Zeile 0")
pruef(mach([1, 1], -1)._keyframe_zeilen() == [0, 1], "Zeilenliste falsch")
pruef(mach([0, 0], -1)._keyframe_zeilen() == [], "Zeilenliste nicht leer")
# Kacheln ohne Haken duerfen nicht stoeren
m = ns["M"]()
m.tiles = [{'name': 'ohne'}, {'chk': Haken(True), 'name': 'mit'}]
m.list_widget = Liste(-1)
pruef(m._ziel_keyframe() == 1, "Kachel ohne Haken bringt die Zaehlung durcheinander")

od = schnitt(src, "    def _open_quick_dialog", "    def _on_tile_selected")
pruef("_ziel_keyframe()" in od, "der Dialog arbeitet nicht mit dem Ziel")
pruef("setCurrentRow(ziel)" in od,
      "das bearbeitete Bild wird nicht sichtbar gemacht")
pruef("scrollToItem" in od, "es wird nicht zum bearbeiteten Bild gescrollt")

print(f"\n{'='*52}\n{ok_n} Pruefungen bestanden, {fail_n} fehlgeschlagen")
sys.exit(1 if fail_n else 0)
