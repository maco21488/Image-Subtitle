import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.proofreading import (
    build_proofreading_prompt,
    build_translation_spellcheck_prompt,
    parse_proofreading_response,
    parse_translation_spellcheck_response,
)
from manga_editor.proofreading_dialog import ProofreadingDialog, TranslationSpellcheckDialog

APP = QApplication.instance() or QApplication([])


class ProofreadingTests(unittest.TestCase):
    def test_prompt_includes_all_three_slots_and_language_pair(self):
        prompt = build_proofreading_prompt(
            [{"id": 4, "original": "OCR", "translation_1": "Dịch A", "translation_2": "Dịch B"}],
            "Japanese",
            "Vietnamese",
        )
        self.assertIn('"original_ocr": "OCR"', prompt)
        self.assertIn('"translation_1": "Dịch A"', prompt)
        self.assertIn('"translation_2": "Dịch B"', prompt)
        self.assertIn("Japanese", prompt)
        self.assertIn("Vietnamese", prompt)

    def test_prompt_supports_original_with_only_one_translation(self):
        prompt = build_proofreading_prompt(
            [{"id": 1, "original": "原文", "translation_1": "Bản dịch", "translation_2": ""}],
            "Japanese",
            "Vietnamese",
        )

        self.assertIn("exactly one translation is available", prompt)
        self.assertIn("ignore it", prompt)
        self.assertIn('"translation_1": "Bản dịch"', prompt)
        self.assertIn('"translation_2": ""', prompt)

    def test_parser_accepts_fenced_json_and_string_ids(self):
        response = '''```json
{"items":[{"id":"4","corrected_original":"正しい","best_translation":"Bản tốt","note":"OCR typo"}]}
```'''
        result = parse_proofreading_response(response, [4])
        self.assertEqual(result[4]["corrected_original"], "正しい")
        self.assertEqual(result[4]["best_translation"], "Bản tốt")

    def test_parser_accepts_raw_newline_inside_a_string(self):
        response = '{"items":[{"id":1,"corrected_original":"a\nb","best_translation":"c\td","note":""}]}'
        result = parse_proofreading_response(response, [1])
        self.assertEqual(result[1]["corrected_original"], "a\nb")

    def test_parser_error_shows_where_the_json_is_broken(self):
        with self.assertRaisesRegex(ValueError, "gần: .*oops"):
            parse_proofreading_response('{"items":[{"id":1,"corrected_original": oops}]}', [1])

    def test_parser_rejects_missing_item_instead_of_shifting_results(self):
        with self.assertRaisesRegex(ValueError, "omitted"):
            parse_proofreading_response(
                '{"items":[{"id":2,"corrected_original":"x","best_translation":"y"}]}',
                [1, 2],
            )

    def test_dialog_keeps_suggestions_in_preview_until_values_are_requested(self):
        block = TextBlock(QRectF(0, 0, 100, 50), "OCR text")
        block.translations = ["old translation"]
        records = [{
            "id": 0,
            "block": block,
            "page_path": "page.jpg",
            "original": block.text,
            "translation_1": block.translations[0],
            "translation_2": "",
        }]

        def analyze(batch, source, target, provider, model):
            self.assertEqual(provider, "Gemini")
            self.assertEqual(model, "gemini-test")
            return {0: {
                "corrected_original": "Corrected OCR",
                "best_translation": "Best translation",
                "note": "Compared both translation drafts",
            }}

        dialog = ProofreadingDialog(
            records,
            analyze,
            "Japanese",
            "Vietnamese",
            provider_options=["Gemini", "OpenAI Compatible"],
            models_for_provider=lambda provider: [
                "gemini-test" if provider == "Gemini" else "local-test"
            ],
            initial_provider="Gemini",
            initial_model="gemini-test",
        )
        dialog._analyze()

        self.assertEqual(block.text, "OCR text")
        self.assertEqual(block.translations[0], "old translation")
        changes = dialog.values()
        self.assertEqual(len(changes), 1)
        self.assertTrue(changes[0]["fix_original"])
        self.assertEqual(changes[0]["target_translation_index"], 0)
        self.assertEqual(changes[0]["best_translation"], "Best translation")

    def test_dialog_limits_analysis_to_the_chosen_page_range(self):
        records = [
            {"id": index, "block": TextBlock(QRectF(0, 0, 10, 10), "t"), "page_path": f"p{page}.jpg",
             "page_number": page, "block_number": 1, "original": "t", "translation_1": "d", "translation_2": ""}
            for index, page in enumerate((1, 2, 2, 3))
        ]
        analyzed = []

        def analyze(batch, *_):
            analyzed.extend(record["id"] for record in batch)
            return {record["id"]: {"corrected_original": "o", "best_translation": "b", "note": ""} for record in batch}

        dialog = ProofreadingDialog(records, analyze, "Japanese", "Vietnamese", page_count=3, initial_page=2)
        self.assertEqual([r["id"] for r in dialog.records], [1, 2])

        dialog.from_spin.setValue(1)
        dialog.to_spin.setValue(3)
        self.assertEqual(len(dialog.records), 4)
        dialog.from_spin.setValue(3)  # from > to drags to along
        self.assertEqual(dialog.to_spin.value(), 3)
        self.assertEqual([r["id"] for r in dialog.records], [3])

        dialog._set_range(2, 3)
        dialog._analyze()
        self.assertEqual(analyzed, [1, 2, 3])
        self.assertEqual({change["page_path"] for change in dialog.values()}, {"p2.jpg", "p3.jpg"})

    def test_enter_in_the_page_range_keeps_the_typed_page(self):
        from PyQt6.QtTest import QTest

        records = [
            {"id": page, "block": TextBlock(QRectF(0, 0, 10, 10), "t"), "page_path": f"p{page}.jpg",
             "page_number": page, "block_number": 1, "original": "t", "translation_1": "d", "translation_2": ""}
            for page in range(1, 11)
        ]
        dialog = ProofreadingDialog(records, None, "Japanese", "Vietnamese", page_count=10, initial_page=2)
        self.addCleanup(dialog.deleteLater)
        dialog.show()

        dialog.from_spin.setFocus()
        dialog.from_spin.selectAll()
        QTest.keyClicks(dialog.from_spin, "7")
        QTest.keyClick(dialog.from_spin, Qt.Key.Key_Return)

        self.assertEqual(dialog.from_spin.value(), 7)
        self.assertEqual(dialog.to_spin.value(), 7)
        self.assertTrue(dialog.isVisible())
        dialog.close()

    def test_dialog_targets_translation_two_when_it_is_the_only_candidate(self):
        block = TextBlock(QRectF(0, 0, 100, 50), "OCR text")
        block.translations = ["", "only translation"]
        dialog = ProofreadingDialog([{
            "id": 0,
            "block": block,
            "page_path": "page.jpg",
            "original": block.text,
            "translation_1": "",
            "translation_2": block.translations[1],
        }], lambda *_: {}, "Japanese", "Vietnamese")

        self.assertEqual(dialog.target_slot_combo.currentIndex(), 1)

    def test_spellcheck_prompt_forbids_retranslation(self):
        prompt = build_translation_spellcheck_prompt(
            [{"id": 3, "before": "Tôi đả về."}], "Vietnamese"
        )
        self.assertIn("Do not translate again", prompt)
        self.assertIn("spelling", prompt)
        self.assertIn('"translation": "Tôi đả về."', prompt)

    def test_spellcheck_parser_aligns_ids_and_normalizes_percentage_confidence(self):
        response = (
            '```json\n{"items":['
            '{"id":"3","corrected":"Tôi đã về.","confidence":96,"note":"chính tả"},'
            '{"id":7,"corrected":"Ổn rồi.","confidence":0.8,"note":"dấu câu"}'
            ']}\n``` trailing text'
        )
        result = parse_translation_spellcheck_response(response, [3, 7])
        self.assertEqual(result[3]["corrected"], "Tôi đã về.")
        self.assertEqual(result[3]["confidence"], 0.96)
        self.assertEqual(result[7]["confidence"], 0.8)

    def test_spellcheck_dialog_previews_before_after_and_confidence(self):
        changed_block = TextBlock(QRectF(0, 0, 100, 50), "original")
        changed_block.translations = ["Tôi đả về."]
        unchanged_block = TextBlock(QRectF(0, 0, 100, 50), "original")
        unchanged_block.translations = ["Ổn rồi."]
        records = [
            {
                "id": 0, "block": changed_block, "page_path": "p1.jpg",
                "page_label": "p1.jpg", "block_number": 1,
                "translation_index": 0, "before": "Tôi đả về.",
            },
            {
                "id": 1, "block": unchanged_block, "page_path": "p1.jpg",
                "page_label": "p1.jpg", "block_number": 2,
                "translation_index": 0, "before": "Ổn rồi.",
            },
        ]

        def analyze(batch, language, provider, model):
            self.assertEqual(provider, "OpenAI Compatible")
            self.assertEqual(model, "local-proofreader:latest")
            return {
                0: {"corrected": "Tôi đã về.", "confidence": 0.97, "note": "Sai chính tả"},
                1: {"corrected": "Ổn rồi.", "confidence": 0.99, "note": "Không đổi"},
            }

        dialog = TranslationSpellcheckDialog(
            records,
            analyze,
            "Dịch 1",
            "Vietnamese",
            provider_options=["Gemini", "OpenAI Compatible"],
            models_for_provider=lambda provider: (
                ["local-proofreader:latest"] if provider == "OpenAI Compatible" else ["gemini-test"]
            ),
            initial_provider="OpenAI Compatible",
            initial_model="local-proofreader:latest",
        )
        dialog._analyze()

        self.assertEqual(dialog.table.item(0, 3).text(), "Tôi đả về.")
        self.assertEqual(dialog.table.item(0, 4).text(), "Tôi đã về.")
        self.assertEqual(dialog.table.item(0, 5).text(), "97%")
        self.assertEqual(dialog.table.item(0, 0).checkState(), Qt.CheckState.Checked)
        self.assertEqual(dialog.table.item(1, 0).checkState(), Qt.CheckState.Unchecked)
        changes = dialog.values()
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["corrected"], "Tôi đã về.")
        self.assertEqual(changed_block.translations[0], "Tôi đả về.")

    def test_spellcheck_record_collection_uses_selected_slot_across_pages(self):
        first = TextBlock(QRectF(0, 0, 100, 50), "original 1")
        first.translations = ["Dịch một", ""]
        second = TextBlock(QRectF(0, 0, 100, 50), "original 2")
        second.translations = ["", "Dịch hai"]
        window = SimpleNamespace()
        window._project_text_pages = lambda: [
            ("page-1.jpg", [first]),
            ("page-2.jpg", [second]),
        ]

        slot_one = MangaEditorPro._build_translation_spellcheck_records(window, 0)
        slot_two = MangaEditorPro._build_translation_spellcheck_records(window, 1)

        self.assertEqual([record["before"] for record in slot_one], ["Dịch một"])
        self.assertEqual([record["before"] for record in slot_two], ["Dịch hai"])
        self.assertEqual(slot_two[0]["translation_index"], 1)
        self.assertEqual(slot_two[0]["page_path"], "page-2.jpg")

    def test_saved_offline_review_ai_is_independent_from_gemini_ribbon(self):
        editor = MangaEditorPro.__new__(MangaEditorPro)
        editor.settings = SettingsStub({
            "ai_review_provider": "OpenAI Compatible",
            "ai_review_model_openai_compatible": "local-proofreader:latest",
        })
        editor.ribbon = SimpleNamespace(
            provider_combo=SimpleNamespace(currentText=lambda: "Gemini")
        )
        providers, provider, model = editor._initial_review_ai(
            lambda selected: ["local-proofreader:latest"] if selected == "OpenAI Compatible" else []
        )

        self.assertIn("OpenAI Compatible", providers)
        self.assertEqual(provider, "OpenAI Compatible")
        self.assertEqual(model, "local-proofreader:latest")

        editor.style_combo = SimpleNamespace(currentText=lambda: "Default")
        editor._ensure_provider_dependencies = lambda selected: True
        editor._ensure_ollama_runtime = lambda interactive: True
        editor._list_ollama_models = lambda: ["local-proofreader:latest"]
        shared_translator = object()
        editor.translator = shared_translator
        with patch("manga_editor.main_window.OpenAICompatibleTranslator") as translator_class:
            translator = editor._create_review_translator(provider, model)

        self.assertIs(translator, translator_class.return_value)
        self.assertIs(editor.translator, shared_translator)
        self.assertEqual(
            translator_class.call_args.kwargs["model_name"],
            "local-proofreader:latest",
        )

    def test_offline_spellcheck_batch_uses_review_translator_when_shared_is_none(self):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content='{"items":[{"id":7,"corrected":"Đã sửa.","confidence":1,"note":""}]}'
        ))])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **_kwargs: response
        )))
        review_translator = SimpleNamespace(
            model_name="local-proofreader:latest",
            _get_client=lambda: client,
        )
        editor = MangaEditorPro.__new__(MangaEditorPro)
        editor.translator = None

        result = editor._translation_spellcheck_ai_batch(
            [{"id": 7, "before": "Đả sửa."}],
            "Vietnamese",
            "OpenAI Compatible",
            review_translator,
        )

        self.assertEqual(result[7]["corrected"], "Đã sửa.")

class SettingsStub:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value



if __name__ == "__main__":
    unittest.main()
