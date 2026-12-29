"""Check the built MiTV Standard APK before signing and again before release."""

import argparse
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

PACKAGE = "com.ts.launcher"
ACTIVITY = "app.orchard.tv.MainActivity"
ANDROID_9 = 28
ANDROID_NS = "http://schemas.android.com/apk/res/android"


def run_tool(name: str, *args: str) -> str:
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    binary = Path(sdk) / "build-tools" / "36.0.0" / name if sdk else None
    if not binary or not binary.is_file():
        binary = shutil.which(name)
    if not binary:
        raise FileNotFoundError(f"Missing {name} in Android Build Tools 36.0.0 or PATH")
    return subprocess.run(
        [binary, *args], check=True, stdout=subprocess.PIPE,
        encoding="utf-8", timeout=120,
    ).stdout


def check_badging(output: str, code: int, version: str) -> None:
    packages = re.findall(r"^package: (.*)$", output, re.MULTILINE)
    if len(packages) != 1 or code <= 0 or not version:
        raise ValueError("Missing or ambiguous package information")
    for key, value in (("name", PACKAGE), ("versionCode", str(code)), ("versionName", version)):
        if re.findall(rf"(?:^|\s){key}='([^']*)'", packages[0]) != [value]:
            raise ValueError(f"Unexpected {key}, expected {value}")
    if " split=" in packages[0] or "application-debuggable" in output.splitlines():
        raise ValueError("Split and debuggable APKs are not release builds")

    # The minimum SDK field changed from sdkVersion to minSdkVersion in AAPT2.
    minimum = re.findall(r"^(?:minSdkVersion|sdkVersion):'([^']*)'$", output, re.MULTILINE)
    maximum = re.findall(r"^maxSdkVersion:'([^']*)'$", output, re.MULTILINE)
    if len(minimum) != 1 or not 0 < int(minimum[0]) <= ANDROID_9:
        raise ValueError("Missing minSdkVersion or Android 9 excluded")
    if maximum and (len(maximum) != 1 or int(maximum[0]) < ANDROID_9):
        raise ValueError("maxSdkVersion excludes Android 9")


def parse_tree(output: str) -> ET.Element:
    """Reconstruct the element hierarchy from AAPT2's indented xmltree dump."""
    root = ET.Element("document")
    stack = [(-1, root)]
    attr = re.compile(rf"A: (?:android|{re.escape(ANDROID_NS)}):(\w+)(?:\(0x[\da-fA-F]+\))?=(.*)")
    for line in output.splitlines():
        text = line.lstrip()
        level = len(line) - len(text)
        if text.startswith("E: "):
            while stack[-1][0] >= level:
                stack.pop()
            element = ET.SubElement(stack[-1][1], text.split()[1])
            stack.append((level, element))
        elif match := attr.fullmatch(text):
            key, raw = match.groups()
            element = stack[-1][1]
            if key in element.attrib or level <= stack[-1][0]:
                raise ValueError(f"Invalid manifest attribute {key}")
            value = raw.partition(" (Raw: ")[0]
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            element.set(key, value)
    if len(root) != 1 or root[0].tag != "manifest" or len(root[0].findall("application")) != 1:
        raise ValueError("Missing or ambiguous manifest application")
    return root[0]


def check_manifest(output: str) -> None:
    manifest = parse_tree(output)
    app = manifest.find("application")
    yes = {"true", "(type 0x12)0xffffffff"}
    no = {"false", "(type 0x12)0x0"}
    if any(app.get(key, "false") not in no for key in ("debuggable", "testOnly")):
        raise ValueError("Debuggable or test-only application")
    variants = [m.get("value") for m in app.findall("meta-data")
                if m.get("name") == "app.halotv.update.variant"]
    if variants != ["standard"]:
        raise ValueError("Missing or incorrect Standard variant marker")

    homes = []
    for activity in app.findall("activity") + app.findall("activity-alias"):
        for intent in activity.findall("intent-filter"):
            categories = {node.get("name") for node in intent.findall("category")}
            if "android.intent.category.HOME" in categories:
                homes.append((activity, intent, categories))
    if len(homes) != 1:
        raise ValueError("Expected exactly one HOME filter")
    activity, intent, categories = homes[0]
    if (activity.tag != "activity" or activity.get("name") != ACTIVITY
            or activity.get("exported") not in yes
            or any(node.get("enabled", "true") not in yes for node in (app, activity))):
        raise ValueError(f"Expected enabled and exported HOME activity {ACTIVITY}")
    if ("android.intent.action.MAIN" not in {a.get("name") for a in intent.findall("action")}
            or "android.intent.category.DEFAULT" not in categories or intent.findall("data")):
        raise ValueError("HOME must share an unrestricted filter with MAIN and DEFAULT")


