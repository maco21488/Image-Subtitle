package com.mangareader.android

import android.annotation.SuppressLint
import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.Settings
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.annotation.RequiresApi
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.core.content.ContextCompat
import androidx.documentfile.provider.DocumentFile
import com.github.junrar.Archive
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.FileInputStream
import org.apache.commons.compress.archivers.zip.ZipFile

class MainActivity : AppCompatActivity() {
    private lateinit var webView: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pickingFolder = false
    private var projectTreeUri: Uri? = null
    private var currentArchiveUri: Uri? = null
    private var currentJsonUri: Uri? = null
    private var currentLibraryId: String? = null
    private var currentArchiveName: String? = null
    @Volatile private var currentInternalJsonName: String? = null
    // The chosen project is a .mgt: saving rewrites its project.json and leaves the inpaint layers alone.
    @Volatile private var currentProjectIsMgt = false
    // The .mgt found in the folder the user picked; the web side asks for it after it has built the pages.
    @Volatile private var folderMgtUri: Uri? = null
    @Volatile private var layersDir: File? = null
    private val activeLoads = java.util.concurrent.atomic.AtomicInteger()
    @Volatile private var pendingUpdate: UpdateInfo? = null
    private val updateBusy = java.util.concurrent.atomic.AtomicBoolean(false)
    @Volatile private var loadToken = 0
    private val preferences by lazy { getSharedPreferences("reader", MODE_PRIVATE) }
    private val imagePattern = Regex(".*\\.(png|jpg|jpeg|webp|bmp)$", RegexOption.IGNORE_CASE)
    private val archivePattern = Regex(".*\\.(cbz|cbr|zip|rar)$", RegexOption.IGNORE_CASE)
    private val nameParts = Regex("\\d+|\\D+")

    private fun comparePageNames(left: String, right: String): Int {
        val first = nameParts.findAll(left).map { it.value }.toList()
        val second = nameParts.findAll(right).map { it.value }.toList()
        for (index in 0 until minOf(first.size, second.size)) {
            val a = first[index]
            val b = second[index]
            val result = if (a.first().isDigit() && b.first().isDigit()) {
                val numberA = a.trimStart('0').ifEmpty { "0" }
                val numberB = b.trimStart('0').ifEmpty { "0" }
                numberA.length.compareTo(numberB.length).takeIf { it != 0 } ?: numberA.compareTo(numberB)
            } else a.compareTo(b, ignoreCase = true)
            if (result != 0) return result
        }
        return first.size.compareTo(second.size)
    }

    // Must be public: WebView's JS bridge uses reflection and silently fails to invoke methods on a private class.
    inner class WebAppBridge {
        @JavascriptInterface
        fun listArchives(): String {
            val tree = projectTreeUri ?: return "[]"
            return JSONArray(DocumentFile.fromTreeUri(this@MainActivity, tree)?.listFiles()
                ?.filter { it.isFile && archivePattern.matches(it.name.orEmpty()) }
                ?.map { it.name } ?: emptyList<String>()).toString()
        }

        @JavascriptInterface
        fun openProject(archiveName: String) {
            val tree = projectTreeUri ?: return
            val archive = DocumentFile.fromTreeUri(this@MainActivity, tree)?.findFile(archiveName) ?: return
            startArchive(archive.uri, archiveName, tree)
        }

        @JavascriptInterface
        fun pickArchive() {
            runOnUiThread {
                // No MIME filter: CBZ/CBR often carry vendor types that the picker would grey out.
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
                }
                archivePicker.launch(intent)
            }
        }

        @JavascriptInterface
        fun getLibrary(): String = try {
            val list = readLibrary()
            val items = (0 until list.length()).map { list.getJSONObject(it) }.sortedByDescending { it.optLong("lastOpened") }
            JSONArray(items.map { entry ->
                val cover = File(filesDir, "covers/${entry.optString("id")}.jpg")
                val coverUrl = if (cover.exists()) FileProvider.getUriForFile(this@MainActivity, "$packageName.files", cover).toString() else ""
                JSONObject(entry.toString()).put("cover", coverUrl)
            }).toString()
        } catch (_: Exception) {
            "[]"
        }

        @JavascriptInterface
        fun openLibraryEntry(id: String) {
            val entry = libraryEntry(id) ?: return
            Thread {
                val saved = entry.optString("uri").takeIf { it.isNotEmpty() }?.let(Uri::parse)
                val path = entry.optString("path").takeIf { it.isNotEmpty() }?.let(::File)
                // The picked URI can lose its grant; a real path still works once all-files access is on.
                val source = when {
                    saved != null && canRead(saved) -> saved
                    path != null && hasAllFilesAccess() && path.exists() -> Uri.fromFile(path)
                    else -> null
                }
                if (source == null) {
                    emit("onNativeError", "Không còn truy cập được ${entry.optString("name")}. Hãy mở lại bằng \"Mở file nén\".")
                    return@Thread
                }
                val granted = contentResolver.persistedUriPermissions.filter { it.isReadPermission }.map { it.uri }
                val tree = entry.optString("tree").takeIf { it.isNotEmpty() }?.let(Uri::parse)?.takeIf { it in granted }
                startArchive(source, entry.optString("name"), tree, id)
            }.start()
        }

