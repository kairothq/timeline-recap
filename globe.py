"""The satellite globe look for make_recap.py (--style globe)."""
import calendar, math
from bisect import bisect_right
from pathlib import Path
import cv2
import numpy as np
import skia

HERE = Path(__file__).resolve().parent
GOLD, WHITE, INK = (255, 209, 71), (255, 255, 255), (9, 13, 26)
clamp = lambda t: max(0.0, min(1.0, t))
ease = lambda t: t * t * (3 - 2 * t)


def vec(la, lo):
    la, lo = math.radians(la), math.radians(lo)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def unit(v): return v / np.linalg.norm(v)


def arc(a, b):
    """Great circle from a to b, bowed a little sideways and lifted off the ground."""
    w = math.acos(max(-1, min(1, float(a @ b)))); t = np.linspace(0, 1, 49)[:, None]
    if w < 1e-6: return np.repeat(a[None], 49, 0)
    if math.pi - w < 1e-3: b = unit(b + np.array([.01, .01, .02])); w = math.acos(float(a @ b))
    p = (np.sin((1 - t) * w) * a + np.sin(t * w) * b) / math.sin(w)
    side = np.cross(a, b) / math.sin(w); s = np.sin(np.pi * t)
    p = p + side * s * w * .07; p /= np.linalg.norm(p, axis=1, keepdims=True)
    return p * (1 + .07 * w * s)


def level(v, most=32):
    """Keep wide views upright instead of looking down on the pole."""
    z = math.sin(math.radians(most))
    if abs(v[2]) <= z: return v
    f = math.sqrt(1 - z * z) / max(1e-6, math.hypot(v[0], v[1]))
    return np.array([v[0] * f, v[1] * f, math.copysign(z, v[2])])


def camera(story, fps, W, H):
    """Per frame: the point facing us and the globe radius in pixels."""
    v = {c: vec(c[2], c[3]) for c in story["arrive"]}; legs, journey = story["legs"], story["journey"]
    side = min(W, H); home = v[next(iter(v))]
    every = np.array(list(v.values())); mid = every.sum(0)
    mid = unit(mid) if np.linalg.norm(mid) > .3 else home
    spread = float(np.arccos(np.clip(every @ mid, -1, 1)).max())
    if spread > .55: mid = level(mid, 22)
    whole = side * (.47 if spread > .55 or H <= W else .72)                # one-region years end a bit closer
    def view(pts):
        c = unit(np.mean(pts, 0)) if np.linalg.norm(np.mean(pts, 0)) > .2 else pts[-1]
        th = max(math.acos(max(-1, min(1, float(p @ c)))) for p in pts)
        if th > .5: c = level(c)
        return c, max(side * .47, side * .36 / math.sin(min(1.4, max(.15, th * 1.12))))
    cs, rs = [], []
    for i in range(story["n"]):
        now = i / fps
        if now >= journey: c, r = mid, whole
        elif now < .5: c, r = home, side * .5
        else:
            near = [l for l in legs if l[0] < now + .7 and l[1] > now - .55]
            if not near and legs: near = [min(legs, key=lambda l: min(abs(l[0] - now), abs(l[1] - now)))]
            c, r = view([v[k] for l in near for k in l[2:]] or [home])
        cs.append(c); rs.append(math.log(r))
    k = round(fps * 1.0); g = np.exp(-.5 * (np.arange(-k, k + 1) / (fps * .36)) ** 2); g /= g.sum()
    smooth = lambda a: np.convolve(np.pad(a, k, mode="edge"), g, "valid")
    cs = np.array(cs); cs = np.stack([smooth(cs[:, j]) for j in range(3)], 1)
    cs /= np.maximum(1e-6, np.linalg.norm(cs, axis=1, keepdims=True))
    spin = np.radians(10 if spread < .55 else 60)                          # slow turn at the end
    for i in range(story["n"]):
        t = clamp((i / fps - journey) / max(.1, story["total"] - journey)); a = spin * (ease(t))
        x, y, z = cs[i]; cs[i] = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a), z
    return cs, np.exp(smooth(np.array(rs)))


