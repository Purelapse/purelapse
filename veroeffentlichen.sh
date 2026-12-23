#!/usr/bin/env bash
# Purelapse veroeffentlichen - der ganze Weg in einem Lauf:
#
#   purelapse-release "Commit-Nachricht"     (oder: bash veroeffentlichen.sh "...")
#   purelapse-release --trocken              nur pruefen, nichts tun
#
#   1. Vorpruefung (Zweig, gh, Version, Release-Text, Tag noch frei)
#   2. Pruefungen und Hochladen (ueber hochladen.sh)
#   3. Warten, bis die Pruefung auf GitHub gruen ist - Linux und Windows
#   4. AppImage bauen
#   5. Release anlegen und das AppImage anhaengen
#   6. Warten, bis GitHub die Windows-.exe angehaengt hat
#
# Jeder Schritt bricht mit einer Begruendung ab und sagt, was zu tun ist.
# Nichts wird uebersprungen, weil es schon einmal lief: Ein zweiter Aufruf
# nach einem Abbruch macht dort weiter, wo es sinnvoll ist (was schon
# hochgeladen ist, wird nicht noch einmal hochgeladen).
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")" || exit 1

WARTE_PRUEFUNG=2400     # hoechstens 40 Minuten auf die Pruefung
WARTE_WINDOWS=1500      # hoechstens 25 Minuten auf die Windows-.exe
TAKT=20                 # alle 20 Sekunden nachsehen

abbruch() { printf '\nABBRUCH: %s\n' "$*" >&2; exit 1; }
schritt() { printf '\n================================================================\n %s\n================================================================\n' "$*"; }
hinweis() { printf '  %s\n' "$*"; }

NACHRICHT=""
TROCKEN=0
for arg in "$@"; do
    case "$arg" in
        --trocken|-n) TROCKEN=1 ;;
        -*) abbruch "Unbekannte Angabe \"$arg\". Aufruf: purelapse-release \"Commit-Nachricht\" [--trocken]" ;;
        *) NACHRICHT="$arg" ;;
    esac
done

# ---------------------------------------------------------------- 1. Vorpruefung
schritt "1. Vorpruefung"
REPO="https://github.com/purelapse/purelapse"
VERSION="$(grep -m1 '^VERSION = ' purelapse_main.py | cut -d'"' -f2)"
[ -n "$VERSION" ] || abbruch "In purelapse_main.py steht keine Versionsnummer (Zeile mit VERSION = \"...\")."
TAG="v$VERSION"
APPIMAGE="dist/Purelapse-$VERSION-x86_64.AppImage"
NOTIZEN="dist/Release-$VERSION.md"
ZWEIG="$(git rev-parse --abbrev-ref HEAD)"
# Eine Nummer mit Anhaengsel (-beta, -rc.1) ist eine Vorabfassung, eine
# ohne ist die fertige Fassung. Frueher stand "--prerelease" fest im
# Aufruf - damit waere auch die erste fertige Version auf GitHub als
# Vorabfassung erschienen, und genau die laesst "/releases/latest" aus.
case "$VERSION" in
    *-*) VORAB="--prerelease"; ART="Vorabfassung" ;;
    *)   VORAB="";             ART="fertige Fassung" ;;
esac
echo "  Version:      $VERSION  (Tag $TAG, $ART)"
echo "  Zweig:        $ZWEIG"
echo "  Release-Text: $NOTIZEN"

[ "$ZWEIG" = "main" ] || abbruch "Ein Release gehoert auf main, hier ist \"$ZWEIG\".
  Erst zusammenfuehren:  git checkout main && git pull && git merge $ZWEIG && git push origin main"
command -v gh >/dev/null 2>&1 || abbruch "Das Programm \"gh\" fehlt (GitHub-Kommandozeile).
  Installieren:  sudo apt install gh"
if ! gh auth status >/dev/null 2>&1; then
    abbruch "gh ist nicht angemeldet.
  Anmelden:  gh auth login
  Dabei: GitHub.com -> HTTPS -> \"Authenticate Git with your GitHub credentials?\" Yes -> Login with a web browser"
