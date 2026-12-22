"""Pure query semantics for textual context search."""

from .models import ContextResponse, ContextResult, ContextSnippet


def build_search_result(
        *, path, root, relative_path, size_bytes, text,
        terms, max_snippets, max_snippet_chars,
):
    """Return (ContextResult | None, snippets_truncated)."""
    result = build_search_candidate(
        path=path,
        root=root,
        relative_path=relative_path,
        size_bytes=size_bytes,
        folded_text=text.casefold(),
        terms=terms,
    )
    if result is None:
        return None, False
    snippets, snippets_truncated = extract_snippets(
        text, terms, max_snippets, max_snippet_chars
    )
    return ContextResult(
        path=result.path,
        root=result.root,
        relative_path=result.relative_path,
        size_bytes=result.size_bytes,
        score=result.score,
        match_count=result.match_count,
        snippets=snippets,
    ), snippets_truncated


def build_search_candidate(
        *, path, root, relative_path, size_bytes, folded_text, terms,
):
    """Build a snippet-free result from normalized searchable content."""
    counts = tuple(folded_text.count(term) for term in terms)
    if not all(counts):
        return None
    match_count = sum(counts)
    filename = relative_path.rsplit("/", 1)[-1].casefold()
    filename_hits = sum(term in filename for term in terms)
    score = filename_hits * 1000 + match_count
    return ContextResult(
        path=path,
        root=root,
        relative_path=relative_path,
        size_bytes=size_bytes,
        score=score,
        match_count=match_count,
        snippets=(),
    )


def extract_snippets(text, terms, max_snippets, max_snippet_chars):
    """Return bounded snippets and whether content was omitted.

    The first matching lines are kept when their snippets already show every
    query term. Otherwise lines whose snippets show uncovered terms are chosen
    first (best effort: most new terms, then earliest line), the remaining slots
    take the earliest other matches, and the snippets are returned in source
    order.
    """
    lines = text.splitlines()
    matching = []
    characters_truncated = False
    for index, line in enumerate(lines):
        folded_line = line.casefold()
        line_terms = frozenset(term for term in terms if term in folded_line)
        if line_terms:
            matching.append((index, line_terms))
            characters_truncated = characters_truncated or len(line) > max_snippet_chars
    snippets = _select_snippets(lines, matching, terms, max_snippets, max_snippet_chars)
    return snippets, len(matching) > max_snippets or characters_truncated


def _select_snippets(lines, matching, terms, max_snippets, max_snippet_chars):
    """Pick up to max_snippets snippets, showing every term when the budget allows."""
    folded = {}

    def snippet(position, focus_terms):
        index = matching[position][0]
        if index not in folded and len(lines[index]) > max_snippet_chars:
            folded[index] = _FoldedLine(lines[index])
        return _line_snippet(lines, matching[position], focus_terms, max_snippet_chars, folded.get(index))

    first = [snippet(position, terms) for position in range(min(max_snippets, len(matching)))]
    first_shown = frozenset().union(*(shown for _, shown in first))
    if len(matching) <= max_snippets or first_shown >= frozenset(terms):
        return tuple(item for item, _ in first)
    chosen, covered = _cover_terms(matching, terms, max_snippets, snippet)
    for position in range(len(matching)):
        if len(chosen) >= max_snippets:
            break
        if position not in chosen:
            chosen[position], shown = snippet(position, terms)
            covered |= shown
    if len(covered) <= len(first_shown):
        # Greedy coverage is not optimal; never show fewer terms than the first lines did.
        return tuple(item for item, _ in first)
    return tuple(chosen[position] for position in sorted(chosen))


class _FoldedLine:
    """A long line's casefolded text and, when folding changes its length, an offset map."""

    __slots__ = ("text", "offsets")

    def __init__(self, line):
        self.text = line.casefold()
        self.offsets = None
        if len(self.text) != len(line):
            self.offsets = [
                index for index, character in enumerate(line) for _ in character.casefold()
            ]


def _line_snippet(lines, match, focus_terms, max_snippet_chars, folded=None):
    """Return a line's snippet centered on focus_terms and the terms it shows."""
    index, line_terms = match
    line = lines[index]
    if len(line) <= max_snippet_chars:
        return ContextSnippet(index + 1, line), line_terms
    folded = folded or _FoldedLine(line)
    text = _snippet_window(line, folded.text, focus_terms, max_snippet_chars, folded.offsets)
    folded_text = text.casefold()
    return ContextSnippet(index + 1, text), frozenset(term for term in line_terms if term in folded_text)


