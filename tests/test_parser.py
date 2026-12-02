import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.parser import parse_note, parse_section, is_closed, item_id  # noqa: E402


FIXTURE = Path(__file__).parent / "fixtures" / "sample.md"


class ParserFixtureTests(unittest.TestCase):
    def setUp(self):
        self.items = parse_note(FIXTURE, FIXTURE.parent)

    def _by_index(self, n):
        matches = [i for i in self.items if i["item_index"] == n]
        self.assertEqual(len(matches), 1, f"expected one item {n}, got {matches}")
        return matches[0]

    def test_nine_items(self):
        self.assertEqual([i["item_index"] for i in self.items], list(range(1, 10)))

    def test_closed_owner_line(self):
        self.assertEqual(self._by_index(1)["status"], "closed")

    def test_closed_resolved_from_vault(self):
        self.assertEqual(self._by_index(2)["status"], "closed")

    def test_open_waiting_on_owner(self):
        item = self._by_index(3)
        self.assertEqual(item["status"], "open")
        self.assertTrue(item["waiting_on_owner"])

    def test_closed_owner_confirmed(self):
        self.assertEqual(self._by_index(4)["status"], "closed")

    def test_closed_task_added(self):
        self.assertEqual(self._by_index(5)["status"], "closed")

    def test_open_no_sub_bullets(self):
        for n, tag in ((6, "Contact"), (7, "Spelling")):
            item = self._by_index(n)
            self.assertEqual(item["status"], "open")
            self.assertEqual(item["tag"], tag)
            self.assertFalse(item["waiting_on_owner"])

    def test_closed_resolved_by_assistant(self):
        self.assertEqual(self._by_index(8)["status"], "closed")

    def test_not_confirmed_is_not_closed(self):
        item = self._by_index(9)
        self.assertEqual(item["status"], "open")
        self.assertFalse(is_closed(item["body"]))

    def test_needs_review_ignored(self):
        # Frontmatter says needs_review: false, but open items still parse.
        opens = [i for i in self.items if i["status"] == "open"]
        self.assertEqual([i["item_index"] for i in opens], [3, 6, 7, 9])

    def test_stable_id(self):
        item = self._by_index(3)
        self.assertEqual(
            item["id"],
            item_id(item["note_path"], item["item_index"], item["first_line"]),
        )
        self.assertEqual(len(item["id"]), 16)


class MarkerUnitTests(unittest.TestCase):
    def test_no_task_dot(self):
        self.assertTrue(is_closed("1. [Task?] q?\n   - Owner (2026-11-16): Done. No task.\n"))

    def test_empty_section(self):
        self.assertEqual(parse_section("", "x.md"), [])


if __name__ == "__main__":
    unittest.main()
