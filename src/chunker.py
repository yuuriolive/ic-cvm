"""Fatiador (chunking) regulatório das normas da CVM.

Lê o JSON estruturado gerado por separar_estrutura.py e agrupa os trechos em chunks prontos para
virar linhas da tabela ``chunks_regulatorios`` (embedding + busca lexical):

- A unidade de corte é o **artigo**: caput, parágrafos, incisos e alíneas ficam juntos enquanto
  couberem em ``tamanho_maximo`` caracteres. Preâmbulo e texto de anexo também são unidades.
- Artigo grande é dividido entre dispositivos (nunca no meio de um inciso); os pedaços seguintes
  repetem o caput, para o inciso não perder o sentido.
- Trecho maior que o limite (ex.: tabelas dos anexos) é quebrado por linha, depois por frase.
- Todo chunk começa com um cabeçalho com a norma e o caminho hierárquico, com o título do
  capítulo/seção (ex.: ``Resolução CVM nº 30/2021 | Capítulo I – ÂMBITO E FINALIDADE > Art. 1º``).
- Dispositivos revogados são descartados; notas de alteração vão no campo ``notas``.
- A ementa vira um chunk próprio (ajuda em perguntas do tipo "qual norma trata de X?").

Uso::

    python src/chunker.py                       # todos os JSON de data_lake/processed/
    python src/chunker.py data_lake/processed/resol044consolid.json --tamanho-maximo 1200
"""

import argparse
import json
import re
import sys
import textwrap
from pathlib import Path

from datalake_manager import CAMINHO_LOTE_CSV, ORGAO, STATUS_PADRAO, ler_metadados_lote
from separar_estrutura import NIVEIS

PASTA_PROCESSED = Path("data_lake/processed")
PASTA_CHUNKS = PASTA_PROCESSED / "chunks"

TAMANHO_MAXIMO = 1500
TAMANHO_MINIMO = 200

TIPOS_DE_TITULO = ("anexo", "capitulo", "secao", "subsecao")
TAMANHO_MAXIMO_TITULO = 120
CONTINUACAO = "(...)"

PADRAO_FRASE = re.compile(r"(?<=[.;:])\s+")
PADRAO_NORMA_NO_TITULO = re.compile(
    r"(resolu[çc][ãa]o|instru[çc][ãa]o|delibera[çc][ãa]o)\s+cvm\s+n[º°o.]*\s*(\d+)\D.*?(\d{4})",
    re.I,
)


# ---------- texto ----------


def _agrupar(pedacos: list[str], limite: int, separador: str) -> list[str]:
    """Junta pedaços consecutivos enquanto o resultado couber no limite."""
    grupos: list[str] = []
    atual = ""
    for pedaco in pedacos:
        candidato = f"{atual}{separador}{pedaco}" if atual else pedaco
        if atual and len(candidato) > limite:
            grupos.append(atual)
            atual = pedaco
        else:
            atual = candidato
    if atual:
        grupos.append(atual)
    return grupos


def dividir_texto(texto: str, limite: int) -> list[str]:
    """Quebra um texto em partes de até ``limite`` caracteres: por linha, frase e, por fim, palavra."""
    if len(texto) <= limite:
        return [texto]
    partes: list[str] = []
    for linha in texto.split("\n"):
        if len(linha) <= limite:
            partes.append(linha)
            continue
        for frase in PADRAO_FRASE.split(linha):
            if len(frase) <= limite:
                partes.append(frase)
            else:
                partes.extend(textwrap.wrap(frase, width=limite, break_long_words=True))
    return _agrupar([p for p in partes if p.strip()], limite, "\n")


def fatiar_texto_normativo(texto_completo: str, tamanho_maximo: int = 500) -> list[str]:
    """Versão para texto puro (ex.: extraído de PDF): agrupa parágrafos (separados por linha em
    branco) em chunks de até ``tamanho_maximo`` caracteres, quebrando parágrafos maiores que isso.
    """
    paragrafos = [p.strip() for p in re.split(r"\n\s*\n", texto_completo) if p.strip()]
    pedacos = [parte for p in paragrafos for parte in dividir_texto(p, tamanho_maximo)]
    return _agrupar(pedacos, tamanho_maximo, "\n\n")


# ---------- estrutura ----------


def nome_da_norma(documento: dict, metadados: dict[str, str] | None = None) -> str:
    """Nome curto da norma, ex.: "Resolução CVM nº 44/2021"."""
    metadados = metadados or {}
    if metadados.get("numero") and metadados.get("ano"):
        tipo = metadados.get("tipo_norma") or "Resolução"
        return f"{tipo} {ORGAO} nº {metadados['numero']}/{metadados['ano']}"
    m = PADRAO_NORMA_NO_TITULO.search(documento.get("titulo") or "")
    if m:
        return f"{m.group(1).capitalize()} {ORGAO} nº {int(m.group(2))}/{m.group(3)}"
    return Path(documento.get("arquivo_origem") or "norma").stem


