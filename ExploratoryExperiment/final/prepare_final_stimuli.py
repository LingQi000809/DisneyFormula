"""Cut, loudness-normalize, gate and anonymize the final experiment stimuli.

Input: FinalStimuli_excerpts.csv (one row per excerpt: clip_name, start_sec,
end_sec, origin, pilot_clip_id, ...). Each clip's full song is looked up by
clip_name in DisneyCorpus/disney_full/ or DisneyCorpus/control_full/.

Step 1 - cut       start_sec..end_sec, resampled to 44.1 kHz stereo,
                   10 ms linear fade in/out.
Step 2 - loudness  every excerpt gets one plain gain so all 48 land at the
                   same integrated loudness (BS.1770). If --target-lufs would
                   push any true peak above --peak-ceiling, the target is
                   lowered for ALL excerpts (no limiting, dynamics untouched).
Step 3 - gates     onset-aligned prefixes of each normalized excerpt at
                   --gates ms, each with a 10 ms fade-out at the cut. Gates
                   keep the full excerpt's gain, so they're as loud as it.
Step 4 - anonymize copies of excerpts and gates under random IDs
                   (clip_3f9a1c2e.mp3, clip_3f9a1c2e_250ms.mp3). IDs are new
                   (not the pilot's) and are reused from private/clip_map.csv
                   on re-runs, so they stay stable.

Outputs (next to this script):
    excerpts_8s/<clip>.mp3                 named excerpts      (git-ignored)
    gated/<clip>_<gate>ms.mp3              named gates         (git-ignored)
    excerpts_8s_anonymized/clip_<id>.mp3
    gated_anonymized/clip_<id>_<gate>ms.mp3
    private/clip_map.csv, private/key.csv  never publish       (git-ignored)
    loudness_report.csv, manifest.csv      every file with measured duration (no IDs)
    private/manifest_anonymized.csv        same, with anonymized file + clip_id

Usage:
    python3 prepare_final_stimuli.py
    python3 prepare_final_stimuli.py --gates 250 500 1000 2000 4000 8000 --format wav
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import stimulus_tools as st  # noqa: E402

REPO = HERE.parents[1]
SOURCE_DIRS = [REPO / "DisneyCorpus" / "disney_full", REPO / "DisneyCorpus" / "control_full"]
PILOT_TITLES = HERE.parent / "pilot" / "song_titles.csv"   # alternates for key.csv

GATES_MS = [250, 500, 1000, 2000, 4000, 8000]
SR = 44100
DURATION_TOLERANCE_S = 0.050


def song_title(song):
    """'For the First Time in Forever (excerpt 1, starts 1:56)' -> without the note."""
    return re.sub(r"\s*\(excerpt[^)]*\)\s*$", "", song).strip()


def load_alternates(path):
    alts = {}
    if Path(path).exists():
        for r in st.read_csv(path):
            alts[st.nfc(r["excerpt"])] = [r[k].strip() for k in r if k.startswith("alternate") and r[k].strip()]
    return alts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", type=Path, default=HERE / "FinalStimuli_excerpts.csv")
    ap.add_argument("--gates", type=float, nargs="+", default=GATES_MS, help="gate lengths in ms")
    ap.add_argument("--fade-ms", type=float, default=10.0)
    ap.add_argument("--target-lufs", type=float, default=-18.0)
    ap.add_argument("--peak-ceiling", type=float, default=-1.0,
                    help="max true peak (dBTP) after gain; -1 leaves headroom for MP3")
    ap.add_argument("--format", default="mp3", choices=["mp3", "wav", "flac"])
    ap.add_argument("--out", type=Path, default=HERE, help="output root")
    args = ap.parse_args()

    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg not found on PATH")
    ext = "." + args.format
    out = args.out
    d_named, d_gated = out / "excerpts_8s", out / "gated"
    d_anon, d_gated_anon = out / "excerpts_8s_anonymized", out / "gated_anonymized"
    d_private = out / "private"

    rows = st.read_csv(args.csv)
    sources = st.index_audio_files(*SOURCE_DIRS)

    # ---- 1. cut ---------------------------------------------------------
    excerpts, failed = {}, []
    for r in rows:
        name = r["clip_name"].strip()
        src = sources.get(st.nfc(name).lower())
        if src is None:
            failed.append(f"{name}: no audio file in {', '.join(d.name for d in SOURCE_DIRS)}")
            continue
        start, end = float(r["start_sec"]), float(r["end_sec"])
        try:
            audio = st.cut_excerpt(src, start, end - start, sr=SR)
            excerpts[name] = st.apply_fades(audio, SR, args.fade_ms)
        except Exception as e:
            failed.append(f"{name}: {e}")
    print(f"Cut {len(excerpts)}/{len(rows)} excerpts")
    if not excerpts:
        raise SystemExit("\n".join(failed) or "Nothing to do.")

    # ---- 2. one common loudness ----------------------------------------
    before = {k: st.measure_array(a, SR) for k, a in excerpts.items()}
    gains, target, limiter = st.common_loudness_gains(before, args.target_lufs, args.peak_ceiling)
    if limiter:
        print(f"Target lowered from {args.target_lufs:g} to {target:.1f} LUFS so "
              f"'{limiter}' stays under {args.peak_ceiling:g} dBTP")
    else:
        print(f"Target {target:.1f} LUFS")

    # fresh outputs each run so removed clips/gates don't linger
    for d in (d_named, d_gated, d_anon, d_gated_anon):
        if d.exists():
            shutil.rmtree(d)

    old_ids = {}
    map_path = d_private / "clip_map.csv"
    if map_path.exists():
        old_ids = {r["clip_name"]: r["clip_id"] for r in st.read_csv(map_path)}
    ids = st.assign_ids(sorted(excerpts), existing=old_ids)

    by_name = {r["clip_name"].strip(): r for r in rows}
    report, manifest = [], []

    def record(path, anon_path, name, gate_ms, expected_s):
        dur = st.file_duration(path)
        manifest.append({
            "file": path.relative_to(out).as_posix(),
            "anonymized_file": anon_path.relative_to(out).as_posix(),
            "clip_name": name, "clip_id": ids[name],
            "gate_ms": f"{gate_ms:g}" if gate_ms else "full",
            "expected_s": f"{expected_s:.3f}", "measured_s": f"{dur:.3f}",
            "off_by_ms": f"{(dur - expected_s) * 1000:+.0f}",
        })

    # ---- 3. write excerpts + gates --------------------------------------
    for name, audio in excerpts.items():
        g = gains[name]
        norm = audio * st.db_to_gain(g)
        cid = ids[name]

        p = st.write_audio(d_named / f"{name}{ext}", norm, SR)
        pa = d_anon / f"{cid}{ext}"
        pa.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, pa)
        record(p, pa, name, None, len(norm) / SR)

        l_after, tp_after = st.measure_file(p)
        l0, tp0 = before[name]
        r = by_name[name]
        report.append({
            "clip_name": name, "origin": r["origin"], "start": r["start_timestamp"],
            "lufs_before": f"{l0:.1f}", "true_peak_before": f"{tp0:.1f}", "gain_db": f"{g:+.1f}",
            "lufs_after": f"{l_after:.1f}", "true_peak_after": f"{tp_after:.1f}",
        })
        print(f"  {name:32s} {l0:6.1f} -> {l_after:6.1f} LUFS  (gain {g:+5.1f} dB, "
              f"peak {tp_after:5.1f} dBTP)")

        for gate_ms, gate in st.make_gates(norm, SR, args.gates, ramp_ms=args.fade_ms):
            lab = st.gate_label(gate_ms)
            p = st.write_audio(d_gated / f"{name}_{lab}{ext}", gate, SR)
            pa = d_gated_anon / f"{cid}_{lab}{ext}"
            pa.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, pa)
            record(p, pa, name, gate_ms, len(gate) / SR)

    # ---- 4. reports + private key ---------------------------------------
    st.write_csv(out / "loudness_report.csv", report)
    # public manifest has no IDs; the ID <-> name version stays in private/
    st.write_csv(d_private / "manifest_anonymized.csv", manifest)
    st.write_csv(out / "manifest.csv",
                 [{k: v for k, v in m.items() if k not in ("anonymized_file", "clip_id")} for m in manifest])

    st.write_csv(map_path, [
        {"clip_id": ids[n], "clip_name": n, "origin": by_name[n]["origin"],
         "source_file": sources[st.nfc(n).lower()].name, "start": by_name[n]["start_timestamp"],
         "pilot_clip_id": by_name[n].get("pilot_clip_id", "")}
        for n in sorted(excerpts, key=lambda n: ids[n])
    ])
    alts = load_alternates(PILOT_TITLES)
    key_rows = []
    for n in sorted(excerpts, key=lambda n: ids[n]):
        a = alts.get(n, [])
        key_rows.append({"clip_id": ids[n], "title": song_title(by_name[n]["song"]),
                         **{f"alternate {i}": (a[i - 1] if i <= len(a) else "") for i in (1, 2, 3)}})
    st.write_csv(d_private / "key.csv", key_rows)

    # ---- summary --------------------------------------------------------
    after = np.array([float(r["lufs_after"]) for r in report])
    peaks = np.array([float(r["true_peak_after"]) for r in report])
    n_gates = sum(1 for m in manifest if m["gate_ms"] != "full")
    print(f"\n{len(report)} excerpts + {n_gates} gates written under {out}")
    print(f"Loudness: {after.min():.1f} to {after.max():.1f} LUFS "
          f"(spread {after.max() - after.min():.1f} LU), max true peak {peaks.max():.1f} dBTP")

    off = [m for m in manifest if abs(float(m["off_by_ms"])) > DURATION_TOLERANCE_S * 1000]
    if off:
        print(f"\n{len(off)} file(s) off by more than {DURATION_TOLERANCE_S * 1000:.0f} ms:")
        for m in off:
            print(f"  - {m['file']}: {m['measured_s']} s (expected {m['expected_s']})")
    else:
        print(f"All durations within {DURATION_TOLERANCE_S * 1000:.0f} ms of target")
    if failed:
        print(f"\n{len(failed)} excerpt(s) failed:")
        for msg in failed:
            print(f"  - {msg}")


if __name__ == "__main__":
    main()
