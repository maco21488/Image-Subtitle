import io
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget

from manga_editor import updater
from manga_editor.update_ui import UpdateController
from manga_editor.updater import Asset, ReleaseInfo, UpdateCancelled, UpdateError

APP = QApplication.instance() or QApplication([])


class FakeResponse:
    def __init__(self, payload, url="https://objects.githubusercontent.com/file", length=True):
        self._stream = io.BytesIO(payload)
        self._url = url
        self.headers = {"Content-Length": str(len(payload))} if length else {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self._stream.read(size)

    def geturl(self):
        return self._url


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


class VersionTests(unittest.TestCase):
    def test_versions_compare_numerically_and_ignore_trailing_zeros(self):
        self.assertTrue(updater.is_newer("v0.10.0", "0.9.0"))
        self.assertTrue(updater.is_newer("1.0.1", "1.0"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.0"))
        self.assertFalse(updater.is_newer("v0.2.0", "0.3.0"))
        self.assertFalse(updater.is_newer("nightly", "0.3.0"))

    def test_only_https_github_hosts_are_trusted(self):
        self.assertTrue(updater.is_trusted_url("https://github.com/a/b/releases/download/v1/x.zip"))
        self.assertTrue(updater.is_trusted_url("https://objects.githubusercontent.com/x"))
        self.assertFalse(updater.is_trusted_url("http://github.com/x"))
        self.assertFalse(updater.is_trusted_url("https://github.com.evil.example/x"))


class ReleaseTests(unittest.TestCase):
    DATA = {
        "tag_name": "v0.4.0",
        "body": "notes",
        "html_url": "https://github.com/maco21488/Image-Subtitle/releases/tag/v0.4.0",
        "assets": [
            {"name": "MangaReader-win64-v0.4.0.zip", "browser_download_url": "https://github.com/x/reader.zip", "size": 5},
            {"name": "MangaEditor-portable-v0.4.0.zip", "browser_download_url": "https://github.com/x/editor.zip", "size": 7},
            {"name": "MangaEditor-portable-v0.4.0.exe", "browser_download_url": "https://github.com/x/editor.exe", "size": 7},
            {"name": "MangaReader-win64-evil.zip", "browser_download_url": "http://evil.example/reader.zip", "size": 5},
        ],
    }

    def test_picks_the_zip_for_each_app_and_skips_untrusted_urls(self):
        release = updater.parse_release(self.DATA)
        self.assertEqual(release.version, "0.4.0")
        self.assertEqual(updater.find_asset(release, updater.EDITOR_ASSET_PREFIX).name, "MangaEditor-portable-v0.4.0.zip")
        self.assertEqual(updater.find_asset(release, updater.READER_ASSET_PREFIX).url, "https://github.com/x/reader.zip")
        self.assertIsNone(updater.find_asset(ReleaseInfo("v1", assets=[]), updater.READER_ASSET_PREFIX))

    def test_rejects_a_response_without_a_tag(self):
        with self.assertRaises(UpdateError):
            updater.parse_release({"assets": []})

    def test_fetch_reports_a_missing_release_and_network_errors(self):
        def not_found(*_a, **_k):
            raise HTTPError("u", 404, "nf", {}, None)

        def offline(*_a, **_k):
            raise URLError("down")

        with self.assertRaisesRegex(UpdateError, "Chưa có bản phát hành"):
            updater.fetch_latest_release(opener=not_found)
        with self.assertRaisesRegex(UpdateError, "kết nối"):
            updater.fetch_latest_release(opener=offline)

    def test_fetch_parses_the_latest_release(self):
        import json

        release = updater.fetch_latest_release(opener=lambda *_a, **_k: FakeResponse(json.dumps(self.DATA).encode()))
        self.assertEqual(release.tag, "v0.4.0")


class DownloadTests(unittest.TestCase):
    def test_downloads_with_progress_and_checks_the_size(self):
        with tempfile.TemporaryDirectory() as folder:
            seen = []
            asset = Asset("a.zip", "https://github.com/x/a.zip", 10)
            path = updater.download_asset(
                asset, folder, progress=lambda done, total: seen.append((done, total)),
                opener=lambda *_a, **_k: FakeResponse(b"0123456789"),
            )
            self.assertEqual(Path(path).read_bytes(), b"0123456789")
            self.assertEqual(seen[-1], (10, 10))
            with self.assertRaisesRegex(UpdateError, "thiếu"):
                updater.download_asset(
                    Asset("b.zip", "https://github.com/x/b.zip", 99), folder, opener=lambda *_a, **_k: FakeResponse(b"short"),
                )
            self.assertFalse(any(name.endswith(".part") for name in os.listdir(folder)))

    def test_refuses_untrusted_addresses_and_redirects(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(UpdateError):
                updater.download_asset(Asset("a.zip", "http://evil.example/a.zip", 0), folder)
            with self.assertRaises(UpdateError):
                updater.download_asset(
                    Asset("a.zip", "https://github.com/a.zip", 0), folder,
                    opener=lambda *_a, **_k: FakeResponse(b"x", url="https://evil.example/a.zip"),
                )

    def test_cancel_removes_the_partial_file(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(UpdateCancelled):
                updater.download_asset(
                    Asset("a.zip", "https://github.com/a.zip", 0), folder, cancelled=lambda: True,
                    opener=lambda *_a, **_k: FakeResponse(b"data"),
                )
            self.assertEqual(os.listdir(folder), [])


class InstallTests(unittest.TestCase):
    def test_extract_rejects_paths_outside_the_target(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = os.path.join(folder, "bad.zip")
            make_zip(bad, {"../escape.txt": "x"})
            with self.assertRaises(UpdateError):
                updater.extract_zip(bad, os.path.join(folder, "out"))
            self.assertFalse(os.path.exists(os.path.join(folder, "escape.txt")))

    def test_editor_update_replaces_app_files_and_removes_stale_modules(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder, "MangaEditor")
            app = root / "app"
            (app / "manga_editor").mkdir(parents=True)
            (app / "manga_editor" / "keep.py").write_text("old")
            (app / "manga_editor" / "stale.py").write_text("old")
            (app / "manga_editor" / "__pycache__").mkdir()
            (app / "run.py").write_text("old")
            (app / "VERSION").write_text("v0.3.0")
            (root / "MangaEditor.exe").write_bytes(b"MZ-launcher")
            archive = os.path.join(folder, "new.zip")
            make_zip(archive, {
                "MangaEditor/MangaEditor.exe": b"MZ-new-launcher",
                "MangaEditor/bootstrap.ps1": "new script",
                "MangaEditor/app/run.py": "new",
                "MangaEditor/app/VERSION": "v0.4.0",
                "MangaEditor/app/manga_editor/keep.py": "new",
                "MangaEditor/app/manga_editor/added.py": "new",
            })

            updater.install_editor_update(archive, str(app))

            self.assertEqual((app / "run.py").read_text(), "new")
            self.assertEqual((app / "VERSION").read_text(), "v0.4.0")
            self.assertEqual((app / "manga_editor" / "added.py").read_text(), "new")
            self.assertFalse((app / "manga_editor" / "stale.py").exists())
            self.assertFalse((app / "manga_editor" / "__pycache__").exists())
            self.assertEqual((root / "bootstrap.ps1").read_text(), "new script")
            self.assertEqual((root / "MangaEditor.exe").read_bytes(), b"MZ-launcher")  # the running launcher is left alone
            self.assertTrue(updater.editor_install_supported(str(app)))

    def test_editor_update_rejects_a_package_without_the_app_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = os.path.join(folder, "new.zip")
            make_zip(archive, {"readme.txt": "x"})
            with self.assertRaises(UpdateError):
                updater.install_editor_update(archive, os.path.join(folder, "MangaEditor", "app"))

    def test_source_checkout_does_not_self_update(self):
        self.assertFalse(updater.editor_install_supported())
        self.assertFalse(updater.reader_install_supported())

    def test_reader_update_swaps_the_exe_and_keeps_the_old_one_aside(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "MangaReader.exe")
            Path(exe).write_bytes(b"MZ-old")
            archive = os.path.join(folder, "reader.zip")
            make_zip(archive, {"MangaReader.exe": b"MZ-new"})

            updater.install_reader_update(archive, exe)

            self.assertEqual(Path(exe).read_bytes(), b"MZ-new")
            self.assertEqual(Path(exe + ".old").read_bytes(), b"MZ-old")
            updater.cleanup_reader_leftovers(exe)
            self.assertFalse(os.path.exists(exe + ".old"))

    def test_reader_update_keeps_the_current_exe_when_the_package_is_bad(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "MangaReader.exe")
            Path(exe).write_bytes(b"MZ-old")
            for name, entries in (("a.zip", {"other.txt": "x"}), ("b.zip", {"MangaReader.exe": b"not an exe"})):
                archive = os.path.join(folder, name)
                make_zip(archive, entries)
                with self.assertRaises(UpdateError):
                    updater.install_reader_update(archive, exe)
            self.assertEqual(Path(exe).read_bytes(), b"MZ-old")
            self.assertFalse(os.path.exists(exe + ".new"))


class ControllerTests(unittest.TestCase):
    def _controller(self, settings):
        return UpdateController(QWidget(), settings, updater.reader_target())

    def test_auto_check_is_throttled_and_can_be_disabled(self):
        settings = MagicMock()
        controller = self._controller(settings)
        with patch("manga_editor.update_ui.QTimer.singleShot") as single_shot:
            settings.value.side_effect = lambda key, default=None, type=None: {"update/auto_check": False}.get(key, default)
            controller.schedule_auto_check()
            settings.value.side_effect = lambda key, default=None, type=None: {"update/last_check": time.time()}.get(key, default)
            controller.schedule_auto_check()
            single_shot.assert_not_called()
            settings.value.side_effect = lambda key, default=None, type=None: default
            controller.schedule_auto_check()
            single_shot.assert_called_once()

    def test_a_silent_check_offers_nothing_for_an_old_or_skipped_release(self):
        settings = MagicMock()
        settings.value.side_effect = lambda key, default=None, type=None: "v9.0.0" if key == "update/skipped" else default
        controller = self._controller(settings)
        assets = [Asset("MangaReader-win64-v9.0.0.zip", "https://github.com/x/r.zip", 1)]
        with patch.object(controller, "_offer") as offer:
            controller._on_checked(ReleaseInfo("v0.0.1", assets=assets), "", False)
            controller._on_checked(ReleaseInfo("v9.0.0", assets=assets), "", False)
            offer.assert_not_called()
            settings.value.side_effect = lambda key, default=None, type=None: default
            controller._on_checked(ReleaseInfo("v9.0.0", assets=assets), "", False)
            offer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
