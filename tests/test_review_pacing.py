import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QRectF, QSettings, Qt
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from manga_editor.api_key_dialog import ApiKeyManagerDialog
from manga_editor.api_keys import ApiKeyStore, mask_key
from manga_editor.models import TextBlock
from manga_editor.proofreading_dialog import ProofreadingDialog, TranslationSpellcheckDialog
from manga_editor.review_pacing import (
    RequestPacer,
    is_daily_quota_error,
    is_rate_limit_error,
    retry_delay_seconds,
    run_paced_batches,
)

APP = QApplication.instance() or QApplication([])


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def wait(self, seconds, _template):
        self.now += seconds


class PacingTests(unittest.TestCase):
    def test_pacer_spaces_request_starts_by_sixty_over_rpm(self):
        clock = FakeClock()
        pacer = RequestPacer(5, clock)
        self.assertEqual(pacer.seconds_until_ready(), 0)
        pacer.mark_started()
        self.assertAlmostEqual(pacer.seconds_until_ready(), 12.0)
        clock.now += 5
        self.assertAlmostEqual(pacer.seconds_until_ready(), 7.0)

    def test_pacer_without_limit_never_waits(self):
        pacer = RequestPacer(0, FakeClock())
        pacer.mark_started()
        self.assertEqual(pacer.seconds_until_ready(), 0)

    def test_retry_delay_uses_provider_hint_with_floor_and_cap(self):
        self.assertAlmostEqual(retry_delay_seconds(RuntimeError("429 Please retry in 24.5s."), 12), 25.5)
        self.assertAlmostEqual(retry_delay_seconds(RuntimeError("retry_delay { seconds: 30 }"), 12), 31.0)
        self.assertEqual(retry_delay_seconds(RuntimeError("429 quota"), 12), 12.0)
        self.assertEqual(retry_delay_seconds(RuntimeError("retry in 600s"), 12), 90.0)

    def test_error_classification(self):
        self.assertTrue(is_rate_limit_error(RuntimeError("429 Too Many Requests")))
        self.assertTrue(is_rate_limit_error(RuntimeError("Resource has been exhausted")))
        self.assertFalse(is_rate_limit_error(RuntimeError("JSON không hợp lệ")))
        self.assertTrue(is_daily_quota_error(RuntimeError("GenerateRequestsPerDayPerProjectPerModel-FreeTier")))
        self.assertFalse(is_daily_quota_error(RuntimeError("GenerateRequestsPerMinute retry in 9s")))

    def _run(self, items, run_batch, clock, stop=lambda: False, batch_size=2, rpm=5):
        statuses = []
        run = run_paced_batches(
            items, batch_size, run_batch, RequestPacer(rpm, clock), clock.wait, statuses.append, stop
        )
        return run, statuses

    def test_batches_start_at_least_twelve_seconds_apart(self):
        clock = FakeClock()
        starts = []

        def run_batch(batch):
            starts.append(clock.now)
            return {item: item for item in batch}

        run, _ = self._run(list(range(5)), run_batch, clock)
        self.assertEqual(len(starts), 3)
        self.assertTrue(all(b - a >= 12.0 - 1e-6 for a, b in zip(starts, starts[1:])))
        self.assertEqual(sorted(run.results), [0, 1, 2, 3, 4])
        self.assertIsNone(run.error)

    def test_rate_limit_is_retried_after_the_hinted_delay(self):
        clock = FakeClock()
        calls = []

        def run_batch(batch):
            calls.append(clock.now)
            if len(calls) == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 30s.")
            return {item: item for item in batch}

        run, _ = self._run([1, 2], run_batch, clock)
        self.assertEqual(len(calls), 2)
        self.assertGreaterEqual(calls[1] - calls[0], 31.0 - 1e-6)
        self.assertEqual(sorted(run.results), [1, 2])
        self.assertIsNone(run.error)

    def test_daily_quota_error_stops_but_keeps_finished_batches(self):
        clock = FakeClock()

        def run_batch(batch):
            if batch[0] == 3:
                raise RuntimeError("429 GenerateRequestsPerDayPerProjectPerModel-FreeTier")
            return {item: item for item in batch}

        run, _ = self._run([1, 2, 3, 4], run_batch, clock)
        self.assertEqual(sorted(run.results), [1, 2])
        self.assertIn("PerDay", str(run.error))

    def test_gives_up_after_repeated_rate_limits(self):
        clock = FakeClock()
        calls = []

        def run_batch(batch):
            calls.append(1)
            raise RuntimeError("429 quota")

        run, _ = self._run([1], run_batch, clock)
        self.assertEqual(len(calls), 5)
        self.assertIsNotNone(run.error)

    def test_stop_keeps_results_already_collected(self):
        clock = FakeClock()
        done = []

        def run_batch(batch):
            done.extend(batch)
            return {item: item for item in batch}

        run, _ = self._run([1, 2, 3, 4], run_batch, clock, stop=lambda: len(done) >= 2)
        self.assertTrue(run.stopped)
        self.assertEqual(sorted(run.results), [1, 2])


