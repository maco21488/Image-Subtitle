import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_editor.project_io import _copy_windows_fonts


class FakeWinreg:
    HKEY_LOCAL_MACHINE = 1
    HKEY_CURRENT_USER = 2

    @staticmethod
    def OpenKey(hive, _key_path):
        return hive

    @staticmethod
    def EnumValue(hive, index):
        if hive == FakeWinreg.HKEY_CURRENT_USER and index == 0:
            return "HL-Comic6unicode-ok (TrueType)", "HL-Comic6_ok.ttf", 0
        raise OSError


class ProjectFontCopyTests(unittest.TestCase):
    def test_copy_per_user_font_from_registry_using_family_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            windows_dir = root / "Windows"
            user_fonts_dir = root / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts"
            destination_dir = root / "project"
            windows_dir.mkdir()
            user_fonts_dir.mkdir(parents=True)
            destination_dir.mkdir()
            source_font = user_fonts_dir / "HL-Comic6_ok.ttf"
            source_font.write_bytes(b"font file")
            copied = []

            with patch("manga_editor.project_io.os.name", "nt"), patch.dict(
                os.environ,
                {"WINDIR": str(windows_dir), "LOCALAPPDATA": str(root / "AppData" / "Local")},
            ), patch.dict("sys.modules", {"winreg": FakeWinreg}):
                _copy_windows_fonts(
                    {"hl-comic6unicode ok normal"},
                    str(destination_dir),
                    copied,
                )

            copied_font = destination_dir / "HL-Comic6_ok.ttf"
            self.assertEqual(copied, [str(copied_font)])
            self.assertEqual(copied_font.read_bytes(), b"font file")

    def test_copy_font_when_registry_has_absolute_user_path_and_family_style_suffix(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            user_fonts_dir = root / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts"
            destination_dir = root / "project"
            user_fonts_dir.mkdir(parents=True)
            destination_dir.mkdir()
            source_font = user_fonts_dir / "HL-Comic6_ok.ttf"
            source_font.write_bytes(b"font file")

            class AbsolutePathWinreg(FakeWinreg):
                @staticmethod
                def EnumValue(hive, index):
                    if hive == FakeWinreg.HKEY_CURRENT_USER and index == 0:
                        return (
                            "HL-Comic6unicode-ok (TrueType)",
                            str(source_font),
                            0,
                        )
                    raise OSError

            copied = []
            with patch("manga_editor.project_io.os.name", "nt"), patch.dict(
                os.environ,
                {"WINDIR": str(root / "Windows"), "LOCALAPPDATA": str(root / "AppData" / "Local")},
            ), patch.dict("sys.modules", {"winreg": AbsolutePathWinreg}):
                _copy_windows_fonts(
                    {"hl-comic6unicode ok normal"},
                    str(destination_dir),
                    copied,
                )

            copied_font = destination_dir / "HL-Comic6_ok.ttf"
            self.assertEqual(copied, [str(copied_font)])
            self.assertEqual(copied_font.read_bytes(), b"font file")


if __name__ == "__main__":
    unittest.main()