def _cover_terms(matching, terms, max_snippets, snippet):
    """Greedily choose snippets that show uncovered terms; return {position: snippet}."""
    lines_with_term = {term: sum(term in line_terms for _, line_terms in matching) for term in terms}
    chosen = {}
    covered = frozenset()
    while len(chosen) < max_snippets and not covered >= lines_with_term.keys():
        best = _best_uncovered_snippet(matching, terms, covered, chosen, lines_with_term, snippet)
        if best is None:
            break
        position, item, shown = best
        chosen[position] = item
        covered |= shown
    return chosen, covered


def _best_uncovered_snippet(matching, terms, covered, chosen, lines_with_term, snippet):
    """Return (position, snippet, shown terms) adding the most uncovered terms, or None."""
    best, best_key = None, (0,)
    most_possible = len(lines_with_term.keys() - covered)
    for position, (_, line_terms) in enumerate(matching):
        if best_key[0] == most_possible:
            break
        missing = tuple(term for term in terms if term in line_terms - covered)
        if position in chosen or len(missing) <= best_key[0]:
            continue
        for focus in dict.fromkeys((missing, *((term,) for term in missing))):
            item, shown = snippet(position, focus)
            new_terms = shown - covered
            if not new_terms:
                continue
            # More new terms first, then the earliest line; within a cropped line,
            # center on the terms that fewer other lines can show.
            key = (len(new_terms), -position, -min(lines_with_term[term] for term in new_terms))
            if key > best_key:
                best, best_key = (position, item, shown), key
    return best


def finalize_response(
        *, mode, query, roots, results, skipped,
        max_results, snippets_truncated,
):
    """Apply stable ordering, bounds, and response truncation."""
    results = tuple(results)
    selected_results = select_context_results(results, mode, max_results)
    sorted_skipped = tuple(
        sorted(skipped, key=lambda item: (item.path.casefold(), item.path))
    )
    results_truncated = len(results) > max_results
    skipped_truncated = len(sorted_skipped) > max_results
    return ContextResponse(
        schema_version=1,
        mode=mode,
        query=query,
        roots=roots,
        results=selected_results,
        skipped=sorted_skipped[:max_results],
        truncated=results_truncated or skipped_truncated or snippets_truncated,
    )


def order_context_results(results, mode):
    """Return results in the stable order for search or list mode."""
    key = (
        (lambda item: (-item.score, item.path.casefold(), item.path))
        if mode == "search"
        else (lambda item: (item.path.casefold(), item.path))
    )
    return tuple(sorted(results, key=key))


def select_context_results(results, mode, max_results):
    """Return the bounded stable selection for search or list mode."""
    return order_context_results(results, mode)[:max_results]


def context_response_to_dict(response):
    """Convert a context response into stable JSON schema version 1."""
    return {
        "schema_version": response.schema_version,
        "mode": response.mode,
        "query": response.query,
        "roots": list(response.roots),
        "results": [
            {
                "path": item.path,
                "root": item.root,
                "relative_path": item.relative_path,
                "size_bytes": item.size_bytes,
                "score": item.score,
                "match_count": item.match_count,
                "snippets": [
                    {"line": snippet.line, "text": snippet.text}
                    for snippet in item.snippets
                ],
            }
            for item in response.results
        ],
        "skipped": [
            {"path": item.path, "reason": item.reason}
            for item in response.skipped
        ],
        "truncated": response.truncated,
    }


def _snippet_window(line, folded_line, terms, max_snippet_chars, offsets=None):
    if len(line) <= max_snippet_chars:
        return line
    occurrences = [
        (folded_line.find(term), term)
        for term in terms
        if folded_line.find(term) >= 0
    ]
    first_match, term = min(occurrences, key=lambda item: item[0])
    term_length = len(term)
    if len(folded_line) != len(line):
        # Casefolding changed the length ("ß" -> "ss"): map the match back to the line.
        offsets = offsets or _FoldedLine(line).offsets
        last_match = offsets[first_match + len(term) - 1]
        first_match = offsets[first_match]
        term_length = last_match - first_match + 1
    leading_context = max(0, max_snippet_chars - term_length) // 2
    start = max(0, first_match - leading_context)
    start = min(start, len(line) - max_snippet_chars)
    return line[start:start + max_snippet_chars]
