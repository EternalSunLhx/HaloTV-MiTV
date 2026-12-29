"""The build must use upstream icons, TV banners, web assets and translations."""

from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts import prepare


class BrandingTests(unittest.TestCase):
    def test_no_overlays_or_resource_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "app/src"
            fixtures = (
                "independent/res/values/halo_brand.xml",
                "independent/res/values-ru/guard_identity.xml",
                "main/res/values-zh/strings.xml",
                "main/res/mipmap-xxhdpi/ic_launcher.png",
                "main/res/drawable-xhdpi/banner.png",
                "main/assets/web/logo.png",
            )
            for name in fixtures:
                path = src / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
            with mock.patch.object(prepare.identity, "patch_identity", return_value=443), \
                    mock.patch.object(prepare.patch_updates, "patch_updates"):
                prepare.prepare(root, "Example/Launcher", "5.4", "ab" * 32)
            self.assertEqual({p.relative_to(src).as_posix(): p.read_bytes()
                              for p in src.rglob("*") if p.is_file()},
                             {name: name.encode() for name in fixtures})
            self.assertFalse((src / "standardRelease").exists())


if __name__ == "__main__":
    unittest.main()
