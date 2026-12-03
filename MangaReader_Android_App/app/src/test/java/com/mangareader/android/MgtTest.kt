package com.mangareader.android

import org.apache.commons.compress.archivers.zip.ZipFile
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class MgtTest {
    @get:Rule val folder = TemporaryFolder()

    private val webp = ByteArray(2000) { (it % 97).toByte() }
    private val png = ByteArray(300) { 5 }
    private val font = ByteArray(500) { (it % 13).toByte() }
    private val project = "{\"type\":\"combined_project\",\"pages\":[{\"filename\":\"p1.png\",\"clean_layer\":\"inpaint/p1.png.webp\"}]}"

    private fun makeMgt(withProject: Boolean = true): File {
        val file = folder.newFile("book.mgt")
        ZipOutputStream(file.outputStream()).use { zip ->
            if (withProject) { zip.putNextEntry(ZipEntry("project.json")); zip.write(project.toByteArray()); zip.closeEntry() }
            zip.putNextEntry(ZipEntry("inpaint/p1.png.webp")); zip.write(webp); zip.closeEntry()
            zip.putNextEntry(ZipEntry("inpaint/old page.png.png")); zip.write(png); zip.closeEntry()
            zip.putNextEntry(ZipEntry("fonts/readme.txt")); zip.write("x".toByteArray()); zip.closeEntry()
            zip.putNextEntry(ZipEntry("fonts/Comic Neue.TTF")); zip.write(font); zip.closeEntry()
        }
        return file
    }

    @Test fun recognisesMgtFileNames() {
        assertTrue(Mgt.isMgtName("Tap 01.mgt"))
        assertTrue(Mgt.isMgtName("TAP.MGT"))
        assertFalse(Mgt.isMgtName("Tap 01.json"))
        assertFalse(Mgt.isMgtName("book.cbz"))
        assertFalse(Mgt.isMgtName(null))
    }

    @Test fun readsTheProjectJson() {
        ZipFile(makeMgt()).use { assertEquals(project, Mgt.readProject(it)) }
    }

    @Test fun aZipWithoutProjectJsonIsNotAProject() {
        ZipFile(makeMgt(withProject = false)).use { assertNull(Mgt.readProject(it)) }
    }

    @Test fun readsThePackedFontsAndNothingElse() {
        val fonts = ZipFile(makeMgt()).use { Mgt.readFonts(it) }

        assertEquals(listOf("Comic Neue.TTF"), fonts.map { it.first })
        assertArrayEquals(font, fonts.single().second)
    }

    @Test fun extractsEveryLayerImageAndNothingElse() {
        val target = File(folder.root, "layers")
        val files = ZipFile(makeMgt()).use { Mgt.extractLayers(it, target) }

        assertEquals(setOf("inpaint/p1.png.webp", "inpaint/old page.png.png"), files.keys)
        assertArrayEquals(webp, files.getValue("inpaint/p1.png.webp").readBytes())
        assertArrayEquals(png, files.getValue("inpaint/old page.png.png").readBytes())
        assertTrue(files.values.all { it.parentFile == target })
        assertEquals(setOf("webp", "png"), files.values.map { it.extension }.toSet())
    }

    @Test fun savingTheProjectKeepsTheLayersByteForByte() {
        val source = makeMgt()
        val out = folder.newFile("saved.mgt")
        val edited = "{\"pages\":[]}"
        ZipFile(source).use { writeZipWithEntry(it, out, Mgt.PROJECT_ENTRY, edited) }

        ZipFile(out).use { zip ->
            assertEquals(edited, Mgt.readProject(zip))
            assertArrayEquals(webp, zip.getInputStream(zip.getEntry("inpaint/p1.png.webp")).readBytes())
            assertArrayEquals(font, Mgt.readFonts(zip).single().second)
            assertEquals(1, zip.entries.asSequence().count { it.name == "project.json" })
        }
        assertTrue(zipHasEntry(out, 5, Mgt.PROJECT_ENTRY, edited))
    }
}