fi
# Damit git denselben Zugang nutzt wie gh - sonst fragt es nach Benutzername
# und Passwort, und GitHub nimmt seit 2021 kein Kontopasswort mehr an.
gh auth setup-git >/dev/null 2>&1 || abbruch "\"gh auth setup-git\" ist fehlgeschlagen - ohne das kann git nicht hochladen."
[ -s "$NOTIZEN" ] || abbruch "Der Release-Text $NOTIZEN fehlt oder ist leer.
  Den schreibt Claude: \"Gib mir den Release-Text fuer $VERSION\"."
grep -q "^## \[$VERSION\]" CHANGELOG.md || abbruch "Im CHANGELOG gibt es keinen Abschnitt \"## [$VERSION]\".
  Erst die Version vorbereiten, dann veroeffentlichen."
[ -f build_appimage.sh ] || abbruch "build_appimage.sh fehlt - ohne das Skript gibt es kein AppImage."
[ -f hochladen.sh ] || abbruch "hochladen.sh fehlt - ohne das Skript wird nichts geprueft und hochgeladen."
git fetch -q --tags origin 2>/dev/null
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null \
   || [ -n "$(git ls-remote --tags origin "refs/tags/$TAG" 2>/dev/null)" ]; then
    abbruch "Version $VERSION ist bereits veroeffentlicht (Tag $TAG).
  Fuer ein neues Release erst die Versionsnummer erhoehen - Claude sagen:
  \"Bereite die naechste Version vor\" (Versionsnummer, CHANGELOG, Webseite, Release-Text)."
fi
echo "  Alles bereit."

if [ "$TROCKEN" = "1" ]; then
    schritt "Trockenlauf - es wurde nichts geaendert"
    echo "  Es wuerde: pruefen, hochladen, auf die Pruefung warten,"
    echo "  $APPIMAGE bauen und Release $TAG als $ART anlegen."
    [ -n "$(git status --porcelain)" ] && echo "  Zu committen: $(git status --porcelain | wc -l) Datei(en)"
    [ -z "$NACHRICHT" ] && [ -n "$(git status --porcelain)" ] && echo "  ACHTUNG: Es fehlt die Commit-Nachricht."
    exit 0
fi

# ---------------------------------------------------------------- 2. Hochladen
schritt "2. Pruefungen und Hochladen"
if [ -n "$(git status --porcelain)" ]; then
    [ -n "$NACHRICHT" ] || abbruch "Es gibt Aenderungen, aber keine Commit-Nachricht.
  Aufruf:  purelapse-release \"Was sich geaendert hat\""
    PURELAPSE_RELEASE=1 bash hochladen.sh "$NACHRICHT" \
        || abbruch "Hochladen fehlgeschlagen - die Begruendung steht darueber. Es wurde kein Release angelegt."
elif [ -n "$(git log --oneline "origin/$ZWEIG..HEAD" 2>/dev/null)" ]; then
    echo "Nichts zu committen, aber $(git log --oneline "origin/$ZWEIG..HEAD" | wc -l) Commit(s) liegen noch hier."
    echo "== Pruefungen laufen (einige Minuten) ..."
    python3 tests/alle.py || abbruch "Pruefungen fehlgeschlagen - nichts hochgeladen, kein Release."
    git push origin "$ZWEIG" || abbruch "Der Push ist fehlgeschlagen (siehe oben)."
else
    echo "Der Stand ist schon auf GitHub - es gibt nichts hochzuladen."
    echo "== Pruefungen laufen trotzdem (einige Minuten) ..."
    python3 tests/alle.py || abbruch "Pruefungen fehlgeschlagen - kein Release."
fi

