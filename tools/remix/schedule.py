#!/usr/bin/env python3
"""The remix: which piece of a station recording plays at a given local time, built from the pieces you checked in
the cut editor (media/analysis/vi/<id>.segments.json). One seeded integer generator
(SplitMix64), no floating-point randomness, so the same station and local time give the same audio on any device.

  python tools/remix/schedule.py <station id> export
      writes media/analysis/vi/<id>.remix.json: the pieces (cut times in the one m4a) and the units below
  python tools/remix/schedule.py <station id> check [cycles]
      builds that many cycles (default 300) and checks every rule
  python tools/remix/schedule.py <station id> find <words> [YYYY-MM-DD]
      local times that day when a piece whose name has those words plays
  python tools/remix/schedule.py <station id> plan [YYYY-MM-DDTHH:MM[:SS]] [minutes]
      the mix from that time (default: now, 60 min) as positions in the m4a: where to seek and until when.
      The browser plays the original m4a by seeking.

What plays together (your links in the cut editor):
  song unit  a song (the piece holds the DJ talk over its intro and outro) and any piece linked to it, such as
             All Night Long and the DJ banter after it. Its break is set by the "then any" of its last piece:
             "ad" (the DJ announced commercials), "news", or none.
  wrapper    pieces linked across "any song": ID mall days, any song, DJ mannequin. The ID takes the last ID slot
             of a break, then a plain song plays, then the DJ takes the first DJ slot of that song's break.
  item       every other piece: a station ID, a DJ on its own, an ad (a PSA counts as an ad), news. Linked items
             (an ID and the DJ talk after it) are one item with a deck and break slot of their own ("id+dj").
"After any" (your "after any ad" mark on a piece's start): the piece plays only after a piece of that kind, station
IDs may sit between, as when the DJ comes back from the commercials ("I hope you were paying attention to all those
commercials"). Such an item (also one whose linked IDs come first) stays in its kind's deck and takes the next
slot of its kind that comes after one;
a song unit with it is placed right after a song whose DJ announces that kind.
Break patterns: what the recording plays between two songs, as kinds ("id ad ad id", "dj", "news id", ...), kept
per class of the song before it, so a song whose DJ announces commercials is always followed by an ad break
(station IDs may come first, as in the recording).

A cycle plays every song once:
  - songs that announce a break (ad or news) are spread out, 1 to 4 plain songs between them, as in the
    recording; the news ones evenly among them; the same artist never plays twice in a row
  - a song, ID, DJ link or ad comes back only after at least 3/4 of its kind has played (about 4 hours)
  - every break pattern of a class is used once a cycle (a class with more songs than patterns repeats one),
    spaced from its last use like the decks below
  - each slot takes the next item of its kind from a shuffled deck, so every ID, DJ link, ad and news item
    plays once a cycle before any repeats; an "after any ad" item waits in the deck for the next slot of its kind
    that comes after an ad, and takes it before the unmarked ones
Cycles run back to back from local midnight 2026-01-01; a cycle's length depends on its draws, so the position
at a time is found by adding cycle lengths from there.
"""
import datetime as dt
import json
import sys
from collections import Counter
from station_catalog import AN
MASK = (1 << 64) - 1
GOLD = 0x9E3779B97F4A7C15
EPOCH = dt.datetime(2026, 1, 1)
DECK = {"psa": "ad"}                      # PSAs play in ad breaks
deck_kind = lambda k: DECK.get(k, k)


class Rng:
    """SplitMix64."""

    def __init__(self, seed):
        self.s = seed & MASK

    def next(self):
        self.s = (self.s + GOLD) & MASK
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def below(self, n):
        return self.next() % n

    def shuffle(self, xs):
        xs = list(xs)
        for i in range(len(xs) - 1, 0, -1):
            j = self.below(i + 1)
            xs[i], xs[j] = xs[j], xs[i]
        return xs


def fnv1a(s):
    h = 0xCBF29CE484222325
    for b in s.encode():
        h = ((h ^ b) * 0x100000001B3) & MASK
    return h


