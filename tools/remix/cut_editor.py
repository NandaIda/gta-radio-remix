#!/usr/bin/env python3
"""Cut editor: check and correct where a station recording is cut into songs and break items.

  python tools/remix/cut_editor.py [station id] [--port 8765]
  then open http://127.0.0.1:8765

Starts from automatic cuts when available, or from chapter and tracklist timestamps. Once you save, your version
(media/analysis/vi/<id>.segments.json) is what the editor loads and what the remix uses; the previous save is
kept as .segments.json.bak.

The page plays the original recording through short clips the script decodes with ffmpeg, so what you
hear at a cut is sample-exact. It shows the loudness, the music and speech detectors, every transcribed line
with its label (lyric, dj, ad, id, news, psa), and where the music stops.

Saved with the pieces: line labels ("deleted" = a wrong transcript line), corrected line text (line_text, keyed like
the labels by the line's start), lines you added (added_lines: {id, a, b, text, kind}), sound labels, music stops, bookmarks,
notes ({t, text}, free-standing; older saves kept one note per cut) and what plays next: piece["link"] = true (this
piece and the next always play together, in this order) or piece["leads"] = "ad" (the DJ talk at its end announces the
ads, or news, PSA...: after it, once any station IDs have played, comes any piece of that kind; which one doesn't matter).
piece["follows"] = "ad" marks its start: it plays only after any ad (station IDs may sit between), as when the DJ comes
back from the commercials.
piece["free"] = true on a piece inside a chain of links: any piece of its kind may play in its place (an ID and the DJ
talk after the song belong together, the song between them doesn't matter).
"""
import argparse
import base64
import json
import shutil
import struct
import subprocess
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from station_catalog import AN, StationRoutes, captions, catalog, read_json, source_marks

import numpy as np

# pieces; whatever sits inside a song piece (DJ talk and IDs over it included) stays with that song
KINDS = ("song", "dj", "ad", "id", "news", "psa", "gap")
LINE_KINDS = ("lyric", "dj", "ad", "id", "news", "psa", "other")      # what the voice in a transcript line is
LINE_VALUES = LINE_KINDS + ("deleted",)                               # "deleted": a wrong transcript line
SOUND_KINDS = ("music", "bed", "other")                               # stretches you mark that have no voice


def migrate(lines, labels, segs, orig):
    """Older saves had "DJ talk kept with song" as a line and stretch label and as outro/intro pieces. Belonging to a
    song is now only where the piece cuts are, so: such lines go back to what the voice is (DJ talk, or the original
    ID/ad label), voice labels on stretches go (their lines carry them), outro/intro pieces become DJ pieces."""
    lines = dict(lines)
    for k, v in list(lines.items()):
        if v == "song-talk":
            if orig.get(k) in ("lyric", "other"):
                lines[k] = "dj"
            else:
                del lines[k]
        elif v not in LINE_VALUES:
            del lines[k]
    for s in segs:
        if s["kind"] in ("outro", "intro"):
            s["kind"] = "dj"
    return lines, [l for l in labels if l["kind"] in SOUND_KINDS]



def transcript(an, sid):
    """All transcript lines [start, end, text, label], in the order the editor and the merge both use."""
    return sorted([round(l[0], 2), round(l[1], 2), l[2], l[3]]
                  for c in json.load(open(an / f"{sid}.classes.json")).values() for l in c["lines"])


def line_keys(lines):
    """A key per line: its start ("471.80"); a second line starting at the same time (the two transcription runs
    overlap) gets "471.80#2". A label saved under the plain start also covers the later ones, a deletion doesn't."""
    seen, keys = {}, []
    for l in lines:
        k = f"{l[0]:.2f}"
        seen[k] = seen.get(k, 0) + 1
        keys.append(k if seen[k] == 1 else f"{k}#{seen[k]}")
    return keys


