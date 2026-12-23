import unittest

from cereja.system._context.models import ContextResult, ContextSnippet, SkippedFile
from cereja.system._context.query import (
    build_search_result,
    extract_snippets,
    finalize_response,
)


class ContextQueryTest(unittest.TestCase):
    def test_build_search_result_preserves_and_semantics_and_score(self):
        result, snippets_truncated = build_search_result(
            path="C:/repo/a-auth.md",
            root="C:/repo",
            relative_path="a-auth.md",
            size_bytes=27,
            text="Auth cache\nCACHE auth again\n",
            terms=("auth", "cache"),
            max_snippets=1,
            max_snippet_chars=40,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.score, 1004)
        self.assertEqual(result.match_count, 4)
        self.assertEqual(result.snippets, (ContextSnippet(1, "Auth cache"),))
        self.assertTrue(snippets_truncated)

    def test_build_search_result_rejects_missing_and_term(self):
        result, truncated = build_search_result(
            path="C:/repo/auth.md",
            root="C:/repo",
            relative_path="auth.md",
            size_bytes=4,
            text="auth",
            terms=("auth", "cache"),
            max_snippets=2,
            max_snippet_chars=40,
        )
        self.assertIsNone(result)
        self.assertFalse(truncated)

    def test_snippets_cover_a_term_hidden_by_repeated_matches(self):
        snippets, truncated = extract_snippets(
            "MODE = 1\nMODE = 2\nRENDER_TARGET = 1\n", ("mode", "render_target"), 2, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 3])
        self.assertTrue(truncated)

    def test_snippets_keep_first_lines_when_they_cover_every_term(self):
        # Negative control: a preview that already shows every term is unchanged,
        # even when a later line holds both terms at once.
        snippets, truncated = extract_snippets(
            "alpha 1\nbeta 1\nalpha beta\n", ("alpha", "beta"), 2, 160,
        )
        self.assertEqual(snippets, (ContextSnippet(1, "alpha 1"), ContextSnippet(2, "beta 1")))
        self.assertTrue(truncated)

    def test_snippets_prefer_a_line_with_several_uncovered_terms(self):
        snippets, _ = extract_snippets(
            "alpha 1\nalpha 2\nbeta 1\ngamma 1\nbeta gamma\n",
            ("alpha", "beta", "gamma"), 2, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 5])

    def test_snippets_fill_free_slots_with_earliest_matches_in_source_order(self):
        snippets, _ = extract_snippets(
            "MODE 1\nMODE 2\nMODE 3\nTARGET 1\n", ("mode", "target"), 3, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 2, 4])

    def test_snippets_cover_as_many_terms_as_the_budget_allows(self):
        snippets, truncated = extract_snippets(
            "a1\na2\nb1\nc1\n", ("a", "b", "c"), 2, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 3])
        self.assertTrue(truncated)

    def test_snippet_coverage_folds_case_and_crops_long_lines_around_the_term(self):
        long_line = "x" * 300 + "Render_Target" + "y" * 300
        snippets, truncated = extract_snippets(
            "Mode 1\nMODE 2\n" + long_line + "\n", ("mode", "render_target"), 2, 40,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 3])
        self.assertIn("Render_Target", snippets[1].text)
        self.assertEqual(len(snippets[1].text), 40)
        self.assertTrue(truncated)

    def test_snippet_coverage_counts_only_terms_visible_after_cropping(self):
        long_line = "mode" + "x" * 300 + "render_target"
        snippets, truncated = extract_snippets(
            long_line + "\nmode 2\nmode 3\n", ("mode", "render_target"), 2, 40,
        )
        texts = " ".join(snippet.text for snippet in snippets)
        self.assertIn("mode", texts)
        self.assertIn("render_target", texts)
        self.assertEqual(snippets[0], ContextSnippet(1, long_line[-40:]))
        self.assertTrue(truncated)

    def test_snippet_coverage_recenters_long_lines_within_the_budget(self):
        snippets, truncated = extract_snippets(
            "mode" + "x" * 100 + "rt\nfoo mode\n", ("mode", "rt"), 2, 20,
        )
        self.assertEqual(snippets, (ContextSnippet(1, "x" * 18 + "rt"), ContextSnippet(2, "foo mode")))
        self.assertTrue(truncated)

    def test_snippet_window_maps_casefold_offsets_back_to_the_line(self):
        long_line = "\u00df" * 30 + "render_target" + "x" * 100
        snippets, _ = extract_snippets(
            "mode 1\n" + long_line + "\n", ("mode", "render_target"), 2, 20,
        )
        self.assertIn("render_target", snippets[1].text)
        self.assertEqual(len(snippets[1].text), 20)

    def test_snippets_never_show_fewer_terms_than_the_first_lines(self):
        # Greedy coverage would pick line 3 (four new terms) and show 5 of 7 terms;
        # the first two lines already show 6, so they are kept.
        snippets, _ = extract_snippets(
            "t1 t2 t5\nt3 t4 t6\nt1 t2 t3 t4\nt7\n",
            ("t1", "t2", "t3", "t4", "t5", "t6", "t7"), 2, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 2])

    def test_snippet_window_centers_a_term_shortened_by_casefold_mapping(self):
        line = "x" * 200 + "stra\u00dfe" + "y" * 200
        snippets, _ = extract_snippets("mode 1\n" + line + "\n", ("mode", "strasse"), 2, 20)
        self.assertEqual(snippets[1].text, "x" * 7 + "stra\u00dfe" + "y" * 7)

    def test_snippets_within_budget_are_all_returned_without_truncation(self):
        snippets, truncated = extract_snippets(
            "MODE 1\nTARGET 1\n", ("mode", "target"), 2, 160,
        )
        self.assertEqual([snippet.line for snippet in snippets], [1, 2])
        self.assertFalse(truncated)

    def test_finalize_response_sorts_and_bounds_results_and_skipped(self):
        results = [
            ContextResult("C:/z", "C:/", "z", 1, 2, 2, ()),
            ContextResult("C:/a", "C:/", "a", 1, 2, 2, ()),
        ]
        response = finalize_response(
            mode="search",
            query="x",
            roots=("C:/",),
            results=results,
            skipped=[SkippedFile("C:/z.bin", "binary_file"),
                     SkippedFile("C:/a.bin", "binary_file")],
            max_results=1,
            snippets_truncated=False,
        )
        self.assertEqual(response.results[0].relative_path, "a")
        self.assertEqual(response.skipped[0].path, "C:/a.bin")
        self.assertTrue(response.truncated)