def check_unsigned(apk: Path) -> None:
    # A failed apksigner invocation alone cannot distinguish unsigned from broken.
    with apk.open("rb") as stream, zipfile.ZipFile(stream) as archive:
        if any(re.fullmatch(r"META-INF/(?:.*\.(?:SF|RSA|DSA|EC)|SIG-.*)", name, re.I)
               for name in archive.namelist()):
            raise ValueError("Found JAR signature in unsigned input")
        # APK Signature Scheme v2/v3 block ends immediately before the central directory.
        stream.seek(archive.start_dir - 16)
        if stream.read(16) == b"APK Sig Block 42":
            raise ValueError("Found APK signing block in unsigned input")


def check_signature(output: str, cert: str) -> None:
    lines = output.splitlines()
    if "Verifies" not in lines or "Number of signers: 1" not in lines:
        raise ValueError("Expected one verified APK signer")
    digests = re.findall(r"^Signer #(\d+) certificate SHA-256 digest: (\S+)$", output, re.M)
    if [(n, digest.lower()) for n, digest in digests] != [("1", cert.lower())]:
        raise ValueError("Unexpected signer certificate SHA-256")
    if re.search(r"^Signer #1 certificate DN: .*CN=Android Debug(?:,|$)", output, re.M | re.I):
        raise ValueError("Android debug signing certificate")


def check_compiled_updater(apk, repo, cert):
    """Confirm the release compiler kept the requested feed and certificate pin."""
    required = {
        "update endpoint": f"https://github.com/{repo}/releases/latest/download/update.json".encode(),
        "certificate pin": cert.lower().encode(),
    }
    with zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            if not re.fullmatch(r"classes[0-9]*\.dex", name):
                continue
            dex = archive.read(name)
            required = {k: v for k, v in required.items() if v not in dex}
            if not required:
                return
    raise ValueError("Missing compiled " + " and ".join(required))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--code", type=int, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--cert", help="Expected signing certificate SHA-256 in hex")
    parser.add_argument("--repo", help="Check the compiled update endpoint and signer pin")
    parser.add_argument("--unsigned", action="store_true", help="Require an unsigned input APK")
    args = parser.parse_args(argv)
    if not args.unsigned and not re.fullmatch(r"[a-fA-F0-9]{64}", args.cert or ""):
        parser.error("Signed verification requires --cert with 64 hexadecimal digits")
    try:
        apk = args.apk.resolve(strict=True)
        if args.unsigned:
            check_unsigned(apk)
        check_badging(run_tool("aapt2", "dump", "badging", str(apk)), args.code, args.version)
        check_manifest(run_tool("aapt2", "dump", "xmltree", str(apk), "--file", "AndroidManifest.xml"))
        if not args.unsigned:
            check_signature(run_tool("apksigner", "verify", "--verbose", "--print-certs", str(apk)),
                            args.cert)
            if args.repo:
                check_compiled_updater(apk, args.repo, args.cert)
                print(f"Verified compiled update endpoint for {args.repo} and signer pin")
    except (ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"APK verification failed: {exc}\n")
    status = "unsigned input" if args.unsigned else "signed release"
    print(f"Verified {status}: {PACKAGE}/{ACTIVITY} Standard {args.version} ({args.code})")


if __name__ == "__main__":
    main()
