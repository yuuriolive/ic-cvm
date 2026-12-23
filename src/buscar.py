"""Busca híbrida nas normas da CVM: semântica (pgvector) + lexical (full-text do Postgres).

Dada uma pergunta, devolve os chunks mais relevantes do banco carregado pelo carregar_banco.py.

- Busca vetorial: o embedding da pergunta (bge-m3, via Ollama) é comparado com o dos chunks pela
  similaridade de cosseno, usando o índice HNSW. Acha trechos de mesmo sentido, mesmo com outras
  palavras.
- Busca lexical: as palavras da pergunta (sem acento, reduzidas ao radical) são procuradas na
  coluna ``tsv_lexical``, usando o índice GIN. Acha termos exatos, siglas e números de artigo.
- Modo híbrido: as duas listas são juntadas pela Reciprocal Rank Fusion (RRF). Cada chunk ganha
  ``peso / (60 + posição)`` em cada lista em que aparece, e a soma define a ordem final.

Pesos da fusão: a lista vetorial vale 1 e a lexical vale 0,5. Num teste com 23 perguntas sobre o
lote piloto (acerto da norma em 1º lugar), a busca vetorial sozinha acertou 22, a híbrida com
pesos iguais acertou 20 e a híbrida com peso 0,5 na lexical acertou 22. Com peso igual, trechos
longos que repetem palavras comuns da pergunta ("mercado", "empresa") passam na frente.

Uso::

    python src/buscar.py "Quando a companhia deve divulgar fato relevante?"
    python src/buscar.py "prazo do formulário de referência" --k 3 --modo lexical
    python src/buscar.py "perfil do investidor" --assunto Suitability
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from carregar_banco import DSN_PADRAO, gerar_embeddings_ollama, vetor_para_pgvector

MODOS = ("hibrida", "vetorial", "lexical")
K_RRF = 60  # constante usual da RRF; amortece a diferença entre as primeiras posições
PESO_VETORIAL = 1.0
PESO_LEXICAL = 0.5
CANDIDATOS_MINIMO = 20  # quantos chunks cada busca traz, no mínimo, para a fusão

GeradorEmbeddings = Callable[[list[str]], list[list[float]]]


@dataclass
class Resultado:
    chunk_id: int
    norma: str
    hierarquia: str
    texto: str
    assuntos: list[str]
    status_vigencia: str
    hash_sha256: str = ""  # identifica a norma no data_lake/manifest.json (e o link oficial)
    parte: int = 1  # artigos longos viram vários chunks com a mesma hierarquia:
    total_partes: int = 1  # este é o chunk ``parte`` de ``total_partes``
    pontuacao: float = 0.0
    posicao_vetorial: int | None = None
    posicao_lexical: int | None = None
    similaridade: float | None = None  # cosseno com a pergunta (busca vetorial)
    relevancia_lexical: float | None = None  # ts_rank_cd (busca lexical)

    @property
    def corpo(self) -> str:
        """Texto do chunk sem a primeira linha (o cabeçalho com norma e hierarquia)."""
        return self.texto.split("\n", 1)[1] if "\n" in self.texto else self.texto


# ---------------------------------------------------------------------------------------------
# Fusão
# ---------------------------------------------------------------------------------------------


def fundir_rrf(
    rankings: Sequence[Sequence[int]],
    pesos: Sequence[float] | None = None,
    k: int = K_RRF,
) -> list[tuple[int, float]]:
    """Junta listas ordenadas de ids pela Reciprocal Rank Fusion; devolve (id, pontuação).

    ``pesos`` dá um peso a cada lista (padrão: 1 para todas).
    """
    pesos = [1.0] * len(rankings) if pesos is None else list(pesos)
    if len(pesos) != len(rankings):
        raise ValueError("Informe um peso para cada lista.")
    pontuacoes: dict[int, float] = {}
    for ranking, peso in zip(rankings, pesos, strict=True):
        for posicao, chunk_id in enumerate(ranking, start=1):
            pontuacoes[chunk_id] = pontuacoes.get(chunk_id, 0.0) + peso / (k + posicao)
    # Empate: quem apareceu primeiro na ordem das listas fica na frente (sort é estável).
    return sorted(pontuacoes.items(), key=lambda item: item[1], reverse=True)


# ---------------------------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------------------------

_COLUNAS = """
    c.id,
    split_part(c.texto_chunk, ' | ', 1) AS norma,
    c.hierarquia_normativa,
    c.texto_chunk,
    COALESCE(
        (SELECT array_agg(t.nome ORDER BY t.nome)
         FROM documento_temas dt JOIN temas t ON t.id = dt.tema_id
         WHERE dt.documento_id = d.id),
        '{}'
    ) AS assuntos,
    d.status_vigencia,
    d.hash_sha256
