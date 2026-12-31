"""Adapt a fresh Standard source tree to the TV's HOME package."""
import hashlib
from pathlib import Path
import re
import xml.etree.ElementTree as ET

PACKAGE = "com.ts.launcher"
ORIGINAL = "app.halotv.launcher"
NAMESPACE = "app.orchard.tv"
JAVA = Path("app/src/main/java/app/orchard/tv")
TERMS = "41350ffee128c8bf2b573bdbdf03162740d41a376713506d43dd89a4781a325c"


def check_terms(text):
    # Ignore the release title and build numbers, never the agreement version.
    title = re.search(r"(?m)^第 1\.0 版 · HaloTV 电视桌面 (\d+(?:\.\d+){1,3}(?: [\w·-]{1,30})?) Standard / Guard (\d+、Lite \d+)$", text)
    if not title:
        raise ValueError("Unrecognized license header")
    normalized = text.replace(title[1] + " Standard / Guard " + title[2], "<release> Standard / Guard <codes>", 1)
    normalized = normalized.replace("本次 " + title[1] + "的三款", "本次 <release>的三款", 1)
    if hashlib.sha256(normalized.encode()).hexdigest() != TERMS:
        raise ValueError("Review changed license terms before continuing")


def validate_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", repo) or repo.split("/")[1] in (".", ".."):
        raise ValueError("Expected GitHub owner/repository")
    if repo.lower() == "null9797/halo-tv":
        raise ValueError("Use your independent repository")
    return repo


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Upstream identity fields changed, review the patch")
    return text.replace(old, new)


def validate_source(root):
    check_terms((root / "LICENSE-HaloTV.md").read_text("utf-8"))
    for name in ("LICENSE", "LICENSE-SCOPE.md", "NOTICE.md", "LICENSE-MIT.txt"):
        if not (root / name).read_bytes().strip():
            raise ValueError(f"Missing licensing information in {name}")
    if any((root / name).exists() for name in ("local", "local.properties", ".gradle", "app/build")):
        raise ValueError("Expected a clean release source archive")
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("Symlinks in source tree")
    ns = "{http://schemas.android.com/apk/res/android}"
    manifest = ET.parse(root / "app/src/standard/AndroidManifest.xml")
    main = NAMESPACE + ".MainActivity"
    for activity in manifest.findall("application/activity"):
        if activity.get(ns + "name") != main or activity.get(ns + "exported") != "true":
            continue
        for intent in activity.findall("intent-filter"):
            names = {c.get(ns + "name") for c in intent}
            if {"android.intent.action.MAIN", "android.intent.category.HOME", "android.intent.category.DEFAULT"} <= names:
                return
    raise ValueError("Missing Standard HOME activity")


def patch_gradle(text, version, cert):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("Invalid TV version")
    cert = cert.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", cert):
        raise ValueError("Supply a 64-digit SHA-256 signing certificate fingerprint")
    if re.findall(r'(?m)^\s*namespace\s*=\s*"([^"]+)"', text) != [NAMESPACE]:
        raise ValueError("Unexpected Kotlin namespace")
    if re.findall(r'(?m)^\s*versionName\s*=\s*"([^"]+)"', text) != [version]:
        raise ValueError("TV version differs from the source tag")
    codes = re.findall(r'(?m)^\s*versionCode\s*=\s*(\d+)\s*$', text)
    if len(codes) != 1 or not 0 < int(codes[0]) <= 2100000000:
        raise ValueError("Unexpected versionCode")
    pins = re.findall(r'"HALO_CERT".*?([0-9a-fA-F]{64})', text)
    if len(pins) != 1 or pins[0].lower() == cert:
        raise ValueError("Expected an independent signing identity")
    text = once(text, 'applicationId = "' + ORIGINAL + '"', 'applicationId = "' + PACKAGE + '"')
    return once(text, pins[0], cert), int(codes[0])


def patch_identity(root, version, cert):
    validate_source(root)
    gradle = root / "app/build.gradle.kts"
    patched, code = patch_gradle(gradle.read_text("utf-8"), version, cert)
    changes = {gradle: patched}
    for flavor in ("main", "independent"):
        path = root / f"app/src/{flavor}/res/values/halo_identity.xml"
        changes[path] = once(path.read_text("utf-8"), ">" + ORIGINAL + "<", ">" + PACKAGE + "<")
    for name in ("LocalGuardRegistration", "LocalPermissionLink"):
        path = root / JAVA / f"system/{name}.kt"
        changes[path] = once(path.read_text("utf-8"), f'"{ORIGINAL}"', f'"{PACKAGE}"')
    # 6.0 shares the Standard identity with its task list and local permission
    # protocol. Keep the existing Lite ID independent of the new Standard ID.
    if int(version.split(".")[0]) >= 6:
        cleaner = root / JAVA / "system/BackgroundCleaner.kt"
        changes[cleaner] = once(cleaner.read_text("utf-8"), f'it.name != "{ORIGINAL}"',
                                f'it.name != "{PACKAGE}"')
        wire = root / JAVA / "system/WirelessProtocol.kt"
        protocol = once(wire.read_text("utf-8"), f'const val STANDARD = "{ORIGINAL}"',
                        f'const val STANDARD = "{PACKAGE}"')
        changes[wire] = once(protocol, 'const val LITE = "$STANDARD.lite"',
                             f'const val LITE = "{ORIGINAL}.lite"')
        web = root / "app/src/main/assets/web/halo.js"
        changes[web] = once(web.read_text("utf-8"), f"a.key!=='{ORIGINAL}'", f"a.key!=='{PACKAGE}'")
    for path, content in changes.items():
        path.write_text(content, encoding="utf-8", newline="\n")
    # Do not rewrite the Kotlin package, unrelated strings or Lite identifiers.
    for base in ("main", "independent", "standard", "release", "standardRelease"):
        for path in (root / "app/src" / base).rglob("*"):
            if path.suffix in (".kt", ".java", ".xml") and re.search(
                r'["\x27>]' + re.escape(ORIGINAL) + r'["\x27<]', path.read_text("utf-8")
            ):
                raise ValueError(f"Unadapted application ID in {path.name}")
    return code
