"""Offline tests. HALOTV_SOURCE optionally points at a pristine source tree."""

import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest

from scripts import patch_updates as updates


SOURCE = Path(os.environ.get("HALOTV_SOURCE", Path(__file__).resolve().parents[2] / "upstream"))
REPO = "Example-Owner/mi_tv.home"


class PatchContract(unittest.TestCase):
    def test_invalid_repository_cannot_be_inserted_as_kotlin(self):
        for value in ("", ".", "//", "owner/.", "owner/..", "../tv", "owner/name/path",
                      "owner/name?url=1", "owner/name#", "owner/name\n", "owner/${url}",
                      "owner/a\"b", "owner\\foo/name", "Null9797/halo-tv", "NULL9797/HALO-TV"):
            with self.subTest(repo=value), self.assertRaises(ValueError):
                updates.patch_updates(Path("."), value)

    def test_reject_changed_update_sources_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / updates.UPDATE
            folder.mkdir(parents=True)
            unknown = folder / "Updates.kt"
            unknown.write_bytes(b"new upstream code")
            with self.assertRaisesRegex(ValueError, "updater has changed"):
                updates.patch_updates(root, REPO)
            self.assertEqual(unknown.read_bytes(), b"new upstream code")

    def test_metadata_contract_matches_tag_and_filename(self):
        feed = updates._FEED
        self.assertIn('getJSONObject("packages").getJSONObject("standard")', feed)
        self.assertIn('require(root.get("schema") == 1)', feed)
        self.assertIn('asset.get("github") == address', feed)
        self.assertIn('asset.get("certSha256") == BuildConfig.HALO_CERT', feed)
        self.assertIn('asset.get("packageId") as String', feed)
        self.assertIn('asset.get("versionCode")', feed)
        self.assertIn("require(build is Int || build is Long)", feed)
        self.assertIn('asset.get("sha256") as String', feed)
        self.assertIn("offer.packageId == BuildConfig.APPLICATION_ID", feed)
        self.assertIn("digestFormat.matches(offer.sha256)", feed)
        self.assertIn("offer.mirrorUrl == null", feed)
        self.assertIn("offer.apkUrl == apkLocation(offer.version)", feed)
        version_rule = re.search(r'versionFormat = Regex\("(.+)"\)', updates._CONSTANTS)[1]
        for good in ("5.4", "6.0", "5.10.7", "5.12.31.4"):
            self.assertIsNotNone(re.fullmatch(version_rule, good))
            path = re.search(r'return "\$RELEASES_PAGE(/download/[^"]+)"', feed)[1]
            self.assertEqual(path.replace("$version", good),
                             f"/download/v{good}-halo/MiTV-{good}-standard.apk")
        for bad in ("../etc", "5", "5.4/../../", "5.4?x", "5.4-guard", "5.4%23", "5.4\n"):
            self.assertIsNone(re.fullmatch(version_rule, bad))

    def test_only_github_redirects_are_allowed(self):
        feed = updates._FEED
        self.assertIn("request.instanceFollowRedirects = false", feed)
        self.assertIn('next.scheme != "https"', feed)
        self.assertIn('next.rawAuthority == "github.com"', feed)
        self.assertIn("next.rawAuthority in setOf(", feed)
        self.assertIn('next.toString() == "$RELEASES_PAGE/download/v$tagged-halo/update.json"', feed)
        self.assertLess(feed.index("check(allowedRedirect("), feed.index("next.toURL().openConnection()"))
        self.assertIn("LegacyUpdateTls.configure(appContext, request)", feed)
        self.assertIn('"Range", "If-Range"', feed)
        self.assertIn("repeat(3)", feed)
        self.assertNotIn("Authorization", feed)


