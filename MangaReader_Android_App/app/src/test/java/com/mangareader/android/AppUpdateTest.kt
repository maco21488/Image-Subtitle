package com.mangareader.android

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppUpdateTest {
    @Test fun parsesVersionsWithAndWithoutPrefix() {
        assertEquals(listOf(0, 3, 0), AppUpdate.parseVersion("v0.3.0"))
        assertEquals(listOf(1, 10), AppUpdate.parseVersion("1.10"))
        assertEquals(emptyList<Int>(), AppUpdate.parseVersion("beta"))
    }

    @Test fun comparesVersionsNumericallyAndIgnoresTrailingZeros() {
        assertTrue(AppUpdate.isNewer("v0.10.0", "0.9.0"))
        assertTrue(AppUpdate.isNewer("1.0.1", "1.0"))
        assertFalse(AppUpdate.isNewer("v1.0.0", "1.0"))
        assertFalse(AppUpdate.isNewer("v0.2.0", "0.3.0"))
        assertFalse(AppUpdate.isNewer("nightly", "0.3.0"))
    }

    @Test fun onlyTrustsHttpsGitHubHosts() {
        assertTrue(AppUpdate.isTrustedUrl("https://github.com/maco21488/Image-Subtitle/releases/download/v1/a.apk"))
        assertTrue(AppUpdate.isTrustedUrl("https://objects.githubusercontent.com/x"))
        assertFalse(AppUpdate.isTrustedUrl("http://github.com/x"))
        assertFalse(AppUpdate.isTrustedUrl("https://github.com.evil.example/x"))
        assertFalse(AppUpdate.isTrustedUrl("not a url"))
    }

    @Test fun recognisesTheAndroidApkAsset() {
        assertTrue(AppUpdate.isApkName("MangaReader-android-v0.3.0.apk"))
        assertFalse(AppUpdate.isApkName("MangaReader-win64-v0.3.0.zip"))
    }
}
