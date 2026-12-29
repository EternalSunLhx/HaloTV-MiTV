"""Select an official HaloTV release and unpack a verified TV source archive."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
from urllib.parse import urlsplit
import zipfile


UPSTREAM = "Null9797/halo-tv"
TAG = re.compile(r"v([0-9]+(?:\.[0-9]+){1,3})-halo")
CHECKSUMS = "SHA256SUMS.txt"
MAX_ARCHIVE = 64 << 20
MAX_UNPACKED = 256 << 20
MAX_FILES = 10_000
REQUIRED = ("settings.gradle.kts", "app/build.gradle.kts")


def version(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError("Expected a TV release tag, e.g. v5.4-halo")
    return match[1]


def filename(tag):
    return f"HaloTV-{version(tag)}-source.zip"


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in {
            "github.com", "release-assets.githubusercontent.com",
            "objects.githubusercontent.com", "github-releases.githubusercontent.com",
        }:
            raise ValueError("Unexpected redirect from GitHub")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_limited(stream, limit):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Input exceeds {limit} bytes")
    return data


def download(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "mitv-release-check"})
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if token and urlsplit(url).netloc == "api.github.com":
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.build_opener(GitHubRedirect()).open(req, timeout=45) as response:
        return read_limited(response, limit)


def releases(repo):
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", repo)
            or repo.split("/")[1] in {".", ".."}):
        raise ValueError("Expected OWNER/REPO")
    for page in range(1, 21):
        url = f"https://api.github.com/repos/{repo}/releases?per_page=50&page={page}"
        batch = json.loads(download(url, 8 << 20))
        if not isinstance(batch, list):
            raise ValueError("Invalid GitHub releases response")
        yield from batch
        if len(batch) < 50:
            return
    raise ValueError("Release history exceeds the pagination limit")


def official(release):
    return (not release.get("draft") and not release.get("prerelease")
            and bool(release.get("published_at"))
            and TAG.fullmatch(release.get("tag_name") or "") is not None)


def assets(release):
    return {a["name"]: a for a in release.get("assets", []) if a.get("state", "uploaded") == "uploaded"}


def select_release(upstream, downstream, tag=None, personal=False):
    # GitHub returns published_at in UTC ISO-8601. Creation order may differ.
    done = set()
    incomplete = set()
    for release in downstream:
        if official(release) and "update.json" in assets(release):
            done.add(release["tag_name"])
        elif personal and release.get("draft"):
            # The authenticated caller can see its own drafts. Never count them
            # as public releases or pass their private tag to the source fetcher.
            name = release.get("tag_name") or ""
            if not name.startswith("personal-"):
                continue
            original = name.removeprefix("personal-")
            if not TAG.fullmatch(original):
                continue
            # Older personal drafts used the OTA filename. Count either exact name.
            legacy = f"MiTV-{version(original)}-standard.apk"
            uploaded = assets(release)
            if CHECKSUMS in uploaded and (f"HaloTV-{legacy}" in uploaded or legacy in uploaded):
                done.add(original)
            else:
                incomplete.add(original)
    candidates = sorted(
        (r["published_at"], r["tag_name"]) for r in upstream
        if official(r) and {filename(r["tag_name"]), CHECKSUMS} <= assets(r).keys()
    )
    if not candidates:
        raise ValueError("No stable TV release with source archive and checksums found")
    if tag:
        version(tag)
        if tag not in {name for _, name in candidates}:
            raise ValueError(f"Official TV release not found: {tag}")
    else:
        # Bootstrap from the newest release; thereafter advance one release per run.
        previous = max((r for r in candidates if r[1] in done), default=None)
        tag = candidates[-1][1]
        if previous:
            tag = next((name for date, name in candidates if (date, name) > previous), tag)
    if tag in incomplete:
        raise ValueError(f"Incomplete personal draft personal-{tag}: review the APK and checksums before retrying")
    return tag, tag not in done


def discover(repo, tag, personal=False):
    selected, needed = select_release(releases(UPSTREAM), releases(repo), tag, personal=personal)
    lines = f"tag={selected}\nversion={version(selected)}\nneeded={str(needed).lower()}\n"
    print(lines, end="")
    if output := os.getenv("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8", newline="\n") as out:
            out.write(lines)


def checksum(manifest, name):
    matches = []
    for line in manifest.decode("utf-8-sig").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?(.+)", line)
        if match and match[2] == name:
            matches.append(match[1].lower())
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one checksum for {name}")
    return matches[0]


def release_files(tag, archive, checksums):
    name = filename(tag)
    if bool(archive) != bool(checksums):
        raise ValueError("Supply both --archive and --checksums for offline use")
    if archive:
        with checksums.open("rb") as f:
            manifest = read_limited(f, 1 << 20)
        with archive.open("rb") as f:
            data = read_limited(f, MAX_ARCHIVE)
    else:
        url = f"https://api.github.com/repos/{UPSTREAM}/releases/tags/{tag}"
        release = json.loads(download(url, 1 << 20))
        if release.get("tag_name") != tag or not official(release):
            raise ValueError("Not a published, stable TV release")
        files = assets(release)
        if not {CHECKSUMS, name} <= files.keys():
            raise ValueError("Missing the source archive or its checksum manifest")
        base = f"https://github.com/{UPSTREAM}/releases/download/{tag}/"
        manifest = download(base + CHECKSUMS, 1 << 20)
        data = download(base + name, MAX_ARCHIVE)
        for key, content in ((CHECKSUMS, manifest), (name, data)):
            digest = files[key].get("digest")
            if digest and digest != "sha256:" + hashlib.sha256(content).hexdigest():
                raise ValueError(f"GitHub digest mismatch for {key}")
    expected = checksum(manifest, name)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return data


def checked_entries(z):
    entries = z.infolist()
    if len(entries) > MAX_FILES or sum(i.file_size for i in entries) > MAX_UNPACKED:
        raise ValueError("Source archive exceeds extraction limits")
    seen = set()
    for info in entries:
        name = info.orig_filename.removesuffix("/")
        parts = name.split("/")
        if (re.search(r'[\x00-\x1f<>:"\\|?*]', name)
                or any(not p or p.endswith((".", " ")) or p.lower() == ".git"
                       or re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", p, re.I)
                       for p in parts)):
            raise ValueError(f"Unsafe ZIP member: {name!r}")
        kind = stat.S_IFMT(info.external_attr >> 16)
        if (kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
                or info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError(f"Unsupported ZIP member: {name!r}")
        if name.casefold() in seen:
            raise ValueError(f"Duplicate ZIP member: {name!r}")
        seen.add(name.casefold())
    return entries


def unpack(data, dest):
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        raise ValueError("Destination must be absent or an empty directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "source"
        root.mkdir()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in checked_entries(z):
                path = root / info.filename
                if info.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as source, path.open("xb") as output:
                    shutil.copyfileobj(source, output)
                if info.external_attr >> 16 & 0o111:
                    path.chmod(0o755)
        children = list(root.iterdir())
        if len(children) == 1 and children[0].is_dir():
            root = children[0]
        if not all((root / rel).is_file() for rel in REQUIRED):
            raise ValueError("Expected a complete HaloTV Android source project")
        if dest.exists():
            dest.rmdir()  # Windows cannot rename a directory onto an existing directory.
        root.rename(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    find = commands.add_parser("discover")
    find.add_argument("--repo", required=True)
    find.add_argument("--tag")
    find.add_argument("--personal", action="store_true", help="Count completed personal drafts as built")
    fetch = commands.add_parser("fetch")
    fetch.add_argument("--tag", required=True)
    fetch.add_argument("--dest", required=True, type=Path)
    fetch.add_argument("--archive", type=Path)
    fetch.add_argument("--checksums", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "discover":
            discover(args.repo, args.tag, personal=args.personal)
        else:
            data = release_files(args.tag, args.archive, args.checksums)
            unpack(data, args.dest)
            print(f"Verified {filename(args.tag)} sha256={hashlib.sha256(data).hexdigest()}")
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        sys.exit(f"upstream: {error}")


if __name__ == "__main__":
    main()
