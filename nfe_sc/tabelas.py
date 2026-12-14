"""Tabelas de apoio: municípios do IBGE e UFs."""
from __future__ import annotations

from functools import lru_cache

from .config import pasta_base

UF_POR_CODIGO = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}
COD_POR_UF = {uf: cod for cod, uf in UF_POR_CODIGO.items()}


@lru_cache(maxsize=None)
def _municipios() -> dict[str, str]:
    with open(pasta_base() / "recursos" / "municipios_ibge.csv", encoding="utf-8") as f:
        return dict(ln.rstrip("\r\n").split(";", 1) for ln in f if ";" in ln)


def nome_municipio(c_mun: str) -> str:
    """Nome do município (sem a UF) ou ''."""
    return _municipios().get(c_mun, "")


def uf_do_municipio(c_mun: str) -> str:
    return UF_POR_CODIGO.get((c_mun or "")[:2], "")


def municipios_da_uf(uf: str) -> list[tuple[str, str]]:
    cod = COD_POR_UF.get(uf.upper(), "")
    return sorted(((c, n) for c, n in _municipios().items() if c.startswith(cod)), key=lambda x: x[1])
