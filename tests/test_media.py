"""Media checks use small generated FFmpeg videos and isolated workspaces."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/singapore-traffic-video-review/scripts"
sys.path.insert(0, str(SCRIPTS))
import media


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.front = cls.root / "20000101_235953_NF.mp4"
        cls.rear = cls.root / "20000101_235955_NR.mp4"
        cls.extra = cls.root / "20000102_000040_NF.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=160x90:rate=10:duration=12", "-c:v", "mpeg4",
                        "-y", str(cls.front)], check=True)
        for other in (cls.rear, cls.extra):
            shutil.copyfile(cls.front, other)

    def command(self, mode, *args):
        command = [sys.executable, str(SCRIPTS / "media.py"), mode, "--video",
                   str(self.front), "--out", str(self.root / mode), *args]
        return json.loads(subprocess.check_output(command))

    def test_packet_uses_paired_start_and_keeps_support(self):
        packet = media.prepare_packet(self.root, [p.name for p in (self.front, self.rear, self.extra)],
                                      "lane_dis", 6, self.root / "packet")
        primary, paired, adjacent = packet["clips"]
        self.assertEqual(primary["start_s"], 2)
        self.assertEqual(paired["start_s"], 0)
        self.assertEqual(paired["filename_offset_s"], 2)
        self.assertEqual(adjacent["filename_offset_s"], 47)
        self.assertEqual(adjacent["end_s"], 11.9)
        self.assertTrue(all(Path(s).is_file() for s in packet["sheets"]))
        self.assertNotIn("frames", primary)
        index = json.loads(Path(packet["index"]).read_text())
        frames = index["clips"][0]["frames"]
        self.assertEqual(len({r["frame"] for r in frames}), len(frames))
        self.assertEqual(frames[0]["frame"], 20)

    def test_full_scans(self):
        scan = self.command("scan", "--video", str(self.rear))
        road = media.prepare_packet(self.root, [self.front.name], "road_hog", 9, self.root / "road")
        for clip in [*scan["clips"], *road["clips"]]:
            self.assertEqual((clip["start_s"], clip["end_s"]), (0, 11.9))
            self.assertEqual(clip["count"], 13)

    def test_native_and_burst(self):
        for mode, frames in (("native", [2, 3, 4, 5]), ("burst", [2, 4, 5])):
            opts = ["--step", ".2"] if mode == "burst" else []
            result = self.command(mode, "--start", ".2", "--end", ".5", *opts)
            data = json.loads(Path(result["index"]).read_text())["clips"][0]["frames"]
            self.assertEqual([r["frame"] for r in data], frames)
            for r in data:
                with Image.open(r["image"]) as img:
                    self.assertEqual(img.size, (160, 90))
                    self.assertEqual(r["time_s"], r["frame"] / 10)

    def test_variable_rate_originals_match_independent_decode(self):
        path = self.root / "irregular.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.front), "-vf",
                        "select='eq(n,0)+eq(n,2)+eq(n,3)+eq(n,8)+eq(n,14)'",
                        "-fps_mode", "passthrough", "-c:v", "mpeg4", "-y", str(path)], check=True)
        times = media.native_times(path)
        self.assertEqual(times, [0, .2, .3, .8, 1.4])
        stream = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                          "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
                                          "-f", "rawvideo", "-"])
        entry = media._window(path, self.root / "irregular", times, .2, 1.4, .5, full=True)
        self.assertEqual([f["frame"] for f in entry["frames"]], [1, 3, 4])
        for item in entry["frames"]:
            i = item["frame"]
            frame_size = 160 * 90 * 3
            with Image.open(item["image"]) as img:
                self.assertEqual(img.tobytes(), stream[i * frame_size:(i + 1) * frame_size])

    def test_rank_tracked_boxes_and_invalid_geometry(self):
        boxes = self.root / "boxes.json"
        boxes.write_text(json.dumps({3: [0, 0, 80, 40], 6: [0, 0, 40, 40]}))
        packet = self.command("rank", "--start", ".1", "--end", ".8", "--boxes", str(boxes),
                              "--aspect", "2")
        items = {r["frame"]: r for r in packet["ranked"]}
        self.assertEqual(set(items), {3, 6})
        self.assertEqual(items[3]["aspect_fit"], 1)
        self.assertEqual(items[6]["aspect_fit"], .5)
        self.assertTrue(all(Path(r["crop"]).exists() for r in items.values()))
        with self.assertRaises(ValueError):
            media._quality(Image.new("RGB", (10, 10)), [0, 0, 20, 5])

    def test_invalid_window_and_paths(self):
        with self.assertRaises(ValueError):
            media._select([0, 1], 0, 1, 0)
        with self.assertRaises(ValueError):
            media._select([0, 1], 9, 10, .1)
        for name, anchor in ((self.front.name, 14), ("../unrelated.mp4", 0)):
            with self.assertRaises(ValueError):
                media.prepare_packet(self.root, [name], "park_dbl_yel", anchor, self.root / "reject")

    def test_nonuniform_frame_sampling_does_not_invent_observations(self):
        times = [0, .06, .11, .13, .41, .50]
        self.assertEqual(media._select(times, .06, .45, .1), [1, 4])
        self.assertEqual(media._select(times, .06, .45, None), [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
