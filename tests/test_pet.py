#!/usr/bin/env python3
"""Checks for the Codex pet. Run: python3 tests/test_pet.py

The pet art is OpenAI's and is deliberately NOT in this repository: it is read
out of the local Codex install at runtime. So the asset-backed checks skip
themselves when no Codex app is installed or Pillow is missing, and one check asserts
the repo stays free of sprite art.
"""
import base64
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "agentbar.1m.py")


def load():
    spec = importlib.util.spec_from_file_location("agentbar_pet", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # the bundled-art checks below are about the app's own pet, whatever pet
    # this Mac has picked or keeps in a local folder
    mod.PET_CHOICE_PATH = "/nope/pet-choice"
    mod.PET_DIRS = []
    return mod


def png_size(data):
    """(width, height) straight out of a PNG IHDR, no image library needed."""
    raw = base64.b64decode(data)
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    return struct.unpack(">II", raw[16:24])


def test_moods(ab):
    far = ab.pet_mood(10, False, False)
    busy = ab.pet_mood(10, True, False)
    low = ab.pet_mood(85, True, False)
    gone = ab.pet_mood(99, False, False)
    reached = ab.pet_mood(2, False, True)
    assert (far, busy, low, gone, reached) == (
        "calm", "working", "strained", "spent", "spent"
    ), (far, busy, low, gone, reached)
    # a reported limit beats a low percentage: the account is the source of truth
    assert ab.pet_mood(0, True, True) == "spent"
    print("ok   mood follows the worst window, and a reached limit wins")


def test_no_art_in_repo():
    """The sprite must never be committed. It is OpenAI's asset, not ours.

    Asks git what is TRACKED rather than walking the working tree: an untracked
    debug screenshot or a .venv full of Pillow's own test images is not something
    this repo ships, and failing on those would train people to ignore the check.
    """
    try:
        tracked = subprocess.run(
            ["git", "-C", ROOT, "ls-files"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception as exc:
        print(f"skip no-art guard (git unavailable: {exc})")
        return
    if tracked.returncode != 0:
        print("skip no-art guard (not a git checkout)")
        return
    stray = [
        line for line in tracked.stdout.splitlines()
        if line.lower().endswith((".webp", ".png", ".gif", ".apng", ".jpg", ".jpeg"))
    ]
    assert not stray, f"sprite art must not be committed: {stray}"
    print("ok   no pet art tracked in the repo")


def make_asar(path, files):
    """Write a minimal Electron asar holding `files` ({archive path: bytes})."""
    tree, blob = {"files": {}}, b""
    for name, data in files.items():
        node = tree
        parts = name.strip("/").split("/")
        for part in parts[:-1]:
            node = node["files"].setdefault(part, {"files": {}})
        node["files"][parts[-1]] = {"size": len(data), "offset": str(len(blob))}
        blob += data
    header = json.dumps(tree).encode()
    pad = (4 - len(header) % 4) % 4
    pickle = struct.pack("<II", 4 + len(header) + pad, len(header)) + header + b"\0" * pad
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<II", 4, len(pickle)) + pickle + blob)


def test_archive_search(ab):
    """The sheet is found whichever archive holds it, and the full sheet wins.

    ChatGPT.app moved its web UI from app.asar to webview.asar, and each pet
    now ships a one-row preview strip beside the full animation sheet. Built
    from made-up bytes, so this runs without any app installed.
    """
    saved = ab.CODEX_ASARS
    with tempfile.TemporaryDirectory() as tmp:
        ui = os.path.join(tmp, "webview.asar")
        native = os.path.join(tmp, "app.asar")
        make_asar(native, {"node_modules/x/index.js": b"js"})
        make_asar(ui, {
            "webview/assets/seedy-spritesheet-v10.aaa.webp": b"strip",
            "webview/assets/seedy-spritesheet-v10.bbb.webp": b"full sheet",
            "webview/assets/hoots-spritesheet-v8.ccc.webp": b"other pet, larger",
            "webview/assets/null-signal-spritesheet-v7.ddd.webp": b"a pet whose name ends in signal",
        })
        try:
            ab.CODEX_ASARS = (native, os.path.join(tmp, "nope.asar"), ui)
            assert ab.codex_archives() == [native, ui], ab.codex_archives()
            assert ab.asar_lookup(native, "seedy-spritesheet") is None
            assert ab.codex_pet_sheet("seedy") == b"full sheet", ab.codex_pet_sheet("seedy")
            assert ab.codex_pet_sheet("no-such-pet") is None
            # a name is a whole pet, not the tail of another pet's name
            assert ab.codex_pet_sheet("signal") is None, ab.codex_pet_sheet("signal")
            assert ab.codex_pet_sheet("null-signal") == b"a pet whose name ends in signal"
            ab.CODEX_ASARS = (os.path.join(tmp, "nope.asar"),)
            assert ab.codex_archives() == []
            assert ab.codex_pet_sheet("seedy") is None
        finally:
            ab.CODEX_ASARS = saved
    print("ok   every installed archive is searched, and the full sheet beats the strip")


def test_asar_lookup(ab):
    if not ab.codex_archives():
        print("skip asar lookup (no Codex app installed)")
        return
    blob = ab.codex_pet_sheet(ab.DEFAULT_PET)
    assert blob, f"{ab.DEFAULT_PET} sprite sheet not found in {ab.codex_archives()}"
    assert blob[:4] == b"RIFF" and blob[8:12] == b"WEBP", blob[:12]
    assert len(blob) > 100_000, len(blob)
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image:
        # the preview strip is one row of idle frames; the moods need row 7
        rows = Image.open(io.BytesIO(blob)).height // ab.PET_CELL_H
        assert rows > max(r for r, _ in ab.PET_MOODS.values()), f"only {rows} rows"
    assert ab.codex_pet_sheet("definitely-not-a-pet-xyz") is None
    print(f"ok   pulled the {len(blob):,} byte {ab.DEFAULT_PET} sheet out of the Codex app")


def png_dpi(data):
    """Pixels-per-metre from a PNG's pHYs chunk, or None when it has none.

    SwiftBar sizes menu bar art by physical size, not pixels, so a frame with no
    pHYs is read as 72 dpi and drawn at double size beside the 144 dpi glyph.
    """
    raw = base64.b64decode(data)
    at = 8
    while at + 8 <= len(raw):
        length = struct.unpack(">I", raw[at:at + 4])[0]
        kind = raw[at + 4:at + 8]
        if kind == b"pHYs":
            x, y, unit = struct.unpack(">IIB", raw[at + 8:at + 17])
            return x, y, unit
        if kind == b"IDAT":
            return None
        at += 12 + length
    return None


def test_icons(ab):
    if not ab.codex_archives():
        print("skip pet icons (no Codex app installed)")
        return
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("skip pet icons (Pillow not installed, pet is optional)")
        return

    with tempfile.TemporaryDirectory() as tmp:
        # never touch the real cache: a stale crop there would let this pass
        # while asserting on artifacts instead of the crop path
        ab.PET_DIR = os.path.join(tmp, "pet")
        ab.HIDE_PET_FLAG = os.path.join(tmp, "hide-pet")
        seen = {}
        for mood in ab.PET_MOODS:
            data = ab.pet_icon(mood)
            assert data, f"no icon for {mood}"
            w, h = png_size(data)
            assert h == ab.PET_BAR_PX, f"{mood} is {h}px tall, want {ab.PET_BAR_PX}"
            assert 0 < w <= 3 * ab.PET_BAR_PX, f"{mood} is {w}px wide"
            dpi = png_dpi(data)
            assert dpi, f"{mood} has no pHYs chunk, it will draw at double size"
            assert dpi == (5669, 5669, 1), f"{mood} pHYs is {dpi}, want 144 dpi"
            seen[mood] = data
    # if the row/col mapping were wrong every mood would return the same frame
    assert len(set(seen.values())) == len(seen), "moods are not distinct frames"
    print(f"ok   {len(seen)} distinct frames, {ab.PET_BAR_PX}px at 144 dpi")


def test_cache_and_optout(ab):
    if not ab.codex_archives():
        print("skip pet cache (no Codex app installed)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        ab.PET_DIR = os.path.join(tmp, "pet")
        ab.HIDE_PET_FLAG = os.path.join(tmp, "hide-pet")
        first = ab.pet_icon("calm")
        if first is None:
            print("skip pet cache (Pillow not installed)")
            return
        written = os.listdir(ab.PET_DIR)
        assert len(written) == 1, written
        # second call must come off disk, so a broken Pillow cannot matter.
        # Restored afterwards: leaving it stubbed silently broke every later
        # check that needed a real read.
        real_lookup = ab.asar_lookup
        try:
            ab.asar_lookup = lambda *a, **k: (_ for _ in ()).throw(AssertionError("re-read"))
            assert ab.pet_icon("calm") == first
        finally:
            ab.asar_lookup = real_lookup
        open(ab.HIDE_PET_FLAG, "w").close()
        assert ab.pet_icon("calm") is None, "hide flag ignored"
    print("ok   frames cached per sheet version, hide flag respected")


def test_local_pet_folder(ab):
    """A pet folder (pet.json + sheet) wins over the app bundle, and names the pet.

    Custom pets made in Codex live in the cloud, so agentbar reads a local copy
    from a folder in the same shape Codex uses for ~/.codex/pets. The sheet here
    is drawn on the fly: no art is committed.
    """
    try:
        from PIL import Image
    except ImportError:
        print("skip local pet (Pillow not installed)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        folder = os.path.join(tmp, "pets", "kick")
        os.makedirs(folder)
        sheet = Image.new("RGBA", (ab.PET_COLS * 24, ab.PET_CELL_H * 8), (0, 0, 0, 0))
        for row in range(8):
            for col in range(ab.PET_COLS):
                block = Image.new("RGBA", (10 + col, 40 + row * 5), (row * 30, col * 30, 90, 255))
                sheet.paste(block, (col * 24 + 2, row * ab.PET_CELL_H + 10))
        os.makedirs(os.path.join(folder, "art"))
        sheet.save(os.path.join(folder, "art", "sheet.png"))
        with open(os.path.join(folder, "pet.json"), "w") as f:
            f.write('{"id": "kick", "displayName": "Kick", "spritesheetPath": "art/sheet.png"}')
        with open(os.path.join(tmp, "choice"), "w") as f:
            f.write("kick\n")
        saved = (ab.PET_DIRS, ab.PET_CHOICE_PATH, ab.PET_DIR, ab.HIDE_PET_FLAG)
        try:
            ab.PET_DIRS = [os.path.join(tmp, "pets")]
            ab.PET_CHOICE_PATH = os.path.join(tmp, "choice")
            ab.PET_DIR = os.path.join(tmp, "cache")
            ab.HIDE_PET_FLAG = os.path.join(tmp, "hide-pet")
            assert ab.pet_label() == "Kick", ab.pet_label()
            frames = {mood: ab.pet_icon(mood) for mood in ab.PET_MOODS}
            assert all(frames.values()), frames
            assert len(set(frames.values())) == len(frames), "moods are not distinct frames"
            assert all(png_size(f)[1] == ab.PET_BAR_PX for f in frames.values())
            # these figures are over twice as tall as wide: at 18pt a full body
            # leaves the face a few points high, so the bar shows a bust instead
            for frame in frames.values():
                w, h = png_size(frame)
                assert 2 * w > h, f"tall pet drawn full length ({w}x{h})"
            # no choice file falls back to the default pet
            ab.PET_CHOICE_PATH = os.path.join(tmp, "nope")
            assert ab.pet_name() == ab.DEFAULT_PET
        finally:
            ab.PET_DIRS, ab.PET_CHOICE_PATH, ab.PET_DIR, ab.HIDE_PET_FLAG = saved
    print("ok   a local pet folder supplies the sheet and the name")


def test_unknown_pet_is_remembered(ab):
    """A pet name the app does not bundle must not re-read the archive every tick."""
    if not ab.codex_archives():
        print("skip unknown pet (no Codex app installed)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "choice"), "w") as f:
            f.write("no-such-pet-xyz")
        saved = (ab.PET_CHOICE_PATH, ab.PET_DIR, ab.HIDE_PET_FLAG, ab.asar_lookup)
        calls = []
        try:
            ab.PET_CHOICE_PATH = os.path.join(tmp, "choice")
            ab.PET_DIR = os.path.join(tmp, "cache")
            ab.HIDE_PET_FLAG = os.path.join(tmp, "hide-pet")
            real = ab.asar_lookup
            ab.asar_lookup = lambda *a: calls.append(a) or real(*a)
            assert ab.pet_icon("calm") is None
            first = len(calls)
            assert ab.pet_icon("calm") is None
        finally:
            ab.PET_CHOICE_PATH, ab.PET_DIR, ab.HIDE_PET_FLAG, ab.asar_lookup = saved
    # the first miss searches each installed archive once; the next reads none
    assert first == len(ab.codex_archives()), f"{first} reads for one miss"
    assert len(calls) == first, f"archive read again ({len(calls)} reads) for a missing pet"
    print("ok   a pet missing from the app is looked up once per app version")


def test_missing_codex(ab):
    ab.CODEX_ASARS = ("/nope/Codex.app/Contents/Resources/app.asar",)
    ab.PET_DIRS = []
    ab.HIDE_PET_FLAG = "/nope/hide"
    assert ab.pet_icon("calm") is None
    print("ok   no Codex install means no pet, not an error")


if __name__ == "__main__":
    ab = load()
    test_moods(ab)
    test_no_art_in_repo()
    test_archive_search(ab)
    test_asar_lookup(ab)
    test_icons(ab)
    test_cache_and_optout(ab)
    test_local_pet_folder(ab)
    test_unknown_pet_is_remembered(ab)
    test_missing_codex(ab)  # mutates paths, so it runs last
    print("\nall checks passed")
