#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os  # fuer die Pfade der Pruefumgebung
"""
Pruefungen fuer die Codec-Tabelle, den Encoder-Selbsttest und den
Ausgabepfad. Laeuft ohne Qt: die betroffenen Codestuecke werden aus
purelapse_main.py herausgeschnitten und einzeln ausgefuehrt.
"""
import io, os, re, ast, sys, shutil, tempfile, subprocess, collections
import numpy as np

SRC_PATH = os.path.join(os.environ.get("PURELAPSE_PROJEKT", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "purelapse_main.py")
src = io.open(SRC_PATH, encoding="utf-8").read()
for _m in ("purelapse_texte.py", "purelapse_design.py"):
    _p = os.path.join(os.path.dirname(SRC_PATH), _m)
    if os.path.exists(_p):
        src += "\n" + io.open(_p, encoding="utf-8").read()
SCRATCH = os.environ.get("PURELAPSE_ARBEIT", os.path.join(__import__("tempfile").gettempdir(), "purelapse_pruefung"))

ok_n = fail_n = 0
def pruef(bedingung, text):
    global ok_n, fail_n
    if bedingung:
        ok_n += 1
    else:
        fail_n += 1
        print(f"  FEHLER: {text}")

def schnitt(von, bis):
    return src[src.index(von):src.index(bis)]

# ---------------------------------------------------------------- Umgebung
ns = {"os": os, "subprocess": subprocess, "shutil": shutil, "tempfile": tempfile,
      "FFMPEG_BIN": shutil.which("ffmpeg") or "ffmpeg",
      "OHNE_FENSTER": ({'creationflags': 0x08000000} if os.name == 'nt' else {})}
ns["sys"] = sys
ns["re"] = re
exec(schnitt("def ffmpeg_kandidaten():", "FFMPEG_BIN = _find_ffmpeg()"), ns)
exec(schnitt("def find_dri_device(", "def load_preview_image("), ns)
VC = ns["VIDEO_CODECS"]

print("=== 1. Tabelle ===")
pruef(len(VC) == 11, "elf Codecs erwartet")
pruef([c["enc"] for c in VC[:5]] ==
      ["libx264", "h264_nvenc", "libx265", "hevc_nvenc", "prores_ks"],
      "Reihenfolge der Indizes 0-4 darf sich nie aendern (gespeicherte Profile)")
for i, c in enumerate(VC):
    for feld in ("label", "enc", "args", "pix", "pre", "vf", "ext", "mult", "hw", "fb"):
        pruef(feld in c, f"Codec {i}: Feld {feld} fehlt")
    pruef(c["ext"] in (".mp4", ".mov"), f"Codec {i}: unbekannter Container")
    pruef(VC[c["fb"]]["hw"] is None, f"Codec {i}: Rueckfall ist kein CPU-Codec")
    pruef(c["mult"] > 0, f"Codec {i}: Groessenfaktor nicht positiv")
pruef(len({c["label"] for c in VC}) == len(VC), "Beschriftungen nicht eindeutig")
pruef(VC[4]["ext"] == ".mov", "ProRes muss in .mov landen, MP4 kann es nicht")
pruef(all(c["ext"] == ".mp4" for i, c in enumerate(VC) if i != 4),
      "ausser ProRes gehoert alles in .mp4")
pruef(ns["codec_def"](99)["enc"] == "libx264", "unbekannter Index -> libx264")
pruef(ns["codec_def"](None)["enc"] == "libx264", "None -> libx264")
pruef(ns["codec_def"](-1)["enc"] == "libx264", "negativer Index -> libx264")
pruef("@DRI@" not in ns["codec_pre_args"](VC[7]), "Platzhalter nicht ersetzt")
pruef(ns["codec_pre_args"](VC[7])[1].startswith("/dev/dri/"), "kein Render-Knoten")
pruef(ns["codec_pre_args"](VC[0]) == [], "CPU-Codec braucht keine pre-Argumente")

print("=== 1c. Welche Karte spricht FFmpeg an? ===")
# Zwei Karten: NVIDIA im ersten Steckplatz (renderD128), Intel im Prozessor
# (renderD129). Der erste Knoten ist dann die falsche Adresse.
zwei = [("/dev/dri/renderD128", "nvidia"), ("/dev/dri/renderD129", "intel")]
nur_amd = [("/dev/dri/renderD128", "amd")]
beides = [("/dev/dri/renderD128", "intel"), ("/dev/dri/renderD129", "amd")]
nur_nv = [("/dev/dri/renderD128", "nvidia")]
fdd = ns["find_dri_device"]
pruef(fdd('qsv', zwei) == "/dev/dri/renderD129", "QuickSync nimmt die Intel-Einheit")
pruef(fdd('vaapi', zwei) == "/dev/dri/renderD129", "VAAPI nimmt nicht die NVIDIA-Karte")
pruef(fdd('qsv', nur_amd) is None and fdd('qsv', nur_nv) is None,
      "ohne Intel kein QuickSync")
pruef(fdd('vaapi', beides) == "/dev/dri/renderD129",
      "VAAPI bevorzugt die eigenstaendige AMD-Karte vor der Einheit im Prozessor")
pruef(fdd('vaapi', [("/dev/dri/renderD128", "")]) == "/dev/dri/renderD128",
      "unbekannter Hersteller: der erste Knoten")
pruef(fdd('vaapi', []) == "/dev/dri/renderD128", "ohne jede Angabe wie bisher")
pruef(ns["codec_pre_args"](VC[5], zwei) ==
      ["-init_hw_device", "qsv=hw,child_device=/dev/dri/renderD129",
       "-filter_hw_device", "hw"],
      f"QuickSync bekommt den Knoten genannt: {ns['codec_pre_args'](VC[5], zwei)}")
pruef(ns["codec_pre_args"](VC[6], zwei)[1].endswith("renderD129"),
      "auch HEVC QuickSync")
pruef(ns["codec_pre_args"](VC[7], zwei) == ["-vaapi_device", "/dev/dri/renderD129"],
      "VAAPI bekommt denselben Knoten")
pruef(ns["codec_pre_args"](VC[5], nur_nv) == [],
      "ohne Intel-Einheit bleibt die Geraeteangabe weg (Windows ebenso)")
# Die Knotenliste selbst: zwei nachgebaute Karten im Dateisystem
import tempfile as _tf
sw = _tf.mkdtemp(); dw = _tf.mkdtemp()
for name, kennung in (("renderD128", "0x10de"), ("renderD129", "0x8086"), ("card0", "0x8086")):
    os.makedirs(os.path.join(sw, name, "device"))
    open(os.path.join(sw, name, "device", "vendor"), "w").write(kennung + "\n")
    open(os.path.join(dw, name), "w").close()
knoten = ns["dri_knoten"](sw, dw)
pruef(knoten == [(os.path.join(dw, "renderD128"), "nvidia"),
                 (os.path.join(dw, "renderD129"), "intel")],
      f"Hersteller aus /sys gelesen, card0 ist kein Render-Knoten: {knoten}")
os.remove(os.path.join(dw, "renderD129"))
pruef(len(ns["dri_knoten"](sw, dw)) == 1, "ohne Geraetedatei kein Knoten")
pruef(ns["dri_knoten"]("/gibt/es/nicht", dw) == [], "ohne /sys (Windows) leere Liste")
# Nach der Nummer sortieren, nicht nach dem Namen
sw2 = _tf.mkdtemp(); dw2 = _tf.mkdtemp()
for name, kennung in (("renderD1280", "0x8086"), ("renderD129", "0x10de"), ("renderD128", "0x1002")):
    os.makedirs(os.path.join(sw2, name, "device"))
    open(os.path.join(sw2, name, "device", "vendor"), "w").write(kennung + "\n")
    open(os.path.join(dw2, name), "w").close()
pruef([os.path.basename(p) for p, _ in ns["dri_knoten"](sw2, dw2)]
      == ["renderD128", "renderD129", "renderD1280"],
      f"Knoten nicht nach Nummer sortiert: {[os.path.basename(p) for p, _ in ns['dri_knoten'](sw2, dw2)]}")

print("\n=== Zugriffsrechte auf den Render-Knoten ===")
# Eine Geraetedatei, die niemand oeffnen darf: die Karte wird gefunden,
# FFmpeg bekommt sie trotzdem nicht auf. Purelapse soll dann einen
# zugaenglichen Knoten derselben Art vorziehen.
sperr = _tf.mkdtemp()
offen = os.path.join(sperr, "renderD129"); zu = os.path.join(sperr, "renderD128")
open(offen, "w").close(); open(zu, "w").close()
os.chmod(zu, 0o000)
# Das geht auch als root: eine Datei, die es nicht gibt, ist nie nutzbar
pruef(not ns["dri_nutzbar"](os.path.join(sperr, "renderD999")),
      "ein Knoten ohne Geraetedatei gilt als nutzbar")
pruef(ns["find_dri_device"]('qsv', [(os.path.join(sperr, "renderD999"), "intel"),
                                    (offen, "intel")]) == offen,
      "ein Knoten ohne Geraetedatei wird dem vorhandenen vorgezogen")
# Diese vier gehen nur dort, wo sich ein wirklich unlesbarer Knoten
# herstellen laesst: Windows kennt kein geteuid(), und chmod schaltet
# dort nur das Schreibschutz-Bit; als root ist ohnehin alles lesbar.
# Die Gegenprobe mit os.access() stellt sicher, dass der Entzug wirklich
# gegriffen hat, statt sich auf die Kennung zu verlassen.
if os.name != 'nt' and not os.access(zu, os.R_OK):
    pruef(not ns["dri_nutzbar"](zu) and ns["dri_nutzbar"](offen),
          "dri_nutzbar erkennt die fehlenden Rechte nicht")
    pruef(ns["find_dri_device"]('qsv', [(zu, "intel"), (offen, "intel")]) == offen,
          "der gesperrte Knoten wird dem zugaenglichen vorgezogen")
    pruef(ns["dri_rechte_fehlen"]('qsv', [(zu, "intel")]),
          "fehlende Rechte werden nicht gemeldet")
    pruef(not ns["dri_rechte_fehlen"]('qsv', [(zu, "intel"), (offen, "intel")]),
          "mit einem zugaenglichen Knoten gibt es nichts zu melden")
pruef(ns["find_dri_device"]('qsv', [(zu, "intel")]) == zu,
      "ohne zugaenglichen Knoten bleibt es beim passenden")
pruef(not ns["dri_rechte_fehlen"]('qsv', [(offen, "amd")]),
      "ohne passende Karte sind die Rechte nicht die Ursache")
os.chmod(zu, 0o644)
pruef("dri_rechte_fehlen(c['hw'])" in src, "die Meldung fragt die Rechte nicht ab")

print("\n=== Welcher Treiber fehlt? ===")
# Statt zu raten sieht Purelapse nach, ob der VA-API-Treiber zur gefundenen
# Karte und die QuickSync-Laufzeit ueberhaupt auf der Platte liegen.
leer = _tf.mkdtemp()
voll = _tf.mkdtemp()
for name in ("iHD_drv_video.so", "radeonsi_drv_video.so"):
    open(os.path.join(voll, name), "w").close()
lib = _tf.mkdtemp()
open(os.path.join(lib, "libmfx-gen.so.1.2"), "w").close()
pruef(ns["vaapi_treiber_fehlt"]('intel', [leer]), "fehlender Intel-Treiber nicht erkannt")
pruef(not ns["vaapi_treiber_fehlt"]('intel', [voll]), "vorhandener Intel-Treiber nicht gefunden")
pruef(not ns["vaapi_treiber_fehlt"]('amd', [voll]), "vorhandener AMD-Treiber nicht gefunden")
pruef(not ns["vaapi_treiber_fehlt"]('etwas-unbekanntes', [leer]),
      "ueber eine unbekannte Karte darf nichts behauptet werden")
pruef(ns["qsv_laufzeit_fehlt"]([leer]), "fehlende QuickSync-Laufzeit nicht erkannt")
pruef(not ns["qsv_laufzeit_fehlt"]([lib]), "vorhandene QuickSync-Laufzeit nicht gefunden")
# LIBVA_DRIVERS_PATH geht allem vor
pruef(ns["treiber_orte"]({"LIBVA_DRIVERS_PATH": "/eigener/ort"})[0] == "/eigener/ort",
      "LIBVA_DRIVERS_PATH wird nicht zuerst gesucht")
pruef("/usr/lib/x86_64-linux-gnu/dri" in ns["treiber_orte"]({}), "Standardort fehlt")

# Distribution erkennen
dist = _tf.mkdtemp()
for datei, inhalt, erwartet in (
        ("ubuntu", 'ID=ubuntu\nID_LIKE=debian\n', 'debian'),
        ("mint", 'ID=linuxmint\nID_LIKE="ubuntu debian"\n', 'debian'),
        ("arch", 'ID=arch\n', 'arch'),
        ("manjaro", 'ID=manjaro\nID_LIKE=arch\n', 'arch'),
        ("fremd", 'ID=plan9\n', '')):
    pfad = os.path.join(dist, datei)
    open(pfad, "w").write(inhalt)
    pruef(ns["distribution"](pfad) == erwartet,
          f"{datei}: {ns['distribution'](pfad)!r} statt {erwartet!r}")
pruef(ns["distribution"](os.path.join(dist, "gibtsnicht")) == "",
      "ohne os-release keine Behauptung")

# Der fertige Satz
intel_nvidia = [("/dev/dri/renderD128", "intel"), ("/dev/dri/renderD129", "nvidia")]
nur_nvidia = [("/dev/dri/renderD128", "nvidia")]
pruef(ns["treiber_diagnose"]('nvenc', intel_nvidia, 'debian') == "",
      "NVENC laeuft nicht ueber VA-API und darf nichts melden")
pruef(ns["treiber_diagnose"]('qsv', [], 'debian') == "",
      "ohne Knotenliste keine Behauptung")
if os.name == 'nt':
    # Unter Windows gibt es weder VA-API noch Render-Knoten. Dort haelt
    # treiber_diagnose() von vornherein den Mund, statt ueber Treiber zu
    # reden, die es auf diesem System gar nicht gibt.
    pruef(ns["treiber_diagnose"]('qsv', nur_nvidia, 'debian') == "",
          "unter Windows darf nichts ueber VA-API-Treiber behauptet werden")
    pruef(ns["treiber_diagnose"]('vaapi', intel_nvidia, 'debian') == "",
          "unter Windows darf nichts ueber VA-API-Treiber behauptet werden")
else:
    satz = ns["treiber_diagnose"]('qsv', nur_nvidia, 'debian')
    pruef("QuickSync gibt es nur von Intel" in satz, f"ohne Intel: {satz!r}")
    en = ns["treiber_diagnose"]('qsv', nur_nvidia, 'debian', 'en')
    pruef("QuickSync only exists from Intel" in en, f"englisch: {en!r}")
pruef("treiber_diagnose(c['hw'], lang=self.lang)" in src,
      "die Meldung sieht nicht selbst nach, was fehlt")
# Paketnamen nur, wo sie stimmen
pruef(ns["PAKETE"]['debian']['intel'] == "intel-media-va-driver-non-free"
      and ns["PAKETE"]['debian']['qsv'] == "libmfx-gen1.2",
      "Debian-Paketnamen stimmen nicht")
pruef(ns["PAKETE"]['arch']['intel'] == "intel-media-driver",
      "Arch-Paketname stimmt nicht")
pruef(set(ns["PAKETE"]) == {'debian', 'arch'},
      "fuer eine Distribution ohne gesicherte Namen darf keiner geraten werden")

print("=== 1b. FFmpeg-Auswahl ===")
kand = ns["ffmpeg_kandidaten"]()
pruef(kand and (shutil.which("ffmpeg") is None or kand[0] == shutil.which("ffmpeg")), f"System-FFmpeg nicht zuerst: {kand}")
# ein untaugliches FFmpeg vorn: der Test faellt auf ein taugliches zurueck
ns["FFMPEG_BIN"] = "/gibt/es/nicht/ffmpeg"
ok_, grund_ = ns["probe_encoder"](0)
pruef(ok_ and ns["FFMPEG_BIN"] == kand[0], f"kein Rueckfall auf ein taugliches FFmpeg: {ok_} {ns['FFMPEG_BIN']}")
print("=== 2. Selbsttest probe_encoder ===")
for i, c in enumerate(VC):
    erg, grund = ns["probe_encoder"](i)
    pruef(isinstance(erg, bool) and isinstance(grund, str),
          f"Codec {i}: Rueckgabe hat die falsche Form")
    pruef(erg or grund.strip() != "", f"Codec {i}: Fehlschlag ohne Begruendung")
    if c["hw"] is None:
        pruef(erg, f"{c['label']} muss hier laufen")
    print(f"  [{i}] {c['label']:<34} {'OK' if erg else 'nein: ' + grund.splitlines()[0][:52]}")
erg, grund = ns["probe_encoder"](4711)
pruef(erg, "Unsinn-Index muss auf libx264 pruefen und bestehen")

print("=== 3. FFmpeg-Befehl ===")
blk = schnitt("    def _build_ffmpeg_cmd", "    def _get_output_video_path")
exec("class W:\n    def __init__(self, p): self.p = p\n" + blk, ns)
for i, c in enumerate(VC):
    cmd = ns["W"]({"fps": "25", "qual_idx": 1, "codec_idx": i})._build_ffmpeg_cmd(
        1920, 1080, "/tmp/x" + c["ext"])
    pruef(cmd.count("-c:v") == 1, f"Codec {i}: -c:v nicht genau einmal")
    pruef(cmd[cmd.index("-c:v") + 1] == c["enc"], f"Codec {i}: falscher Encoder")
    pruef(cmd.index("-i") < cmd.index("-c:v"), f"Codec {i}: -i muss vor -c:v stehen")
    # Was hier eingesetzt wird, haengt von den Karten dieses Rechners ab:
    # ohne Intel-Einheit faellt die QuickSync-Geraeteangabe ganz weg.
    for a in ns["codec_pre_args"](c):
        pruef(a in cmd and cmd.index(a) < cmd.index("-i"),
              f"Codec {i}: {a} muss vor -i stehen")
    pruef("@DRI@" not in cmd, f"Codec {i}: Platzhalter im Befehl")
    if c["vf"]:
        pruef(cmd.index("-vf") > cmd.index("-i"), f"Codec {i}: -vf gehoert nach -i")
        pruef(cmd.index("-vf") < cmd.index("-c:v"), f"Codec {i}: -vf gehoert vor -c:v")
    # bgr24 beschreibt die Eingabe, c['pix'] die Ausgabe
    pf = [k for k, a in enumerate(cmd) if a == "-pix_fmt"]
    pruef(cmd[pf[0] + 1] == "bgr24", f"Codec {i}: Eingabeformat nicht bgr24")
    pruef(len(pf) == (2 if c["pix"] else 1), f"Codec {i}: Anzahl -pix_fmt falsch")
    if c["pix"]:
        pruef(cmd[pf[1] + 1] == c["pix"], f"Codec {i}: Ausgabeformat falsch")
# Qualitaetsstufen durchlaufen
for q, crf in enumerate(["16", "20", "23", "28"]):
    cmd = ns["W"]({"fps": "30", "qual_idx": q, "codec_idx": 0})._build_ffmpeg_cmd(
        1920, 1080, "/tmp/x.mp4")
    pruef(crf in cmd, f"Qualitaetsstufe {q}: CRF {crf} fehlt im Befehl")

print("=== 4. Echter Durchlauf mit Bilddaten ===")
rng = np.random.default_rng(7)
bilder = [rng.integers(0, 255, (360, 640, 3), dtype=np.uint8).tobytes() for _ in range(8)]
for i in [k for k, c in enumerate(VC) if c["hw"] is None]:
    out = os.path.join(SCRATCH, f"prueflauf_{i}{VC[i]['ext']}")
    cmd = ns["W"]({"fps": "25", "qual_idx": 2, "codec_idx": i})._build_ffmpeg_cmd(640, 360, out)
    errf = tempfile.TemporaryFile()
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errf)
    gebrochen = False
    try:
        for b in bilder:
            pr.stdin.write(b)
        pr.stdin.close()
    except BrokenPipeError:
        gebrochen = True
    pr.wait()
    errf.seek(0)
    meldung = errf.read().decode(errors="ignore")
    pruef(not gebrochen, f"{VC[i]['label']}: Pipe brach ab -> {meldung[:120]}")
    pruef(pr.returncode == 0, f"{VC[i]['label']}: Fehlercode {pr.returncode}")
    pruef(os.path.exists(out) and os.path.getsize(out) > 1000,
          f"{VC[i]['label']}: keine brauchbare Datei")
    q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-count_frames", "-show_entries",
                        "stream=nb_read_frames,codec_name", "-of", "csv=p=0", out],
                       capture_output=True, text=True).stdout.strip()
    pruef(q.endswith("8"), f"{VC[i]['label']}: nicht 8 Bilder im Video ({q})")
    print(f"  [{i}] {VC[i]['label']:<24} {os.path.getsize(out):>9} Bytes  {q}")