def take_notes(segs, notes):
    """Notes used to be one per cut (segment["note"]); move them into the free list of {t, text}."""
    notes = [dict(t=round(float(n["t"]), 2), text=str(n["text"])) for n in notes if str(n.get("text", "")).strip()]
    for s in segs:
        v = (s.pop("note", "") or "").strip()
        if v and not any(abs(n["t"] - s["a"]) < 0.05 and n["text"] == v for n in notes):
            notes.append(dict(t=round(s["a"], 2), text=v))
    return sorted(notes, key=lambda n: n["t"])


def segments_from_blocks(bl, dur):
    """One list of back-to-back segments covering the whole recording."""
    segs = [dict(kind="song", a=s["a"], b=s["b"], name=s["title"], song=s["k"]) for s in bl["songs"]]
    segs += [dict(kind=i["kind"], a=i["a"], b=i["b"], name=i["name"]) for i in bl["items"]]
    segs.sort(key=lambda s: s["a"])
    out, t = [], 0.0
    for s in segs:
        if s["a"] > t + 0.01:
            out.append(dict(kind="gap", a=t, b=s["a"], name=""))
        s["a"] = max(s["a"], t)
        if s["b"] - s["a"] < 0.05:
            continue
        out.append(s)
        t = s["b"]
    if t < dur - 0.01:
        out.append(dict(kind="gap", a=t, b=dur, name=""))
    for s in out:
        s["a"], s["b"] = round(s["a"], 2), round(s["b"], 2)
        s.setdefault("ok", False)
    return out


def load(st):
    sid, dur = st["id"], st["dur"]
    marks = source_marks(st)
    bl = read_json(AN / f"{sid}.blocks.json")
    saved = AN / f"{sid}.segments.json"
    mine = read_json(saved, {})
    segs = mine.get("segments")
    if segs is None:
        if bl:
            segs = segments_from_blocks(bl, dur)
        else:
            seeds = dict(marks)
            seeds.setdefault(0.0, "")
            bounds = sorted(seeds) + [dur]
            segs = [dict(a=a, b=b, name=seeds[a], ok=False,
                         kind="song" if seeds[a] and (st.get("tracklist") or " - " in seeds[a]) else "gap")
                    for a, b in zip(bounds, bounds[1:])]
    songs = bl["songs"] if bl else []
    notes = take_notes(segs, mine.get("notes", []))
    env = music = speech = b""
    env_rate = 1
    spec = AN / f"{sid}.spec.npz"
    if spec.is_file():
        with np.load(spec) as sp:
            env = np.clip(np.round(sp["rms_db"]), -127, 127).astype(np.int8).tobytes()
            env_rate = round(1 / float(sp["hop"]))
    detector = AN / f"{sid}.vamos.npz"
    if detector.is_file():
        with np.load(detector) as v:
            step = max(1, round(0.1 / float(v["frame"])))

            def tenth(x):
                x = np.asarray(x, float)[: len(x) // step * step]
                return np.round(x.reshape(-1, step).mean(1) * 100).astype(np.uint8).tobytes()

            music, speech = tenth(v["d_music"]), tenth(v["d_speech"])
    lines = transcript(AN, sid) if (AN / f"{sid}.classes.json").is_file() else captions(st)
    orig = {f"{l[0]:.2f}": l[3] for l in lines}
    for l in lines:                       # spoken lines in a break piece start out as that piece's kind
        p = next((s for s in segs if s["a"] <= (l[0] + l[1]) / 2 < s["b"]), None)
        if p and p["kind"] in ("dj", "ad", "id", "news", "psa") and l[3] in ("dj", "ad", "id", "news", "psa"):
            l[3] = p["kind"]
    line_labels, labels = migrate(mine.get("line_labels", {}), mine.get("labels", []), segs, orig)
    b64 = lambda a: base64.b64encode(a).decode()
    data = dict(id=sid, name=st["name"], dur=dur, saved=saved.exists(), stamp=mine.get("saved"), segments=segs,
                env=b64(env), env_rate=env_rate, music=b64(music),
                speech=b64(speech), det_rate=10, lines=lines, source_marks=marks,
                talk=[dict(t, song=s["title"]) for s in songs for t in s["talk"]],
                music_stops=[s["music_stop"] for s in songs],
                line_labels=line_labels, labels=labels, stop_fix=mine.get("music_stops", {}),
                bookmarks=mine.get("bookmarks", []), notes=notes, orig=orig,
                line_text=mine.get("line_text", {}), added_lines=mine.get("added_lines", []))
    return data, saved


WAVEFORM_RATE = 20


@lru_cache(maxsize=32)
def waveform(audio, version, start, end):
    """Compute a display-only loudness envelope from 50 ms PCM windows."""
    sample_rate = 4000
    window = sample_rate // WAVEFORM_RATE
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start),
                          "-t", str(end - start), "-i", str(audio), "-ac", "1", "-ar",
                          str(sample_rate), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    samples = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    if len(samples) % window:
        samples = np.pad(samples, (0, window - len(samples) % window))
    power = np.mean(samples.reshape(-1, window) ** 2, axis=1)
    db = 10 * np.log10(np.maximum(power, 1e-12))
    return np.clip(np.round(db), -127, 127).astype(np.int8).tobytes()


