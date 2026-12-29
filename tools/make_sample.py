"""Writes examples/sample-timeline.json: an invented traveller, in the phone export layout."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
P = dict(Lisbon=(38.722,-9.139), Porto=(41.150,-8.611), Madrid=(40.417,-3.704), Paris=(48.857,2.352), Rome=(41.893,12.483), Marrakesh=(31.634,-7.999),
         NewYork=(40.713,-74.006), Chicago=(41.850,-87.650), SanFrancisco=(37.775,-122.419), Tokyo=(35.690,139.692), Kyoto=(35.021,135.754), Bangkok=(13.754,100.501), Berlin=(52.524,13.411))
T = [("Lisbon",1,1),("Porto",1,17),("Lisbon",1,20),("Madrid",2,8),("Lisbon",2,12),("Marrakesh",3,14),("Lisbon",3,20),("Paris",4,18),("Rome",4,22),("Lisbon",4,27),
     ("NewYork",6,3),("Chicago",6,8),("SanFrancisco",6,13),("Lisbon",6,20),("Porto",7,25),("Lisbon",7,28),("Tokyo",9,5),("Kyoto",9,11),("Bangkok",9,16),("Lisbon",9,24),("Berlin",11,12),("Lisbon",11,17)]
f = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.000+00:00"); out = []
for i, (c, m, d) in enumerate(T):
    a = datetime(2025, m, d, 9, tzinfo=timezone.utc)
    b = datetime(2025, *T[i+1][1:], 1, tzinfo=timezone.utc) if i + 1 < len(T) else datetime(2025, 12, 31, 22, tzinfo=timezone.utc)
    while a < b:
        e = min(b, a + timedelta(days=5))
        out.append(dict(startTime=f(a), endTime=f(e), visit=dict(hierarchyLevel=0, probability=.9, topCandidate=dict(semanticType="UNKNOWN", placeLocation=dict(latLng="%.4f°, %.4f°" % P[c])))))
        a = e
(Path(__file__).resolve().parent.parent / "examples/sample-timeline.json").write_text(json.dumps(dict(semanticSegments=out), indent=1, ensure_ascii=False), encoding="utf8")
