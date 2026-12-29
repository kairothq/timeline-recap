#!/usr/bin/env python3
"""Turn a Google Maps Timeline export into a short vertical travel recap video.

    python make_recap.py Timeline.json

Only city-to-city moves are kept. Exact places, homes and streets never reach the video,
and nothing is sent over the network.
"""
import argparse, calendar, gzip, json, math, multiprocessing as mp, os, re, shutil, subprocess, sys, time, zipfile
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import numpy as np
    import skia
except ImportError as e:
    sys.exit(f"Missing package '{e.name}'. Run: pip install -r requirements.txt")

HERE = Path(__file__).resolve().parent
EARTH = 6371.0
WORLD = 2 * math.pi * EARTH            # width of the map in "mercator km"

SEA, LAND, STATE, BORDER = "#0E2A33", "#1D434C", "#2C5861", "#5C8A90"
ROUTE, OLD, CREAM, MUTED = "#FFB84D", "#D98F4E", "#FFF4E2", "#9DBBBE"

# Places people name by region, not by their largest town.
REGIONS = {("IN", "Goa"), ("ID", "Bali"), ("TH", "Phuket"), ("KR", "Jeju-do"), ("KR", "Jeju")}


# ---------------------------------------------------------------- reading exports

def parse_time(v):
    if not isinstance(v, str): return None
    v = re.sub(r"\.\d+", "", v.strip()).replace("Z", "+00:00")
    try: t = datetime.fromisoformat(v)
    except ValueError: return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def parse_coord(v):
    if isinstance(v, dict):
        if "latitudeE7" in v and "longitudeE7" in v: return v["latitudeE7"] / 1e7, v["longitudeE7"] / 1e7
        v = v.get("latLng") or v.get("point")
    if not isinstance(v, str): return None
    m = re.findall(r"-?\d+(?:\.\d+)?", v)
    if len(m) < 2: return None
    la, lo = float(m[0]), float(m[1])
    return (la, lo) if abs(la) <= 85 and abs(lo) <= 180 else None


def visits_from(data):
    """Yield (start, end, lat, lon) from any known Google Timeline export layout."""
    if isinstance(data, dict) and "locations" in data:                      # old Takeout Records.json
        prev = None
        for p in data["locations"]:
            c = parse_coord(p) if isinstance(p, dict) else None
            t = parse_time(p.get("timestamp")) if c else None
            if t is None and c and str(p.get("timestampMs", "")).isdigit():
                t = datetime.fromtimestamp(int(p["timestampMs"]) / 1000, timezone.utc)
            if t is None: continue
            if prev and t - prev[0] < timedelta(minutes=30): continue
            if prev and timedelta(0) < t - prev[0] < timedelta(hours=24) and abs(c[0] - prev[1][0]) + abs(c[1] - prev[1][1]) < .05:
                yield prev[0], t, *c
            prev = (t, c)
        return
    if isinstance(data, dict) and "timelineObjects" in data:                # old Takeout monthly files
        for o in data["timelineObjects"]:
            p = o.get("placeVisit") if isinstance(o, dict) else None
            if not p: continue
            d = p.get("duration", {}); c = parse_coord(p.get("location", {}))
            s, e = (parse_time(d.get(k + "Timestamp")) for k in ("start", "end"))
            if c and s and e: yield s, e, *c
        return
    segs = data if isinstance(data, list) else data.get("semanticSegments", []) if isinstance(data, dict) else []
    for s in segs:                                                          # phone exports, Android and iPhone
        v = s.get("visit") if isinstance(s, dict) else None
        if not isinstance(v, dict) or str(v.get("hierarchyLevel", 0)) not in ("0", "0.0"): continue
        c = parse_coord((v.get("topCandidate") or {}).get("placeLocation"))
        a, b = parse_time(s.get("startTime")), parse_time(s.get("endTime"))
        if c and a and b and b >= a: yield a, b, *c


