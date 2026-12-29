"""Offline tests. HALOTV_SOURCE optionally points at a pristine source tree."""

import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from xml.etree import ElementTree as ET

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

    def test_message_replacements_are_local_and_keep_placeholders(self):
        for lang in updates._LANG:
            with self.subTest(lang=lang):
                sentinel = '<string name="other">Halo TV</string>'
                keys = list(updates._MESSAGES)
                original = "<resources>" + sentinel
                original += "".join(f'<string name="{key}">old</string>' for key in keys)
                prompt = '<string name="halo_update_phone_confirm">Halo TV %1$s %2$s</string>'
                original += prompt
                original += "</resources>"
                out = updates._messages(original, lang)
                self.assertIn(sentinel, out)
                self.assertIn("GitHub", out)
                self.assertIn(prompt, out)
                ET.fromstring(out)
                with self.assertRaises(ValueError):
                    updates._messages(original.replace(">old<", ">%2$s<"), lang)
                with self.assertRaises(ValueError):
                    updates._messages(original.replace(keys[0], "unknown"), lang)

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
        for good in ("5.4", "5.10.7", "5.12.31.4"):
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
        self.ui = self.root / updates.MAIN
        files = [updates.MAIN / "assets/web/halo.js",
                 Path("app/src/test/java/app/orchard/tv/update/UpdateOfferCacheTest.kt")]
        for lang in updates._LANG:
            files.extend(updates.MAIN / "res" / lang / filename
                         for filename in ("strings.xml", "halo_update_media.xml"))
        for relative in files:
            dest = self.root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / relative, dest)

    def test_rewrite_and_detect_repeat(self):
        updates.patch_updates(self.root, REPO)
        result = (self.updater / "Updates.kt").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'https?://[^"]+', result), [f"https://github.com/{REPO}/releases"])
        self.assertIn('MANIFEST_URL = "$RELEASES_PAGE/latest/download/update.json"', result)
        self.assertIn(f'SOURCE_ID = "mitv-v1:{REPO}"', result)
        self.assertIn("parseRelease(readManifest())", result)
        self.assertIn("availableApkUrl == apkLocation(it)", result)
        self.assertIn("release == null || !validOffer(release)", result)
        self.assertIn("code != null && code > BuildConfig.VERSION_CODE", result)
        self.assertIn("follow = ::followRelease", result)
        self.assertIn("BuildConfig.DEBUG && it.isFile", result)
        self.assertIn("sha256(file) != it", result)
        self.assertIn("versionCode(info) != it", result)
        self.assertIn("ReleaseIdentity.error(app, ready)", result)
        for disallowed in ("Null9797/", "independent.json", "halo-tv.pages.dev", "readWebsiteRelease",
                           "readLatestRelease", "mirrorApkUrl", "browser_download_url", "recoverCatching"):
            self.assertNotIn(disallowed, result)
        for unchanged in ("ReleaseIdentity.kt", "ApkSigners.kt", "PhoneUpdate.kt", "LegacyUpdateTls.java"):
            self.assertEqual((SOURCE / updates.UPDATE / unchanged).read_bytes(),
                             (self.updater / unchanged).read_bytes())
        downloader = (self.updater / "ResumableDownload.kt").read_text(encoding="utf-8")
        self.assertLess(downloader.index("c = follow(c)"), downloader.index("c.responseCode"))
        self.assertIn("entityUrl != c.url.toExternalForm()", downloader)
        self.assertIn("retry from byte zero after URL change", downloader)
        self.assertIn("done > maxBytes", downloader)
        for path in ["assets/web/halo.js", *(f"res/{lang}/halo_update_media.xml" for lang in updates._LANG)]:
            self.assertEqual((self.ui / path).read_bytes(), (SOURCE / updates.MAIN / path).read_bytes())
        upstream = (SOURCE / updates.UPDATE / "Updates.kt").read_text("utf-8")
        for marker in ("val buildLabel:", "ClipData.newRawUri"):
            self.assertIn(next(line for line in upstream.splitlines() if marker in line), result)
        with self.assertRaises(ValueError):
            updates.patch_updates(self.root, REPO)

    def test_unknown_translation_stops_all_edits(self):
        last = self.ui / "res/values-kk/strings.xml"
        last.write_bytes(b"<resources/>")
        with self.assertRaisesRegex(ValueError, "Review changed update message"):
            updates.patch_updates(self.root, REPO)
        for original in (SOURCE / updates.UPDATE).iterdir():
            self.assertEqual(original.read_bytes(), (self.updater / original.name).read_bytes())


if __name__ == "__main__":
    unittest.main()
