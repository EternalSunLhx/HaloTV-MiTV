"""Check generated resources without a graphics library or an Android SDK."""

from pathlib import Path
from struct import unpack
import tempfile
import unittest
from xml.etree import ElementTree
import zlib

from scripts.branding import patch_branding


class BrandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.src = cls.root / "app/src"
        cls.overlay = cls.src / "standardRelease"
        for path in ("independent/res/values/halo_brand.xml",
                     "independent/res/values-ru/guard_identity.xml",
                     "independent/res/values/halo_identity.xml",
                     "main/assets/licenses/NOTICE.txt", "main/assets/web/logo.png",
                     "main/res/values/halo_update_media.xml"):
            f = cls.src / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"unchanged")
        patch_branding(cls.root)

    def test_overlay_preserves_upstream_files_and_other_variants(self):
        for f in self.root.rglob("*"):
            if f.is_file() and self.overlay not in f.parents:
                self.assertEqual(f.read_bytes(), b"unchanged")
        for qualifier in ("values", "values-ru", "values-zh", "values-b+zh+Hant"):
            folder = self.overlay / "res" / qualifier
            values = ElementTree.parse(folder / "living_room.xml").getroot()
            names = {entry.attrib["name"]: entry.text for entry in values}
            self.assertEqual(set(names), {"app_name", "guard_name"})
            expected = (("客厅桌面", "客厅桌面守护") if "zh" in qualifier
                        else ("Living Room", "Living Room Home Guard"))
            self.assertEqual((names["app_name"], names["guard_name"]), expected)

    def check_png(self, path, width, height):
        png = (self.overlay / path).read_bytes()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(unpack(">IIBB", png[16:26]), (width, height, 8, 6))
        pos = 8
        chunks = {}
        while pos < len(png):
            size, name = unpack(">I4s", png[pos:pos + 8])
            end = pos + 8 + size
            chunks[name] = png[pos + 8:end]
            self.assertEqual(zlib.crc32(png[pos + 4:end]), unpack(">I", png[end:end + 4])[0])
            pos = end + 4
        self.assertIn(b"IEND", chunks)
        rows = zlib.decompress(chunks[b"IDAT"])
        self.assertEqual(len(rows), (4 * width + 1) * height)
        return rows

    def test_launcher_and_adaptive_assets(self):
        for density, size in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96),
                              ("xxhdpi", 144), ("xxxhdpi", 192)):
            rows = self.check_png(f"res/mipmap-{density}/ic_launcher.png", size, size)
            self.assertEqual(rows[4], 0)  # Rounded corner.
        adaptive = self.check_png("res/drawable-nodpi/halo_adaptive_safe.png", 576, 576)
        self.assertEqual(adaptive[4], 255)  # Full-bleed background for Android masks.
        self.check_png("res/drawable-nodpi/halo_tv_icon.png", 320, 320)
        self.check_png("assets/web/logo.png", 96, 96)

    def test_localized_tv_banners(self):
        for density, w, h in (("xhdpi", 640, 360), ("xxhdpi", 960, 540)):
            default = self.check_png(f"res/drawable-{density}/banner.png", w, h)
            zh = self.check_png(f"res/drawable-zh-{density}/banner.png", w, h)
            self.assertFalse(default == zh)

    def test_missing_independent_source_fails_before_writing(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(ValueError):
                patch_branding(Path(empty))
            self.assertEqual(list(Path(empty).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
