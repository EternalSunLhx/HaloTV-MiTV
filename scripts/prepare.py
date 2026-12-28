"""Prepare a clean tree, then optionally archive the exact pre-Gradle sources."""
import argparse
import hashlib
import os
from pathlib import Path
import zipfile

if __package__:
    from . import branding, identity, patch_updates
else:
    import branding
    import identity
    import patch_updates


def save_source(root, bundle, repo, version, cert, code):
    project = Path(__file__).resolve().parents[1]
    if bundle.resolve().is_relative_to(root.resolve()):
        raise ValueError("Choose an output location outside the source tree")
    base = f"MiTV-{version}"
    instructions = f"""# HaloTV {version} · 小米电视标准版

**第三方修改版，非 HaloTV 官方发行**

[维护者及构建记录](https://github.com/{repo}) · [上游](https://github.com/Null9797/halo-tv/releases/tag/v{version}-halo)

android 目录包含应用补丁后的完整源码和上游声明。automation 目录包含对应脚本和工作流。
本版使用 Standard、包名 {identity.PACKAGE}、版本号 {code}，保留上游应用名称，调整了账号类型、守护匹配、图标和更新通道。
签名证书 SHA-256 为 {cert.lower()}。仅分发公钥指纹。

使用 JDK 17、Android SDK 36 和 Build Tools 36.0.0，在 android 目录执行
`bash gradlew --no-daemon -PunsignedCheck=true :app:assembleStandardRelease`。
自签前请在 app/build.gradle.kts 将 HALO_CERT 中的上述指纹替换为自己证书的 SHA-256 小写十六进制。
用 apksigner 签署 app/build/outputs/apk/standard/release/ 里的未签名 APK。
自签版不能接收本仓库的签名更新。自用、许可范围和重新构建细节见 automation/README.md 及 android/LICENSE-SCOPE.md。
"""
    with zipfile.ZipFile(bundle, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{base}/BUILD.md", instructions.encode("utf-8"))
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if p.is_symlink() or p.suffix.lower() in {".jks", ".keystore", ".p12", ".apk", ".aab"}:
                raise ValueError(f"Unexpected file in upstream sources: {p.name}")
            archive.write(p, f"{base}/android/{p.relative_to(root).as_posix()}")
        files = [project / name for name in ("README.md", "LICENSE", ".github/workflows/launcher.yml")]
        for folder in ("tests", "scripts"):
            files.extend(sorted((project / folder).glob("*.py")))
        for path in files:
            archive.write(path, f"{base}/automation/{path.relative_to(project).as_posix()}")


def prepare(root, repo, version, cert, bundle=None):
    identity.validate_repo(repo)
    code = identity.patch_identity(root, version, cert)
    patch_updates.patch_updates(root, repo)
    branding.patch_branding(root)
    if bundle:
        save_source(root, bundle, repo, version, cert, code)
    return code


def tree_digest(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--cert", required=True, help="SHA-256 of the public signing certificate, no colons")
    p.add_argument("--bundle", type=Path)
    args = p.parse_args()
    build = prepare(args.source, args.repo, args.version, args.cert, args.bundle)
    tree = tree_digest(args.source)
    result = f"code={build}\ntree={tree}\n"
    print(result, end="")
    if output := os.getenv("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as out:
            out.write(result)