def build(sid):
    """The remix model from the checked pieces: pieces, song units, wrappers, items and break patterns."""
    S = [s for s in json.load(open(AN / f"{sid}.segments.json"))["segments"] if s["kind"] != "gap"]
    pieces = []
    for s in S:
        p = {"a": round(s["a"], 3), "b": round(s["b"], 3), "kind": s["kind"], "name": s["name"]}
        for k in ("link", "free"):
            if s.get(k):
                p[k] = True
        if s.get("leads"):
            p["leads"] = deck_kind(s["leads"])
        if s.get("follows"):
            p["follows"] = deck_kind(s["follows"])
        pieces.append(p)
    chains, i = [], 0
    while i < len(S):
        j = i
        while S[j].get("link") and j + 1 < len(S):
            j += 1
        chains.append(list(range(i, j + 1)))
        i = j + 1

    def song_unit(ch):
        k = next(k for k in ch if S[k]["kind"] == "song")
        title, _, artist = S[k]["name"].partition(" - ")
        last = pieces[ch[-1]]
        return {"pieces": ch, "title": title, "artist": artist, "cls": last.get("leads", ""),
                "after": pieces[ch[0]].get("follows", ""),
                "starts": deck_kind(S[ch[0]]["kind"]), "ends": deck_kind(last["kind"])}

    def item_after(ch):
        """An item's "after any": that of its first piece, or of the first piece after linked station IDs."""
        for k in ch:
            if S[k].get("follows"):
                return deck_kind(S[k]["follows"])
            if S[k]["kind"] != "id":
                return ""
        return ""

    songs, wrappers, items, tokens = [], [], [], []      # tokens: the recording as songs and break slots
    for ch in chains:
        free = [k for k in ch if S[k].get("free")]
        if free:
            f = free[0]
            pre, post = [k for k in ch if k < f], [k for k in ch if k > f]
            wrappers.append({"pre": pre, "post": post})
            tokens += [deck_kind(S[k]["kind"]) for k in pre]
            songs.append(song_unit([f]))                   # the song in the middle is an ordinary song too
            tokens.append(len(songs) - 1)
            tokens += [deck_kind(S[k]["kind"]) for k in post]
        elif any(S[k]["kind"] == "song" for k in ch):
            songs.append(song_unit(ch))
            tokens.append(len(songs) - 1)
        else:
            # linked items ("id+dj") have a deck and a slot of their own, so they play where the recording had one
            key = "+".join(deck_kind(S[k]["kind"]) for k in ch)
            items.append({"pieces": ch, "kind": key, "after": item_after(ch)})
            tokens.append(key)
    patterns = {}
    pos = [n for n, t in enumerate(tokens) if isinstance(t, int)]
    for a, b in zip(pos, pos[1:]):                        # the break after the last song is cut off: left out
        patterns.setdefault(songs[tokens[a]]["cls"], []).append(tokens[a + 1:b])
    return {"id": sid, "pieces": pieces, "songs": songs, "wrappers": wrappers, "items": items, "patterns": patterns}


