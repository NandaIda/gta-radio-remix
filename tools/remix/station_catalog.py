"""Local recordings shared by the cut editor and remix player."""

import json
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
AN = ROOT / "media/analysis/vi"
SOURCE = ROOT / "media/analysis/source"


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def local_catalog(path):
    local = path.with_suffix(".local.json")
    return read_json(local if local.is_file() else path)


def catalog():
    games = local_catalog(ROOT / "data/gamedata.json")["games"]
    gta6 = local_catalog(ROOT / "data/local/gta6.json")
    games.append(dict(gta6, id="gta6"))
    stations = {}
    for game in games:
        gid = game["id"]
        for station in game.get("stations", []):
            sid = station["id"] if gid == "gta6" else f"{gid}--{station['id']}"
            recording = station.get("recording", sid)
            if not recording or Path(recording).name != recording:
                raise ValueError(f"Use a local file stem for recording: {sid}")
            audio = ROOT / f"media/audio/stations/{recording}.m4a"
            if audio.is_file():
                stations[sid] = dict(station, id=sid, game=game.get("name", gid),
                                     recording=recording, audio=audio,
                                     dur=float(station.get("dur", station.get("duration"))))
    return stations


def source_marks(st):
    meta = read_json(SOURCE / f"{st['recording']}.meta.json", {})
    chapters = [(c["t"], c["title"]) for c in meta.get("chapters", [])]
    if not chapters:
        chapters = st.get("chapters") or [(c["t"], c["title"]) for c in st.get("tracklist", [])]
    extra = local_catalog(ROOT / "data/local/chapters-extra.json").get(st["id"], [])
    return sorted({float(t): title for t, title, *_ in [*chapters, *extra]
                   if 0 <= float(t) < st["dur"]}.items())


def captions(st):
    meta = read_json(SOURCE / f"{st['recording']}.meta.json", {})
    info = meta.get("captions")
    if not info:
        return []
    lines = []
    for event in read_json(SOURCE / info["file"], {}).get("events", []):
        a = event.get("tStartMs", 0) / 1000
        b = min(st["dur"], a + event.get("dDurationMs", 0) / 1000)
        text = " ".join("".join(part.get("utf8", "") for part in event.get("segs", [])).split())
        if text and 0 <= a < b:
            lines.append([round(a, 3), round(b, 3), text, "other"])
    return sorted(lines)


class StationRoutes:
    """Shared catalog and station-scoped URLs for the two HTTP handlers."""

    def route(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        parts = url.path.split("/")
        if len(parts) == 4 and parts[1] == "station":
            return parts[2], parts[3], query
        return query.get("station", [self.default_station])[0], url.path.lstrip("/"), query

    def picker(self, sid):
        options = ['<option value="">Choose a station</option>']
        for key, st in self.stations.items():
            selected = " selected" if key == sid else ""
            options.append(f'<option value="{escape(key)}"{selected}>'
                           f'{escape(st["game"].upper())} · {escape(st["name"])}</option>')
        return ('<select aria-label="Station" onchange="if(this.value) '
                "location.href='/station/'+encodeURIComponent(this.value)+'/'\">"
                + "".join(options) + "</select>")

    def home(self, sid):
        if sid in self.stations:
            self.send_response(302)
            self.send_header("Location", f"/station/{sid}/")
            self.end_headers()
        elif sid:
            self.send(b"Unknown station", "text/plain", 404)
        else:
            title = self.page_title
            self.send((f'<!doctype html><meta charset="utf-8"><title>{title}</title>'
                       '<style>body{font:16px system-ui;background:#15181d;color:#eceef2;margin:3rem}'
                       'select{font:inherit;padding:.5rem}</style>'
                       f'<h1>{title}</h1>{self.picker(None)}').encode(), "text/html; charset=utf-8")

    def station_page(self, filename, sid):
        page = (Path(__file__).parent / filename).read_text()
        page = page.replace("<header>", "<header>" + self.picker(sid), 1)
        self.send(page.encode(), "text/html; charset=utf-8")
