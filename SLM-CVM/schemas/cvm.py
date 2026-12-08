"""
UC02 Sem05 — Kelvin (Trilha B: IA) — Contrato Pydantic v2 para metadados da CVM.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import Field

from schemas.common import NormativeMetadata


class CVMMetadata(NormativeMetadata):
    """Metadados regulatórios específicos da CVM com suporte a participante de mercado."""

    market_participant: str | None = Field(
        default=None,
        description=(
            "Participante regulado citado explicitamente na norma "
            "(ex.: Administrador de Carteiras, Companhia Aberta, Agente Fiduciário); "
            "null quando não identificado na fonte."
        ),
    )


def exportar_json_schema(destino: Path | str = "schemas/json/cvm.schema.json") -> Path:
    """Exporta o JSON Schema oficial de CVMMetadata para o caminho especificado."""
    out = Path(destino)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(CVMMetadata.model_json_schema(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out