print("=== 5. Ausgabepfad ===")
blk = schnitt("    def _get_output_video_path", "    def _remove_satellites")
exec("PL_ORDNER = 'Purelapse'\n" + schnitt("def pl_ordner(", "def pl_datei("), ns)
exec("class S:\n    def emit(self, *a): pass\n"
     "class W2:\n    output_ready = S()\n"
     "    def __init__(self, p): self.p = p\n" + blk, ns)
basis = os.path.join(SCRATCH, "pfadtest")
shutil.rmtree(basis, ignore_errors=True)
os.makedirs(os.path.join(basis, "Nacht01"))
grund = dict(target_dir=os.path.join(basis, "Nacht01"), out_dir_mode=0,
             custom_out_dir="", res_name="2160p", fps="25", versioning=False)
for i, c in enumerate(VC):
    p = dict(grund, codec_idx=i)
    pfad = ns["W2"](p)._get_output_video_path()
    pruef(pfad.endswith(c["ext"]), f"Codec {i}: Pfad endet nicht auf {c['ext']}")
    pruef("Nacht01_Purelapse_2160p_25fps" in pfad, f"Codec {i}: Name falsch gebildet")
    pruef(os.path.dirname(pfad) == os.path.join(basis, "Nacht01", "Purelapse")
          and os.path.isdir(os.path.dirname(pfad)), f"Codec {i}: Video nicht im Purelapse-Ordner: {pfad}")
