# Cut Editor

Mark cuts, classify segments, and edit timed transcript cues against a full radio recording.

## Run

Follow the [shared setup](README.md#setup), then run this command from the repository root.

```sh
.venv/bin/python tools/remix/cut_editor.py
```

Open <http://127.0.0.1:8765/> and pick a station.

## Mark a recording

1. Choose **Source timestamps** to jump to a chapter or tracklist marker, or use **Go to second** to enter a timestamp.
2. Listen around the playhead. Use **Add cut at playhead** or press `B`, then drag or nudge the cut to refine its position.
3. Open **More** and classify each piece as song, DJ/talk, ad, station ID, news, PSA, or gap. The scheduler skips gaps.
4. Use **Import SRT** to add timed cues and **Export SRT** to download the edited transcript. You can also edit, classify, or add individual cues in the editor.
5. Use **Export marking** to save and download the timestamp and classification JSON. Open the same station in the [scheduler](README-scheduler.md) to hear the result.

When available, saved marking and automatic cuts take precedence over initial cuts from source timestamps. The editor uses existing classified transcript data or locally supplied captions when available. It generates the visible waveform from the recording if precomputed spectrum data is absent.

## Files and shortcuts

- Saved cuts and classifications go to `media/analysis/vi/<id>.segments.json`. Edits autosave and the previous save is retained as `.json.bak`.
- Add optional chapter timestamps to your ignored local catalog. Additional markers can go in `data/local/chapters-extra.local.json`, keyed by station ID. If you already have JSON3 captions, put them under `media/analysis/source/` and reference their filename in `captions.file` in `<recording>.meta.json` in the same folder.
- Press `1`, `2`, `3`, or `4` to zoom to ±3, ±8, ±20, or ±60 seconds around the playhead. Press `Space` to play or pause and `?` for the full shortcut list.