class Station:
    def __init__(self, model):
        self.m = model
        self.sid = model["id"]
        self.P = model["pieces"]
        self.songs = model["songs"]
        self.repeat = None
        if not self.songs:
            self.repeat = [(p, "item") for p in range(len(self.P))]
        elif len(self.songs) == 1 and not model["patterns"]:
            self.repeat = [(p, "song") for p in self.songs[0]["pieces"]]
        self.by_kind, self.slot = {}, {}
        for it in model["items"]:
            self.slot[it["pieces"][0]] = (it["kind"], len(self.by_kind.setdefault(it["kind"], [])))
            self.by_kind[it["kind"]].append(it)
        self.cache, self.lengths, self.orders, self.wraps, self.pats = {}, {}, {}, {}, {}

    def rng(self, c, what):
        """A generator of its own for each cycle and each draw (song order, patterns, wrappers, each deck)."""
        return Rng(fnv1a(f"{self.sid}/{what}") ^ (((c + 1) * GOLD) & MASK))

    def art(self, n):
        return self.songs[n]["artist"].lower()

    @staticmethod
    def spaced(rng, ids, played):
        """ids in a random order, long after their last play: an item that was the i-th of the n played in the cycle
        before may not come before position i - n/4, so at least 3/4 of a deck plays between two plays of it (one
        not played then can come anywhere)."""
        ids = list(ids)
        last = {x: i for i, x in enumerate(played)}       # an item played twice counts by its later play
        recency = sorted(ids, key=lambda x: last.get(x, -1))    # not played: first; stable, so deterministic
        rank = {x: i for i, x in enumerate(recency)}
        n, room, rest, out = len(ids), max(1, len(ids) // 4), rng.shuffle(ids), []
        for j in range(n):
            k = next(k for k, x in enumerate(rest) if rank[x] <= j + room)
            out.append(rest.pop(k))
        return out

    def song_order(self, c):
        """Songs of cycle c: break songs spread out, plain songs between, no artist twice in a row and every song
        at least half a cycle after its last play (also across the join with the cycle before, so the orders are
        made one after another from cycle 0)."""
        for k in range(len(self.orders), c + 1):
            self.orders[k] = self._order(k, self.orders[k - 1] if k else [])
        return self.orders[c]

    def _order(self, c, prev):
        U, rng, art = self.songs, self.rng(c, "songs"), self.art
        before = prev[-1] if prev else None
        tied = [n for n, u in enumerate(U) if u["after"]]           # play only after a break: placed last, below
        group = lambda cls: self.spaced(rng, [n for n, u in enumerate(U) if u["cls"] == cls and not u["after"]],
                                        [n for n in prev if U[n]["cls"] == cls])
        plain = group("")
        # break songs: the news ones evenly spread among the others (as in the recording, about every 13 songs)
        rare = sorted({u["cls"] for u in U if u["cls"] and not u["after"]}, key=lambda k: (sum(u["cls"] == k for u in U), k))
        brk = group(rare[-1]) if rare else []
        for cls in rare[:-1]:
            few = group(cls)
            total = len(brk) + len(few)
            phase = rng.below(max(1, total // len(few)))
            at = {(k * total) // len(few) + phase for k in range(len(few))}
            it_few, it_brk = iter(few), iter(brk)
            brk = [next(it_few) if i in at else next(it_brk) for i in range(total)]
        gaps = [1 if k < len(plain) else 0 for k in range(len(brk))]
        extra, cap = len(plain) - sum(gaps), max(4, -(-len(plain) // max(1, len(brk))) + 1)
        while brk and extra > 0:
            k = rng.below(len(gaps))
            if gaps[k] < cap:
                gaps[k] += 1
                extra -= 1
        order, p = [], 0
        for k, n in enumerate(brk):
            order += plain[p:p + gaps[k]]
            p += gaps[k]
            order.append(n)
        order += plain[p:]
        # a song that plays only after a break of some kind goes right after a song that announces that kind
        for n in self.spaced(rng, tied, [n for n in prev if U[n]["after"]]):
            spots = [i for i, m in enumerate(order) if U[m]["cls"] == U[n]["after"]
                     and not (i + 1 < len(order) and U[order[i + 1]]["after"])]
            at = spots[rng.below(len(spots))] + 1 if spots else rng.below(len(order) + 1)
            order.insert(at, n)
        fixed = lambda o, k: U[o[k]]["after"] or (k + 1 < len(o) and U[o[k + 1]]["after"])     # a tied pair stays
        clash = lambda o, i: 0 <= i - 1 and i < len(o) and art(o[i]) == art(o[i - 1])
        full = lambda o: ([before] if before is not None else []) + o
        for i in range(len(order)):                       # swap within the class to keep the spacing
            if not clash(full(order), i + (before is not None)) or fixed(order, i):
                continue
            for j in sorted(range(len(order)), key=lambda j: (abs(j - i), j)):      # nearest first: keeps the spacing
                if j == i or bool(U[order[j]]["cls"]) != bool(U[order[i]]["cls"]) or fixed(order, j):
                    continue
                o = order[:]
                o[i], o[j] = o[j], o[i]
                f, d = full(o), before is not None
                if not any(clash(f, k + d) for k in (i, i + 1, j, j + 1)):
                    order = o
                    break
        return order

    def cycle(self, c):
        """[(piece index, role)] for cycle c; role: song, item, wrap. Made one after another from cycle 0, since
        each cycle's decks follow from what the cycle before played."""
        if self.repeat is not None:
            return self.repeat
        if c in self.cache:
            return self.cache[c]
        for k in range(len(self.cache), c):
            self.cycle(k)
        played = {}                                       # kind -> deck indices in the order the cycle before played them
        for p, r in self.cache.get(c - 1, []):
            if r == "item" and p in self.slot:
                kind, i = self.slot[p]
                played.setdefault(kind, []).append(i)
        decks = {kind: self.spaced(self.rng(c, "deck/" + kind), range(len(pool)), played.get(kind, []))
                 for kind, pool in self.by_kind.items()}
        for kind, d in decks.items():                     # "after any" items keep last cycle's order among themselves:
            pool = self.by_kind[kind]                     # there are few slots after a break, so each plays about one
            at = [k for k, x in enumerate(d) if pool[x]["after"]]                               # cycle after its last
            last = {x: i for i, x in enumerate(played.get(kind, []))}
            for k, x in zip(at, sorted((d[k] for k in at), key=lambda x: last.get(x, -1))):
                d[k] = x
        U, order = self.songs, self.song_order(c)

        # a break pattern after each song: every pattern of the class once; songs beyond that (a class with more
        # songs than patterns) get its shortest one. Patterns are spaced like the decks: a pattern that played late
        # in the cycle before comes late again, so a slot only one pattern has (a linked "id+dj") doesn't repeat soon.
        rng = self.rng(c, "patterns")
        pdeck = {cls: self.spaced(rng, range(len(pool)), self.pats.get(c - 1, {}).get(cls, []))
                 for cls, pool in self.m["patterns"].items()}
        breaks, self.pats[c] = [], {}
        for n in order:
            cls = U[n]["cls"] if U[n]["cls"] in self.m["patterns"] else ""
            pool = self.m["patterns"].get(cls) or [[]]
            k = pdeck[cls].pop(0) if pdeck.get(cls) else min(range(len(pool)), key=lambda k: len(pool[k]))
            self.pats[c].setdefault(cls, []).append(k)
            breaks.append(list(pool[k]))
        for k, n in enumerate(order):                     # a DJ piece linked to the song takes the DJ slot
            if U[n]["ends"] == "dj" and breaks[k][:1] == ["dj"]:
                breaks[k].pop(0)
            if k and U[n]["starts"] == "dj" and breaks[k - 1][-1:] == ["dj"]:
                breaks[k - 1].pop()

        # wrappers: the pieces before "any song" take the last slots of a break, the ones after it the first slots
        # of the next song's break; the song between them is a plain song with nothing linked to it
        rng, used = self.rng(c, "wrappers"), set()
        self.wraps[c] = {}
        for wi, w in enumerate(self.m["wrappers"]):
            pre = [deck_kind(self.P[k]["kind"]) for k in w["pre"]]
            post = [deck_kind(self.P[k]["kind"]) for k in w["post"]]
            single = [k for k in range(1, len(order)) if k not in used and not U[order[k]]["cls"]
                      and len(U[order[k]]["pieces"]) == 1]
            fit = [k for k in single if (not pre or breaks[k - 1][-len(pre):] == pre) and breaks[k][:len(post)] == post]
            cand = fit or single
            before = self.wraps.get(c - 1, {}).get(wi)      # not too soon after it played in the cycle before
            cand = [k for k in cand if before is None or k >= before - len(order) // 2] or cand
            if not cand:
                continue
            k = cand[rng.below(len(cand))]
            used.add(k)
            self.wraps[c][wi] = k
            if pre:
                if breaks[k - 1][-len(pre):] == pre:
                    del breaks[k - 1][-len(pre):]
                breaks[k - 1].append(("wrap", w["pre"]))
            if post:
                if breaks[k][:len(post)] == post:
                    del breaks[k][:len(post)]
                breaks[k].insert(0, ("wrap", w["post"]))

        # fill the slots: each kind in its deck order; more slots than items starts the deck again from the top.
        # An item marked "after any X" fits only a slot whose last piece before it (station IDs aside) is an X, and
        # such a slot takes the first one waiting; other slots take the next unmarked item. A slot nothing fits
        # stays empty.
        left = {}

        def draw(kind, after):
            pool = self.by_kind.get(kind)
            if not pool:
                return None
            if not left.get(kind):
                left[kind] = list(decks[kind])
            q, mark = left[kind], lambda x: pool[x]["after"]
            k = next((k for k, x in enumerate(q) if after and mark(x) == after), None)
            if k is None:
                k = next((k for k, x in enumerate(q) if not mark(x)), None)
            return None if k is None else pool[q.pop(k)]

        def last_kind():                                  # the kind of the last piece so far that isn't an ID
            return next((deck_kind(self.P[p]["kind"]) for p, r in reversed(seq) if self.P[p]["kind"] != "id"), None)

        seq = []
        for k, n in enumerate(order):
            seq += [(p, "song") for p in U[n]["pieces"]]
            slots, s = breaks[k], 0
            while s < len(slots):
                x = slots[s]
                s += 1
                if isinstance(x, tuple):
                    seq += [(p, "wrap") for p in x[1]]
                    continue
                it = draw(x, last_kind())
                if it is None:
                    continue
                seq += [(p, "item") for p in it["pieces"]]
        self.cache[c] = seq
        return seq

    def length(self, c):
        if self.repeat is not None:
            c = 0
        if c not in self.lengths:
            self.lengths[c] = sum(self.P[p]["b"] - self.P[p]["a"] for p, _ in self.cycle(c))
        return self.lengths[c]

    def at(self, when):
        """(cycle, index in it, seconds into that piece) for a local datetime."""
        t, c = (when - EPOCH).total_seconds(), 0
        if not self.P:
            raise ValueError("The station has no playable pieces.")
        if self.repeat is not None and t >= 0:
            c, t = divmod(t, self.length(0))
            c = int(c)
        while t >= self.length(c):
            t -= self.length(c)
            c += 1
        for i, (p, _) in enumerate(self.cycle(c)):
            d = self.P[p]["b"] - self.P[p]["a"]
            if t < d:
                return c, i, t
            t -= d

    def start_of(self, c, i):
        """Local datetime when piece i of cycle c starts."""
        elapsed = c * self.length(0) if self.repeat is not None else sum(self.length(k) for k in range(c))
        t = elapsed + sum(self.P[p]["b"] - self.P[p]["a"] for p, _ in self.cycle(c)[:i])
        return EPOCH + dt.timedelta(seconds=t)

    def stream(self, c, i):
        while True:
            seq = self.cycle(c)
            for j in range(i, len(seq)):
                yield c, j, seq[j]
            c, i = c + 1, 0


# ---------------------------------------------------------------- check

def check(stn, cycles):
    P, U = stn.P, stn.songs
    art = {p: U[n]["artist"].lower() for n, u in enumerate(U) for p in u["pieces"] if P[p]["kind"] == "song"}
    flat = []
    for c in range(cycles):
        flat += [(c, p, r) for p, r in stn.cycle(c)]
    bad, ex = Counter(), {}

    def flag(what, i):
        bad[what] += 1
        ex.setdefault(what, f"cycle {flat[i][0]}, piece {i}: {P[flat[i][1]]['name'][:50]}")

    nsongs = sum(1 for p in P if p["kind"] == "song" and not p.get("free")) + sum(1 for p in P if p.get("free"))
    wrapped, extra = Counter(), Counter()
    for c in range(cycles):
        seq = stn.cycle(c)
        names = Counter(P[p]["name"] for p, r in seq if P[p]["kind"] == "song")
        if len(names) != nsongs or max(names.values()) > 1:
            bad["a song missing or twice in a cycle"] += 1
        items = Counter(p for p, r in seq if r == "item")
        if items and max(items.values()) > 1:
            bad["an item twice in a cycle"] += 1
            extra.update(P[p]["kind"] for p, k in items.items() if k > 1)
        wrapped[c] = sum(1 for p, r in seq if r == "wrap")
    songs_at = [i for i, (c, p, r) in enumerate(flat) if P[p]["kind"] == "song"]
    for a, b in zip(songs_at, songs_at[1:]):
        pa, pb = flat[a][1], flat[b][1]
        if art.get(pa) and art.get(pa) == art.get(pb):
            flag("same artist twice in a row", b)
    for i in range(len(flat) - 1):
        p, q = P[flat[i][1]], P[flat[i + 1][1]]
        if p.get("leads"):                                # then any X, IDs may come first
            j = i + 1
            while j < len(flat) and P[flat[j][1]]["kind"] == "id":
                j += 1
            if j < len(flat) and deck_kind(P[flat[j][1]]["kind"]) != p["leads"]:
                flag(f"'then any {p['leads']}' not followed by one", i)
        if q.get("follows"):                              # after any X, IDs may sit between
            j = i
            while j > 0 and P[flat[j][1]]["kind"] == "id":
                j -= 1
            if deck_kind(P[flat[j][1]]["kind"]) != q["follows"]:
                flag(f"'after any {q['follows']}' not after one", i + 1)
        if p.get("link") and not p.get("free"):           # this exact piece next, or any song where it is free
            want = flat[i][1] + 1
            if P[want].get("free"):
                if q["kind"] != "song":
                    flag("linked piece not followed by a song", i)
                elif i + 2 < len(flat) and flat[i + 2][1] != want + 1:
                    flag("piece after 'any song' missing", i)
            elif flat[i + 1][1] != want:
                flag("linked pieces apart", i)
        if p["kind"] == q["kind"] and p["kind"] in ("id", "dj") and flat[i][1] + 1 != flat[i + 1][1]:
            flag(f"two {p['kind']} pieces in a row", i + 1)
        if flat[i][1] == flat[i + 1][1]:
            flag("the same piece twice in a row", i + 1)
    # how soon an ad / ID / DJ piece repeats
    seen, t, gap = {}, 0.0, {}
    for c, p, r in flat:
        k = P[p]["kind"]
        if p in seen:
            gap[k] = min(gap.get(k, 1e9), t - seen[p])
        seen[p] = t
        t += P[p]["b"] - P[p]["a"]
    hours = [stn.length(c) / 3600 for c in range(cycles)]
    print(f"{cycles} cycles, {min(hours):.2f} to {max(hours):.2f} h each ({sum(hours) / 24:.0f} days)")
    print(f"songs {len(U)} ({sum(1 for u in U if u['cls'] == 'ad')} announce ads, "
          f"{sum(1 for u in U if u['cls'] == 'news')} news, {sum(1 for u in U if u['after'])} only after a break), items {sum(len(v) for v in stn.by_kind.values())} "
          "(" + ", ".join(f"{k} {len(v)}" for k, v in sorted(stn.by_kind.items())) + f"), wrappers {len(stn.m['wrappers'])}, "
          "patterns " + ", ".join(f"{k or 'plain'} {len(v)}" for k, v in stn.m["patterns"].items()))
    print(f"wrapper placed in {sum(1 for c in wrapped if wrapped[c])} of {cycles} cycles")
    marked = [k for k, p in enumerate(P) if p.get("follows")]
    if marked:
        plays = Counter(p for c, p, r in flat)
        print(f"'after any' pieces: {len(marked)}, played {sum(plays[k] for k in marked) / cycles:.1f} times a cycle "
              f"(each once would be {len(marked)}); fewest {min(plays[k] for k in marked) / cycles:.2f} a cycle")
    print("shortest repeat: " + ", ".join(f"{k} {v / 3600:.1f} h" for k, v in sorted(gap.items())))
    if extra:
        print("items played twice in a cycle (more slots than items): " + ", ".join(f"{k} {n}" for k, n in extra.items()))
    if not bad:
        print("all rules hold")
    for what, n in bad.most_common():
        print(f"BROKEN {n:5}  {what}  (first: {ex.get(what, '')})")
    return not bad


# ---------------------------------------------------------------- find, plan

def find(stn, words, day):
    t0 = dt.datetime.combine(day, dt.time())
    c, i, _ = stn.at(t0)
    out = []
    for c, j, (p, r) in stn.stream(c, i):
        when = stn.start_of(c, j)
        if when >= t0 + dt.timedelta(days=1):
            break
        if all(w.lower() in stn.P[p]["name"].lower() for w in words):
            out.append(f"{when:%H:%M:%S}  {stn.P[p]['kind']:4} {stn.P[p]['name']}")
    return out


def clock(t):
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:04.1f}"


def plan(stn, when, minutes):
    """The mix as time positions in the one m4a, as the app plays it: no audio is made. At `when`, seek to the
    piece's start plus the time already into it; at the piece's end, seek to the next piece's start."""
    c, i, into = stn.at(when)
    P, rows, t = stn.P, [], -into
    for c, j, (p, r) in stn.stream(c, i):
        d = P[p]["b"] - P[p]["a"]
        a = P[p]["a"] + (into if not rows else 0)
        notes = [r] if r != "item" else []
        if P[p].get("follows"):
            notes.append(f"after any {P[p]['follows']}")
        if P[p].get("leads"):
            notes.append(f"then any {P[p]['leads']}")
        if P[p].get("link"):
            notes.append("linked to the next")
        if rows:
            notes.append("plays on" if abs(rows[-1]["b"] - P[p]["a"]) < 0.05 else "seek")
        rows.append({"at": (when + dt.timedelta(seconds=max(t, 0))).isoformat(timespec="seconds"), "a": round(a, 3),
                     "b": P[p]["b"], "kind": P[p]["kind"], "name": P[p]["name"], "notes": notes})
        t += d
        if t >= minutes * 60:
            break
    lines = [f"{stn.sid} at {when:%Y-%m-%d %H:%M:%S}: seek the m4a to {clock(rows[0]['a'])} "
             f"({into:.1f} s into \"{rows[0]['name']}\")", "",
             "local     m4a from    to          kind  name                                                  notes"]
    for r in rows:
        lines.append(f"{r['at'][11:]}  {clock(r['a']):10}  {clock(r['b']):10}  {r['kind']:4}  {r['name'][:52]:52}  "
                     f"{', '.join(r['notes'])}")
    return rows, "\n".join(lines)


def main():
    sid, cmd, rest = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "check", sys.argv[3:]
    model = build(sid)
    stn = Station(model)
    if cmd == "export":
        path = AN / f"{sid}.remix.json"
        json.dump(model, open(path, "w"), indent=1, ensure_ascii=False)
        print(f"wrote {path}")
    elif cmd == "check":
        sys.exit(0 if check(stn, int(rest[0]) if rest else 300) else 1)
    elif cmd == "find":
        day = dt.date.fromisoformat(rest[-1]) if rest and rest[-1][:4].isdigit() else dt.date.today()
        words = [w for w in rest if not w[:4].isdigit()]
        print("\n".join(find(stn, words, day)) or "not that day")
    elif cmd == "plan":
        when = dt.datetime.fromisoformat(rest[0]) if rest else dt.datetime.now().replace(microsecond=0)
        rows, text = plan(stn, when, float(rest[1]) if len(rest) > 1 else 60)
        print(text)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