        @JavascriptInterface
        fun addLibraryFolder() {
            runOnUiThread { libraryFolderPicker.launch(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)) }
        }

        @JavascriptInterface
        fun rescanLibrary() {
            val trees = libraryFolders()
            if (trees.isEmpty()) emit("onNativeNotice", "Chưa có thư mục nào trong thư viện. Bấm \"+ Thư mục\" để thêm.") else scanLibraryFolders(trees)
        }

        @JavascriptInterface
        fun removeLibraryEntry(id: String) {
            val entry = libraryEntry(id) ?: return
            removeEntry(id)
            // A folder rescan would otherwise bring the book straight back.
            preferences.edit().putStringSet("libraryIgnored", ignoredIds().apply { add(id) }).apply()
            File(filesDir, "covers/$id.jpg").delete()
            preferences.edit().remove("json:$id").apply()
            entry.optString("uri").takeIf { it.isNotEmpty() }?.let {
                runCatching { contentResolver.releasePersistableUriPermission(Uri.parse(it), Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            }
            if (currentLibraryId == id) currentLibraryId = null
        }

        @JavascriptInterface
        fun pickJson() {
            runOnUiThread {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
                }
                jsonPicker.launch(intent)
            }
        }

        @JavascriptInterface
        fun pickFonts() {
            runOnUiThread {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    // Font files often arrive as application/octet-stream, so no MIME filter.
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                fontPicker.launch(intent)
            }
        }

        @JavascriptInterface
        fun loadUserFonts() {
            // An exception escaping a thread kills the app; a broken font file must only be skipped.
            Thread {
                try {
                    UserFonts.read(userFontsDir).forEach { (name, bytes) -> emitFont(name, bytes) }
                } catch (_: Exception) {
                }
            }.start()
        }

        @JavascriptInterface
        fun getAppVersion(): String = installedVersion()

        @JavascriptInterface
        fun setLanguage(code: String) {
            preferences.edit().putString("language", if (code == "en") "en" else "vi").apply()
        }

        @JavascriptInterface
        fun checkUpdate() {
            // An exception escaping a thread kills the app; every failure is reported to the page instead.
            Thread {
                val result = JSONObject()
                try {
                    val info = AppUpdate.fetchLatest()
                    pendingUpdate = info
                    result.put("tag", info.tag).put("notes", info.notes).put("pageUrl", info.pageUrl)
                        .put("hasApk", info.apkUrl.isNotEmpty())
                        .put("newer", AppUpdate.isNewer(info.tag, installedVersion()))
                } catch (error: Exception) {
                    result.put("error", error.message ?: "Không kiểm tra được cập nhật.")
                }
                emit("onUpdateInfo", result.toString())
            }.start()
        }

        @JavascriptInterface
        fun installUpdate() {
            val info = pendingUpdate ?: return
            if (info.apkUrl.isEmpty() || !updateBusy.compareAndSet(false, true)) return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                updateBusy.set(false)
                runOnUiThread {
                    startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
                }
                emit("onUpdateInstall", "permission", "Hãy cho phép MangaReader cài ứng dụng, quay lại rồi bấm Cập nhật lần nữa.")
                return
            }
            Thread {
                try {
                    val apk = File(cacheDir, "reader/update.apk")
                    AppUpdate.download(info, apk) { emit("onUpdateProgress", it.toString()) }
                    runOnUiThread { launchInstaller(apk) }
                    emit("onUpdateInstall", "ready", "")
                } catch (error: Exception) {
                    emit("onUpdateInstall", "error", error.message ?: "Cập nhật thất bại.")
                } finally {
                    updateBusy.set(false)
                }
            }.start()
        }

        @JavascriptInterface
        fun loadFolderMgt(): Boolean {
            val uri = folderMgtUri ?: return false
            openMgtProject(uri, DocumentFile.fromSingleUri(this@MainActivity, uri)?.name ?: "project.mgt")
            return true
        }

        @JavascriptInterface
        fun setReadingPosition(index: Int) {
            // An exception escaping a bridge method kills the app, and this one runs on every page flip.
            try {
                val id = currentLibraryId ?: return
                updateEntry(id) { it.put("page", index).put("lastOpened", System.currentTimeMillis()) }
            } catch (_: Exception) {
            }
        }

        @JavascriptInterface
        fun saveProject(json: String, filename: String): String {
            if (currentProjectIsMgt) return if (currentJsonUri?.let { saveJsonIntoMgt(it, json) } == true) "file" else ""
            return createMgtProject(json, filename)
        }

        @JavascriptInterface
        fun setOrientationLocked(locked: Boolean) {
            runOnUiThread {
                requestedOrientation = if (locked) {
                    ActivityInfo.SCREEN_ORIENTATION_LOCKED
                } else {
                    ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                }
            }
        }
    }

    private val archivePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode != Activity.RESULT_OK) return@registerForActivityResult
        val uri = result.data?.data ?: return@registerForActivityResult
        val name = DocumentFile.fromSingleUri(this, uri)?.name ?: return@registerForActivityResult
        if (!archivePattern.matches(name)) {
            emit("onNativeError", "Chỉ hỗ trợ CBZ, CBR, ZIP và RAR.")
            return@registerForActivityResult
        }
        try {
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (_: SecurityException) {
            // Some providers are read-only; saving then writes the .mgt beside the archive or in a granted folder.
            runCatching { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        }
        val knownTree = projectTreeUri?.takeIf { DocumentFile.fromTreeUri(this, it)?.findFile(name) != null }
        startArchive(uri, name, knownTree)
    }

    private val jsonPicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode != Activity.RESULT_OK) return@registerForActivityResult
        val uri = result.data?.data ?: return@registerForActivityResult
        try {
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (_: SecurityException) {
            runCatching { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        }
        val name = DocumentFile.fromSingleUri(this, uri)?.name ?: "project.json"
        if (Mgt.isMgtName(name)) {
            openMgtProject(uri, name)
            return@registerForActivityResult
        }
        val text = try {
            contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }
        } catch (_: Exception) {
            null
        }
        if (text == null) {
            emit("onNativeError", "Không đọc được file JSON.")
            return@registerForActivityResult
        }
        currentJsonUri = uri
        currentProjectIsMgt = false
        currentLibraryId?.let { preferences.edit().putString("json:$it", uri.toString()).apply() }
        emit("onNativeJson", name, text)
    }

    private class MgtContents(val json: String, val layerUrls: Map<String, String>, val fonts: List<Pair<String, ByteArray>>)

    // Fonts the user imported live here, in the app's private storage, and are never put into a project.
    private val userFontsDir by lazy { File(filesDir, "user_fonts") }

    private val fontPicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode != Activity.RESULT_OK) return@registerForActivityResult
        val data = result.data ?: return@registerForActivityResult
        val clip = data.clipData
        val uris = if (clip != null) (0 until clip.itemCount).map { clip.getItemAt(it).uri } else listOfNotNull(data.data)
        Thread { importFonts(uris) }.start()
    }

    private fun importFonts(uris: List<Uri>) {
        var imported = 0
        val rejected = mutableListOf<String>()
        try {
            uris.forEach { uri ->
                val file = DocumentFile.fromSingleUri(this, uri)
                val name = file?.name ?: "font.ttf"
                val bytes = try {
                    if ((file?.length() ?: 0L) > UserFonts.MAX_BYTES) null else contentResolver.openInputStream(uri)?.use { it.readBytes() }
                } catch (_: Exception) {
                    null
                }
                val stored = bytes?.let { UserFonts.save(userFontsDir, name, it) }
                if (bytes == null || stored == null) {
                    rejected.add(name)
                } else {
                    emitFont(stored, bytes)
                    imported++
                }
            }
        } catch (_: Exception) {
            // Whatever was imported before the failure is already stored and loaded.
        }
        emit(
            "onNativeNotice",
            when {
                rejected.isEmpty() -> "Đã nhập $imported font. Dự án chỉ lưu tên font, không chứa file font."
                imported == 0 -> "Không nhập được: ${rejected.joinToString()}. Chỉ nhận file TTF, OTF, WOFF."
                else -> "Đã nhập $imported font; bỏ qua ${rejected.joinToString()}."
            }
        )
    }

    // A .mgt is a zip; unpacking its layers can take a moment, so keep it off the UI thread.
    private fun openMgtProject(uri: Uri, name: String) {
        Thread {
            val mgt = readMgt(uri)
            if (mgt == null) {
                emit("onNativeError", "Không đọc được file .mgt.")
                return@Thread
            }
            currentJsonUri = uri
            currentProjectIsMgt = true
            currentLibraryId?.let { preferences.edit().putString("json:$it", uri.toString()).apply() }
            emit("onNativeJson", name, mgt.json)
            emit("onNativeLayers", JSONObject(mgt.layerUrls).toString())
            mgt.fonts.forEach { (fontName, bytes) -> emitFont(fontName, bytes) }
        }.start()
    }

    // project.json of a .mgt, {layer entry -> content URL} for its inpaint layers (unpacked into the cache) and its packed fonts.
    private fun readMgt(uri: Uri): MgtContents? {
        val temp = File(cacheDir, "mgt-${System.currentTimeMillis()}.zip")
        return try {
            (contentResolver.openInputStream(uri) ?: return null).use { input -> temp.outputStream().use { input.copyTo(it) } }
            ZipFile(temp).use { zip ->
                val json = Mgt.readProject(zip) ?: return null
                layersDir?.deleteRecursively()
                val directory = File(cacheDir, "reader/layers-${System.currentTimeMillis()}")
                layersDir = directory
                val urls = Mgt.extractLayers(zip, directory).mapValues { (_, file) ->
                    FileProvider.getUriForFile(this, "$packageName.files", file).toString()
                }
                MgtContents(json, urls, Mgt.readFonts(zip))
            }
        } catch (_: Exception) {
            null
        } finally {
            temp.delete()
        }
    }

    // Writes the edited project.json back into the .mgt; the layers are copied as they are.
    private fun saveJsonIntoMgt(uri: Uri, json: String): Boolean {
        val stamp = System.currentTimeMillis()
        val source = File(cacheDir, "mgt-src-$stamp.zip")
        val output = File(cacheDir, "mgt-out-$stamp.zip")
        return try {
            (contentResolver.openInputStream(uri) ?: return false).use { input -> source.outputStream().use { input.copyTo(it) } }
            ZipFile(source).use { zip ->
                val expected = zip.entries.asSequence().count { it.name != Mgt.PROJECT_ENTRY } + 1
                writeZipWithEntry(zip, output, Mgt.PROJECT_ENTRY, json)
                if (!zipHasEntry(output, expected, Mgt.PROJECT_ENTRY, json)) return false
            }
            copyFileToUri(output, uri)
        } catch (_: Exception) {
            false
        } finally {
            source.delete()
            output.delete()
        }
    }

    private fun copyFileToUri(file: File, uri: Uri): Boolean {
        if (uri.scheme == "file") {
            file.copyTo(File(uri.path!!), overwrite = true)
            return true
        }
        (contentResolver.openOutputStream(uri, "wt") ?: return false).use { stream -> file.inputStream().use { it.copyTo(stream) } }
        return true
    }

    // The archive itself is never written: a project without a .mgt yet gets one beside the archive (or in its granted folder).
    private fun createMgtProject(json: String, filename: String): String {
        val name = filename.substringAfterLast('/').let { if (Mgt.isMgtName(it)) it else "${it.substringBeforeLast('.')}.mgt" }
        val archiveUri = currentArchiveUri
        val parent = archiveUri?.let { if (it.scheme == "file") it.path?.let(::File)?.parentFile else archiveFileOnDisk(it)?.parentFile }
        val tree = projectTreeUri?.let { DocumentFile.fromTreeUri(this, it) }
        val (target, kind) = when {
            parent != null && parent.canWrite() -> Uri.fromFile(File(parent, name)) to "file"
            tree != null -> (tree.findFile(name) ?: tree.createFile("application/octet-stream", name))?.let { it.uri to "folder" } ?: return ""
            else -> return ""
        }
        val exists = if (target.scheme == "file") File(target.path!!).length() > 0 else (DocumentFile.fromSingleUri(this, target)?.length() ?: 0L) > 0
        // A .mgt that is already there keeps its inpaint layers; only its project.json is replaced.
        if (!(if (exists) saveJsonIntoMgt(target, json) else writeNewMgt(target, json))) return ""
        currentJsonUri = target
        currentProjectIsMgt = true
        currentLibraryId?.let { preferences.edit().putString("json:$it", target.toString()).apply() }
        return kind
    }

    private fun writeNewMgt(uri: Uri, json: String): Boolean {
        val temp = File(cacheDir, "mgt-new-${System.currentTimeMillis()}.zip")
        return try {
            writeZipWithOnlyEntry(temp, Mgt.PROJECT_ENTRY, json)
            zipHasEntry(temp, 1, Mgt.PROJECT_ENTRY, json) && copyFileToUri(temp, uri)
        } catch (_: Exception) {
            false
        } finally {
            temp.delete()
        }
    }

    private fun canRead(uri: Uri): Boolean = try {
        contentResolver.openInputStream(uri)?.use { true } ?: false
    } catch (_: Exception) {
        false
    }

    private val allFilesLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { }
    private val legacyStorageLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }

    private fun hasAllFilesAccess(): Boolean =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Environment.isExternalStorageManager()
        } else {
            listOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE)
                .all { ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED }
        }

    private fun requestAllFilesAccess() {
        if (hasAllFilesAccess()) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            allFilesLauncher.launch(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName")))
        } else {
            legacyStorageLauncher.launch(arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE))
        }
    }

    // Maps an external-storage document URI to its real path; only usable once all-files access is granted.
    private fun archiveFileOnDisk(uri: Uri): File? {
        if (!hasAllFilesAccess() || uri.authority != "com.android.externalstorage.documents") return null
        val id = try { DocumentsContract.getDocumentId(uri) } catch (_: Exception) { return null }
        val root = id.substringBefore(':').let { if (it == "primary") Environment.getExternalStorageDirectory() else File("/storage/$it") }
        return File(root, id.substringAfter(':', ""))
    }

    // Without a folder grant a sibling is only reachable through a tree the user already granted.
    private fun findSiblingJson(archiveUri: Uri, jsonName: String): Pair<Uri, String>? {
        archiveFileOnDisk(archiveUri)?.parentFile?.listFiles()?.firstOrNull { it.name.equals(jsonName, true) }
            ?.let { return Uri.fromFile(it) to it.name }
        try {
            val authority = archiveUri.authority ?: return null
            val docId = DocumentsContract.getDocumentId(archiveUri)
            val parentId = docId.substringBeforeLast('/', docId.substringBefore(':') + ":")
            val siblingId = if (parentId.endsWith(":")) parentId + jsonName else "$parentId/$jsonName"
            val trees = contentResolver.persistedUriPermissions
                .filter { it.isReadPermission && it.uri.authority == authority && DocumentsContract.isTreeUri(it.uri) }
                .map { it.uri }
                .filter { tree ->
                    val rootId = DocumentsContract.getTreeDocumentId(tree)
                    siblingId.startsWith(if (rootId.endsWith(":") || rootId.endsWith("/")) rootId else "$rootId/")
                }
            val candidates = trees.map { DocumentsContract.buildDocumentUriUsingTree(it, siblingId) } +
                DocumentsContract.buildDocumentUri(authority, siblingId)
            return candidates.firstOrNull { canRead(it) }?.let { it to jsonName }
        } catch (_: Exception) {
            return null
        }
    }

    private fun readLibrary(): JSONArray = try {
        JSONArray(preferences.getString("library", "[]"))
    } catch (_: Exception) {
        JSONArray()
    }

    private fun libraryEntry(id: String): JSONObject? {
        val list = readLibrary()
        return (0 until list.length()).map { list.getJSONObject(it) }.firstOrNull { it.optString("id") == id }
    }

    @Synchronized
    private fun updateEntry(id: String, create: (() -> JSONObject)? = null, change: (JSONObject) -> Unit) {
        val list = readLibrary()
        val entry = (0 until list.length()).map { list.getJSONObject(it) }.firstOrNull { it.optString("id") == id }
            ?: create?.invoke()?.also { list.put(it) }
            ?: return
        change(entry)
        preferences.edit().putString("library", list.toString()).apply()
    }

    @Synchronized
    private fun removeEntry(id: String) {
        val list = readLibrary()
        val kept = JSONArray()
        (0 until list.length()).map { list.getJSONObject(it) }.filter { it.optString("id") != id }.forEach { kept.put(it) }
        preferences.edit().putString("library", kept.toString()).apply()
    }

    // Same document gets the same id whether it was picked directly or reached through a folder grant.
    private fun entryId(uri: Uri): String {
        val source = try { "${uri.authority}:${DocumentsContract.getDocumentId(uri)}" } catch (_: Exception) { uri.toString() }
        return java.security.MessageDigest.getInstance("SHA-1").digest(source.toByteArray()).joinToString("") { "%02x".format(it) }.take(16)
    }

    private fun makeCover(id: String, source: File) {
        val target = File(filesDir, "covers/$id.jpg")
        if (target.exists()) return
        try {
            target.parentFile?.mkdirs()
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeFile(source.path, bounds)
            if (bounds.outWidth <= 0) return
            val options = BitmapFactory.Options().apply { inSampleSize = (bounds.outWidth / 360).coerceAtLeast(1) }
            val bitmap = BitmapFactory.decodeFile(source.path, options) ?: return
            FileOutputStream(target).use { bitmap.compress(Bitmap.CompressFormat.JPEG, 80, it) }
            bitmap.recycle()
        } catch (_: Exception) {
            // A missing cover only costs the thumbnail; the library entry still works.
        }
    }

    private val scanning = java.util.concurrent.atomic.AtomicBoolean(false)
    private val coverRunning = java.util.concurrent.atomic.AtomicBoolean(false)

    private val libraryFolderPicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode != Activity.RESULT_OK) return@registerForActivityResult
        val tree = result.data?.data ?: return@registerForActivityResult
        try {
            contentResolver.takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (_: SecurityException) {
            runCatching { contentResolver.takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        }
        val folders = libraryFolders()
        if (folders.none { it == tree }) saveLibraryFolders(folders + tree)
        scanLibraryFolders(listOf(tree))
    }

    private fun libraryFolders(): List<Uri> = try {
        val array = JSONArray(preferences.getString("libraryFolders", "[]"))
        (0 until array.length()).map { Uri.parse(array.getString(it)) }
    } catch (_: Exception) {
        emptyList()
    }

    private fun saveLibraryFolders(folders: List<Uri>) {
        preferences.edit().putString("libraryFolders", JSONArray(folders.map { it.toString() }).toString()).apply()
    }

    private fun ignoredIds(): MutableSet<String> = preferences.getStringSet("libraryIgnored", emptySet())!!.toMutableSet()

    private fun sizeOf(uri: Uri): Long = try {
        if (uri.scheme == "file") File(uri.path.orEmpty()).length() else DocumentFile.fromSingleUri(this, uri)?.length() ?: 0L
    } catch (_: Exception) {
        0L
    }

    // The file's real location where the provider reveals it, so the library can show where a book lives.
    private fun displayPathOf(uri: Uri): String {
        if (uri.scheme == "file") return uri.path.orEmpty()
        return try {
            val id = DocumentsContract.getDocumentId(uri)
            if (uri.authority == "com.android.externalstorage.documents") {
                val volume = id.substringBefore(':')
                val root = if (volume == "primary") Environment.getExternalStorageDirectory().path else "/storage/$volume"
                "$root/${id.substringAfter(':', "")}"
            } else {
                id
            }
        } catch (_: Exception) {
            uri.toString()
        }
    }

    private class ScanChild(val id: String, val name: String, val isDirectory: Boolean, val size: Long)

    // One query per folder; asking a DocumentFile for each property separately costs a query each.
    private fun listChildren(tree: Uri, parentId: String): List<ScanChild> {
        val columns = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE,
            DocumentsContract.Document.COLUMN_SIZE
        )
        val result = ArrayList<ScanChild>()
        contentResolver.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId), columns, null, null, null)?.use { cursor ->
            while (cursor.moveToNext()) {
                result.add(
                    ScanChild(
                        cursor.getString(0),
                        cursor.getString(1).orEmpty(),
                        cursor.getString(2) == DocumentsContract.Document.MIME_TYPE_DIR,
                        if (cursor.isNull(3)) 0L else cursor.getLong(3)
                    )
                )
            }
        }
        return result
    }

    private fun addScannedEntry(tree: Uri, child: ScanChild, id: String): Boolean {
        val uri = DocumentsContract.buildDocumentUriUsingTree(tree, child.id)
        var created = false
        updateEntry(id, create = {
            created = true
            JSONObject().put("id", id).put("page", 0).put("total", 0).put("lastOpened", 0L).put("added", System.currentTimeMillis())
        }) {
            it.put("name", child.name).put("uri", uri.toString()).put("tree", tree.toString())
                .put("size", child.size).put("displayPath", displayPathOf(uri))
            archiveFileOnDisk(uri)?.let { file -> it.put("path", file.absolutePath) }
        }
        return created
    }

    private fun scanLibraryFolders(trees: List<Uri>) {
        if (!scanning.compareAndSet(false, true)) {
            emit("onNativeNotice", "Đang quét thư viện, vui lòng đợi...")
            return
        }
        emit("onNativeNotice", "Đang quét thư mục...")
        Thread {
            var found = 0
            var added = 0
            try {
                val ignored = ignoredIds()
                for (tree in trees) {
                    val pending = ArrayDeque<Pair<String, Int>>()
                    pending.add(DocumentsContract.getTreeDocumentId(tree) to 0)
                    while (pending.isNotEmpty()) {
                        val (folderId, depth) = pending.removeLast()
                        for (child in listChildren(tree, folderId)) {
                            if (child.isDirectory) {
                                if (depth < 5) pending.add(child.id to depth + 1)
                            } else if (archivePattern.matches(child.name)) {
                                found++
                                val id = entryId(DocumentsContract.buildDocumentUriUsingTree(tree, child.id))
                                if (id in ignored) continue
                                if (addScannedEntry(tree, child, id)) {
                                    added++
                                    if (added % 10 == 0) emit("onNativeLibraryChanged")
                                }
                            }
                        }
                    }
                }
                emit("onNativeNotice", "Đã quét xong: tìm thấy $found truyện, thêm mới $added.")
            } catch (error: Exception) {
                emit("onNativeNotice", "Không quét hết được thư mục: ${error.message.orEmpty()}")
            } finally {
                scanning.set(false)
                emit("onNativeLibraryChanged")
                generateMissingCovers()
            }
        }.start()
    }

    // The first image of the archive becomes the cover; RAR needs a real file path because junrar can't seek a URI.
    private fun coverFromArchive(entry: JSONObject) {
        val id = entry.optString("id")
        val name = entry.optString("name")
        val uri = entry.optString("uri").takeIf { it.isNotEmpty() }?.let(Uri::parse)
        val disk = entry.optString("path").takeIf { it.isNotEmpty() }?.let(::File)?.takeIf { hasAllFilesAccess() && it.exists() }
        val temp = File(cacheDir, "cover-$id.tmp")
        try {
            if (name.endsWith(".cbr", true) || name.endsWith(".rar", true)) {
                val file = disk ?: return
                Archive(file).use { rar ->
                    val first = rar.fileHeaders
                        .filter { !it.isDirectory && imagePattern.matches(it.fileName) }
                        .minWithOrNull { a, b -> comparePageNames(a.fileName.replace('\\', '/'), b.fileName.replace('\\', '/')) } ?: return
                    FileOutputStream(temp).use { rar.extractFile(first, it) }
                }
            } else {
                val zip = when {
                    disk != null -> ZipFile(disk)
                    uri != null -> ZipFile(ParcelFileDescriptor.AutoCloseInputStream(contentResolver.openFileDescriptor(uri, "r") ?: return).channel)
                    else -> return
                }
                zip.use {
                    val first = zip.entries.asSequence()
                        .filter { !it.isDirectory && imagePattern.matches(it.name) }
                        .minWithOrNull { a, b -> comparePageNames(a.name, b.name) } ?: return
                    zip.getInputStream(first).use { input -> temp.outputStream().use { input.copyTo(it) } }
                }
            }
            makeCover(id, temp)
        } catch (_: Exception) {
            // No cover is fine: the card falls back to a placeholder until the book is opened.
        } finally {
            temp.delete()
        }
    }

    private fun generateMissingCovers() {
        if (!coverRunning.compareAndSet(false, true)) return
        Thread {
            try {
                val list = readLibrary()
                val missing = (0 until list.length()).map { list.getJSONObject(it) }
                    .filter { !File(filesDir, "covers/${it.optString("id")}.jpg").exists() }
                for (entry in missing) {
                    coverFromArchive(entry)
                    emit("onNativeLibraryChanged")
                }
            } finally {
                coverRunning.set(false)
            }
        }.start()
    }

    // Entries saved before size and path were tracked get them filled in.
    private fun backfillLibraryInfo() {
        val list = readLibrary()
        for (index in 0 until list.length()) {
            val entry = list.getJSONObject(index)
            if (entry.has("displayPath") && entry.has("added")) continue
            val uri = entry.optString("uri").takeIf { it.isNotEmpty() }?.let(Uri::parse) ?: continue
            updateEntry(entry.optString("id")) {
                if (!it.has("added")) it.put("added", it.optLong("lastOpened"))
                if (!it.has("displayPath")) it.put("displayPath", displayPathOf(uri))
                if (it.optLong("size") == 0L) it.put("size", sizeOf(uri))
            }
        }
    }

    private fun migrateLegacyProject() {
        val uriText = preferences.getString("archiveUri", null) ?: return
        val name = preferences.getString("archive", null) ?: return
        val id = entryId(Uri.parse(uriText))
        updateEntry(id, create = { JSONObject().put("id", id).put("page", preferences.getInt("page", 0)).put("total", 0) }) {
            it.put("name", name).put("uri", uriText).put("tree", preferences.getString("tree", null).orEmpty())
                .put("lastOpened", System.currentTimeMillis())
        }
        preferences.edit().remove("archiveUri").remove("archive").remove("tree").remove("project").remove("page").apply()
    }

    private fun startArchive(uri: Uri, name: String, tree: Uri?, libraryId: String = entryId(uri)) {
        currentJsonUri = null
        currentProjectIsMgt = false
        currentArchiveName = name
        currentInternalJsonName = null
        currentArchiveUri = uri
        currentLibraryId = libraryId
        projectTreeUri = tree
        // Opening a book yourself overrides an earlier removal from the library.
        ignoredIds().let { if (libraryId in it) preferences.edit().putStringSet("libraryIgnored", it - libraryId).apply() }
        updateEntry(libraryId, create = { JSONObject().put("id", libraryId).put("page", 0).put("total", 0) }) {
            it.put("name", name).put("tree", tree?.toString().orEmpty()).put("lastOpened", System.currentTimeMillis())
            if (!it.has("added")) it.put("added", System.currentTimeMillis())
            if (uri.scheme == "file") it.put("path", uri.path.orEmpty()) else {
                it.put("uri", uri.toString())
                archiveFileOnDisk(uri)?.let { file -> it.put("path", file.absolutePath) }
            }
        }
        val token = ++loadToken
        Thread { loadProject(uri, name, tree, token, libraryId) }.start()
    }

    private val filePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val uris = if (result.resultCode == Activity.RESULT_OK) {
            val data = result.data
            when {
                pickingFolder && data?.data != null -> {
                    val treeUri = data.data!!
                    contentResolver.takePersistableUriPermission(
                        treeUri,
                        Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    )
                    projectTreeUri = treeUri
                    currentArchiveUri = null
                    currentArchiveName = null
                    currentLibraryId = null
                    currentJsonUri = null
                    currentProjectIsMgt = false
                    val tree = DocumentFile.fromTreeUri(this, treeUri)
                    val listing = tree?.listFiles()?.filter { it.isFile }.orEmpty()
                    val mgtFiles = listing.filter { Mgt.isMgtName(it.name) }
                    folderMgtUri = (mgtFiles.firstOrNull { it.name.equals("${tree?.name}.mgt", true) }
                        ?: mgtFiles.minByOrNull { it.name.orEmpty().lowercase() })?.uri
                    listing.map { it.uri }.toTypedArray()
                }
                data?.clipData != null -> Array(data.clipData!!.itemCount) { index ->
                    data.clipData!!.getItemAt(index).uri
                }
                data?.data != null -> arrayOf(data.data!!)
                else -> emptyArray()
            }
        } else {
            emptyArray()
        }
        filePathCallback?.onReceiveValue(uris)
        filePathCallback = null
    }

    // The page picks the language and tells us through setLanguage; native toasts follow it.
    private fun uiText(vietnamese: String, english: String): String =
        if (preferences.getString("language", "vi") == "en") english else vietnamese

    private fun installedVersion(): String = try {
        packageManager.getPackageInfo(packageName, 0).versionName ?: "0"
    } catch (_: Exception) {
        "0"
    }

    private fun launchInstaller(apk: File) {
        val uri = FileProvider.getUriForFile(this, "$packageName.files", apk)
        try {
            startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            })
        } catch (_: Exception) {
            Toast.makeText(this, uiText("Không mở được trình cài đặt. Hãy tải APK thủ công từ trang GitHub.", "Could not open the installer. Download the APK manually from GitHub."), Toast.LENGTH_LONG).show()
        }
    }

    private fun emit(function: String, vararg args: String) {
        val arguments = args.joinToString(",") { JSONObject.quote(it) }
        runOnUiThread {
            // A load thread can outlive the activity (rotation, renderer restart); a dead WebView must not take the app down.
            if (isFinishing || isDestroyed) return@runOnUiThread
            try {
                webView.evaluateJavascript("window.$function($arguments)", null)
            } catch (_: Exception) {
            }
        }
    }

    private fun emitFont(name: String, bytes: ByteArray) {
        emit("onNativeFont", name, android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP))
    }

    private fun loadProject(archiveUri: Uri, archiveName: String, tree: Uri?, token: Int, libraryId: String) {
        var descriptor: ParcelFileDescriptor? = null
        activeLoads.incrementAndGet()
        try {
            val files = tree?.let { DocumentFile.fromTreeUri(this, it) }?.listFiles()?.filter { it.isFile }.orEmpty()
            // Sidecar files only count when the granted folder really contains this archive.
            val sidecarFiles = if (files.any { it.name == archiveName }) files else emptyList()
            val key = libraryId
            val savedPage = libraryEntry(libraryId)?.optInt("page", 0) ?: 0
            updateEntry(libraryId) {
                if (it.optLong("size") == 0L) it.put("size", sizeOf(archiveUri))
                it.put("displayPath", displayPathOf(archiveUri))
            }
            val baseName = archiveName.substringBeforeLast('.')
            // A manually chosen or previously saved JSON wins over the archive's own and the one beside it.
            val chosenJson: Pair<Uri, String>? = (preferences.getString("json:$libraryId", null) ?: preferences.getString("json:$archiveUri", null))?.let(Uri::parse)
                ?.takeIf { canRead(it) }
                ?.let { it to (it.path?.substringAfterLast('/')?.takeIf { _ -> it.scheme == "file" } ?: DocumentFile.fromSingleUri(this, it)?.name ?: "$baseName.json") }
            val externalJson: Pair<Uri, String>? = chosenJson
                ?: (sidecarFiles.firstOrNull { it.name.equals("$baseName.mgt", true) }
                    ?: sidecarFiles.firstOrNull { it.name.equals("$baseName.json", true) }
                    ?: sidecarFiles.firstOrNull { it.name?.endsWith(".json", true) == true })?.let { it.uri to it.name.orEmpty() }
                ?: findSiblingJson(archiveUri, "$baseName.mgt")
                ?: findSiblingJson(archiveUri, "$baseName.json")
            File(cacheDir, "reader").listFiles()?.forEach { it.deleteRecursively() }
            val destination = File(cacheDir, "reader/${System.currentTimeMillis()}").apply { mkdirs() }
            val archiveFile = File(destination, "source.${archiveName.substringAfterLast('.').lowercase()}")
            fun copyArchive() {
                contentResolver.openInputStream(archiveUri)?.use { input -> archiveFile.outputStream().use { input.copyTo(it) } }
                    ?: error("Không đọc được file nén")
            }

            fun publish(names: List<String>, internalJsonName: String?, internalJson: String?, extract: (String, File) -> Unit) {
                var mgtFonts: List<Pair<String, ByteArray>> = emptyList()
                var layerUrls: Map<String, String> = emptyMap()
                val externalText = externalJson?.let { (uri, name) ->
                    if (Mgt.isMgtName(name)) readMgt(uri)?.also { layerUrls = it.layerUrls; mgtFonts = it.fonts }?.json
                    else contentResolver.openInputStream(uri)?.bufferedReader()?.use { reader -> reader.readText() }
                }
                val useExternal = externalText != null && (chosenJson != null || internalJson == null || Mgt.isMgtName(externalJson?.second))
                val json = if (useExternal) externalText else internalJson
                val availableImages = names.filter { imagePattern.matches(it) }.sortedWith(::comparePageNames)
                val pageList = if (json?.trimStart()?.startsWith("[") == true) JSONArray(json) else json?.let { JSONObject(it).optJSONArray("pages") }
                val jsonOrder = (0 until (pageList?.length() ?: 0)).mapNotNull { index ->
                    val page = pageList?.optJSONObject(index) ?: return@mapNotNull null
                    page.optString("filename").ifEmpty { page.optString("image", page.optString("image_path")) }
                }
                val ordered = jsonOrder.mapNotNull { filename ->
                    availableImages.firstOrNull { it.equals(filename, true) }
                        ?: availableImages.firstOrNull { it.substringAfterLast('/') == filename.substringAfterLast('/') }
                }.distinct()
                val images = ordered + availableImages.filter { it !in ordered }
                updateEntry(libraryId) { it.put("total", images.size) }
                val payload = JSONObject().put("key", key).put("name", archiveName)
                    .put("json", json).put("jsonName", if (useExternal) externalJson?.second else internalJsonName?.substringAfterLast('/'))
                    .put("savedIndex", savedPage)
                    .put("files", JSONArray().apply { images.forEach { put(JSONObject().put("name", it)) } })
                if (token != loadToken) return
                emit("onNativeProject", payload.toString())
                if (useExternal && layerUrls.isNotEmpty()) emit("onNativeLayers", JSONObject(layerUrls).toString())
                if (useExternal) mgtFonts.forEach { (fontName, bytes) -> emitFont(fontName, bytes) }
                if (token == loadToken) currentInternalJsonName = internalJsonName
                currentJsonUri = if (useExternal) externalJson?.first else null
                currentProjectIsMgt = useExternal && Mgt.isMgtName(externalJson?.second)
                val fontPattern = Regex(".*\\.(ttf|otf|woff2?)$", RegexOption.IGNORE_CASE)
                sidecarFiles.filter { fontPattern.matches(it.name.orEmpty()) }.forEach { font ->
                    contentResolver.openInputStream(font.uri)?.use { emitFont(font.name.orEmpty(), it.readBytes()) }
                }
                if (sidecarFiles.isEmpty()) {
                    archiveFileOnDisk(archiveUri)?.parentFile?.listFiles()?.filter { fontPattern.matches(it.name) }?.forEach { emitFont(it.name, it.readBytes()) }
                }
                names.filter { fontPattern.matches(it) }.forEach { name ->
                    val output = File(destination, "font_${name.substringAfterLast('/')}")
                    extract(name, output)
                    emitFont(name.substringAfterLast('/'), output.readBytes())
                }
                val center = savedPage.coerceIn(0, (images.size - 1).coerceAtLeast(0))
                val order = listOf(center, center - 1, center + 1).filter { it in images.indices } + images.indices.filter { it !in center - 1..center + 1 }
                order.forEach { index ->
                    if (token != loadToken) return
                    val name = images[index]
                    val extension = name.substringAfterLast('.', "jpg").lowercase()
                    val output = File(destination, "page_${index}.$extension")
                    extract(name, output)
                    if (index == 0) makeCover(libraryId, output)
                    val uri = FileProvider.getUriForFile(this, "$packageName.files", output)
                    emit("onNativeImage", name, uri.toString())
                }
            }

            if (archiveName.endsWith(".cbr", true) || archiveName.endsWith(".rar", true)) {
                copyArchive()
                Archive(archiveFile).use { rar ->
                    val headers = rar.fileHeaders.filter { !it.isDirectory }
                    val jsonHeader = headers.firstOrNull { it.fileName.equals("$baseName.json", true) }
                        ?: headers.firstOrNull { it.fileName.endsWith(".json", true) }
                    val json = jsonHeader?.let { header ->
                        val output = java.io.ByteArrayOutputStream()
                        rar.extractFile(header, output)
                        output.toString(Charsets.UTF_8.name())
                    }
                    publish(headers.map { it.fileName }, jsonHeader?.fileName, json) { name, output ->
                        FileOutputStream(output).use { stream -> rar.extractFile(headers.first { it.fileName == name }, stream) }
                    }
                }
            } else {
                // Seek straight into the ZIP's central directory; copying the whole file first is what made big CBZ slow.
                descriptor = try { contentResolver.openFileDescriptor(archiveUri, "r") } catch (_: Exception) { null }
                val channel = descriptor?.let { runCatching { FileInputStream(it.fileDescriptor).channel.also { c -> c.position(0) } }.getOrNull() }
                val zip = if (channel != null) ZipFile(channel) else { copyArchive(); ZipFile(archiveFile) }
                zip.use {
                    val entries = zip.entries.asSequence().filter { !it.isDirectory }.toList()
                    val jsonEntry = entries.firstOrNull { it.name.equals("$baseName.json", true) }
                        ?: entries.firstOrNull { it.name.endsWith(".json", true) }
                    val json = jsonEntry?.let { zip.getInputStream(it).bufferedReader().use { reader -> reader.readText() } }
                    publish(entries.map { it.name }, jsonEntry?.name, json) { name, output ->
                        zip.getInputStream(zip.getEntry(name)).use { input -> output.outputStream().use { input.copyTo(it) } }
                    }
                }
            }
        } catch (error: Exception) {
            if (token == loadToken) emit("onNativeError", "Không thể mở truyện: ${error.message.orEmpty()}")
        } finally {
            descriptor?.close()
            activeLoads.decrementAndGet()
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        webView = WebView(this)
        setContentView(webView)

        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.settings.allowFileAccess = true
        webView.settings.allowContentAccess = true
        webView.settings.cacheMode = WebSettings.LOAD_DEFAULT
        webView.settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
        // Pinch-to-zoom is implemented in JS against the canvas; disable WebView's own page zoom so it doesn't fight with it.
        webView.settings.setSupportZoom(false)
        webView.settings.builtInZoomControls = false
        webView.settings.displayZoomControls = false
        webView.settings.useWideViewPort = true
        webView.settings.loadWithOverviewMode = true
        webView.addJavascriptInterface(WebAppBridge(), "AndroidBridge")

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView,
                filePathCallback: ValueCallback<Array<Uri>>,
                fileChooserParams: FileChooserParams
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                // The app only ever asks for a project folder, so always use the tree picker.
                pickingFolder = true

                filePicker.launch(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE))
                return true
            }
        }
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                return false
            }

            // Without this a renderer crash (usually out of memory) takes the whole app down; restart with a fresh WebView.
            @RequiresApi(Build.VERSION_CODES.O)
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                Toast.makeText(this@MainActivity, uiText("Trang hiển thị bị lỗi bộ nhớ, đã tải lại ứng dụng.", "The page view ran out of memory, so the app was reloaded."), Toast.LENGTH_LONG).show()
                recreate()
                return true
            }
        }

        webView.loadUrl("file:///android_asset/index.html")
        migrateLegacyProject()
        Thread {
            backfillLibraryInfo()
            generateMissingCovers()
        }.start()
        requestAllFilesAccess()
    }

    override fun onDestroy() {
        loadToken++
        (webView.parent as? android.view.ViewGroup)?.removeView(webView)
        webView.destroy()
        super.onDestroy()
    }

    override fun onBackPressed() {
        // The page decides: close a dialog, or leave the reader for the library; only then exit.
        webView.evaluateJavascript("window.handleBack ? window.handleBack() : false") { handled ->
            if (handled != "true") super.onBackPressed()
        }
    }
}
