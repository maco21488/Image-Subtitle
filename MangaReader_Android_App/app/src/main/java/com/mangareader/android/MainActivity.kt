package com.mangareader.android

import android.annotation.SuppressLint
import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.Settings
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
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
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
                }
                archivePicker.launch(intent)
            }
        }

        @JavascriptInterface
        fun restoreProject() {
            val archiveUri = preferences.getString("archiveUri", null)?.let(Uri::parse) ?: return
            val name = preferences.getString("archive", null) ?: return
            val tree = preferences.getString("tree", null)?.let(Uri::parse)
            val granted = contentResolver.persistedUriPermissions.filter { it.isReadPermission }.map { it.uri }
            if (archiveUri !in granted && tree !in granted) return
            startArchive(archiveUri, name, tree?.takeIf { it in granted })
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
        fun setReadingPosition(index: Int) {
            preferences.edit().putInt("page", index).apply()
        }

        @JavascriptInterface
        fun saveProject(json: String, filename: String): Boolean {
            currentJsonUri?.let { if (writeJson(it, json)) return true }
            val archiveUri = currentArchiveUri
            if (archiveUri != null) {
                val target = archiveFileOnDisk(archiveUri)?.parentFile?.let { File(it, filename) }
                if (target != null && writeJson(Uri.fromFile(target), json)) {
                    currentJsonUri = Uri.fromFile(target)
                    preferences.edit().putString("json:$archiveUri", currentJsonUri.toString()).apply()
                    return true
                }
            }
            val treeUri = projectTreeUri ?: return false
            return try {
                val dir = DocumentFile.fromTreeUri(this@MainActivity, treeUri) ?: return false
                val target = dir.findFile(filename) ?: dir.createFile("application/json", filename) ?: return false
                contentResolver.openOutputStream(target.uri, "wt")?.use { stream ->
                    stream.write(json.toByteArray(Charsets.UTF_8))
                } ?: return false
                true
            } catch (e: Exception) {
                false
            }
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
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (_: SecurityException) {
            // Provider doesn't offer persistable grants; the archive just won't reopen at next launch.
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
        currentArchiveUri?.let { preferences.edit().putString("json:$it", uri.toString()).apply() }
        emit("onNativeJson", DocumentFile.fromSingleUri(this, uri)?.name ?: "project.json", text)
    }

    private fun canRead(uri: Uri): Boolean = try {
        contentResolver.openInputStream(uri)?.use { true } ?: false
    } catch (_: Exception) {
        false
    }

    private fun writeJson(uri: Uri, text: String): Boolean = try {
        if (uri.scheme == "file") {
            File(uri.path!!).writeText(text)
            true
        } else {
            contentResolver.openOutputStream(uri, "wt")?.use { it.write(text.toByteArray(Charsets.UTF_8)); true } ?: false
        }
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

    private fun startArchive(uri: Uri, name: String, tree: Uri?) {
        currentJsonUri = null
        val key = uri.toString()
        if (preferences.getString("project", null) != key) {
            preferences.edit().putInt("page", 0).putString("project", key).apply()
        }
        preferences.edit().putString("archiveUri", key).putString("archive", name).putString("tree", tree?.toString()).apply()
        currentArchiveUri = uri
        projectTreeUri = tree
        val token = ++loadToken
        Thread { loadProject(uri, name, tree, token) }.start()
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
                    currentJsonUri = null
                    DocumentFile.fromTreeUri(this, treeUri)
                        ?.listFiles()
                        ?.filter { it.isFile }
                        ?.mapNotNull { it.uri }
                        ?.toTypedArray()
                        ?: emptyArray()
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

    private fun emit(function: String, vararg args: String) {
        val arguments = args.joinToString(",") { JSONObject.quote(it) }
        runOnUiThread { webView.evaluateJavascript("window.$function($arguments)", null) }
    }

    private fun emitFont(name: String, bytes: ByteArray) {
        emit("onNativeFont", name, android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP))
    }

    private fun loadProject(archiveUri: Uri, archiveName: String, tree: Uri?, token: Int) {
        var descriptor: ParcelFileDescriptor? = null
        try {
            val files = tree?.let { DocumentFile.fromTreeUri(this, it) }?.listFiles()?.filter { it.isFile }.orEmpty()
            // Sidecar files only count when the granted folder really contains this archive.
            val sidecarFiles = if (files.any { it.name == archiveName }) files else emptyList()
            val key = archiveUri.toString()
            val baseName = archiveName.substringBeforeLast('.')
            // A manually chosen or previously saved JSON wins over the archive's own and the one beside it.
            val chosenJson: Pair<Uri, String>? = preferences.getString("json:$archiveUri", null)?.let(Uri::parse)
                ?.takeIf { canRead(it) }
                ?.let { it to (it.path?.substringAfterLast('/')?.takeIf { _ -> it.scheme == "file" } ?: DocumentFile.fromSingleUri(this, it)?.name ?: "$baseName.json") }
            val externalJson: Pair<Uri, String>? = chosenJson
                ?: (sidecarFiles.firstOrNull { it.name.equals("$baseName.json", true) }
                    ?: sidecarFiles.firstOrNull { it.name?.endsWith(".json", true) == true })?.let { it.uri to it.name.orEmpty() }
                ?: findSiblingJson(archiveUri, "$baseName.json")
            File(cacheDir, "reader").listFiles()?.forEach { it.deleteRecursively() }
            val destination = File(cacheDir, "reader/${System.currentTimeMillis()}").apply { mkdirs() }
            val archiveFile = File(destination, "source.${archiveName.substringAfterLast('.').lowercase()}")
            fun copyArchive() {
                contentResolver.openInputStream(archiveUri)?.use { input -> archiveFile.outputStream().use { input.copyTo(it) } }
                    ?: error("Không đọc được file nén")
            }

            fun publish(names: List<String>, internalJsonName: String?, internalJson: String?, extract: (String, File) -> Unit) {
                val externalText = externalJson?.let { contentResolver.openInputStream(it.first)?.bufferedReader()?.use { reader -> reader.readText() } }
                val useExternal = externalText != null && (chosenJson != null || internalJson == null)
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
                val payload = JSONObject().put("key", key).put("name", archiveName)
                    .put("json", json).put("jsonName", if (useExternal) externalJson?.second else internalJsonName?.substringAfterLast('/'))
                    .put("savedIndex", preferences.getInt("page", 0))
                    .put("files", JSONArray().apply { images.forEach { put(JSONObject().put("name", it)) } })
                if (token != loadToken) return
                emit("onNativeProject", payload.toString())
                currentJsonUri = if (useExternal) externalJson?.first else null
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
                val center = preferences.getInt("page", 0).coerceIn(0, (images.size - 1).coerceAtLeast(0))
                val order = listOf(center, center - 1, center + 1).filter { it in images.indices } + images.indices.filter { it !in center - 1..center + 1 }
                order.forEach { index ->
                    if (token != loadToken) return
                    val name = images[index]
                    val extension = name.substringAfterLast('.', "jpg").lowercase()
                    val output = File(destination, "page_${index}.$extension")
                    extract(name, output)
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
        }

        webView.loadUrl("file:///android_asset/index.html")
        requestAllFilesAccess()
    }

    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            super.onBackPressed()
        }
    }
}
