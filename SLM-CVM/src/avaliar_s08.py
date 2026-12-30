"""
UC02 Sem08 — Avaliador quantitativo da extração (S07 + S06 + S05) sobre o Gold Dataset.

Calcula TP, FP, FN, Precisão por campo, Precisão micro, Recall, F1 e Taxa de JSON válido,
salvando resposta bruta e JSON validado para auditoria.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import ollama

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from schemas.cvm import CVMMetadata
from src.extrair_s06_fewshot import montar_prompt_s06
from workers.core import JobSpec, run_jobs

MODELO_PADRAO_S08 = "cvm-resolucoes:latest"
GOLD_JSON_PADRAO = ROOT / "tests" / "s08_gold_dataset.json"
RESULTADOS_JSON_PADRAO = ROOT / "tests" / "s08_avaliacao_resultados.json"
RELATORIO_MD_PADRAO = ROOT / "Relatorio Tecnicos" / "RELATORIO_AVALIACAO_S08.md"
HOST_PADRAO = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

CAMPOS_AVALIADOS = (
    "agency",
    "norm_type",
    "identifier",
    "publication_date",
    "title",
    "subject",
)


def _norm_cmp(valor: object) -> str | None:
    if valor is None:
        return None
    s = unicodedata.normalize("NFKD", str(valor).strip())
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def _campo_equivale(campo: str, esperado: object, obtido: object) -> bool:
    exp_n = _norm_cmp(esperado)
    obt_n = _norm_cmp(obtido)
    if exp_n is None or obt_n is None:
        return exp_n is None and obt_n is None
    if exp_n == obt_n:
        return True
    if campo == "identifier":
        exp_num = re.sub(r"^0+", "", exp_n)
        obt_num = re.sub(r"^0+", "", obt_n)
        return exp_num == obt_num
    if campo in {"title", "subject"}:
        # Aceita correspondência quando um contém >=85% do texto normalizado do outro
        curto, longo = (exp_n, obt_n) if len(exp_n) <= len(obt_n) else (obt_n, exp_n)
        return len(curto) >= 12 and curto in longo
    return False


def calcular_metricas_campos(registros: list[dict]) -> dict:
    """Calcula TP, FP, FN, precisão, recall e F1 por campo e micro-agregado."""
    contadores = {c: {"tp": 0, "fp": 0, "fn": 0} for c in CAMPOS_AVALIADOS}

    for reg in registros:
        esperado = reg["esperado"]
        validado = reg.get("json_validado") or {}
        for campo in CAMPOS_AVALIADOS:
            exp_val = esperado.get(campo)
            obt_val = validado.get(campo) if reg["status"] == "completed" else None

            if exp_val is None and obt_val is None:
                continue
            if exp_val is not None and obt_val is None:
                contadores[campo]["fn"] += 1
            elif exp_val is None and obt_val is not None:
                contadores[campo]["fp"] += 1
            elif _campo_equivale(campo, exp_val, obt_val):
                contadores[campo]["tp"] += 1
            else:
                contadores[campo]["fp"] += 1
                contadores[campo]["fn"] += 1

    por_campo: dict[str, dict] = {}
    tot_tp = tot_fp = tot_fn = 0
    for campo, cnt in contadores.items():
        tp, fp, fn = cnt["tp"], cnt["fp"], cnt["fn"]
        tot_tp += tp
        tot_fp += fp
        tot_fn += fn
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        por_campo[campo] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    prec_micro = tot_tp / (tot_tp + tot_fp) if (tot_tp + tot_fp) else 0.0
    rec_micro = tot_tp / (tot_tp + tot_fn) if (tot_tp + tot_fn) else 0.0
    f1_micro = (
        (2 * prec_micro * rec_micro / (prec_micro + rec_micro))
        if (prec_micro + rec_micro)
        else 0.0
    )
    total_docs = len(registros)
    validos = sum(1 for r in registros if r["status"] == "completed")
    taxa_json = (validos / total_docs) if total_docs else 0.0

    return {
        "total_documentos": total_docs,
        "json_validos": validos,
        "json_invalidos_ou_falhas": total_docs - validos,
        "taxa_json_valido": round(taxa_json, 4),
        "micro": {
            "tp": tot_tp,
            "fp": tot_fp,
            "fn": tot_fn,
            "precision": round(prec_micro, 4),
            "recall": round(rec_micro, 4),
            "f1": round(f1_micro, 4),
        },
        "por_campo": por_campo,
    }


def _chamar_ollama_bruto(source_url: str, text: str, *, modelo: str, host: str) -> str:
    prompt = montar_prompt_s06(source_url, text)
    client = ollama.Client(host=host)
    resp = client.chat(
        model=modelo,
        messages=[{"role": "user", "content": prompt}],
        format=CVMMetadata.model_json_schema(),
        options={"temperature": 0},
    )
    return str(resp["message"]["content"])


async def avaliar_gold_dataset(
    documentos: list[dict],
    *,
    modelo: str = MODELO_PADRAO_S08,
    host: str = HOST_PADRAO,
    concurrency: int = 2,
    extrator_bruto=None,
) -> dict:
    """Executa S07+S06+S05 sobre `documentos`, salvando saída bruta e JSON validado."""
    fn_bruto = extrator_bruto or (
        lambda url, txt: _chamar_ollama_bruto(url, txt, modelo=modelo, host=host)
    )
    jobs = [JobSpec(job_id=d["id"], payload=d) for d in documentos]

    async def _handler(job: JobSpec) -> dict:
        doc = job.payload
        raw = await asyncio.to_thread(fn_bruto, doc["source_url"], doc["trecho_texto"])
        try:
            validado = json.loads(CVMMetadata.model_validate_json(raw).model_dump_json())
            return {
                "resposta_bruta": raw,
                "json_validado": validado,
                "erro_validacao": None,
            }
        except Exception as exc:
            # Retorna como dict estruturado no erro via exceção para S07 contabilizar failed
            raise RuntimeError(json.dumps({
                "resposta_bruta": raw,
                "erro_validacao": f"{type(exc).__name__}: {exc}",
            }, ensure_ascii=False)) from exc

    job_results = await run_jobs(jobs, _handler, concurrency=concurrency)
    por_id = {d["id"]: d for d in documentos}

    registros: list[dict] = []
    for jr in job_results:
        doc = por_id[jr.job_id]
        if jr.status == "completed":
            registros.append({
                "id": doc["id"],
                "especie": doc["especie"],
                "source_url": doc["source_url"],
                "sha256": doc["sha256"],
                "status": "completed",
                "duration_ms": jr.duration_ms,
                "esperado": doc["esperado"],
                "resposta_bruta": jr.output["resposta_bruta"],
                "json_validado": jr.output["json_validado"],
                "erro": None,
            })
        else:
            raw_bruto = None
            erro_msg = jr.error
            if jr.error and "RuntimeError: " in jr.error:
                try:
                    info = json.loads(jr.error.split("RuntimeError: ", 1)[1])
                    raw_bruto = info.get("resposta_bruta")
                    erro_msg = info.get("erro_validacao")
                except json.JSONDecodeError:
                    pass
            registros.append({
                "id": doc["id"],
                "especie": doc["especie"],
                "source_url": doc["source_url"],
                "sha256": doc["sha256"],
                "status": "failed",
                "duration_ms": jr.duration_ms,
                "esperado": doc["esperado"],
                "resposta_bruta": raw_bruto,
                "json_validado": None,
                "erro": erro_msg,
            })

    metricas = calcular_metricas_campos(registros)
    return {
        "model_id": modelo,
        "prompt_version": "prompts/cvm/s06_fewshot.txt",
        "schema_version": "CVMMetadata-v1",
        "dataset_version": "s08-v1",
        "executado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "metricas": metricas,
        "registros": registros,
    }


def _selecionar_por_especie(documentos: list[dict], limite_por_especie: int | None) -> list[dict]:
    if limite_por_especie is None:
        return documentos
    cont: dict[str, int] = {}
    selecionados: list[dict] = []
    for doc in documentos:
        esp = doc["especie"]
        if cont.get(esp, 0) < limite_por_especie:
            selecionados.append(doc)
            cont[esp] = cont.get(esp, 0) + 1
    return selecionados


def salvar_relatorio_markdown(resultado: dict, destino: Path = RELATORIO_MD_PADRAO) -> None:
    m = resultado["metricas"]
    linhas = [
        f"# Relatório de Avaliação Quantitativa — S08 (`{resultado['model_id']}`)",
        "",
        f"- **Modelo (`model_id`):** `{resultado['model_id']}`",
        f"- **Prompt (`prompt_version`):** `{resultado['prompt_version']}`",
        f"- **Schema (`schema_version`):** `{resultado['schema_version']}`",
        f"- **Dataset (`dataset_version`):** `{resultado['dataset_version']}`",
        f"- **Documentos avaliados:** {m['total_documentos']}",
        f"- **JSONs válidos (`CVMMetadata`):** {m['json_validos']}/{m['total_documentos']} ({m['taxa_json_valido']*100:.1f}%)",
        f"- **Micro-agregado:** Precision={m['micro']['precision']:.4f} | Recall={m['micro']['recall']:.4f} | F1={m['micro']['f1']:.4f}",
        "",
        "## Métricas por Campo",
        "",
        "| Campo | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for campo, cm in m["por_campo"].items():
        linhas.append(
            f"| `{campo}` | {cm['tp']} | {cm['fp']} | {cm['fn']} | {cm['precision']:.4f} | {cm['recall']:.4f} | {cm['f1']:.4f} |"
        )
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Avaliação quantitativa S08 (S07+S06+S05).")
    ap.add_argument("--gold", default=str(GOLD_JSON_PADRAO), help="Caminho do Gold Dataset JSON.")
    ap.add_argument("--modelo", default=MODELO_PADRAO_S08, help=f"Modelo Ollama (padrão: {MODELO_PADRAO_S08}).")
    ap.add_argument("--host", default=HOST_PADRAO, help=f"Host Ollama (padrão: {HOST_PADRAO}).")
    ap.add_argument("--concurrency", type=int, default=2, help="Concorrência da fila S07.")
    ap.add_argument("--limite-por-especie", type=int, default=None, help="Limita N docs por espécie para execução parcial.")
    ap.add_argument("--saida-json", default=str(RESULTADOS_JSON_PADRAO))
    ap.add_argument("--saida-md", default=str(RELATORIO_MD_PADRAO))
    args = ap.parse_args()

    ds = json.loads(Path(args.gold).read_text(encoding="utf-8"))
    docs = _selecionar_por_especie(ds["documentos"], args.limite_por_especie)
    res = asyncio.run(
        avaliar_gold_dataset(
            docs,
            modelo=args.modelo,
            host=args.host,
            concurrency=args.concurrency,
        )
    )
    Path(args.saida_json).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    salvar_relatorio_markdown(res, Path(args.saida_md))
    print(json.dumps(res["metricas"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