"""
_N_COLUNAS = 7  # colunas de _COLUNAS; a pontuação de cada busca vem logo depois


def _filtros(assuntos: Sequence[str] | None, apenas_vigentes: bool) -> tuple[str, dict]:
    condicoes, parametros = ["TRUE"], {}
    if apenas_vigentes:
        condicoes.append("d.status_vigencia = 'VIGENTE'")
    if assuntos:
        condicoes.append(
            "EXISTS (SELECT 1 FROM documento_temas dt JOIN temas t ON t.id = dt.tema_id "
            "WHERE dt.documento_id = d.id AND t.nome = ANY(%(assuntos)s))"
        )
        parametros["assuntos"] = list(assuntos)
    return " AND ".join(condicoes), parametros


def _resultado(linha: tuple) -> Resultado:
    chunk_id, norma, hierarquia, texto, assuntos, vigencia, hash_sha256 = linha[:_N_COLUNAS]
    return Resultado(
        chunk_id, norma, hierarquia, texto, list(assuntos), vigencia, hash_sha256=hash_sha256
    )


def _conectar():
    import psycopg

    return psycopg.connect(DSN_PADRAO, autocommit=True, connect_timeout=5)


def _preencher_partes(conexao, resultados: list[Resultado]) -> None:
    """Marca, nos chunks de artigos divididos, qual parte do artigo cada um é (ex.: 2 de 3).

    As partes de um artigo têm a mesma hierarquia e foram gravadas em ordem, então a ordem dos ids
    é a ordem das partes.
    """
    if not resultados:
        return
    with conexao.transaction(), conexao.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, parte, partes FROM (
                SELECT c.id,
                       row_number() OVER grupo AS parte,
                       count(*) OVER (PARTITION BY c.documento_id, c.hierarquia_normativa) AS partes
                FROM chunks_regulatorios c
                WHERE (c.documento_id, c.hierarquia_normativa) IN (
                    SELECT documento_id, hierarquia_normativa
                    FROM chunks_regulatorios WHERE id = ANY(%(ids)s)
                )
                WINDOW grupo AS (PARTITION BY c.documento_id, c.hierarquia_normativa ORDER BY c.id)
            ) numerados
            WHERE id = ANY(%(ids)s)
            """,
            {"ids": [r.chunk_id for r in resultados]},
        )
        partes = {chunk_id: (parte, total) for chunk_id, parte, total in cursor.fetchall()}
    for resultado in resultados:
        resultado.parte, resultado.total_partes = partes.get(resultado.chunk_id, (1, 1))


def busca_vetorial(
    conexao,
    vetor: Sequence[float],
    limite: int,
    assuntos: Sequence[str] | None = None,
    apenas_vigentes: bool = True,
) -> list[Resultado]:
    """Chunks mais próximos do vetor (cosseno), pelo índice HNSW."""
    where, parametros = _filtros(assuntos, apenas_vigentes)
    parametros |= {"vetor": vetor_para_pgvector(vetor), "limite": limite}
    with conexao.transaction(), conexao.cursor() as cursor:
        # O HNSW examina ef_search candidatos; com filtros, a varredura iterativa (pgvector 0.8+)
        # continua buscando até completar o limite em vez de devolver menos linhas.
        cursor.execute(
            "SELECT set_config('hnsw.ef_search', %s, true), "
            "set_config('hnsw.iterative_scan', 'strict_order', true)",
            (str(max(40, limite)),),
        )
        cursor.execute(
            f"""
            SELECT {_COLUNAS}, 1 - (c.embedding <=> %(vetor)s::vector) AS similaridade
            FROM chunks_regulatorios c
            JOIN documentos_regulatorios d ON d.id = c.documento_id
            WHERE c.embedding IS NOT NULL AND {where}
            ORDER BY c.embedding <=> %(vetor)s::vector
            LIMIT %(limite)s
            """,
            parametros,
        )
        linhas = cursor.fetchall()

    resultados = []
    for posicao, linha in enumerate(linhas, start=1):
        resultado = _resultado(linha)
        resultado.similaridade = float(linha[_N_COLUNAS])
        resultado.posicao_vetorial = posicao
        resultado.pontuacao = resultado.similaridade
        resultados.append(resultado)
    return resultados


