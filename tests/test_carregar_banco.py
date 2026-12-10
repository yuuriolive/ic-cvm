"""Testes da geração de embeddings e da carga no banco (src/carregar_banco.py).

Os testes de unidade rodam em qualquer lugar. Os de integração precisam do docker-compose no ar e
são pulados sem ele (como no CI):

- banco: carrega uma norma real com embeddings falsos, dentro de uma transação desfeita no final;
- Ollama: gera embeddings de verdade com o bge-m3 (precisa de ``ollama pull bge-m3``).
"""

import json
import math
import urllib.error

import psycopg
import pytest

import carregar_banco
from carregar_banco import (
    DIMENSOES,
    DSN_PADRAO,
    OLLAMA_URL_PADRAO,
    carregar_documento,
    em_lotes,
    gerar_embeddings_ollama,
    ler_arquivo_chunks,
    vetor_para_pgvector,
)
from chunker import PASTA_CHUNKS

ARQUIVO_RES44 = PASTA_CHUNKS / "resol044consolid.json"
HASH_DE_TESTE = "f" * 64  # não colide com nenhuma norma real já carregada


# ---------------------------------------------------------------------------------------------
# Unidade
# ---------------------------------------------------------------------------------------------


def test_em_lotes_divide_sem_perder_itens():
    lotes = list(em_lotes(list(range(7)), 3))

    assert lotes == [[0, 1, 2], [3, 4, 5], [6]]


def test_em_lotes_recusa_tamanho_invalido():
    with pytest.raises(ValueError):
        list(em_lotes([1, 2], 0))


def test_vetor_para_pgvector():
    assert vetor_para_pgvector([0.5, -1, 2.25]) == "[0.5,-1.0,2.25]"


def test_gerar_embeddings_ollama_monta_requisicao(monkeypatch):
    chamadas = []

    def falso_post(url, corpo, timeout):
        chamadas.append((url, corpo))
        return {"embeddings": [[0.0] * DIMENSOES for _ in corpo["input"]]}

    monkeypatch.setattr(carregar_banco, "_post_json", falso_post)

    vetores = gerar_embeddings_ollama(["a", "b"], url="http://ollama:11434/")

    assert chamadas == [("http://ollama:11434/api/embed", {"model": "bge-m3", "input": ["a", "b"]})]
    assert len(vetores) == 2


def test_gerar_embeddings_ollama_recusa_dimensao_errada(monkeypatch):
    monkeypatch.setattr(
        carregar_banco, "_post_json", lambda url, corpo, timeout: {"embeddings": [[0.1] * 768]}
    )

    with pytest.raises(RuntimeError, match="768 dimensões"):
        gerar_embeddings_ollama(["texto"])