@unittest.skipUnless((SOURCE / updates.UPDATE).is_dir(), "Set HALOTV_SOURCE for source integration tests")
class SourceIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.updater = self.root / updates.UPDATE
        shutil.copytree(SOURCE / updates.UPDATE, self.updater)
        self.fixture = Path("app/src/test/java/app/orchard/tv/update/UpdateOfferCacheTest.kt")
        (self.root / self.fixture).parent.mkdir(parents=True)
        shutil.copyfile(SOURCE / self.fixture, self.root / self.fixture)

    def test_rewrite_and_detect_repeat(self):
        updates.patch_updates(self.root, REPO)
        result = (self.updater / "Updates.kt").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'https?://[^"]+', result),
                         [f"https://api.github.com/repos/{REPO}/releases/latest",
                          f"https://github.com/{REPO}/releases"])
        self.assertIn('MANIFEST_URL = "$RELEASES_PAGE/latest/download/update.json"', result)
        self.assertIn(f'SOURCE_ID = "mitv-v1:{REPO}"', result)
        self.assertIn("parseRelease(read(MANIFEST_URL))", result)
        self.assertIn("readWebsiteRelease() }.recoverCatching { readLatestRelease() }", result)
        self.assertIn('tag == "v$version-halo"', result)
        self.assertIn('parseRelease(read("$RELEASES_PAGE/download/$tag/update.json"))', result)
        self.assertIn("require(offer.version == version)", result)
        self.assertIn("mirrorApkUrl == null", result)
        self.assertIn("availableApkUrl == apkLocation(it)", result)
        self.assertIn("release == null || !validOffer(release)", result)
        self.assertIn("code > BuildConfig.VERSION_CODE", result)
        self.assertIn("follow = ::followRelease", result)
        self.assertIn("BuildConfig.DEBUG && it.isFile", result)
        self.assertIn("sha256(file) != it", result)
        self.assertIn("versionCode(info) != it", result)
        self.assertIn("ReleaseIdentity.error(app, ready)", result)
        for disallowed in ("Null9797/", "independent.json", "halo-tv.pages.dev", "browser_download_url"):
            self.assertNotIn(disallowed, result)

        # Restore only the three lines introducing redirect validation. Retry,
        # byte-range, timeout and progress handling must be byte-for-byte upstream.
        downloader = (self.updater / "ResumableDownload.kt").read_bytes()
        self.assertLess(downloader.index(b"c = follow(c)"), downloader.index(b"c.responseCode"))
        downloader = downloader.replace(b"var c = connect(url)", b"val c = connect(url)")
        downloader = downloader.replace(b"                    c = follow(c)\n", b"")
        downloader = downloader.replace(
            b"        follow: (HttpURLConnection) -> HttpURLConnection = { it },\n", b"")
        self.assertEqual(downloader, (SOURCE / updates.UPDATE / "ResumableDownload.kt").read_bytes())

        original = (SOURCE / updates.UPDATE / "Updates.kt").read_text("utf-8")
        # All behavior after parsing the release (including the installer and
        # download loop) must be unchanged except for these URL validation hooks.
        marker = "            c.inputStream.bufferedReader()"
        tail = result[result.index(marker):]
        tail = tail.replace("BuildConfig.DEBUG && it.isFile", "it.isFile")
        tail = tail.replace("release == null || !validOffer(release)", "release == null")
        tail = tail.replace("follow = ::followRelease,", "configure = { LegacyUpdateTls.configure(context, it) },")
        tail = tail.replace("        if (!BuildConfig.DEBUG && !validOffer(release)) return null\n", "")
        self.assertEqual(tail, original[original.index(marker):])
        for start, end in (("    internal const val MAX_APK_BYTES", "        available = prefs.getString"),
                           ("    fun checkIfStale(", "    private fun readWebsiteRelease()")):
            head_end = "    private fun apkLocation(" if end.endswith("readWebsiteRelease()") else end
            self.assertEqual(result[result.index(start):result.index(head_end)],
                             original[original.index(start):original.index(end)])
        with self.assertRaises(ValueError):
            updates.patch_updates(self.root, REPO)

    def test_cache_fixture_only_changes_update_source(self):
        updates.patch_updates(self.root, REPO)
        fixture = (self.root / self.fixture).read_text("utf-8")
        self.assertIn(f'"mitv-v1:{REPO}"', fixture)
        fixture = fixture.replace(f'"mitv-v1:{REPO}"', '"halo-independent-v1"')
        fixture = fixture.replace('${Updates.RELEASES_PAGE}/download/v$version-halo/MiTV-$version-$flavor.apk',
                                  '${Updates.WEBSITE}/updates/HaloTV-$version-$flavor.apk')
        self.assertEqual(fixture, (SOURCE / self.fixture).read_text("utf-8"))

    def test_preserve_release_specific_ui_and_signer_checks(self):
        updates.patch_updates(self.root, REPO)
        original = SOURCE / updates.UPDATE
        for path in original.iterdir():
            if path.name not in {"Updates.kt", "ResumableDownload.kt"}:
                self.assertEqual((self.updater / path.name).read_bytes(), path.read_bytes(), path.name)
        result = (self.updater / "Updates.kt").read_text("utf-8")
        if "fun fromBody(" in (original / "ReleaseNotes.kt").read_text("utf-8"):
            self.assertIn("notes = ReleaseNotes.fromBody(version, body)", result)
            self.assertNotIn("fun reinstallSelf(", result)
        else:
            self.assertIn("listOf(ReleaseNotes(version, lines))", result)
            self.assertIn("fun reinstallSelf(", result)
        identity = (self.updater / "ReleaseIdentity.kt").read_text("utf-8")
        self.assertIn("current != setOf(BuildConfig.HALO_CERT)", identity)
        self.assertIn("incoming != current", identity)

    def test_unreviewed_endpoint_aborts_without_patching(self):
        extra = self.updater / "NewFeed.kt"
        extra.write_bytes(b'const val NEW_URL = "https://example.invalid/latest"')
        with self.assertRaisesRegex(ValueError, "updater has changed"):
            updates.patch_updates(self.root, REPO)
        for name in ("Updates.kt", "ResumableDownload.kt"):
            self.assertEqual((self.updater / name).read_bytes(), (SOURCE / updates.UPDATE / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
