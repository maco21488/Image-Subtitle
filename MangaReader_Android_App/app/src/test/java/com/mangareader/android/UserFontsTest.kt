package com.mangareader.android

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class UserFontsTest {
    @get:Rule val folder = TemporaryFolder()

    private fun ttf(fill: Byte) = byteArrayOf(0, 1, 0, 0) + ByteArray(200) { fill }

    @Test fun keepsOnlyTheFileNameOfAnImportedFont() {
        assertEquals("Comic Neue.ttf", UserFonts.safeName("Download/../Comic Neue.ttf"))
        assertEquals("a_b.otf", UserFonts.safeName("a?b.otf"))
        assertEquals("hidden.ttf", UserFonts.safeName(".hidden.ttf"))
    }

    @Test fun savesAFontAndReadsItBack() {
        val dir = File(folder.root, "user_fonts")
        val bytes = ttf(7)

        assertEquals("HL-Comic.ttf", UserFonts.save(dir, "HL-Comic.ttf", bytes))

        val fonts = UserFonts.read(dir)
        assertEquals(listOf("HL-Comic.ttf"), fonts.map { it.first })
        assertArrayEquals(bytes, fonts.single().second)
    }

    @Test fun refusesFilesThatAreNotFonts() {
        val dir = File(folder.root, "user_fonts")

        assertNull(UserFonts.save(dir, "notes.ttf", "just text, not a font".toByteArray()))
        assertNull(UserFonts.save(dir, "font.txt", ttf(1)))
        assertTrue(UserFonts.read(dir).isEmpty())
    }

    @Test fun theSameFontIsStoredOnceAndAnotherWithTheSameNameKeepsBoth() {
        val dir = File(folder.root, "user_fonts")

        assertEquals("a.ttf", UserFonts.save(dir, "a.ttf", ttf(1)))
        assertEquals("a.ttf", UserFonts.save(dir, "a.ttf", ttf(1)))
        assertEquals("a-2.ttf", UserFonts.save(dir, "a.ttf", ttf(2)))

        assertEquals(listOf("a-2.ttf", "a.ttf"), UserFonts.read(dir).map { it.first })
    }
}
