# GTA Radio Remix

Mark GTA radio recordings, then build and preview a playback schedule in your browser. Both tools run locally and share the same station catalog and marking files.

| Tool | What it does | Local address |
| --- | --- | --- |
| [Cut Editor](README-cut-editor.md) | Cut and classify segments, edit timed subtitles, and export marking JSON. | [Port 8765](http://127.0.0.1:8765/) |
| [Scheduler](README-scheduler.md) | Play the saved segments in scheduled order and export the schedule model. | [Port 8767](http://127.0.0.1:8767/) |

## Setup

Install Python 3.10 or newer and FFmpeg. From the repository root, create a virtual environment and install the Python dependency.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p media/audio/stations
```

## Add your own stations

The catalog templates contain game names and empty station lists. Copy the templates to ignored local files and edit those copies.

```sh
cp -n data/gamedata.json data/gamedata.local.json
cp -n data/local/gta6.json data/local/gta6.local.json
```

Add a station object under the appropriate game's `stations` array. This example uses a placeholder station and a duration in seconds. Set the real duration of your recording.

```json
{
  "id": "my-station",
  "name": "My Station",
  "recording": "my-recording",
  "duration": 600
}
```

| Input | Where it goes |
| --- | --- |
| **Full radio recording (.m4a)** · required | Put it in `media/audio/stations/my-recording.m4a`, matching the local `recording` name. If omitted, the filename uses the station ID displayed in the editor URL. |
| **Chapters** · optional | Add `"chapters": [[0, "Intro"], [90, "Part 1"]]` to the local station object. Positions are in seconds and appear under **Source timestamps**. |
| **Subtitles (.srt)** · optional | Select the SRT from any folder using **Import SRT**. Use subtitles timed to the same recording. |

Chapters and SRT speed up marking. The editor also supports manual cuts and transcript entry with just the recording.

For reference, the upstream player lists station names, audio filenames, and durations in its [station catalog](https://github.com/ShrikarT/gta-radio-player/blob/main/src/data/stations.json). Use that as a reference when filling out your local catalog. These tools use local filenames and require no YouTube IDs.

The station picker lists recordings present at startup. Restart both tools after adding recordings. Git ignores the local catalog copies and everything under `media/`.

## Start the tools

Start the editor and scheduler in separate terminals.

```sh
.venv/bin/python tools/remix/cut_editor.py
```

```sh
.venv/bin/python tools/remix/remix_player.py
```

Pick a station in the editor, mark and classify its segments, then open the same station in the scheduler. GTA VI uses the catalog station ID, for example `my-station`. Older games use `<game>--<id>`, for example `iv--my-station`. Both tools accept `/?station=<id>` for direct access.

The tools bind to `127.0.0.1`. Each accepts `--port <number>` and an optional station ID for its initial page.

## Credits

These tools were extracted from the GTA Radio Android workspace. The original browser player is [ShrikarT/gta-radio-player](https://github.com/ShrikarT/gta-radio-player).

## License

The software and its documentation are provided under the [MIT License](LICENSE). Bring your own radio recordings and subtitles. Third-party audio and other media retain their respective rights.
