import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest import mock
import zipfile

from scripts import identity, policy, prepare, release, upstream

REPO = "ExampleUser/HaloTV-MiTV"
PIN = "ab" * 32
LINK = "https://github.com/Null9797/halo-tv/issues/242#issuecomment-123"
SOURCE = Path(os.environ.get("HALOTV_SOURCE", Path(__file__).resolve().parents[2] / "upstream"))


class PolicyTest(unittest.TestCase):
    def mode(self, **changes):
        env = dict(GITHUB_REF="refs/heads/main", NEEDED="true", TAG="v5.4-halo",
                   APPROVED_TAGS="v5.4-halo", AUTHORIZATION_URL=LINK, APPROVED_UNTIL="2027-01-01",
                   GITHUB_EVENT_NAME="schedule", ENABLE_PUBLISH="true", NAME_APPROVED="true",
                   ICON_APPROVED="true", CERT=PIN)
        return policy.decide(env | changes, datetime.date(2027, 1, 1))

    def test_publish_requires_all_conditions(self):
        self.assertEqual(self.mode(), "publish")
        self.assertEqual(self.mode(APPROVED_TAGS="*", APPROVED_UNTIL="unlimited"), "publish")
        for key, value in dict(GITHUB_REF="refs/heads/test", NEEDED="false", APPROVED_TAGS="v5.5-halo",
                               APPROVED_UNTIL="", AUTHORIZATION_URL="", GITHUB_EVENT_NAME="pull_request",
                               ENABLE_PUBLISH="false").items():
            with self.subTest(key=key):
                self.assertEqual(self.mode(**{key: value}), "check")

    def test_invalid_or_expired_permission(self):
        for key, value in dict(AUTHORIZATION_URL=LINK.split("#")[0], APPROVED_UNTIL="2026-12-31",
                               CERT="", APPROVED_TAGS="v5.*").items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.mode(**{key: value})

    def test_isolated_rehearsal_never_publishes(self):
        manual = {"GITHUB_EVENT_NAME": "workflow_dispatch"}
        self.assertEqual(self.mode(**manual, APPROVED_TAGS=""), "build")
        self.assertEqual(self.mode(**manual), "build")
        self.assertEqual(self.mode(GITHUB_EVENT_NAME="push", REQUEST_PUBLISH="true"), "check")
        self.assertEqual(self.mode(GITHUB_EVENT_NAME="push", CERT="", AUTHORIZATION_URL=""), "check")
        self.assertEqual(self.mode(**manual, GITHUB_REF="refs/heads/other"), "check")
        self.assertEqual(self.mode(**manual, REQUEST_PUBLISH="true", ENABLE_PUBLISH=""), "check")
        self.assertEqual(self.mode(**manual, REQUEST_PUBLISH="true", AUTHORIZATION_URL=""), "check")
        self.assertEqual(self.mode(**manual, REQUEST_PUBLISH="true"), "publish")

    def test_publishing_with_upstream_name_requires_explicit_permission(self):
        for value in ("", "false"):
            self.assertEqual(self.mode(ICON_APPROVED=value), "check")
            self.assertEqual(self.mode(NAME_APPROVED=value), "check")
            self.assertEqual(self.mode(GITHUB_EVENT_NAME="workflow_dispatch", REQUEST_PUBLISH="true",
                                       NAME_APPROVED=value), "check")

    def test_personal_drafts_are_isolated(self):
        base = dict(GITHUB_REPOSITORY_ID="1514801982", GITHUB_REPOSITORY="EternalSunLhx/HaloTV-MiTV",
                    ENABLE_PUBLISH="", PERSONAL_ENABLED="true")
        self.assertEqual(self.mode(**base), "personal")
        self.assertEqual(self.mode(**base, NEEDED="false"), "personal")  # separate draft inventory
        self.assertEqual(self.mode(**base, GITHUB_REF="refs/heads/other"), "check")
        self.assertEqual(self.mode(**(base | dict(GITHUB_REPOSITORY_ID="100"))), "check")
        self.assertEqual(self.mode(**base, GITHUB_EVENT_NAME="push"), "check")
        self.assertEqual(self.mode(**(base | dict(ENABLE_PUBLISH="true"))), "publish")
        manual = dict(base, GITHUB_EVENT_NAME="workflow_dispatch", REQUEST_PERSONAL="true")
        self.assertEqual(self.mode(**manual), "personal")
        with self.assertRaises(ValueError):
            self.mode(**manual, REQUEST_PUBLISH="true")