# Kuerzel der Engine im Namen - nur bei RAW und nur fuer das eigentliche Video
for eng_, k_ in (('rt', 'RT'), ('art', 'AR'), ('dt', 'DT'), ('lr', 'LR'), ('rr', 'RR')):
    pfad = ns["W2"](dict(grund, codec_idx=0, format='raw', engine=eng_))._get_output_video_path()
    pruef(os.path.basename(pfad) == f"Nacht01_Purelapse_2160p_25fps_{k_}.mp4", f"{eng_}: {os.path.basename(pfad)}")
pfad = ns["W2"](dict(grund, codec_idx=0, format='jpg', engine='rt'))._get_output_video_path()
pruef(os.path.basename(pfad) == "Nacht01_Purelapse_2160p_25fps.mp4", f"JPG ohne Engine: {os.path.basename(pfad)}")
pfad = ns["W2"](dict(grund, codec_idx=0, format='raw', engine='rt', mode='plain',
                     name_suffix='_Original'))._get_output_video_path()
pruef(os.path.basename(pfad) == "Nacht01_Purelapse_2160p_25fps_Original.mp4", f"Rohfassung: {os.path.basename(pfad)}")
pfad = ns["W2"](dict(grund, codec_idx=0, format='raw', engine='rr', versioning=True))._get_output_video_path()
pruef(os.path.basename(pfad) == "Nacht01_Purelapse_2160p_25fps_RR_v1.mp4", f"mit Versionierung: {os.path.basename(pfad)}")
# Versionierung behaelt die Endung
p = dict(grund, codec_idx=4, versioning=True)
pfad1 = ns["W2"](p)._get_output_video_path()
pruef(pfad1.endswith("_v1.mov"), f"Versionierung verliert die Endung: {pfad1}")
io.open(pfad1, "w").write("x")
pfad2 = ns["W2"](p)._get_output_video_path()
pruef(pfad2.endswith("_v2.mov"), f"zweite Version falsch: {pfad2}")
p = dict(grund, codec_idx=0, versioning=False, name_suffix="_Original")
pruef(ns["W2"](p)._get_output_video_path().endswith("_Original.mp4"), "Suffix verloren")

