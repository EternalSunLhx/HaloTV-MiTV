"""Bind the Standard TV updater to one GitHub Releases repository.

Only operate on a disposable, verified source tree. No Gradle invocation,
network access, signing data or device access is needed by this patch.
"""

import hashlib
from pathlib import Path
import re


MAIN = Path("app/src/main")
UPDATE = MAIN / "java/app/orchard/tv/update"

# All updater sources, with LF line endings, in case-sensitive filename order.
# Re-audit before accepting any new endpoints, installer paths or identity checks.
UPDATER_54 = "99d8181b8e118f444a295f08439c4b2b77978035da6530360fe5b8f2f41be2e5"
# 6.0 extracts release-note formatting and retires self-compile code.
# Its feed, offer, downloader and signer contracts are unchanged from 5.4.
UPDATER_60 = "2cb8e6836bcea440c305633a17e41ffee0c28bbe1c579434bbf74dd5c874043f"
REPOSITORY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9._-]{1,100}")


def _between(text: str, start: str, stop: str, replacement: str) -> str:
    if text.count(start) != 1 or text.count(stop) != 1:
        raise ValueError(f"Updater structure changed near {start!r}")
    i = text.index(start)
    return text[:i] + replacement + text[text.index(stop, i):]


def _once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Missing or ambiguous updater marker {old!r}")
    return text.replace(old, new)


_CONSTANTS = '''    private const val RELEASE_API = "https://api.github.com/repos/@REPO@/releases/latest"
    const val RELEASES_PAGE = "https://github.com/@REPO@/releases"
    private const val MANIFEST_URL = "$RELEASES_PAGE/latest/download/update.json"
    private const val SOURCE_ID = "mitv-v1:@REPO@"
    private val versionFormat = Regex("[0-9]+(?:[.][0-9]+){1,3}")
    private val digestFormat = Regex("[0-9a-f]{64}")
'''


_FEED = r'''    private fun apkLocation(version: String): String {
        require(versionFormat.matches(version))
        return "$RELEASES_PAGE/download/v$version-halo/MiTV-$version-standard.apk"
    }

    // Never accept an address from the network or preferences as the source of truth.
    private fun validOffer(offer: Release) =
        BuildConfig.FLAVOR == "standard" && offer.packageId == BuildConfig.APPLICATION_ID &&
            versionFormat.matches(offer.version) && offer.apkUrl == apkLocation(offer.version) &&
            offer.code != null && offer.code in 1L..2_100_000_000L &&
            offer.sha256 != null && digestFormat.matches(offer.sha256) && offer.mirrorUrl == null

    internal fun parseRelease(text: String): Release {
        val root = JSONObject(text)
        require(root.get("schema") == 1)
        val asset = root.getJSONObject("packages").getJSONObject("standard")
        val version = root.get("version") as String
        val address = apkLocation(version)
        require(asset.get("github") == address)
        require(asset.get("certSha256") == BuildConfig.HALO_CERT)
        val build = asset.get("versionCode")
        require(build is Int || build is Long)
        val offer = Release(
            version, address, root.optString("notes", "").take(16_000),
            sha256 = asset.get("sha256") as String, code = (build as Number).toLong(),
            packageId = asset.get("packageId") as String,
        )
        require(validOffer(offer))
        return offer
    }

    // GitHub redirects /latest to a concrete release, then signs a short-lived
    // URL on its release asset CDN. Neither URL is accepted from update.json.
    internal fun allowedRedirect(from: String, next: java.net.URI): Boolean {
        if (next.scheme != "https" || next.rawFragment != null) return false
        if (from == MANIFEST_URL && next.rawAuthority == "github.com") {
            val tagged = next.toString().removePrefix("$RELEASES_PAGE/download/v").removeSuffix("-halo/update.json")
            return versionFormat.matches(tagged) &&
                next.toString() == "$RELEASES_PAGE/download/v$tagged-halo/update.json"
        }
        if (!from.startsWith("$RELEASES_PAGE/download/") && from != MANIFEST_URL) return false
        return next.rawAuthority in setOf("release-assets.githubusercontent.com",
            "objects.githubusercontent.com", "github-releases.githubusercontent.com") &&
            next.rawPath.orEmpty().matches(Regex("/github-production-release-asset(?:-[a-z0-9]+)?/[0-9]+/[A-Za-z0-9_-]+"))
    }

    private fun followRelease(initial: HttpURLConnection): HttpURLConnection {
        var request = initial
        try {
            // Copy only the headers needed by this GET, including range retries.
            val headers = listOf("Range", "If-Range", "Accept-Encoding", "Accept").mapNotNull { name ->
                initial.getRequestProperty(name)?.let { name to it }
            }
            repeat(3) {
                request.instanceFollowRedirects = false
                request.useCaches = false
                request.setRequestProperty("User-Agent", "Halo-TV-Updater")
                LegacyUpdateTls.configure(appContext, request)
                if (request.responseCode !in setOf(301, 302, 303, 307, 308)) return request
                val location = checkNotNull(request.getHeaderField("Location"))
                val next = request.url.toURI().resolve(location)
                check(allowedRedirect(request.url.toExternalForm(), next)) { "Unexpected release redirect" }
                request.disconnect()
                request = next.toURL().openConnection() as HttpURLConnection
                request.connectTimeout = initial.connectTimeout
                request.readTimeout = initial.readTimeout
                for ((name, value) in headers) request.setRequestProperty(name, value)
            }
            error("Too many release redirects")
        } catch (failure: Throwable) {
            request.disconnect()
            throw failure
        }
    }

    private fun readWebsiteRelease(): Release = parseRelease(read(MANIFEST_URL))

    // Keep the original latest-release fallback. Only use its tag to retrieve
    // the same checked manifest from this repository, never an arbitrary URL.
    private fun readLatestRelease(): Release {
        val json = JSONObject(read(RELEASE_API))
        check(!json.optBoolean("prerelease", false) && !json.optBoolean("draft", false)) { "no stable release" }
        val tag = json.getString("tag_name")
        val version = tag.removePrefix("v").removeSuffix("-halo")
        require(versionFormat.matches(version) && tag == "v$version-halo")
        val offer = parseRelease(read("$RELEASES_PAGE/download/$tag/update.json"))
        require(offer.version == version)
        return offer
    }

    private fun read(url: String): String {
        val c = followRelease((URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 8_000
            readTimeout = 10_000
            setRequestProperty("Accept", if (url == RELEASE_API) "application/vnd.github+json" else "*/*")
        })
        return try {
            check(c.responseCode == HttpURLConnection.HTTP_OK)
'''