class IdentityTest(unittest.TestCase):
    config = ('namespace = "app.orchard.tv"\napplicationId = "app.halotv.launcher"\n'
              'versionCode = 443\nversionName = "5.4"\n"HALO_CERT", "' + "cd" * 32 + '"')

    def test_keeps_namespace_and_code(self):
        patched, code = identity.patch_gradle(self.config, "5.4", PIN)
        self.assertIn('namespace = "app.orchard.tv"', patched)
        self.assertIn('applicationId = "com.ts.launcher"', patched)
        self.assertIn(PIN, patched)
        self.assertEqual(code, 443)

    def test_reject_drift_or_bad_signer(self):
        for config in (self.config * 2, self.config.replace("5.4", "5.5"),
                       self.config.replace("443", "0"), self.config.replace("app.orchard.tv", "x")):
            with self.assertRaises(ValueError):
                identity.patch_gradle(config, "5.4", PIN)
        for cert in ("", "cd" * 32, "tt" * 32):
            with self.assertRaises(ValueError):
                identity.patch_gradle(self.config, "5.4", cert)


class ReleaseTest(unittest.TestCase):
    @mock.patch.object(upstream, "download")
    @mock.patch.object(upstream, "releases")
    def test_rollback_and_draft(self, releases, download):
        prior = {"tag_name": "v5.4-halo", "published_at": "2027-01-01", "draft": False}
        releases.return_value = [prior]
        download.return_value = json.dumps({
            "schema": 1, "version": "5.4",
            "packages": {"standard": {"packageId": identity.PACKAGE, "versionCode": 443, "certSha256": PIN}}
        }).encode()
        release.check_previous(REPO, "5.10", 444, PIN)
        for v, code, pin in (("5.4", 444, PIN), ("5.3", 444, PIN), ("5.5", 443, PIN), ("5.5", 444, "ca"*32)):
            with self.assertRaises(ValueError):
                release.check_previous(REPO, v, code, pin)
        releases.return_value = [dict(prior, draft=True)]
        with self.assertRaises(ValueError):
            release.check_previous(REPO, "5.4", 444, PIN)

    def test_artifacts_match_tv_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "tree"
            (src / "app").mkdir(parents=True)
            (src / "app/build.gradle.kts").write_bytes(b"stub")
            (src / "LICENSE-HaloTV.md").write_bytes(b"fixture")
            bundle = folder / "HaloTV-MiTV-5.4-source.zip"
            apk = folder / "MiTV-5.4-standard.apk"
            apk.write_bytes(b"synthetic unit test fixture")
            prepare.save_source(src, bundle, REPO, "5.4", PIN, 443)
            release.write_assets(folder, REPO, "5.4", 443, PIN, LINK)
            feed = json.loads((folder / "update.json").read_text("utf-8"))
            self.assertEqual((feed["schema"], feed["version"]), (1, "5.4"))
            package = feed["packages"]["standard"]
            self.assertEqual(package["github"], f"https://github.com/{REPO}/releases/download/v5.4-halo/{apk.name}")
            self.assertEqual(package["versionCode"], 443)
            self.assertEqual(package["packageId"], "com.ts.launcher")
            self.assertEqual(package["sha256"], hashlib.sha256(apk.read_bytes()).hexdigest())
            hashes = (folder / "SHA256SUMS.txt").read_bytes()
            for path in (apk, bundle, folder / "update.json"):
                self.assertEqual(upstream.checksum(hashes, path.name), release.sha256(path))
            self.assertIn(f"https://github.com/{REPO}/releases/download/v5.4-halo/{bundle.name}",
                          (folder / "notes.md").read_text("utf-8"))