def _chave(caminho: dict, nivel: str) -> tuple:
    """Identifica um nível pelo caminho até ele (Capítulo I do Anexo I ≠ Capítulo I da norma)."""
    return tuple(caminho[n] for n in NIVEIS[: NIVEIS.index(nivel) + 1])


def _caminho_comum(trechos: list[dict]) -> dict:
    """Maior caminho compartilhado por todos os trechos (níveis vazios em todos são pulados)."""
    comum = dict.fromkeys(NIVEIS)
    for nivel in NIVEIS:
        valores = {t["caminho"][nivel] for t in trechos}
        if len(valores) > 1:
            break
        comum[nivel] = valores.pop()
    return comum


def _hierarquia(caminho: dict, tipo_inicial: str, titulos: dict | None = None) -> str:
    partes = []
    for nivel in NIVEIS:
        if caminho[nivel]:
            titulo = (titulos or {}).get(_chave(caminho, nivel))
            partes.append(titulo or caminho[nivel])
    if partes:
        return " > ".join(partes)
    return "Ementa" if tipo_inicial == "ementa" else "Preâmbulo"


def _separar_unidades(trechos: list[dict]) -> tuple[list[list[dict]], dict]:
    """Agrupa os trechos em unidades (artigo, preâmbulo, texto de anexo) e coleta os títulos.

    Cabeçalho de uma linha só ("Capítulo I – ÂMBITO E FINALIDADE") não vira unidade: ele entra
    como título no cabeçalho dos chunks seguintes.
    """
    unidades: list[list[dict]] = []
    titulos: dict[tuple, str] = {}
    atual: list[dict] | None = None

    for trecho in trechos:
        tipo = trecho["tipo"]
        if tipo in TIPOS_DE_TITULO:
            primeira_linha = trecho["texto"].split("\n", 1)[0]
            titulos[_chave(trecho["caminho"], tipo)] = primeira_linha[:TAMANHO_MAXIMO_TITULO]
            atual = None
            if "\n" not in trecho["texto"]:
                continue
        if trecho["revogado"]:
            if tipo == "artigo":
                atual = None  # parágrafos que sobrarem não podem cair no artigo anterior
            continue
        if atual is None or tipo in ("preambulo", "artigo"):
            atual = []
            unidades.append(atual)
        atual.append(trecho)
    return unidades, titulos


def _fatiar_unidade(unidade: list[dict], cabecalho: str, tamanho_maximo: int) -> list[dict]:
    # Orçamento do corpo (tudo depois do cabeçalho). Nos pedaços de continuação o corpo começa com
    # o caput + "(...)"; por isso toda parte é cortada em limite_continuacao, e cabe em qualquer
    # pedaço.
    limite = tamanho_maximo - len(cabecalho) - 1
    caput = unidade[0]["texto"] if unidade[0]["tipo"] == "artigo" else ""
    prefixo = f"{caput}\n{CONTINUACAO}" if caput and len(caput) <= tamanho_maximo // 4 else ""
    limite_continuacao = limite - len(prefixo) - 1 if prefixo else limite

    elementos = [
        (trecho, parte)
        for trecho in unidade
        for parte in dividir_texto(trecho["texto"], limite_continuacao)
    ]

    grupos: list[list[tuple[dict, str]]] = []
    tamanho = 0  # tamanho do corpo do grupo atual, já contando o prefixo
    for trecho, parte in elementos:
        if grupos and tamanho + 1 + len(parte) <= limite:
            grupos[-1].append((trecho, parte))
            tamanho += 1 + len(parte)
        else:
            grupos.append([(trecho, parte)])
            tamanho = len(parte) + (len(prefixo) + 1 if prefixo and len(grupos) > 1 else 0)

    chunks = []
    notas_usadas: set[int] = set()
    for indice, grupo in enumerate(grupos):
        corpo = "\n".join(parte for _, parte in grupo)
        if indice > 0 and prefixo:
            corpo = f"{prefixo}\n{corpo}"
        trechos_do_grupo = list({id(t): t for t, _ in grupo}.values())
        notas = []
        for t in trechos_do_grupo:
            if t["ordem"] not in notas_usadas:
                notas.extend(t.get("notas", []))
                notas_usadas.add(t["ordem"])
        chunks.append(
            {
                "hierarquia_normativa": _hierarquia(
                    _caminho_comum(trechos_do_grupo), trechos_do_grupo[0]["tipo"]
                ),
                "texto_chunk": f"{cabecalho}\n{corpo}",
                "trechos": [t["ordem"] for t in trechos_do_grupo],
                "notas": notas,
            }
        )
    return chunks


