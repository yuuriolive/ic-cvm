-- Migração 002: busca híbrida em chunks_regulatorios.
--   - coluna tsv_lexical (tsvector em português, sem acento) gerada a partir de texto_chunk;
--   - índice HNSW em embedding (busca vetorial por cosseno);
--   - índice GIN em tsv_lexical (busca lexical).
-- Para bancos que já estão rodando. Quem sobe do zero recebe o mesmo conteúdo via db/init.sql.
-- Idempotente: pode ser executada mais de uma vez sem erro nem duplicação.
--
-- Uso:
--   docker exec -i postgres_vector psql -U rag_admin -d regulatory_db < db/migrations/002_busca_hibrida.sql

BEGIN;

CREATE EXTENSION IF NOT EXISTS unaccent;

-- unaccent() é STABLE e o Postgres só aceita funções IMMUTABLE em coluna gerada; este wrapper
-- fixa o dicionário e pode ser declarado IMMUTABLE.
CREATE OR REPLACE FUNCTION unaccent_imutavel(texto text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
    RETURN public.unaccent('public.unaccent'::regdictionary, texto);

ALTER TABLE chunks_regulatorios
    ADD COLUMN IF NOT EXISTS tsv_lexical tsvector GENERATED ALWAYS AS (
        to_tsvector('portuguese', unaccent_imutavel(texto_chunk))
    ) STORED;

-- HNSW: busca vetorial (semântica) por similaridade de cosseno; 1024 dimensões = BAAI/bge-m3.
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
    ON chunks_regulatorios USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- GIN: busca lexical (termos exatos, números de artigo, siglas) em português sem acento.
CREATE INDEX IF NOT EXISTS idx_chunks_tsv_gin
    ON chunks_regulatorios USING gin (tsv_lexical);

CREATE INDEX IF NOT EXISTS idx_chunks_documento ON chunks_regulatorios (documento_id);

COMMIT;