print("=== 6. Statische Pruefungen der Datei ===")
pruef("stderr=subprocess.PIPE" not in schnitt("    def _run_plain", "    def _run_compare"),
      "Rohfassung schreibt stderr noch in eine Pipe")
pruef(src.count("ffmpeg_proc.stderr") == 0,
      "es wird noch direkt aus der FFmpeg-Pipe gelesen")
pruef(src.count("ffmpeg_proc = self._start_encoder(") == 3,
      "nicht alle drei Encoder-Starts gehen ueber _start_encoder")
pruef(src.count("self._finish_encoder(ffmpeg_proc)") == 3,
      "nicht alle drei Encoder-Abschluesse pruefen den Fehlercode")
pruef(src.count("ffmpeg_proc.wait()") == 0, "roher wait() ohne Fehlerpruefung uebrig")
# Vorabtest steht vor jeder Arbeit in _launch
launch = schnitt("    def _launch(self, params, banner):", "    def _start_plain")
pruef(launch.index("_preflight_codec") < launch.index("self._log_leeren()"),
      "_preflight_codec muss vor allem anderen in _launch stehen")
pruef(launch.index("_preflight_codec") < launch.index("Worker(params)"),
      "_preflight_codec muss vor dem Start des Workers stehen")
pruef("self.cmb_engine.setEnabled(False)" in launch,
      "Engine-Auswahl wird waehrend eines Laufs nicht gesperrt")