def busca_lexical(
    conexao,
    pergunta: str,
    limite: int,
    assuntos: Sequence[str] | None = None,
    apenas_vigentes: bool = True,
) -> list[Resultado]:
    """Chunks que contêm as palavras da pergunta, pelo índice GIN.

    As palavras são ligadas por OU (``|``), e não por E: numa pergunta escrita em linguagem natural,
    exigir todas as palavras quase nunca acha nada. A ordem vem do ``ts_rank_cd``, que favorece
    chunks com mais palavras da pergunta, e próximas umas das outras.
    """
    where, parametros = _filtros(assuntos, apenas_vigentes)
    parametros |= {"pergunta": pergunta, "limite": limite}
    with conexao.transaction(), conexao.cursor() as cursor:
        cursor.execute(
            f"""
            WITH q AS (
                SELECT replace(
                    plainto_tsquery('portuguese', unaccent_imutavel(%(pergunta)s))::text, '&', '|'
                )::tsquery AS consulta
            )
            SELECT {_COLUNAS}, ts_rank_cd(c.tsv_lexical, q.consulta) AS relevancia
            FROM chunks_regulatorios c
            JOIN documentos_regulatorios d ON d.id = c.documento_id
            CROSS JOIN q
            WHERE c.tsv_lexical @@ q.consulta AND {where}
            ORDER BY relevancia DESC, c.id
            LIMIT %(limite)s
            """,
            parametros,
        )
        linhas = cursor.fetchall()

    resultados = []
    for posicao, linha in enumerate(linhas, start=1):
        resultado = _resultado(linha)
        resultado.relevancia_lexical = float(linha[_N_COLUNAS])
        resultado.posicao_lexical = posicao
        resultado.pontuacao = resultado.relevancia_lexical
        resultados.append(resultado)
    return resultados


def buscar(
    pergunta: str,
    k: int = 5,
    modo: str = "hibrida",
    assuntos: Sequence[str] | None = None,
    apenas_vigentes: bool = True,
    conexao=None,
    gerar_embeddings: GeradorEmbeddings = gerar_embeddings_ollama,
) -> list[Resultado]:
    """Devolve os ``k`` chunks mais relevantes para a pergunta.

    ``modo``: ``hibrida`` (padrão), ``vetorial`` ou ``lexical``. ``assuntos`` restringe a busca às
    normas desses assuntos (nomes da tabela ``temas``). Se ``conexao`` não for passada, abre uma
    com ``DATABASE_URL``.
    """
    pergunta = pergunta.strip()
    if not pergunta:
        raise ValueError("A pergunta está vazia.")
    if modo not in MODOS:
        raise ValueError(f"Modo inválido: {modo!r}. Use um de {MODOS}.")
    if k < 1:
        raise ValueError("k deve ser >= 1")

    if conexao is None:
        with _conectar() as nova:
            return buscar(pergunta, k, modo, assuntos, apenas_vigentes, nova, gerar_embeddings)

    candidatos = max(CANDIDATOS_MINIMO, 4 * k) if modo == "hibrida" else k
    vetoriais: list[Resultado] = []
    lexicais: list[Resultado] = []
    if modo in ("hibrida", "vetorial"):
        (vetor,) = gerar_embeddings([pergunta])
        vetoriais = busca_vetorial(conexao, vetor, candidatos, assuntos, apenas_vigentes)
    if modo in ("hibrida", "lexical"):
        lexicais = busca_lexical(conexao, pergunta, candidatos, assuntos, apenas_vigentes)

    if modo != "hibrida":
        resultados = vetoriais if modo == "vetorial" else lexicais
        _preencher_partes(conexao, resultados)
        return resultados

    por_id: dict[int, Resultado] = {r.chunk_id: r for r in vetoriais}
    for lexical in lexicais:
        if lexical.chunk_id in por_id:
            existente = por_id[lexical.chunk_id]
            existente.posicao_lexical = lexical.posicao_lexical
            existente.relevancia_lexical = lexical.relevancia_lexical
        else:
            por_id[lexical.chunk_id] = lexical

    fundidos = fundir_rrf(
        [[r.chunk_id for r in vetoriais], [r.chunk_id for r in lexicais]],
        [PESO_VETORIAL, PESO_LEXICAL],
    )
    resultados = []
    for chunk_id, pontuacao in fundidos[:k]:
        resultado = por_id[chunk_id]
        resultado.pontuacao = pontuacao
        resultados.append(resultado)
    _preencher_partes(conexao, resultados)
    return resultados