def _updates(text: str, repo: str) -> str:
    text = _between(text, "    private const val RELEASE_API", "    internal const val MAX_APK_BYTES",
                    _CONSTANTS.replace("@REPO@", repo))
    # Keep the upstream cache migration and preferences, but bind offers to this repo.
    text = _once(text, '$WEBSITE/updates/HaloTV-$last-$flavor.apk',
                 '$RELEASES_PAGE/download/v$last-halo/MiTV-$last-$flavor.apk')
    text = _once(text, 'expectedSha != null && newerRelease(it, expectedCode)',
                 '''expectedSha != null && expectedCode != null && mirrorApkUrl == null &&
            versionFormat.matches(it) && availableApkUrl == apkLocation(it) &&
            newerRelease(it, expectedCode)''')
    text = _between(text, "    private fun readWebsiteRelease()", "            c.inputStream.bufferedReader()", _FEED)
    text = _once(text, "testApk?.takeIf { it.isFile }", "testApk?.takeIf { BuildConfig.DEBUG && it.isFile }")
    text = _once(text, "if (release == null) return null", "if (release == null || !validOffer(release)) return null")
    text = _once(text, "configure = { LegacyUpdateTls.configure(context, it) },", "follow = ::followRelease,")
    text = _once(text, "        val info = verify(context, file) ?: return null\n        if (info.packageName",
                 "        if (!BuildConfig.DEBUG && !validOffer(release)) return null\n"
                 "        val info = verify(context, file) ?: return null\n        if (info.packageName")
    if any(token in text for token in ("halo-tv.pages.dev", "Null9797/halo-tv", "independent.json",
                                       "browser_download_url", "$WEBSITE/")):
        raise ValueError("Unexpected fallback in the patched updater")
    return text


def _resumable(text: str) -> str:
    # Validate GitHub redirects only after Range and If-Range have been set.
    # Preserve the original transport, including its same-URL resume rule.
    text = _once(text, "        progress: suspend",
                 "        follow: (HttpURLConnection) -> HttpURLConnection = { it },\n        progress: suspend")
    text = _once(text, "val c = connect(url)", "var c = connect(url)")
    return _once(text, "                    val code = c.responseCode",
                 "                    c = follow(c)\n                    val code = c.responseCode")


def _update_tests(text: str, repo: str) -> str:
    # Keep Robolectric's same-source cache fixture aligned with the new schema.
    text = _once(text, '"halo-independent-v1"', f'"mitv-v1:{repo}"')
    return _once(text, '${Updates.WEBSITE}/updates/HaloTV-$version-$flavor.apk',
                 '${Updates.RELEASES_PAGE}/download/v$version-halo/MiTV-$version-$flavor.apk')


def patch_updates(root: Path, repo: str) -> None:
    """Patch a pristine tree. Refuse unknown code before modifying any file."""
    if (not REPOSITORY.fullmatch(repo) or repo.split("/")[1] in {".", ".."}
            or repo.casefold() == "null9797/halo-tv"):
        raise ValueError("Expected a downstream GitHub OWNER/REPO")
    root = root.resolve(strict=True)
    update = root / UPDATE
    files = sorted(update.iterdir(), key=lambda p: p.name)
    if any(not p.is_file() or p.is_symlink() for p in files):
        raise ValueError("Unexpected nested path in updater")
    contents = {p.name: p.read_text(encoding="utf-8") for p in files}
    fingerprint = hashlib.sha256("".join(k + "\n" + v for k, v in contents.items()).encode()).hexdigest()
    if fingerprint not in {UPDATER_54, UPDATER_60}:
        raise ValueError("HaloTV updater has changed. Review the new release before accepting its fingerprint.")

    changes = {
        update / "Updates.kt": _updates(contents["Updates.kt"], repo),
        update / "ResumableDownload.kt": _resumable(contents["ResumableDownload.kt"]),
    }
    fixture = root / "app/src/test/java/app/orchard/tv/update/UpdateOfferCacheTest.kt"
    if fixture.exists():
        changes[fixture] = _update_tests(fixture.read_text(encoding="utf-8"), repo)
    for path in changes:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f"Unexpected target {path.name}")
    for path, text in changes.items():
        path.write_text(text, encoding="utf-8", newline="\n")
