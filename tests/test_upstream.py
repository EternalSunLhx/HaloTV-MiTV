"""Offline tests using tiny synthetic releases and in-memory ZIP files."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock
import zipfile

from scripts import upstream


def tv(v, day, **changes):
    release = {
        "tag_name": f"v{v}-halo", "published_at": f"2026-01-{day:02d}T00:00:00Z",
        "draft": False, "prerelease": False,
        "assets": [{"name": f"HaloTV-{v}-source.zip"}, {"name": "SHA256SUMS.txt"}],
    }
    return {**release, **changes}


def built(v):
    return tv(v, 1, assets=[{"name": "update.json"}])


def personal_draft(v):
    return tv(v, 1, tag_name=f"personal-v{v}-halo", draft=True, published_at=None,
              assets=[{"name": f"HaloTV-MiTV-{v}-standard.apk"}, {"name": "SHA256SUMS.txt"}])


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.items = [tv("5.4", 4), tv("5.2", 2), tv("5.3", 3), tv("5.1", 1)]

    def test_bootstrap_skips_other_products_and_unstable_builds(self):
        items = self.items + [
            tv("5.5", 5, draft=True), tv("5.6", 6, prerelease=True),
            tv("6.0", 7, tag_name="assistant-v6.0"), tv("6.1", 8, assets=[]),
        ]
        self.assertEqual(upstream.select_release(items, []), ("v5.4-halo", True))
        self.assertEqual(upstream.select_release(items, [built("5.4")]), ("v5.4-halo", False))

    def test_proceeds_chronologically_not_lexicographically(self):
        items = self.items + [tv("5.10", 5), tv("5.10.1", 6)]
        for old, new in [("5.1", "5.2"), ("5.2", "5.3"), ("5.4", "5.10")]:
            with self.subTest(old=old):
                self.assertEqual(upstream.select_release(items, [built(old)]), (f"v{new}-halo", True))

    def test_incomplete_releases_are_retried(self):
        done = [built("5.2"), tv("5.3", 3), {**built("5.4"), "draft": True}]
        self.assertEqual(upstream.select_release(self.items, done), ("v5.3-halo", True))

    def test_source_and_checksum_both_required_before_selection(self):
        for index in (0, 1):
            pending = tv("5.5", 5)
            pending["assets"][index]["state"] = "starter"
            for personal in (False, True):
                with self.subTest(index=index, personal=personal):
                    self.assertEqual(upstream.select_release(self.items + [pending], [], personal=personal),
                                     ("v5.4-halo", True))
                    with self.assertRaises(ValueError):
                        upstream.select_release([pending], [], personal=personal)
                    with self.assertRaises(ValueError):
                        upstream.select_release(self.items + [pending], [], "v5.5-halo", personal=personal)

    def test_personal_drafts_are_separate_from_public_history(self):
        history = [personal_draft("5.3"), built("5.1")]
        self.assertEqual(upstream.select_release(self.items, iter(history), personal=True), ("v5.4-halo", True))
        self.assertEqual(upstream.select_release(self.items, iter(history)), ("v5.2-halo", True))
        self.assertEqual(upstream.select_release(self.items, history, "v5.3-halo"), ("v5.3-halo", True))
        self.assertEqual(upstream.select_release(self.items, history, "v5.3-halo", personal=True), ("v5.3-halo", False))
        for built_release in (personal_draft("5.4"), built("5.4")):
            self.assertEqual(upstream.select_release(self.items, [built_release], personal=True),
                             ("v5.4-halo", False))
        with self.assertRaises(ValueError):
            upstream.select_release(self.items, history, "personal-v5.3-halo", personal=True)

    def test_legacy_personal_draft_is_still_complete(self):
        draft = personal_draft("5.4")
        draft["assets"][0]["name"] = "MiTV-5.4-standard.apk"
        self.assertEqual(upstream.select_release(self.items, [draft], personal=True), ("v5.4-halo", False))
        self.assertEqual(upstream.select_release(self.items, [draft]), ("v5.4-halo", True))

    def test_incomplete_personal_draft_blocks_recreation_only_for_selected_version(self):
        for missing in (0, 1):
            draft = personal_draft("5.3")
            draft["assets"][missing]["state"] = "starter"
            history = [personal_draft("5.2"), draft]
            for tag in ("v5.3-halo", None):
                with self.subTest(missing=missing, tag=tag), self.assertRaisesRegex(ValueError, "personal-v5.3-halo"):
                    upstream.select_release(self.items, history, tag, personal=True)
            self.assertEqual(upstream.select_release(self.items, history, "v5.4-halo", personal=True),
                             ("v5.4-halo", True))
            self.assertEqual(upstream.select_release(self.items, history, "v5.3-halo"), ("v5.3-halo", True))
        bad = personal_draft("5.4")
        bad["assets"][0]["name"] = "HaloTV-MiTV-5.3-standard.apk"
        for draft in (bad, dict(bad, assets=[]), {"draft": True, "tag_name": "personal-v5.4-halo"}):
            with self.assertRaisesRegex(ValueError, "Incomplete personal draft"):
                upstream.select_release(self.items, [draft], personal=True)

    def test_personal_cli_keeps_the_upstream_tag_and_output_keys(self):
        pages = [json.dumps(x).encode() for x in ([personal_draft("5.4")], self.items)]
        args = ["upstream.py", "discover", "--repo", "owner/repo", "--personal"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(upstream, "download", side_effect=pages):
            out = Path(tmp) / "out"
            with mock.patch.dict(os.environ, GITHUB_OUTPUT=str(out)), mock.patch("sys.argv", args), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                upstream.main()
            self.assertEqual(stdout.getvalue(), "tag=v5.4-halo\nversion=5.4\nneeded=false\n")
            self.assertEqual(out.read_text(), stdout.getvalue())

    def test_explicit_tag_must_be_real_and_stable(self):
        done = [built("5.4")]
        self.assertEqual(upstream.select_release(self.items, done, "v5.1-halo"), ("v5.1-halo", True))
        self.assertEqual(upstream.select_release(self.items, done, "v5.4-halo"), ("v5.4-halo", False))
        for tag in ("v5.4-halo\nneeded=false", "../a", "v7.0-halo", "v5.5-halo"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                upstream.select_release(self.items + [tv("5.5", 5, prerelease=True)], done, tag)

    def test_actions_output_and_pagination(self):
        pages = [json.dumps(x).encode() for x in ([built("5.3")], [{}] * 50, self.items)]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(upstream, "download", side_effect=pages) as get:
            out = Path(tmp) / "out"
            with mock.patch.dict(os.environ, GITHUB_OUTPUT=str(out)), contextlib.redirect_stdout(io.StringIO()):
                upstream.discover("owner/repo", None)
            self.assertIn("page=2", get.call_args.args[0])
            self.assertEqual(out.read_text(), "tag=v5.4-halo\nversion=5.4\nneeded=true\n")


def source_zip(*extra, prefix="", complete=True):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        if complete:
            z.writestr(prefix + "settings.gradle.kts", "stub")
            z.writestr(prefix + "app/build.gradle.kts", "stub")
            wrapper = zipfile.ZipInfo(prefix + "gradlew")
            wrapper.external_attr = (stat.S_IFREG | 0o755) << 16
            z.writestr(wrapper, b"not executable code")
        for member in extra:
            z.writestr(member, b"x")
    return data.getvalue()


def manifest(data):
    return f"{hashlib.sha256(data).hexdigest()}  HaloTV-5.4-source.zip\n".encode()


class SourceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / "src"

    def test_local_archive_requires_matching_checksum_and_extracts_wrapper(self):
        archive, sums = self.root / "test.zip", self.root / "test.txt"
        archive.write_bytes(source_zip(prefix="project/"))
        sums.write_bytes(manifest(archive.read_bytes()))
        self.dest.mkdir()
        with mock.patch.object(upstream, "download", side_effect=AssertionError("offline only")):
            data = upstream.release_files("v5.4-halo", archive, sums)
            upstream.unpack(data, self.dest)
            self.assertEqual((self.dest / "app/build.gradle.kts").read_text(), "stub")
            if os.name != "nt":
                self.assertTrue(os.access(self.dest / "gradlew", os.X_OK))
            for bad in (b"", manifest(b"wrong"), sums.read_bytes() * 2):
                sums.write_bytes(bad)
                with self.assertRaises(ValueError):
                    upstream.release_files("v5.4-halo", archive, sums)
            with self.assertRaises(ValueError):
                upstream.release_files("v5.4-halo", archive, None)

    def test_download_requires_release_assets_and_matching_digest(self):
        data = source_zip()
        release = tv("5.4", 4)
        for digest, ok in (("sha256:" + hashlib.sha256(data).hexdigest(), True), ("sha256:bad", False)):
            release["assets"][0]["digest"] = digest
            with mock.patch.object(upstream, "download", side_effect=[json.dumps(release), manifest(data), data]):
                if ok:
                    self.assertEqual(upstream.release_files("v5.4-halo", None, None), data)
                else:
                    with self.assertRaises(ValueError):
                        upstream.release_files("v5.4-halo", None, None)
        for changes in ({"prerelease": True}, {"assets": []}, {"tag_name": "v5.0-halo"}):
            with mock.patch.object(upstream, "download", return_value=json.dumps({**release, **changes})):
                with self.assertRaises(ValueError):
                    upstream.release_files("v5.4-halo", None, None)

    def test_rejects_unsafe_members_without_leaving_files(self):
        link = zipfile.ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for member in (link, "../out", "x/../../out", "/out", "C:/out", "..\\out", "a:b",
                       ".git/config", "NUL.txt", "app/BUILD.gradle.kts", "folder./file"):
            with self.subTest(member=member), self.assertRaises(ValueError):
                upstream.unpack(source_zip(member), self.dest)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_limits_and_nonempty_destination(self):
        with self.assertRaises(ValueError):
            upstream.read_limited(io.BytesIO(b"x" * 11), 10)
        with mock.patch.object(upstream, "MAX_UNPACKED", 5), self.assertRaises(ValueError):
            upstream.unpack(source_zip(), self.dest)
        with self.assertRaises(ValueError):
            upstream.unpack(source_zip("unrelated", complete=False), self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        original = self.dest / "untouched"
        original.write_text("abc")
        with self.assertRaises(ValueError):
            upstream.unpack(source_zip(), self.dest)
        self.assertEqual(original.read_text(), "abc")


if __name__ == "__main__":
    unittest.main()
