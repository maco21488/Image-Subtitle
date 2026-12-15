import ast
import string
import unittest
from pathlib import Path

from manga_editor import i18n
from manga_editor.i18n_en import STRINGS

ROOT = Path(__file__).resolve().parent.parent
# Texts that also decide behaviour (combo entries mapped back with untr), so no two may share an English text.
KEYED = ("Gốc", "Dịch 1", "Dịch 2", "Tất cả", "Khớp", "Chưa có style", "Tiếng Nhật", "Tiếng Anh", "Tiếng Việt",
         "Tiếng Trung (ngang)", "Tiếng Trung (dọc phải→trái)")


def fields(text):
    return sorted((name, spec or "", conv or "") for _lit, name, spec, conv in string.Formatter().parse(text) if name is not None)


def source_files():
    files = sorted((ROOT / "manga_editor").glob("*.py")) + [ROOT / "MangaReader.py", ROOT / "run.py"]
    return [path for path in files if path.name not in ("i18n.py", "i18n_en.py")]


def used_keys():
    keys = {}
    for path in source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    keys.setdefault(arg.value, f"{path.name}:{node.lineno}")
    return keys


class FakeSettings:
    def __init__(self):
        self.values = {}

    def setValue(self, key, value):
        self.values[key] = value


class TranslationTableTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("vi")

    def test_every_text_the_app_translates_has_an_english_version(self):
        missing = [f"{where}: {key[:60]!r}" for key, where in used_keys().items() if not STRINGS.get(key)]
        self.assertEqual(missing, [])

    def test_placeholders_survive_translation(self):
        for key, value in STRINGS.items():
            self.assertEqual(fields(key), fields(value), key)
            self.assertEqual((key.count("{{"), key.count("}}")), (value.count("{{"), value.count("}}")), key)

    def test_keyed_texts_stay_distinguishable_in_english(self):
        i18n.set_language("en")
        shown = [i18n.tr(key) for key in KEYED]
        self.assertEqual(len(set(shown)), len(KEYED))
        options = [key for key in STRINGS if key.startswith(("OCR:", "Detect:"))]
        self.assertEqual(len({STRINGS[key] for key in options}), len(options))
        for key in KEYED + tuple(options):
            self.assertEqual(i18n.untr(i18n.tr(key)), key)


class LanguageTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("vi")

    def test_vietnamese_is_the_source_text_and_unknown_texts_pass_through(self):
        i18n.set_language("vi")
        self.assertEqual(i18n.tr("Tất cả"), "Tất cả")
        self.assertEqual(i18n.untr("Tất cả"), "Tất cả")
        i18n.set_language("en")
        self.assertEqual(i18n.tr("Tất cả"), "All")
        self.assertEqual(i18n.untr("All"), "Tất cả")
        self.assertEqual(i18n.tr("Chưa có trong bảng"), "Chưa có trong bảng")
        self.assertEqual(i18n.untr("Not a translation"), "Not a translation")

    def test_unknown_language_codes_fall_back_to_vietnamese(self):
        i18n.set_language("fr")
        self.assertEqual(i18n.language(), "vi")

    def test_formatted_texts_can_be_filled_in(self):
        for key, value in STRINGS.items():
            names = [name for _lit, name, _spec, _conv in string.Formatter().parse(value) if name not in (None, "")]
            if not names:
                continue
            args = []
            for index in range(max(int(name) for name in names if name.isdigit()) + 1 if any(n.isdigit() for n in names) else 0):
                spec = next((s for _l, n, s, _c in string.Formatter().parse(value) if n == str(index) and s), "")
                args.append(1.5 if spec.endswith(("f", "%")) else 3 if spec.endswith("d") else "x")
            named = {name: "x" for name in names if not name.isdigit()}
            try:
                value.format(*args, **named)
            except (IndexError, KeyError, ValueError) as error:
                self.fail(f"{key!r} -> {value!r}: {error}")

    def test_the_choice_is_saved_as_a_known_code(self):
        settings = FakeSettings()
        i18n.save_language(settings, "en")
        i18n.save_language(settings, "xx")
        self.assertEqual(settings.values[i18n.SETTINGS_KEY], "vi")


if __name__ == "__main__":
    unittest.main()
