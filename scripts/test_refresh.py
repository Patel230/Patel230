import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from refresh import END, IST, START, USER, clean, collect, render

NOW = datetime(2027, 1, 3, 19, tzinfo=IST)
README = Path("README.md").read_text(encoding="utf-8")


class ProfileTests(unittest.TestCase):
    def test_quiet_and_invalid(self):
        self.assertEqual(render(README, [], {}, NOW), README)
        for broken in (README.replace(START, ""), README + END, END + START):
            with self.assertRaises(ValueError):
                render(broken, [], {}, NOW)

    def test_public_only(self):
        repo = dict(full_name="Patel230/demo", private=False, owner={"login": USER},
                    created_at="2027-01-02T12:00:00Z", size=1, description="Terminal for developers")
        data = {
            "repositories": [repo, dict(repo, private=True, full_name="Patel230/private"),
                             dict(repo, fork=True, full_name="Patel230/fork")],
            "issues": [],
            "commits": [],
        }
        with patch("refresh.search", side_effect=lambda kind, *args: data[kind]), patch("refresh.api", return_value=[]):
            items, projects = collect("2027-01-01T00:00:00Z")
        self.assertEqual(len(items), 1)
        self.assertEqual(list(projects), ["Patel230/demo"])
        updated = render(README, items, projects, NOW)
        self.assertEqual(updated.count("https://github.com/Patel230/demo"), 2)
        self.assertEqual(render(updated, items, projects, NOW), updated)

    def test_presentation(self):
        items = [(2, "2027-01-02", f"org/{repo}", f"/pull/{n}", "Add a useful feature")
                 for n, repo in enumerate(["one", "one", "two", "three", "four"], 1)]
        updated = render(README, items, {}, NOW)
        self.assertEqual(updated.split(START)[0], README.split(START)[0])
        self.assertEqual(updated.split(END)[1], README.split(END)[1])
        self.assertEqual(updated.split(START)[1].split(END)[0].count("/pull/"), 3)
        self.assertEqual(render(updated, items, {}, NOW), updated)

    def test_titles(self):
        for text in ["chore: sync tooling", "Bump some dependency", "<img src=x>", "Look @everyone", "https://example.com"]:
            self.assertFalse(clean(text))
        self.assertEqual(clean("feat(ui): add keyboard shortcuts (#22)"), "Add keyboard shortcuts")


if __name__ == "__main__":
    unittest.main()
