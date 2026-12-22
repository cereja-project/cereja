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

    The first matching lines are kept unless other lines can show more query
    terms. Then lines whose snippets show uncovered terms are chosen first
    (best effort: most new terms, then earliest line), the remaining slots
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
    long_lines = {}

    def snippet(position, focus_terms):
        index, line_terms = matching[position]
        line = lines[index]
        if len(line) <= max_snippet_chars:
            return ContextSnippet(index + 1, line), line_terms
        if index not in long_lines:
            long_lines[index] = _LongLine(line, line_terms)
        text = long_lines[index].window(line, focus_terms, max_snippet_chars)
        folded_text = text.casefold()
        return ContextSnippet(index + 1, text), frozenset(term for term in line_terms if term in folded_text)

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


class _LongLine:
    """Where each term first occurs in a line longer than the snippet limit."""

    __slots__ = ("spans",)

    def __init__(self, line, line_terms):
        folded_line = line.casefold()
        starts = {term: folded_line.find(term) for term in line_terms}
        if len(folded_line) == len(line):
            self.spans = {term: (start, len(term)) for term, start in starts.items()}
        else:
            # Casefolding changed the length ("ß" -> "ss"): map folded offsets back to the line.
            ends = {term: start + len(term) - 1 for term, start in starts.items()}
            original = _original_offsets(line, {*starts.values(), *ends.values()})
            self.spans = {
                term: (original[start], original[ends[term]] - original[start] + 1)
                for term, start in starts.items()
            }

    def window(self, line, focus_terms, max_snippet_chars):
        """Return the max_snippet_chars slice centered on the earliest focus term."""
        start, length = min(self.spans[term] for term in focus_terms if term in self.spans)
        leading_context = max(0, max_snippet_chars - length) // 2
        start = min(max(0, start - leading_context), len(line) - max_snippet_chars)
        return line[start:start + max_snippet_chars]


def _original_offsets(line, folded_offsets):
    """Map offsets in line.casefold() to offsets in line, in one pass up to the last one."""
    pending = sorted(folded_offsets)
    mapped = {}
    folded_length = 0
    for index, character in enumerate(line):
        folded_length += len(character.casefold())
        while pending and pending[0] < folded_length:
            mapped[pending.pop(0)] = index
        if not pending:
            break
    return mapped


def _cover_terms(matching, terms, max_snippets, snippet):
    """Greedily choose snippets that show uncovered terms; return ({position: snippet}, covered)."""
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
    """Return (position, snippet, shown terms) adding the most uncovered terms, or None.

    A cropped line is tried centered first on the missing term that the fewest
    lines contain, then on its earliest missing term; ties keep the first try.
    """
    best, best_gain = None, 0
    most_possible = len(lines_with_term.keys() - covered)
    for position, (_, line_terms) in enumerate(matching):
        if best_gain == most_possible:
            break
        missing = tuple(term for term in terms if term in line_terms - covered)
        if position in chosen or len(missing) <= best_gain:
            continue
        rarest = min(missing, key=lambda term: lines_with_term[term])
        for focus in dict.fromkeys(((rarest,), missing)):
            item, shown = snippet(position, focus)
            gain = len(shown - covered)
            if gain > best_gain:
                best, best_gain = (position, item, shown), gain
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
