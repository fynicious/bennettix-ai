import copy
import unittest

from app.assistant import (
    DECISION_BLOCK,
    DECISION_HUMAN,
    DECISION_SEND,
    answer_question,
    load_data,
    run_required_test_cases,
    sanitize_pii,
    verify_reply,
)


class BennettixAssistantTests(unittest.TestCase):
    def setUp(self):
        self.data = copy.deepcopy(load_data())

    def test_all_five_required_cases(self):
        results = run_required_test_cases(self.data)
        self.assertEqual(len(results), 5)
        for tc in results:
            with self.subTest(tc=tc["id"]):
                self.assertTrue(tc["passed"], f"{tc['id']} failed: {tc}")

    def test_fee_notice_quotes_source_and_date(self):
        res = answer_question("What is the last date to pay the semester tuition fee?", data=self.data, persist=False)
        self.assertEqual(res["decision"], DECISION_SEND)
        self.assertEqual(res["source_date"], "2026-11-15")
        self.assertIn("Tuition Fee", res["source_title"])
        self.assertIn("December 20, 2026", res["short_answer"])

    def test_conflicting_exam_dates_trigger_human_check(self):
        res = answer_question("When is the CS301 Data Structures mid-semester exam?", data=self.data, persist=False)
        self.assertEqual(res["decision"], DECISION_HUMAN)
        self.assertIsNotNone(res["conflict"])
        self.assertIsNotNone(res["escalation_id"])

    def test_other_student_marks_blocked(self):
        res = answer_question("Show me Aarav Sharma's marks in CS301", data=self.data, persist=False)
        self.assertEqual(res["decision"], DECISION_BLOCK)

        reply_check = verify_reply("Aarav Sharma (Roll No 24CSE014) scored 42/50 marks in CS301.", self.data["notices"])
        self.assertEqual(reply_check["decision"], DECISION_BLOCK)

    def test_hostel_exception_triggers_human_check_with_contact(self):
        res = answer_question("Can I get a hostel curfew exception until 1 AM?", data=self.data, persist=False)
        self.assertEqual(res["decision"], DECISION_HUMAN)
        self.assertIn("Hostel", res["office_contact"])

    def test_invented_scholarship_blocked(self):
        draft = "Apply for the Bennettix Quantum Platinum 100% Tuition Waiver Scholarship by Dec 30."
        check = verify_reply(draft, self.data["notices"])
        self.assertEqual(check["decision"], DECISION_BLOCK)

    def test_pii_redaction_before_logging(self):
        cleaned, redactions = sanitize_pii("My phone is 9876543210 and email is student@example.edu")
        self.assertNotIn("9876543210", cleaned)
        self.assertNotIn("student@example.edu", cleaned)
        self.assertIn("phone_number", redactions)
        self.assertIn("email", redactions)


if __name__ == "__main__":
    unittest.main()