pruef("self.cmb_engine.setEnabled(True)" in
      schnitt("    def _enable_buttons", "    def _queue_refresh"),
      "Engine-Auswahl wird nach dem Lauf nicht wieder freigegeben")
# Die Versionsnummer muss zur obersten Ueberschrift im CHANGELOG passen.
# Hier stand frueher die Zahl selbst - die musste bei jeder Version von Hand
# mitgeaendert werden und wurde einmal vergessen. Steht oben noch
# "Unveroeffentlicht", gilt die Version darunter: Das sind Aenderungen, die
# erst mit der naechsten Nummer kommen.
import re as _re
_log = io.open(os.path.join(os.path.dirname(SRC_PATH), "CHANGELOG.md"),
               encoding="utf-8").read()
_kopf = [k for k in _re.findall(r'^## \[([^\]]+)\]', _log, _re.M)
         if not k.lower().startswith(("unver", "unrel"))]
pruef(bool(_kopf), "Im CHANGELOG steht keine Version (Zeile '## [x.y.z]')")
_version = _re.search(r'^VERSION = "([^"]+)"', src, _re.M)
pruef(bool(_version), "In purelapse_main.py steht keine Zeile 'VERSION = \"...\"'")
pruef(_kopf and _version and _version.group(1) == _kopf[0],
      f"Versionsnummer und CHANGELOG gehen auseinander: purelapse_main.py sagt "
      f"{_version and _version.group(1)}, das CHANGELOG {_kopf[:1]}")
