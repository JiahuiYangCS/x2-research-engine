"""Select bounded verbatim spans for the web workflows."""
import re


def terms(value):
    words = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*|[一-鿿]+", value.casefold())
    return {key for w in words if len(w) > 1 for key in (
        [w[i:i+2] for i in range(len(w)-1)] if "一" <= w[0] <= "鿿" else [w])}


def passages(text, cues, count=5):
    # Relevance first, discount repetition of clues already covered by other spans.
    if len(text) <= 1100*count:
        return [text]
    keys = terms(cues)
    blocks = [text[i:i + 1100] for i in range(0, len(text), 950)]
    if len(blocks) <= count:
        return blocks
    scores = [keys & terms(block) for block in blocks]
    picked, covered = [0], scores[0].copy()
    while len(picked) < count:
        best = max((i for i in range(1, len(blocks)) if i not in picked),
                   key=lambda i: len(scores[i]) + len(scores[i] - covered))
        picked.append(best)
        covered.update(scores[best])
    return [blocks[i] for i in sorted(picked)]
