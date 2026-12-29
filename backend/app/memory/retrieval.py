"""Deterministic weighted reciprocal-rank fusion for memory candidates."""

LEXICAL_WEIGHT = 0.45
VECTOR_WEIGHT = 0.55
RRF_K = 60


def fuse_candidates(lexical_rows, vector_rows, top_k):
    """Merge and deduplicate two already-ranked candidate lists.

    A candidate contributes at most once per list. An identical fused score
    is resolved by ascending memory ID, not by dictionary insertion order.
    """
    scores = {}
    objects = {}
    for weight, rows in ((LEXICAL_WEIGHT, lexical_rows), (VECTOR_WEIGHT, vector_rows)):
        seen = set()
        for rank, row in enumerate(rows, 1):
            if row.id in seen:
                continue
            seen.add(row.id)
            objects[row.id] = row
            scores[row.id] = scores.get(row.id, 0.0) + weight / (RRF_K + rank)
    ranked = sorted(scores, key=lambda memory_id: (-scores[memory_id], memory_id))
    return [objects[memory_id] for memory_id in ranked[:top_k]]