def load(paths):
    out = set()
    def feed(raw, name):
        try: out.update(visits_from(json.loads(raw)))
        except (ValueError, TypeError, AttributeError, KeyError) as e: print(f"Skipped {name}: {e}", file=sys.stderr)
    for p in map(Path, paths):
        if not p.exists(): sys.exit(f"File not found: {p}")
        files = sorted(p.rglob("*.json")) if p.is_dir() else [p]
        for f in files:
            if zipfile.is_zipfile(f):
                with zipfile.ZipFile(f) as z:
                    for n in z.namelist():
                        if n.lower().endswith(".json"): feed(z.read(n), n)
            else: feed(f.read_bytes(), f.name)
    return sorted(out)


# ---------------------------------------------------------------- places -> cities

def km(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = (np.radians(x) for x in (la1, lo1, la2, lo2))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH * np.arcsin(np.sqrt(np.minimum(1, h)))


class Cities:
    def __init__(self):
        d = json.loads(gzip.open(HERE / "data/cities.json.gz").read())
        self.rows, self.countries, self.cache = d["cities"], d["countries"], {}
        self.la = np.array([r[1] for r in self.rows]); self.lo = np.array([r[2] for r in self.rows])
        self.pop = np.array([r[3] for r in self.rows]); self.cc = np.array([r[4] for r in self.rows])
        self.adm = np.array([r[5] for r in self.rows])
        self.reach = np.clip(6 * np.sqrt(self.pop / 1e5), 6, 22)

    def parent(self, i):
        """A suburb counts as the big city next to it. Satellite cities in another state stay
        separate unless the big one is far larger (Noida joins Delhi, Gurugram does not)."""
        d = km(self.la[i], self.lo[i], self.la, self.lo); ratio = self.pop / max(1, self.pop[i])
        state = (self.cc == self.cc[i]) & (self.adm == self.adm[i])
        big = np.flatnonzero((state & (d < 18) & (ratio > 1.5)) | (state & (d < 30) & (ratio > 3)) |
                             ((self.cc == self.cc[i]) & (d < 16) & (ratio > 5)))
        return int(big[np.argmax(self.pop[big])]) if len(big) else i

    def find(self, la, lo):
        key = (round(la, 2), round(lo, 2))
        if key not in self.cache: self.cache[key] = self._find(la, lo)
        return self.cache[key]

    def _find(self, la, lo):
        d = km(la, lo, self.la, self.lo)
        near = int(np.argmin(d))
        if d[near] > 150: return None
        cc, region = self.rows[near][4], self.rows[near][5]
        if (cc, region) in REGIONS:
            i = next(k for k, r in enumerate(self.rows) if r[4] == cc and r[5] == region)
            return region.replace("-do", ""), cc, self.rows[i][1], self.rows[i][2]
        same = self.cc == cc
        inside = np.flatnonzero(same & (d <= self.reach) & (self.pop >= 1e5))
        if len(inside): i = int(inside[np.argmin(d[inside] / self.reach[inside])])
        else:
            close = np.flatnonzero(same & (d <= 25) & (self.pop >= 1e5))
            i = int(close[np.argmin(d[close])]) if len(close) else near
        i = self.parent(i); r = self.rows[i]
        return r[0], r[4], r[1], r[2]


def build_stops(visits, cities, min_stay):
    """Collapse visits to an ordered list of [city, arrive, leave]."""
    stops = []
    for a, b, la, lo in visits:
        c = cities.find(la, lo)
        if c is None: continue
        if stops and stops[-1][0] == c: stops[-1][2] = max(stops[-1][2], b)
        else: stops.append([c, a, b])
    out = []
    for s in stops:
        if s[2] - s[1] < timedelta(hours=min_stay): continue      # drove through, or a layover
        if out and out[-1][0] == s[0]: out[-1][2] = s[2]
        else: out.append(s)
    return out


# ---------------------------------------------------------------- the story

def merc(la, lo):
    la = max(-80, min(80, la))
    return EARTH * math.radians(lo), -EARTH * math.log(math.tan(math.pi / 4 + math.radians(la) / 2))

ease = lambda t: t * t * (3 - 2 * t)
clamp = lambda t: max(0.0, min(1.0, t))


def plan(stops, start, end, seconds, fps, aspect, pace=1.0, outro=1.6, longest=15.0, lead=0.0):
    home_t = defaultdict(float)
    for c, a, b in stops: home_t[c] += (b - a).total_seconds()
    home = max(home_t, key=home_t.get)
    hx = merc(home[2], home[3])[0]
    pos = {}
    for c in home_t:
        x, y = merc(c[2], c[3])
        pos[c] = (x - WORLD * round((x - hx) / WORLD), y)          # shortest way round from home

    hops, pairs = [], set()
    for p, n in zip(stops, stops[1:]):
        pair = frozenset((p[0], n[0])); far = km(p[0][2], p[0][3], n[0][2], n[0][3])
        if pair in pairs and far < 100: continue                    # commuting between neighbours
        pairs.add(pair); hops.append([p[0], n[0], n[1]])
    if len(hops) > 50:                                              # very busy year: keep first trips only
        seen, keep = set(), []
        for h in hops:
            f = frozenset(h[:2])
            if f not in seen: seen.add(f); keep.append(h)
        hops = keep
    months = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m)); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    seen, weights = {stops[0][0]}, []
    by_month = defaultdict(list)
    for h in hops:
        new = h[1] not in seen; seen.add(h[1])
        by_month[(h[2].year, h[2].month)].append((h, 1.0 if new else .6))
    natural = pace * (0.5 * sum(w for v in by_month.values() for _, w in v) + .4 * len(months))
    total = seconds or min(longest, max(7.0, natural + outro + lead))
    k = pace * (total - outro - lead) / natural
    t, legs, marks = 0.0, [], []
    for mo in months:
        marks.append((t, mo)); t += .2 * k + (0 if len(marks) > 1 else lead)
        for h, w in by_month[mo]:
            legs.append((t, t + .5 * w * k, h[0], h[1])); t += .5 * w * k
        t += .2 * k
    journey = total - outro

    arrive = {stops[0][0]: 0.0}
    for a, b, p, q in legs: arrive.setdefault(q, a + .85 * (b - a))

    n = round(total * fps)
    def fit(pts, pad, least):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        w = max((max(xs) - min(xs)) * pad, (max(ys) - min(ys)) * pad * aspect / .44, least)
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, math.log(min(w, WORLD * 1.05))
    cam = []
    everything = fit([pos[c] for c in arrive], 1.45, 900)
    for i in range(n):
        now = i / fps
        if now >= journey: cam.append(everything); continue
        near = [l for l in legs if l[0] < now + .9 and l[1] > now - .7]
        if not near and legs: near = [min(legs, key=lambda l: min(abs(l[0] - now), abs(l[1] - now)))]
        cam.append(fit([pos[c] for l in near for c in l[2:]] or [pos[stops[0][0]]], 1.55, 1300))
    cam = np.array(cam); r = round(fps * 1.1); g = np.exp(-.5 * (np.arange(-r, r + 1) / (fps * .42)) ** 2); g /= g.sum()
    cam = np.stack([np.convolve(np.pad(cam[:, j], r, mode="edge"), g, "valid") for j in range(3)], 1)
    return dict(pos=pos, legs=legs, marks=marks, arrive=arrive, cam=cam, total=total, journey=journey, n=n, home=home)


