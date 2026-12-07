"""The directory of skills (skills.sh): a search on the person's request, what is kept of the answer, where it is looked for (never with the GitHub token), and how a
hit is found again in its repository. A fake directory and a fake GitHub, no network."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-dir-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import github  # noqa: E402
from lutin import third_party_skills as S  # noqa: E402

from fake_github import FauxGithub, depot_type  # noqa: E402


def answer(*skills, status=200):
    """A fake of skills.sh answering every search with `skills` ({source, skillId, name, installs}); it keeps what it was asked."""
    asked = []

    def http(url, headers=None):
        asked.append((url, dict(headers or {})))
        return (
            status,
            {},
            json.dumps({"query": "x", "searchType": "fuzzy", "skills": list(skills), "count": len(skills)}).encode(),
        )

    http.asked = asked
    return http


def hit(source, skill, installs=10, name=None):
    return {"id": source + "/" + skill, "source": source, "skillId": skill, "name": name or skill, "installs": installs}


class Directory(unittest.TestCase):
    def setUp(self):
        S.CACHE.clear()

    def test_a_search_keeps_the_github_skills_in_the_order_of_the_directory_with_their_installs(self):
        http = answer(
            hit("anthropics/skills", "pdf", 245736),
            hit("a/b", "docx", 12, name="Word files"),
            hit("A/B", "docx", 11),  # the same skill again (a repository is not case sensitive)
            hit("mintlify.com", "mintlify", 5),  # a skill published on a website, not on GitHub
            hit("../x", "y"),
            hit("a/b/c", "d"),
            hit("a/b", "bad name!"),
            {"source": 3, "skillId": "x"},
            "not a hit",
        )
        found = S.directory_search("pdf", http)
        self.assertEqual(
            found,
            [
                {"depot": "anthropics/skills", "skill": "pdf", "nom": "pdf", "installs": 245736},
                {"depot": "a/b", "skill": "docx", "nom": "Word files", "installs": 12},
            ],
        )

    def test_the_request_goes_to_the_directory_only_with_the_words_and_never_carries_the_github_token(self):
        http = answer(hit("a/b", "c"))
        with mock.patch.object(github, "github_token", return_value="ghp_secret"):
            S.directory_search("  pdf   forms ", http, limit=15)
            real = github.headers_for("https://skills.sh/api/search?q=pdf")
        url, headers = http.asked[0]
        self.assertEqual(url, "https://skills.sh/api/search?q=pdf+forms&limit=15")
        self.assertNotIn("ghp_secret", json.dumps(headers))
        self.assertEqual(real, {}, "the account of GitHub is sent to api.github.com only: skills.sh never sees it")

    def test_the_same_search_is_not_asked_twice_in_a_few_minutes(self):
        http = answer(hit("a/b", "c"))
        S.directory_search("pdf", http)
        S.directory_search("pdf", http)
        self.assertEqual(len(http.asked), 1)
        S.directory_search("docx", http)
        self.assertEqual(len(http.asked), 2)

    def test_too_short_a_search_asks_nothing(self):
        http = answer()
        for text in ("", " ", "a", None):
            with self.assertRaises(ValueError, msg=repr(text)):
                S.directory_search(text, http)
        self.assertEqual(http.asked, [])

    def test_a_directory_that_fails_is_a_message_never_a_crash(self):
        for status in (429, 500, 503, 404):
            with self.assertRaises(ValueError, msg=status):
                S.directory_search("pdf", answer(status=status))
            S.CACHE.clear()

        def down(url, headers=None):
            raise OSError("no route")

        with self.assertRaises(ValueError) as caught:
            S.directory_search("pdf", down)
        self.assertIn("no route", str(caught.exception))
        for body in (b"<html>", b"[]", b'{"skills": 3}', b"null"):
            S.CACHE.clear()
            with mock.patch.object(S, "default_http", lambda url, headers=None, body=body: (200, {}, body)):
                try:
                    found = S.directory_search("pdf")
                except ValueError:
                    continue
                self.assertEqual(found, [], body)

    def test_a_result_is_cut_to_the_limit_and_the_installs_are_numbers(self):
        http = answer(*[hit("a/b", "s%d" % i, installs=("many" if i == 0 else i)) for i in range(50)])
        found = S.directory_search("skill", http, limit=10)
        self.assertEqual(len(found), 10)
        self.assertEqual(found[0]["installs"], 0, "an install count that is not a number is none")
        self.assertTrue(all(isinstance(item["installs"], int) for item in found))


class Resolve(unittest.TestCase):
    def setUp(self):
        S.CACHE.clear()

    def test_a_hit_is_found_again_in_its_repository_by_the_name_of_its_folder(self):
        github_fake = FauxGithub({"anthropics/skills": depot_type()})
        self.assertEqual(S.resolve_skill_dir("anthropics/skills", "pdf", github_fake), "skills/pdf")
        self.assertEqual(S.resolve_skill_dir("anthropics/skills", "docx", github_fake), "skills/docx")

    def test_the_least_nested_copy_wins_and_a_missing_skill_says_so(self):
        github_fake = FauxGithub(
            {
                "a/b": {
                    "deep/er/x/SKILL.md": "---\nname: x\n---\n",
                    "skills/x/SKILL.md": "---\nname: x\n---\n",
                    "y/SKILL.md": "---\nname: y\n---\n",
                }
            }
        )
        self.assertEqual(S.resolve_skill_dir("a/b", "x", github_fake), "skills/x")
        with self.assertRaises(ValueError) as caught:
            S.resolve_skill_dir("a/b", "missing", github_fake)
        self.assertIn("plus dans son dépôt", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
