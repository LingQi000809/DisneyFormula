"""Make a volume-adjustment clip at the same loudness as the stimuli.

Uses a song that isn't one of the final stimuli. Default: "Love" (Robin Hood,
1973), 0:38-1:00. Cut, faded and normalized with the same code and target as
prepare_final_stimuli.py, then re-measured.

    python3 make_volume_check.py                       -> calibration/volume_check.mp3
    python3 make_volume_check.py --song Higher --start 1:15 --duration 15
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import stimulus_tools as st  # noqa: E402

REPO = HERE.parents[1]
SOURCE_DIRS = [REPO / "DisneyCorpus" / "disney_full", REPO / "DisneyCorpus" / "control_full"]
SR = 44100


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--song", default="Love", help="file name in DisneyCorpus/*_full/")
    ap.add_argument("--start", default="0:38")
    ap.add_argument("--duration", type=float, default=22.0,
                    help="seconds; longer than the stimuli so there's time to adjust")
    ap.add_argument("--target-lufs", type=float, default=-18.0, help="same as the stimuli")
    ap.add_argument("--fade-ms", type=float, default=10.0)
    args = ap.parse_args()

    final = {r["clip_name"] for r in st.read_csv(HERE / "FinalStimuli_excerpts.csv")}
    if args.song in final:
        raise SystemExit(f"{args.song} is one of the final stimuli; pick an unused song")

    src = st.index_audio_files(*SOURCE_DIRS)[st.nfc(args.song).lower()]
    audio = st.cut_excerpt(src, st.parse_timestamp(args.start), args.duration, sr=SR)
    audio = st.apply_fades(audio, SR, args.fade_ms)

    lufs, tp = st.measure_array(audio, SR)
    gain = args.target_lufs - lufs
    if tp + gain > -1.0:
        print(f"warning: true peak would be {tp + gain:.1f} dBTP after gain")
    out = st.write_audio(HERE / "calibration" / "volume_check.mp3", audio * st.db_to_gain(gain), SR)

    l2, tp2 = st.measure_file(out)
    print(f"{out.relative_to(HERE)}: {args.song} from {args.start}, {args.duration:g} s, "
          f"{l2:.1f} LUFS, true peak {tp2:.1f} dBTP")


if __name__ == "__main__":
    main()
