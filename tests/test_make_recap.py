import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image, UnidentifiedImageError

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import make_recap  # noqa: E402

SCRIPT_PATH = REPO_ROOT / "make_recap.py"


class MakeRecapTests(unittest.TestCase):
    def _create_jpeg(
        self,
        path: Path,
        color: tuple[int, int, int] = (40, 120, 200),
        size: tuple[int, int] = (640, 480),
        exif_dt: str | None = None,
    ) -> None:
        img = Image.new("RGB", size, color)
        if exif_dt:
            exif = Image.Exif()
            exif[make_recap.EXIF_DATETIME] = exif_dt
            img.save(path, format="JPEG", exif=exif.tobytes())
        else:
            img.save(path, format="JPEG")

    def test_cli_requires_input_dir(self) -> None:
        res = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 2)
        self.assertIn("input_dir", res.stderr)

    def test_cli_rejects_invalid_ratio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self._create_jpeg(Path(tmp) / "a.jpg")
            for bad_ratio in ("0", "1.0", "-0.2", "0.99"):
                res = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), tmp, "--ratio", bad_ratio, "--dry-run"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 2, msg=f"Expected failure for ratio={bad_ratio}")
                self.assertIn("--ratio", res.stderr)

    def test_timestamp_extraction_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            exif_photo = tmp_dir / "IMG_20250101_000000.jpg"
            self._create_jpeg(exif_photo, exif_dt="2026:07:15 18:30:45")
            dt, src = make_recap.get_photo_timestamp(exif_photo)
            self.assertEqual(src, "exif")
            self.assertEqual(dt, datetime(2026, 7, 15, 18, 30, 45))

            fname_photo = tmp_dir / "PXL_20260321_091502.jpg"
            self._create_jpeg(fname_photo)
            dt2, src2 = make_recap.get_photo_timestamp(fname_photo)
            self.assertEqual(src2, "filename")
            self.assertEqual(dt2, datetime(2026, 3, 21, 9, 15, 2))

            mtime_photo = tmp_dir / "holiday_shot.jpeg"
            self._create_jpeg(mtime_photo)
            fixed_ts = datetime(2026, 5, 10, 12, 0, 0).timestamp()
            os.utime(mtime_photo, (fixed_ts, fixed_ts))
            dt3, src3 = make_recap.get_photo_timestamp(mtime_photo)
            self.assertEqual(src3, "mtime")
            self.assertEqual(dt3, datetime.fromtimestamp(fixed_ts))

    def test_collect_photos_chronological_and_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            names = [
                "IMG_20260110_100000.jpg",
                "IMG_20260310_100000.jpg",
                "IMG_20260610_100000.jpg",
                "IMG_20260910_100000.jpg",
                "IMG_20261210_100000.jpg",
            ]
            for name in reversed(names):
                self._create_jpeg(tmp_dir / name)

            sampled = make_recap.collect_photos(tmp_dir, shuffle=False, limit=3, seed=None)
            self.assertEqual([p.name for p, _ in sampled], [names[0], names[2], names[4]])

    def test_accepts_mpo_and_rejects_non_jpeg_disguised_as_jpg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            mpo_jpg = tmp_dir / "portrait_mpo.jpg"
            im1 = Image.new("RGB", (120, 80), (10, 20, 30))
            im2 = Image.new("RGB", (120, 80), (40, 50, 60))
            im1.save(mpo_jpg, format="MPO", save_all=True, append_images=[im2])
            hires, base = make_recap.load_prepared(
                mpo_jpg, datetime(2026, 1, 1), 120, 80, date_stamp=False
            )
            self.assertEqual(base.size, (120, 80))
            self.assertGreaterEqual(hires.size[0], 120)

            disguised = tmp_dir / "disguised.jpg"
            Image.new("RGB", (64, 64), (255, 0, 0)).save(disguised, format="PNG")
            with self.assertRaises(UnidentifiedImageError):
                make_recap.load_prepared(disguised, datetime(2026, 1, 1), 320, 240, date_stamp=False)

    def test_positions_persistence_and_clamping(self) -> None:
        x0, y0 = make_recap.clamp_anchor(-0.5, 0.99, ratio=0.25, margin=0.02)
        self.assertAlmostEqual(x0, 0.02)
        self.assertAlmostEqual(y0, 0.73)

        with tempfile.TemporaryDirectory() as tmp:
            pos_file = Path(tmp) / make_recap.POSITIONS_FILENAME
            make_recap.save_positions(pos_file, {"photo2.jpg": (0.123456, 0.654321)})
            loaded = make_recap.load_saved_positions(pos_file)
            self.assertEqual(loaded, {"photo2.jpg": (0.1235, 0.6543)})

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_end_to_end_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for idx, color in enumerate(((220, 60, 60), (60, 180, 90), (50, 100, 230)), start=1):
                self._create_jpeg(tmp_dir / f"IMG_20260{idx}15_120000.jpg", color=color)

            out_mp4 = tmp_dir / "test_out.mp4"
            res = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    str(tmp_dir),
                    "-o",
                    str(out_mp4),
                    "--width",
                    "320",
                    "--height",
                    "240",
                    "--frame-height",
                    "240",
                    "--fps",
                    "8",
                    "--motion-fps",
                    "8",
                    "--sec-per-photo",
                    "0.5",
                    "--date-stamp",
                    "--preset",
                    "ultrafast",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertTrue(out_mp4.is_file())
            data = out_mp4.read_bytes()
            self.assertGreater(len(data), 1024)
            self.assertIn(b"ftyp", data[:32])


if __name__ == "__main__":
    unittest.main()