def listar_assuntos(conexao=None) -> list[str]:
    """Assuntos que têm ao menos uma norma carregada (para filtros na interface)."""
    if conexao is None:
        with _conectar() as nova:
            return listar_assuntos(nova)
    with conexao.transaction(), conexao.cursor() as cursor:
        cursor.execute(
            "SELECT DISTINCT t.nome FROM temas t "
            "JOIN documento_temas dt ON dt.tema_id = t.id ORDER BY t.nome"
        )
        return [nome for (nome,) in cursor.fetchall()]


def resumo_acervo(conexao=None) -> dict:
    """Quantas normas e trechos estão no banco, e de quais assuntos (para a interface)."""
    if conexao is None:
        with _conectar() as nova:
            return resumo_acervo(nova)
    with conexao.transaction(), conexao.cursor() as cursor:
        cursor.execute("SELECT count(DISTINCT documento_id), count(*) FROM chunks_regulatorios")
        normas, trechos = cursor.fetchone()
    return {"normas": normas, "trechos": trechos, "assuntos": listar_assuntos(conexao)}


# ---------------------------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------------------------


def formatar(resultados: list[Resultado], tamanho_trecho: int = 300) -> str:
    if not resultados:
        return "Nenhum trecho encontrado."
    blocos = []
    for posicao, r in enumerate(resultados, start=1):
        origem = []
        if r.posicao_vetorial is not None:
            origem.append(f"vetorial #{r.posicao_vetorial} (cosseno {r.similaridade:.3f})")
        if r.posicao_lexical is not None:
            origem.append(f"lexical #{r.posicao_lexical}")
        trecho = " ".join(r.corpo.split())
        if len(trecho) > tamanho_trecho:
            trecho = trecho[:tamanho_trecho].rsplit(" ", 1)[0] + " ..."
        parte = f" (parte {r.parte} de {r.total_partes})" if r.total_partes > 1 else ""
        blocos.append(
            f"{posicao}. {r.norma} | {r.hierarquia}{parte}\n"
            f"   Assuntos: {', '.join(r.assuntos)} | {' + '.join(origem)}\n"
            f"   {trecho}"
        )
    return "\n\n".join(blocos)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pergunta")
    parser.add_argument("--k", type=int, default=5, help="quantos trechos devolver")
    parser.add_argument("--modo", choices=MODOS, default="hibrida")
    parser.add_argument(
        "--assunto", action="append", help="restringe a um assunto (pode repetir a opção)"
    )
    parser.add_argument(
        "--incluir-revogadas", action="store_true", help="busca também em normas não vigentes"
    )
    args = parser.parse_args(argv)

    resultados = buscar(
        args.pergunta, args.k, args.modo, args.assunto, apenas_vigentes=not args.incluir_revogadas
    )
    print(formatar(resultados))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1:])
