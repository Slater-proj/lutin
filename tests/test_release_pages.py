"""GitHub's API is limited to 60 requests per hour and per address (HTTP 403 after that): Colibri, ExLlamaV3, TabbyAPI and
llama.cpp then read their versions from the public pages of github.com."""

import unittest

import context  # noqa: F401
from lutin import colibri, exllamav3, updates  # noqa: E402
from lutin import llamacpp_engine as llamacpp  # noqa: E402

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)

SHA = "c" * 40
ATOM = '<feed><entry><id>tag:github.com,2008:Repository/1/b200</id><link href="https://github.com/ggml-org/llama.cpp/releases/tag/b200"/></entry><entry><link href="https://github.com/ggml-org/llama.cpp/releases/tag/b199"/></entry><entry><link href="https://github.com/ggml-org/llama.cpp/releases/tag/v0.9.0"/></entry></feed>'
COMMITS = "<feed><entry><id>tag:github.com,2008:Grit::Commit/%s</id></entry></feed>" % SHA


def page(url):
    return '<a href="/ggml-org/llama.cpp/releases/download/%s/llama-%s-bin-win-cpu-x64.zip">x</a>' % (
        url.rsplit("/", 1)[1],
        url.rsplit("/", 1)[1],
    )


def http_without_api(url, headers=None):
    """Everything that goes through the API answers 403; the public pages answer."""
    if "api.github.com" in url:
        return 403, {}, b""
    if url.endswith("/releases/latest"):
        return 200, {"x-lutin-url-finale": "https://github.com/x/y/releases/tag/v2.1.0"}, b""
    if url.endswith("releases.atom"):
        return 200, {}, ATOM.encode()
    if "expanded_assets" in url:
        return 200, {}, (b"" if url.endswith("b200") else page(url).encode())
    if url.endswith("commits/main.atom"):
        return 200, {}, COMMITS.encode()
    return 404, {}, b""


class WithoutApi(unittest.TestCase):
    def test_colibri_reads_its_version_from_the_page_when_the_api_refuses(self):
        self.assertEqual(colibri.latest_version(http_without_api), "2.1.0")

    def test_exllamav3_and_tabbyapi_too(self):
        self.assertEqual(exllamav3.latest_lib_version(http_without_api), "2.1.0")
        self.assertEqual(exllamav3.latest_commit(http_without_api), SHA)

    def test_without_any_answer_the_error_says_the_request_limit(self):
        def dead(url, headers=None):
            return (403, {}, b"") if "api.github.com" in url else (404, {}, b"")

        with self.assertRaises(ValueError) as e:
            colibri.latest_version(dead)
        self.assertIn("403", str(e.exception))
        self.assertIn("limite", str(e.exception))

    def test_the_most_recent_releases_whose_label_fits(self):
        releases = updates.releases_from_page("ggml-org/llama.cpp", r"b\d+", 4, http=http_without_api)
        self.assertEqual(
            [r["tag_name"] for r in releases], ["b200", "b199"], "v0.9.0 n'est pas une version à installer"
        )
        self.assertEqual(
            releases[0]["assets"],
            [],
            "une publication encore vide (binaires en cours de construction) est gardée telle quelle",
        )
        self.assertEqual(releases[1]["assets"][0]["name"], "llama-b199-bin-win-cpu-x64.zip")
        self.assertEqual(
            releases[1]["assets"][0]["browser_download_url"],
            "https://github.com/ggml-org/llama.cpp/releases/download/b199/llama-b199-bin-win-cpu-x64.zip",
        )

    def test_llamacpp_chooses_the_most_recent_release_that_has_its_files(self):
        releases = updates.releases_from_page("ggml-org/llama.cpp", r"b\d+", 4, http=http_without_api)
        tag, assets = llamacpp.choose_files(releases, "windows", "amd64", "cpu")
        self.assertEqual(tag, "b199")
        self.assertEqual(len(assets), 1)


if __name__ == "__main__":
    unittest.main()
