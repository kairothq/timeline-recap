"""Maintainers only: rebuilds data/ from Natural Earth GeoJSON + GeoNames text files.
usage: build_data.py <natural_earth_dir> <geonames_dir>   (needs shapely)"""
import json, sys, gzip, math, unicodedata
from pathlib import Path
import numpy as np
from shapely.geometry import shape
from shapely import make_valid
NE, GN = Path(sys.argv[1]), Path(sys.argv[2])
OUT = Path(__file__).resolve().parent.parent / "data"

def feats(n): return json.load(open(NE / f"{n}.geojson"))["features"]
def rings(g):
    if g.geom_type == "Polygon": return [np.array(r.coords)[:, :2] for r in (g.exterior, *g.interiors)]
    if g.geom_type == "LineString": return [np.array(g.coords)[:, :2]]
    return [r for h in getattr(g, "geoms", []) for r in rings(h)]
def pack(gs, tol, min_deg=0.0):
    out = []
    for g in gs:
        g = g if g.is_valid else make_valid(g)
        for r in rings(g.simplify(tol)):
            if len(r) >= 3 and max(np.ptp(r[:, 0]), np.ptp(r[:, 1])) >= min_deg: out.append(np.round(r * 100).astype(np.int16))
    return out
def save(d, name, rs):
    d[name] = np.concatenate(rs); d[name + "_n"] = np.array([len(r) for r in rs], np.int32)

d = {}
world = [f for f in feats("ne_50m_admin_0_countries") if f["properties"].get("ADMIN") != "Antarctica"]
ind = [f for f in feats("ne_10m_admin_0_countries_ind") if f["properties"].get("ADMIN") != "Antarctica"]
save(d, "world", pack([shape(f["geometry"]) for f in world], .02, .08))
save(d, "world_ind", pack([shape(f["geometry"]) for f in ind], .02, .08))
save(d, "lakes", pack([shape(f["geometry"]) for f in feats("ne_10m_lakes") if (f["properties"].get("scalerank") or 9) <= 4 and f["geometry"]], .02, .2))
st = [f for f in feats("ne_10m_admin_1_states_provinces") if f["geometry"]]
# J&K / Ladakh outlines follow the Line of Control, which would clash with the India view.
st = [f for f in st if f["properties"].get("name") not in ("Ladakh", "Jammu and Kashmir")]
big = {"India","United States of America","Canada","Australia","Brazil","China","Mexico","Argentina","Russia","Indonesia","Germany","Spain","France","Italy","Japan","South Africa","United Kingdom","Malaysia","Thailand","Vietnam"}
save(d, "states", pack([shape(f["geometry"]) for f in st if f["properties"].get("admin") in big], .03, .3))
np.savez_compressed(OUT / "map.npz", **d)

asc = lambda t: "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
adm = {}
for l in open(GN / "admin1CodesASCII.txt", encoding="utf8"):
    a = l.rstrip("\n").split("\t"); adm[a[0]] = a[2]
countries = {}
for l in open(GN / "countryInfo.txt", encoding="utf8"):
    if l[0] != "#":
        a = l.split("\t"); countries[a[0]] = a[4]
rows = []
for l in open(GN / "cities15000.txt", encoding="utf8"):
    a = l.rstrip("\n").split("\t")
    if a[7] in ("PPLX", "PPLH", "PPLQ", "PPLW"): continue
    rows.append([asc(a[1]), round(float(a[4]), 3), round(float(a[5]), 3), int(a[14] or 0), a[8], adm.get(f"{a[8]}.{a[10]}", "")])
rows.sort(key=lambda r: -r[3])
with gzip.GzipFile(OUT / "cities.json.gz", "w", mtime=0) as f:
    f.write(json.dumps({"countries": countries, "cities": rows}, separators=(",", ":"), ensure_ascii=False).encode())