# ---------------------------------------------------------------- drawing

def color(h, a=255): return skia.Color(int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16), int(a))


class Painter:
    def __init__(self, story, W, H, fps, borders, handle):
        self.s, self.W, self.H, self.fps, self.handle = story, W, H, fps, handle
        self.u = min(W, H) / 1080
        z = np.load(HERE / "data/map.npz")
        self.land, self.states, self.lakes = (self.paths(z, n) for n in (borders, "states", "lakes"))
        face = lambda n: skia.Typeface.MakeFromFile(str(HERE / f"fonts/InterDisplay-{n}.otf"))
        self.bold, self.semi, self.med = face("Bold"), face("SemiBold"), face("Medium")
        self.curves = [self.curve(story["pos"][p], story["pos"][q]) for _, _, p, q in story["legs"]]
        self.surface = skia.Surface(W, H)

    @staticmethod
    def paths(z, name):
        pts = z[name] / 100.0; out = []
        lo = EARTH * np.radians(pts[:, 0])
        la = -EARTH * np.log(np.tan(np.pi / 4 + np.radians(np.clip(pts[:, 1], -80, 83.6)) / 2))
        i = 0
        for n in z[name + "_n"]:
            x, y = lo[i:i + n], la[i:i + n]; i += n
            p = skia.Path(); p.addPoly([skia.Point(float(a), float(b)) for a, b in zip(x, y)], True)
            out.append((x.min(), x.max(), y.min(), y.max(), p))
        return out

    @staticmethod
    def curve(a, b):
        a, b = np.array(a), np.array(b); d = b - a
        mid = (a + b) / 2 + np.array([d[1], -d[0]]) * .14
        t = np.linspace(0, 1, 41)[:, None]
        return (1 - t) ** 2 * a + 2 * t * (1 - t) * mid + t * t * b

    def text(self, c, s, x, y, size, face, col, a=255, align=0, halo=False):
        f = skia.Font(face, size * self.u); f.setSubpixel(True); w = f.measureText(s)
        x -= w * align
        if halo:
            c.drawString(s, x, y, f, skia.Paint(AntiAlias=True, Color=color(SEA, a * .85), Style=skia.Paint.kStroke_Style,
                         StrokeWidth=9 * self.u, StrokeJoin=skia.Paint.kRound_Join))
        c.drawString(s, x, y, f, skia.Paint(AntiAlias=True, Color=color(col, a)))
        return w

    def frame(self, i):
        s, W, H, u = self.s, self.W, self.H, self.u
        up, low = (0, 330) if H > W else (-90, 200)        # tall videos leave room for app buttons
        now = i / self.fps; cx, cy, lw = s["cam"][i]; span = math.exp(lw); k = W / span
        # the map's focus sits between the title and the counter
        x0, y0 = cx - span / 2, cy - .5 * H / k; x1, y1 = x0 + span, y0 + H / k
        c = self.surface.getCanvas(); c.clear(color(SEA))
        stroke = lambda col, w, a=255, cap=True: skia.Paint(AntiAlias=True, Color=color(col, a), Style=skia.Paint.kStroke_Style,
            StrokeWidth=w * u / k, StrokeJoin=skia.Paint.kRound_Join, StrokeCap=skia.Paint.kRound_Cap)
        fill = lambda col, a=255: skia.Paint(AntiAlias=True, Color=color(col, a))
        c.save(); c.scale(k, k); c.translate(-x0, -y0)
        for copy in range(math.floor((x0 + WORLD / 2) / WORLD), math.floor((x1 + WORLD / 2) / WORLD) + 1):
            off = copy * WORLD
            c.save(); c.translate(off, 0)
            def draw(items, paint, least=0.0):
                for a, b, d, e, p in items:
                    if b + off > x0 and a + off < x1 and e > y0 and d < y1 and (b - a + e - d) * k > least: c.drawPath(p, paint)
            draw(self.land, fill(LAND), 1.5)
            fade = clamp((9000 - span) / 4000)
            if fade > 0: draw(self.states, stroke(STATE, 1.5, 255 * fade), 12)
            draw(self.lakes, fill(SEA), 4); draw(self.land, stroke(BORDER, 1.7, 170), 8)
            c.restore()

        month_start = max((t for t, _ in s["marks"] if t <= now), default=0)
        out = clamp((now - s["journey"]) / .5)
        head = s["pos"][next(iter(s["arrive"]))]
        for (a, b, p, q), pts in zip(s["legs"], self.curves):
            if now < a: break
            t = ease(clamp((now - a) / ((b - a) * .85))); m = t * (len(pts) - 1); j = int(m)
            cut = list(pts[:j + 1])
            if j < len(pts) - 1: cut.append(pts[j] + (pts[j + 1] - pts[j]) * (m - j))
            path = skia.Path(); path.addPoly([skia.Point(float(x), float(y)) for x, y in cut], False)
            fresh = max(clamp(1 - (month_start - a) / .4) if a < month_start else 1, out)
            c.drawPath(path, stroke(OLD, 3.5, 120))
            if fresh > 0: c.drawPath(path, stroke(ROUTE, 6.5 - 1.5 * out, 255 * fresh))
            head = tuple(cut[-1])
        c.restore()

        scr = lambda p: ((p[0] - x0) * k, (p[1] - y0) * k)
        here = [(t, city) for city, t in s["arrive"].items() if t <= now]
        boxes = [(60 * u, (up + 150) * u, W * .8, (up + 400) * u), (0, H - (low + 150) * u, W, H - (low - 100) * u)]
        for t, city in here:
            x, y = scr(s["pos"][city]); g = clamp((now - t) / .45)
            if g < 1 and t > 0: c.drawCircle(x, y, (10 + 60 * g) * u, skia.Paint(AntiAlias=True, Color=color(ROUTE, 200 * (1 - g)), Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u))
            c.drawCircle(x, y, 9.5 * u, fill(SEA)); c.drawCircle(x, y, 7 * u, fill(CREAM))
        f = skia.Font(self.semi, 37 * u)
        dots = {c_: scr(s["pos"][c_]) for _, c_ in here}
        for t, city in sorted(here, key=lambda h: (h[0] < now - 1, h[1] != s["home"], -h[0])):     # newest first, then home
            x, y = scr(s["pos"][city])
            if not (0 < x < W and 0 < y < H): continue
            w = f.measureText(city[0]); a = 255 if t == 0 else 255 * clamp((now - t) / .15)
            for al, tx, ty in ((0, x + 20 * u, y + 13 * u), (1, x - 20 * u, y + 13 * u), (.5, x, y - 24 * u), (.5, x, y + 50 * u)):
                bx = (tx - w * al - 6 * u, ty - 36 * u, tx + w * (1 - al) + 6 * u, ty + 12 * u)
                if any(o != city and bx[0] - 8 * u < X < bx[2] + 8 * u and bx[1] - 4 * u < Y < bx[3] + 4 * u for o, (X, Y) in dots.items()): continue
                if bx[0] < 24 * u or bx[2] > W - 24 * u or any(bx[0] < q[2] and bx[2] > q[0] and bx[1] < q[3] and bx[3] > q[1] for q in boxes): continue
                boxes.append(bx); self.text(c, city[0], tx, ty, 37, self.semi, CREAM, a, al, True); break
        if out < 1:
            x, y = scr(head)
            c.drawCircle(x, y, 26 * u, fill(ROUTE, 75 * (1 - out))); c.drawCircle(x, y, 14 * u, fill(ROUTE, 255 * (1 - out)))

        # soft shade behind the type
        for top, bottom, a, b in ((0, 460 * u, 235, 0), (H - (low + 310) * u, H, 0, 245)):
            sh = skia.GradientShader.MakeLinear([skia.Point(0, top), skia.Point(0, bottom)], [color(SEA, a), color(SEA, b)])
            c.drawRect(skia.Rect.MakeLTRB(0, top, W, bottom), skia.Paint(Shader=sh))
        marks = s["marks"]; mi = bisect_right([t for t, _ in marks], now + 1e-6) - 1; year, mon = marks[mi][1]
        slide = 1 - (1 - clamp((now - marks[mi][0]) / .22)) ** 3 if mi else 1
        L = 72 * u; first, last = marks[0][1], marks[-1][1]
        if out > 0:
            span_label = f"{calendar.month_abbr[first[1]]} – {calendar.month_abbr[last[1]]}" if first != last else calendar.month_name[first[1]]
            years = f"{first[0]}" if first[0] == last[0] else f"{first[0]} – {last[0]}"
            self.text(c, years, L, (up + 210) * u, 48, self.med, MUTED); self.text(c, span_label, L, (up + 325) * u, 118, self.bold, CREAM, 255 * out)
        else:
            self.text(c, str(year), L, (up + 210) * u, 48, self.med, MUTED)
            self.text(c, calendar.month_name[mon], L, (up + 325 + 34 * (1 - slide)) * u, 118, self.bold, CREAM, 255 * slide)

        cities = len(here); lands = len({c_[1] for _, c_ in here}); B = H - low * u
        bump = 1 + .12 * max((1 - clamp((now - t) / .3) for t, _ in here if t > 0), default=0)
        x = L + self.text(c, str(cities), L, B, 190 * bump, self.bold, ROUTE) + 26 * u
        w = self.text(c, "city" if cities == 1 else "cities", x, B, 64, self.semi, CREAM)
        if len({c_[1] for c_ in s["arrive"]}) > 1:                     # one-country trips show cities only
            x += w + 60 * u
            x += self.text(c, str(lands), x, B, 110, self.bold, CREAM) + 20 * u
            self.text(c, "country" if lands == 1 else "countries", x, B, 50, self.semi, CREAM)
        # month ticks
        n = len(marks); gap = 10 * u; bw = (W - 2 * L - gap * (n - 1)) / n; y = B + 52 * u
        ends = [t for t, _ in marks[1:]] + [s["journey"]]
        for j, ((t0, (_, mm)), t1) in enumerate(zip(marks, ends)):
            bx = L + j * (bw + gap); p = clamp((now - t0) / max(1e-6, t1 - t0))
            r = skia.Rect.MakeXYWH(bx, y, bw, 8 * u); c.drawRoundRect(r, 4 * u, 4 * u, fill(MUTED, 80))
            if p > 0: c.drawRoundRect(skia.Rect.MakeXYWH(bx, y, max(8 * u, bw * p), 8 * u), 4 * u, 4 * u, fill(ROUTE))
            if n <= 24: self.text(c, calendar.month_abbr[mm][0] if n > 6 else calendar.month_abbr[mm], bx + bw / 2, y + 48 * u, 28, self.med, CREAM if j == mi else MUTED, 255, .5)
        self.text(c, "Map: Natural Earth, GeoNames", W - 40 * u, H - 44 * u, 20, self.med, MUTED, 190, 1)
        if self.handle: self.text(c, self.handle, L, H - 44 * u, 30, self.semi, CREAM)
        return self.surface.toarray(colorType=skia.kRGBA_8888_ColorType)[:, :, :3].tobytes()