class GlobePainter:
    def __init__(self, story, W, H, fps, borders, handle):
        cv2.setNumThreads(1)
        self.s, self.W, self.H, self.fps, self.handle = story, W, H, fps, handle
        self.u = min(W, H) / 1080; self.tall = H > W
        tex = cv2.cvtColor(cv2.imread(str(HERE / "data/earth.jpg")), cv2.COLOR_BGR2RGB)
        self.tex = [tex]
        while len(self.tex) < 4: self.tex.append(cv2.resize(self.tex[-1], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA))
        self.cam, self.rad = camera(story, fps, W, H)
        self.v = {c: vec(c[2], c[3]) for c in story["arrive"]}
        self.arcs = [arc(self.v[p], self.v[q]) for _, _, p, q in story["legs"]]
        face = lambda n: skia.Typeface.MakeFromFile(str(HERE / f"fonts/InterDisplay-{n}.otf"))
        self.bold, self.semi = face("Bold"), face("SemiBold")
        self.cy = H * (.49 if self.tall else .5)
        self.px, self.py = np.meshgrid(np.arange(W, dtype=np.float32) - W / 2, self.cy - np.arange(H, dtype=np.float32))
        rng = np.random.default_rng(7); sky = np.full((H, W, 3), (4, 6, 16), np.uint8)
        for x, y, b in zip(rng.integers(0, W, 260), rng.integers(0, H, 260), rng.integers(40, 170, 260)): cv2.circle(sky, (int(x), int(y)), 1, (int(b),) * 3, -1)
        self.sky = sky
        r = np.linspace(0, 2, 2001)[:, None]
        rim = np.clip((r - .8) / .2, 0, 1) ** 3 * (r <= 1)                  # haze inside the edge
        halo = np.exp(-(np.maximum(r, 1) - 1) * 16) * (r > 1)               # glow outside it
        self.mul = (1 - .55 * rim).astype(np.float32); self.add = ((rim * .75 + halo * .8) * np.array([[52, 120, 255]])).astype(np.float32)

    def earth(self, c, R):
        east = np.array([-c[1], c[0], 0.0]); east = unit(east) if np.linalg.norm(east) > 1e-6 else np.array([0.0, 1, 0])
        north = np.cross(c, east)
        x, y = self.px / np.float32(R), self.py / np.float32(R)
        rr = x * x + y * y; z = np.sqrt(np.maximum(0, 1 - rr))
        a, b, d = (x * np.float32(east[j]) + y * np.float32(north[j]) + z * np.float32(c[j]) for j in range(3))
        lon = cv2.phase(a, b); lat = cv2.phase(np.sqrt(a * a + b * b), np.abs(d)) * np.sign(d)
        level = int(max(0, min(3, math.floor(math.log2(max(1, self.tex[0].shape[1] / (2 * math.pi * R)))))))
        t = self.tex[level]; h, w = t.shape[:2]
        mx = np.mod(lon / (2 * np.float32(math.pi)) + .5, 1) * w - .5; my = (.5 - lat / np.float32(math.pi)) * h - .5
        img = cv2.remap(t, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        if (math.hypot(self.W / 2, max(self.cy, self.H - self.cy)) / R) > .8:
            r = np.sqrt(rr); edge = np.clip((1 - r) * R + .5, 0, 1)[..., None]
            img = img * edge + self.sky * (1 - edge)
            i = np.minimum(2000, (r * 1000)).astype(np.int32)
            img = np.clip(img * self.mul[i] + self.add[i], 0, 255).astype(np.uint8)
        return img, east, north

    def text(self, c, s, x, y, size, face, col=WHITE, a=255, shadow=True, spacing=0):
        f = skia.Font(face, size * self.u); f.setSubpixel(True); gap = spacing * self.u
        w = f.measureText(s) + gap * (len(s) - 1); x -= w / 2
        def put(paint, dy=0):
            if not gap: c.drawString(s, x, y + dy, f, paint); return
            q = x
            for ch in s: c.drawString(ch, q, y + dy, f, paint); q += f.measureText(ch) + gap
        if shadow: put(skia.Paint(AntiAlias=True, Color=skia.Color(0, 0, 0, int(a * .75)), MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 9 * self.u)), 4 * self.u)
        put(skia.Paint(AntiAlias=True, Color=skia.Color(*col, int(a))))

    def pill(self, c, s, x, y, size, a=255):
        f = skia.Font(self.semi, size * self.u); w = f.measureText(s) / 2 + 26 * self.u; h = size * .82 * self.u
        x = max(w + 20 * self.u, min(self.W - w - 20 * self.u, x))
        c.drawRoundRect(skia.Rect.MakeLTRB(x - w, y - h, x + w, y + h), 24 * self.u, 24 * self.u, skia.Paint(AntiAlias=True, Color=skia.Color(*INK, int(a * .82))))
        self.text(c, s, x, y + size * .35 * self.u, size, self.semi, WHITE, a, False)

    def plane(self, c, x, y, ang, size, a):
        p = skia.Path()
        half = [(0, -50), (5, -40), (6, -16), (46, 14), (46, 22), (6, 8), (4, 32), (17, 43), (17, 49), (0, 44)]
        p.addPoly([skia.Point(*q) for q in half + [(-q[0], q[1]) for q in half[::-1]]], True)
        c.save(); c.translate(x, y); c.rotate(math.degrees(ang) + 90); c.scale(size * self.u / 50, size * self.u / 50)
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=skia.Color(0, 0, 0, int(a * .5)), MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 7)))
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=skia.Color(255, 255, 255, int(a)))); c.restore()

    def frame(self, i):
        s, W, H, u = self.s, self.W, self.H, self.u
        now = i / self.fps; cen, R = self.cam[i], float(self.rad[i]); img, east, north = self.earth(cen, R)
        buf = np.dstack([img, np.full((H, W), 255, np.uint8)]).copy(order="C")
        c = skia.Surface(buf, colorType=skia.kRGBA_8888_ColorType).getCanvas()
        def proj(p):
            p = np.atleast_2d(p); x, y, z = p @ east, p @ north, p @ cen
            return W / 2 + x * R, self.cy - y * R, (z > 0) | (x * x + y * y > 1)
        end = clamp((now - s["journey"]) / .5); head = None
        for (t0, t1, p, q), pts in zip(s["legs"], self.arcs):
            if now < t0: break
            t = ease(clamp((now - t0) / ((t1 - t0) * .85))); m = t * (len(pts) - 1); j = int(m); live = now < t1 + .1
            cut = pts[:j + 1] if j >= len(pts) - 1 else np.vstack([pts[:j + 1], pts[j] + (pts[j + 1] - pts[j]) * (m - j)])
            x, y, ok = proj(cut); path = skia.Path(); pen = False
            for X, Y, o in zip(x, y, ok):
                if o: (path.lineTo if pen else path.moveTo)(float(X), float(Y))
                pen = bool(o)
            wide = 6.5 if live else 3 + end
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=skia.Color(*GOLD, 255 if live else int(175 + 60 * end)), Style=skia.Paint.kStroke_Style,
                       StrokeWidth=wide * u, StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))
            if live and len(cut) > 1:
                k = min(j, len(pts) - 2); bx, by, _ = proj(pts[k:k + 2])
                head = float(x[-1]), float(y[-1]), math.atan2(by[1] - by[0], bx[1] - bx[0]), t, q, p, bool(ok[-1])
        here = [(t, city) for city, t in s["arrive"].items() if t <= now]
        for t, city in here:
            x, y, ok = proj(self.v[city])
            if not ok[0]: continue
            x, y = float(x[0]), float(y[0]); g = clamp((now - t) / .45)
            if t > 0 and g < 1: c.drawCircle(x, y, (10 + 60 * g) * u, skia.Paint(AntiAlias=True, Color=skia.Color(*GOLD, int(220 * (1 - g))), Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u))
            c.drawCircle(x, y, 9 * u, skia.Paint(AntiAlias=True, Color=skia.Color(*WHITE))); c.drawCircle(x, y, 6 * u, skia.Paint(AntiAlias=True, Color=skia.Color(*GOLD)))
        if end < 1:
            if head:
                hx, hy, ang, t, q, p, ok = head
                flying = float(self.v[p] @ self.v[q]) < math.cos(300 / 6371)      # short hops are road trips: no plane
                if ok and flying: self.plane(c, hx, hy, ang, 40, 255 * clamp(min(t * 8, (1 - t) * 14)) * (1 - end))
                elif ok: c.drawCircle(hx, hy, 13 * u, skia.Paint(AntiAlias=True, Color=skia.Color(*WHITE, int(255 * (1 - end)))))
                last = q if t > .35 else p
            else:
                done = [q for _, t1, _, q in s["legs"] if t1 <= now]; last = done[-1] if done else next(iter(s["arrive"]))
            x, y, ok = proj(self.v[last])
            if ok[0]: self.pill(c, last[0], float(x[0]), float(y[0]) + 62 * u, 40, 255 * (1 - end))

        marks = s["marks"]; mi = bisect_right([t for t, _ in marks], now + 1e-6) - 1; year, mon = marks[mi][1]
        first, final = marks[0][1], marks[-1][1]; years = str(first[0]) if first[0] == final[0] else f"{first[0]} – {final[0]}"
        top = 330 if self.tall else 150; low = 330 if self.tall else 110
        cities = len(here); lands = len({k[1] for _, k in here}); many = len({k[1] for k in s["arrive"]}) > 1
        plural = lambda n, one, more: f"{n} {one if n == 1 else more}"
        cover = max(end, clamp((.95 - now) / .3) if s["marks"][0][0] == 0 else 0)          # year card opens and closes
        shade = skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, (top + 330) * u)], [skia.Color(4, 6, 16, 215), skia.Color(4, 6, 16, 175), skia.Color(4, 6, 16, 0)], [0, (top + 70) / (top + 330), 1])
        c.drawRect(skia.Rect.MakeLTRB(0, 0, W, (top + 330) * u), skia.Paint(Shader=shade))
        card, plain = clamp(cover * 2 - 1), clamp(1 - cover * 2)                     # one fades out before the other fades in
        if card > 0:
            self.text(c, years, W / 2, top * u, 170, self.bold, WHITE, 255 * card)
            self.text(c, "TRAVEL RECAP", W / 2, (top + 72) * u, 44, self.semi, GOLD, 255 * card, spacing=9)
        if plain > 0:
            pop = 1 + .1 * (1 - clamp((now - marks[mi][0]) / .2)) if mi else 1
            self.text(c, calendar.month_name[mon].upper(), W / 2, top * u, 124 * pop, self.bold, WHITE, 255 * plain)
            self.text(c, f"{year} travel recap", W / 2, (top + 66) * u, 40, self.semi, GOLD, 255 * plain)
        if end < .5:
            self.pill(c, plural(cities, "city", "cities") + (f"  ·  {plural(lands, 'country', 'countries')}" if many else ""), W / 2, H - low * u, 44, 255 * (1 - 2 * end))
        if end > .5:
            big = 255 * (2 * end - 1)
            shown = [(cities, "city" if cities == 1 else "cities")] + ([(lands, "countries")] if many else [])
            for k, (n, word) in enumerate(shown):
                x = W / 2 + (k - (len(shown) - 1) / 2) * 400 * u
                self.text(c, str(n), x, H - (low + 30) * u, 170, self.bold, GOLD, big); self.text(c, word, x, H - (low - 40) * u, 48, self.semi, WHITE, big)
        if self.handle: self.text(c, self.handle, W / 2, H - 60 * u, 32, self.semi, WHITE, 230)
        return buf[:, :, :3].tobytes()