def wav(pcm, rate=44100, ch=2):
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * 2, ch * 2, 16) +
            b"data" + struct.pack("<I", len(pcm)) + pcm)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("station", nargs="?")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    station_map = catalog()
    if args.station and args.station not in station_map:
        ap.error(f"unknown station: {args.station}")
    locks = {sid: Lock() for sid in station_map}

    class H(StationRoutes, BaseHTTPRequestHandler):
        stations = station_map
        page_title = "Radio cut editor"
        default_station = args.station

        def send(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            sid, endpoint, q = self.route()
            if endpoint == "favicon.ico":
                return self.send(b"", "image/x-icon", 204)
            if self.path.split("?", 1)[0] == "/":
                return self.home(sid)
            st = self.stations.get(sid)
            if st is None:
                return self.send(b"Unknown station", "text/plain", 404)
            if endpoint == "":
                self.station_page("cut_editor.html", sid)
            elif endpoint == "data":
                data, _ = load(st)
                self.send(json.dumps(data).encode(), "application/json")
            elif endpoint == "waveform":
                try:
                    start, end = int(q["from"][0]), int(q["to"][0])
                except (KeyError, ValueError):
                    return self.send(b"bad waveform range", "text/plain", 400)
                if not 0 <= start < end <= st["dur"] + 1 or end - start > 300:
                    return self.send(b"bad waveform range", "text/plain", 400)
                audio = st["audio"]
                try:
                    env = waveform(audio, audio.stat().st_mtime_ns, start, end)
                except (OSError, subprocess.CalledProcessError):
                    return self.send(b"Could not generate the waveform.", "text/plain", 500)
                self.send(json.dumps(dict(env=base64.b64encode(env).decode(), start=start,
                                          env_rate=WAVEFORM_RATE)).encode(), "application/json")
            elif endpoint == "clip":
                try:
                    a, b = float(q["a"][0]), float(q["b"][0])
                except (KeyError, ValueError):
                    return self.send(b"bad range", "text/plain", 400)
                if not (0 <= a < b <= st["dur"] + 1 and b - a <= 600):
                    return self.send(b"bad range", "text/plain", 400)
                audio = st["audio"]
                pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
                                      "-i", str(audio), "-ac", "2", "-ar", "44100", "-f", "s16le", "-"],
                                     capture_output=True, check=True).stdout
                self.send(wav(pcm), "audio/wav")
            else:
                self.send(b"not found", "text/plain", 404)

        def do_POST(self):
            sid, endpoint, _ = self.route()
            if endpoint != "save" or sid not in self.stations:
                return self.send(b"not found", "text/plain", 404)
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= 16 * 1024 * 1024:
                    raise ValueError("invalid save size")
                body = json.loads(self.rfile.read(size))
                with locks[sid]:
                    self.save(self.stations[sid], body)
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                self.send(json.dumps(dict(error=str(exc))).encode(), "application/json", 400)

        def save(self, st, body):
            data, saved = load(st)
            on_disk = data["stamp"]
            if on_disk != body.get("base"):               # the file was re-cut since this page loaded
                return self.send(json.dumps(dict(error="the cuts were updated since this page loaded; press F5 "
                                                       "(your last change was not saved)")).encode(), "application/json", 409)
            segs = body["segments"]
            lines = body.get("lines", data["line_labels"])
            labels = body.get("labels", data["labels"])
            stops = {str(k): float(v) for k, v in body.get("stops", data["stop_fix"]).items()}
            marks = [dict(t=float(b["t"]), view=float(b.get("view") or 8), note=str(b.get("note", "")))
                     for b in body.get("bookmarks", data["bookmarks"])]
            notes = take_notes(segs, body.get("notes", data["notes"]))
            texts = {str(k): " ".join(str(v).split()) for k, v in body.get("texts", data["line_text"]).items() if str(v).strip()}
            added = [dict(id=str(x["id"]), a=round(float(x["a"]), 3), b=round(float(x["b"]), 3), text=" ".join(str(x["text"]).split()),
                          kind=str(x["kind"])) for x in body.get("added", data["added_lines"])]
            if any(x["kind"] not in LINE_KINDS or not 0 <= x["a"] < x["b"] <= data["dur"] or not x["text"] for x in added):
                return self.send(json.dumps(dict(error="bad added line")).encode(), "application/json", 400)
            lines, labels = migrate(lines, labels, segs, data["orig"])          # a page opened before the change
            if any(v not in LINE_VALUES for v in lines.values()) or any(
                    l["kind"] not in SOUND_KINDS or l["b"] <= l["a"] for l in labels):
                return self.send(json.dumps(dict(error="unknown label")).encode(), "application/json", 400)
            for s in segs:
                for k in ("leads", "follows"):
                    if s.get(k) is not None and s[k] not in KINDS[:-1]:           # any kind but gap
                        del s[k]
            bad = [i for i, s in enumerate(segs) if s["kind"] not in KINDS or not 0 <= s["a"] < s["b"] <= data["dur"] + 0.05
                   or (i and abs(s["a"] - segs[i - 1]["b"]) > 0.001)]
            if not segs or bad or abs(segs[0]["a"]) > 0.001 or abs(segs[-1]["b"] - data["dur"]) > 0.05:
                return self.send(json.dumps(dict(error=f"segments {bad[:5]} don't line up")).encode(), "application/json", 400)
            saved.parent.mkdir(parents=True, exist_ok=True)
            if saved.exists():
                shutil.copy(saved, saved.with_suffix(".json.bak"))
            stamp = str(time.time_ns())
            result = dict(id=data["id"], saved=stamp, segments=segs, line_labels=lines, line_text=texts,
                          added_lines=added, labels=labels, music_stops=stops, bookmarks=marks, notes=notes)
            pending = saved.with_suffix(".json.tmp")
            pending.write_text(json.dumps(result, indent=1, ensure_ascii=False))
            pending.replace(saved)
            ok = sum(1 for s in segs[1:] if s.get("ok"))
            links = sum(1 for s in segs if s.get("link") or s.get("leads")) + sum(1 for s in segs if s.get("follows"))
            print(f"saved {len(segs)} segments, {ok} cuts checked, {len(notes)} notes, {links} links, {len(lines)} lines relabelled, "
                  f"{len(texts)} lines corrected, {len(added)} lines added, "
                  f"{len(labels)} labels, {len(stops)} music stops moved, {len(marks)} bookmarks", flush=True)
            self.send(json.dumps(dict(saved=str(saved), ok=ok, stamp=stamp, marking=result if body.get("export") else None)).encode(), "application/json")

        def log_message(self, *a):
            pass

    print(f"Radio cut editor: {len(station_map)} recordings")
    print(f"open http://127.0.0.1:{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
