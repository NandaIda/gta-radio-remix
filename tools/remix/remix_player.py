#!/usr/bin/env python3
"""Listen to the remix in the browser, from the original m4a, seeking from piece to piece.

  python tools/remix/remix_player.py [station id] [--port 8767]
  then open http://127.0.0.1:8767/

No audio is made. The page asks for the schedule (schedule.py) and plays the station's m4a with two audio players:
while one plays a piece, the other waits at the next piece's start in the same file and takes over at the cut.
The schedule is rebuilt when you save in the cut editor (segments.json changes).
"""
import argparse
import datetime as dt
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

import schedule
from station_catalog import StationRoutes, catalog


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("station", nargs="?")
    ap.add_argument("--port", type=int, default=8767)
    args = ap.parse_args()
    station_map = catalog()
    if args.station and args.station not in station_map:
        ap.error(f"unknown station: {args.station}")
    cache = {}
    locks = {sid: Lock() for sid in station_map}

    def station(sid):
        seg = schedule.AN / f"{sid}.segments.json"
        version = seg.stat().st_mtime_ns
        cached = cache.get(sid)
        if cached is None or cached[0] != version:
            model = schedule.build(sid)
            if not any(p["b"] > p["a"] for p in model["pieces"]):
                raise ValueError("Mark and save at least one playable segment in the cut editor.")
            cached = cache[sid] = (version, schedule.Station(model))
        return cached[1]

    def rows(stn, c, i, count):
        out, P = [], stn.P
        t = stn.start_of(c, i)
        for c, j, (p, r) in stn.stream(c, i):
            notes = [r] if r != "item" else []
            if P[p].get("leads"):
                notes.append(f"then any {P[p]['leads']}")
            if P[p].get("link"):
                notes.append("linked to the next")
            out.append({"c": c, "j": j, "at": t.isoformat(timespec="milliseconds"), "a": P[p]["a"], "b": P[p]["b"],
                        "kind": P[p]["kind"], "name": P[p]["name"], "notes": notes})
            t += dt.timedelta(seconds=P[p]["b"] - P[p]["a"])
            if len(out) >= count:
                return out

    class H(StationRoutes, BaseHTTPRequestHandler):
        stations = station_map
        page_title = "Radio scheduler"
        default_station = args.station
        def log_message(self, *a):
            pass

        def send(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if getattr(self, "download", None):
                self.send_header("Content-Disposition", f'attachment; filename="{self.download}"')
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
                self.station_page("remix_player.html", sid)
            elif endpoint in ("plan", "model.json"):
                try:
                    with locks[sid]:
                        stn = station(sid)
                        result = self.plan(st, stn, q) if endpoint == "plan" else stn.m
                    if endpoint == "model.json":
                        self.download = f"{sid}.remix.json"
                    self.send(json.dumps(result).encode(), "application/json")
                except FileNotFoundError:
                    self.error("Save or export the station marking in the cut editor first.", 409)
                except (ValueError, OverflowError, TypeError) as exc:
                    self.error(str(exc), 400)
            elif endpoint == "audio":
                self.file(st["audio"])
            else:
                self.send(b"not found", "text/plain", 404)

        def error(self, message, code):
            self.send(json.dumps({"error": message}).encode(), "application/json", code)

        def plan(self, st, stn, q):
            n = int(q.get("count", ["40"])[0])
            if not 1 <= n <= 200:
                raise ValueError("count must be between 1 and 200")
            if "after" in q:
                c, i = map(int, q["after"][0].split(","))
                if c < 0 or (stn.repeat is None and c > 200000) or not 0 <= i < len(stn.cycle(c)):
                    raise ValueError("invalid schedule position")
                i += 1
                if i >= len(stn.cycle(c)):
                    c, i = c + 1, 0
                into = 0.0
            else:
                when = dt.datetime.fromisoformat(q["from"][0]) if "from" in q else dt.datetime.now()
                if when.tzinfo is not None or when < schedule.EPOCH:
                    raise ValueError("Choose a local time on or after 2026-01-01.")
                c, i, into = stn.at(when)
            return {"station": st["name"], "into": into, "rows": rows(stn, c, i, n)}

        def file(self, path):
            """The m4a with byte ranges, so the browser can seek in it."""
            size = path.stat().st_size
            rng = self.headers.get("Range")
            a, b = 0, size - 1
            if rng and rng.startswith("bytes="):
                x, _, y = rng[6:].split(",")[0].partition("-")
                a = int(x) if x else max(0, size - int(y))
                b = int(y) if x and y else size - 1
                b = min(b, size - 1)
            n = b - a + 1
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", "audio/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(n))
            if rng:
                self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.end_headers()
            try:
                with open(path, "rb") as f:
                    f.seek(a)
                    while n > 0:
                        chunk = f.read(min(n, 1 << 20))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        n -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass                                      # the browser cancels range requests when it seeks

    print(f"Radio scheduler: {len(station_map)} recordings at http://127.0.0.1:{args.port}/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
