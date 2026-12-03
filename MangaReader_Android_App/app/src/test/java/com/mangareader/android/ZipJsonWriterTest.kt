package com.mangareader.android

import org.apache.commons.compress.archivers.zip.ZipFile
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class ZipJsonWriterTest {
    @get:Rule val folder = TemporaryFolder()

    private val page1 = ByteArray(5000) { (it % 251).toByte() }
    private val page2 = ByteArray(300) { 7 }

    private fun makeZip(withJson: Boolean): File {
        val file = folder.newFile("book.cbz")
        ZipOutputStream(file.outputStream()).use { zip ->
            zip.putNextEntry(ZipEntry("001.jpg")); zip.write(page1); zip.closeEntry()
            zip.putNextEntry(ZipEntry("ch\u01b0\u01a1ng/002.jpg").apply { method = ZipEntry.STORED; size = page2.size.toLong(); compressedSize = size; crc = java.util.zip.CRC32().also { it.update(page2) }.value })
            zip.write(page2); zip.closeEntry()
            if (withJson) { zip.putNextEntry(ZipEntry("book.json")); zip.write("old".toByteArray()); zip.closeEntry() }
        }
        return file
    }

    private fun rewrite(source: File, entry: String, text: String): File {
        val out = folder.newFile()
        ZipFile(source).use { writeZipWithEntry(it, out, entry, text) }
        return out
    }

    @Test fun addsJsonAndKeepsEveryOtherEntryByteForByte() {
        val out = rewrite(makeZip(withJson = false), "book.json", "{\"pages\":[]}")
        ZipFile(out).use { zip ->
            assertEquals(3, zip.entries.asSequence().count())
            assertArrayEquals(page1, zip.getInputStream(zip.getEntry("001.jpg")).readBytes())
            assertArrayEquals(page2, zip.getInputStream(zip.getEntry("ch\u01b0\u01a1ng/002.jpg")).readBytes())
            assertEquals("{\"pages\":[]}", zip.getInputStream(zip.getEntry("book.json")).readBytes().toString(Charsets.UTF_8))
        }
        assertTrue(zipHasEntry(out, 3, "book.json", "{\"pages\":[]}"))
    }

    @Test fun replacesAnExistingJsonInsteadOfDuplicatingIt() {
        val out = rewrite(makeZip(withJson = true), "book.json", "new \u00e1\u1ea3")
        ZipFile(out).use { zip ->
            assertEquals(3, zip.entries.asSequence().count())
            assertEquals(1, zip.entries.asSequence().count { it.name == "book.json" })
            assertEquals("new \u00e1\u1ea3", zip.getInputStream(zip.getEntry("book.json")).readBytes().toString(Charsets.UTF_8))
        }
    }

    @Test fun verificationRejectsAWrongCountOrWrongText() {
        val out = rewrite(makeZip(withJson = false), "book.json", "x")
        assertTrue(!zipHasEntry(out, 4, "book.json", "x"))
        assertTrue(!zipHasEntry(out, 3, "book.json", "y"))
    }

    @Test fun aNewProjectZipHoldsOnlyItsProjectJson() {
        val out = folder.newFile("new.mgt")
        writeZipWithOnlyEntry(out, Mgt.PROJECT_ENTRY, "{\"pages\":[]}")
        assertTrue(zipHasEntry(out, 1, Mgt.PROJECT_ENTRY, "{\"pages\":[]}"))
    }
}
