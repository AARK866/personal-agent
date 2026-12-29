"""Conservative, deterministic rules for automatic memory deduplication."""

import unicodedata

MAX_OBSERVED_CONVERSATIONS = 20


def canonical_content(text: str) -> str:
    # Deliberately preserve punctuation, numbers and negation. Do not treat
    # merely similar statements as identical or use the RRF search score.
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def merge_observation(item, candidate, conversation_id: int) -> None:
    """Merge provenance and scores only for identical automatic observations."""
    if item.source_type != "conversation":
        return  # manual authoring is authoritative
    metadata = dict(item.metadata_json) if isinstance(item.metadata_json, dict) else {}
    existing = metadata.get("observed_conversation_ids", [])
    existing = existing if isinstance(existing, list) else []
    sources = list(dict.fromkeys(
        source for source in [item.source_id, *existing, str(conversation_id)]
        if isinstance(source, str) and source
    ))
    metadata["observed_conversation_ids"] = sources[-MAX_OBSERVED_CONVERSATIONS:]
    item.metadata_json = metadata
    item.importance = max(item.importance, candidate.importance)
    item.confidence = max(item.confidence, candidate.confidence)
