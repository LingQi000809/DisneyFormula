# Final stimuli

## Prepare audio

```
cd ExploratoryExperiment/final
python3 prepare_final_stimuli.py
```

Reads `FinalStimuli_excerpts.csv` and finds each `clip_name` in `DisneyCorpus/disney_full/` or `control_full/`. Shared functions live in `../stimulus_tools.py`.

- **Cut:** `start_sec`–`end_sec` (8 s), resampled to 44.1 kHz stereo, with a 10 ms fade in and out.
- **Loudness:** one plain gain per excerpt so all 48 sit at the same integrated loudness (−18 LUFS). If any true peak would exceed −1 dBTP, the target is lowered for all excerpts. There's no limiting.
- **Gates:** 250, 500, 1000, 2000, 4000 and 8000 ms prefixes of each *normalized* excerpt, so every gate is as loud as its full excerpt. Each has a 10 ms fade-out at the cut.
- **Anonymize:** random `clip_xxxxxxxx` IDs, new ones rather than the pilot's. They're reused from `private/clip_map.csv` on re-runs.

| Output | |
|---|---|
| `excerpts_8s/<clip>.mp3`, `gated/<clip>_<ms>ms.mp3` | named (git-ignored) |
| `excerpts_8s_anonymized/`, `gated_anonymized/` | for the experiment |
| `private/clip_map.csv`, `private/key.csv` | ID ↔ song (git-ignored; never publish) |
| `loudness_report.csv`, `manifest.csv` | levels, plus every file's measured duration |

Options: `--gates 250 500 …`, `--target-lufs`, `--peak-ceiling`, `--fade-ms`, `--format wav`.

## Stimulus browser

```
cd ExploratoryExperiment/final
python3 -m http.server 8765
```

Open http://localhost:8765/browser/ (`#era1`, `#era2`, `#era3` link to a tab). The page reads `browser/data.json` and plays `../excerpts_8s/` and `../gated/`. Those paths are the `AUDIO_BASE` and `GATE_BASE` constants at the top of the script.
