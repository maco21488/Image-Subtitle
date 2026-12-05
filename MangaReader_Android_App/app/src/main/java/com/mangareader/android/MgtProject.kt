package com.mangareader.android

import org.apache.commons.compress.archivers.zip.ZipFile
import java.io.File

// MangaText (.mgt): a zip with the combined project (project.json) and the inpaint layer of each page
// (inpaint/<page>.webp; files from older editors hold .png). The layers are drawn under the masks and text.
object Mgt {
    const val PROJECT_ENTRY = "project.json"
    private const val LAYER_PREFIX = "inpaint/"
    private const val FONT_PREFIX = "fonts/"
    private val FONT_NAME = Regex(".*\\.(ttf|otf|woff2?)$", RegexOption.IGNORE_CASE)

    fun isMgtName(name: String?): Boolean = name?.endsWith(".mgt", ignoreCase = true) == true

    // The fonts an older editor packed into the archive (new files carry none): file name -> bytes.
    fun readFonts(zip: ZipFile): List<Pair<String, ByteArray>> =
        zip.entries.asSequence()
            .filter { !it.isDirectory && it.name.startsWith(FONT_PREFIX) && FONT_NAME.matches(it.name) }
            .map { entry -> entry.name.substringAfterLast('/') to zip.getInputStream(entry).use { it.readBytes() } }
            .toList()

    fun readProject(zip: ZipFile): String? =
        zip.getEntry(PROJECT_ENTRY)?.let { entry -> zip.getInputStream(entry).bufferedReader(Charsets.UTF_8).use { it.readText() } }

    // Entry name -> extracted file. Files are named by position, so an odd page name can never leave [directory].
    fun extractLayers(zip: ZipFile, directory: File): Map<String, File> {
        directory.mkdirs()
        val extracted = linkedMapOf<String, File>()
        zip.entries.asSequence()
            .filter { !it.isDirectory && it.name.startsWith(LAYER_PREFIX) }
            .forEachIndexed { index, entry ->
                val extension = entry.name.substringAfterLast('.', "webp").lowercase().filter { it.isLetterOrDigit() }.ifEmpty { "webp" }
                val file = File(directory, "layer_$index.$extension")
                zip.getInputStream(entry).use { input -> file.outputStream().use { input.copyTo(it) } }
                extracted[entry.name] = file
            }
        return extracted
    }
}