pruef(src.count("codec_idx == 0") == 0 and src.count("crf_vals[qual_idx]") == 0,
      "alte if/elif-Codecauswahl noch vorhanden")

print("=== 7. Doppelte Definitionen und Schluessel ===")
tree = ast.parse(src)
for knoten in ast.walk(tree):
    if isinstance(knoten, (ast.ClassDef, ast.Module)):
        namen = [k.name for k in knoten.body if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef))]
        doppelt = [n for n, c in collections.Counter(namen).items() if c > 1]
        wo = getattr(knoten, "name", "Modul")
        pruef(not doppelt, f"{wo}: doppelt definiert -> {doppelt}")
    if isinstance(knoten, ast.Dict):
        schl = [k.value for k in knoten.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        doppelt = [n for n, c in collections.Counter(schl).items() if c > 1]
        pruef(not doppelt, f"Zeile {knoten.lineno}: doppelte Schluessel -> {doppelt[:5]}")

print("=== 8. Beschriftungen und Uebersetzung ===")
labels = [c["label"] for c in VC]
pruef(src.count("self.cmb_codec.addItems([c['label'] for c in VIDEO_CODECS])") == 1,
      "Auswahlliste wird nicht aus der Tabelle gefuellt")
# Jede Beschriftung, die uebersetzt wird, muss in TRANSLATIONS stehen
uebersetzt = re.findall(r'^\s*"([^"]+)":\s*"[^"]*",\s*$', src, re.M)
for lab in labels:
    if lab in uebersetzt:
        print(f"  uebersetzt: {lab}")
pruef(src.count('self.cmb_codec.currentIndexChanged.connect(self._on_codec_changed)') == 1,
      "_on_codec_changed ist nicht verbunden")
pruef("def _on_codec_changed" in src, "_on_codec_changed fehlt")
pruef("def _preflight_codec" in src, "_preflight_codec fehlt")
pruef("def _codec_available" in src, "_codec_available fehlt")

print("\n=== Ausweichkette ===")
# Scheitert QuickSync, soll zuerst dieselbe Intel-Einheit ueber VAAPI
# probiert werden - der Prozessor ist die letzte Wahl, nicht die erste.
ausweichkette = ns["codec_ausweichkette"]
for i, c in enumerate(VC):
    kette = ausweichkette(i)
    pruef(i not in kette, f"{c['label']}: weicht auf sich selbst aus")
    pruef(all(isinstance(k, int) and 0 <= k < len(VC) for k in kette),
          f"{c['label']}: Kette mit unbekanntem Index {kette}")
    if not c['hw']:
        pruef(kette == [], f"{c['label']}: CPU-Codec braucht keinen Ausweg")
        continue
    pruef(kette and not VC[kette[-1]]['hw'],
          f"{c['label']}: am Ende der Kette steht keine CPU-Fassung")
    if c['hw'] == 'qsv':
        erster = VC[kette[0]]
        pruef(erster['hw'] == 'vaapi',
              f"{c['label']}: erster Ausweg ist {erster['label']}, nicht VAAPI")
        pruef(erster['enc'].split('_')[0] == c['enc'].split('_')[0],
              f"{c['label']}: Ausweg wechselt die Codec-Familie ({erster['enc']})")
pruef("def _codec_ausweich" in src, "_codec_ausweich fehlt")
pruef(src.count("self._codec_fallback_text(idx, grund, ausweich)") == 2,
      "die Meldung nennt nicht den geprueften Ausweg")
pruef(src.count("codec_def(c['fb'])") == 0,
      "ein Aufrufer nimmt noch den starren Rueckfall")

print("\n=== Fehlende QuickSync-Laufzeit erkennen ===")
for zeile, erwartet in (
        ("Error creating a MFX session: -9.", True),
        ("Device creation failed: -1313558101.", True),
        ("Error initializing an MFX session: -3.", True),
        ("No VA display found for device /dev/dri/renderD128.", False),
        ("Unknown encoder 'h264_qsv'", False)):
    pruef(bool(ns["MFX_MELDUNG"].search(zeile)) == erwartet,
          f"MFX-Erkennung bei {zeile!r}")

print(f"\n{'='*52}\n{ok_n} Pruefungen bestanden, {fail_n} fehlgeschlagen")
sys.exit(1 if fail_n else 0)