# ---------------------------------------------------------------- 3. Pruefung auf GitHub
SHA="$(git rev-parse HEAD)"
KURZ="${SHA:0:7}"
schritt "3. Pruefung auf GitHub ($KURZ)"
echo "  $REPO/actions"
START=$(date +%s)
ENDE=$(( START + WARTE_PRUEFUNG ))
GESEHEN=0
while :; do
    LAEUFE="$(gh run list --limit 30 \
        --json databaseId,headSha,status,conclusion,workflowName \
        --jq ".[] | select(.headSha==\"$SHA\") | \"\(.databaseId) \(.status) \(.conclusion) \(.workflowName)\"" 2>/dev/null)"
    if [ -n "$LAEUFE" ]; then
        GESEHEN=1
        OFFEN="$(printf '%s\n' "$LAEUFE" | awk '$2 != "completed"' | wc -l)"
        if [ "$OFFEN" = "0" ]; then
            SCHLECHT="$(printf '%s\n' "$LAEUFE" | awk '$3 != "success" && $3 != "skipped"')"
            if [ -z "$SCHLECHT" ]; then
                printf '\n  Alles gruen.\n'
                break
            fi
            printf '\n'
            echo "Die Pruefung ist fehlgeschlagen:"
            printf '%s\n' "$SCHLECHT" | while read -r id _st erg name; do
                echo "  - $name: $erg   ($REPO/actions/runs/$id)"
            done
            echo
            echo "Die letzten Zeilen des Protokolls:"
            printf '%s\n' "$SCHLECHT" | head -1 | while read -r id _rest; do
                gh run view "$id" --log-failed 2>/dev/null | tail -40 | sed 's/^/  /'
            done
            abbruch "Kein Release angelegt. Erst den Fehler beheben, dann noch einmal aufrufen."
        fi
    elif [ "$GESEHEN" = "0" ] && [ "$(date +%s)" -gt $(( START + 120 )) ]; then
        abbruch "Fuer $KURZ ist auf GitHub nach zwei Minuten keine Pruefung zu sehen.
  Ist der Commit wirklich oben? Nachsehen: $REPO/actions
  (Ein Ablauf startet nur bei einem Push auf einen Zweig.)"
    fi
    [ "$(date +%s)" -lt "$ENDE" ] || abbruch "Die Pruefung ist nach $((WARTE_PRUEFUNG / 60)) Minuten noch nicht fertig.
  Nachsehen: $REPO/actions - und danach noch einmal aufrufen."
    printf '.'
    sleep "$TAKT"
done

# ---------------------------------------------------------------- 4. AppImage
schritt "4. AppImage bauen"
bash build_appimage.sh || abbruch "Der Bau des AppImage ist fehlgeschlagen (Begruendung oben)."
[ -s "$APPIMAGE" ] || abbruch "Nach dem Bau fehlt $APPIMAGE."
GROESSE=$(stat -c %s "$APPIMAGE")
[ "$GROESSE" -gt 10000000 ] || abbruch "$APPIMAGE ist nur $((GROESSE / 1024)) KB gross - das kann nicht stimmen."
echo "  $APPIMAGE  ($((GROESSE / 1024 / 1024)) MB)"

# ---------------------------------------------------------------- 5. Release
schritt "5. Release $TAG anlegen"
# $VORAB ist entweder "--prerelease" oder leer - deshalb ohne
# Anfuehrungszeichen, sonst stuende dort ein leeres Argument.
# shellcheck disable=SC2086
gh release create "$TAG" "$APPIMAGE" --target "$SHA" $VORAB \
    --title "Purelapse $VERSION" --notes-file "$NOTIZEN" \
    || abbruch "Das Release konnte nicht angelegt werden (Begruendung oben).
  Das AppImage liegt fertig in $APPIMAGE - im Browser ginge es so:
  $REPO/releases/new?tag=$TAG&title=Purelapse%20$VERSION${VORAB:+&prerelease=1}"
echo "  $REPO/releases/tag/$TAG"

# ---------------------------------------------------------------- 6. Windows
schritt "6. Windows-.exe"
echo "  GitHub baut sie jetzt und haengt sie selbst an - das dauert 5 bis 10 Minuten."
ENDE=$(( $(date +%s) + WARTE_WINDOWS ))
while :; do
    if gh release view "$TAG" --json assets --jq '.assets[].name' 2>/dev/null | grep -qi '\.exe$\|windows'; then
        printf '\n  Die Windows-Datei haengt dran.\n'
        break
    fi
    if [ "$(date +%s)" -ge "$ENDE" ]; then
        printf '\n'
        hinweis "Nach $((WARTE_WINDOWS / 60)) Minuten ist noch keine Windows-Datei da. Das Release steht"
        hinweis "trotzdem; nachsehen unter $REPO/actions, ob der Windows-Ablauf laeuft."
        break
    fi
    printf '.'
    sleep "$TAKT"
done

# ---------------------------------------------------------------- Fertig
schritt "Fertig: Purelapse $VERSION ist veroeffentlicht"
gh release view "$TAG" --json assets --jq '.assets[] | "  \(.name)  (\(.size / 1048576 | floor) MB)"' 2>/dev/null
echo
echo "  Release:  $REPO/releases/tag/$TAG"
echo "  Webseite: https://purelapse.org  (Strg+F5; beide Download-Knoepfe pruefen)"
