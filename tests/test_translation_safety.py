import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from manga_editor.main_window import MangaEditorPro
from manga_editor.context_memory import ContextMemory
from manga_editor.translator import (
    GeminiTranslator,
    PartialTranslationsError,
    QuotaExceededError,
    _build_manga_prompt,
    _parse_json_response,
)


class TranslationSafetyTests(unittest.TestCase):
    @staticmethod
    def _gemini_translator_with_model(model):
        translator = object.__new__(GeminiTranslator)
        translator.model = model
        translator.model_name = "test-model"
        translator.max_retries = 1
        translator.min_request_interval = 0
        translator._request_lock = threading.Lock()
        translator._last_request_started = 0.0
        return translator

    def test_prompt_and_parser_preserve_bubble_ids(self):
        prompt = _build_manga_prompt(["first", "second"], "ja", "vi", "", None)
        self.assertIn('"0": "first"', prompt)
        response = json.dumps({
            "translations": {"1": "hai", "0": "một"}
        }, ensure_ascii=False)
        translations, aligned = _parse_json_response(response, expected_count=2)
        self.assertTrue(aligned)
        self.assertEqual(translations, ["một", "hai"])

    def test_missing_id_keeps_only_that_bubble_untranslated(self):
        response = json.dumps({
            "translations": {"0": "một", "2": "ba"}
        }, ensure_ascii=False)
        translations, aligned = _parse_json_response(response, expected_count=3)
        self.assertTrue(aligned)
        self.assertEqual(translations, ["một", None, "ba"])

    def test_parser_accepts_fenced_json_with_trailing_commentary(self):
        memory = ContextMemory()
        response = (
            "```json\n"
            '{"translations":{"0":"xin chào"},"terms":{"太郎":"Taro"}}\n'
            "```\nGhi chú thêm từ model"
        )
        translations, aligned = _parse_json_response(
            response, context_memory=memory, expected_count=1
        )
        self.assertTrue(aligned)
        self.assertEqual(translations, ["xin chào"])
        self.assertEqual(memory.terms["太郎"], "Taro")

    def test_ambiguous_positional_partial_is_discarded(self):
        window = SimpleNamespace()
        window._run_translation_request = lambda *args: (_ for _ in ()).throw(
            PartialTranslationsError(3, 2, ["một", "hai"], aligned=False)
        )
        kept, failed, errors = MangaEditorPro._translate_texts_best_effort(
            window, ["one", "two", "three"], "en", "vi", "request-1"
        )
        self.assertEqual(kept, ["one", "two", "three"])
        self.assertEqual(failed, [True, True, True])
        self.assertIn("ambiguous order; discarded", errors[0])

    def test_id_aligned_partial_retries_only_missing_bubbles(self):
        calls = []

        def run_request(texts, *args):
            calls.append(list(texts))
            if len(calls) == 1:
                raise PartialTranslationsError(
                    3, 2, ["một", None, "ba"], aligned=True
                )
            return ["hai"]

        window = SimpleNamespace(_run_translation_request=run_request)
        kept, failed, _ = MangaEditorPro._translate_texts_best_effort(
            window, ["one", "two", "three"], "en", "vi", "request-1"
        )
        self.assertEqual(kept, ["một", "hai", "ba"])
        self.assertEqual(failed, [False, False, False])
        self.assertEqual(calls, [["one", "two", "three"], ["two"]])

    def test_short_result_without_ids_is_discarded(self):
        window = SimpleNamespace(
            _run_translation_request=lambda *args: ["một", "hai"]
        )
        kept, failed, errors = MangaEditorPro._translate_texts_best_effort(
            window, ["one", "two", "three"], "en", "vi", "request-1"
        )
        self.assertEqual(kept, ["one", "two", "three"])
        self.assertEqual(failed, [True, True, True])
        self.assertIn("without IDs; discarded", errors[0])

    def test_batches_are_not_split_by_page_count(self):
        window = SimpleNamespace(
            translator=SimpleNamespace(custom_prompt=""),
            context_memory=None,
        )
        pages = [
            (f"page-{index}.png", [SimpleNamespace(text=f"text-{index}")])
            for index in range(45)
        ]
        batches = MangaEditorPro._build_translation_batches(
            window, pages, "ja", "vi", max_prompt_tokens=100000
        )
        self.assertEqual(len(batches), 1)
        self.assertEqual(len(batches[0]["page_paths"]), 45)

    def test_batches_are_not_split_by_block_count(self):
        window = SimpleNamespace(
            translator=SimpleNamespace(custom_prompt=""),
            context_memory=None,
        )
        pages = [("page.png", [SimpleNamespace(text=str(index)) for index in range(205)])]
        batches = MangaEditorPro._build_translation_batches(
            window, pages, "ja", "vi", max_prompt_tokens=100000
        )
        self.assertEqual([len(batch["texts"]) for batch in batches], [205])

    def test_missing_items_are_retried_together_after_all_batches(self):
        calls = []

        def run_request(texts, *args):
            calls.append(list(texts))
            if len(calls) <= 2:
                raise PartialTranslationsError(1, 0, [None], aligned=True)
            return [f"{text}-vi" for text in texts]

        blocks_1 = [SimpleNamespace(text="a", translations=[])]
        blocks_2 = [SimpleNamespace(text="c", translations=[])]
        # Tiny budget splits the first pass per page; the retry pass may merge freely.
        budgets = iter([1, 100000])
        window = SimpleNamespace(
            translator=SimpleNamespace(custom_prompt=""),
            context_memory=ContextMemory(),
            settings=SimpleNamespace(value=lambda *a, **k: next(budgets)),
            _run_translation_request=run_request,
            _is_offline_translate_mode=lambda: False,
            _active_translation_slot=lambda: 0,
            _fit_blocks_to_mask=lambda *a, **k: None,
        )
        window._build_translation_batches = lambda *a: MangaEditorPro._build_translation_batches(window, *a)
        window._plan_translation_batches = lambda *a: MangaEditorPro._plan_translation_batches(window, *a)
        window._translate_texts_best_effort = (
            lambda *a, **k: MangaEditorPro._translate_texts_best_effort(window, *a, **k)
        )
        requests, _, failed = MangaEditorPro._translate_pages_batched(
            window, [("p1.png", blocks_1), ("p2.png", blocks_2)], "en", "vi"
        )
        self.assertEqual(calls, [["a"], ["c"], ["a", "c"]])
        self.assertEqual(blocks_1[0].translations, ["a-vi"])
        self.assertEqual(blocks_2[0].translations, ["c-vi"])
        self.assertEqual(failed, 0)
        self.assertEqual(requests, 3)

    def test_gemini_request_interval_depends_on_model(self):
        from manga_editor import translator as tr

        with patch.object(tr, "_REQUEST_INTERVAL_OVERRIDE", None):
            self.assertEqual(tr.request_interval_for_model("gemini-2.5-pro"), 13.0)
            self.assertEqual(tr.request_interval_for_model("gemini-2.5-flash-lite"), 6.0)
            self.assertEqual(tr.request_interval_for_model("gemini-2.5-flash"), 7.0)
        with patch.object(tr, "_REQUEST_INTERVAL_OVERRIDE", "3"), \
                patch.object(tr, "DEFAULT_MIN_REQUEST_INTERVAL_SECONDS", 3.0):
            self.assertEqual(tr.request_interval_for_model("gemini-2.5-pro"), 3.0)

    def test_ollama_model_selection_uses_installed_model_ids(self):
        models = ["translategemma:latest", "qwen2.5:7b"]
        self.assertEqual(
            MangaEditorPro._resolve_available_model("translategemma", models),
            "translategemma:latest",
        )
        self.assertEqual(
            MangaEditorPro._resolve_available_model("missing-model", models),
            "translategemma:latest",
        )

    def test_ollama_model_discovery_parses_tags_response(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "models": [
                        {"name": "translategemma:latest"},
                        {"model": "qwen2.5:7b"},
                    ]
                }).encode("utf-8")

        with patch("manga_editor.main_window.urllib.request.urlopen", return_value=Response()):
            self.assertEqual(
                MangaEditorPro._list_ollama_models(None),
                ["translategemma:latest", "qwen2.5:7b"],
            )

    def test_gemini_stops_immediately_on_rate_limit(self):
        class RateLimitedModel:
            def __init__(self):
                self.calls = 0

            def generate_content(self, prompt):
                self.calls += 1
                raise RuntimeError("429 requests_per_minute; retry in 7s")

        model = RateLimitedModel()
        translator = self._gemini_translator_with_model(model)
        with patch("manga_editor.translator.time.sleep") as sleep:
            self.assertIsNone(translator._try_model("prompt", ["hello"], None))
        self.assertEqual(model.calls, 1)
        sleep.assert_not_called()

    def test_gemini_does_not_fallback_after_rate_limit(self):
        translator = self._gemini_translator_with_model(SimpleNamespace())
        translator.custom_prompt = ""
        translator.allow_model_fallback = True
        translator._try_model = lambda *args: None
        translator._try_next_model = lambda: self.fail("must not switch models")
        with self.assertRaises(QuotaExceededError):
            translator._batch_internal(["hello"], "en", "vi", None)


if __name__ == "__main__":
    unittest.main()