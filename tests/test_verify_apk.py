"""Offline checks using synthetic APK containers and Android SDK tool output."""

import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

from scripts import verify_apk as verify


BADGING = """package: name='com.ts.launcher' versionCode='443' versionName='5.4' compileSdkVersion='36'
minSdkVersion:'21'
targetSdkVersion:'34'
"""
TREE = """N: android=http://schemas.android.com/apk/res/android (line=2)
  E: manifest (line=2)
    A: package="com.ts.launcher"
      E: application (line=7)
          E: meta-data (line=8)
            A: android:name(0x01010003)="app.halotv.update.variant"
            A: android:value(0x01010024)="standard" (Raw: "standard")
          E: activity (line=10)
            A: android:name(0x01010003)="app.orchard.tv.MainActivity"
            A: android:exported(0x01010010)=true
              E: intent-filter (line=11)
                  E: action (line=12)
                    A: android:name(0x01010003)="android.intent.action.MAIN"
                  E: category (line=13)
                    A: android:name(0x01010003)="android.intent.category.HOME"
                  E: category (line=14)
                    A: android:name(0x01010003)="android.intent.category.DEFAULT"
"""
CERT = "ab17" * 16
REPORT = f"""Verifies
Verified using v2 scheme (APK Signature Scheme v2): true
Number of signers: 1
Signer #1 certificate DN: CN=Example
Signer #1 certificate SHA-256 digest: {CERT}
Signer #1 public key SHA-256 digest: {"0" * 64}
"""


class ApkTests(unittest.TestCase):
    def test_check_compiled_endpoint_and_cert_across_dex_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.apk"
            with zipfile.ZipFile(path, "w") as apk:
                apk.writestr("classes.dex", b"https://github.com/test/tv/releases/latest/download/update.json")
                apk.writestr("classes2.dex", CERT.encode())
                apk.writestr("assets/misc", b"https://github.com/test/other/releases/latest/download/update.json")
            verify.check_compiled_updater(path, "test/tv", CERT)
            with self.assertRaisesRegex(ValueError, "endpoint"):
                verify.check_compiled_updater(path, "test/other", CERT)
            with self.assertRaisesRegex(ValueError, "pin"):
                verify.check_compiled_updater(path, "test/tv", "f" * 64)

    def test_identity_and_android_9(self):
        verify.check_badging(BADGING, 443, "5.4")
        verify.check_badging(BADGING.replace("minSdkVersion", "sdkVersion"), 443, "5.4")
        for invalid in (
            BADGING.replace("com.ts.launcher", "app.halotv.launcher"),
            BADGING.replace("443", "444"), BADGING.replace("5.4", "5.41"),
            BADGING.replace("21", "29"), BADGING.replace("minSdkVersion", "unrecognized"),
            BADGING + "maxSdkVersion:'27'\n", BADGING + "application-debuggable\n",
            BADGING + BADGING,
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                verify.check_badging(invalid, 443, "5.4")

    def test_xmltree_formats(self):
        verify.check_manifest(TREE.replace("A: android:", f"A: {verify.ANDROID_NS}:"))
        verify.check_manifest(TREE.replace("=true", "=(type 0x12)0xffffffff"))

    def test_reject_wrong_variant_component_and_filter(self):
        for before, after in (
            ('="standard"', '="guard"'),
            ("app.orchard.tv.MainActivity", ".MainActivity"),
            ("E: activity ", "E: activity-alias "),
            ("=true", "=false"), ("=true", "=true\n            A: android:enabled=false"),
            ("action.MAIN", "action.VIEW"), ("category.DEFAULT", "category.LAUNCHER"),
            ("category.HOME", "category.HOME.CC"),
            ("                  E: category (line=14)",
             "              E: intent-filter\n                  E: category (line=14)"),
            ("E: application (line=7)", "E: application\n        A: android:debuggable=true"),
            ("E: application (line=7)", "E: application\n        A: android:testOnly=true"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                verify.check_manifest(TREE.replace(before, after))

    def test_reject_wrong_or_multiple_signers(self):
        verify.check_signature(REPORT, CERT.upper())
        for invalid in (
            REPORT.replace(CERT, "1" * 64),
            REPORT.replace("Verifies", "DOES NOT VERIFY"),
            REPORT.replace("Example", "Android Debug, O=Android"),
            REPORT.replace("signers: 1", "signers: 2"),
            REPORT + f"Signer #2 certificate SHA-256 digest: {CERT}\n",
        ):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                verify.check_signature(invalid, CERT)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.apk = Path(tmp.name) / "test.apk"
        self.args = [str(self.apk), "--code", "443", "--version", "5.4"]
        with zipfile.ZipFile(self.apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"example")

    def test_unsigned_rejects_jar_and_signing_block(self):
        for name, data in (("META-INF/TEST.RSA", b"x"), ("classes.dex", b"APK Sig Block 42")):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.apk, "w") as archive:
                    archive.writestr(name, data)
                with self.assertRaises(ValueError):
                    verify.check_unsigned(self.apk)

    def test_unsigned_and_signed_cli(self):
        with mock.patch.object(verify, "run_tool", side_effect=[BADGING, TREE]) as tool:
            with contextlib.redirect_stdout(io.StringIO()):
                verify.main([*self.args, "--unsigned"])
            self.assertEqual(tool.call_count, 2)
        with mock.patch.object(verify, "run_tool", side_effect=[BADGING, TREE, REPORT]) as tool:
            with contextlib.redirect_stdout(io.StringIO()):
                verify.main([*self.args, "--cert", CERT])
            self.assertEqual(tool.call_args.args[:4], ("apksigner", "verify", "--verbose", "--print-certs"))

    def test_cli_fails_closed(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for extra in ([], ["--cert", "0"], ["--cert", "x" * 64]):
                with self.assertRaises(SystemExit) as error:
                    verify.main([*self.args, *extra])
                self.assertEqual(error.exception.code, 2)
            failure = subprocess.CalledProcessError(1, ["apksigner"])
            with mock.patch.object(verify, "run_tool", side_effect=[BADGING, TREE, failure]):
                with self.assertRaises(SystemExit) as error:
                    verify.main([*self.args, "--cert", CERT])
                self.assertEqual(error.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
