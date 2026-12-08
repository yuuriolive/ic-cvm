"""
UC02 Sem05 — Contrato compartilhado de metadados normativos (ANS, CVM, ANVISA).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

Agency = Literal["ANS", "CVM", "ANVISA"]


class NormativeMetadata(BaseModel):
    """Contrato base para metadados extraídos de atos normativos regulatórios."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agency: Agency = Field(description="Agência reguladora emissora (ANS, CVM ou ANVISA).")
    source_url: HttpUrl = Field(description="URL oficial da norma ou do arquivo coletado.")
    norm_type: str = Field(
        min_length=2,
        description="Espécie normativa literal (ex.: Resolução, Instrução, Deliberação).",
    )
    identifier: str | None = Field(
        default=None,
        description="Identificador/número da norma quando explícito na fonte; null se ausente.",
    )
    publication_date: date | None = Field(
        default=None,
        description="Data de publicação oficial (YYYY-MM-DD) quando explícita; null se ausente.",
    )
    title: str | None = Field(
        default=None,
        description="Título ou epígrafe literal da norma.",
    )
    subject: str | None = Field(
        default=None,
        description="Assunto/ementa literal da norma.",
    )
    evidence_excerpt: str | None = Field(
        default=None,
        description="Trecho literal da fonte que comprova os campos extraídos.",
    )
