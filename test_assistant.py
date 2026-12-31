import tempfile
import unittest
from pathlib import Path

from assistant import (
    StudyAssistant,
    StudyConfig,
    calculate_sm2,
    extract_json_payload,
)


class StudyAssistantTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.config = StudyConfig(provider="demo", model="demo-local", db_path=self.db_path)
        self.assistant = StudyAssistant(self.config)

    def tearDown(self) -> None:
        self.assistant.close()
        self._tmp.cleanup()

    def test_sm2_progression_and_reset(self) -> None:
        reps, interval, ease, _ = calculate_sm2(quality=5, repetitions=0, interval=0, ease_factor=2.5)
        self.assertEqual((reps, interval), (1, 1))
        self.assertGreaterEqual(ease, 2.5)

        reps, interval, ease, _ = calculate_sm2(quality=4, repetitions=reps, interval=interval, ease_factor=ease)
        self.assertEqual((reps, interval), (2, 6))

        reps, interval, _, _ = calculate_sm2(quality=1, repetitions=reps, interval=interval, ease_factor=ease)
        self.assertEqual((reps, interval), (0, 1))

    def test_extract_json_payload_from_markdown_fence(self) -> None:
        raw = 'إليك النتيجة:\n```json\n{"questions": [{"question": "س؟"}]}\n```'
        parsed = extract_json_payload(raw)
        self.assertEqual(parsed["questions"][0]["question"], "س؟")

    def test_chat_persists_history(self) -> None:
        reply = self.assistant.chat("اشرح لي الكسور")
        self.assertIn("الوضع التجريبي", reply)
        history = self.assistant.storage.get_recent_messages()
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(history[1]["role"], "assistant")

    def test_explain_quiz_flashcards_plan_summarize(self) -> None:
        explanation = self.assistant.explain("الجاذبية", level="1")
        self.assertIn("الجاذبية", explanation)

        quiz = self.assistant.generate_quiz("الجبر", num_questions=2, difficulty="2")
        self.assertEqual(len(quiz), 2)
        self.assertIn("options", quiz[0])

        cards = self.assistant.create_flashcards("الخوارزميات", count=3)
        self.assertEqual(len(cards), 3)
        due = self.assistant.storage.get_due_flashcards()
        self.assertEqual(len(due), 3)

        review_res = self.assistant.storage.update_flashcard_review(int(due[0]["id"]), 5)
        self.assertEqual(review_res["interval_days"], 1)

        plan = self.assistant.build_study_plan(["الرياضيات", "الفيزياء"], days=5, hours_per_day=3)
        self.assertIn("الرياضيات", plan)
        self.assertIsNotNone(self.assistant.storage.get_latest_plan())

        summary = self.assistant.summarize("الطاقة لا تفنى ولا تستحدث من العدم.")
        self.assertIn("ملخص", summary)

        stats = self.assistant.storage.get_stats()
        self.assertEqual(stats["total_cards"], 3)
        self.assertEqual(stats["due_cards"], 2)
        self.assertEqual(stats["plans_saved"], 1)


if __name__ == "__main__":
    unittest.main()
