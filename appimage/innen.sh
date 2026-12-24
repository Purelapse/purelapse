#!/usr/bin/env bash
# Laeuft IM Bau-Container (siehe build_appimage.sh), nicht direkt aufrufen.
set -euo pipefail
cd /src
VERSION="${VERSION:-unbekannt}"
rm -rf /tmp/build /tmp/dist /tmp/AppDir
/opt/venv/bin/python -m PyInstaller --noconfirm --clean \
    --workpath /tmp/build --distpath /tmp/dist appimage/purelapse_appimage.spec
# Startprobe, wie sie der Windows-Workflow schon lange macht: die
# fertige Datei einmal ohne Fenster starten. Bei --version laedt
# Purelapse nur alle Module und gibt die Nummer aus - faellt eines beim
# Einpacken unter den Tisch oder stuerzt eine frisch aktualisierte
# Bibliothek ab, scheitert es hier und nicht beim Benutzer. Genau das
# fehlte, als 2.52.0 mit einem abstuerzenden PyQt5 ausgeliefert wurde.
echo "Startprobe ..."
QT_QPA_PLATFORM=offscreen /tmp/dist/Purelapse/Purelapse --version

mkdir -p /tmp/AppDir/usr/lib
cp -a /tmp/dist/Purelapse /tmp/AppDir/usr/lib/purelapse
install -m 755 appimage/AppRun /tmp/AppDir/AppRun
# Die Startdatei heisst nach der Anwendungskennung - so verlangen es die
# Softwarezentren, und ein kuenftiges Flatpak-Paket braucht denselben
# Namen. Das Symbol darf weiter purelapse.png heissen; massgeblich ist
# der Eintrag "Icon=" darin.
install -m 644 appimage/org.purelapse.Purelapse.desktop \
    /tmp/AppDir/org.purelapse.Purelapse.desktop
install -m 644 appimage/purelapse.png /tmp/AppDir/purelapse.png
ln -sf purelapse.png /tmp/AppDir/.DirIcon
# Beschreibung fuer die Softwarezentren. appimagetool laeuft weiter mit
# --no-appstream, weil im Bau-Container kein appstreamcli steckt; die
# Datei wird trotzdem mitgeliefert und von Werkzeugen gefunden, die ein
# AppImage auspacken.
install -Dm 644 org.purelapse.Purelapse.metainfo.xml \
    /tmp/AppDir/usr/share/metainfo/org.purelapse.Purelapse.metainfo.xml
install -Dm 644 appimage/org.purelapse.Purelapse.desktop \
    /tmp/AppDir/usr/share/applications/org.purelapse.Purelapse.desktop
install -Dm 644 appimage/purelapse.png \
    /tmp/AppDir/usr/share/icons/hicolor/256x256/apps/purelapse.png
# Das AppImage startet spaeter unter anderen Benutzern: alles muss fuer
# alle lesbar sein, Ordner und Programme auch ausfuehrbar. Die Quelldateien
# koennen strengere Rechte haben (z. B. 0600 nach einem Kopiervorgang).
chmod -R a+rX /tmp/AppDir
chmod a+rx /tmp/AppDir/AppRun /tmp/AppDir/usr/lib/purelapse/Purelapse
mkdir -p dist
ZIEL="dist/Purelapse-${VERSION}-x86_64.AppImage"
rm -f "$ZIEL"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 /opt/appimagetool --no-appstream /tmp/AppDir "$ZIEL"
chmod +x "$ZIEL"
