import unittest

from meeting_agent.council import Answer, Council


def answer(question):
    return Answer("Evidence-based fixture answer", ("fixture:reference",))


def review(question, reviewer_id, others):
    return list(others)


def synthesis(question, answers, ranking):
    return Answer("Combined fixture answer", ("fixture:reference",))


def failure(*args):
    raise TimeoutError("fixture failure")


class CouncilTests(unittest.TestCase):
    def make(self, researchers=None, reviewer=review, synth=synthesis, budget=7):
        return Council(researchers or dict(a=answer, b=answer, c=answer), reviewer, synth, budget)

    def test_external_research_is_blocked_by_default(self):
        council = self.make()
        self.assertEqual(council.run("Question")["state"], "blocked")
        self.assertEqual(council.calls, 0)

    def test_truthy_string_is_not_public_authorization(self):
        council = self.make()
        self.assertEqual(council.run("Question", public="true")["state"], "blocked")
        self.assertEqual(council.calls, 0)

    def test_complete_run_has_bounded_seven_calls(self):
        result = self.make().run("Question", public=True)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["calls"], 7)
        self.assertEqual(set(result["ranking"]), {"a", "b", "c"})

    def test_reviewer_does_not_receive_own_answer(self):
        researchers = {
            name: (lambda q, name=name: Answer(name, ("fixture:reference",)))
            for name in ("a", "b", "c")
        }
        seen = []

        def spy(q, reviewer_id, others):
            seen.append(reviewer_id)
            self.assertNotIn(reviewer_id, [a.text for a in others.values()])
            self.assertEqual(set(others), {"A", "B"})
            return list(others)

        self.make(researchers, reviewer=spy).run("Question", public=True)
        self.assertEqual(len(seen), 3)

    def test_invalid_vote_cannot_create_a_ranking(self):
        result = self.make(reviewer=lambda *args: ["self", "A"]).run("Question", public=True)
        self.assertEqual(result["ranking"], {})
        self.assertEqual(len(result["failures"]), 3)

    def test_duplicate_vote_is_rejected(self):
        result = self.make(reviewer=lambda *args: ["A", "A"]).run("Question", public=True)
        self.assertEqual(result["ranking"], {})

    def test_two_successful_answers_do_not_claim_consensus(self):
        result = self.make(dict(a=answer, b=answer, c=failure)).run("Question", public=True)
        self.assertEqual(len(result["answers"]), 2)
        self.assertEqual(result["ranking"], {})
        self.assertIsNotNone(result["synthesis"])

    def test_single_success_skips_review_and_synthesis(self):
        result = self.make(dict(a=answer, b=failure, c=failure)).run("Question", public=True)
        self.assertEqual(result["state"], "single_opinion")
        self.assertIsNone(result["synthesis"])
        self.assertEqual(result["calls"], 3)

    def test_all_failures_remain_explicit(self):
        result = self.make(dict(a=failure, b=failure, c=failure)).run("Question", public=True)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(len(result["failures"]), 3)

    def test_synthesis_failure_preserves_answers(self):
        result = self.make(synth=failure).run("Question", public=True)
        self.assertEqual(result["state"], "partial")
        self.assertEqual(len(result["answers"]), 3)

    def test_unknown_synthesis_source_is_rejected(self):
        result = self.make(synth=lambda *args: Answer("Invented", ("unknown",))).run(
            "Question", public=True
        )
        self.assertEqual(result["state"], "partial")
        self.assertIsNone(result["synthesis"])

    def test_invalid_research_contract_is_rejected(self):
        result = self.make(dict(a=lambda q: Answer("", ()), b=answer, c=answer)).run(
            "Question", public=True
        )
        self.assertNotIn("a", result["answers"])
        self.assertEqual(len(result["failures"]), 1)

    def test_budget_is_not_reset_between_runs(self):
        council = self.make(budget=4)
        first = council.run("Question", public=True)
        self.assertEqual(first["calls"], 4)
        self.assertEqual(first["ranking"], {})
        second = council.run("Question", public=True)
        self.assertEqual(second["calls"], 0)
        self.assertEqual(council.calls, 4)

    def test_low_budget_never_falls_back_to_more_calls(self):
        council = self.make(budget=1)
        result = council.run("Question", public=True)
        self.assertEqual(result["state"], "single_opinion")
        self.assertEqual(council.calls, 1)

    def test_bad_question_and_budget_are_rejected(self):
        for question in ("", " ", "x" * 2001):
            with self.subTest(question=question[:10]), self.assertRaises(ValueError):
                self.make().run(question, public=True)
        for budget in (True, 0, 8):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                self.make(budget=budget)


if __name__ == "__main__":
    unittest.main()
