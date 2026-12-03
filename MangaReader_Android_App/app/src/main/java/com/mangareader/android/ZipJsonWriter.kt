package com.mangareader.android

import org.apache.commons.compress.archivers.zip.ZipArchiveEntry
import org.apache.commons.compress.archivers.zip.ZipArchiveOutputStream
import org.apache.commons.compress.archivers.zip.ZipFile
import java.io.File

// Entries are copied still compressed, so rewriting a large archive costs I/O but no recompression.
fun writeZipWithEntry(source: ZipFile, output: File, entryName: String, text: String) {
    ZipArchiveOutputStream(output).use { zip ->
        for (entry in source.entries.asSequence()) {
            if (entry.name == entryName) continue
            zip.addRawArchiveEntry(entry, source.getRawInputStream(entry))
        }
        zip.putArchiveEntry(ZipArchiveEntry(entryName).apply { method = ZipArchiveEntry.DEFLATED })
        zip.write(text.toByteArray(Charsets.UTF_8))
        zip.closeArchiveEntry()
    }
}

// A zip holding just this one entry: the first save of a project that has no .mgt yet.
fun writeZipWithOnlyEntry(output: File, entryName: String, text: String) {
    ZipArchiveOutputStream(output).use { zip ->
        zip.putArchiveEntry(ZipArchiveEntry(entryName).apply { method = ZipArchiveEntry.DEFLATED })
        zip.write(text.toByteArray(Charsets.UTF_8))
        zip.closeArchiveEntry()
    }
}

fun zipHasEntry(file: File, expectedEntries: Int, entryName: String, text: String): Boolean =
    ZipFile(file).use { zip ->
        zip.entries.asSequence().count() == expectedEntries &&
            zip.getEntry(entryName)?.let { zip.getInputStream(it).readBytes().toString(Charsets.UTF_8) == text } == true
    }
