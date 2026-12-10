# Changelog

Versionsnummern folgen [Semantic Versioning](https://semver.org/lang/de/).
Das Anhaengsel `-beta` kennzeichnet oeffentliche Testversionen.

## [Unveröffentlicht]

### Neu
- **Der Hinweis oben auf der Startseite nannte noch 2.50.** Dort sitzt ein Knopf „Neu in 2.50“ mit den drei wichtigsten Neuerungen und einem Verweis auf die Versionsseite. Er trägt keine vollständige Versionsnummer, weshalb er beim Umstellen auf 2.51.0-rc.1 durchs Raster fiel — die Download-Verweise, die Beschreibungsdatei und die Versionsseite waren richtig, nur dieser Knopf nicht. `test_webseite.py` vergleicht ihn jetzt mit der Versionsnummer aus `purelapse_main.py`, prüft den Sprungpunkt, auf den er zeigt, und ob es den Abschnitt auf der Versionsseite wirklich gibt.
- **Die Seite zählt Besuche.** Auf allen sechs Seiten unter `docs/` läuft jetzt Cloudflare Web Analytics: keine Cookies, keine Kennung, die einen Besucher über Seiten oder Besuche hinweg wiedererkennt. Gezählt werden der Seitenaufruf, das Land, die verweisende Seite und grobe Angaben zu Browser und Gerät. In der Fußzeile jeder Seite steht genau das, zweisprachig — gezählt wird nur, was auch dasteht. Die neue Prüfreihe `test_webseite.py` (86 Prüfungen) hält fest, dass die Zählung auf keiner Seite fehlt, nirgends doppelt steht, hinter der Fußzeile sitzt und dass kein zweiter Zähldienst dazukommt. Die Seiten entstehen teils von Hand und teils aus Bauskripten; ohne diese Reihe fällt es niemandem auf, wenn ein Neubau sie wieder herauswirft.

### Behoben
- **Nach einem darktable-Update scheiterte Pass 2 an allen Bildern.** Purelapse kopiert `darktablerc` und `data.db` des Benutzers in seine Arbeitsordner, damit dessen Einstellungen auch für `darktable-cli` gelten. Gesucht wurde zuerst in `~/.config/darktable` — dem Ordner einer **nativen** Installation. Wer darktable als Flatpak betreibt, hat seine Einstellungen aber unter `~/.var/app/…`, und liegt der alte native Ordner noch herum, nahm Purelapse hartnäckig den falschen. Solange beide Fassungen dasselbe Datenbankschema hatten, fiel das nicht auf. Nach dem Update auf darktable 5.6.2 brach `darktable-cli` mit `database is out-of-date. aborting` ab — bei jedem einzelnen der 1440 Bilder. Und es half auch nichts, darktable einmal zu starten: Die Oberfläche hebt ihre eigene Datenbank an, nicht die aus dem anderen Ordner. Jetzt entscheidet die tatsächlich benutzte Engine, welcher Ordner gilt.
- **Eine liegengebliebene Sperrdatei vergiftete den ganzen Lauf.** Beim Abbrechen lässt darktable seine `data.db.lock` zurück. Darin steht die Prozessnummer — im Flatpak die der Sandbox, also etwa `2`, und eine Nummer 2 gibt es in jeder neuen Sandbox wieder. darktables Prüfung „läuft dieser Prozess noch?“ sagt deshalb für immer ja. Purelapse räumte die Sperren nur einmal zu Beginn eines Laufs weg; stürzte danach ein Aufruf ab — oder schoss ein Flatpak-Update ihn ab —, scheiterte jedes weitere Bild in diesem Arbeitsordner daran. Jetzt fallen sie vor **jedem** Aufruf weg. Der Ordner gehört Purelapse allein; was dort liegt, kann nur ein Überbleibsel sein.
- **Purelapse sagt jetzt, was die Engine gemeldet hat.** Kam kein einziges Bild heraus, stand da bisher „Keine entwickelten JPGs gefunden“ — während die Erklärung 1440-mal im Engine-Protokoll stand. Jetzt stehen die ersten Fehlerzeilen der Engine in der Meldung, und für bekannte Ursachen eine Anleitung im Klartext: veraltete Datenbank, liegengebliebene Sperre, fehlender Zugriff, volle Platte. Das gilt für alle Engines, nicht nur für darktable.
- **Frühzeitiger Abbruch statt tausendfacher Wiederholung.** Scheitern die ersten acht Aufrufe ausnahmslos, liegt es nicht an den Bildern. Purelapse hört dann auf, statt 49 Sekunden lang dieselbe Zeile ins Protokoll zu schreiben, und nennt die Zahl der gar nicht erst versuchten Bilder. Das betrifft nur darktable: Die übrigen Engines bekommen den ganzen Stapel in einem Aufruf, dort gibt es nichts abzukürzen.
- Die Meldung selbst ist aufgeräumt: Vier Prozesse melden denselben Fehler viermal, nur mit anderem Arbeitsordner und anderer Zeitmarke — im Fehlerfenster steht er jetzt einmal. Und beim frühen Abbruch lautet die Überschrift nicht mehr „Keine entwickelten JPGs gefunden“: Bei einer Fortsetzung liegen tausend fertige Bilder da, nur dieser Lauf kam nicht voran.
- Neue Prüfreihe `test_dt_start.py` (51 Prüfungen) für alle vier Punkte — samt der Gegenprobe, dass eine Flatpak-Engine den Flatpak-Ordner bekommt und eine native den nativen.

### Geändert
- **Der Hinweis über den READMEs nennt nicht mehr „Beta“.** Dort stand weiterhin „Beta-Version. Purelapse wird aktiv entwickelt.“ — das widerspricht dem Release-Kandidaten, bei dem der Funktionsumfang steht und nur noch Fehler behoben werden. Jetzt steht da „Vorabversion (Release Candidate)“, englisch „Release candidate“, mit derselben Bitte, die Originalbilder zu sichern.

## [2.51.0-rc.1] – 2026-12-09

### Neu
- **Empfehlungen stehen jetzt in den Auswahllisten.** Wo es eine Einstellung gibt, die fast immer die richtige ist, steht sie als solche da: Nachkalibrierung „1 Durchgang (2 Läufe) (empfohlen)“, Video-Qualität „Hoch (CRF 20) (empfohlen)“, Prozesse „Automatisch (empfohlen)“, bei vorhandener Datei „Neue Version anlegen (_v1, _v2) (empfohlen)“ und – je nach Engine – die Lichter-Rekonstruktion „Farbe“ (ART) bzw. „Farbfortsetzung“ (RawTherapee). Bei der Nachkalibrierung widersprach die Voreinstellung bisher der Empfehlung: Sie stand beim ersten Start auf zwei Durchgängen, obwohl schon der Hinweistext sagt, dass einer in aller Regel genügt. Jetzt steht sie auf einem.
- **Purelapse beschreibt sich jetzt selbst für die Softwarezentren.** Es gab bisher keine AppStream-Datei; `appimagetool` lief mit `--no-appstream`, und in GNOME Software oder KDE Discover wäre Purelapse ohne Text, ohne Bild und ohne Versionsliste erschienen. Die neue `org.purelapse.Purelapse.metainfo.xml` bringt Name, Zusammenfassung, Beschreibung, Bildschirmfoto, Rubriken, Suchwörter und die letzten Versionen mit — zweisprachig. Die Startdatei heißt jetzt nach der Anwendungskennung (`org.purelapse.Purelapse.desktop`), wie es die Zentren verlangen, und hat Suchwörter, `StartupWMClass` und einen englischen Namen dazubekommen. Beides landet im AppImage unter `usr/share/metainfo` bzw. `usr/share/applications`. Drei Bildschirmfotos sind eingetragen — Helligkeitsverlauf, Keyframes und die Schnelleinstellungen —, jedes in englischer und deutscher Fassung der Oberfläche; welche gezeigt wird, entscheidet das Softwarezentrum. Sie entstehen als JPEG aus den Anleitungsbildern und liegen unter `docs/assets/appstream/`, weil WebP nicht jedes Zentrum annimmt. Das ist zugleich die Grundlage für ein Flathub-Paket, das dieselben Dateien braucht.
- **Beim Einlesen der Aufnahmedaten steht die Oberfläche nicht mehr still.** Vor der Bildleiste liest Purelapse aus jeder Datei Zeit, Blende, ISO und Belichtungszeit — bei einer großen Serie dauert das, und bisher passierte in dieser Zeit sichtbar nichts. Jetzt läuft der Fortschrittsbalken mit und die Statuszeile sagt, wo es steht. Gemeldet wird höchstens fünfmal je Sekunde: Jede Meldung geht über die Signalschlange der Oberfläche, und zehntausend davon kosten mehr Zeit als das Lesen selbst. Wer das Fenster in dieser Phase schließt, bricht das Lesen jetzt auch wirklich ab — vorher lief es im Hintergrund weiter.
- **C2PA-Herkunftsnachweise werden beim Hochladen aus den Medien gelöst.** Dateien, die über eine Werkzeugkette mit C2PA-Unterstützung gelaufen sind, tragen einen angehängten JUMBF-Block mit Text darüber, welches Programm sie wann angefasst hat — in den Medien der Internetseite waren das 144 kB über 25 Dateien. Das neue `c2pa_entfernen.py` löst nur diesen Block heraus, Bild und Ton bleiben Bit für Bit (nachgewiesen: WebP Punkt für Punkt gleich, der dekodierte Videostrom auf dieselbe Prüfsumme). Bei WebP wird der RIFF-Abschnitt herausgeschnitten und die Größenangabe im Kopf berichtigt, die Datei wird also wirklich kleiner. Bei MP4 wird der `uuid`-Kasten **nicht** entfernt, sondern in einen leeren `free`-Kasten derselben Länge umgewandelt: In `moov` stehen absolute Dateipositionen der Videodaten, und würde der Kasten verschwinden, zeigten sie ins Leere. Bei JPEG fallen die APP11-Abschnitte weg, bei PNG der Abschnitt `caBX` (PNG-Abschnitte tragen ihre eigene Prüfsumme und kennen keine Positionsangaben untereinander, der fällt also einfach weg). In SVG steckt kein Block, sondern XML: die Namensraum-Angabe `xmlns:c2pa` und die Attribute daraus — bei `purelapse-icon.svg` waren das 7,7 kB von 8,6 kB Dateigröße. Entfernt werden genau diese Stellen, der Rest bleibt Zeichen für Zeichen, wie er war; ein vollständiges Neuschreiben des XML würde Formatierung und Reihenfolge durcheinanderbringen. Nachgewiesen wurde es gegen den Stand im Git: Inhalt ohne die C2PA-Teile identisch. `hochladen.sh` ruft das Werkzeug vor `git add` über `docs`, `grafik`, `karte` und `appimage` auf, damit es nicht wiederkommt — das Programmsymbol im AppImage trug den Nachweis nämlich auch.
- **Purelapse sagt jetzt selbst, welcher Treiber fehlt.** Scheitert ein Hardware-Codec, meldet FFmpeg meist nur „Device creation failed“, und das heißt alles Mögliche. Die Stücke, auf die es ankommt, liegen aber als Dateien auf der Platte und lassen sich nachsehen, ohne irgendetwas zu starten: der VA-API-Treiber zur gefundenen Karte (`iHD_drv_video.so`, `i965`, `radeonsi` …) und die Laufzeit hinter QuickSync (oneVPL bzw. MFX). Fehlt eines davon, nennt die Meldung es beim Namen – und das Paket dazu, sofern die Distribution erkannt wird. Paketnamen gibt es nur für Debian/Ubuntu und Arch, wo sie nachgeprüft sind; sonst beschreibt Purelapse, was fehlt, und nennt keinen Namen. Ein falscher Name wäre schlimmer als gar keiner. `LIBVA_DRIVERS_PATH` wird dabei zuerst durchsucht. Steckt gar keine passende Karte im Rechner, steht das statt einer Treibervermutung da.
- **Der Render-Knoten wird jetzt auch auf die Zugriffsrechte geprüft.** Purelapse sucht die Grafikeinheit nicht an einer festen Adresse, sondern über die Herstellerkennung unter `/sys/class/drm` – die Reihenfolge der Knoten kann sich zwischen zwei Systemstarts ändern, und `renderD128` gehört dann plötzlich der anderen Karte. Was bisher fehlte: ob der Benutzer die Gerätedatei überhaupt öffnen darf. Fehlt ihm die Gruppe „render“ (auf älteren Systemen „video“), ist die Datei da und wird gefunden, FFmpeg bekommt sie aber nicht auf – und meldet dasselbe nichtssagende „Device creation failed“ wie bei einer fehlenden Laufzeit. Purelapse zieht jetzt einen Knoten vor, den es auch öffnen kann, und nennt die fehlende Gruppe in der Meldung, wenn gar keiner zugänglich ist. Sortiert wird dabei nach der Nummer statt nach dem Namen.
- **Scheitert QuickSync, geht es nicht mehr sofort auf den Prozessor zurück.** QuickSync braucht über den Grafiktreiber hinaus eine eigene Laufzeit (oneVPL bzw. MFX); fehlt sie, meldet FFmpeg „Error creating a MFX session“, und Purelapse bot bisher den CPU-Codec an – vielfach langsamer, obwohl dieselbe Intel-Einheit über VAAPI meist einwandfrei arbeitet. Purelapse probiert jetzt zuerst VAAPI in derselben Codec-Familie (H.264 bleibt H.264) und schlägt es vor, wenn es im Selbsttest wirklich läuft; erst danach kommt der Prozessor. Der Vorschlag wird vorher geprüft – ein Ausweg, der genauso wenig funktioniert, wird gar nicht erst angeboten. Erkennt Purelapse am Wortlaut von FFmpeg die fehlende Laufzeit, nennt die Meldung sie beim Namen statt pauschal auf den Grafiktreiber zu zeigen.

### Behoben
- **Die Vorschau scheiterte unter Windows an einem Umlaut im Ordnernamen.** „Vorschau (5 Bilder)“ legte die Zwischenbilder mit `cv2.imwrite` ab. OpenCV reicht den Pfad an seine C++-Bibliothek weiter, und die nimmt ihn unter Windows in der Zeichentabelle des Systems entgegen: `D:\\Fotos\\Zeitraffer Koeln` ging, dasselbe mit ö nicht. Geschrieben wurde dann nichts, gemeldet auch nichts — `cv2.imwrite` gibt in dem Fall nur `False` zurück. Am Ende stand „Es konnte kein Vorschaubild erzeugt werden“, ohne Hinweis auf die Ursache. Jetzt kodiert Purelapse das Bild im Arbeitsspeicher und lässt Python schreiben, das den Pfad als Text kennt. Alle übrigen Bildzugriffe gingen diesen Weg schon länger; diese drei Stellen in der Vorschau waren übrig geblieben. `test_windows.py` (698 Prüfungen) hält jetzt fest, dass kein `cv2.imread` und kein `cv2.imwrite` mehr im Programm steht, und schreibt und liest zur Probe eine Datei in einem Ordner mit Umlauten.
- **Die deutschen Texte tragen jetzt Umlaute.** In den Protokollmeldungen, den Hilfetexten an den Reglern und den Meldungsfenstern stand „ae“, „oe“, „ue“ und „ss“ statt ä, ö, ü und ß — „942 Bilder mit ausgefressenen Lichtern (vorlaeufig)“, „Intervall laeuft von 6s auf 17s“, „Weissabgleich unveraendert“. Die Beschriftungen der Oberfläche waren immer richtig geschrieben, weshalb beides nebeneinander stand: „Rückwärts rendern“ über einem Protokoll, das „frueher“ schrieb. Betroffen waren 248 Texte. Geändert wurde nur die Schreibweise: Eine Gegenprobe über alle 10 710 Zeichenketten der vier Dateien zeigt, dass sich jeder Unterschied auf einen Umlaut beschränkt. Namen im Quelltext, Spalten der Datenbank, Schlüssel der Profile und die englischen Fassungen sind unberührt.
- **Eine Wortliste statt einer Regel.** Eine Regel wäre falsch: „ss“ ist in „dass“ und „Fluss“ richtig und in „Weissabgleich“ falsch, „ue“ ist in „aktuell“ und „Quelle“ richtig und in „fuer“ falsch. Deshalb steht in `tests/umlaute.py` eine geprüfte Liste, und `test_umlaute.py` (831 Prüfungen) schlägt Alarm, sobald wieder ein deutscher Anzeigetext ohne Umlaut hereinkommt — mit Gegenprobe, dass die Liste nicht einfach alles durchwinkt.
- **Nach einem Sprachwechsel blieb die Zusammenfassung in der alten Sprache stehen.** Die Zeile in der Aktionsleiste wird aus dem Zustand zusammengesetzt („Pass 1: 1155 Bilder messen, Korrektur in die RawTherapee-Begleitdateien schreiben. Kein Video.“) und steht deshalb nicht in der Übersetzungstabelle, die beim Umschalten alle Beschriftungen durchgeht. Sie blieb deutsch, bis sich der Arbeitsschritt änderte — mitten in einer sonst englischen Oberfläche. Aufgefallen ist es auf einem der neuen Bildschirmfotos. Jetzt wird sie beim Umschalten neu erzeugt, wie die Keyframe-Zählung und die Lichterwarnung es schon vorher wurden.
- **Der Weißabgleich sprang an jedem Keyframe, wenn die Kamera ihn selbst bestimmt hatte.** Steht er auf „Kamera“, nimmt die Engine für jedes Bild den Wert, den die Kamera bei genau dieser Aufnahme gemessen hat. Bei fester Einstellung an der Kamera ist das in der ganzen Serie derselbe. Stand die Kamera dagegen auf Automatik, ist er von Bild zu Bild ein anderer – Flackern, das kein Deflicker auffängt. Für die Bilder *zwischen* zwei Keyframes schrieb Purelapse ihn deshalb schon immer fest; anders ließe er sich nicht überblenden. Nur die Keyframes selbst blieben auf „Kamera“, und genau dort fiel die Engine auf den Kamerawert zurück: ein kleiner Satz an jedem Keyframe, ohne dass irgendwo stand, warum. Jetzt werden auch die Keyframes gelöst – aber nur, wenn der Weißabgleich wirklich wandert, und nur ihre *Einstellung*, nicht ihr Wert: Die wirksame Temperatur steht bereits im Profil, ART und RawTherapee führen sie auch bei „Kamera“ mit (`improccoordinator.cc` schreibt `temperature` und `green` bei eingeschaltetem Weißabgleich aus dem gerade gültigen Wert zurück). Das Bild sieht also gleich aus, es hängt nur nicht mehr an der einzelnen Aufnahme. Das Protokoll nennt die Zahl der Keyframes und die Spanne der Temperaturen.
- **Schnelleinstellungen schrieben in Sektionen, die das Profil gar nicht führt.** Die Oberfläche sperrt einen Regler, dessen Sektion im Profil fehlt – „lieber gesperrt als stillschweigend ins Leere geschrieben“. `quick_apply` hielt sich nicht daran und legte die Sektion einfach an. Die hat dann kein `Enabled`, ART übergeht sie stillschweigend, und der Regler sähe aus, als hätte er gewirkt. Beide Stellen treffen jetzt dieselbe Entscheidung.
- **Kommentarzeilen in einer Begleitdatei wurden als Einstellung gelesen.** `# Hinweis: Wert = 3` landete als Schlüssel `# Hinweis: Wert` im Profil und wurde beim nächsten Schreiben mit ausgegeben. ART und RawTherapee schreiben selbst keine Kommentare, von Hand nachbearbeitete Profile haben aber welche. Zeilen mit `#` oder `;` werden jetzt übersprungen.
- **Ein Werkzeug, das im einen Keyframe an und im anderen aus war, bekam einen Verlauf, den niemand eingestellt hatte.** Bei ART und RawTherapee blieben die Zahlen eines ausgeschalteten Werkzeugs als Altlast im Profil stehen – irgendein Wert, den der Regler zuletzt hatte. Die Überblendung rechnete darauf zu und ließ das Werkzeug dabei eingeschaltet: Stand im ersten Keyframe Schärfe 200 und im zweiten, ausgeschaltet, noch 900, dann wurde die Serie bis kurz vor den zweiten Keyframe immer schärfer – und im Keyframe selbst war die Schärfe schlagartig weg. Gemeldet wurde nichts, denn `Enabled` war von der Prüfung auf harte Wechsel ausgenommen. Jetzt kommt eine solche Sektion vollständig vom näheren Keyframe und wird in der Warnung aufgeführt. Steht im ausgeschalteten Keyframe dagegen die Nullstellung des Werkzeugs – der Normalfall, wenn der zweite Keyframe die Einstellung einfach nicht anfasst –, ändert sich nichts: „aus“ ist dort dasselbe wie „wirkungslos“, die Überblendung läuft sauber darauf zu, und es gibt nichts zu melden. Von Sektionen, deren Nullstellung Purelapse nicht kennt, bleibt die Finger weg; lieber keine Meldung als eine falsche. Darktable verhielt sich hier schon immer richtig und meldete den Wechsel.
- **Die Lichter-Rekonstruktion war auch im englischen Programm deutsch beschriftet.** Die Auswahlliste im Keyframe-Fenster wird beim Aufbauen übersetzt und nicht nachträglich aus der Textetabelle – „Farbe“, „Ausgewogen“ und „Farbfortsetzung“ standen deshalb samt ihrer Erklärungen unübersetzt da. Die Verfahren tragen ihre englische Fassung jetzt in der Tabelle selbst; eine Prüfung hält fest, dass keines ohne sie bleibt.
- **Die Profilprüfung warnte für jedes Bild vor einem Fehler, den es nicht gab.** Sie vergleicht jedes geschriebene Profil mit einer Vorlage aus ART bzw. RawTherapee und unterschied dabei Ganzzahl und Kommazahl. ART schreibt einen Grünabgleich von 1,0 als `1`; sobald er zwischen zwei Keyframes verschieden war oder am Regler stand, schrieb Purelapse ihn als `1.0250` – und die Prüfung meldete „ist 'kommazahl' statt 'ganzzahl'“, für jedes einzelne Bild der Serie, zusammen mit dem Satz, die Engine verwerfe solche Profile stillschweigend. Beides war falsch: Beide Programme lesen den Wert über dieselbe Funktion. Purelapse schreibt eine Kommazahl ohnehin nur dort, wo eine hingehört – die Interpolation behält die Art bei, und von den Schnelleinstellungen hat nur der Grünabgleich Nachkommastellen. Zahl bleibt jetzt Zahl; was wirklich schiefgehen kann, wird weiter gemeldet: Text, wo eine Zahl stehen müsste, und Listen mit verschieden vielen Einträgen.
- **Leere Kacheln in der Bildleiste, die sich nur durch Breiterziehen beheben ließen.** Seit 2.50.0-beta bekommt nur das Sichtfenster ein neu skaliertes Bild; was übersprungen wurde, holt `_kachel_fenster` beim Rollen nach. Drei Lücken darin ließen Kacheln leer stehen: Beim Freigeben eines Bildes blieb in der Buchführung „fertig in dieser Breite" stehen, sodass die Kachel beim Zurückrollen nicht neu gezeichnet wurde. Beim Verbreitern wurde das Sichtfenster abgefragt, bevor die Kacheln neu angeordnet waren – bei geänderter Spaltenzahl bekamen damit die falschen ein Bild. Und gemeldet wurde nur der senkrechte Rollbalken. Jetzt gilt zusätzlich: Was sichtbar ist, ein Bild hat und trotzdem keines zeigt, wird nachgezeichnet – unabhängig davon, was in der Buchführung steht.

### Intern
- **Drei darktable-Module mehr, die weich überblenden.** `colorequal` (Farb-Equalizer), `agx` und `vignette` hatten kein Layout und galten damit als Schalter: Unterschiede zwischen zwei Keyframes wechselten in der Mitte hart. Alle drei sind Werkzeuge, an denen man zwischen zwei Keyframes dreht. Die Layouts stammen aus den `params`-Strukturen im Quelltext; `agx` ist zusätzlich in Version 8 erfasst (Anhang `target_white_from_output` und `hdr_purity`, beides mit den Werten, die darktable selbst beim Laden setzt). Bei der Vignette steckt die Falle in `center`: Das ist ein `dt_iop_vector_2d_t`, also **zwei** `float` und nicht einer – eine eigene Prüfung hält das fest. Kurvenmodule (Gradationskurve, RGB-Kurve, Basiskurve, Farbzonen) bleiben bewusst draußen: Ihre Parameter sind Stützstellenfelder mit einer Anzahl daneben, und die ließe sich nicht mitüberblenden. Gegen darktable 5.6.0 stimmen jetzt **50** Module nach Feldzahl, Namen und Reihenfolge.
- **Darktable-Modulversionen über 5.6.0 hinaus.** Purelapse liest den Modulstapel eines Keyframes anhand einer Tabelle der Parameter-Layouts; kennt es eine Modulversion nicht, gilt das Modul als Schalter und kommt hart vom näheren Keyframe – lautlos. Ein Abgleich gegen darktables Quelltext zeigt: Für 5.6.0 stimmen alle 47 erfassten Module nach Feldzahl, Namen und Reihenfolge, aber im Entwicklungsstand danach haben vier davon die Version gewechselt. Aufgenommen sind jetzt `temperature` 5 (dazu `late_correction`) – das ist der Weißabgleich, also der sichtbarste Fall –, `channelmixerrgb` 4 (`checker_box_set`, `checker_box[8]`), `sigmoid` 4 (`white_target_from_output`) und `highlights` 5 (ohne `blendL` und `blendC`). Hochgestuft werden darf nur, wo darktable selbst lediglich ein Feld anhängt und auf einen festen Wert setzt: `sigmoid` 3→4 und `channelmixerrgb` 3→4. `temperature` 4→5 nummeriert `preset` um und `highlights` 4→5 lässt Felder weg – dort bleibt es beim gemeldeten harten Wechsel, denn ein falsch gepacktes Modul wäre schlimmer. Betroffen sind nur Keyframes aus verschiedenen darktable-Versionen; innerhalb einer Version überblendet jetzt alles weich.
- `test_keyframe.py` (705 Prüfungen) prüft den Schalter zwischen zwei Keyframes in allen vier Lagen: Altlast springt und wird gemeldet, Nullstellung überblendet weiter und wird nicht gemeldet, eine unbekannte Sektion bleibt unangetastet, und die Belichtung – die gehört dem Deflicker – zählt nie als harter Wechsel.
- `test_dt5.py` (52 Prüfungen) prüft die vier neuen Modulversionen nach Feldzahl, dass der Weißabgleich in Version 5 weich überblendet und `late_correction` als Schalter gemeldet wird, und dass genau die beiden erlaubten Hochstufungen gehen und die beiden unzulässigen nicht. Die Prüfdaten baut sie aus dem Layout selbst, damit sie nicht an einer von Hand getippten `struct`-Zeile scheitert.
- `test_codec.py` (662 Prüfungen) prüft die Ausweichkette jedes Hardware-Codecs: kein Codec weicht auf sich selbst aus, am Ende steht immer eine CPU-Fassung, und bei QuickSync steht VAAPI derselben Codec-Familie davor. Dazu die Worterkennung für die fehlende QuickSync-Laufzeit samt Gegenproben, die nicht anspringen dürfen, die Sortierung der Render-Knoten nach Nummer und die Zugriffsrechte: ein gesperrter Knoten wird einem zugänglichen nachgestellt, ohne zugänglichen bleibt es beim passenden, und ohne passende Karte sind die Rechte nicht die Ursache. Dazu die Treibersuche an nachgebauten Verzeichnissen (vorhanden, fehlend, unbekannte Karte, `LIBVA_DRIVERS_PATH` zuerst), die Erkennung der Distribution aus fünf `os-release`-Beispielen samt Rückfall auf gar keine Behauptung, und dass für keine Distribution außer Debian und Arch ein Paketname geraten wird.
- `test_automatik.py` (77 Prüfungen) prüft das Lösen des Weißabgleichs: Lesen aus beiden Einstellungen („Kamera“ und die Automatik der Engine), Festschreiben in ART und RawTherapee mit ihren verschiedenen Schlüsselwörtern, dass die Temperatur dabei unverändert bleibt, dass ein zweiter Aufruf nichts mehr tut, dass ein unlesbarer oder fehlender Wert nichts behauptet, dass Darktable und RapidRAW außen vor bleiben, und dass der Schritt im Ablauf vor dem Lesen der Keyframe-Profile steht.
- Neue Prüfreihe `test_appstream.py` (120 Prüfungen) hält die AppStream-Datei und die Startdatei zusammen: Pflichtangaben, Kennung passend zur Domain, einzeilige Zusammenfassung ohne Schlusspunkt und ohne führenden Artikel, in der Beschreibung nur die erlaubten Elemente und zu jedem englischen Absatz die deutsche Fassung, Bildschirmfotos als PNG oder JPEG über https mit genau einem `default`, Versionsnummern ohne Anhängsel und nach Datum sortiert, die neueste passend zu `VERSION`, `launchable` passend zum Dateinamen, `Icon=` ohne Pfad und mit vorhandener Datei, und dieselben Rubriken in beiden Dateien. Dazu, dass `innen.sh` beide ins AppImage legt und die alte Startdatei nicht mehr nimmt.
- Neue Prüfreihe `test_c2pa.py` (52 Prüfungen): WebP, JPEG und MP4 je mit eingebautem Nachweis, danach der Nachweis weg und die Datei Byte für Byte wie vorher bzw. beim MP4 gleich lang mit unverändertem Videostrom; der Kasten auch mitten in der Datei gefunden; ohne `--raeumen` wird nichts geschrieben; Unterordner; ein fehlender Ort lässt den Aufruf nicht scheitern; abgeschnittene und leere Dateien bleiben unangetastet; PNG mit eigener Abschnitts-Prüfsumme und SVG mit Namensraum, Attribut und ganzem Element (danach muss das XML noch parsen); und dass `hochladen.sh` das Werkzeug vor `git add` aufruft.
- `test_windows.py` (657 Prüfungen) sieht jetzt auch die Prüfreihen selbst durch. Die Läufe auf GitHub laufen unter `windows-latest`, und ein POSIX-eigener Aufruf wie `os.geteuid()` bricht dort mit `AttributeError` ab — bemerkt erst nach dem Hochladen. Geprüft wird auf `geteuid`, `getuid`, `getgid`, `chown`, `getppid`, `uname`, `fork`, `setuid`, `SIGKILL` und die Module `pwd`, `grp`, `fcntl`, `termios` und `resource`. Ein ausdrücklicher Windows-Vorbehalt in derselben Zeile entschuldigt den Aufruf, denn `if WINDOWS or os.geteuid() == 0` wertet den zweiten Teil dort nie aus. Die Muster werden aus Einzelteilen zusammengesetzt, sonst fiele die Prüfung über ihre eigene Tabelle.
- Zwei Prüfreihen, die auf dem Prüfserver umfielen, hier aber nicht: `test_codec.py` erwartete von `treiber_diagnose()` auch unter Windows einen Satz über fehlende VA-API-Treiber — dort gibt es weder VA-API noch Render-Knoten, und die Funktion hält deshalb von vornherein den Mund. Jetzt prüft die Reihe je nach System das Richtige. Und in `test_pause.py` war der Abstand zum Zeitlimit zu knapp: Gezählt wurden rund 5,5 Sekunden bei 6 erlaubten, also eine halbe Sekunde Luft; auf einem ausgelasteten Läufer von GitHub reichte das nicht. Die nachgebaute Engine schläft jetzt 3 statt 5,5 Sekunden, der Abstand ist damit 3 Sekunden statt einer halben — und die Reihe läuft nebenbei schneller.
- `test_englisch_oberflaeche.py` (68 Prüfungen) prüft, dass jeder Listeneintrag mit „(empfohlen)“ seine englische Fassung mit „(recommended)“ hat, und dass die Voreinstellung der Nachkalibrierung zur Empfehlung passt.
- `test_lichter.py` (310 Prüfungen) prüft, dass jedes Verfahren der Lichter-Rekonstruktion Name und Erklärung auch auf Englisch führt.

## [2.50.0-beta] – 2026-12-04

### Neu
- **Das Fenster kommt so wieder, wie es beendet wurde.** Größe, Platz auf dem Bildschirm, beide Teiler und der Zustand des Protokolls werden beim Beenden festgehalten und beim nächsten Start wiederhergestellt. Gemerkt wird dabei die Größe im nicht maximierten Zustand – ein maximiertes Fenster meldet die Maße des Bildschirms, und beim nächsten Verkleinern wäre es wieder bildschirmgroß; ob es maximiert war, steht als eigener Schalter daneben. Übernommen wird nur, was auf einen angeschlossenen Bildschirm passt und dessen Titelleiste erreichbar bleibt: Nach dem Abziehen eines zweiten Monitors stünde das Fenster sonst unsichtbar im Nichts und wäre mit der Maus nicht mehr zu holen.
- **Der untere Bereich lässt sich in der Höhe ziehen.** Zwischen der Arbeitsfläche und dem Block aus Aktionen, Status und Protokoll liegt jetzt ein Griff. Das Protokoll bekam bisher immer genau die Höhe der Statuskarte daneben – für eine lange Fehlermeldung zu wenig, und mehr ging nicht. Gezogen werden kann, solange das Protokoll offen ist; ist es zu, bleibt die Höhe fest, damit kein leerer Streifen entsteht. Die Statuskarte behält dabei ihre Höhe, der gewonnene Platz gehört dem Protokoll. Zusammendrücken lässt sich nichts: Die Untergrenze hängt an den Karten selbst und wird beim Start, nach jedem neuen Text und mit jedem Stand des Ablaufs nachgemessen – vor dem Messen jeweils zurückgesetzt, damit sie nicht mit jedem Aufruf wächst. Ohne das drückte der Teiler die Zeilen zusammen, bis die Knopfreihe an der Unterkante klebte und die Phasenkästen zu einem blauen Streifen zusammenfielen.
- **Aufgeräumte Aktionsleiste.** Über den Knöpfen standen zehn gleich laute Angaben in zwei Zeilen hintereinander; das Wichtigste – was kommt heraus – ging darin unter. Jetzt steht dort eine Kopfzeile („1007 Bilder → 34 s Video“), daneben Auflösung, Bildrate und Engine, und eine Zeile tiefer, gedämpft und kleiner, der technische Rest. Leere Zeilen blenden sich aus, damit die Knopfreihe nicht je nach Arbeitsschritt auf und ab rutscht. Überschrift und Unterzeile laufen über die ganze Breite durch: Qt schätzt bei umbrechenden Zeilen die Breite und brach den Satz mitten im Fenster um, obwohl rechts die halbe Leiste frei war.
- **Knopfreihe nach Gebrauch sortiert.** „Ordner öffnen“ wird oft gebraucht und ging in der Reihe gleich aussehender Knöpfe unter – er trägt jetzt Rahmen und Schrift in der Akzentfarbe, ohne dem Hauptknopf Konkurrenz zu machen. „Warteschlange…“ ist zu „Weitere“ gewandert, wo schon Rohfassung und Vergleich liegen; „+ Warteschlange“ bleibt in der Reihe. „Abbrechen“ erscheint nur noch, solange etwas läuft – ein dauerhaft ausgegrauter Knopf nahm Platz und sagte nichts.
- **Die Kurven sind lesbarer gezeichnet.** Unter der Messkurve liegt dieselbe Kurve noch einmal, breit und durchscheinend: Das Flackern wird zur Wolke, deren Dicke man auf einen Blick sieht, und die Messlinie selbst ist dünn und zurückgenommen. Unter der Zielkurve liegt derselbe Verlauf als weicher Schein, damit sie sich aus der Wolke heraushebt, ohne dicker zu sein. Das Gitter ist blasser, die Keyframe-Marke durchscheinend mit einem Plättchen hinter dem Stern.
- **Weißabgleich in den Schnelleinstellungen von RapidRAW.** „Keyframe einstellen…“ hatte bei RapidRAW keinen Weißabgleich: Purelapse bot dort nur eine Farbtemperatur in Kelvin an, und die kennt RapidRAW im Profil nicht. RapidRAW regelt relativ zum Wert der Kamera – eine Einheit verschiebt den Weißabgleich um 1,5 Mired. Genau diese beiden Regler gibt es jetzt: **Farbtemperatur (relativ)** und **Tönung Grün/Magenta**, je −100 bis +100 wie in RapidRAW selbst. Sie wirken unabhängig davon, ob RapidRAW auf Kelvin- oder auf Relativ-Ansicht steht, und weil es einfache Zahlen sind, überblendet die Keyframe-Interpolation sie weich auf alle Bilder dazwischen. Die Vorschau im Dialog rechnet den Regler auf die Temperatur um, die die Kamera eingestellt hatte; in die `.rrdata` geht unverändert RapidRAWs eigener Wert. Das Kelvin-Feld der Datei bleibt außen vor: RapidRAW füllt es nur in seiner Kelvin-Ansicht, es hängt also an einer Einstellung des Programms und lässt sich zwischen zwei Keyframes nicht überblenden.

### Behoben
- **Nach einem Lauf arbeitete die Oberfläche mit der Engine des Auftrags weiter.** Die Engine gilt im ganzen Programm, und der Arbeitsfaden stellt sie auf die seines Auftrags ein – legte sie aber nie zurück. Danach suchte die Oberfläche die Profile der falschen Engine: Bei RapidRAW stehen die Keyframe-Sterne in der `.rrdata`, mit ART wird daneben eine `.arp` erwartet – **die in RapidRAW gesetzten 5 Sterne tauchten in der Bildleiste nicht auf**, obwohl das Profil erkannt wurde, und oben rechts stand die falsche Engine. Der Faden legt die Engine jetzt zurück, auch wenn der Auftrag mit einem Fehler endet; nach jedem Lauf zieht die Oberfläche sie zusätzlich aus dem Menü nach und liest die Sterne neu. Ein Auftrag ohne Engine-Angabe – etwa ein alter Eintrag der Warteschlange – fällt außerdem nicht mehr auf ART zurück, sondern bleibt bei der eingestellten Engine.
- **Das Schild oben rechts zeigte die alte Engine.** Beim Umstellen im Menü wurde es nicht nachgezogen; das geschah bisher nebenbei beim Einfärben der Oberfläche, und seit die Oberfläche beim Schrittwechsel nicht mehr neu eingefärbt wird (siehe unten), blieb dort tagelang die alte Engine stehen.
- **Einfrieren beim Zoomen in der Vorschau.** Das Bild neu zu zeichnen ändert die Größe der inneren Fläche, davon hängt ab, ob Rollbalken erscheinen, und deren Erscheinen ändert wiederum die Größe des Sichtfensters – also die Grundlage dieser Rechnung. An einer Stelle, an der ein Rollbalken gerade eben passt, schaukelte sich das endlos auf, und das Fenster stand. Das Zeichnen läuft jetzt nie verschachtelt. Beim Hineinzoomen wird außerdem nicht mehr geglättet: Das kostete bei achtfacher Vergrößerung eines 1100 Pixel breiten Vorschaubildes 20 Millionen Bildpunkte je Zoomschritt – und verwischte genau das, was man sehen will, die einzelnen Bildpunkte.

### Schneller
- **Ein Klick auf einen Keyframe-Stern las bisher jede Begleitdatei der Serie neu.** Die Frage „ist das ein Keyframe?“ stellt Purelapse nach jeder Änderung einmal je Bild – bei 1554 Bildern waren das ebenso viele Dateien öffnen, lesen und auswerten, und die Oberfläche stand so lange. Die Antwort wird jetzt gemerkt, solange die beteiligten Dateien unverändert sind; erkannt wird das an Zeit und Größe, ein `stat` je Datei statt Lesen und Auswerten. Ändert eine Datei sich – auch von außen durch die Engine –, wird sie neu gelesen.
- **Das Aufräumen stockte alle zwei Sekunden.** Der Zeitgeber aus 2.49.0-beta räumte jedes Mal vollständig auf, und ein vollständiger Durchgang geht durch jedes Objekt im Programm: bei einer langen Serie gemessene 173 ms. Jetzt läuft alle zwei Sekunden nur die jüngste Generation (praktisch kostenlos, holt das meiste weg) und einmal je Minute alles.
- **Der Wechsel zwischen den Arbeitsschritten war zäh und kostet jetzt nichts mehr.** Bisher tauchte jeder Schritt die ganze Oberfläche in seine Farbe – dafür musste das Stilblatt der Anwendung neu gesetzt werden, und das färbt jedes einzelne Bedienelement neu ein, auch jede Kachel der Bildleiste; bei tausend Kacheln dauerte das sekundenlang. Die Bedienelemente bleiben jetzt neutral; die Farbe des Schritts tragen die Registerkarten oben und die Farbspur links, und beide zeichnet Purelapse selbst. Auch das Einfärben selbst ist billiger geworden: Die Kacheln tragen kein eigenes Stilblatt mehr, sondern zwei Eigenschaften (`kf`, `sel`), deren Farben einmal im Stilblatt der Anwendung stehen – tausend eigene Stilblätter musste Qt bisher bei jeder Änderung einzeln neu aufbauen. Das Stilblatt der Bildleiste hängt gar nicht am Schritt und wird nur noch gesetzt, wenn es sich wirklich ändert; während es wirkt, ruht das Zeichnen der Bildleiste. Ein Schrittwechsel ist damit nur noch ein Neuzeichnen von zwei Flächen, und das Stilblatt der Anwendung wird nur noch beim Wechsel des Farbschemas (hell/dunkel) gesetzt.
- **Beim Verbreitern der Bildleiste wurde jedes Vorschaubild neu skaliert**, auch die tausend, die gerade nicht zu sehen sind. Jetzt bekommen nur die Kacheln im Sichtfenster gleich ein neues Bild, die übrigen nur ihre Maße; nachgeholt wird beim Hineinrollen. Dasselbe gilt für die Rückkehr vom Engine- zum Kamerabild.

### Intern
- Neue Prüfreihe `test_flott.py` (18 Prüfungen): das Gedächtnis für Keyframe-Sterne (merken, bei Änderung neu lesen, neue Begleitdatei bemerken, 1000 Fragen unter einer Sekunde) und die beiden anderen Stellen.
- `test_oberflaeche.py` (283 Prüfungen) prüft, dass das Schild oben rechts dem Menü folgt, und den neuen Aufbau: zwei Teile im senkrechten Teiler, die Aktionsleiste im unteren Teil, die Höhe nur bei offenem Protokoll frei, die drei Zeilen der Zusammenfassung samt `zusammenfassung()`, der hervorgehobene Ordner-Knopf im Stilblatt, „Abbrechen“ unsichtbar im Ruhezustand, „Warteschlange…“ als Menüeintrag, dass Band und Schein vor ihren Kurven gezeichnet werden, und den gemerkten Fensterstand: dass alle acht Angaben festgehalten werden, eine gemerkte Größe wieder ankommt, das Protokoll so wiederkommt wie es war, und dass eine unsinnig kleine Größe nicht übernommen wird.
- Der Prüfstand merkt sich jetzt Name und Höhengrenze eines Bedienelements, zählt die Teile eines Teilers und gibt in Layouts die Elternschaft weiter – ohne das ließ sich nicht prüfen, in welchem Teil der Oberfläche etwas sitzt.
- `test_rapidraw.py` (123 Prüfungen) prüft den neuen Weißabgleich: dass die beiden relativen Regler erscheinen und der Kelvin-Regler nicht, dass sie ungesperrt sind, als ganze Zahlen in die `.rrdata` gehen, wieder gelesen werden, zwischen zwei Keyframes weich überblenden und die Vorschau in die richtige Richtung färbt (positiv wärmer, Tönung positiv magenta).
- `test_ablauf.py` (231 Prüfungen) prüft, dass ein Auftrag die Engine zurücklegt – auch ohne eigene Angabe und auch nach einem Fehler.
- `test_zoom.py` prüft, dass sich das Zeichnen gegen den eigenen Wiedereintritt schützt und beim Hineinzoomen nicht glättet.
- Der Prüfstand löscht die gemerkten Start- und Endbilder vor jedem Lauf. Purelapse hält sie je Ordner in der Konfiguration fest; setzte eine Prüfung einen Bereich, fand ihn der nächste Lauf im selben Prüfordner wieder vor und arbeitete nur noch mit einem Teil der Bilder – `test_referenz.py` schlug dann fehl, obwohl am Programm nichts fehlte.

## [2.49.0-beta] – 2026-12-03

### Neu
- **Video fürs Telefon.** Ein Schalter bei den Videoeinstellungen legt neben das fertige Video eine zweite, kleine Fassung mit `_Telefon` im Namen: gleiche Länge, gleicher Bildausschnitt, aber höchstens 1080p, 30 Bilder je Sekunde und H.264 (High, `yuv420p`, `+faststart`). Das spielt jedes Telefon ab, und Dienste wie WhatsApp rechnen am wenigsten daran herum – aus 1,3 GB werden meist 80 bis 200 MB. Das Hauptvideo bleibt unverändert; umgewandelt wird erst, wenn es fertig ist, und zwar das fertige Video, nicht noch einmal die Bilder. Eine niedrigere Bildrate bleibt, wie sie ist; kleiner als 1080p wird nicht hochgerechnet. Scheitert die Umwandlung, steht das im Protokoll, und der Lauf gilt trotzdem als gelungen.

### Behoben
- **Absturz beim Einlesen, sobald der Zwischenspeicher gefüllt war.** Beim zweiten Öffnen desselben Ordners beendete sich Purelapse ohne jede Meldung („Speicherzugriffsfehler“). Ursache war das Zusammenspiel zweier Dinge: Qt-Bedienelemente dürfen nur im Hauptfaden sterben, und Pythons zyklischer Mülleinsammler springt dort an, wo gerade viel entsteht – beim Lesen aus dem Zwischenspeicher also mitten im Hintergrundlauf der Bildleiste. Löste er dort einen Ring auf, in dem ein Fenster hing (Dialoge bilden über ihre Lambdas solche Ringe), lief dessen Qt-Destruktor im falschen Faden. Danach stand in Qts Widget-Liste ein Zeiger ins Leere, und das nächste Anwenden des Stilblatts griff daneben. Purelapse schaltet das automatische Einsammeln jetzt ab und räumt stattdessen alle zwei Sekunden im Hauptfaden auf; alles ohne Ring verschwindet unverändert sofort, der Speicherverbrauch bleibt gleich.
- **Der Zwischenspeicher kann keinen Absturz mehr auslösen.** Drei Absicherungen: Jedes Bild wird vor dem Weg zu Qt auf Form, Typ, Länge und zusammenhängenden Speicher geprüft – Qt liest die Bytes eines Arrays unmittelbar, und stimmt die Länge nicht, liest es darüber hinaus. Die Verbindung des Fensters legt nichts mehr an und ändert nichts mehr (`PRAGMA query_only`), statt gleichzeitig mit dem Hintergrundlauf am Aufbau derselben Datei zu arbeiten. Und der Aufbau der Tabelle hat eine neue Kennziffer, so dass alle bisherigen Dateien einmal verworfen und neu aufgebaut werden.
- **Fertige Kacheln werden nicht mehr verschachtelt gebaut.** Sie kommen in eine Warteschlange und entstehen aus einem Zeitgeber heraus. Eingereihte Signale arbeitet Qt sonst auch mitten in anderen Arbeiten ab – etwa während das Stilblatt angewendet wird –, und dann entstünden neue Bedienelemente, während Qt seine eigene Widget-Liste durchläuft.

### Intern
- **Neues Skript `veroeffentlichen.sh`**: der ganze Weg eines Releases in einem Lauf – Vorprüfung (Zweig, `gh`-Anmeldung, Versionsnummer, Release-Text, CHANGELOG-Abschnitt, Tag noch frei), Prüfungen und Hochladen über `hochladen.sh`, Warten auf die Prüfung bei GitHub für genau diesen Commit (Linux und Windows), AppImage bauen, Release anlegen und das AppImage anhängen, Warten auf die Windows-`.exe`. Jeder Schritt bricht mit Begründung und Hinweis ab; bei roter Prüfung nennt es den Ablauf, verlinkt ihn und zeigt die letzten Zeilen des fehlgeschlagenen Protokolls, bevor irgendetwas veröffentlicht wird. `--trocken` prüft alles durch, ohne etwas zu tun. `hochladen.sh` lässt seine Anleitung zum Weitermachen weg, wenn es von dort aufgerufen wird.
- Neue Prüfreihe `test_telefon.py` (30 Prüfungen): Schalter, Übersetzung, Erklärung, Sichtbarkeit; der FFmpeg-Befehl (nur verkleinern, langsamere Bildrate bleibt, Abbruch beendet auch diesen Lauf, Meldungen in eine Datei statt in eine Pipe); beide Ausgänge im Programm; und eine echte Umwandlung von 2160p/120 fps nach 1080p/30 fps samt kaputter und fehlender Quelldatei.
- `test_codec.py` vergleicht die Versionsnummer jetzt mit der obersten Überschrift im CHANGELOG, statt sie als festen Text zu erwarten. Die musste bisher bei jeder Version von Hand mitgeändert werden – einmal vergessen, und die Prüfung auf GitHub wurde rot, obwohl am Programm nichts fehlte. Steht oben „Unveröffentlicht“, gilt die Version darunter.
- `test_vorschau.py` (41 Prüfungen) prüft jetzt auch das Aufräumen im Hauptfaden (`gc.disable` plus Zeitgeber, eingeschaltet beim Aufbau des Fensters und nicht in einem `try`), die Prüfung jedes Bildes vor dem Weg zu Qt (zweidimensional, vier Kanäle, falscher Typ, leer, nicht zusammenhängend) und die Warteschlange der Kacheln.
- Im Prüfstand bleibt das automatische Einsammeln an: Dort läuft keine Ereignisschleife, der Zeitgeber käme also nie wieder dran, und die Ringe häuften sich bis zum Ende des Laufs an – auf den Windows-Läufern von GitHub genug, um den Lauf zum Stillstand zu bringen. Erkannt wird das an `QtCore.PRUEFSTAND`, das nur der Nachbau setzt.
- Die Umwandlung fürs Telefon ruft FFmpeg mit `-nostdin` und ohne Eingabekanal auf, damit es unter keinen Umständen auf eine Eingabe warten kann.
- Umgebungsvariable `PURELAPSE_OHNE_ZWISCHENSPEICHER=1`: Purelapse übergeht den Zwischenspeicher der Bildleiste dann vollständig und liest die Bilder jedes Mal neu – gedacht als Notausgang, falls sich der Zwischenspeicher je verdächtigen lässt.

## [2.48.0-beta] – 2026-12-02

### Neu
- **Die Reihenfolge richtet sich nach der Aufnahmezeit.** Bisher nahm Purelapse die Bilder so, wie sie im Ordner stehen – nach Namen. Dateinamen tragen aber oft nur die Uhrzeit (`08-24-45.jpg`); liegen dann mehrere Tage in einem Ordner, reiht die alphabetische Ordnung sie nach Tageszeit auf, und das Video springt zwischen den Tagen hin und her. Purelapse vergleicht jetzt beim Einlesen beide Reihenfolgen und nimmt die Aufnahmezeit, wenn sie eine andere ergibt; im Protokoll steht, dass und warum umgestellt wurde. Umgestellt wird nur, wenn jedes Bild eine eigene Aufnahmezeit hat: Fehlt sie auch nur bei einem, oder teilen sich zwei Bilder dieselbe Sekunde (zwei Kameras, die nebeneinander in zwei Ordner aufnehmen), bleibt alles so, wie es im Ordner steht. Bildleiste, Kurven, Keyframe-Sterne und Bildabstände wandern mit.
- **Unterordner einbeziehen.** Neuer Schalter „Unterordner“ neben dem Ordnerfeld: Purelapse sucht die Bilder dann auch in den Unterordnern – für einen Zeitraffer, der über mehrere Ordner der Kamera verteilt liegt (100, 101, 102 …). Die Bilder laufen in der Reihenfolge der Ordner und darin nach Namen.
  - Was Purelapse selbst angelegt hat (der Purelapse-Ordner mit Videos und entwickelten Bildern) bleibt außen vor, ebenso versteckte Ordner und `__MACOSX`. Die eigenen Zwischenbilder kommen also nicht als neue Bilder zurück.
  - Begleitdateien bleiben bei ihren Bildern in den Unterordnern; Videos, Messwerte und Zwischenbilder liegen wie gewohnt im gewählten Ordner.
  - **Gleiche Dateinamen sind kein Hindernis.** Kameras nummerieren in jedem Ordner von vorne, zwei `DSC_0001.NEF` sind also die Regel. Purelapse spricht jedes Bild deshalb nicht mehr über seinen Dateinamen an, sondern über den Weg ab dem gewählten Ordner („100/DSC_0001“) – Begleitdatei, Zwischenbild, Kachel, Keyframe, Nacht, Star Trails, Basiswert und Nachkalibrierung inbegriffen. Jeder Unterordner wird außerdem in einen eigenen Ordner unter `Deflickered_JPG` entwickelt, weil die Engines ihr Ergebnis nach dem Dateinamen der Vorlage benennen. Liegen alle Bilder in einem Ordner, ändert sich nichts: die Kennung ist dann der Dateiname wie bisher.
  - **Ausnahme Lightroom:** Es exportiert alle Bilder in einen Ordner und benennt sie nach dem Dateinamen. Kommen Namen mehrfach vor, zeigt die Oberfläche ein rotes Schild „⚠ n Dateinamen mehrfach – mit Lightroom nicht möglich“ (Beispiel und Ordner im Hover), und ein Durchgang bricht mit derselben Erklärung ab, bevor etwas geschrieben wird. Mit ART, RawTherapee, darktable und RapidRAW läuft es.
  - Der Fortschritt läuft über alle Unterordner hinweg, nicht je Ordner von vorne; im Protokoll steht, wie viele Unterordner entwickelt werden.
  - Der Schalter wird je Ordner gemerkt, gilt auch für die Warteschlange, und lässt sich während eines Laufs nicht umlegen. Hover-Text auf Deutsch und Englisch.
  - **Hinweis, wenn im gewählten Ordner selbst keine Bilder liegen:** Die Ordnerwahl und die Zeile unter dem Pfad sagen dann „Keine Bilder in diesem Ordner – aber 40.231 in den Unterordnern“ und heben den Schalter hervor, statt den Ordner leer aussehen zu lassen.
- **Die Nacht wird nicht mehr gemessen und nicht mehr entwickelt.** Bisher lief bei „Nacht entfernen“ die ganze Serie durch Messung und Engine, obwohl der größte Teil davon gar nicht ins Video kam – bei einer durchlaufenden Nacht ist das der Löwenanteil der Arbeit. Jetzt bleibt der Kern jeder Nachtstrecke außen vor; nur ein Saum von 12 Bildern an jedem Rand läuft mit, damit die geglättete Zielkurve in der Dämmerung weiter an ihren Nachbarn hängt und am Schnitt nicht abknickt. Keyframes mitten in der Nacht bleiben immer drin. Gilt für Pass 1, Pass 2, den JPG-Ablauf und Lightroom; das Protokoll sagt, wie viele Bilder ausgelassen werden. Wer die Nacht doch vermessen haben will, schaltet „Nacht entfernen“ aus oder setzt Start- und Endbild.
- **Zwischenspeicher für die Bildleiste.** Beim ersten Einlesen merkt sich Purelapse zu jedem Bild das kleine Vorschaubild (128 × 85, verlustfrei), seine Messwerte und die Aufnahmedaten. Wird derselbe Ordner wieder geöffnet, werden die RAW-Dateien nicht noch einmal angefasst – aus Minuten werden Sekunden. Ein Eintrag gilt, solange Größe und Zeitstempel des Bildes passen; geänderte oder neue Bilder werden einzeln nachgelesen, gelöschte fliegen raus. Ein anderer Messbereich braucht ebenfalls kein neues Lesen: die Werte werden aus dem gemerkten Bild neu gerechnet.
  - Der Zwischenspeicher liegt nicht beim Bilderordner, sondern im Cache von Purelapse (`~/.cache/purelapse/vorschau`, unter Windows in `%LOCALAPPDATA%`): beim bloßen Ansehen entsteht kein Ordner neben den Bildern, und auch Bilder auf einer schreibgeschützten Speicherkarte lassen sich merken. Gemerkt bleiben die zuletzt benutzten 60 Ordner; löschen darf man die Dateien jederzeit.
- **Neuer Look für den Arbeitsablauf** – nur das Erscheinungsbild, die Bedienung bleibt gleich.
  - **Schrittfarben aus dem Logo.** Die vier Schritte tragen jetzt Farben vom Verlauf des Logos: Bilder laden Violett, Helligkeit glätten Orchidee, Keyframes Rosa, Video rendern Orange (vorher Blau, Türkis, Gold, Violett). Gerechnet in OKLCH: der Farbton wandert von Violett über Magenta nach Orange, die Helligkeit steigt von Schritt zu Schritt – so ist die Reihenfolge auch bei Farbsehschwäche erkennbar. Im hellen Farbschema dieselben Farbtöne dunkler. Alle Farben halten die Kontraste für Schrift und Flächen ein.
  - **Warnung jetzt Gelb, Fehler etwas röter.** Orange ist die Farbe von „Video rendern“; damit eine Warnung nicht wie ein Schritt aussieht, ist sie von Orange nach Gelb gewandert. Der Fehler ist roter geworden, damit er sich vom Rosa der Keyframes abhebt. Grün bleibt „in Ordnung“.
  - **Farbspur am linken Fensterrand** über die ganze Höhe: der Arbeitsablauf von oben nach unten in den Schrittfarben – zusammen ergibt sie den Verlauf des Logos. Erledigte Schritte deutlich, offene nur angedeutet; der aktuelle in voller Farbe, etwas länger und doppelt so breit (10 statt 5 px), oben und unten in einem weichen Schwung auf die Breite der Nachbarn verjüngt; bei JPG drei Abschnitte. Ein Klick auf einen Abschnitt wechselt den Schritt, der Hover-Text zeigt den Stand aller Schritte.
  - **Die Schrittleiste als Registerkarte**: Die Linie unter der Leiste läuft durch die ganze Breite und steigt am aktuellen Schritt im selben weichen Schwung auf wie die Farbspur am linken Rand – sie führt über die Beschriftung hinweg und fällt rechts wieder zurück, so dass der Schritt oben eingeschlossen ist wie die Lasche einer Registerkarte. Linie und Lasche tragen die Farbe des Schritts, die Fläche darin ist leicht getönt; die übrigen Schritte stehen ohne Rahmen auf der Linie.
  - **Runde Marken in der Schrittleiste** statt des kleinen grünen Hakens: erledigt ein gefüllter Kreis in der Schrittfarbe mit Haken, der aktuelle Schritt ein Ring mit Nummer in seiner Farbe (der Knopf leicht in der Farbe getönt), offene Schritte ein grauer Ring. Die Beschriftung erledigter Schritte ist nicht mehr grün, sondern normal hell. Zwischen den Schritten färben sich kurze Linien, sobald der Schritt davor erledigt ist (vorher „›“).
  - **Logo oben rechts** neben den Einstellungen, vektoriell gezeichnet und auf jedem Bildschirm scharf. Ein Klick öffnet „Über Purelapse“: Version, Kurzbeschreibung, eingestellte Engine, Links zu Webseite, Anleitung, Versionen und Quelltext, Lizenz sowie die Versionen von Python, Qt, OpenCV und NumPy (hilfreich bei Fehlermeldungen).
  - **Im Logo kreisen die Farben, solange Purelapse arbeitet** – bei Pass 1, Pass 2, Vorschau, Warteschlange und beim Einlesen der Bilder. Das Logo selbst steht still; nur sein Farbverlauf (Violett → Orange) dreht sich um die Mitte. Es läuft weich an, kreist gleichmäßig (eine Runde in 2,4 s) und hält weich an, immer in der Grundstellung mit Violett oben. Beim Einlesen liegt das Logo dabei über dem abgedunkelten Fenster und bleibt hell; in Ruhe wird es mit abgedunkelt wie alles andere.
  - Das Programm hat jetzt auch beim Start aus dem Quelltext ein Fenstersymbol.
- **Masken zwischen Keyframes führen – gerade oder im Bogen** (alle Engines außer Lightroom). Bisher sprangen Masken in der Mitte zwischen zwei Keyframes (RapidRAW, darktable, Polygone in ART) bzw. liefen auf einer Geraden, mit Drehungen notfalls einmal rückwärts herum (RawTherapee, ART). Im Schritt *Keyframes* gibt es jetzt „Masken zwischen Keyframes“:
  - **Gerade führen** (ab 2 Keyframes): von Keyframe zu Keyframe auf einer Geraden – für eine Maske, die gerade durchs Bild zieht.
  - **Im Bogen führen** (ab 3 Keyframes): auf einem glatten Bogen durch alle Keyframes, bei drei Keyframes genau der Kreis durch die drei Lagen, bei mehr eine Kurve aus den Kreisen je dreier aufeinanderfolgender Lagen, ohne Knick und gleich schnell. Für den Sternenhimmel, der sich um den Pol dreht – etwa eine Maske über der Milchstraße. Liegen die drei Lagen auf einer Geraden, wird es eine Gerade.
  - Die Maske läuft durch jeden Keyframe genau dort, wo sie gesetzt wurde; die Keyframes selbst bleiben unberührt. Drehung auf dem kurzen Weg (350° → 10° sind 20°), Größe und weiche Kante gleichmäßig. Ein Pfad dreht sich als Ganzes (Schwerpunkt auf der Bahn, Drehung dazu passend), was sich an seiner Form ändert, geht gleichmäßig über. Bei RapidRAW gehen auch Deckkraft und Regler der Maske weich über.
  - Erkannt wird dieselbe Maske bei RapidRAW und darktable an ihrer Kennung, bei RawTherapee an Nummer, Name und Form des Spots, bei ART an Modul, Platz und Art der Form – deshalb in einem Keyframe anlegen, auf die anderen kopieren und dort verschieben, nicht neu zeichnen. Gerechnet wird in Bildpunkten (aus den relativen Koordinaten über die Bildgröße), damit ein Bogen nicht im Seitenverhältnis verzerrt.
  - Geführt werden:
    - **RapidRAW:** radiale und lineare Masken, Rechtecke und Pfade.
    - **RawTherapee:** die Spots der lokalen Anpassungen und der Verlaufsfilter. Ein Spot kann nur im Bild liegen; führt der Bogen hinaus, bleibt er am Rand.
    - **ART:** die Bereichsmasken aller Module – Rechteck, Verlauf und Polygon (die Polygonknoten stehen als Base64 aus 16-Bit-Zahlen in der Datei; Purelapse liest und schreibt sie so).
    - **darktable:** gezeichnete Formen – Kreis, Ellipse, Verlauf und Pfad (aus `masks_history`, auch komprimiert gespeicherte; es zählt der jüngste Verlaufsschritt einer Form).
  - Pinsel-, KI- und Retusche-Masken bleiben, wie bisher, vom näheren Keyframe. Lightroom: nicht verfügbar.
  - Kommt eine Maske in weniger Keyframes hintereinander vor als nötig, bleibt sie wie ohne Führung; Purelapse sagt es. Eine Zeile unter dem Schalter zeigt nach dem Einlesen jede gefundene Maske mit der Zahl ihrer Keyframes und ob sie geführt wird; das Protokoll von Pass 2 ebenso.
  - **Maskenbahn ansehen…** (Knopf neben der Auswahl): zeigt vor Pass 2, wie die Masken über die Bilder wandern – das Vorschaubild der Kamera, darüber die Bahn (gestrichelt), die Lagen in den Keyframes (Punkte) und der Umriss jeder geführten Maske im gezeigten Bild. Ein Schieberegler spult über alle Bilder; Pfeiltasten gehen Bild für Bild, Bild auf/ab springt von Keyframe zu Keyframe; „Abspielen“ (oder Leertaste) zeigt es als kleinen Film mit 6, 12 oder 25 Bildern/s. Gerade und Bogen lassen sich im Fenster umschalten und vergleichen. Gezeichnet werden nur Umrisse – ungefähr, ohne weiche Kanten –, entwickelt wird nichts; die Vorschaubilder lädt ein Hintergrundfaden vorausschauend in Abspielrichtung, die letzten 60 bleiben im Speicher. Die Wirkung der Maske zeigt weiterhin Pass 2.
  - Die Wahl gilt je Ordner und reist mit der Warteschlange. Bei Lightroom ist der Schalter ausgegraut. Der Hover-Text erklärt alles auf Deutsch und Englisch, auch welche Masken je Engine geführt werden.
- **Star Trails zwischen zwei Keyframes.** Der Zeitraffer läuft normal, ab einem Keyframe ziehen die Sterne Spuren, an einem zweiten Keyframe hören sie auf, und das Video läuft normal weiter. Ohne End-Keyframe bis zum letzten Bild.
  - Gesetzt in **Keyframe einstellen…**, neuer Kasten „Star Trails“: „▶ Star Trails beginnen hier“ am Start-Keyframe, „■ Star Trails enden hier“ an einem späteren Keyframe. Ein Ende vor dem Start oder ohne Start nimmt der Dialog nicht an und sagt es; wird der Start hinter das Ende verlegt, fällt das Ende weg. Den Start lösen entfernt die Star Trails, das Ende lösen lässt sie wieder bis zum Schluss laufen.
  - **Wachsende Spuren** (jedes Videobild zeigt das Hellste aller Bilder seit dem Start – die Spuren werden immer länger) oder **Kometenschweif** (ältere Teile verblassen gleichmäßig, Schweiflänge 2–1000 Bilder, Vorgabe 30; ein heller Stern ist nach so vielen Bildern ganz weg, ein schwacher früher).
  - **Nach dem Ende:** sofort normal oder die Spuren in 1, 2, 3 oder 5 s gleichmäßig ausblenden (Vorgabe 2 s). Kein Bild wird dunkler als die Aufnahme selbst.
  - Gerechnet wird im Video nach Stabilisierung und Kamerafahrt, vor Entrauschen, Telemetrie und Ein-/Ausblende – in 8 und 16 Bit. Im Spurbereich ersetzt die Spur die Bewegungsunschärfe. Rückwärts abgespielt beginnt die Spur am End-Keyframe. Auch die Schnellvorschau zeigt die Spuren. Am besten mit fester Kamera und ohne Kamerafahrt.
  - Gilt für den ganzen Ordner und wird mit OK gespeichert (`Purelapse/purelapse_sternspuren.json`), auch wenn kein Regler angekreuzt ist; die Profile der Engine bleiben unberührt. Unter „Masken zwischen Keyframes“ zeigt eine Zeile Start, Ende, Zahl der Bilder und Art; das Protokoll von Pass 2 ebenso. Liegt der Start-Keyframe außerhalb des gewählten Bildbereichs, wirkt nichts, und die Zeile sagt es.
  - Hover-Text auf Deutsch und Englisch.
- **Vergleichsvideo mit wandernder Grenze.** Neben „Nebeneinander“ und „Geteiltes Bild“ gibt es eine dritte Darstellung: Auf der einen Seite der Grenze läuft Video A (meist die Rohfassung), auf der anderen Video B (Purelapse), beide deckungsgleich in voller Größe.
  - **Vier Bewegungen:** links ↔ rechts, oben ↔ unten, diagonal (die Grenze liegt parallel zur Bilddiagonale und fährt von links oben nach rechts unten) und kreisend (eine Linie durch die Bildmitte dreht sich im Uhrzeigersinn). Die fahrenden Grenzen starten in der Mitte und kehren 5 % vor dem Rand um – sinusförmig, an den Umkehrpunkten langsamer, ohne Ruck.
  - **Dauer einer Runde** (hin und zurück bzw. eine Umdrehung) im Dialog einstellbar, 2–60 s, Vorgabe 8 s.
  - **Eigene Beschriftung** für beide Seiten, Vorgabe „Rohfassung“ und „Purelapse“; ein leeres Feld lässt die Beschriftung weg. Sie steht in der Ecke der jeweiligen Seite (oben links/rechts, oben/unten links, oben links/unten rechts), beim Kreisen mitten in ihrer Hälfte und wandert mit. Kommt ihr die Grenze zu nahe, blendet sie weich aus. Gezeichnet mit der Schrift des Systems, Umlaute inklusive.
  - Eine helle Linie mit dunklem Saum markiert die Grenze vor hellem wie dunklem Himmel, schräge Linien geglättet.
  - Bewegung, Dauer, Beschriftung und die gewählte Darstellung merkt sich Purelapse fürs nächste Mal.
  - Video B wird auf Größe und Bildrate von A gebracht; das Ergebnis ist so lang wie das kürzere Video. Purelapse setzt die Bilder selbst zusammen (unter 10 ms je 4K-Bild) statt mit einer FFmpeg-Formel je Bildpunkt. Ein Abbruch hinterlässt kein halbes Video.

### Behoben
- **Windows: Die Originaldatei zu einer Kennung konnte falsch geschrieben zurückkommen.** `find_original_raw` fragte das Dateisystem mit `.nef` und `.NEF` nacheinander – unter Windows und macOS antwortet es auf beides mit „ja“, auch wenn die Datei nur in einer Schreibweise existiert. Purelapse reichte dann einen Pfad weiter, den es so nicht gibt, und Begleitdatei, Zwischenbild und Kennung lauteten anders als die Datei daneben. Jetzt wird mit den Namen verglichen, die wirklich im Ordner stehen; auch der Rückfallpfad trägt jetzt die Trennzeichen des Systems statt des Schrägstrichs aus der Kennung.
- **Windows: Das Logo blieb beim Anhalten ohne Bremsweg stehen.** Die Drehung maß die Zeit mit `time.monotonic()` – das zählt unter Windows bis Python 3.12 nur in Stufen von rund 16 Millisekunden. Beginn und Ende in derselben Stufe waren für die Rechnung derselbe Zeitpunkt. Jetzt nimmt sie `time.perf_counter()`, das auch dort fein genug misst; nebenbei läuft die Drehung unter Windows runder.
- **Mit Unterordnern überschrieben sich die entflackerten JPGs gegenseitig.** Der JPG-Ablauf legte die Zwischenbilder unter ihrem blossen Dateinamen in `Deflickered_JPG` ab. Kameras und Zeitschaltungen nummerieren aber in jedem Ordner von vorne, und Namen wie `08-24-45.jpg` gibt es an jedem Tag einmal – aus 59 Tagesordnern wurde so ein flacher Ordner, in dem jeder Name den vorigen verdrängte. Jetzt geht auch dieser Weg über die Kennung: Jeder Unterordner bekommt seinen eigenen Ordner, genau wie beim RAW-Ablauf. Das Video war davon nie betroffen, es bekommt die Bilder direkt aus dem Speicher in der richtigen Reihenfolge.
- **Mit zwei Grafikkarten sprach FFmpeg die falsche an.** QuickSync und VAAPI bekamen immer den ersten Render-Knoten (`renderD128`) genannt. Steckt dort eine NVIDIA-Karte und sitzt die Intel-Einheit im Prozessor, ging die Anfrage an die NVIDIA-Karte – QuickSync meldete „Error during set display“, VAAPI kam gar nicht erst hoch, obwohl beides mit der Intel-Einheit gegangen wäre. Purelapse liest jetzt in `/sys/class/drm/renderD*/device/vendor`, welcher Knoten zu welchem Hersteller gehört, und nennt FFmpeg den passenden: QuickSync die Intel-Einheit (`-init_hw_device qsv=hw,child_device=…`), VAAPI eine AMD- oder Intel-Karte, nie eine von NVIDIA (dafür bräuchte es `nvidia-vaapi-driver`). Steckt eine eigenständige AMD-Karte neben der Einheit im Prozessor, bekommt VAAPI die AMD-Karte. Findet sich keine passende Karte – oder läuft Purelapse unter Windows, wo es keine Render-Knoten gibt –, bleibt die Angabe weg wie bisher, und der Selbsttest entscheidet.
- **Eine kaputte Datei beendete den ganzen Lauf.** Beim Messen brach Purelapse mit „OpenCV(5.0.0) … (-215:Assertion failed) !buf.empty() in function 'imdecode_'“ ab, sobald eine leere oder unvollständige Bilddatei an der Reihe war – bei 40.000 Bildern nach rund 3000 und jedes Mal an derselben Stelle. Grund: OpenCV 5 bricht bei einem leeren Puffer mit einer Zusicherung ab, wo OpenCV 4 noch `None` lieferte; auf das `None` war Purelapse vorbereitet, auf die Ausnahme nicht. Jetzt geht jedes Lesen einer Bilddatei über eine gemeinsame Stelle, die leere, kaputte, fehlende und nicht lesbare Dateien als „nicht lesbar“ meldet, statt den Lauf zu beenden. Die Messung überspringt solche Dateien wie bisher – und nennt sie jetzt im Protokoll: „! 3 Datei(en) ließen sich nicht lesen und bleiben außen vor: …“.
- **Einlesen großer Ordner deutlich schneller.** Drei Bremsen: Das eingebettete Vorschaubild einer RAW-Datei ist meist so groß wie die Aufnahme selbst (4288 × 2848) und wurde ganz entpackt, obwohl die Kachel 128 Bildpunkte breit ist – jetzt wird es in Viertelgröße entpackt (dreimal schneller). Die Aufnahmedaten (EXIF) wurden Bild für Bild nacheinander gelesen – jetzt nebeneinander. Und der Keyframe-Stern wurde zweimal je Bild aus der Begleitdatei geholt – jetzt einmal.
- **Verkleinert wird jetzt mittelnd (INTER_AREA)** statt durch Überspringen von Bildpunkten. Die Kacheln sind ruhiger, und der vorläufige Anteil ausgefressener Lichter zählt die Fläche statt zufällig getroffener einzelner Punkte – die Zahl im gelben Schild kann dadurch kleiner ausfallen als bisher. Die genaue Messung in Pass 1 war davon nie betroffen.
- **Fenster stand beim Einlesen großer Ordner immer wieder still.** Der Lader liest die Vorschaubilder schneller, als die Bildleiste Kacheln bauen kann; Qt arbeitete die aufgestauten Bilder dann am Stück ab, und das Fenster reagierte bis zu Sekunden lang nicht (sichtbar daran, dass das Logo stehen blieb und die Zähler im Ladefenster und im Diagramm auseinanderliefen). Jetzt dürfen höchstens vier Bilder auf ihre Kachel warten; ist die Bildleiste so weit hinten, wartet der Lader, das Lesen der Bilder läuft im Hintergrund weiter. Zwischen den Kacheln kommt das Fenster dran – Zeichnen, Logo, Klicks –, Bildleiste, Diagramm und Zähler bleiben gleichauf. Der Ladestand im Diagrammtitel wird höchstens alle 150 ms neu gesetzt (jede Änderung ordnete das ganze Diagramm neu an).
- **Nach einem Abbruch entwickelte die Engine weiter** (RawTherapee, ART und darktable als Flatpak). Beim Abbrechen bekam unter Linux nur „flatpak run“ das Signal; die eigentliche Engine im Sandkasten bekam davon nichts mit, rechnete weiter, füllte den Ordner `Deflickered_JPG` und hielt Platte, Prozessor und Grafikkarte beschäftigt – nach jedem Abbruch vier weitere, auch über einen Neustart von Purelapse hinaus. Jetzt sammelt Purelapse vor dem Beenden alle Prozesse ein, die die Engine gestartet hat, beendet sie freundlich und nach 5 s hart. Beim Schließen des Fensters während eines Laufs wartet Purelapse bis zu 12 s, bis das erledigt ist (vorher 2 s – zu kurz, die Engines liefen danach weiter).
- **Lange Stille vor der Entwicklung in Pass 2** (und beim Schreiben der Profile in Pass 1 und beim Nachkalibrieren). Nach „Berechne weiche Übergänge…“ stand alles über eine Minute still: Purelapse wartete bei jedem der 1155 Profile, bis die Platte den Inhalt bestätigt hatte (fsync) – gemessen an einem echten Ordner 13 s von 18 s, auf einer langsameren Platte deutlich mehr. Der Hintergrundlauf schreibt jetzt weiter sicher über eine Nachbardatei (nie eine halbe Datei), wartet aber nicht mehr je Datei; die Profile werden ohnehin bei jedem Lauf neu gerechnet. Was die Oberfläche schreibt (Schnelleinstellungen), wird weiter sofort gesichert. Dazu zeigen Statuszeile und Fortschrittsbalken jetzt „Keyframe-Übergänge schreiben“ mit Zähler statt „Bereit.“.
- **Kein Stillstand mehr am Ende des Einlesens.** Purelapse setzte dort das Erscheinungsbild neu, auch wenn sich nichts geändert hatte – bei 1000 Kacheln mehrere Sekunden. Jetzt nur noch bei einer echten Änderung (Farbschema oder Schritt).
- **„Masken zwischen Keyframes“ meldete „keine Formmaske“, obwohl die Keyframes Masken hatten.** Die Zeile unter der Auswahl wurde berechnet, als die Bilder des Ordners noch gar nicht eingelesen waren, und danach nicht neu – auch „Bilder neu einlesen“ änderte nichts. Jetzt rechnet Purelapse sie nach jedem Einlesen neu; vorher steht dort „Die Bilder werden eingelesen …“, ohne Keyframes „Noch keine Keyframes markiert“.
- **Masken, die in jedem Keyframe einzeln gezeichnet statt kopiert wurden, galten als verschiedene Masken.** RapidRAW gibt einer neu gezeichneten Maske eine neue Kennung. Haben die Masken in den Keyframes denselben Namen und dieselbe Art und kommen nie zwei davon im selben Keyframe vor, erkennt Purelapse sie jetzt als dieselbe Maske (Statuszeile und Protokoll: „am Namen erkannt“). Heißen sie verschieden – etwa „Mask 2“ im ersten Keyframe, „Mask 1“ in den übrigen –, aber es ist in jedem Keyframe die einzige Maske dieser Art (etwa die einzige radiale), gilt sie ebenfalls als dieselbe („einzige Maske dieser Art“, Name „Mask 2 / Mask 1“). Sind es mehrere gleicher Art, rät Purelapse nicht. Jedes Bild dazwischen behält die Kennung seines näheren Keyframes. Gilt für alle Engines.
- **RapidRAW: Farbe und Regler einer zugeordneten Maske sprangen in der Mitte.** Bei einer Maske, die in den Keyframes anders heißt oder eine andere Kennung hat (am Namen oder als einzige ihrer Art erkannt), wanderte zwar die Lage, ihre eigenen Regler – Farbtemperatur, Tönung, Color Grading, Belichtung, Deckkraft … – kamen aber vom näheren Keyframe. Jetzt gehen sie zwischen den beiden Keyframes weich über, so wie bei kopierten Masken. Ein Farbton (etwa im Color Grading) nimmt den kurzen Weg um den Farbkreis: 350° → 10° über 0°.
- **„Keyframe einstellen…“: „Abbrechen“ musste man zweimal drücken.** Beim Schließen wartete das Fenster bis zu fünf Sekunden darauf, dass die Engine der echten Vorschau beendet war – bei einem Flatpak lief die eigentliche Engine hinter `flatpak run` aber weiter und hielt ihre Ausgabe offen. Der erste Klick schien nichts zu tun. Jetzt schließt das Fenster sofort; abgebrochene Vorschauen laufen im Hintergrund zu Ende, und beim Beenden eines Programms beendet Purelapse auch die Prozesse, die es gestartet hat (unter Windows war das schon so).
- **Ordner öffnen bremste das System, solange die Bildleiste Bilder nachlud.** Die Bildleiste lässt die Engine im Hintergrund die Keyframes entwickeln (RapidRAW mit bis zu acht Fäden, ART, RawTherapee, darktable) und liest nach Pass 2 die entwickelten Bilder ein. Öffnete man währenddessen den Dialog zum Öffnen eines Ordners – der selbst Ordner und Vorschaubilder einliest –, kämpften beide um Prozessor und Platte. Jetzt ruht die Bildleiste, solange ein Dateidialog offen ist (Ordner öffnen, Engine-Programm oder Basisprofil wählen, Export-Ordner, Videovergleich):
  - Eine laufende Engine wird samt allen Prozessen, die sie gestartet hat, angehalten (unter Linux auch hinter `flatpak run`, unter Windows hinter einer `.cmd`-Hülle) – sie rechnet nicht weiter, bis der Dialog zu ist.
  - Neue Engine-Aufrufe starten nicht, und auch das Einlesen fertiger Bilder wartet.
  - Danach geht es dort weiter, wo es stand: nichts wird verworfen oder doppelt entwickelt. Die angehaltene Zeit zählt nicht zum Zeitlimit einer Engine und nicht zur Stillstandserkennung von RapidRAW – auch ein lange offener Dialog bricht nichts ab.
  - Pass 1, Pass 2 und die echte Vorschau im Keyframe-Dialog laufen unverändert weiter; angehalten wird nur die Bildleiste.
  - Wird ein angehaltenes Programm beendet (Ordnerwechsel, Programmende), laufen seine Kinder kurz an, damit sie mit enden und nicht angehalten zurückbleiben.

### Webseite
- **Qualität und Nachkalibrierung sichtbarer** auf der Startseite (Deutsch und Englisch), bewusst zurückhaltend: Der Einleitungssatz spricht von einem flackerfreien Video in höchster Qualität; unter den Download-Knöpfen steht eine kleine Zeile mit grünem Haken „Mit Nachkalibrierung: Restflackern unter 0,008 EV – wie das geht“. Sie führt zu einem neuen Kasten unter den Vergleichsvideos, „Flackerfrei bis ins letzte Bild“: warum eine Belichtungskorrektur allein selten reicht und wie Purelapse am entwickelten Ergebnis nachmisst, dazu drei Eckwerte (< 0,008 EV, bis 3 Runden, 16 Bit linear). Die Karte „Deflicker in linearem Licht“ erwähnt die Nachkalibrierung, die Seitenbeschreibung für Suchmaschinen und Vorschauen ebenso. Stylesheet-Version 11 auf allen Seiten.
- **Neue Anleitung** auf Deutsch (`anleitung.html`) und Englisch (`guide.html`), in der Navigation aller Seiten zwischen „Download“ und „Technik“. 13 Kapitel mit mitlaufendem Inhaltsverzeichnis: Aufnahme-Tipps und Wahl der Engine, Einrichtung, Ablauf, Bilder laden, Pass 1 mit jeder Einstellung, Holy Grail und Nacht entfernen, Keyframes und Schnelleinstellungen, Masken zwischen Keyframes führen samt Maskenbahn, Video und Effekte, Vorschau und Vergleich, acht Situationen mit Startwerten (Wolken, Sonnenuntergang, Sonnenaufgang, Holy Grail, Milchstraße, Stadt bei Nacht, 24 Stunden, starkes Flackern), große Serien, häufige Fragen, Dateien. Funktionen, die erst mit der nächsten Version kommen, tragen das Schild „Nächste Version“. Platzhalter für 16 Screenshots, die der Seitenbau durch die Bilder in `docs/assets/anleitung/` ersetzt, sobald sie da sind.

### Intern
- Neue Prüfreihe `test_masken.py` (164 Prüfungen): Kreis durch drei Lagen, Bahn durch jeden Keyframe, gleich schnell auch bei sechs Keyframes, Winkel auf dem kurzen Weg, Pfad dreht sich als Ganzes, Lesen und Schreiben der RapidRAW-Masken (Griffe bleiben relativ, Pinsel unberührt), ganzer Lauf RapidRAW (Bogen, gerade, aus, zwei Keyframes), RawTherapee (Spot im Bogen in Bildpunkten, Verlaufsfilter über 180°) und ART (Rechteck im Bogen, Winkel über 180°, Polygon mit 16-Bit-Knoten), Keyframe-Verteilung darktable (Ellipse, Kreis komprimiert, Pfad, Pinsel unberührt, jüngster Verlaufsschritt), Umrisse aller Formarten zum Zeichnen (normiert, RawTherapee/ART von der Bildmitte aus), Bahn und Keyframe-Lagen, Fenster „Maskenbahn ansehen“ (Spulen, Keyframe-Sprünge, Abspielen, Pfeiltasten, gerade/Bogen umschalten), Schalter, Statuszeile, ausgegraut bei Lightroom, je Ordner gemerkt, Hover-Texte.
- Neue Prüfreihe `test_reihenfolge.py` (22 Prüfungen): Reihenfolge aus den Aufnahmezeiten (schon richtig, zwei Tage entflochten, verkehrt herum, fehlende Zeit, gleiche Sekunde), Aufnahmedaten wandern mit (Zeiten, Belichtungswerte, Abstände neu gerechnet, Tageswechsel), die Bildleiste stellt vor Kurven und Kacheln um und meldet es in beiden Sprachen, Zwischenbilder gleichen Namens aus zwei Tagen landen in getrennten Ordnern.
- Neue Prüfreihe `test_kaputt.py` (21 Prüfungen): leere Datei, Müll-Bytes, fehlende Datei und ein Ordner statt einer Datei – quer durch Messung, Bildleiste, Vorschau und `bild_lesen`; `cv2.imdecode` wird nur noch an einer Stelle aufgerufen.
- `test_logo.py` (167 Prüfungen) prüft die Uhr der Drehung (perf_counter, Bremsen auch nach einem Augenblick), `test_unterordner.py` (80 Prüfungen) die Schreibweise des gefundenen Originals und die Trennzeichen im Rückfallpfad.
- `test_pause.py`: Die Zeitmessung für „angehaltene Zeit zählt nicht zum Zeitlimit“ hatte auf langsamen Rechnern zu wenig Puffer und schlug auf dem Prüfserver fehl, ohne dass am Programm etwas fehlte.
- `test_codec.py` (578 Prüfungen) prüft jetzt auch die Wahl des Render-Knotens: zwei nachgebaute Karten im Dateisystem, NVIDIA vor Intel, nur AMD, nur NVIDIA, unbekannter Hersteller, kein `/sys` (Windows), und dass die Geräteangabe vor `-i` steht.
- Neue Prüfreihe `test_logo.py` (164 Prüfungen): Schrittfarben (auf dem Weg des Logo-Verlaufs, steigende Helligkeit, unterscheidbar untereinander und von Warnung, Fehler und „in Ordnung“, Kontraste), Farbspur (Abschnitte, Klick, JPG, Schwung des aktiven Schritts ohne Knick), Lasche der Registerkarte (beginnt und endet auf der Linie, waagerechte Tangenten, Schwung links wie rechts und höchstens 30 % der Breite, stetiger Anstieg), Marken und Verbinder, kreisender Farbverlauf (weicher Anlauf, kein Sprung, Halt aus jeder Lage ohne Ruck in der Grundstellung, höchstens 3 s, Neustart beim Bremsen; das Logo selbst dreht sich nicht), Logo in kleiner Größe, Info-Inhalt, im Fenster (Klick zeigt die Info, dreht beim Einlesen und während eines Laufs, über dem Ladeschirm, in Ruhe unter dem Schleier), Einlesen ohne Stillstand (der Lader wartet, wenn vier Bilder auf ihre Kachel warten, hört beim Abbrechen auf zu warten und wartet nie länger als 5 s; auch eine misslungene Kachel gibt ihren Platz zurück; Ladestand gedrosselt; unveränderter Stil nicht neu gesetzt). Die nachgebaute Qt-Bibliothek kennt jetzt Zeichenbefehle für Bilder.
- Neue Prüfreihe `test_unterordner.py` (77 Prüfungen): Suche in die Tiefe (eigene und versteckte Ordner übersprungen, Reihenfolge), Kennungen (Unterordner, schon relative Namen, außerhalb der Wurzel, Zwischenbild, Original zur Kennung), ein ganzer Pass 1 und Pass 2 über zwei Unterordner mit 26 gleichen Dateinamen (Begleitdateien bei ihren Bildern, Basiswerte je Kennung, getrennte Ausgabeordner, Video über beide, entflackert), Nacht/Star Trails/Startbild/Kacheln bleiben auseinander, Lightroom bricht klar ab, Schalter im Fenster (je Ordner gemerkt, neu einlesen, nicht während eines Laufs), leerer Oberordner mit Hinweis, beide Sprachen.
- Neue Prüfreihe `test_vorschau.py` (23 Prüfungen): zweites Einlesen ohne Zugriff auf Bilder und EXIF, gleiche Messwerte, geändertes Bild einzeln nachgelesen, anderer Messbereich ohne Lesen, Aufräumen und Grenze, leerer Ordner legt nichts an, kaputte Datei stört nicht.
- Prüfreihe `test_nacht_entflackern.py` um Abschnitt 6 erweitert (14 Prüfungen): Saum an jeder Nachtstrecke, Keyframes bleiben drin, Pass 1 schreibt nur die nötigen Profile, Pass 2 entwickelt nur sie, im Video bleibt der Tag.
- Der Zwischenspeicher der Prüfumgebung liegt jetzt auch unter `HOME` der Prüfung, nicht im echten Cache des Rechners.
- Neue Prüfreihe `test_beenden.py` (9 Prüfungen): Hülle beendet, Engine liefe weiter (Gegenprobe), Engine samt Hülle beendet ohne unnötiges Warten, Engine ignoriert SIGTERM und wird nach der Frist hart beendet, Abbruch und Schließen benutzen das.
- Neue Prüfreihe `test_schreiben.py` (9 Prüfungen): ohne fsync im Hintergrundlauf, mit fsync in anderen Fäden und nach dem Block, verschachtelt, nach einem Fehler, keine Reste, Fortschritt beim Verteilen der Keyframes.
- Neue Prüfreihe `test_startrails.py` (67 Prüfungen): Einstellungen prüfen und begrenzen, Bereich (ohne Ende, Ende vor dem Start, außerhalb der Serie), Speichern und Entfernen je Ordner, wachsende Spur, Kometenschweif, Ausklingen, 16 Bit, ganze Bildstrecke (vorher und nachher unverändert, mit Bewegungsunschärfe, rückwärts, Ausklingen), Dialoglogik (Start, Ende, Verlegen, Lösen).
- Neue Prüfreihe `test_wandern.py` (87 Prüfungen): Lage der Grenze über die Zeit für alle vier Bewegungen (Mitte, Umkehr bei 5 %, kein Sprung, Seiten), Zusammensetzen mit Linie, Saum und Beschriftung, eigene und leere Beschriftungen, Umlaute, Einstellungen merken, Eckdaten eines Videos aus FFmpeg, ganzer Lauf mit verschieden großen Videos und Bildraten, Abbruch, unlesbares Video, Dialog.
- Neue Prüfreihe `test_pause.py` (55 Prüfungen): Anhalten, Fortsetzen und Beenden echter Prozesse samt Kind, mehrere gleichzeitige Gründe, Prozesse, die während der Pause starten, RapidRAW-Bildleiste mit Pause länger als die Stillstandsgrenze, Zeitlimit der Einzelbild-Engines ohne und mit Pause, Dateidialoge und Ordnerwahl.
- `prozess_anhalten` / `prozess_fortsetzen` (Linux über `/proc` und SIGSTOP/SIGCONT, Windows über `NtSuspendProcess`/`NtResumeProcess` für den ganzen Prozessbaum).

## [2.47.0-beta] – 2026-11-27

**RapidRAW** kommt als fünfte Engine dazu – Purelapse entwickelt damit, ohne dass sich RapidRAW öffnet. Die Bildleiste zeigt Keyframes jetzt im Look der Engine und nach Pass 2 die entwickelten Bilder, und das Video trägt das Kürzel der Engine im Namen.

### Neu
- **RapidRAW als fünfte Engine.** Purelapse arbeitet mit RapidRAWs Begleitdateien (`BILD.NEF.rrdata`) und entwickelt mit `RapidRAW export` – ohne dass sich RapidRAW öffnet (ab RapidRAW 1.6). Ablauf:
  1. Den Ordner in RapidRAW öffnen, die Keyframes bearbeiten und mit 5 Sternen markieren (in RapidRAW oder in Purelapses Bildleiste – die Sterne stehen in der `.rrdata`).
  2. Pass 1 misst das Flackern und schreibt die Belichtung in alle `.rrdata`. Bilder ohne eigene Bearbeitung bekommen den Look eines bearbeiteten Bildes (Keyframes zuerst); ganz ohne RapidRAW-Bearbeitung bricht Pass 1 mit einer Anleitung ab – Purelapse erfindet keinen eigenen Look. Dasselbe erklärt „Keyframe einstellen …“, wenn noch kein Bild bearbeitet ist.
  3. Pass 2 blendet die Keyframes über, lässt RapidRAW entwickeln, kalibriert nach und baut das Video.
  - **Überblenden:** alle Zahlenregler, auch verschachtelte (HSL, Color Grading, Kalibrierung …), und Kurven mit gleich vielen Punkten. Masken, KI-Retusche, Zuschnitt, Drehung, LUT und Tone Mapper kommen als Ganzes vom näheren Keyframe; Purelapse weist im Protokoll darauf hin. Ein fehlendes Werkzeug in `activeTools` zählt wie bei RapidRAW als eingeschaltet. Bewertung, Stichwörter und EXIF in der `.rrdata` bleiben unberührt.
  - **Belichtung in echten Blenden:** RapidRAWs Regler hellt um 2^(Wert / 0,8) auf, 1 Blende ist dort also 0,8. Sind in einem Keyframe die Grundeinstellungen ausgeschaltet (darin sitzt die Belichtung), schaltet Purelapse sie für den Deflicker ein und sagt es.
  - **Ein Aufruf für die ganze Serie:** Purelapse legt einen Arbeitsordner mit Verknüpfungen auf genau die zu entwickelnden Bilder an (RapidRAW nimmt sonst den ganzen Ordner samt Unterordnern). Erlaubt das Laufwerk keine Verknüpfungen (etwa exFAT), wird jedes Bild einzeln entwickelt, zwei gleichzeitig. Jedes fertige Bild steht sofort in `Deflickered_JPG`, mit dem Datum von jetzt (RapidRAW gibt ihm das der Aufnahme). 16-Bit-Zwischenbilder kommen als TIFF mit 16 Bit je Kanal. Abbrechen und Fortsetzen wie bei den anderen Engines; nach einem Abbruch bleiben nur fertige Bilder.
  - **Gefunden** wird RapidRAW im Suchpfad (`RapidRAW`, im Arch-Paket `rapidraw`), unter Windows in `%LOCALAPPDATA%\RapidRAW` und `Programme\RapidRAW`, unter Linux auch als Flatpak von Flathub (`io.github.CyberTimon.RapidRAW`).
  - **Schnelleinstellungen** für RapidRAW-Keyframes: Kontrast, Lichter, Tiefen, Dynamik, Sättigung, Entrauschen – mit echter Vorschau, die RapidRAW selbst entwickelt (über `--adjustments`, die `.rrdata` bleibt dabei unberührt).
  - **Zu alte Fassung:** Eine RapidRAW-Fassung ohne `export` (vor 1.6) öffnet stattdessen ihr Fenster und kehrt nie zurück. Liefert RapidRAW fünf Minuten lang kein Bild, beendet Purelapse es und nennt die nötige Version.
- **Bildleiste zeigt den Look der Engine.** Keyframes zeigen schon vor Pass 2 das Bild, das die Engine aus ihnen entwickelt – bei RapidRAW, ART, RawTherapee und darktable (Lightroom lässt sich nicht aufrufen). Das läuft im Hintergrund, die Bedienung bleibt frei; bis ein Bild fertig ist, steht das Kamerabild da. Die Bilder werden verkleinert abgelegt (je Engine und Stand der Begleitdatei) und nur nach einer Änderung neu entwickelt. Gilt ein Engine-Bild nicht mehr – Profil geändert, Pass 1 neu gelaufen, Engine gewechselt –, zeigt die Kachel wieder das Kamerabild. Ein neu gesetzter Stern und gespeicherte Schnelleinstellungen erscheinen sofort; mehrere Aufträge laufen nacheinander. ART, RawTherapee und darktable entwickeln dafür gleich klein, wie bei der echten Vorschau im Keyframe-Dialog; darktable mit eigenem Konfigurationsordner, damit es sich nicht mit der Vorschau oder Pass 2 in die Quere kommt.
- **Nach Pass 2 zeigt die Bildleiste die entwickelten Bilder** – bei allen Engines, bei Lightroom den Export. Nur solange das Profil eines Bildes unverändert ist; danach wieder das Kamerabild. Ein Tooltip auf dem Bild sagt, woher es stammt.
- **Engine im Namen des Videos:** Bei RAW-Serien hängt Purelapse das Kürzel der Engine an den Dateinamen – `AR` (ART), `RT` (RawTherapee), `DT` (darktable), `RR` (RapidRAW), `LR` (Lightroom), etwa `Nacht01_Purelapse_2160p_25fps_RT.mp4`. So lassen sich Videos derselben Serie aus verschiedenen Engines nebeneinander vergleichen. JPG-Serien, Rohfassung und Schnellvorschau entstehen ohne Engine und bleiben ohne Kürzel.
- **Echte Vorschau im Keyframe-Dialog zeigt, dass sie rechnet:** Solange die Engine das Bild entwickelt, steht die Näherung weichgezeichnet da, und der Hinweis „… entwickelt …“ pulsiert sanft in Orange (die Deckkraft schwingt weich auf und ab, kein Blinken). Sobald das Bild der Engine da ist, ist es scharf und der Hinweis ruhig. Scheitert die Engine, bleibt die Näherung scharf stehen.

### Behoben
- **Zwei Bildschirme:** Der Startdialog („Willkommen bei Purelapse“) erschien auf dem anderen Bildschirm als das Hauptfenster. Er geht jetzt erst auf, wenn das Hauptfenster seinen Platz hat, und alle Dialoge von Purelapse rücken mittig über das Hauptfenster, falls die Fensterverwaltung sie auf einen anderen Bildschirm stellt. Auf demselben Bildschirm bleibt die Platzierung der Fensterverwaltung unangetastet.
- **Windows:** Ein Abbruch in Pass 2 beendet ART/RawTherapee jetzt samt allen Prozessen, die das Programm selbst gestartet hat. Bisher wurde nur der gestartete Prozess beendet – steckte die Engine hinter einer `.cmd`- oder `.bat`-Hülle, entwickelte sie weiter und schrieb noch Bilder, nachdem der Abbruch schon festgehalten hatte, was fertig ist. Die Fortsetzung entwickelte diese Bilder dann unnötig neu.
- **ART:** Die verkleinerte Vorschau (Keyframe-Dialog, Bildleiste) setzt die Einheit ausdrücklich auf Pixel. ART rechnet die Größe in der Einheit des Profils um – stand im Keyframe für die Größenänderung „cm“, wären aus 480 Pixeln 480 Zentimeter geworden.

### Webseite
- RapidRAW auf der Startseite (fünfte Engine-Karte, Hinweise, Installation) und in den technischen Kapiteln: Überblenden, Schnelleinstellungen (eigene Spalte in der Zuordnungstabelle), Pass 2, Flatpak, Windows, Dateiname mit Engine-Kürzel, Bildleiste im Look der Engine.
- Die Engine-Karten stehen auf breiten Bildschirmen zu fünft nebeneinander, mittelbreit zu dritt.
- Das 4K-Vergleichsvideo (Stromboli) lief nicht mehr: Mit 2.46.1 war versehentlich eine leere Datei hochgeladen worden. Die Fassung vom 26. November ist wiederhergestellt.

### Intern
- Neue Prüfreihe `test_rapidraw.py` (112 Prüfungen) mit einem Nachbau von `RapidRAW export`: Lesen und Schreiben der `.rrdata`, Überblenden, Sterne, Suche, Flatpak, Pass 1 und 2, 16 Bit, Einzelaufrufe, Abbruch mit Fortsetzung, zu alte Fassung, echte Vorschau, Bildleiste.
- Die Abbruch-Prüfung von RapidRAW bricht nicht mehr nach fester Zeit ab, sondern sobald 16 Bilder fertig sind. Auf dem langsameren Windows-Prüfrechner waren nach 1,5 s noch keine 8 Bilder da – und genau so viele verwirft Purelapse nach einem Abbruch als womöglich halb geschrieben; übrig blieb nichts, die Prüfung schlug fehl. Am Programm war nichts falsch.
- Neue Prüfreihe `test_bildleiste.py` (37 Prüfungen): Keyframe-Bilder von RawTherapee, ART und darktable, Ablage und Wiederverwendung, entwickelte Bilder nach Pass 2, veraltete Zwischenbilder, Engine-Wechsel, fehlendes Programm.
- Die Einzelbild-Entwicklung der echten Vorschau steht in einer eigenen Funktion (`engine_einzelbild`), die auch die Bildleiste nutzt; das Kachelbild in `kachel_bauen`, damit Kamerabild und entwickeltes Bild gleich aussehen.
- `hochladen.sh` bricht ab, wenn eine bisher gefüllte Datei leer geworden ist.
- Prüfung, dass jeder Abbruch unter Windows den ganzen Prozessbaum beendet, mit einem echten Versuch an einer `.cmd`-Hülle (nur auf Windows).
- Die Prüfung auf GitHub läuft nur noch bei Pushes auf Zweige, nicht mehr zusätzlich beim Tag eines Releases (das prüfte denselben Commit ein zweites Mal).

## [2.46.1-beta] – 2026-11-27

Feinschliff zu 2.46: ein neu gerechnetes, sauberes Icon – auch als eigenes Symbol der Windows-`.exe` – und der Schalter für 16-Bit-Zwischenbilder sitzt jetzt beim Video, mit Hinweis, wann er sich lohnt, und Warnung, solange er an ist.

### Geändert
- **16-Bit-Zwischenbilder sitzen jetzt beim Video** statt unter „Engine und Leistung“ – dort, wo man das Rendern einstellt. Darunter steht, wofür der Schalter gut ist: in der Regel nicht nötig, hilfreich bei Stufen in feinen Verläufen wie einem klaren Himmel, vor allem mit HEVC 10 Bit oder ProRes. Ist er an, steht der Hinweis in Warnfarbe mit dem Platzbedarf der Serie (aus der Bildgröße des ersten RAW), und die Zusammenfassung über den Knöpfen nennt „16-Bit-Zwischenbilder“ – damit er nicht versehentlich für jede Serie an bleibt. Bei JPG-Serien ist er ausgeblendet.
- **Icon in Spitzenqualität neu gerechnet:** gleiche Farben und Gestaltung, aber exakt aus der Geometrie (16-fach überabgetastet) statt nachgezeichnet. Keine Säume mehr – die Horizontlinie hatte oben und unten eine halb deckende Zeile, die Kanten von Punkten und Ecken nur wenige Abstufungen. Die Linie liegt jetzt in jeder Größe auf ganzen Bildpunkten; bis 24 px haben die Punkte mindestens 1,5 Bildpunkte Durchmesser, damit der Bogen in der Taskleiste nicht zu Grau verschwimmt. Durchsichtige Pixel tragen die Randfarbe statt Schwarz (kein dunkler Rand beim Skalieren).
- Windows: Die `.exe` bekommt ein eigenes `.ico` mit allen Größen von 16 bis 256 px.

### Webseite
- Markenhinweis zu Lightroom in der Fußzeile der Webseite und in den READMEs.

### Intern
- Neue Prüfreihe `test_tiff16_schalter.py`; der nachgebaute rawpy kennt jetzt `sizes`.
- `grafik/icon_bauen.py` erzeugt alle Icons (Webseite, Favicon, AppImage, Windows-`.ico`, SVG-Vorlage, dazu 512 und 1024 px in `dist/`).
- `hochladen.sh "Nachricht"`: lässt alle Prüfungen laufen und lädt nur hoch, wenn sie grün sind; bricht bei Dateien über 50 MB und bei Bild-XMPs außerhalb von `tests/daten` ab. Legt von Claude nach `dist/` gelegte Ablaufdateien an ihren Platz. Sagt am Ende, wie es weitergeht: Prüfung auf GitHub, Webseite – und wenn die Versionsnummer noch kein Release hat, Schritt für Schritt das Veröffentlichen (AppImage bauen, Release mit vorausgefülltem Tag und Titel im Browser oder mit `gh` im Terminal).
- `.gitignore`: Bilder, Videos und RAW-Dateien im Hauptordner sowie `.exe` werden nie hochgeladen.

## [2.46.0-beta] – 2026-11-26

Purelapse läuft jetzt auch unter **Windows** – als einzelne `.exe`, ohne Installation. Dazu kommt **Lightroom Classic** als vierte Engine (über die XMP-Dateien), und unter Linux werden Engines aus **Flatpak** erkannt. darktable 5.x wird vollständig unterstützt.

### Windows
- **Purelapse für Windows 10/11 (64 Bit):** eine einzelne Datei `Purelapse-2.46.0-beta-windows-x64.exe` mit Python, Qt, OpenCV, rawpy und FFmpeg. Engines (ART, RawTherapee, darktable) werden in den üblichen Installationsordnern gefunden; Lightroom Classic läuft über die XMP-Dateien. Getestet mit RawTherapee: Ablauf und Bedienung wie unter Linux.
- Beim ersten Start meldet Windows evtl. „Der Computer wurde durch Windows geschützt“ – die Datei ist nicht signiert. Weiter über *Weitere Informationen → Trotzdem ausführen*.
- Gebaut wird die `.exe` auf GitHub (Ablauf *Windows-Paket*) und beim Veröffentlichen automatisch an das Release gehängt.
- **Videos tragen ihren Farbraum jetzt sicher:** Neuere FFmpeg-Fassungen (ab 8, unter Windows häufig) ließen Primärvalenzen und Kennlinie aus dem Video weg, obwohl Purelapse sie angab – Player mussten raten, Farben konnten leicht verschoben wirken. Die Angaben (BT.709) stehen jetzt zusätzlich an jedem Bild (`setparams`), FFmpeg übernimmt sie von dort.
- **Abbrechen beendet die Engine unter Windows vollständig:** Ein Programm, das selbst weitere Prozesse startet (etwa über eine `.cmd`- oder `.bat`-Hülle), lief nach dem Abbruch weiter. Purelapse beendet dort jetzt den ganzen Prozessbaum (`taskkill /T`) – in der echten Vorschau, bei Pass 2 und bei darktable-cli.
- **Prüfungen auch unter Windows grün:** Sechs Prüfreihen waren unter Windows bisher rot – fast alle wegen Unix-Annahmen in den Prüfungen selbst (Dateirechte 0600, Heimverzeichnis, Pfadtrenner). Seit 2.46 macht ein Fehlschlag unter Windows den Push rot.

### Neu
- **Lightroom Classic (XMP) als Engine.** Lightroom hat keine Kommandozeile; Purelapse arbeitet deshalb mit den XMP-Begleitdateien (`BILD.xmp`, so wie Lightroom sie nennt):
  1. In Lightroom alle Bilder der Serie auswählen → *Metadaten in Datei speichern* (Strg+S). Keyframes mit 5 Sternen markieren – in Lightroom oder in Purelapses Bildleiste.
  2. **Pass 1** misst die Helligkeit aus den RAWs und schreibt den Ausgleich in `crs:Exposure2012`.
  3. **Pass 2, erster Start:** überblendet die Keyframes in die Bilder dazwischen – alle Zahlenregler (Belichtung, Kontrast, Lichter, Tiefen, Weiß, Schwarz, Temperatur, Tönung, Dynamik, Klarheit, Dunst …) und Gradationskurven mit gleich vielen Punkten. Unterscheiden sich die Temperaturen, wird der Weißabgleich auf „Benutzerdefiniert“ gestellt. Masken, Profile und andere Auswahlwerte kommen vom näheren Keyframe (und stehen im Protokoll). Danach sagt Purelapse, was in Lightroom zu tun ist: *Metadaten aus Dateien lesen*, dann als JPG oder TIFF 16 Bit nach `Purelapse/Lightroom_Export` exportieren.
  4. **Pass 2, zweiter Start:** findet den vollständigen Export, misst das Restflackern der exportierten Bilder und gleicht es beim Videobau als Helligkeitsfaktor aus (höchstens 0,5 EV je Bild) – dann das Video mit allen Optionen. Ohne Video landen die abgeglichenen Bilder in `Purelapse/Deflickered_JPG`.
  - Ist der Export älter als eine XMP (Keyframe danach geändert), beginnt Pass 2 wieder mit Schritt 1. Fehlen einzelne Bilder im Export, nennt Purelapse sie, ohne etwas umzuschreiben.
  - Geschrieben werden nur die Entwicklungseinstellungen; Bewertung, Stichwörter und alles andere in der XMP bleiben, wie sie sind. Purelapse schreibt nur in XMP-Dateien, die Lightroom mit Einstellungen angelegt hat – eine selbst erzeugte würde beim Einlesen alles aus dem Katalog (Zuschnitt, Profil, Objektivkorrektur) auf Grundwerte setzen.
  - DNG wird abgelehnt: Lightroom speichert deren Einstellungen in der DNG-Datei selbst.
  - Warnung, wenn ein Keyframe auf automatischem Weißabgleich steht (würde je Bild neu berechnet und flackern).
  - Schnelleinstellungen für Lightroom-Keyframes: Farbtemperatur, Kontrast, Lichter, Tiefen, Dynamik, Sättigung, Schärfe, Rauschreduzierung. Vorschau: aus dem Export, solange der noch fehlt aus den eingebetteten Vorschaubildern.
  - Erkennung: Liegen Lightroom-XMP im Ordner, stellt Purelapse beim Einlesen auf Lightroom um. darktable-, Lightroom- und Purelapses eigene Sterne-XMP werden jetzt am Inhalt unterschieden.
- **Engines als Flatpak:** RawTherapee (`com.rawtherapee.RawTherapee`), ART (`us.pixls.art.ART`) und darktable (`org.darktable.Darktable`) aus Flathub werden erkannt – systemweit (`/var/lib/flatpak`) und für den Nutzer (`~/.local/share/flatpak`). Gespeichert wird der Ersatzpfad `flatpak:<App-ID>`; Purelapse startet damit `flatpak run --command=rawtherapee-cli` (bzw. `ART-cli`, `darktable-cli`). Weil die Engine in ihrer Sandbox läuft, gibt jeder Aufruf mit `--filesystem` genau die Ordner frei, die er braucht – Bilder, Ausgabe, Arbeits- und Konfigurationsordner, auch unter `/tmp` (das ART-Flatpak sieht `/tmp` sonst gar nicht). Die Zahl der Rechenkerne geht über `--env` mit. Systemordner (`/usr`, `/etc` …) werden nie freigegeben.
  - Einstellungen: Ist die Engine als Flatpak installiert, fragt „…“ beim Programmpfad zuerst, ob das Flatpak verwendet werden soll. Fehlt ein eingetragenes Programm (z. B. nach dem Umstieg auf Flatpak), sucht Purelapse neu.
  - Die Engine-Anzeige oben nennt „(Flatpak)“.
- **darktable 5 (getestet gegen den Quelltext von 5.6.2):** Neuere Modulversionen werden gelesen, geschrieben und überblendet – Belichtung 7 (neu: Lichterschutz `compensate_hilite_pres`), Weißabgleich 4 (neu: `preset`), Entrauschen (Profil) 12, Dunstentfernung 3.

- **Windows-Paket:** Ein neuer Ablauf bei GitHub (*Actions → Windows-Paket*) baut Purelapse auf einem Windows-Rechner von GitHub als einzelne `.exe` und startet sie zur Probe einmal. Bei einem Release wird sie automatisch angehängt.
- **Prüfungen auch unter Windows:** Bei jedem Push laufen alle Prüfungen zusätzlich auf Windows. Solange die Unterstützung im Aufbau ist, macht ein Fehlschlag dort den Push nicht rot.

### Geändert
- **Engines finden:** Unter Windows sucht Purelapse `ART-cli.exe`, `rawtherapee-cli.exe` und `darktable-cli.exe` nicht nur im Suchpfad, sondern auch in den üblichen Installationsordnern (`Program Files`, `%LOCALAPPDATA%\Programs`) – bei RawTherapee die neueste Version zuerst (5.10 vor 5.9).
- **Lange Befehlszeilen:** Windows erlaubt höchstens 32 767 Zeichen je Aufruf. Bei 900 Bildern mit langen Pfaden käme ART/RawTherapee darüber und startete gar nicht. Purelapse teilt die Bildliste dort auf mehrere Durchgänge nacheinander; unter Linux bleibt es bei einem Aufruf.
- **Kein Konsolenfenster:** Engines und FFmpeg starten unter Windows ohne eigenes Fenster – sonst blitzte bei jedem Aufruf eines auf.
- **VAAPI** ist unter Windows in der Codec-Liste gesperrt; die Liste bleibt vollständig, damit gespeicherte Einstellungen ihren Codec behalten.
- `Purelapse --version` nennt die Version und beendet sich – für die Startprobe beim Bauen.

### Behoben
- **Absturz beim Beenden (Speicherzugriffsfehler):** Wurde das Fenster geschlossen, während die Bildleiste noch Vorschaubilder las, wartete Purelapse nur eine Sekunde. Der Lader hatte aber alle Bilder schon eingereiht und las weiter, während Python schon aufräumte. Jetzt werden die noch nicht begonnenen Bilder gestrichen, und Purelapse wartet, bis die laufenden fertig sind.
- **darktable 5: Entflackern wirkungslos bzw. Einstellungen verloren.** Purelapse kannte nur die Belichtung in Version 6. In einem XMP aus darktable 5 (Version 7) konnte es den Wert nicht lesen und schrieb das Modul mit Grundwerten neu – Schwarzwert, Belichtungsausgleich und Lichterschutz des Nutzers gingen verloren, und die Belichtung der Keyframes floss nicht in die Bilder dazwischen. Jetzt bleibt das Modul in seiner Version, nur der Belichtungswert ändert sich. Neu angelegte Einträge bleiben Version 6; darktable 5 stuft sie beim Laden selbst hoch.
- **darktable 5: Weißabgleich sprang zwischen Keyframes.** Version 4 des Weißabgleichs war unbekannt; er schaltete deshalb in der Mitte hart um, statt weich überzublenden.
- **Keyframes aus darktable 4 und 5 gemischt:** Haben zwei Keyframes dasselbe Modul in verschiedenen Versionen, stuft Purelapse die ältere so hoch, wie darktable es beim Laden täte, und blendet weich über (vorher harter Wechsel „Modulversion“).
- **Jedes Bild doppelt auf Windows (und macOS):** Purelapse suchte `*.nef` und `*.NEF` getrennt. Unter Linux sind das verschiedene Dateien; Systeme, die Groß- und Kleinschreibung nicht unterscheiden, hätten für beide Muster dieselben Dateien geliefert. Die Suche führt jetzt jede Datei nur einmal.

### Intern
- Neue Prüfreihe `test_lightroom.py`: Begleitdatei und Erkennung, Lesen/Schreiben (Bewertung, Stichwörter, Kürzel bleiben), Überblenden von Zahlen, Weißabgleich, Kurven und Masken, Prüfsummen bleiben ungemischt, Schnelleinstellungen, und ein ganzer Ablauf: Pass 1 → Pass 2 Schritt 1 → nachgebauter Export mit Restflackern → Pass 2 Schritt 2 mit Video (Feinabgleich halbiert das Flackern mindestens), veralteter Export, fehlendes Bild, fehlende XMP.
- GitHub-Abläufe auf die Node-24-Fassungen umgestellt (`checkout@v5`, `setup-python@v6`, `upload-artifact@v6`).
- Pass 2: der Videobau ist als `_pass2_video()` herausgelöst und wird von RAW-Pass 2 und Lightroom gemeinsam genutzt.
- Neue Prüfreihe `test_dt5.py`: Belichtung 6/7 lesen und schreiben (Version und Nutzerfelder bleiben), Layouts der neuen Versionen, Weißabgleich 4 und gemischt 3+4 weich, Belichtung 6+7, Hochstufen der Dunstentfernung.
- Neue Prüfreihe `test_flatpak.py`: Erkennen in nachgebauten Flatpak-Ordnern, Aufruf mit `--command`, Ordnerfreigaben (ohne Doppelte, ohne Systemordner), Umgebungsvariablen.
- Modul-Layouts für darktable liegen jetzt je Version vor (`DT_LAYOUT_VERSIONEN`); Hochstufen nach `legacy_params()` von darktable (`DT_HOCHSTUFEN`).
- Neue Prüfreihe `test_windows.py` (läuft auf jedem System): Dateilisten ohne Doppelte, Engines in nachgebauten Installationsordnern, Teilen langer Befehlszeilen (keine Zeile zu lang, kein Bild verloren oder doppelt), Encoder je System, jeder Programmaufruf ohne Konsolenfenster.
- Prüfstand: Die nachgebauten Engines werden unter Windows über eine `.cmd`-Datei aufgerufen; Prüfungen, die `pgrep` oder Schreibschutz für Ordner brauchen, entfallen dort.

## [2.45.0-beta] – 2026-11-25

„Automatisch optimieren“ liefert jetzt ein gefälliges, fertiges Bild – mit wenigen Reglern, in allen drei Engines gleich. Dazu: Entflackern lässt sich abschalten, und bei 24-Stunden-Zeitraffern fällt die Nacht auf Wunsch aus dem Video.

**Hinweis:** Wer mit einer älteren Version einen Keyframe über die Schnelleinstellungen gespeichert hat, dessen Profil auf dem Weißabgleich der Kamera stand, hat dabei 6504 K als eigenen Weißabgleich gespeichert (siehe „Behoben“). Wurde das Bild dadurch orange oder blau: in der Engine für diesen Keyframe den Weißabgleich wieder auf „Kamera“ stellen – oder im Dialog eine passende Temperatur wählen.

### Neu
- **Grundschalter „Entflackern“ (Standard: an).** Ohne Haken baut Purelapse den Zeitraffer mit der Helligkeit, die die Kamera aufgenommen hat – Keyframes, Kamerafahrt, Stabilisierung, Telemetrie, Bewegungsunschärfe und Blenden wirken wie gewohnt.
  - JPG: kein Messen, kein Ausgleich.
  - RAW: Pass 1 heißt dann „Profile vorbereiten“ und misst nichts – jedes Bild bekommt sein vollständiges Profil mit Belichtung 0. Keyframes behalten, was an ihnen eingestellt ist; was ein früherer Pass 1 und die Nachkalibrierung beigesteuert hatten, wird herausgerechnet. Pass 2 entwickelt mit überblendeten Keyframes, ohne Nachkalibrierung, und kommt notfalls ohne Pass 1 aus.
  - Der Schalter wird je Ordner gemerkt. Pass 1 vermerkt, wie er lief (`Purelapse/purelapse_modus.json`): Der Schritt gilt nur als erledigt, wenn das zum Schalter passt, und ein Pass 2 mit Entflackern auf Profilen ohne bricht mit klarer Meldung ab, statt ein halb entflackertes Video zu liefern.
- **Nacht entfernen.** Für 24-Stunden-Zeitraffer: Bilder unterhalb einer einstellbaren Helligkeit kommen nicht ins Video.
  - Gemessen wird die Helligkeit der **Szene**: Bildhelligkeit verrechnet mit der Belichtung aus den EXIF-Daten (Zeit, Blende, ISO), in Blenden unter dem Tageslicht der Serie. So wird die Nacht auch erkannt, wenn die Kamera nachts länger belichtet hat und die Bilder kaum dunkler aussehen.
  - Im Diagramm stehen die Szenenhelligkeit und die Grenze als gestrichelte Linie, die sich mit der Maus verschieben lässt; die Nachtstrecken sind grau hinterlegt, ihre Kacheln in der Bildleiste abgeblendet. Unter dem Regler steht, wie viele Bilder wegfallen und wie lang das Video danach ist.
  - Damit es je Nacht genau einen Schnitt gibt, wird die Kurve vorher geglättet; kurze Ausreißer – ein Scheinwerfer in der Nacht, eine Wolke am Tag – gehen in ihrer Umgebung auf.
  - Mit Entflackern wird weiter die ganze Serie gemessen und entwickelt, damit der Verlauf in der Dämmerung stimmt; nur ins Video kommt die Nacht nicht. Ohne Entflackern wird die Nacht gar nicht erst entwickelt. Schnellvorschau, 5-Bilder-Vorschau und Rohfassung lassen sie ebenfalls aus.
  - Die Grenze wird je Ordner gemerkt.
- **Drei neue Schnelleinstellungen: „Lichter abdunkeln“, „Tiefen aufhellen“ und „Dynamik“.** Lichter und Tiefen wirken lokal: Ein heller Himmel bekommt wieder Zeichnung, ein dunkler Vordergrund öffnet sich, ohne dass der Kontrast im Kleinen verloren geht. Die Dynamik hebt blasse Farben stärker als satte und lässt Hauttöne und kräftige Farben nicht ins Grelle kippen. Jede Engine bekommt ihr eigenes Werkzeug:
  - ART: Tonwert-Equalizer (`[ToneEqualizer]`) und Dynamik in `[Saturation]`,
  - RawTherapee: `[Shadows & Highlights]` und `[Vibrance]`,
  - darktable: Modul „Schatten und Lichter“ (wird bei Bedarf angelegt, ohne eigene Wirkung, solange der Regler nicht bewegt ist) und die Dynamik der Farbbalance RGB.
  Die Werkzeuge packen verschieden stark zu; Purelapse rechnet die Reglerwerte je Engine so um, dass „Tiefen aufhellen 40“ überall ungefähr dasselbe bedeutet. Die Umrechnung stammt aus den Quelltexten der Programme.
- **Die Vorschau zeigt die neuen Regler sofort,** auch bevor die Engine ihr Bild geliefert hat. Die Näherung arbeitet wie die Engines mit einer kantenerhaltenden Maske – an harten Kanten (Zaunpfosten vor hellem Himmel) entstehen keine Höfe.

### Geändert
- **„Automatisch optimieren“ zielt auf ein gefälliges Ergebnis:** Erst werden die Lichter heruntergeholt und die Tiefen aufgehellt, dann bekommt der Mittelton mit etwas Kontrast wieder Biss, die Farbe kommt über die Dynamik statt über die Sättigung. Gemessen wird jeder Schritt an dem Bild, wie es nach den vorigen aussieht. Sicherungen für den Zeitraffer:
  - **Nachtszenen bleiben dunkel:** Ist der größte Teil des Bildes dunkel, hellt die Automatik die Tiefen nur wenig auf und nimmt den Kontrast zurück – ein Nachthimmel wird sonst grau und rauscht.
  - **Hohe ISO:** Ab ISO 1600 werden die Tiefen weniger aufgehellt, ab 3200 nur noch halb so stark.
  - Die Automatik rechnet einmal am Keyframe und schreibt feste Zahlen; zwischen den Keyframes wird überblendet. Nichts davon rechnet die Engine Bild für Bild neu – das würde flackern.
  - Der Weißabgleich bleibt wie bisher unberührt.
  Jede Entscheidung steht mit ihrer Messzahl im Tooltip des Hinweises.
- **darktable: Module, die nur in einem Keyframe stehen, werden weich überblendet.** Fehlte „Schatten und Lichter“ oder die Farbbalance RGB im Nachbar-Keyframe, schaltete das Modul bisher in der Mitte hart um – ein sichtbarer Sprung. Diese beiden Module lassen sich ohne Wirkung stellen; Purelapse blendet jetzt von dieser Nullstellung aus über. Die Warnung „nicht weich überblendbar“ entfällt dafür.

### Behoben
- **Echte Vorschau tieforange, Näherung normal – Weißabgleich der Kamera wurde überschrieben:** Steht im Profil der Weißabgleich der Kamera, ist die Temperatur in der Datei nur ein Platzhalter – RawTherapee schreibt dort immer 6504 K. Die Schnelleinstellungen hielten diesen Wert für eingestellt, weil er von 5500 K abweicht, hakten „Farbtemperatur“ an und schrieben ihn als eigenen Weißabgleich ins Profil. Ein Kunstlichtbild (rund 3000 K) wurde dadurch wie Tageslicht behandelt und tieforange, während die Näherung den Kamera-Weißabgleich zeigte. Jetzt ist der Weißabgleich nur angehakt, wenn das Profil wirklich einen eigenen hat. Ausgangswert des Reglers ist die Temperatur, die die Kamera eingestellt hatte: berechnet aus den Kanalfaktoren und der Farbmatrix im RAW, so wie die Engines es tun (Gegenprobe mit der Matrix der Nikon D750: Tageslicht 5500 K, Glühlampe 2900 K).
- **„Automatisch optimieren“ maß am falschen Bild:** Die Vorschläge wurden an der Näherung aus dem RAW gemessen. Die kennt weder die Belichtung aus dem Deflicker noch Tonkurve und Farben der Engine – im echten Bild gerieten die Vorschläge deshalb oft zu hell oder zu dunkel. Mit eingeschalteter echter Vorschau lässt die Automatik die Engine jetzt zuerst das Ausgangsbild entwickeln (ihre Regler auf neutral, Weißabgleich und Lichter-Rekonstruktion wie eingestellt) und misst daran. Ohne Engine bleibt es bei der Näherung. Die erste Zeile der Begründung nennt, woran gemessen wurde.
- **−, + und „neutral“ blieben grau:** Setzte „Automatisch optimieren“, „Von anderem Keyframe übernehmen“ oder „Zurücksetzen“ einen Regler, wurde zwar das Häkchen gesetzt und der Schieber frei, die drei Knöpfe daneben blieben aber gesperrt. Jetzt folgen Schieber und Knöpfe immer dem Häkchen.
- **„Automatisch optimieren“ hing vom vorigen Stand ab:** Regler, die die Automatik beurteilt, aber nicht verstellt – etwa die Sättigung neben der Dynamik –, blieben auf dem Wert stehen, den man vorher von Hand eingestellt hatte. Eine Sättigung von +100 blieb so neben dem Vorschlag stehen. Jetzt stellt die Automatik solche Regler auf neutral und sagt das im Hinweis; zweimal optimieren ergibt dasselbe. Weißabgleich und Grünabgleich bleiben wie bisher unberührt.

### Intern
- Neue Prüfreihe `test_nacht_entflackern.py`: Szenenhelligkeit mit fester Belichtung und mit Belichtungsautomatik, Nachtmaske samt Ausreißern; JPG ohne Entflackern (Flackern bleibt) und mit Nacht (fehlt im Video, Rest entflackert); RAW: Pass 1 ohne Entflackern (Keyframe behält seine eigene Belichtung, zweiter Lauf ändert nichts mehr), Pass 2 mit Entflackern auf Profilen ohne bricht ab, Pass 2 ohne entwickelt die Nacht nicht und läuft auch ohne Pass 1; Oberfläche: Schalter je Ordner, Schrittleiste, abgeblendete Kacheln, Grenzlinie und Regler gekoppelt.
- `test_echt.py`: Kamera-Weißabgleich bleibt unangehakt, Ausgangswert aus dem RAW; Temperatur aus Kanalfaktoren und Farbmatrix (Tageslicht, Glühlampe, Rückrechnung); Automatik misst am Bild der Engine – bei viel dunklerem Engine-Bild fällt die Helligkeit höher aus als an der Näherung.
- `test_echt.py`: Automatik im Dialog – Knöpfe passend zum Häkchen, von Hand verstellte Regler auf neutral, zweimal optimieren ergibt dasselbe, Zurücksetzen. Mit dem alten Stand schlagen 9 Prüfungen fehl.
- Neue Prüfreihe `test_tiefen_lichter.py`: Schlüssel und Umrechnung je Engine samt Rücklesen, die Nullstellung des neu angelegten darktable-Moduls Byte für Byte, weiches Überblenden eines Moduls, das nur in einem Keyframe steht, Richtung und Hoffreiheit der Näherung, Dynamik (blasse Farben gewinnen mehr als satte, Grau bleibt grau) und die Automatik (Nacht, hohe ISO, Grenzen, gesperrte Regler).
- `test_auto.py`, `test_keyframe.py`, `test_dt_b5.py`, `test_ablauf.py` auf die elf Regler umgestellt.
- Die nachgebauten Engines schreiben die neuen Sektionen wie die echten (ART 1.26, RawTherapee 5.10). Der Prüfstand verwirft beim Start Basisprofile früherer Läufe, damit nicht gegen einen alten Stand der nachgebauten Engine geprüft wird.

## [2.44.1-beta] – 2026-11-25

Korrektur zu 2.44.0: Die Entflackerung bleibt auch bei viel Ausgebranntem stabil – etwa bei Kerzenlicht oder Lampen im Bild, zumal mit Kamerafahrt.

### Behoben
- **Nachkalibrierung lief bei viel Ausgebranntem weg – Video flackerte trotz Entflackerung:** Brennt in einer Serie fast überall irgendwann etwas aus (Kerzen, Lampen, helle Flächen; bei einer Kamerafahrt wandern sie zudem durchs Bild), entschied bisher jedes Bild selbst, welche Bereiche es misst. Wurde ein Bild heller gemacht, brannte mehr aus, fiel aus der Messung heraus – und das Bild maß sich dunkler. Die Nachkalibrierung machte es daraufhin noch heller, bis zum Anschlag von ±0,5 EV. Gesehen in einem Kerzenlicht-Zeitraffer mit Slider: einzelne Bilder sprangen um fast eine Blende, mit einem oder zwei Keyframes gleichermaßen. Jetzt vergleicht die Messung in diesem Fall jeden Bereich mit demselben Bereich der Nachbarbilder und nimmt je Bild den Median dieser Verhältnisse. Ein heller gemachtes Bild misst sich damit heller, gleich welche Bereiche dabei ausbrennen.
- **Alte Nachkalibrierung wurde weitergetragen:** Die Korrekturen der Nachkalibrierung (`purelapse_calib.json`) blieben auch nach einem neuen Pass 1 stehen und wurden in jeden weiteren Lauf eingerechnet – fehlerhafte Werte wurde man so nicht mehr los. Pass 1 verwirft sie jetzt, denn sie gehören zur vorigen Messung, und meldet das im Protokoll.
- **Keyframes kurz doppelt gezählt:** Beim Neu-Einlesen der Bildleiste konnten Bilder des vorigen Ladelaufs noch nachträglich ankommen und wurden vor die neuen gehängt – aus 2 Keyframes wurden kurz 4, und Bildleiste und Diagramm passten nicht mehr zueinander. Jetzt nimmt die Bildleiste nur noch, was vom aktuellen Ladelauf stammt.
- **„Ordner öffnen“ nach einem Ordnerwechsel:** Der Knopf öffnete weiter den Ausgabeordner des letzten Laufs – auch wenn inzwischen ein anderer Bilderordner geladen war. Jetzt gehört der zuletzt erzeugte Ausgabeordner zum Bilderordner und wird beim Wechsel vergessen. Ohne Lauf öffnet der Knopf den Ordner `Purelapse` im Bilderordner, solange es ihn noch nicht gibt den Bilderordner selbst.

### Intern
- Neue Prüfreihe `test_messung_lichter.py`: Serie mit Kamerafahrt, in der kaum ein Bereich in allen Bildern frei bleibt – heller und dunkler gemachte Bilder müssen sich in die richtige Richtung messen, die Nachkalibrierung darf nicht weglaufen. Mit dem alten Stand schlagen 8 Prüfungen fehl.
- `test_kf_engine.py`: Nachzügler eines abgelösten Laders verändern weder Bildleiste noch Zähler noch Keyframe-Linien.
- `test_ordner.py`: Pass 1 verwirft eine vorhandene Nachkalibrierung; „Ordner öffnen“ nach einem Lauf, nach dem Wechsel in einen anderen Ordner und zurück.

## [2.44.0-beta] – 2026-11-22

Ein ruhigeres, professionelleres Erscheinungsbild nach dem Vorbild von DaVinci Resolve – und die Ordnerwahl zeigt jetzt alle Bilder eines Ordners als scrollbares Raster.

### Neu
- **Ordnerwahl: alle Bilder als scrollbares Raster.** Statt sechs ausgewählter Vorschauen zeigt der Dialog jetzt jedes Bild des Ordners. Geladen werden nur die Kacheln, die gerade zu sehen sind (plus eine Zeile Vorlauf) – beim Scrollen kommen die nächsten nach, beim Wechsel des Ordners bricht das Laden sofort ab. Das Durchklicken bleibt so bei 50 wie bei 5000 Bildern flüssig. Ein Tooltip nennt Nummer und Dateinamen.

### Geändert
- **Ruhigeres dunkles Erscheinungsbild nach dem Vorbild von DaVinci Resolve:** neutrale Grautöne ohne Blaustich, Trennlinien dunkler als die Flächen (Bereiche wirken eingelassen statt umrandet), Eingabefelder dunkler als ihre Umgebung, kleinere Eckenradien und etwas kompaktere Abstände. Beschriftungen sind gedämpft, Weiß bleibt dem Wichtigen vorbehalten.
- Schrittleiste: Der aktive Schritt wird nicht mehr ganz eingefärbt, sondern heller hinterlegt mit einer farbigen Unterkante; die übrigen Schritte zeigen ihre Farbe nur als schmale Linie. Die Schrittfarben sind etwas gedämpft.
- Das helle Farbschema behält seine Farben und übernimmt die kleineren Radien und Abstände.

### Intern
- `test_ordnerwahl.py` neu gefasst: sichtbarer Bereich des Rasters (auch bei 5000 Bildern gleich viele Kacheln), Wunschliste des Laders samt Ersetzen während des Ladens, Nachladen beim Scrollen, kein Bild aus dem vorigen Ordner.

## [2.43.1-beta] – 2026-11-22

Korrektur zu 2.43.0: Keyframes stimmen nach einem Wechsel der Engine wieder überall überein.

### Behoben
- **Keyframes nach einem Engine-Wechsel:** Ob ein Bild Keyframe ist, hängt von der Engine ab – bei RawTherapee und ART zählt auch der Eintrag im Profil, bei darktable nur der Stern in der `.xmp`. Nach dem Umschalten rechneten Zähler und Entwicklung schon mit der neuen Engine, die Sterne in der Bildleiste zeigten noch den alten Stand. So stand oben „8 bearbeitete Keyframes“, der Filter zeigte 4, und vier Bilder wurden als Keyframe entwickelt, ohne dass man es sah. Jetzt liest die Bildleiste ihre Sterne beim Engine-Wechsel neu, meldet Abweichungen im Protokoll und schreibt dabei nichts in die Dateien.
- Vorschau mit der Engine: Nach einem Abbruch fasst das Aufräumen des Arbeitsordners kurz nach, falls die Engine noch an ihren Dateien hängt.

### Intern
- Neue Prüfreihe `test_kf_engine.py`: Bildleiste, Filter, Zähler und Dateien stimmen nach dem Wechsel zwischen darktable und RawTherapee überein; das Abgleichen schreibt keine Datei.
- Prüfstand: Pakete, die mit `pip install --user` unter `~/.local` liegen (etwa OpenCV), finden jetzt auch die nachgebauten Engines. Vorher scheiterten auf solchen Rechnern acht Prüfreihen, obwohl das Programm selbst in Ordnung war.
- `tests/alle.py` wertet jetzt auch Prüfreihen als fehlgeschlagen, die ihre Fehler nur in der letzten Zeile melden („… 2 fehlgeschlagen“). Dabei fiel eine veraltete Erwartung in `test_schnell.py` auf: Das Video der Schnellvorschau liegt jetzt richtig im Ordner `Purelapse`.
- Prüfstand: Die Codec-Prüfung gibt jetzt selbst vor, dass NVIDIA fehlt – auf Rechnern mit NVIDIA-Grafikkarte schlug sie sonst fehl, obwohl der Codec zu Recht wählbar blieb. Zwischendateien legt der Prüfstand in einen eigenen Ordner statt ins allgemeine `/tmp`, damit ein gleichzeitig offenes Purelapse die Zählung nicht stört. Ebenso zählt die Prüfung „keine Engine läuft nach dem Abbruch weiter“ nur noch die nachgebaute Engine des Prüfstands, nicht ein echtes RawTherapee, das nebenher arbeitet.

## [2.43.0-beta] – 2026-11-22

Ordnerwahl mit Vorschau der Bilder, und alles, was Purelapse erzeugt, liegt
jetzt geordnet im Unterordner „Purelapse“ statt lose zwischen den Bildern.

### Neu
- **Ordnerwahl mit Vorschau:** Der Dialog „Zeitraffer-Ordner wählen“ zeigt
  rechts, was im markierten Ordner liegt: Anzahl und Art der Bilder, erstes
  und letztes Bild und sechs über die Serie verteilte Vorschauen. Bei RAW
  werden die eingebetteten Vorschaubilder der Kamera gelesen, im
  Hintergrund – das Durchklicken bleibt flüssig. Unter 50 Bildern steht ein
  Hinweis. Der Dialog ist größer als bisher, etwa 70 % von Breite und Höhe
  des Hauptfensters.

### Geändert
- **Eigener Ordner „Purelapse“ im Bilderordner:** Videos, entwickelte Bilder
  (`Deflickered_JPG`), Messwerte (`purelapse_deflicker.json`,
  `purelapse_calib.json`, `purelapse_result.json`) und die Protokolle des
  Diagnose-Modus liegen nicht mehr lose zwischen den Bildern, sondern im
  Unterordner `Purelapse`. Neben den Bildern bleiben nur die Begleitdateien
  der Engine (`.arp`, `.pp3`, `.xmp`), weil ART, RawTherapee und darktable
  sie dort erwarten.
- **Ältere Ordner werden umgeräumt:** Beim Öffnen eines Ordners – und beim
  Start eines Auftrags aus der Warteschlange – verschiebt Purelapse die
  losen Dateien älterer Versionen einmalig in den Ordner `Purelapse` und
  meldet das im Protokoll. Fremde Dateien bleiben unberührt; liegt im
  Ordner `Purelapse` schon eine gleichnamige Datei, wird nichts
  überschrieben.
- Speicherort „1. Quell-Ordner (Bilder)“ heißt jetzt „1. Purelapse-Ordner im
  Bilderordner (empfohlen)“. Übergeordneter, Programm- und eigener Ordner bleiben
  wählbar. „Ordner öffnen“ zeigt auf den Purelapse-Ordner.
- „Zurücksetzen“ sucht an der neuen Stelle und räumt den Ordner `Purelapse`
  weg, wenn er danach leer ist.

### Intern
- Neue Prüfreihe `test_ordnerwahl.py` (Bilder finden, Auswahl über die
  Serie, Vorschaubilder für RAW und JPG, Lader im Hintergrund).
- Neue Prüfreihe `test_ordner.py`: Ablage bei RAW und JPG, mit und ohne
  Diagnose-Modus, eigener Speicherort, Umräumen alter Ordner (auch ohne
  Überschreiben), Startdialog und Zurücksetzen.

### Webseite
- Technik-Bereich: neuer Abschnitt zur Ablage im Ordner `Purelapse`.
- **Mastodon:** Link auf [@purelapse@mastodon.social](https://mastodon.social/@purelapse)
  in der Fußzeile, mit `rel="me"` – damit bestätigt Mastodon die Webseite
  im Profil mit einem grünen Häkchen.

## [2.42.2-beta] – 2026-11-21

Englische Oberfläche ohne deutsche Reste und ein abgedunkelter Hintergrund,
solange ein Dialog im Vordergrund steht.

### Neu
- **Hintergrund abgedunkelt bei Dialogen:** Solange ein Fenster im
  Vordergrund auf eine Eingabe wartet – Startdialog, Einstellungen,
  Keyframe-Dialog, Rückfragen, Meldungen, Dateiauswahl –, liegt über dem
  Hauptfenster ein Schleier, der sanft einblendet. Der Blick geht zum
  Dialog, und man sieht sofort, dass das Fenster dahinter gerade gesperrt
  ist. Im hellen Farbschema ist der Schleier leichter. Nicht modale
  Fenster wie die Warteschlange dunkeln nicht ab.

### Behoben
- **Englische Oberfläche ohne deutsche Reste:** Bei Sprache Englisch kamen
  noch etliche Texte auf Deutsch:
  - die Statuszeile während der Arbeit („Analysiere RAWs“, „Entwicklung“,
    „Nachkalibrierung“, „Schreibe Sidecar …“, „Suche defekte Pixel“) und
    der Zähler im Ladeschirm („5 von 56“),
  - alle Fertig-Meldungen („Fertiges Video“, „Pass 1 abgeschlossen …“,
    „Rohfassung fertig“, „Entflackerte JPGs liegen in“) – und damit auch
    der Text der **Telegram-Nachricht**,
  - die Fehlertexte der Telegram-Anbindung, Dialogtitel der Dateiauswahl,
    einige Warnungen und Protokollzeilen,
  - die Begründungen der automatischen Schnelleinstellungen und die
    Befunde der Profilprüfung,
  - die Tooltips von Erstes/Letztes Bild, Startbild/Endbild, Basisprofil,
    Diagnose-Modus, 16-Bit-Zwischenbildern und Schnellvorschau, die
    Auswahlliste Motion Blur sowie Hilfetext und Platzhalter für Telegram.
- **Tooltips zeigten „\n“:** Bei acht Tooltips (u. a. Engine, Hotpixel,
  Vorschau, Warteschlange) stand statt eines Zeilenumbruchs ein sichtbares
  „\n“ – in beiden Sprachen.

### Intern
- Neue Prüfreihen `test_englisch_oberflaeche.py` (Statuszeile,
  Fertig-Meldungen, Telegram, Tooltips und Listen in Englisch) und
  `test_abdunkeln.py` (Schleier bei modalen Fenstern, verschachtelte
  Dialoge, Ladeschirm, Dateidialoge, Farbschema).

### Webseite
- **Weltkarte „Purelapse in aller Welt“:** Besucher setzen einen Pin mit
  Reaktion und Engine, der Ort wird schon im Browser auf etwa 50 km
  gerundet. Gespeichert wird über einen Cloudflare Worker mit D1-Datenbank
  (Hoheitsgebiet EU); ein Pin je Besucher und Tag, Bot-Schutz mit Cloudflare
  Turnstile, der erst beim Setzen eines Pins lädt. Keine IP-Adressen, keine
  fremden Kartenkacheln – die Karte ist eine eigene Punktgrafik. Quelltext
  und Prüfung in `karte/`.
- **Auffindbarkeit in Suchmaschinen:** `robots.txt` und `sitemap.xml`
  (mit Sprachzuordnung Deutsch/Englisch), strukturierte Daten
  (`SoftwareApplication`) auf der Startseite. Die automatische
  Sprachweiterleitung der deutschen Seiten gilt nicht mehr für
  Suchmaschinen – bisher landete der Google-Crawler mit englischer
  Browsersprache immer auf der englischen Seite, die deutschen Seiten
  wurden dadurch womöglich nicht erfasst.
- **Neue Projektadresse:** Purelapse liegt jetzt in der GitHub-Organisation
  `purelapse` (github.com/purelapse/purelapse). Alle Links auf der Webseite
  und in den READMEs zeigen dorthin; alte Links leitet GitHub weiter.
- **Neues Vergleichsvideo in 4K:** Die zweite Serie (Sonnenuntergang am
  Meer) ersetzt das bisherige Video. Links mit den Standardeinstellungen
  von darktable entwickelt, rechts nach Purelapse; die Trennlinie liegt auf
  dem Stromboli, wo die Sonne untergeht. 3840 × 2160, 50 fps, für das Netz
  neu kodiert (H.264, zwei Durchgänge).

## [2.42.1-beta] – 2026-11-20

Fehlerbehebung für 2.42.0. Wer mit 16-Bit-Zwischenbildern arbeitet, sollte
umsteigen.

### Neu
- **Eingestellte Engine immer sichtbar:** Rechts in der Zeile unter dem
  Ordnerpfad steht „Engine: ART“, „Engine: RawTherapee“ bzw. „Engine:
  Darktable“, bei JPG-Serien „JPG · ohne Engine“. Fehlt bei RAW das
  Programm der Engine, steht dort eine Warnung. Ein Klick öffnet die
  Einstellungen.

### Behoben
- **16-Bit-Zwischenbilder mit Telemetrie-Overlay brachen ab** („img.depth() ==
  CV_8U in function 'putText'“), und zwar erst nach der Entwicklung, beim
  Rendern des Videos. OpenCV zeichnet Text nur in 8-Bit-Bilder. Die Zeile wird
  jetzt als 8-Bit-Maske gezeichnet und in das 16-Bit-Bild übertragen –
  Ergebnis wie bei 8 Bit. Die entwickelten Bilder bleiben erhalten; ein
  erneuter Start von Pass 2 rendert nur noch das Video.
- **Astro-Clean mit 16-Bit-Zwischenbildern:** Die Schwelle (30 Stufen) galt
  auch für 16 Bit, wo 30 von 65 535 Stufen Rauschen sind – nahezu jeder
  Bildpunkt wäre durch den Mittelwert der Nachbarbilder ersetzt worden. Sie
  wird jetzt mitskaliert.
- **Hinweis nach Pass 1 bei ausgefressenen Lichtern** war seit 2.42 falsch:
  Er behauptete, die Messung falle dort zu schwach aus, und empfahl einen
  Messbereich ohne Himmel. Seit 2.42 lässt die Messung ausgebrannte Stellen
  aus. Jetzt ein Hinweis statt einer Warnung: der Deflicker ist nicht
  betroffen, gegen eine rosa Sonne hilft „Lichter rekonstruieren“.
- Ebenso der Hinweistext am Lichter-Feld („in diesen Bildern unterschätzt die
  Messung die wahre Belichtung“).
- Hinweis zur Engine-Auswahl: Bei Darktable stand noch, Purelapse ergänze nur
  ein eigenes Belichtungs-Modul. Seit 2.42 schreibt es in die wirksame
  Belichtung und überträgt den Modulstapel der Keyframes.
- Hinweis „Parallele Prozesse“: „gilt nicht für Darktable“ stimmte nicht
  mehr. Die Einstellung gilt auch dort, begrenzt auf 4 Prozesse.

### Intern
- Neue Prüfung: Engine-Schild für alle Engines, JPG, fehlendes Programm
  und beide Sprachen.
- Neue Prüfung: Pass 2 mit 16-Bit-Zwischenbildern, Telemetrie, Astro-Clean,
  Motion Blur und Blende; Telemetrie und Astro-Clean in 8 und 16 Bit
  verglichen.

### Webseite
- Stand 2.42 und neuer Bereich „Technik“ (Deutsch und Englisch): alle
  Funktionen mit Rechenwegen, Grenzwerten, Engine-Aufrufen und Dateien, in
  16 aufklappbaren Kapiteln.
- Neue Seite „Versionen“ (`versionen.html` / `versions.html`) mit den
  wichtigsten Änderungen jeder Version ab 2.39, verlinkt aus Navigation,
  Download-Bereich und Fußzeile. Wird bei jedem Release ergänzt.

## [2.42.0-beta] – 2026-11-20

### Wichtig beim Umstieg
- **Eine Konfigurationsdatei:** Purelapse legt seine Einstellungen nur noch
  in `~/.config/purelapse/purelapse.json` ab, statt in bis zu 16 Einzeldateien
  `~/.purelapse_*` im Benutzerordner. Die alten Dateien werden beim ersten
  Start übernommen und danach entfernt. Die Datei ist nur für den Benutzer
  lesbar (sie enthält den Telegram-Token). Selbst erzeugte Basisprofile der
  Engines liegen jetzt im Datenordner (`~/.local/share/purelapse`).
- **Deflicker-Messung geändert:** Ausgebrannte Flächen (Sonne, Lampen)
  zählen nicht mehr mit (siehe unten). Bei Sequenzen mit Sonne fällt die
  Korrektur dadurch anders – richtiger – aus; Pass 1 und Pass 2 neu laufen
  lassen, statt alte Profile weiterzuverwenden.

### Bildqualität
- **Sonne und ausgebrannte Lichter:** Ausgebranntes bleibt gleich hell, egal
  wie die Kamera belichtet, und zog den Messwert zu sich – die Korrektur
  fiel zu schwach aus. Pass 1 lässt jetzt Bildpunkte weg, die auf dem
  Sensor ausgebrannt sind (plus einen schmalen Saum), und rechnet in 32 statt
  64 Bit (halber Speicher je Mess-Thread). Auf dem Prüfstand sank das
  sichtbare Restflackern mit Sonne von 0,011 EV (kleine Sonne) bzw. 0,05 EV
  (große Sonne) auf 0,0005 EV; ohne Sonne bleibt alles, wie es war. Auch im
  JPG-Ablauf: 0,025 → 0,0045 EV.
- **Nachkalibrierung bestimmt Ausgebranntes für die ganze Sequenz:** Im
  fertigen Bild hängt „ausgebrannt“ von der Korrektur ab (eine abgedunkelte
  Sonne ist grau statt weiß). Bild für Bild entschieden, „korrigierte“ die
  Nachkalibrierung dadurch Flackern, das es nicht gab, und machte es
  sichtbar (Prüfstand: 0,0002 → 0,0096 EV). Jetzt zählen nur Bereiche, die
  in keinem Bild der Sequenz ausbrennen; in allen 32 geprüften
  Kombinationen bleibt das Ergebnis bei 0,0002–0,0006 EV.
- **Kamerafahrt mit Bruchteilen von Bildpunkten:** Der Ausschnitt wurde auf
  ganze Bildpunkte gerundet, Breite und Höhe einzeln – langsame Fahrten
  ruckelten (Sprünge von 0,5 Bildpunkten) und das Seitenverhältnis
  „atmete“. Jetzt wird passend weichgezeichnet und genau abgetastet:
  gleichmäßige Bewegung (±0,013 Bildpunkte), die Schärfe schwankt nicht im
  Takt der Bildpunkte (0,1 %), gleich schnell wie vorher.
- **Sanftes Anfahren und Abbremsen** der Kamerafahrt (je 10 % der Laufzeit)
  statt schlagartigem Start und Halt.
- **Videofarben nach BT.709:** FFmpeg rechnete nach der Norm für
  Standard-Definition um und kennzeichnete nichts; Player gingen von HD aus,
  Grün- und Rottöne waren leicht verschoben. Jetzt BT.709, im Video
  gekennzeichnet.
- **Encoder gründlicher:** x264/x265 „slow“ statt „fast“, NVIDIA „p6“ statt
  „p4“, Intel QuickSync „slow“ – bessere Qualität bei gleicher Stufe.
- **HEVC 10 Bit** (CPU und NVIDIA) als neue Codecs – weniger Stufen in
  Himmelsverläufen.
- **16-Bit-Zwischenbilder (TIFF)** als Option in den Einstellungen: Die
  Engine entwickelt in Pass 2 nach 16-Bit-TIFF, das Video wird durchgehend
  in 16 Bit gerechnet. Braucht ein Vielfaches an Platz (bei 24 Megapixeln
  etwa 120 MB je Bild); Purelapse prüft vorher, ob er reicht. Wer
  umschaltet, bekommt die Bilder neu entwickelt.
- **Nachmessung genauer:** Die entwickelten Bilder wurden vor der Messung
  ohne Mittelung auf 320 Punkte Breite verkleinert – Sterne und feine
  Details erzeugten Messrauschen. Jetzt zählt jeder Bildpunkt, exakt
  gerechnet.
- **Bewegungsunschärfe** mittelt in 32 Bit und rundet, statt abzuschneiden.

### Darktable
- **Hotpixel-Korrektur wirkt jetzt** (Modul „Hotpixel“, wird bei Bedarf
  angelegt – auch in den Keyframes). Vorher wirkungslos.
- **Schnelleinstellungen für Darktable:** Helligkeit, Kontrast, Sättigung
  (Farbbalance RGB) und Schärfe. Weißabgleich und Entrauschen fehlen bewusst:
  Darktable speichert dort kameraabhängige Werte, die sich ohne die
  Farbmatrix der Kamera nicht berechnen lassen.
- **Echte Vorschau mit darktable-cli** in den Schnelleinstellungen.
- **darktable-cli parallel:** bis zu 4 Prozesse gleichzeitig, jeder mit
  eigenem Konfigurationsordner (darktable-cli sperrt seine
  Preset-Datenbank). Die Einstellungen und Presets des Nutzers werden
  übernommen. Nebenbei läuft Pass 2 jetzt auch bei geöffnetem darktable.
- Frische Profile aus Pass 1 behalten Darktables Grundeinstellungen
  (`auto_presets_applied`); nur aus Keyframes übernommene Stapel gelten als
  fertig.

### Neu
- **Protokoll vollständig zweisprachig:** 57 Meldungen, die auch in der
  englischen Oberfläche deutsch waren, gibt es jetzt auf Englisch.
- Die Knöpfe oben (Ordner wählen, Aktualisieren, Zurücksetzen,
  Einstellungen) sind jetzt Symbole; der Name steht im Hinweis beim
  Darüberfahren. Die Symbole wechseln mit dem Farbschema.
- Die Schrittknöpfe (Bilder laden, Helligkeit glätten, …) sind im unteren
  Fünftel in ihrer Farbe gefüllt statt nur mit einem dünnen Rand.
- Darktable-Keyframes übertragen jetzt den kompletten Modulstapel in die
  Bilder dazwischen, nicht nur die Belichtung. Zahlenwerte – Weißabgleich,
  Farbkalibrierung, Schärfe, Farbbalance RGB (Sättigung, Farbtöne auf dem
  kürzeren Weg um den Farbkreis), Filmic, Sigmoid, Tonwert-Equalizer,
  lokaler Kontrast und rund 60 weitere Module – werden weich überblendet.
  Schalter, Auswahllisten, Masken und Module, die nur in einem Keyframe
  vorkommen, kommen vom näheren Keyframe; Purelapse meldet sie vorher.
  Die Parameter-Layouts stammen aus dem Quelltext von darktable 4.6.1 und
  werden vor jeder Überblendung über Modulversion und Größe geprüft.
- Vor der Verteilung steht im Protokoll, welche Module aus den Keyframes
  übernommen und welche überblendet werden.
- Hinweis auf der Keyframe-Seite: in allen Keyframes dieselben Module
  verwenden (Verlauf kopieren mit Strg+Umschalt+C / Strg+Umschalt+V).
- Hinweis für Darktable: Darktable liest .xmp-Dateien nur beim ersten
  Import. Auf der Seite „Keyframes bearbeiten“ und beim ersten gesetzten
  Stern steht jetzt, wie Darktable die Sterne aus Purelapse übernimmt.

### Behoben
- **Geisterschrift:** Mit Bewegungsunschärfe und Telemetrie geriet der Text
  in den Bildpuffer und tauchte in den nächsten gemittelten Bildern als
  Schatten wieder auf.
- **Schreibfehler werden gemeldet:** Konnte ein ART/RawTherapee-Profil nicht
  geschrieben werden (Platte voll, keine Rechte), stand das nur auf der
  Konsole – das Video wurde ohne diese Korrektur gerendert. Jetzt hält der
  Lauf mit einer Meldung an. Ebenso bei den Deflicker-Basiswerten und der
  Kalibrierung.
- **darktable-cli kann nicht mehr hängen:** Zeitlimit von 10 Minuten je
  Bild; ein Abbruch beendet laufende Prozesse sofort (vorher wartete
  Purelapse das laufende Bild ab).
- **Dateien werden atomar geschrieben** (erst daneben, dann in einem Schritt
  an ihren Platz): Sidecars, Darktable-XMPs, Messdateien, Konfiguration.
  Bricht der Rechner mitten im Schreiben ab, bleibt die alte Fassung stehen.
- **Kein Hänger beim Ordnerwechsel:** Purelapse wartete unbegrenzt auf den
  Vorschau-Lader des alten Ordners; jetzt höchstens 0,3 s, der Rest läuft
  stumm im Hintergrund aus.
- Darktable-Hinweis in den Einstellungen war seit 2.40 veraltet („ändert
  nur die Belichtung“).
- Darktable: Der Deflicker-Wert landete in einer zweiten Belichtungsinstanz
  mit derselben Priorität wie Darktables eigene. Darktable fasst beide
  zusammen, der spätere Eintrag gewinnt – auf bearbeiteten Keyframes war
  der Deflicker-Wert dadurch wirkungslos. Purelapse schreibt jetzt, wie bei
  ART, in die wirksame Belichtungsinstanz; die eigene Belichtungsänderung
  des Nutzers bleibt als Abstand erhalten.
- Darktable: Belichtung wird auch bei benutzerdefinierter Modul-Reihenfolge
  geschrieben (vorher übersprungen).
- Darktable: Fehlen die XMP-Begleitdateien, bricht Pass 1 jetzt sofort mit
  einer Erklärung ab statt nach der ganzen Messung mit „Errno 2“.
- Fehlermeldungen erscheinen in der eingestellten Sprache (vorher immer
  Deutsch).
- Keyframe-Sterne: In einer vorhandenen XMP (z. B. von Darktable) wird nur
  noch die Bewertung geändert. Vorher wurde sie bei ART/RawTherapee durch
  eine Minimaldatei ersetzt, und bei Darktable ohne XMP wurde gar nichts
  geschrieben.
- Ein Stern schreibt bei Darktable kein Belichtungsmodul mehr in den
  Verlauf.

### Intern
- **Eine Videostrecke statt zwei:** JPG-Ablauf und RAW Pass 2 hatten fast
  gleiche, getrennt gepflegte Schleifen. Laden, Ablegen, Stabilisieren und
  Bildausschnitt laufen jetzt in mehreren Threads voraus; EXIF-Daten werden
  zwischengespeichert statt je Bild neu aus der RAW gelesen.
- **Aufgeteilt:** Texte der Oberfläche (`purelapse_texte.py`) und
  Erscheinungsbild (`purelapse_design.py`) liegen in eigenen Dateien.
- **Prüfungen im Repository:** `tests/` mit rund 3000 Prüfungen und
  nachgebautem Qt, rawpy und Engines; GitHub prüft jeden Push mit Python
  3.10 und 3.12 (`.github/workflows/pruefung.yml`).
- Lauffähig ab Python 3.9; unnötige Importe und Formatierungen entfernt.
- Verworfen nach Messung: JPEGs verkleinert zu dekodieren (schneller, aber
  um bis zu 0,08 EV verfälscht) und eine Lanczos-Abbildung für die
  Kamerafahrt (zehnmal langsamer, Schärfe schwankte um 15 %).

## [2.39.0-beta] – 2026-11-18

Erste oeffentliche Testversion.

### Enthalten
- Deflicker fuer RAW (ART, RawTherapee, Darktable) in zwei Durchgaengen:
  Pass 1 misst die RAWs in linearem Licht, Pass 2 entwickelt, misst das
  Ergebnis nach und kalibriert, bis das Restflackern unter 0,008 EV liegt.
- Deflicker fuer JPG-Serien in einem Durchgang.
- Keyframes mit weicher Ueberblendung; Schnelleinstellungen (Weissabgleich,
  Helligkeit, Kontrast, Saettigung, Schaerfe, Entrauschen, Lichter-
  Rekonstruktion) mit echter Vorschau durch die Engine.
- Schnellvorschau aus den eingebetteten Kamerabildern.
- Start- und Endbild, Messbereich (ROI), 16:9-Kamerafahrt, Motion Blur,
  Stabilisierung, Astro-Clean, Telemetrie-Overlay.
- Videoausgabe ueber FFmpeg: H.264/H.265 (CPU, NVIDIA, Intel QuickSync,
  VAAPI) und ProRes; Codec-Selbsttest vor jedem Lauf.
- Parallele Entwicklung und Messung auf mehreren Kernen.
- Warnungen fuer Luecken in der Sequenz, ausgebrannte und rosa verfaerbte
  Lichter.
- Warteschlange, Telegram-Benachrichtigung, Ablaufanzeige mit Zeiten,
  Protokoll mit Zeitstempeln, helles und dunkles Design, Deutsch/Englisch.
- AppImage fuer Linux

### Bekannte Einschraenkungen
- Darktable: Weißabgleich und Entrauschen gibt es in den
  Schnelleinstellungen nur für ART und RawTherapee (seit 2.42).