_painter = None
def _init(style, *a):
    global _painter
    if style == "globe":
        from globe import GlobePainter
        _painter = GlobePainter(*a)
    else: _painter = Painter(*a)
def _frame(i): return _painter.frame(i)


def find_ffmpeg():
    if shutil.which("ffmpeg"): return "ffmpeg"
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError: sys.exit("ffmpeg not found. Run: pip install imageio-ffmpeg")


def main():
    ap = argparse.ArgumentParser(description="Make a travel recap video from a Google Timeline export.")
    ap.add_argument("input", nargs="+", help="Timeline.json, a Takeout .zip, or a folder of .json files")
    ap.add_argument("-o", "--output", default="travel-recap.mp4")
    ap.add_argument("--year", type=int, help="year to show (default: the latest one in the file)")
    ap.add_argument("--from", dest="start", metavar="YYYY-MM", help="first month, for a custom range")
    ap.add_argument("--to", dest="end", metavar="YYYY-MM", help="last month, for a custom range")
    ap.add_argument("--seconds", type=float, help="video length, 5 to 60 (default: 7 to 18, by number of trips)")
    ap.add_argument("--shape", choices=["portrait", "square", "landscape"], default="portrait")
    ap.add_argument("--style", choices=["map", "globe"], default="globe", help="globe: 3D satellite Earth with a plane (default); map: flat, renders faster")
    ap.add_argument("--fps", type=int, default=30, choices=[24, 25, 30, 60])
    ap.add_argument("--handle", default="", help="text for the bottom corner, such as @yourname")
    ap.add_argument("--min-stay", type=float, default=4, help="hours in a city before it counts (default 4)")
    ap.add_argument("--exclude", action="append", default=[], metavar="CITY", help="leave a city out; repeatable")
    ap.add_argument("--borders", choices=["auto", "default", "india"], default="auto",
                    help="border view; auto uses India's official view when home is in India")
    ap.add_argument("--list", action="store_true", help="only print the cities found, make no video")
    a = ap.parse_args(); began = time.time()
    if a.seconds is not None and not 5 <= a.seconds <= 60: ap.error("--seconds must be from 5 to 60")

    visits = load(a.input)
    if not visits: sys.exit("No visits found. Is this a Google Maps Timeline export? See README, 'Get your Timeline file'.")
    def month(v):
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", v)
        if not m or not 1 <= int(m[2]) <= 12: ap.error(f"'{v}' is not a month like 2026-03")
        return int(m[1]), int(m[2])
    key = lambda t: (t.year, t.month)
    if a.start or a.end:
        lo, hi = month(a.start) if a.start else key(visits[0][0]), month(a.end) if a.end else key(visits[-1][0])
    else:
        y = a.year or visits[-1][0].year; lo, hi = (y, 1), (y, 12)
    visits = [v for v in visits if lo <= key(v[0]) <= hi]
    if not visits: sys.exit("No visits in that period.")
    # Months before the first record or after the last are not shown: there is nothing to count.
    start, end = visits[0][0], max(v[0] for v in visits)
    cities = Cities(); stops = build_stops(visits, cities, a.min_stay)
    drop = {x.strip().lower() for x in a.exclude}
    merged = []
    for s in stops:
        if s[0][0].lower() in drop: continue
        if merged and merged[-1][0] == s[0]: merged[-1][2] = s[2]
        else: merged.append(s)
    stops = merged
    if not stops: sys.exit("No city stays found. Try a smaller --min-stay.")

    globe = a.style == "globe"
    W, H = dict(portrait=(1080, 1920), square=(1080, 1080), landscape=(1920, 1080))[a.shape]
    story = plan(stops, start, end, a.seconds, a.fps, W / H, *((1.35, 2.2, 18.0, .7) if globe else ()))
    order = list(story["arrive"])
    info = dict(period=f"{start:%b %Y} to {end:%b %Y}", cities=len(order), countries=len({c[1] for c in order}),
                in_order=[f"{c[0]}, {cities.countries.get(c[1], c[1])}" for c in order])
    if not a.list:
        borders = "world_ind" if a.borders == "india" or (a.borders == "auto" and story["home"][1] == "IN") else "world"
        args = (a.style, story, W, H, a.fps, borders, a.handle)
        cmd = [find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(a.fps), "-i", "-",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p",
               "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", a.output]
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        with mp.Pool(max(1, min(os.cpu_count() or 1, 8)), _init, args) as pool:
            for raw in pool.imap(_frame, range(story["n"]), chunksize=4): ff.stdin.write(raw)
        ff.stdin.close()
        if ff.wait(): sys.exit("ffmpeg could not write the video.")
        info.update(video=a.output, seconds=round(story["total"], 1), rendered_in=f"{time.time() - began:.0f}s")
    print(json.dumps(info, indent=2, ensure_ascii=False))


if __name__ == "__main__": main()
