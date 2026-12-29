"""Create the public release assets after independent APK verification."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

if __package__:
    from . import identity, upstream
else:
    import identity
    import upstream


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parts(version):
    return tuple(map(int, version.split("."))) + (0,) * (3 - version.count("."))


def check_previous(repo, version, code, cert):
    history = list(upstream.releases(repo))
    if any(r["tag_name"] == f"v{version}-halo" for r in history):
        raise ValueError("Release or draft already exists, refusing to replace it")
    stable = [r for r in history if upstream.official(r)]
    if not stable:
        return
    prior = max(stable, key=lambda r: parts(upstream.version(r["tag_name"])))
    tag = prior["tag_name"]
    if parts(version) <= parts(upstream.version(tag)):
        raise ValueError("Refusing to publish an earlier or equal TV version")
    old = json.loads(upstream.download(
        f"https://github.com/{repo}/releases/download/{tag}/update.json", 512 * 1024))
    package = old["packages"]["standard"]
    if (old["schema"] != 1 or old["version"] != upstream.version(tag)
            or package["packageId"] != identity.PACKAGE or package["certSha256"] != cert
            or type(package["versionCode"]) is not int or package["versionCode"] >= code):
        raise ValueError("Refusing a downgrade, inconsistent manifest or signer change")


def write_assets(folder, repo, version, code, cert, authorization):
    identity.validate_repo(repo)
    tag = f"v{version}-halo"
    upstream.version(tag)
    if not re.fullmatch(r"[a-f0-9]{64}", cert) or not 0 < code <= 2100000000:
        raise ValueError("Invalid certificate fingerprint or versionCode")
    url = f"https://github.com/{repo}/releases/download/{tag}"
    apk = folder / f"MiTV-{version}-standard.apk"
    source_root = f"HaloTV-MiTV-{version}"
    source = folder / f"{source_root}-source.zip"
    if not 0 < apk.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("APK outside of the TV updater's size bounds")
    with zipfile.ZipFile(source) as archive:
        for item in ("BUILD.md", "android/LICENSE-HaloTV.md", "android/app/build.gradle.kts",
                     "automation/scripts/prepare.py", "automation/.github/workflows/launcher.yml"):
            archive.getinfo(f"{source_root}/{item}")
        if archive.testzip() is not None:
            raise ValueError("Damaged source archive")
    notice = "第三方修改版，非 HaloTV 官方发行"
    info = {
        "schema": 1, "version": version,
        "notes": f"HaloTV {version} · 小米电视标准版\n{notice}\n更新内容见 GitHub 发布页。",
        "packages": {"standard": {
            "packageId": identity.PACKAGE, "versionCode": code,
            "github": f"{url}/{apk.name}", "sha256": sha256(apk), "certSha256": cert,
        }},
    }
    update = folder / "update.json"
    update.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (folder / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(p)}  {p.name}\n" for p in (apk, source, update)),
        encoding="utf-8", newline="\n")
    owner = repo.split("/")[0]
    notes = f"""**{notice}**

[完整对应源码、修改及构建说明]({url}/{source.name}) · [上游变更](https://github.com/{upstream.UPSTREAM}/releases/tag/{tag}) · [授权范围]({authorization})

由 [{owner}](https://github.com/{owner}) 独立维护。[问题反馈](https://github.com/{repo}/issues)

标准版 {version}（{code}），包名 {identity.PACKAGE}。保留上游名称、图标、界面和文案，仅调整包名及其引用、更新地址和对应校验。使用独立签名。
签名证书 SHA-256 为 {cert}。可下载 SHA256SUMS.txt 核对文件。
免费、非商业分发。原作署名、许可和第三方声明见完整源码包。GitHub 自动生成的源码压缩包仅含构建工程。

**安装前**请保留原厂桌面。若已安装 Aerial-MiTV 等同包名应用，独立签名无法覆盖安装。先备份并恢复原厂 HOME，再按[安装与恢复说明](https://github.com/{repo}/blob/{tag}/README.md)操作。不同固件的默认桌面行为可能不同。
"""
    (folder / "notes.md").write_text(notes, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--code", required=True, type=int)
    parser.add_argument("--cert", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--authorization")
    mode.add_argument("--rehearse", action="store_true", help="Check files locally without publishing")
    args = parser.parse_args()
    identity.validate_repo(args.repo)
    upstream.version(f"v{args.version}-halo")
    if not args.rehearse:
        check_previous(args.repo, args.version, args.code, args.cert.lower())
    write_assets(args.folder, args.repo, args.version, args.code, args.cert.lower(), args.authorization or "#test-only")
    if args.rehearse:
        (args.folder / "notes.md").write_text("Temporary verification only. Do not publish.\n", encoding="utf-8")
