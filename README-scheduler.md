# Scheduler

Build and preview radio schedules from saved cuts. The browser seeks through the full station recording to play each scheduled segment.

## Run

Follow the [shared setup](README.md#setup), then run this command from the repository root.

```sh
.venv/bin/python tools/remix/remix_player.py
```

Open <http://127.0.0.1:8767/> and pick a station.

## Preview and export

1. Save or export the station in the [Cut Editor](README-cut-editor.md). The scheduler reads `media/analysis/vi/<id>.segments.json` and rebuilds that station's model on the next request after changes.
2. Select **Play now** or **Play from this time**. The list shows each piece's scheduled local time and its start and end timestamps in the original recording. Supported schedule times start on January 1, 2026.
3. Select **Hear the next switch** to preview a transition, or **Next piece** to advance.
4. Select **Export schedule** to download `<id>.remix.json`, which contains the model used to generate play order.

The scheduler skips segments marked `gap`. For talk-only markings, it loops through playable segments in recording order. If a station has no saved marking or playable segments, return to the editor to classify and save a piece.

## Command line

Replace `<id>` with the station ID used in the browser.

```sh
.venv/bin/python tools/remix/schedule.py <id> plan 2026-01-02T12:00:00 10
.venv/bin/python tools/remix/schedule.py <id> export
```

The first command prints 10 minutes of the schedule. The second writes `media/analysis/vi/<id>.remix.json`.
