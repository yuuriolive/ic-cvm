"""Gerencia a camada raw do data lake: catálogo (manifest.json) e quarentena.

Para cada arquivo direto em data_lake/raw/:

- Arquivo inválido (vazio, menor que 100 bytes ou com assinatura corrompida) é movido para
  data_lake/quarantine/ e não entra no catálogo.
- Arquivo válido é registrado em data_lake/manifest.json, com o SHA-256 como chave.

O registro é idempotente: rodar de novo não duplica entradas nem muda a data de registro de quem já
está no catálogo. Os metadados da norma (tipo, número, ano, assuntos, vigência e URL de origem) vêm
de data_lake/manifesto.csv, a lista do lote piloto. Subpastas (ex.: raw/dados_cadastrais/) e
arquivos ocultos (ex.: .gitkeep) são ignorados.

Uso::

    python src/datalake_manager.py
"""

import csv
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from gerar_hash import calcular_hash

PASTA_LAKE = Path("data_lake")
PASTA_RAW = PASTA_LAKE / "raw"
PASTA_QUARENTENA = PASTA_LAKE / "quarantine"
CAMINHO_MANIFESTO = PASTA_LAKE / "manifest.json"
CAMINHO_LOTE_CSV = PASTA_LAKE / "manifesto.csv"

ORGAO = "CVM"
TAMANHO_MINIMO_BYTES = 100
STATUS_PADRAO = "VIGENTE"


def motivo_quarentena(arquivo: Path) -> str | None:
    """Retorna o motivo para mandar o arquivo à quarentena, ou None se ele é válido."""
    tamanho = arquivo.stat().st_size
    if tamanho < TAMANHO_MINIMO_BYTES:
        return f"tamanho {tamanho} bytes (mínimo {TAMANHO_MINIMO_BYTES})"

    extensao = arquivo.suffix.lower()
    if extensao == ".pdf":
        with arquivo.open("rb") as f:
            if not f.read(5).startswith(b"%PDF-"):
                return "PDF sem a assinatura %PDF-"
    elif extensao == ".docx":
        if not zipfile.is_zipfile(arquivo):
            return "DOCX não é um arquivo zip válido"
        with zipfile.ZipFile(arquivo) as docx:
            if "word/document.xml" not in docx.namelist():
                return "DOCX sem word/document.xml"
    return None


def mover_para_quarentena(arquivo: Path, pasta_quarentena: Path) -> Path:
    """Move o arquivo para a quarentena sem sobrescrever outro de mesmo nome."""
    pasta_quarentena.mkdir(parents=True, exist_ok=True)
    destino = pasta_quarentena / arquivo.name
    if destino.exists():
        carimbo = datetime.now().strftime("%Y%m%d%H%M%S%f")
        destino = pasta_quarentena / f"{arquivo.stem}_{carimbo}{arquivo.suffix}"
    shutil.move(str(arquivo), str(destino))
    return destino


def ler_metadados_lote(caminho_csv: Path) -> dict[str, dict[str, str]]:
    """Lê o manifesto.csv e devolve {nome_do_arquivo: linha} para cada arquivo baixado."""
    if not caminho_csv.is_file():
        return {}
    with caminho_csv.open(encoding="utf-8", newline="") as f:
        linhas = list(csv.DictReader(f))
    return {
        Path(caminho).name: linha
        for linha in linhas
        if linha.get("caminho_local")
        for caminho in linha["caminho_local"].split("|")
    }


def ler_manifesto(caminho_manifesto: Path) -> dict[str, dict]:
    if not caminho_manifesto.is_file():
        return {}
    return json.loads(caminho_manifesto.read_text(encoding="utf-8"))


def _nova_entrada(arquivo: Path, orgao: str, metadados: dict[str, str]) -> dict:
    return {
        "nome_arquivo": arquivo.name,
        "caminho": arquivo.as_posix(),
        "formato": arquivo.suffix.lower().lstrip("."),
        "tamanho_bytes": arquivo.stat().st_size,
        "orgao": orgao,
        "tipo_norma": metadados.get("tipo_norma") or None,
        "numero": metadados.get("numero") or None,
        "ano": metadados.get("ano") or None,
        "assuntos": metadados["assuntos"].split("|") if metadados.get("assuntos") else [],
        "status_vigencia": metadados.get("status_vigencia") or STATUS_PADRAO,
        "url_origem": metadados.get("url_pagina") or None,
        "registrado_em": datetime.now().isoformat(timespec="seconds"),
    }


def atualizar_manifesto(
    orgao: str = ORGAO,
    pasta_raw: Path = PASTA_RAW,
    pasta_quarentena: Path = PASTA_QUARENTENA,
    caminho_manifesto: Path = CAMINHO_MANIFESTO,
    caminho_lote_csv: Path = CAMINHO_LOTE_CSV,
) -> dict[str, dict]:
    """Aplica a quarentena, registra os arquivos novos e grava o manifest.json.

    Devolve o manifesto completo ({sha256: entrada}).
    """
    pasta_raw.mkdir(parents=True, exist_ok=True)
    pasta_quarentena.mkdir(parents=True, exist_ok=True)

    manifesto = ler_manifesto(caminho_manifesto)
    metadados_lote = ler_metadados_lote(caminho_lote_csv)

    for arquivo in sorted(pasta_raw.iterdir()):
        if not arquivo.is_file() or arquivo.name.startswith("."):
            continue

        motivo = motivo_quarentena(arquivo)
        if motivo:
            destino = mover_para_quarentena(arquivo, pasta_quarentena)
            print(f"[QUARENTENA] {arquivo.name}: {motivo} -> {destino.as_posix()}")
            continue

        hash_sha256 = calcular_hash(arquivo)
        if hash_sha256 in manifesto:
            continue
        manifesto[hash_sha256] = _nova_entrada(arquivo, orgao, metadados_lote.get(arquivo.name, {}))
        print(f"[NOVO] Registrado no manifesto: {arquivo.name}")

    manifesto = dict(sorted(manifesto.items(), key=lambda item: item[1]["nome_arquivo"]))
    caminho_manifesto.parent.mkdir(parents=True, exist_ok=True)
    caminho_manifesto.write_text(
        json.dumps(manifesto, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifesto


def main() -> None:
    catalogo = atualizar_manifesto()
    print(f"Total de documentos válidos no Data Lake: {len(catalogo)}")


if __name__ == "__main__":
    main()
