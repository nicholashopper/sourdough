# Pattern: Upgrade Knowledge Base to `pgvector` Hybrid Search

Sourdough ships with Postgres `tsvector` full-text search so Docker Compose runs on standard `postgres:17-alpine`. Add semantic vector search when your KB exceeds a few thousand items.

## Steps

1. Switch the Postgres image in `docker-compose.yml` from `postgres:17-alpine` to `pgvector/pgvector:pg17`.
2. Add a migration enabling the extension and column:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
ALTER TABLE kb_item ADD COLUMN embedding vector(1536);
CREATE INDEX idx_kb_item_embedding ON kb_item USING hnsw (embedding vector_cosine_ops);
```

3. Compute embeddings outside `db.tx()` when creating or updating `kb_item`, then save the vector in a short `tx()`.
4. Combine `ts_rank_cd(search_tsv, ...)` and `1 - (embedding <=> %s::vector)` via Reciprocal Rank Fusion (RRF) inside `core/kb.py:search_items()`. Keep the `tsvector` path as an automatic fallback when `embedding IS NULL`.
