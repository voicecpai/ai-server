import unittest

from app.services import evaluation_service


class EvaluationServiceTests(unittest.TestCase):
    def test_evaluate_translation_quality_passes_for_similar_back_translation(self):
        result = evaluation_service.evaluate_translation_quality(
            source_text="회의는 3시에 시작합니다.",
            translated_text="The meeting starts at 3 o'clock.",
            back_translated_text="회의는 3시에 시작합니다.",
            glossary_terms=[{"sourceTerm": "회의", "targetTerm": "meeting"}],
        )

        self.assertTrue(result["passed"])
        self.assertIn(result["level"], {"high", "medium"})
        self.assertGreaterEqual(result["score"], 0.7)

    def test_evaluate_translation_quality_fails_when_numbers_change(self):
        result = evaluation_service.evaluate_translation_quality(
            source_text="회의는 3시에 시작합니다.",
            translated_text="The meeting starts at 5 o'clock.",
            back_translated_text="회의는 5시에 시작합니다.",
            glossary_terms=None,
        )

        self.assertFalse(result["passed"])
        self.assertEqual(result["level"], "low")
        self.assertIn("숫자 정보", result["reason"])
