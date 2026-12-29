"""Storage contract shared by the ORM and embedding adapter."""

# Matches the existing pgvector column and migration 0003. Changing it requires
# a coordinated database migration and regeneration of stored embeddings.
MEMORY_VECTOR_DIMENSIONS = 1536
