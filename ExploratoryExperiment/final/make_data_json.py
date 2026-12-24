"""Convert the sheet export (FinalStimuli_sheet.csv) to browser/data.json.

Re-export the 'FinalStimuli' tab as CSV over FinalStimuli_sheet.csv, then:
    python3 make_data_json.py

Warns if a clip's name or start time no longer matches FinalStimuli_excerpts.csv
(the file the audio was cut from); re-run prepare_final_stimuli.py if so.
"""

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHEET = HERE / "FinalStimuli_sheet.csv"
EXCERPTS = HERE / "FinalStimuli_excerpts.csv"
OUT = HERE / "browser" / "data.json"

# data.json field -> start of the sheet's column header (headers are long/multi-line)
FIELDS = {
    "origin": "Origin", "source": "Source", "year": "Year", "composers": "Main Composers",
    "song": "Soundtrack", "clip": "Clip Name", "start": "Start_Timestamp", "era": "Era",
    "animated": "Animated", "fantasy": "Fantasy", "iwant": '"I Want"', "theme": "Theme",
    "gender": "Singer Gender", "influence": "Potential Influence", "lead": "Is Lead",
    "rec_u30": "Recognition Rate (age <30)", "rec_o30": "Recognition Rate (age >=30)",
    "n_u30": "Responses (age <30)", "n_o30": "Responses (age >=30)",
    "rec_all": "Recognition Rate (all", "n_all": "Responses (all",
    "mean_score": "Mean recognition", "pilot_clip": "Pilot clip_id",
}


def main():
    with open(SHEET, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = {}
        for field, prefix in FIELDS.items():
            match = [c for c in reader.fieldnames if c.strip().startswith(prefix)]
            if not match:
                raise SystemExit(f"No column starting with {prefix!r} in {SHEET.name}")
            cols[field] = match[0]
        rows = [{k: (r[c] or "").strip() for k, c in cols.items()} for r in reader if r[cols["clip"]].strip()]

    with open(EXCERPTS, newline="", encoding="utf-8-sig") as f:
        cut = {r["clip_name"]: r for r in csv.DictReader(f)}
    for r in rows:
        c = cut.get(r["clip"])
        if c is None:
            print(f"WARNING: {r['clip']} has no audio (not in {EXCERPTS.name})")
        elif c["start_timestamp"] != r["start"]:
            print(f"WARNING: {r['clip']} starts at {r['start']} in the sheet but audio was cut at "
                  f"{c['start_timestamp']}")
        if c is not None:
            r["youtube"] = c["youtube_url"]

    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {OUT.relative_to(HERE)}")


if __name__ == "__main__":
    main()
