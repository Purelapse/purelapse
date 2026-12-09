# -*- coding: utf-8 -*-
"""
Deutsche Anzeigetexte: Umlaute statt ae/oe/ue/ss.

Teil von Purelapse. Copyright (C) 2026 slvobng.
Lizenz: GNU General Public License v3 oder spaeter (siehe LICENSE).

Hier steht eine Liste, keine Regel. Eine Regel ginge nicht: "ss" ist in
"dass", "Fluss" und "muss" richtig und in "Weissabgleich" falsch, "ue"
ist in "aktuell" und "Quelle" richtig und in "fuer" falsch. Also wird
Wort fuer Wort entschieden, und was hier nicht steht, bleibt unberuehrt.

ERSATZ bildet ein Wort auf seine richtige Schreibweise ab. Die
Grossschreibung am Wortanfang wird uebernommen, deshalb steht jedes
Wort nur klein darin.
"""

ERSATZ = {
    # ---- ae -> ae
    "aelter": "älter", "aeltere": "ältere", "aelteren": "älteren",
    "aendern": "ändern", "aenderung": "änderung", "aenderungen": "änderungen",
    "aehnlich": "ähnlich", "aehnliche": "ähnliche", "aehnlichen": "ähnlichen",
    "anpassungsfaehig": "anpassungsfähig",
    "auffaellig": "auffällig", "auffaelligen": "auffälligen",
    "auffaelligkeiten": "auffälligkeiten",
    "auswaehlen": "auswählen", "ausgewaehlt": "ausgewählt",
    "bestaetigt": "bestätigt", "bestaetigen": "bestätigen",
    "beschraenkt": "beschränkt",
    "bildflaeche": "bildfläche",
    "daemmerung": "dämmerung", "daemmerungsgrenzen": "dämmerungsgrenzen",
    "durchgaenge": "durchgänge",
    "enthaelt": "enthält",
    "ergaenzt": "ergänzt", "ergaenzen": "ergänzen",
    "faehrt": "fährt", "faellt": "fällt", "faelle": "fälle",
    "farbkraeftig": "farbkräftig",
    "gedaempft": "gedämpft",
    "geaendert": "geändert", "geaenderten": "geänderten",
    "glaettung": "glättung",
    "groessenaenderung": "größenänderung",
    "haekchen": "häkchen", "haelfte": "hälfte", "haelt": "hält",
    "haette": "hätte", "haetten": "hätten",
    "haeufig": "häufig", "haeufigste": "häufigste",
    "kraeftig": "kräftig", "kraeftige": "kräftige",
    "laenge": "länge", "laengengrad": "längengrad", "laenger": "länger",
    "laesst": "lässt", "laeuft": "läuft",
    "naechste": "nächste", "naechsten": "nächsten", "naechster": "nächster",
    "naeherung": "näherung", "naeheren": "näheren",
    "oberflaeche": "oberfläche",
    "qualitaet": "qualität",
    "saettigung": "sättigung",
    "schaerfe": "schärfe", "schaerfen": "schärfen",
    "koernung": "körnung",
    "gruenabgleich": "grünabgleich",
    "schaetzt": "schätzt",
    "schlaegt": "schlägt",
    "spaeter": "später",
    "staerke": "stärke", "staerker": "stärker", "staerkste": "stärkste",
    "tatsaechlich": "tatsächlich",
    "traegt": "trägt",
    "unveraendert": "unverändert", "unveraenderte": "unveränderte",
    "unveraenderten": "unveränderten",
    "veraendert": "verändert", "veraenderung": "veränderung",
    "verfaerbt": "verfärbt", "verfaerbte": "verfärbte",
    "verlaeufe": "verläufe",
    "vollstaendig": "vollständig", "vollstaendige": "vollständige",
    "vollstaendiges": "vollständiges",
    "vorlaeufig": "vorläufig", "vorlaeufige": "vorläufige",
    "waehle": "wähle", "waehlen": "wählen", "waehlst": "wählst",
    "waehrend": "während",
    "waere": "wäre", "waeren": "wären",
    "gewaehlt": "gewählt", "gewaehlte": "gewählte", "gewaehlten": "gewählten",
    "rueckwaerts": "rückwärts",

    # ---- oe -> oe
    "benoetigt": "benötigt", "benoetigen": "benötigen",
    "gehoert": "gehört", "gehoerte": "gehörte", "gehoeren": "gehören",
    "geloescht": "gelöscht", "geloest": "gelöst",
    "geoeffnet": "geöffnet",
    "hoechstens": "höchstens", "hoeher": "höher",
    "koennen": "können", "koennte": "könnte", "koennten": "könnten",
    "loeschen": "löschen", "loescht": "löscht",
    "moeglich": "möglich", "unmoeglich": "unmöglich",
    "noetig": "nötig",
    "oeffnen": "öffnen", "oeffnet": "öffnet",
    "stoeren": "stören",
    "toenung": "tönung",
    "aufloesung": "auflösung",
    "auftraege": "aufträge",
    "ausfuehrbar": "ausführbar", "ausfuehrbare": "ausführbare",
    "ausfuehren": "ausführen", "ausgefuehrt": "ausgeführt",
    "loesung": "lösung",

    # ---- ue -> ue
    "buergerlich": "bürgerlich",
    "dafuer": "dafür", "darueber": "darüber",
    "druecken": "drücken", "gedrueckt": "gedrückt",
    "fuehren": "führen", "fuehrung": "führung",
    "fuenf": "fünf", "fuenftel": "fünftel",
    "fuer": "für", "fuers": "fürs",
    "frueher": "früher",
    "genuegt": "genügt",
    "gegenueber": "gegenüber",
    "geprueft": "geprüft", "gueltig": "gültig", "gueltigen": "gültigen",
    "gueltiges": "gültiges",
    "gruen": "grün",
    "geraetedatei": "gerätedatei",
    "hinzufuegen": "hinzufügen",
    "prueft": "prüft", "pruefen": "prüfen",
    "formatpruefung": "formatprüfung", "profilpruefung": "profilprüfung",
    "pruefbericht": "prüfbericht", "pruefberichte": "prüfberichte",
    "rueckgabewert": "rückgabewert",
    "schluessel": "schlüssel",
    "stuetzstellen": "stützstellen",
    "ueber": "über", "uebrig": "übrig", "uebrigen": "übrigen",
    "ueberblenden": "überblenden", "ueberblendet": "überblendet",
    "ueberblendeten": "überblendeten",
    "uebergaenge": "übergänge",
    "uebernimmt": "übernimmt", "uebernommen": "übernommen",
    "ueberschreiben": "überschreiben",
    "uebersprungen": "übersprungen",
    "uebertragen": "übertragen", "uebertraegt": "überträgt",
    "ueblich": "üblich",
    "unberuehrt": "unberührt", "beruehrt": "berührt",
    "unschaedlich": "unschädlich",
    "verfuegbar": "verfügbar", "verfuegung": "verfügung",
    "verknuepfung": "verknüpfung", "verknuepfungen": "verknüpfungen",
    "wuerde": "würde", "wuerden": "würden",
    "zuruecknehmen": "zurücknehmen", "zurueck": "zurück",
    "zurueckgesetzt": "zurückgesetzt", "zurueckhaltend": "zurückhaltend",
    "zurueckhaltender": "zurückhaltender", "zurueckholen": "zurückholen",
    "zurueckstellen": "zurückstellen",
    "zusaetzlich": "zusätzlich", "zusaetzliche": "zusätzliche",
    "zusammenfuegen": "zusammenfügen",

    # ---- ss -> ss (nur wo es wirklich falsch ist)
    "weiss": "weiß", "weissabgleich": "weißabgleich",
    "weissabgleichs": "weißabgleichs",
    "gross": "groß", "grosse": "große", "grossen": "großen",
    "groesser": "größer", "groesste": "größte", "groesster": "größter",
    "heisst": "heißt",
    "liess": "ließ", "liesse": "ließe", "liessen": "ließen",
    "aussen": "außen", "ausser": "außer", "ausserdem": "außerdem",
    "aeusserst": "äußerst",
    "schliesst": "schließt", "schliessen": "schließen",
    "regelmaessig": "regelmäßig", "gemaess": "gemäß",
    "strukturmass": "strukturmaß",
}


def ersetze(text):
    """Ein Anzeigetext mit richtigen Umlauten. Unbekannte Woerter bleiben.

    Arbeitet auch auf dem Quelltext einer Zeichenkette, in dem "\\n" noch
    aus Backslash und n besteht. Ohne die Trennung an solchen Stellen
    stuende in "\\nFuers Telefon" das Wort "nFuers" - das steht in keiner
    Liste, und der Umlaut bliebe aus.
    """
    import re
    def wort(m):
        w = m.group(0)
        neu = ERSATZ.get(w.lower())
        if neu is None:
            return w
        return neu[0].upper() + neu[1:] if w[0].isupper() else neu
    teile = re.split(r"(\\.)", text)
    return "".join(t if i % 2 else re.sub(r"[A-Za-zÄÖÜäöüß]+", wort, t)
                   for i, t in enumerate(teile))
