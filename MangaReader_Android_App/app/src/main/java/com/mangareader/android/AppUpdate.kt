package com.mangareader.android

import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL

data class UpdateInfo(val tag: String, val notes: String, val pageUrl: String, val apkUrl: String, val apkSize: Long)

class UpdateException(message: String) : Exception(message)

/** Looks for a newer GitHub release that carries an APK and downloads it. */
object AppUpdate {
    private const val REPO = "maco21488/Image-Subtitle"
    private const val LATEST_URL = "https://api.github.com/repos/$REPO/releases/latest"
    const val RELEASES_URL = "https://github.com/$REPO/releases"
    private const val APK_PREFIX = "MangaReader-android-"
    private val versionPattern = Regex("""^\s*[vV]?(\d+(?:\.\d+)*)""")

    fun parseVersion(text: String): List<Int> =
        versionPattern.find(text)?.groupValues?.get(1)?.split('.')?.map { it.toIntOrNull() ?: 0 } ?: emptyList()

    fun isNewer(latest: String, current: String): Boolean {
        val first = parseVersion(latest)
        val second = parseVersion(current)
        if (first.isEmpty() || second.isEmpty()) return false
        for (index in 0 until maxOf(first.size, second.size)) {
            val a = first.getOrElse(index) { 0 }
            val b = second.getOrElse(index) { 0 }
            if (a != b) return a > b
        }
        return false
    }

    fun isApkName(name: String): Boolean = name.startsWith(APK_PREFIX) && name.endsWith(".apk", ignoreCase = true)

    fun isTrustedUrl(url: String): Boolean {
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        val host = uri.host?.lowercase() ?: return false
        return uri.scheme == "https" && (host == "github.com" || host.endsWith(".github.com") || host.endsWith(".githubusercontent.com"))
    }

    fun fetchLatest(): UpdateInfo {
        val connection = URL(LATEST_URL).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 10_000
            connection.readTimeout = 10_000
            connection.setRequestProperty("Accept", "application/vnd.github+json")
            connection.setRequestProperty("User-Agent", "MangaReader-Updater")
            when (val code = connection.responseCode) {
                200 -> Unit
                404 -> throw UpdateException("Chưa có bản phát hành nào trên GitHub.")
                else -> throw UpdateException("GitHub trả về lỗi $code.")
            }
            val data = JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
            val assets = data.optJSONArray("assets")
            var apkUrl = ""
            var apkSize = 0L
            if (assets != null) {
                for (index in 0 until assets.length()) {
                    val asset = assets.getJSONObject(index)
                    val url = asset.optString("browser_download_url")
                    if (isApkName(asset.optString("name")) && isTrustedUrl(url)) {
                        apkUrl = url
                        apkSize = asset.optLong("size")
                        break
                    }
                }
            }
            return UpdateInfo(
                data.getString("tag_name"), data.optString("body").trim(),
                data.optString("html_url").ifEmpty { RELEASES_URL }, apkUrl, apkSize,
            )
        } catch (error: UpdateException) {
            throw error
        } catch (error: Exception) {
            throw UpdateException("Không kết nối được tới GitHub. Hãy kiểm tra mạng.")
        } finally {
            connection.disconnect()
        }
    }

    /** Downloads the APK into [target]; [progress] gets the percentage whenever it changes. */
    fun download(info: UpdateInfo, target: File, progress: (Int) -> Unit) {
        if (!isTrustedUrl(info.apkUrl)) throw UpdateException("Địa chỉ tải về không đáng tin cậy.")
        val partial = File(target.path + ".part")
        target.parentFile?.mkdirs()
        val connection = URL(info.apkUrl).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 15_000
            connection.readTimeout = 30_000
            connection.setRequestProperty("User-Agent", "MangaReader-Updater")
            if (connection.responseCode != 200) throw UpdateException("Tải bản cập nhật thất bại (${connection.responseCode}).")
            if (!isTrustedUrl(connection.url.toString())) throw UpdateException("Địa chỉ tải về không đáng tin cậy.")
            val total = connection.contentLengthLong.takeIf { it > 0 } ?: info.apkSize
            var done = 0L
            var lastPercent = -1
            connection.inputStream.use { input ->
                partial.outputStream().use { output ->
                    val buffer = ByteArray(64 * 1024)
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                        done += count
                        val percent = if (total > 0) (done * 100 / total).toInt() else 0
                        if (percent != lastPercent) {
                            lastPercent = percent
                            progress(percent)
                        }
                    }
                }
            }
            if (info.apkSize > 0 && partial.length() != info.apkSize) throw UpdateException("File tải về bị thiếu dữ liệu. Hãy thử lại.")
            target.delete()
            if (!partial.renameTo(target)) throw UpdateException("Không lưu được file cập nhật.")
        } catch (error: UpdateException) {
            partial.delete()
            throw error
        } catch (error: Exception) {
            partial.delete()
            throw UpdateException("Tải bản cập nhật thất bại. Hãy kiểm tra mạng rồi thử lại.")
        } finally {
            connection.disconnect()
        }
    }
}
