"""Bind the Standard TV updater to one GitHub Releases repository.

Only operate on a disposable, verified source tree. No Gradle invocation,
network access, signing data or device access is needed by this patch.
"""

import hashlib
from pathlib import Path
import re
from xml.etree import ElementTree as ET


MAIN = Path("app/src/main")
UPDATE = MAIN / "java/app/orchard/tv/update"

# All updater sources, with LF line endings, in case-sensitive filename order.
# Re-audit before accepting any new endpoints, installer paths or identity checks.
UPDATER_54 = "99d8181b8e118f444a295f08439c4b2b77978035da6530360fe5b8f2f41be2e5"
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


_CONSTANTS = '''    const val RELEASES_PAGE = "https://github.com/@REPO@/releases"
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
                request.setRequestProperty("User-Agent", "MiTV-Updates")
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

    private fun readManifest(): String {
        val c = followRelease((URL(MANIFEST_URL).openConnection() as HttpURLConnection).apply {
            connectTimeout = 8_000
            readTimeout = 10_000
            setRequestProperty("Accept", "*/*")
        })
        return try {
            check(c.responseCode == HttpURLConnection.HTTP_OK)
'''


def _updates(text: str, repo: str) -> str:
    text = _between(text, "    private const val RELEASE_API", "    internal const val MAX_APK_BYTES",
                    _CONSTANTS.replace("@REPO@", repo))
    text = _between(text, "    val buildLabel:", "    @Volatile private var lastApkCheck",
                    '    val buildLabel: String get() = "${BuildConfig.VERSION_NAME} · $edition · '
                    + repo + '"\n')
    # Invalidate pre-fork offers and always re-check the cached URL and digest.
    # Changing the repository does not change the auto-download preference.
    text = _between(text, "        val last = store.", "            putString(\"source\"",
                    '''        if (sameSource && store.getString("offer_edition", null) == flavor) return
        store.edit {
            for (key in listOf("latest", "apk_url", "checked_at", "release_body", "mirror_url",
                    "apk_sha", "apk_code", "auto_attempt_key", "auto_attempt_time")) remove(key)
''')
    text = _once(text, '        mirrorApkUrl = prefs.getString("mirror_url", null)', '')
    text = _once(text, '                putString("mirror_url", latest.mirrorUrl)', '                remove("mirror_url")')
    text = _once(text, '            mirrorApkUrl = latest.mirrorUrl', '')
    text = _once(text, '    private var mirrorApkUrl: String? = null\n', '')
    text = text.replace('mirrorApkUrl, expectedSha', 'null, expectedSha')
    text = _once(text, 'expectedSha != null && newerRelease(it, expectedCode)',
                 '''expectedSha != null &&
            versionFormat.matches(it) && availableApkUrl == apkLocation(it) &&
            newerRelease(it, expectedCode)''')
    text = _between(text, "                runCatching { readWebsiteRelease()", "                    .onFailure { Log.w(TAG, \"could not check",
                    "                runCatching { parseRelease(readManifest()) }\n")
    text = _between(text, "            val latest = fetched.", "            prefs.edit {\n                putString(\"latest\"",
                    "            val latest = fetched\n")
    text = _between(text, "        if (code != null) code >", "    internal data class Release(",
                    "        code != null && code > BuildConfig.VERSION_CODE && !newer(current, version)\n\n")
    text = _between(text, "    private fun readWebsiteRelease()", "            c.inputStream.bufferedReader()", _FEED)
    text = _once(text, "testApk?.takeIf { it.isFile }", "testApk?.takeIf { BuildConfig.DEBUG && it.isFile }")
    text = _between(text, "        if (release == null) return null\n        for (url",
                    "                    ResumableDownload.fetch(",
                    '''        if (release == null || !validOffer(release)) return null
        val url = apkLocation(release.version)
        return stageApk(file, release, write = { candidate ->
''')
    text = _once(text, "configure = { LegacyUpdateTls.configure(context, it) },", "follow = ::followRelease,")
    text = _between(text, "                }) { candidate -> validDownload", "    /** All writers own",
                    '''        }) { candidate -> validDownload(context, candidate, release) ?: error("Rejected release APK") }
    }

''')
    text = _once(text, "        val info = verify(context, file) ?: return null\n        if (info.packageName",
                 "        if (!BuildConfig.DEBUG && !validOffer(release)) return null\n"
                 "        val info = verify(context, file) ?: return null\n        if (info.packageName")
    text = _once(text, '"HaloTV update"', '"Living Room update"')
    text = _between(text, "    /** The website first", "    internal suspend fun downloadFrom(",
                    "    /** Only retrieve the APK that matches the validated offer. */\n")
    text = _once(text, "Neither the website nor GitHub gave a complete APK.", "Release download or verification failed.")
    if any(token in text for token in ("halo-tv.pages.dev", "Null9797/halo-tv", "api.github.com/",
                                       "readLatestRelease(", "mirrorApkUrl", "independent.json", "recoverCatching")):
        raise ValueError("Unexpected fallback in the patched updater")
    return text


def _resumable(text: str) -> str:
    # Let the updater check redirects after setting Range / If-Range. The
    # transport's validator, byte limits and cancellation paths stay unchanged.
    text = _once(text, "        progress: suspend",
                 "        follow: (HttpURLConnection) -> HttpURLConnection = { it },\n        progress: suspend")
    text = _once(text, "val c = connect(url)", "var c = connect(url)")
    return _once(text, "                    val code = c.responseCode",
                 "                    c = follow(c)\n                    val code = c.responseCode")


