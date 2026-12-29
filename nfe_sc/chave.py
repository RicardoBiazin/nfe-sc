"""Chave de acesso da NF-e (44 posições) e validadores de documento, com o CNPJ alfanumérico (IN RFB 2.229/2024)."""
from __future__ import annotations

import re
import secrets


def so_digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


def limpar_doc(texto: str | None) -> str:
    """CPF, CNPJ ou chave de acesso: só letras e números, em maiúsculas. O CNPJ novo tem letras nas 12 primeiras
    posições, então para documento e chave não vale o `so_digitos`."""
    return re.sub(r"[^0-9A-Z]", "", (texto or "").upper())


# cUF + AAMM (6 dígitos), CNPJ ou CPF (12 letras/números + 2 dígitos), o resto só dígitos.
_BASE_CHAVE = re.compile(r"[0-9]{6}[0-9A-Z]{12}[0-9]{25}")


def dv_modulo11(base: str) -> int:
    """Dígito verificador módulo 11, pesos 2 a 9 da direita para a esquerda."""
    soma, peso = 0, 2
    for d in reversed(base):
        soma += (ord(d) - 48) * peso          # dígito vale ele mesmo; letra vale o código ASCII menos 48
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return 0 if resto in (0, 1) else 11 - resto


def novo_c_nf(n_nf: int) -> str:
    """cNF: 8 dígitos aleatórios, diferente do número da nota (regra da SEFAZ)."""
    while True:
        c = f"{secrets.randbelow(100_000_000):08d}"
        if int(c) != n_nf and c != "00000000":
            return c


def montar_chave(c_uf: str, aamm: str, cnpj: str, modelo: str, serie: int, n_nf: int,
                 tp_emis: str, c_nf: str) -> str:
    base = f"{c_uf}{aamm}{cnpj}{modelo}{serie:03d}{n_nf:09d}{tp_emis}{c_nf}"
    if not _BASE_CHAVE.fullmatch(base):
        raise ValueError(f"Dados inválidos para a chave de acesso: {base!r}")
    return base + str(dv_modulo11(base))


def chave_valida(chave: str) -> bool:
    chave = limpar_doc(chave)
    return bool(_BASE_CHAVE.fullmatch(chave[:43]) and re.fullmatch(r"[0-9]", chave[43:])
                and dv_modulo11(chave[:43]) == int(chave[43]))


def cnpj_valido(cnpj: str) -> bool:
    cnpj = limpar_doc(cnpj)
    if not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", cnpj) or cnpj == cnpj[0] * 14:
        return False
    for tam in (12, 13):
        pesos = list(range(tam - 7, 1, -1)) + list(range(9, 1, -1))
        dv = sum((ord(c) - 48) * p for c, p in zip(cnpj[:tam], pesos)) % 11
        if int(cnpj[tam]) != (0 if dv < 2 else 11 - dv):
            return False
    return True


def cpf_valido(cpf: str) -> bool:
    cpf = limpar_doc(cpf)
    if not re.fullmatch(r"[0-9]{11}", cpf) or cpf == cpf[0] * 11:
        return False
    for tam in (9, 10):
        dv = sum(int(c) * (tam + 1 - i) for i, c in enumerate(cpf[:tam])) * 10 % 11 % 10
        if int(cpf[tam]) != dv:
            return False
    return True
