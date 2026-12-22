"""
UC02 Sem06 — Extração few-shot de metadados regulatórios da CVM com validação Pydantic v2.

Carrega o template versionado `prompts/cvm/s06_fewshot.txt`, envia ao SLM local
(padrão: `qwen2.5:3b` via Ollama com `format=CVMMetadata.model_json_schema()`)
e valida o retorno via `CVMMetadata.model_validate_json()`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import ollama

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from schemas.cvm import CVMMetadata

TEMPLATE_PADRAO = ROOT_DIR / "prompts" / "cvm" / "s06_fewshot.txt"
MODELO_PADRAO = "qwen2.5:3b"
HOST_PADRAO = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

CASOS_BATERIA_S06: list[dict[str, str]] = [
    {
        "nome": "resol021_campos_completos",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol021.html",
        "text": (
            "RESOLUÇÃO CVM Nº 21, DE 25 DE FEVEREIRO DE 2021\n"
            "Dispõe sobre o exercício profissional de administração de carteiras de valores mobiliários.\n"
            "Art. 1º Esta Resolução dispõe sobre a administração profissional de carteiras de valores mobiliários."
        ),
    },
    {
        "nome": "resol017_sem_data_explicita",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol017.html",
        "text": (
            "RESOLUÇÃO CVM Nº 17\n"
            "Dispõe sobre o exercício da função de agente fiduciário e revoga a Instrução CVM nº 583.\n"
            "Art. 1º Esta Resolução regula a atuação do agente fiduciário."
        ),
    },
    {
        "nome": "resol175_fundos_investimento",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol175.html",
        "text": (
            "RESOLUÇÃO CVM Nº 175, DE 23 DE DEZEMBRO DE 2022\n"
            "Dispõe sobre a constituição, o funcionamento e a divulgação de informações dos fundos de investimento.\n"
            "Art. 1º Esta Resolução aplica-se aos fundos de investimento registrados na CVM."
        ),
    },
    {
        "nome": "deliberacao_sem_numero_e_sem_data",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/deliberacoes/minuta-interna.html",
        "text": (
            "DELIBERAÇÃO CVM\n"
            "Aprova regras internas de tramitação de processos administrativos no âmbito do Colegiado."
        ),
    },
    {
        "nome": "oficio_sem_participante_explicito",
        "source_url": "https://conteudo.cvm.gov.br/legislacao/oficios-circulares/oc001.html",
        "text": (
            "OFÍCIO CIRCULAR CVM Nº 1, DE 10 DE JANEIRO DE 2024\n"
            "Comunica a atualização do calendário anual de protocolização eletrônica de documentos."
        ),
    },
]


def carregar_template_s06(caminho: Path | str = TEMPLATE_PADRAO) -> str:
    """Lê o template few-shot versionado da Semana 06."""
    return Path(caminho).read_text(encoding="utf-8")


def montar_prompt_s06(
    source_url: str,
    text: str,
    template_path: Path | str = TEMPLATE_PADRAO,
) -> str:
    """Substitui os placeholders `{{SOURCE_URL}}` e `{{TEXT}}` no template S06."""
    template = carregar_template_s06(template_path)
    return template.replace("{{SOURCE_URL}}", source_url.strip()).replace("{{TEXT}}", text.strip())


def validar_json_cvm(raw_json: str) -> CVMMetadata:
    """Valida a string JSON retornada pelo SLM contra o contrato Pydantic v2 `CVMMetadata`."""
    return CVMMetadata.model_validate_json(raw_json)


def extrair_metadados_s06(
    source_url: str,
    text: str,
    *,
    modelo: str = MODELO_PADRAO,
    host: str = HOST_PADRAO,
    template_path: Path | str = TEMPLATE_PADRAO,
) -> CVMMetadata:
    """Executa extração few-shot no Ollama e valida o resultado via `CVMMetadata`."""
    prompt = montar_prompt_s06(source_url, text, template_path=template_path)
    client = ollama.Client(host=host)
    resp = client.chat(
        model=modelo,
        messages=[{"role": "user", "content": prompt}],
        format=CVMMetadata.model_json_schema(),
        options={"temperature": 0},
    )
    conteudo = resp["message"]["content"]
    return validar_json_cvm(conteudo)


def executar_bateria_s06(
    *,
    modelo: str = MODELO_PADRAO,
    host: str = HOST_PADRAO,
) -> list[dict]:
    """Executa os 5 casos da bateria S06 e retorna os registros estruturados para inspeção."""
    resultados: list[dict] = []
    for caso in CASOS_BATERIA_S06:
        meta = extrair_metadados_s06(
            caso["source_url"],
            caso["text"],
            modelo=modelo,
            host=host,
        )
        resultados.append({
            "caso": caso["nome"],
            "dados": json.loads(meta.model_dump_json()),
        })
    return resultados


def main() -> int:
    ap = argparse.ArgumentParser(description="Extração few-shot S06 com validação CVMMetadata.")
    ap.add_argument("--modelo", default=MODELO_PADRAO, help=f"Modelo Ollama (padrão: {MODELO_PADRAO}).")
    ap.add_argument("--host", default=HOST_PADRAO, help=f"URL do Ollama (padrão: {HOST_PADRAO}).")
    ap.add_argument("--bateria", action="store_true", help="Roda os 5 casos de validação da S06.")
    ap.add_argument("--url", help="URL da norma para extração unitária.")
    ap.add_argument("--texto", help="Trecho normativo para extração unitária.")
    args = ap.parse_args()

    if args.bateria:
        resultados = executar_bateria_s06(modelo=args.modelo, host=args.host)
        print(json.dumps(resultados, ensure_ascii=False, indent=2))
        return 0

    if not args.url or not args.texto:
        ap.error("Informe --bateria ou --url + --texto.")

    meta = extrair_metadados_s06(args.url, args.texto, modelo=args.modelo, host=args.host)
    print(meta.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