def fatiar_documento(
    documento: dict, metadados: dict[str, str] | None = None, tamanho_maximo: int = TAMANHO_MAXIMO
) -> list[dict]:
    """Transforma o documento estruturado (saída de separar_estrutura) em uma lista de chunks."""
    if tamanho_maximo < TAMANHO_MINIMO:
        raise ValueError(f"tamanho_maximo deve ser pelo menos {TAMANHO_MINIMO}")

    norma = nome_da_norma(documento, metadados)
    unidades, titulos = _separar_unidades(documento["trechos"])
    if documento.get("ementa"):
        ementa = {
            "ordem": 0,
            "tipo": "ementa",
            "caminho": dict.fromkeys(NIVEIS),
            "texto": documento["ementa"],
            "notas": [],
            "revogado": False,
        }
        unidades.insert(0, [ementa])

    chunks = []
    for unidade in unidades:
        caminho = _caminho_comum(unidade)
        cabecalho = f"{norma} | {_hierarquia(caminho, unidade[0]['tipo'], titulos)}"
        cabecalho = cabecalho[: tamanho_maximo // 3]
        chunks.extend(_fatiar_unidade(unidade, cabecalho, tamanho_maximo))

    return [
        {
            "ordem": ordem,
            "hierarquia_normativa": chunk["hierarquia_normativa"],
            "num_caracteres": len(chunk["texto_chunk"]),
            "texto_chunk": chunk["texto_chunk"],
            "trechos": chunk["trechos"],
            "notas": chunk["notas"],
        }
        for ordem, chunk in enumerate(chunks, start=1)
    ]


def montar_saida(
    documento: dict, metadados: dict[str, str] | None = None, tamanho_maximo: int = TAMANHO_MAXIMO
) -> dict:
    """Chunks + dados do documento no formato das tabelas documentos_/chunks_regulatorios."""
    metadados = metadados or {}
    chunks = fatiar_documento(documento, metadados, tamanho_maximo)
    return {
        "documento": {
            "orgao": ORGAO,
            "norma": nome_da_norma(documento, metadados),
            "tipo_norma": metadados.get("tipo_norma") or None,
            "numero_norma": metadados.get("numero") or None,
            "ano": metadados.get("ano") or None,
            "status_vigencia": metadados.get("status_vigencia") or STATUS_PADRAO,
            "assuntos": metadados["assuntos"].split("|") if metadados.get("assuntos") else [],
            "hash_sha256": documento["hash_sha256"],
            "caminho_arquivo": documento["arquivo_origem"],
            "titulo": documento.get("titulo"),
            "ementa": documento.get("ementa"),
        },
        "tamanho_maximo": tamanho_maximo,
        "total_chunks": len(chunks),
        "chunks": chunks,
    }


def arquivos_estruturados(pasta: Path) -> list[Path]:
    """JSONs de norma estruturada (com "trechos") direto na pasta, em ordem alfabética."""
    arquivos = []
    for arquivo in sorted(pasta.glob("*.json")):
        try:
            conteudo = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(conteudo, dict) and "trechos" in conteudo:
            arquivos.append(arquivo)
    return arquivos


def processar_arquivo(
    arquivo_json: Path,
    pasta_saida: Path = PASTA_CHUNKS,
    tamanho_maximo: int = TAMANHO_MAXIMO,
    caminho_lote_csv: Path = CAMINHO_LOTE_CSV,
) -> tuple[Path, dict]:
    """Fatia um JSON estruturado e grava <pasta_saida>/<nome>.json. Devolve (destino, saída)."""
    documento = json.loads(arquivo_json.read_text(encoding="utf-8"))
    metadados = ler_metadados_lote(caminho_lote_csv).get(Path(documento["arquivo_origem"]).name)
    saida = montar_saida(documento, metadados, tamanho_maximo)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    destino = pasta_saida / arquivo_json.name
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino, saida


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("arquivos", nargs="*", type=Path, help="JSON(s) de separar_estrutura.py")
    parser.add_argument("--saida", type=Path, default=PASTA_CHUNKS)
    parser.add_argument("--tamanho-maximo", type=int, default=TAMANHO_MAXIMO)
    args = parser.parse_args(argv)

    for arquivo in args.arquivos or arquivos_estruturados(PASTA_PROCESSED):
        destino, saida = processar_arquivo(arquivo, args.saida, args.tamanho_maximo)
        tamanhos = [c["num_caracteres"] for c in saida["chunks"]]
        print(
            f"{saida['documento']['norma']}: {saida['total_chunks']} chunks "
            f"(média {sum(tamanhos) // max(len(tamanhos), 1)}, máx {max(tamanhos, default=0)} "
            f"caracteres) -> {destino.as_posix()}"
        )


if __name__ == "__main__":
    main(sys.argv[1:])
