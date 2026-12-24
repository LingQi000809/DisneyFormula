"""Reusable building blocks for preparing listening-experiment stimuli.

Everything works on in-memory float arrays (frames x channels) so steps can
be chained freely:

    audio = cut_excerpt(src, start_s=73, duration_s=8, sr=44100)
    audio = apply_fades(audio, sr, fade_ms=10)
    lufs, tp = measure_array(audio, sr)
    ...
    write_audio(path, audio * db_to_gain(g), sr)
    for gate_ms, g in make_gates(audio, sr, [250, 500, 1000]): ...

Decoding, resampling, loudness measurement and MP3 encoding all go through
ffmpeg, which must be on PATH. Used by final/prepare_final_stimuli.py; the
pilot's prepare_stimuli.py predates this module and is left as it was.
"""

import csv
import re
import secrets
import subprocess
import unicodedata
from pathlib import Path

import numpy as np

AUDIO_EXTENSIONS = (".mp3", ".wav", ".flac", ".m4a", ".aiff", ".ogg")


# --------------------------------------------------------------------------
# Names and files
# --------------------------------------------------------------------------

def parse_timestamp(ts):
    """'2:10' -> 130.0, '1:02:03' -> 3723.0, '45' -> 45.0"""
    seconds = 0.0
    for part in str(ts).strip().split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def nfc(s):
    """macOS stores filenames decomposed (NFD); CSVs are usually NFC."""
    return unicodedata.normalize("NFC", s)


def index_audio_files(*folders):
    """Map lower-cased NFC stem -> path across folders. A stem found in two
    folders is an error, so every song has exactly one source file."""
    index = {}
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            raise FileNotFoundError(f"Audio folder not found: {folder}")
        for p in folder.iterdir():
            if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS:
                key = nfc(p.stem).lower()
                if key in index:
                    raise ValueError(f"'{p.stem}' exists in both {index[key].parent} "
                                     f"and {p.parent}")
                index[key] = p
    return index


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fieldnames=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = fieldnames or (list(rows[0].keys()) if rows else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------
# Decoding, cutting, fading, encoding
# --------------------------------------------------------------------------

def cut_excerpt(path, start_s, duration_s, sr=44100, channels=2):
    """Decode `duration_s` seconds of `path` from `start_s`, resampled to `sr`.

    The seek is sample-accurate (ffmpeg -ss after -i decodes from the start
    and discards). Returns float32 array [frames x channels]."""
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
         "-i", str(path), "-ss", f"{start_s:.6f}", "-t", f"{duration_s:.6f}",
         "-af", f"aresample={sr}:filter_size=64:phase_shift=10:cutoff=0.97",
         "-ac", str(channels), "-f", "f32le", "pipe:1"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode(errors="replace").strip())
    audio = np.frombuffer(proc.stdout, dtype="<f4").reshape(-1, channels).copy()

    expected = int(round(duration_s * sr))
    if len(audio) < expected - 1:
        raise ValueError(f"only {len(audio) / sr:.3f} s available from {start_s:g} s "
                         f"(wanted {duration_s:g} s); file ends early?")
    return audio[:expected]


def apply_fades(audio, sr, fade_ms=10.0, fade_in=True, fade_out=True):
    """Linear fade in/out (in place on a copy) to avoid clicks at cut points."""
    audio = audio.copy()
    n = min(int(round(fade_ms / 1000 * sr)), len(audio) // 2)
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n, dtype=audio.dtype)[:, None]
        if fade_in:
            audio[:n] *= ramp
        if fade_out:
            audio[-n:] *= ramp[::-1]
    return audio


def write_audio(path, audio, sr, fmt=None, mp3_bitrate="192k"):
    """Write float audio to wav/flac/mp3 via ffmpeg (format from extension)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = fmt or path.suffix.lstrip(".").lower()
    codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", mp3_bitrate],
             "wav": ["-c:a", "pcm_s16le"],
             "flac": ["-c:a", "flac"]}[fmt]
    raw = np.ascontiguousarray(audio, dtype="<f4").tobytes()
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "f32le", "-ar", str(sr), "-ac", str(audio.shape[1]), "-i", "pipe:0",
         *codec, "-map_metadata", "-1", str(path)],
        input=raw, capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode(errors="replace").strip())
    return path


def file_duration(path):
    """Decoded duration in seconds (ffprobe)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True,
    ).stdout.strip()
    return float(out)