def _records(count):
    return [
        {"id": i, "block": TextBlock(QRectF(0, 0, 10, 10), "t"), "page_path": "p.jpg", "page_number": 1,
         "block_number": i + 1, "original": "t", "translation_1": "d", "translation_2": ""}
        for i in range(count)
    ]


def _result(batch):
    return {r["id"]: {"corrected_original": "o", "best_translation": "b", "note": ""} for r in batch}


class SettingsStub:
    def __init__(self):
        self.values = {}

    def value(self, key, default=None, **_kwargs):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


class PacedDialogTests(unittest.TestCase):
    def test_failure_keeps_finished_batches_and_rerun_only_sends_the_rest(self):
        sent = []
        fail = {"on": True}

        def analyze(batch, *_):
            sent.append([r["id"] for r in batch])
            if fail["on"] and batch[0]["id"] == 2:
                raise RuntimeError("máy chủ lỗi")
            return _result(batch)

        dialog = ProofreadingDialog(_records(4), analyze, "Japanese", "Vietnamese", settings=SettingsStub())
        dialog.rpm_spin.setValue(0)
        dialog.batch_spin.setValue(2)
        with patch.object(QMessageBox, "critical") as critical:
            dialog._analyze()
        critical.assert_called_once()
        self.assertEqual(sorted(dialog.results), [0, 1])
        self.assertTrue(dialog.apply_btn.isEnabled())
        self.assertEqual(dialog.table.item(0, 0).checkState(), Qt.CheckState.Checked)
        self.assertEqual(dialog.table.item(2, 0).checkState(), Qt.CheckState.Unchecked)
        self.assertEqual({c["page_path"] for c in dialog.values()}, {"p.jpg"})
        self.assertEqual(len(dialog.values()), 2)

        fail["on"] = False
        sent.clear()
        dialog._analyze()
        self.assertEqual(sent, [[2, 3]])
        self.assertEqual(sorted(dialog.results), [0, 1, 2, 3])
        self.assertEqual(len(dialog.values()), 4)

    def test_stop_keeps_partial_results(self):
        dialog = ProofreadingDialog(_records(4), None, "Japanese", "Vietnamese", settings=SettingsStub())

        def analyze(batch, *_):
            dialog._request_stop()
            return _result(batch)

        dialog.analyze_batch = analyze
        dialog.rpm_spin.setValue(0)
        dialog.batch_spin.setValue(2)
        dialog._analyze()
        self.assertEqual(sorted(dialog.results), [0, 1])
        self.assertIn("Đã dừng", dialog.status_label.text())
        self.assertTrue(dialog.apply_btn.isEnabled())

    def test_batch_size_has_no_upper_cap_and_the_request_count_follows_it(self):
        dialog = ProofreadingDialog(_records(130), None, "Japanese", "Vietnamese", settings=SettingsStub())
        dialog.batch_spin.setValue(60)
        self.assertEqual(dialog.batch_spin.value(), 60)
        self.assertEqual(dialog.request_estimate_label.text(), "→ 130 box = 3 request")

        dialog.batch_spin.setValue(500)
        self.assertEqual(dialog.batch_spin.value(), 500)
        self.assertEqual(dialog.request_estimate_label.text(), "→ 130 box = 1 request")

        dialog.batch_spin.setValue(10)
        self.assertEqual(dialog.request_estimate_label.text(), "→ 130 box = 13 request")

    def test_request_estimate_counts_only_the_boxes_still_to_send_after_a_partial_run(self):
        def analyze(batch, *_):
            if batch[0]["id"] == 2:
                raise RuntimeError("lỗi")
            return _result(batch)

        dialog = ProofreadingDialog(_records(4), analyze, "Japanese", "Vietnamese", settings=SettingsStub())
        dialog.rpm_spin.setValue(0)
        dialog.batch_spin.setValue(2)
        with patch.object(QMessageBox, "critical"):
            dialog._analyze()

        self.assertEqual(dialog.request_estimate_label.text(), "→ 2 box = 1 request")

    def test_rpm_and_batch_size_are_loaded_and_saved(self):
        settings = SettingsStub()
        dialog = ProofreadingDialog(_records(1), lambda batch, *_: _result(batch), "Japanese", "Vietnamese",
                                    settings=settings)
        self.assertEqual(dialog.rpm_spin.value(), 5)
        self.assertEqual(dialog.batch_spin.value(), 12)
        dialog.rpm_spin.setValue(15)
        dialog.batch_spin.setValue(30)
        dialog._analyze()
        self.assertEqual(settings.values["review_rpm"], 15)
        self.assertEqual(settings.values["review_batch_proofread"], 30)

        again = ProofreadingDialog(_records(1), None, "Japanese", "Vietnamese", settings=settings)
        self.assertEqual((again.rpm_spin.value(), again.batch_spin.value()), (15, 30))

    def test_auto_apply_accepts_the_dialog_after_a_clean_run_only_when_ticked(self):
        settings = SettingsStub()
        dialog = ProofreadingDialog(_records(2), lambda batch, *_: _result(batch), "Japanese", "Vietnamese",
                                    settings=settings)
        dialog.rpm_spin.setValue(0)
        dialog._analyze()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)  # off by default

        dialog.auto_apply_check.setChecked(True)
        self.assertTrue(settings.values["review_auto_apply"])
        dialog._analyze()
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(len(dialog.values()), 2)

        again = ProofreadingDialog(_records(1), None, "Japanese", "Vietnamese", settings=settings)
        self.assertTrue(again.auto_apply_check.isChecked())

    def test_auto_apply_does_not_fire_after_an_error_or_a_stop(self):
        def fails_second(batch, *_):
            if batch[0]["id"] == 1:
                raise RuntimeError("lỗi")
            return _result(batch)

        dialog = ProofreadingDialog(_records(2), fails_second, "Japanese", "Vietnamese", settings=SettingsStub())
        dialog.rpm_spin.setValue(0)
        dialog.batch_spin.setValue(1)
        dialog.auto_apply_check.setChecked(True)
        with patch.object(QMessageBox, "critical"):
            dialog._analyze()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertEqual(sorted(dialog.results), [0])

    def test_spellcheck_auto_apply_needs_at_least_one_change(self):
        def records(before):
            return [{"id": 0, "block": TextBlock(QRectF(0, 0, 10, 10), "t"), "page_path": "p.jpg",
                     "page_label": "p", "block_number": 1, "translation_index": 0, "before": before}]

        def analyze(batch, *_):
            return {0: {"corrected": "đã", "confidence": 0.9, "note": ""}}

        unchanged = TranslationSpellcheckDialog(records("đã"), analyze, "Dịch 1", "Vietnamese", settings=SettingsStub())
        unchanged.rpm_spin.setValue(0)
        unchanged.auto_apply_check.setChecked(True)
        unchanged._analyze()
        self.assertNotEqual(unchanged.result(), unchanged.DialogCode.Accepted)

        changed = TranslationSpellcheckDialog(records("đả"), analyze, "Dịch 1", "Vietnamese", settings=SettingsStub())
        changed.rpm_spin.setValue(0)
        changed.auto_apply_check.setChecked(True)
        changed._analyze()
        self.assertEqual(changed.result(), changed.DialogCode.Accepted)
        self.assertEqual(changed.values()[0]["corrected"], "đã")

    def test_spellcheck_dialog_paces_and_keeps_partial_results(self):
        records = [
            {"id": i, "block": TextBlock(QRectF(0, 0, 10, 10), "t"), "page_path": "p.jpg", "page_label": "p",
             "block_number": i + 1, "translation_index": 0, "before": "đả"}
            for i in range(3)
        ]

        def analyze(batch, *_):
            if batch[0]["id"] == 2:
                raise RuntimeError("lỗi")
            return {r["id"]: {"corrected": "đã", "confidence": 0.9, "note": ""} for r in batch}

        dialog = TranslationSpellcheckDialog(records, analyze, "Dịch 1", "Vietnamese", settings=SettingsStub())
        self.assertEqual(dialog.batch_spin.value(), 20)
        dialog.rpm_spin.setValue(0)
        dialog.batch_spin.setValue(2)
        with patch.object(QMessageBox, "critical"):
            dialog._analyze()
        self.assertEqual(sorted(dialog.results), [0, 1])
        self.assertEqual(dialog.table.item(0, 4).text(), "đã")
        self.assertEqual(dialog.table.item(2, 0).checkState(), Qt.CheckState.Unchecked)
        self.assertTrue(dialog.apply_btn.isEnabled())
        self.assertEqual(len(dialog.values()), 2)


class ApiKeyStoreTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "keys.ini")
        self.settings = QSettings(self.path, QSettings.Format.IniFormat)
        self.clock = FakeClock()
        self.store = ApiKeyStore(self.settings, clock=self.clock)

    def tearDown(self):
        del self.store
        self.settings.sync()
        self._dir.cleanup()

    def test_mask_hides_the_middle_of_the_key(self):
        self.assertEqual(mask_key("AIzaSyABCDEFGHIJKLMNOPQRSTUV"), "AIza…STUV")
        self.assertEqual(mask_key(""), "")

    def test_save_keeps_name_project_and_activates_new_key(self):
        self.store.save("Gemini", "AIza-key-one-0000", "Key chính", "Project A", 250)
        self.store.save("Gemini", "AIza-key-two-1111", "Key phụ", "Project B", 0)
        self.assertEqual(self.store.keys("Gemini"), ["AIza-key-two-1111", "AIza-key-one-0000"])
        self.assertEqual(self.store.active("Gemini"), "AIza-key-two-1111")
        info = self.store.info("Gemini", "AIza-key-one-0000")
        self.assertEqual((info["name"], info["project"], info["daily_limit"]), ("Key chính", "Project A", 250))
        self.assertEqual(self.store.label("Gemini", "AIza-key-one-0000"), "Key chính / Project A")

    def test_usage_is_counted_per_key_and_persists_after_flush(self):
        self.store.save("Gemini", "key-a-0000000000", "A", "P", 20)
        self.store.save("Gemini", "key-b-0000000000", "B", "P", 20)
        self.store.record_usage("Gemini", "key-a-0000000000", tokens=120)
        self.store.record_usage("Gemini", "key-a-0000000000", tokens=80)
        self.store.record_usage("Gemini", "key-a-0000000000", ok=False, rate_limited=True, error="429")
        self.store.record_usage("Gemini", "key-b-0000000000", tokens=5)
        self.store.flush()

        reloaded = ApiKeyStore(QSettings(self.path, QSettings.Format.IniFormat), clock=self.clock)
        a = reloaded.info("Gemini", "key-a-0000000000")
        self.assertEqual((a["total_requests"], a["today_requests"], a["total_tokens"]), (3, 3, 200))
        self.assertEqual((a["rate_limited"], a["last_error"]), (1, "429"))
        self.assertEqual(reloaded.info("Gemini", "key-b-0000000000")["total_requests"], 1)
        self.assertEqual(a["name"], "A")

    def test_today_counter_rolls_over_but_totals_stay(self):
        self.store.record_usage("Gemini", "key-a-0000000000", tokens=10)
        self.clock.now += 3 * 86400
        self.assertEqual(self.store.info("Gemini", "key-a-0000000000")["today_requests"], 0)
        self.store.record_usage("Gemini", "key-a-0000000000")
        info = self.store.info("Gemini", "key-a-0000000000")
        self.assertEqual((info["today_requests"], info["total_requests"]), (1, 2))

    def test_remove_drops_key_stats_and_moves_active(self):
        self.store.save("Gemini", "key-a-0000000000", "A")
        self.store.save("Gemini", "key-b-0000000000", "B")
        self.store.record_usage("Gemini", "key-b-0000000000")
        self.store.remove("Gemini", "key-b-0000000000")
        self.assertEqual(self.store.keys("Gemini"), ["key-a-0000000000"])
        self.assertEqual(self.store.active("Gemini"), "key-a-0000000000")
        self.assertEqual(self.store.info("Gemini", "key-b-0000000000")["total_requests"], 0)

    def test_reset_usage_keeps_name(self):
        self.store.save("Gemini", "key-a-0000000000", "A", "P", 10)
        self.store.record_usage("Gemini", "key-a-0000000000", tokens=9)
        self.store.reset_usage("Gemini", "key-a-0000000000")
        info = self.store.info("Gemini", "key-a-0000000000")
        self.assertEqual((info["total_requests"], info["total_tokens"], info["name"]), (0, 0, "A"))

    def test_dialog_lists_names_and_usage_and_edits_details(self):
        self.store.save("Gemini", "key-a-0000000000", "Key chính", "Project A", 20)
        self.store.save("Gemini", "key-b-0000000000", "Key phụ", "Project B", 0)
        self.store.record_usage("Gemini", "key-a-0000000000", tokens=50)
        parent = QWidget()
        parent.api_keys = self.store
        dialog = ApiKeyManagerDialog(parent)

        self.assertEqual(dialog.table.rowCount(), 2)
        names = [dialog.table.item(row, 1).text() for row in range(2)]
        self.assertEqual(names, ["Key phụ", "Key chính"])
        self.assertEqual(dialog.table.item(0, 0).text(), "●")  # active key
        self.assertEqual(dialog.table.item(1, 4).text(), "1/20")

        dialog.table.selectRow(1)
        self.assertEqual(dialog.name_edit.text(), "Key chính")
        self.assertEqual(dialog.limit_spin.value(), 20)
        dialog.name_edit.setText("Key chính 2")
        dialog._save_key()
        self.assertEqual(self.store.info("Gemini", "key-a-0000000000")["name"], "Key chính 2")
        self.assertEqual(self.store.active("Gemini"), "key-b-0000000000")  # editing does not switch key

        dialog.table.selectRow(1)
        dialog._set_active()
        self.assertEqual(self.store.active("Gemini"), "key-a-0000000000")


if __name__ == "__main__":
    unittest.main()
