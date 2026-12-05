package com.mangareader.android

import java.io.File

// Fonts the user imported. Each is copied once into the app's private storage and loaded at every start. The reader
// never writes a font into a project, so a font file only ever lives on the phone of the person who owns it.
object UserFonts {
    // Fonts travel to the page as base64 text, so a huge file would exhaust memory long before it was useful.
    const val MAX_BYTES = 20L * 1024 * 1024
    private val FONT_NAME = Regex(".*\\.(ttf|otf|woff2?)$", RegexOption.IGNORE_CASE)
    // TrueType, Apple TrueType, OpenType/CFF, collections, WOFF, WOFF2.
    private val SIGNATURES = listOf(
        byteArrayOf(0, 1, 0, 0), "true".toByteArray(), "OTTO".toByteArray(),
        "ttcf".toByteArray(), "wOFF".toByteArray(), "wOF2".toByteArray(),
    )

    fun isFontName(name: String?): Boolean = name != null && FONT_NAME.matches(name)

    // A file name that can never leave the folder it is saved in.
    fun safeName(name: String): String =
        name.substringAfterLast('/').substringAfterLast('\\').replace(Regex("[^A-Za-z0-9._ -]"), "_").trim().trimStart('.')

    private fun looksLikeFont(bytes: ByteArray): Boolean =
        bytes.size >= 4 && SIGNATURES.any { signature -> signature.indices.all { bytes[it] == signature[it] } }

    // The stored file name, or null when the bytes are not a font. The same font imported twice is stored once; a
    // different font with the same file name gets a numbered name instead of replacing the first.
    fun save(directory: File, name: String, bytes: ByteArray): String? {
        val base = safeName(name)
        if (!isFontName(base) || bytes.size.toLong() > MAX_BYTES || !looksLikeFont(bytes)) return null
        directory.mkdirs()
        val stem = base.substringBeforeLast('.')
        val extension = base.substringAfterLast('.')
        var target = File(directory, base)
        var number = 2
        while (target.exists() && !target.readBytes().contentEquals(bytes)) {
            target = File(directory, "$stem-$number.$extension")
            number++
        }
        if (!target.exists()) target.writeBytes(bytes)
        return target.name
    }

    fun read(directory: File): List<Pair<String, ByteArray>> =
        directory.listFiles().orEmpty()
            .filter { it.isFile && isFontName(it.name) }
            .sortedBy { it.name.lowercase() }
            .map { it.name to it.readBytes() }
}
