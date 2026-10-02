# MangaReader Android APK Project

This folder contains a standalone Android project for a mobile app that loads a manga reader UI and runs as a native Android app.

## Project structure

- `app/` — Android app module
- `build.gradle.kts` — root Gradle config
- `settings.gradle.kts` — project settings
- `gradle.properties` — Gradle options

## Important status

The project was scaffolded successfully, but an actual APK file cannot be generated in this environment yet because the Android SDK/command-line tools are not installed on the machine.

## To generate the APK on a Windows machine

1. Install Android Studio and Android SDK.
2. Open Android Studio.
3. Go to Tools > SDK Manager.
4. Install:
   - Android SDK Platform 34
   - Android SDK Build-Tools
   - Android SDK Platform-Tools
   - Android SDK Tools
5. Open a terminal in this folder and run:

```bash
gradlew.bat assembleRelease
```

6. The APK will be generated in:

```text
app\build\outputs\apk\release\
```

## Install on phone

- Transfer the APK to the phone.
- On Android, allow installation from unknown sources.
- Open the APK and install.

## Reading archives

- Tap **Mở file nén** to select a CBZ, CBR, ZIP or RAR file, then grant access to its containing folder. This second permission lets the reader find a translation JSON alongside the archive and reopen the book next time.
- Alternatively, tap **Mở dự án**, select a folder, then select an archive in that folder or choose **Đọc thư mục** for loose images.
- A JSON inside the archive takes precedence over a JSON next to it. Without a JSON, images are displayed in numeric filename order.
- The last book and page are restored at startup while the folder permission remains available. The current page and its neighbors appear first; other images fill in progressively.
- Edited JSON from an archive is saved next to the archive, not written back into the archive.

## Notes

This version is a native Android wrapper that loads the reader UI in a WebView. It is suitable for direct installation and mobile use, but it is still a lightweight mobile app and not a full desktop-level advanced editor.
