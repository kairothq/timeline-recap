import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import make_recap as m

C = m.Cities()
S, E = "2025-01-05T10:00:00.123+05:30", "2025-01-05T20:00:00Z"

class Recap(unittest.TestCase):
    def test_every_export_layout(self):
        android = {"semanticSegments": [{"startTime": S, "endTime": E, "visit": {"topCandidate": {"placeLocation": {"latLng": "28.46°, 77.03°"}}}}]}
        iphone = [{"startTime": S, "endTime": E, "visit": {"hierarchyLevel": "0", "topCandidate": {"placeLocation": "geo:28.46,77.03"}}}]
        monthly = {"timelineObjects": [{"placeVisit": {"location": {"latitudeE7": 284600000, "longitudeE7": 770300000}, "duration": {"startTimestamp": S, "endTimestamp": E}}}]}
        records = {"locations": [{"latitudeE7": 284600000, "longitudeE7": 770300000, "timestamp": t} for t in (S, E)]}
        for d in (android, iphone, monthly, records):
            v = list(m.visits_from(d)); self.assertEqual(len(v), 1); self.assertEqual(C.find(*v[0][2:])[0], "Gurugram")

    def test_city_names(self):
        for la, lo, name in [(28.46, 77.03, "Gurugram"), (28.613, 77.229, "Delhi"), (28.57, 77.32, "Delhi"), (18.591, 73.739, "Pune"), (15.544, 73.755, "Goa"),
                             (13.05, 80.282, "Chennai"), (-8.65, 115.14, "Bali"), (40.68, -73.95, "New York City"), (48.89, 2.24, "Paris")]:
            self.assertEqual(C.find(la, lo)[0], name)

    def test_layover_is_skipped(self):
        t = m.parse_time
        v = [(t("2025-01-01T00:00:00Z"), t("2025-01-02T00:00:00Z"), 28.46, 77.03), (t("2025-01-02T03:00:00Z"), t("2025-01-02T05:00:00Z"), 19.09, 72.87),
             (t("2025-01-02T08:00:00Z"), t("2025-01-04T00:00:00Z"), 12.97, 77.59)]
        self.assertEqual([s[0][0] for s in m.build_stops(v, C, 4)], ["Gurugram", "Bengaluru"])

if __name__ == "__main__": unittest.main()
