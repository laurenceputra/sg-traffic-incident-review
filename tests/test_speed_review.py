"""Isolated checks for routing and calculated speed notes."""
import csv
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skills/singapore-traffic-video-review'
sys.path.insert(0, str(SKILL / "scripts"))
from speed_note import render


class SpeedReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "measurement.json"
        self.incident = {"plate": "TEST", "front": "one.mp4", "rear": None,
                         "support_assets": [("two.mp4", "two-final.mp4")]}
        self.row = dict(kind="markings", clip="two.mp4", subject="target", pitch_m=12,
                        crossings_s=[22.100, 22.600, 23.200, 23.833, 24.466, 25.166, 25.800],
                        landmarks="Rear wheel contact height at leading paint edge",
                        source="Nominal B1", uncertainty="Actual pitch unmeasured")
        self.pole = dict(clip="two.mp4", landmarks="First and last mapped poles",
                         source="Survey", uncertainty="Endpoint timing")


    def note(self, *rows):
        self.path.write_text(json.dumps(dict(plate="TEST", context="Test window", limit="Test sign",
                                             segments=rows)))
        return render(self.path, self.incident)

    def test_direct_and_camera_are_distinguished(self):
        raw = dict(self.pole, kind="camera", start_s=40.7, end_s=42.1, distance_m=36.99)
        result = self.note(self.row, raw)
        self.assertIn("Target vehicle, two.mp4: estimated average 70.1 km/h.", result)
        self.assertIn("Camera car only, two.mp4: estimated average 95.1 km/h.", result)
        with self.assertRaises(ValueError):
            self.note(raw)

    def test_contradictory_landmark_subjects(self):
        for kind, subject in [("direct", "camera"), ("corrected", "camera"), ("camera", "target")]:
            row = dict(self.pole, kind=kind, subject=subject, start_s=1, end_s=3, distance_m=20)
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "requires subject"):
                self.note(self.row, row)

    def test_signed_corrections_and_cross_clip_timing(self):
        pole = dict(self.pole, kind="corrected", start_s=35.5, end_s=42.1, distance_m=146.18,
                    geometry_m=2, gap_change_m=-7)
        bridge = dict(self.pole, kind="direct", clip="one.mp4", end_clip="two.mp4",
                      start_s=33.3, end_s=8, clip_offset_s=61, distance_m=799.4)
        result = self.note(pole, bridge)
        self.assertIn("141.18 m / 6.6 s", result)
        self.assertIn("80.6 km/h", result)
        self.assertIn("77.0 km/h", result)
        self.assertNotIn("LTA drawing", result)
        self.assertIn("61 + 8 - 33.3 = 35.7 s.", result)

    def test_uncalibrated_or_unlinked_inputs(self):
        for changes in [dict(intervals=2.5), dict(end_s=1), dict(clip="unretained.mp4"),
                        dict(kind="corrected", distance_m=80), dict(pitch_m=0)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.note(dict(self.row, **changes))

    def test_requested_and_partially_visible_windows(self):
        times = [21.500, *self.row["crossings_s"], 26.466]
        result = self.note(dict(self.row, crossings_s=times, window_s=[22, 26]))
        self.assertIn("69.8", result)
        self.assertIn("21.5, 22.1, 22.6", result)
        partial = self.note(dict(self.row, window_s=[22, 26]))
        self.assertIn("Partial coverage", partial)
        self.assertIn("25.8 - 22.1 = 3.7 s.", partial)
        self.assertIn("6 x 12 = 72 m.", partial)
        with self.assertRaises(ValueError):
            self.note(dict(self.row, window_s=[30, 32]))

    def test_bad_sequences_and_count_only_record(self):
        for sequence in ([1], [1, 1], [4, 3], [1, None], [0, float("nan")], [True, 3]):
            with self.subTest(sequence=sequence), self.assertRaises(ValueError):
                self.note(dict(self.row, crossings_s=sequence))
        legacy = dict(self.pole, kind="markings", start_s=22, end_s=26, intervals=4, pitch_m=12)
        with self.assertRaisesRegex(ValueError, "crossing timestamps"):
            self.note(legacy)

    def test_replay_each_irregular_gap(self):
        row = dict(self.row, crossings_s=[1, 2, 4, 5, 5.2, 6.2])
        with self.assertRaisesRegex(ValueError, "ending at 4"):
            self.note(row)
        row["gap_reviews"] = [dict(end_s=4, observation="Slowed near the queue")]
        with self.assertRaisesRegex(ValueError, "ending at 5.2"):
            self.note(row)
        row["gap_reviews"].append(dict(end_s=5.2, observation="Both edges visible on replay"))
        self.assertIn("Both edges visible on replay", self.note(row))

    def test_paste_ready_counted_report(self):
        row = dict(self.row, kind="markings_count", intervals=8,
                   start_bounds_s=[49.434, 49.501], end_bounds_s=[54.334, 54.401],
                   landmarks="Mazda’s left rear tyre", uncertainty="Timing only – nominal spacing")
        del row["crossings_s"]
        result = self.note(row, dict(row, subject="camera"))
        self.assertTrue(result.isascii())
        self.assertNotIn("|", result)
        self.assertEqual(result.count("pdf#page=2"), 1)
        for part in ["1. Distance.", "2. Time.", "3. Speed.", "2 m of paint + 10 m gap",
                     "9 successive edges give 8 intervals", "8 x 12 m = 96 m",
                     "54.334 - 49.501 = 4.833 s", "54.401 - 49.434 = 4.967 s",
                     "96 m / 4.9 s", "70.5 km/h", "69.6 km/h", "71.5 km/h"]:
            self.assertIn(part, result)

    def test_camera_markings(self):
        camera = dict(self.row, subject="camera")
        self.assertIn("Camera car only, two.mp4: estimated average 70.1 km/h.", self.note(self.row, camera))
        with self.assertRaisesRegex(ValueError, "Lead with a supported target"):
            self.note(camera)

    def test_trace_detects_complete_native_pulses_only(self):
        work = Path(self.temp.name)
        clip = work / "stripe.mp4"
        track = work / "track.json"
        track.write_text("[[0,480,270],[1.4,480,270]]")
        # The single bright native frames at 0 and 14 touch the analysis boundaries.
        pattern = "color=black:s=160x90:r=10,drawbox=x=79:y=42:w=3:h=6:color=white:t=fill:"
        pattern += "enable='eq(n,0)+eq(n,3)+eq(n,7)+eq(n,11)+eq(n,14)'"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", pattern,
                        "-frames:v", "15", "-c:v", "mpeg4", str(clip)], check=True)
        pgm = work / "trace.pgm"
        result = subprocess.check_output([sys.executable, str(SKILL / "scripts/marking_trace.py"),
                                          str(clip), str(track), "--trace", str(pgm)])
        result = json.loads(result)
        self.assertEqual(result["crossing_frames"], [3, 7, 11])
        self.assertEqual(result["crossings_s"], [0.3, 0.7, 1.1])
        header, size, maximum, pixels = pgm.read_bytes().split(bytes([10]), 3)
        self.assertEqual((header, size, maximum), (b"P5", b"75 15", b"255"))
        self.assertEqual(len(pixels), 75 * 15)

    def test_each_slug_resolves_to_one_family(self):
        with (SKILL / "references/offence_slugs.tsv").open() as source:
            rows = list(csv.DictReader(source, delimiter="\t"))
        routes = {r["slug"]: SKILL / r["checklist_path"] for r in rows}
        self.assertEqual(len(routes), len(rows))
        self.assertEqual(set(routes), set(json.loads((SKILL / "rules/offences.json").read_text())))
        self.assertTrue(all(p.is_file() for p in routes.values()))
        self.assertEqual(routes["park_dbl_yel"], routes["park_zebra"])
        self.assertNotIn("vehicle-speed.md", routes["park_dbl_yel"].read_text())
        hog = routes["road_hog"].read_text()
        self.assertIn("../methods/vehicle-speed.md", hog)
        self.assertIn("queue explains", hog)

if __name__ == "__main__":
    unittest.main()
