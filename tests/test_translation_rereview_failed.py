from unittest import TestCase
from unittest.mock import patch

from manga_ai.io import read_json, write_json
from manga_ai.translation import bilingual, service
from tests import test_translation_continuity as fixtures
from tools.rereview_failed import rereview_project


class RereviewFailedTests(TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)
        self.run = service.prepare(self.project)["data"]
        self.group = self.run["groups"][0]

        def initial_call(profile, system, payload):
            if "draft_translations" in payload:
                raise TimeoutError("timed out")
            raw, _ = fixtures.ContinuityTests.answer(payload, "Tôi chào cậu.")
            return raw, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}}

        with patch.object(service, "call_provider", side_effect=initial_call):
            service.run_group(self.project, self.run["id"], self.group["id"])

    def test_reuses_signed_draft_after_failed_or_skipped_review(self):
        state = service.load(self.project)
        group = state["runs"][-1]["groups"][0]
        group["attempts"][-1]["dialogue_review"]["status"] = "skipped_input_limit"
        service.save(self.project, state)

        def review_call(profile, system, payload):
            self.assertIn("draft_translations", payload)
            self.assertEqual(payload["draft_translations"][0]["vi"], "Tôi chào cậu.")
            current = service.load(self.project)["runs"][-1]["groups"][0]
            self.assertEqual(current["status"], "completed")
            raw, _ = fixtures.ContinuityTests.answer(payload, "Tớ chào cậu.")
            return raw, {"usage": {"prompt_tokens": 25, "completion_tokens": 6}}

        with patch.object(service, "call_provider", side_effect=review_call) as call:
            self.assertEqual(rereview_project(self.project)[0]["after"], "skipped_input_limit")
            call.assert_not_called()
            self.assertEqual(rereview_project(self.project, apply=True)[0]["after"], "completed")
            self.assertEqual(rereview_project(self.project, apply=True), [])
        self.assertEqual(call.call_count, 1)
        saved = service.load(self.project)["runs"][-1]["groups"][0]
        self.assertEqual(saved["results"][0]["semantic_translation"], "Tớ chào cậu.")
        self.assertNotIn("dialogue_review_failed", saved["results"][0].get("qa_warnings", []))
        self.assertTrue(saved["attempts"][-1]["draft_reused"])
        self.assertEqual(saved["attempts"][-1]["usage"], {"prompt_tokens": 25, "completion_tokens": 6})
        self.assertEqual(saved["attempts"][0]["usage"], {"prompt_tokens": 10, "completion_tokens": 5})

    def test_mismatched_draft_and_approved_translation_never_call_provider(self):
        checkpoint = bilingual.draft_file(self.project, self.run, self.group)
        saved = read_json(checkpoint)
        write_json(checkpoint, {**saved, "signature": "stale"})
        original = self.project.read_bytes()
        with patch.object(service, "call_provider") as call:
            self.assertIn("khớp chữ ký", rereview_project(self.project, apply=True)[0]["error"])
            self.assertEqual(self.project.read_bytes(), original)
            write_json(checkpoint, saved)
            segment_id = self.group["targets"][0]["id"]
            service.accept(self.project, self.run["id"], [{"id": segment_id, "text": "Mình chào cậu."}])
            self.assertIn("duyệt", rereview_project(self.project, apply=True)[0]["error"])
            call.assert_not_called()

    def test_failed_rereview_preserves_previous_results(self):
        previous = service.load(self.project)["runs"][-1]["groups"][0]
        with patch.object(service, "call_provider", side_effect=TimeoutError("mock timeout")) as call:
            report = rereview_project(self.project, apply=True)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(report[0]["after"], "failed")
        saved = service.load(self.project)["runs"][-1]["groups"][0]
        self.assertEqual(saved["results"], previous["results"])
        self.assertEqual(saved["attempts"][-1]["dialogue_review"]["retry_error"], "mock timeout")

    def test_successful_rereview_preserves_a_later_slip_repair(self):
        state = service.load(self.project)
        row = state["runs"][-1]["groups"][0]["results"][0]
        row["history"] = [{"reason": "slip_retry", "text": row["semantic_translation"]}]
        row["semantic_translation"] = "Xin chào."
        service.save(self.project, state)
        with patch.object(service, "call_provider",
                          side_effect=lambda p, s, b: fixtures.ContinuityTests.answer(b)):
            self.assertEqual(rereview_project(self.project, apply=True)[0]["after"], "completed")
        group = service.load(self.project)["runs"][-1]["groups"][0]
        self.assertEqual(group["results"][0]["semantic_translation"], "Xin chào.")
        self.assertEqual(group["results"][0]["history"], row["history"])
        self.assertNotIn("dialogue_review_failed", group["results"][0]["qa_warnings"])
        self.assertEqual(group["attempts"][-1]["dialogue_review"]["retained_repair_ids"], [row["id"]])