# Update-page text only. Keep existing placeholders, translated notes, permissions
# and settings, including the user's choice about automatic APK downloads.
_LANG = ("values", "values-zh", "values-ru", "values-uk", "values-kk")
_MESSAGES = {
    "cc_update_failed_older": (
        "This APK needs a higher build number than the installed app.",
        "安装包的内部版本号必须高于已安装版本。",
        "Номер сборки APK должен быть выше номера установленной версии.",
        "Номер збірки APK має бути вищим за номер установленої версії.",
        "APK құрастыру нөмірі орнатылған қолданбанікінен жоғары болуы керек.",
    ),
    "cc_update_failed_signature": (
        "Check the app ID, edition and signing certificate of the APK.",
        "更新包与当前安装不匹配，请核对包名、版别和签名。",
        "Проверьте идентификатор приложения, редакцию и подпись APK.",
        "Перевірте ідентифікатор застосунку, редакцію та підпис APK.",
        "Қолданба идентификаторын, нұсқасын және APK қолтаңбасын тексеріңіз.",
    ),
    "cc_update_failed_blocked": (
        "The TV could not start installation. Check APK compatibility and installation permissions.",
        "电视无法开始安装，请检查安装包兼容性和安装权限。",
        "Не удалось начать установку. Проверьте совместимость APK и разрешения.",
        "Не вдалося почати встановлення. Перевірте сумісність APK та дозволи.",
        "Орнату басталмады. APK үйлесімділігі мен орнату рұқсатын тексеріңіз.",
    ),
    "halo_update_check_failed": (
        "Cannot check GitHub Releases. Retry or send the new APK from your phone.",
        "无法检查 GitHub 发布页。请稍后重试，或用手机推送新版安装包。",
        "Не удалось проверить GitHub Releases. Повторите попытку или отправьте APK с телефона.",
        "Не вдалося перевірити GitHub Releases. Спробуйте ще раз або надішліть APK із телефона.",
        "GitHub Releases тексерілмеді. Қайталап көріңіз немесе APK файлын телефоннан жіберіңіз.",
    ),
    "halo_auto_update_hint": (
        "Off by default. Download updates from GitHub Releases and confirm installation on the TV.",
        "默认关闭。开启后从 GitHub 发布页自动下载新版，安装仍需在电视上确认。",
        "По умолчанию выключено. Загрузка с GitHub Releases автоматическая. Подтвердите установку на ТВ.",
        "Типово вимкнено. Завантаження з GitHub Releases автоматичне. Підтвердьте встановлення на ТВ.",
        "Әдепкіде өшірулі. Жаңартулар GitHub Releases арқылы жүктеледі. Орнатуды теледидарда растаңыз.",
    ),
}
_RENAME = ("cc_update_opened", "halo_update_phone_confirm", "halo_update_install_permission")


def _messages(text: str, lang: str, media: bool) -> str:
    names = ["halo_auto_update_hint"] if media else [
        *(k for k in _MESSAGES if k != "halo_auto_update_hint"), *_RENAME]
    product = "客厅桌面" if lang == "values-zh" else "Living Room"
    for name in names:
        pattern = re.compile(rf'(<string name="{name}">)([^<]*)(</string>)')
        matches = list(pattern.finditer(text))
        if len(matches) != 1:
            raise ValueError(f"Review changed update message {lang}/{name}")
        m = matches[0]
        if name in _RENAME:
            replacement = _once(m[2], "Halo TV", product)
        else:
            replacement = _MESSAGES[name][_LANG.index(lang)]
        if re.findall(r"%[0-9$]*[ds]", replacement) != re.findall(r"%[0-9$]*[ds]", m[2]):
            raise ValueError(f"Update message placeholders changed for {lang}/{name}")
        text = text[:m.start(2)] + replacement + text[m.end(2):]
    ET.fromstring(text)
    return text


def _mobile(text: str) -> str:
    # The phone settings page also displays the local push target and signer.
    for key in ("updateApkHelp", "updateApkWrong", "updateApkSignature"):
        lines = re.findall(rf"^ *{key}:.*$", text, flags=re.M)
        if len(lines) != 1 or lines[0].count("Halo TV") != 5:
            raise ValueError(f"Review changed phone update text {key}")
        line = lines[0]
        text = _once(text, line, line.replace("Halo TV", "客厅桌面", 1).replace("Halo TV", "Living Room"))
    return _once(text, "H('updateApkCurrent')+': Halo TV '", "H('updateApkCurrent')+': '")


def _update_tests(text: str, repo: str) -> str:
    # Keep Robolectric's same-source cache fixture aligned with the new schema.
    text = _once(text, '"halo-independent-v1"', f'"mitv-v1:{repo}"')
    text = _once(text, 'putString("source", source)', 'putString("source", source)\n        putString("offer_edition", flavor)')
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
    if fingerprint != UPDATER_54:
        raise ValueError("HaloTV updater has changed. Review the new release before updating UPDATER_54.")

    changes = {
        update / "Updates.kt": _updates(contents["Updates.kt"], repo),
        update / "ResumableDownload.kt": _resumable(contents["ResumableDownload.kt"]),
    }
    for lang in _LANG:
        for filename in ("strings.xml", "halo_update_media.xml"):
            path = root / MAIN / "res" / lang / filename
            changes[path] = _messages(path.read_text(encoding="utf-8"), lang, filename != "strings.xml")
    mobile = root / MAIN / "assets/web/halo.js"
    changes[mobile] = _mobile(mobile.read_text(encoding="utf-8"))
    fixture = root / "app/src/test/java/app/orchard/tv/update/UpdateOfferCacheTest.kt"
    if fixture.exists():
        changes[fixture] = _update_tests(fixture.read_text(encoding="utf-8"), repo)
    for path in changes:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f"Unexpected target {path.name}")
    for path, text in changes.items():
        path.write_text(text, encoding="utf-8", newline="\n")