def test_gerar_embeddings_ollama_explica_quando_esta_fora_do_ar(monkeypatch):
    def fora_do_ar(url, corpo, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(carregar_banco, "_post_json", fora_do_ar)

    with pytest.raises(RuntimeError, match="docker compose up"):
        gerar_embeddings_ollama(["texto"])


def test_arquivos_de_chunks_tem_o_que_a_carga_precisa():
    for arquivo in sorted(PASTA_CHUNKS.glob("*.json")):
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        documento = dados["documento"]
        for campo in ("orgao", "tipo_norma", "numero_norma", "status_vigencia", "caminho_arquivo"):
            assert documento[campo], f"{arquivo.name}: campo {campo} vazio"
        assert len(documento["hash_sha256"]) == 64
        assert documento["assuntos"]
        assert all(c["texto_chunk"].strip() for c in dados["chunks"])


# ---------------------------------------------------------------------------------------------
# Integração com o banco (embeddings falsos, nada fica gravado)
# ---------------------------------------------------------------------------------------------


def _banco_no_ar() -> bool:
    try:
        with psycopg.connect(DSN_PADRAO, connect_timeout=2):
            return True
    except psycopg.OperationalError:
        return False


banco = pytest.mark.skipif(not _banco_no_ar(), reason="PostgreSQL do docker-compose parado")


class EmbeddingsFalsos:
    """Vetor determinístico por texto; conta quantos textos recebeu."""

    def __init__(self):
        self.textos_recebidos = 0

    def __call__(self, textos):
        self.textos_recebidos += len(textos)
        return [[(len(t) % 97) / 97] + [0.01] * (DIMENSOES - 1) for t in textos]


@pytest.fixture
def conexao():
    with psycopg.connect(DSN_PADRAO) as conn:
        yield conn
        conn.rollback()


@pytest.fixture
def dados_res44():
    dados = ler_arquivo_chunks(ARQUIVO_RES44)
    dados["documento"]["hash_sha256"] = HASH_DE_TESTE
    return dados


def _contar(conexao, sql, parametros=()):
    with conexao.cursor() as cursor:
        cursor.execute(sql, parametros)
        return cursor.fetchone()[0]


@banco
def test_carrega_norma_com_chunks_embeddings_e_temas(conexao, dados_res44):
    embeddings = EmbeddingsFalsos()

    resultado = carregar_documento(conexao, dados_res44, embeddings, tamanho_lote=10)

    total = len(dados_res44["chunks"])
    doc_id = resultado["documento_id"]
    assert resultado["status"] == "novo"
    assert embeddings.textos_recebidos == total
    assert (
        _contar(
            conexao,
            "SELECT count(embedding) FROM chunks_regulatorios WHERE documento_id = %s",
            (doc_id,),
        )
        == total
    )
    assert (
        _contar(
            conexao,
            "SELECT t.nome FROM documento_temas dt JOIN temas t ON t.id = dt.tema_id "
            "WHERE dt.documento_id = %s",
            (doc_id,),
        )
        == "Companhias Abertas"
    )


@banco
def test_coluna_lexical_e_preenchida_na_carga(conexao, dados_res44):
    resultado = carregar_documento(conexao, dados_res44, EmbeddingsFalsos())

    achados = _contar(
        conexao,
        "SELECT count(*) FROM chunks_regulatorios WHERE documento_id = %s AND tsv_lexical @@ "
        "plainto_tsquery('portuguese', unaccent_imutavel('fato relevante'))",
        (resultado["documento_id"],),
    )
    assert achados > 0


@banco
def test_recarga_sem_mudanca_nao_recalcula_embeddings(conexao, dados_res44):
    carregar_documento(conexao, dados_res44, EmbeddingsFalsos())
    segunda = EmbeddingsFalsos()

    resultado = carregar_documento(conexao, dados_res44, segunda)

    assert resultado["status"] == "inalterado"
    assert segunda.textos_recebidos == 0
    assert (
        _contar(
            conexao,
            "SELECT count(*) FROM documentos_regulatorios WHERE hash_sha256 = %s",
            (HASH_DE_TESTE,),
        )
        == 1
    )


@banco
def test_rechunking_substitui_os_chunks_antigos(conexao, dados_res44):
    carregar_documento(conexao, dados_res44, EmbeddingsFalsos())
    dados_res44["chunks"] = dados_res44["chunks"][:5]

    resultado = carregar_documento(conexao, dados_res44, EmbeddingsFalsos())

    assert resultado["status"] == "atualizado"
    assert (
        _contar(
            conexao,
            "SELECT count(*) FROM chunks_regulatorios WHERE documento_id = %s",
            (resultado["documento_id"],),
        )
        == 5
    )


@banco
def test_assunto_desconhecido_e_recusado(conexao, dados_res44):
    dados_res44["documento"]["assuntos"] = ["Assunto Inventado"]

    with pytest.raises(ValueError, match="Assunto Inventado"):
        carregar_documento(conexao, dados_res44, EmbeddingsFalsos())


# ---------------------------------------------------------------------------------------------
# Integração com o Ollama (bge-m3 de verdade)
# ---------------------------------------------------------------------------------------------


def _bge_m3_disponivel() -> bool:
    try:
        gerar_embeddings_ollama(["teste"], url=OLLAMA_URL_PADRAO, timeout=120)
        return True
    except RuntimeError:
        return False


def _cosseno(a, b):
    produto = sum(x * y for x, y in zip(a, b, strict=True))
    return produto / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


@pytest.mark.skipif(not _bge_m3_disponivel(), reason="Ollama parado ou bge-m3 não baixado")
def test_bge_m3_aproxima_textos_de_mesmo_sentido():
    pergunta, certo, errado = gerar_embeddings_ollama(
        [
            "Quando a companhia precisa avisar o mercado sobre um acontecimento importante?",
            "Cumpre ao Diretor de Relações com Investidores divulgar e comunicar à CVM qualquer "
            "ato ou fato relevante ocorrido ou relacionado aos seus negócios.",
            "As corretoras de mercadorias devem manter registro das operações realizadas.",
        ]
    )

    assert len(pergunta) == DIMENSOES
    assert _cosseno(pergunta, certo) > _cosseno(pergunta, errado)