# --------------------------------------------------------------------------
# Loudness (ffmpeg ebur128: ITU-R BS.1770 K-weighted, gated integrated loudness)
# --------------------------------------------------------------------------

_I_RE = re.compile(r"I:\s+(-?[\d.]+|-inf)\s+LUFS")
_TP_RE = re.compile(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf)\s+dBFS")


def _parse_ebur128(stderr):
    i_vals, tp_vals = _I_RE.findall(stderr), _TP_RE.findall(stderr)
    if not i_vals or not tp_vals:
        raise RuntimeError("could not parse ffmpeg ebur128 output")
    return float(i_vals[-1]), float(tp_vals[-1])   # summary is the last match


def measure_array(audio, sr):
    """(integrated loudness LUFS, true peak dBTP) of an in-memory signal."""
    raw = np.ascontiguousarray(audio, dtype="<f4").tobytes()
    proc = subprocess.run(
        ["ffmpeg", "-nostats", "-hide_banner",
         "-f", "f32le", "-ar", str(sr), "-ac", str(audio.shape[1]), "-i", "pipe:0",
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        input=raw, capture_output=True,
    )
    return _parse_ebur128(proc.stderr.decode(errors="replace"))


def measure_file(path):
    proc = subprocess.run(
        ["ffmpeg", "-nostats", "-hide_banner", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
    )
    return _parse_ebur128(proc.stderr.decode(errors="replace"))


def db_to_gain(db):
    return 10 ** (db / 20)


def common_loudness_gains(measured, target_lufs=-18.0, peak_ceiling=-1.0):
    """One plain gain per item so all land at the same loudness, no limiting.

    measured: key -> (lufs, true_peak). If reaching `target_lufs` would push
    any item's true peak over `peak_ceiling`, the common target is lowered for
    ALL items. Returns (gains_db: key -> dB, target, limiting_key_or_None)."""
    silent = [k for k, (l, _) in measured.items() if not np.isfinite(l)]
    if silent:
        raise ValueError(f"silent item(s), check timestamps: {', '.join(silent)}")
    target, limiter = target_lufs, None
    for key, (lufs, tp) in measured.items():
        max_target = lufs + (peak_ceiling - tp)    # puts this peak at the ceiling
        if max_target < target:
            target, limiter = max_target, key
    return {k: target - l for k, (l, _) in measured.items()}, target, limiter


# --------------------------------------------------------------------------
# Gating
# --------------------------------------------------------------------------

def make_gates(audio, sr, gate_durations_ms, ramp_ms=10.0):
    """Yield (gate_ms, gate_audio): onset-aligned prefixes of `audio`.

    A gate is the first N ms of the (already normalized, faded-in) excerpt, so
    every gate of a clip has the same level as the full excerpt. A short fade-
    out is applied at each cut point. Gates longer than `audio` are skipped."""
    for gate_ms in gate_durations_ms:
        n = int(round(gate_ms / 1000 * sr))
        if n > len(audio):
            print(f"  skipping {gate_ms:g} ms gate: excerpt is only "
                  f"{len(audio) / sr * 1000:.0f} ms")
            continue
        yield gate_ms, apply_fades(audio[:n], sr, ramp_ms, fade_in=False)


def gate_label(gate_ms):
    """250 -> '250ms', 1000 -> '1000ms' (matches create_gated_stimuli.py)."""
    return f"{gate_ms:g}ms"


# --------------------------------------------------------------------------
# Anonymization
# --------------------------------------------------------------------------

def assign_ids(keys, existing=None, prefix="clip_", nbytes=4):
    """Random, stable IDs: keys already in `existing` keep their ID, new keys
    get a fresh unused one. Returns key -> id (including old entries)."""
    ids = dict(existing or {})
    used = set(ids.values())
    for key in keys:
        if key in ids:
            continue
        cid = f"{prefix}{secrets.token_hex(nbytes)}"
        while cid in used:
            cid = f"{prefix}{secrets.token_hex(nbytes)}"
        ids[key] = cid
        used.add(cid)
    return ids