@unittest.skipUnless((SOURCE / "app/build.gradle.kts").exists(), "Set HALOTV_SOURCE for integration")
class RealSourceTest(unittest.TestCase):
    def test_license_header_tolerates_new_build_but_not_changed_terms(self):
        terms = (SOURCE / "LICENSE-HaloTV.md").read_text("utf-8")
        identity.check_terms(terms.replace("5.4 元旦特别版", "5.5").replace("443、Lite 279", "451、Lite 282"))
        with self.assertRaises(ValueError):
            identity.check_terms(terms + "\nchanged terms")

    def test_build_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "patched"
            shutil.copytree(SOURCE, target)
            version = re.search(r'versionName = "([0-9.]+)"', (target / "app/build.gradle.kts").read_text("utf-8"))[1]
            bundle = Path(tmp) / "test.zip"
            code = prepare.prepare(target, REPO, version, PIN, bundle)
            self.assertGreater(code, 0)
            def files(root):
                return {p.relative_to(root) for p in (root / "app/src").rglob("*") if p.is_file()}

            # No resource overlays or extra files. Allow only the exact identity
            # substitutions and the updater integration below.
            original = files(SOURCE)
            self.assertEqual(files(target), original)
            package_refs = {
                Path("app/src/main/res/values/halo_identity.xml"),
                Path("app/src/independent/res/values/halo_identity.xml"),
                identity.JAVA / "system/LocalGuardRegistration.kt",
                identity.JAVA / "system/LocalPermissionLink.kt",
            }
            wire = identity.JAVA / "system/WirelessProtocol.kt"
            if wire in original:
                package_refs.update({wire, identity.JAVA / "system/BackgroundCleaner.kt",
                                     Path("app/src/main/assets/web/halo.js")})
            updates = {
                identity.JAVA / "update/Updates.kt",
                identity.JAVA / "update/ResumableDownload.kt",
                Path("app/src/test/java/app/orchard/tv/update/UpdateOfferCacheTest.kt"),
            }
            changed = {p for p in original if (SOURCE / p).read_bytes() != (target / p).read_bytes()}
            self.assertEqual(changed, package_refs | updates)
            for path in package_refs:
                expected = (SOURCE / path).read_bytes().replace(
                    b'"app.halotv.launcher"', b'"com.ts.launcher"').replace(
                    b'>app.halotv.launcher<', b'>com.ts.launcher<').replace(
                    b"'app.halotv.launcher'", b"'com.ts.launcher'")
                if path == wire:
                    expected = expected.replace(b'"$STANDARD.lite"', b'"app.halotv.launcher.lite"')
                    self.assertIn(b'const val LITE = "app.halotv.launcher.lite"', expected)
                self.assertEqual((target / path).read_bytes(), expected)
            with zipfile.ZipFile(bundle) as z:
                root = f"HaloTV-MiTV-{version}"
                self.assertEqual({item.split("/")[0] for item in z.namelist()}, {root})
                base = f"{root}/android"
                self.assertIn(PIN, z.read(f"{base}/app/build.gradle.kts").decode())
                self.assertIn(REPO, z.read(f"{base}/{identity.JAVA.as_posix()}/update/Updates.kt").decode())
                self.assertNotIn(f"{root}/automation/scripts/branding.py", z.namelist())
                for path in ("LICENSE-HaloTV.md", "NOTICE.md"):
                    self.assertEqual(z.read(f"{base}/{path}"), (SOURCE / path).read_bytes())
            for flavor in ("independent", "main"):
                self.assertIn(identity.PACKAGE, (target / f"app/src/{flavor}/res/values/halo_identity.xml").read_text("utf-8"))
            for name in ("LocalGuardRegistration", "LocalPermissionLink"):
                text = (target / identity.JAVA / f"system/{name}.kt").read_text("utf-8")
                self.assertIn(identity.PACKAGE, text)
                self.assertIn("app.halotv.launcher.lite", text)
