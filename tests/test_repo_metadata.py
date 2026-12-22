import unittest

from scripts.repo_metadata import context, homepage_link, public_metadata, star_count
from scripts.repo_state import snapshot


class TestRepoMetadata(unittest.TestCase):
    def test_requires_explicit_public_visibility_and_private_false(self):
        base = dict(id=1, full_name="example/public", private=False, visibility="public",
                    description="Public info", stargazers_count=12345, topics=["tool"], language="Go")
        result = public_metadata([base, {**base, "full_name": "example/private", "private": True},
                                  {**base, "full_name": "example/internal", "visibility": "internal"},
                                  {k: v for k, v in {**base, "full_name": "example/missing"}.items()
                                   if k != "visibility"}])
        self.assertEqual(set(result), {"example/public"})
        self.assertIn("★ 12.3k", context(result["example/public"], tags=True))
        self.assertIn("Topics: tool", context(result["example/public"], tags=True))

    def test_volatile_metadata_not_in_state(self):
        repo = dict(id=1, full_name="example/public", private=False, visibility="public",
                    language="Go", stargazers_count=1)
        self.assertEqual(snapshot([repo], []), snapshot([{**repo, "stargazers_count": 500}], []))
        self.assertNotEqual(public_metadata([repo]), public_metadata([{**repo, "stargazers_count": 500}]))

    def test_unknown_stars_omitted(self):
        self.assertEqual(star_count(None), "")
        self.assertEqual(star_count(0), "★ 0")
        self.assertEqual(star_count(1_200_000), "★ 1.2m")

    def test_homepage_links_have_readable_label(self):
        self.assertEqual(homepage_link("https://padloc.app"), "🔗 [padloc.app](https://padloc.app)")
        self.assertIn("%28", homepage_link("https://example.org/a(b)"))
        self.assertNotIn("](", homepage_link("javascript:alert(1)"))
