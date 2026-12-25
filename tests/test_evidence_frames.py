"""Synthetic frame identity checks, independent of the reviewer's decoder."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from fixtures import evidence, make_clip, populate
from traffic import extract_original_frame


class EvidenceFrames(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.video = "20001019_123000_NF.mp4"

    def test_photo_matches_known_source_frame(self):
        # Paint frame 2 red and frame 3 blue before encoding. Check pixels,
        # not another extraction using the same timestamp or select filter.
        for offset in (0, 2):
            src = self.root / f"source{offset}.mp4"
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                "testsrc2=s=320x180:r=30", "-frames:v", "8", "-vf",
                "drawbox=0:0:80:80:red:fill:enable='eq(n,2)',"
                "drawbox=0:0:80:80:blue:fill:enable='eq(n,3)'",
                "-output_ts_offset", str(offset), "-c:v", "mpeg4", str(src)
            ], check=True)
            for t, color in [(0.066667, (255, 0, 0)), (0.067, (255, 0, 0)),
                             (0.08, (0, 0, 255)), (0.1, (0, 0, 255))]:
                with self.subTest(offset=offset, t=t):
                    target = self.root / "photo.jpg"
                    extract_original_frame(src, offset + t, target)
                    with Image.open(target) as image:
                        self.assertEqual(image.size, (320, 180))
                        pixel = image.getpixel((40, 40))
                        self.assertTrue(all(abs(a-b) < 15 for a, b in zip(pixel, color)), pixel)

    def test_photo_preserves_display_rotation(self):
        src = self.root / self.video
        rotated = self.root / "rotated.mp4"
        target = self.root / "photo.jpg"
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=s=320x180:r=30", "-frames:v", "8", "-vf",
            "drawbox=0:0:80:80:red:fill:enable='eq(n,2)',drawbox=240:100:80:80:blue:fill",
            "-c:v", "mpeg4", str(src)
        ], check=True)
        # FFmpeg 5.1 uses rotate metadata; newer builds use a display matrix.
        modern = b"-display_rotation" in subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-h", "full"], stderr=subprocess.STDOUT)
        before = ["-display_rotation", "180"] if modern else []
        after = [] if modern else ["-metadata:s:v:0", "rotate=180"]
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *before, "-i", str(src),
                        "-c", "copy", *after, str(rotated)], check=True)
        rotation = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                            "stream_side_data=rotation", str(rotated)])
        self.assertIn(b"180", rotation)
        extract_original_frame(rotated, 0.066667, target)
        with Image.open(target) as image:
            self.assertGreater(image.getpixel((40, 40))[2], 240)
            self.assertGreater(image.getpixel((280, 140))[0], 240)

    def test_sequence_counts_frames_inside_window(self):
        make_clip(self.root / self.video)
        d = populate(evidence.template("park_dbl_yel", self.video, 1, [self.video]))
        for start, end, valid in [(1.01, 1.02, False), (1, 1.01, False),
                                  (1.01, 1.49, False), (1, 1.2499, False),
                                  (1, 1.25, True), (1.01, 1.51, True)]:
            with self.subTest(start=start, end=end):
                d["facts"]["stationary_sequence"][1:3] = [start, end]
                self.assertEqual(evidence.issues(self.root, d, {self.video}),
                                 [] if valid else ["facts.stationary_sequence"])

    def test_copied_frames_do_not_add_independent_reads(self):
        other = "20001019_123000_NR.mp4"
        make_clip(self.root / self.video)
        shutil.copyfile(self.root / self.video, self.root / other)
        clips = [self.video, other]
        d = populate(evidence.template("park_zebra", self.video, 1, clips))
        d["reads"][2][:2] = [other, 1.0004]
        with patch.object(evidence, "sha256_file", wraps=evidence.sha256_file) as digest:
            hashes = {}
            missing = evidence.issues(self.root, d, set(clips), source_hashes=hashes)
            self.assertIn("three distinct original plate frames", missing)
            self.assertIn("park_zebra requires three independent full original plate reads", missing)
            d["reads"][2][1] = 1.5
            self.assertEqual(evidence.issues(self.root, d, set(clips), source_hashes=hashes), [])
            self.assertEqual(digest.call_count, 2)
        # Equal timestamps on genuinely different files remain independent.
        third = "20001019_123001_NF.mp4"
        make_clip(self.root / third, seconds=4)
        clips = [self.video, third]
        d = populate(evidence.template("park_zebra", self.video, 1, clips))
        d["reads"][2][:2] = [third, 1]
        self.assertEqual(evidence.issues(self.root, d, set(clips)), [])
