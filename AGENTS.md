# AGENTS.md

GTA Radio Remix contains two local web tools, Cut Editor and Scheduler. See [README.md](README.md) for setup and the individual guides.

- A full station recording in `media/audio/stations/<recording>.m4a` is required. Chapters and SRT subtitles are optional and speed up marking. Keep manual cuts and transcript editing available when either input is absent.
- Keep tracked catalog templates limited to game names, IDs, and empty station lists. Users fill ignored `data/gamedata.local.json` and `data/local/gta6.local.json` themselves. Use the upstream [gta-radio-player station catalog](https://github.com/ShrikarT/gta-radio-player/blob/main/src/data/stations.json) as a reference for station names and durations. Keep recording identifiers, chapters, and tracklists in local files.
- Keep shared station lookup and station URLs in `tools/remix/station_catalog.py`. GTA VI uses its existing station IDs. Older games use `<game>--<id>` to distinguish repeated station names.
- The editor (`cut_editor.py` / `cut_editor.html`) owns marking and autosave. The scheduler (`remix_player.py` / `remix_player.html`) reads that data and uses the ordering rules in `schedule.py`.
- Preserve compatibility with saved `<id>.segments.json` files. Segment bounds are seconds in the source recording. Test save/reload and scheduler playback together when changing that format.
- Keep recordings, captions, generated analysis, and user markings under the ignored `media/` directory. Keep local environments and secrets out of Git.
- For browser changes, run the affected service and verify its normal UI with a local recording. For cross-tool changes, verify that a saved cut is reflected in the scheduler's plan.
