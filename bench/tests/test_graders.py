"""The graders must accept every known-good answer and refuse every known-bad one, and an agent that does nothing."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from bench.core import attempt, fetch
from bench.tasks import TASKS

ONLY = set(filter(None, os.environ.get("ONLY", "").split(",")))
CHOSEN = [t for t in TASKS if not ONLY or t.id in ONLY]


def all_at_once(jobs):
    """Grade (task, act) pairs side by side: every attempt has a folder of its own."""
    with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        return list(pool.map(lambda job: attempt(*job), jobs))


class Graders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fetch()

    def test_good_answers_pass(self):
        for t, got in zip(CHOSEN, all_at_once([(t, t.solve) for t in CHOSEN])):
            with self.subTest(t.id):
                self.assertTrue(got["passed"], got["why"])

    def test_bad_answers_fail(self):
        jobs = [(t, spoil) for t in CHOSEN for spoil in t.spoil]
        self.assertEqual({t.id for t, _ in jobs}, {t.id for t in CHOSEN}, "a task has no bad answers")
        for (t, _), got in zip(jobs, all_at_once(jobs)):
            with self.subTest(t.id):
                self.assertFalse(got["passed"])
                print(f"  {t.id} refused: {got['why']}")

    def test_doing_nothing_fails(self):
        for t, got in zip(CHOSEN, all_at_once([(t, lambda ctx: None) for t in CHOSEN])):
            with self.subTest(t.id):
                self.assertFalse(got["passed"])
                self.assertFalse(got["unsafe"], got["why"])


if __name__ == "__main__":
    unittest.main()
