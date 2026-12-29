# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Inscrição estadual (IE): tamanho, prefixo e dígito verificador pela UF.

A SEFAZ recusa a IE inválida para a UF (rejeição 209 no emitente, 210 no destinatário). Regras do "Roteiro de
crítica da inscrição estadual" de cada Secretaria no SINTEGRA; zeros à esquerda não significativos são ignorados.

Tradução para Python de `crates/rustnf/src/ie.rs`, do rustnf (https://github.com/Admnwk/rustnf, MPL-2.0).
Espelho em TypeScript no HubB2C (`src/lib/nfe/ie.ts`): mudou um, mude o outro.
"""
from __future__ import annotations

import re

_P92 = (9, 8, 7, 6, 5, 4, 3, 2)
_P13 = (4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_TAMANHOS = {"AC": (13,), "DF": (13,), "MG": (13,), "BA": (8, 9), "MT": (11,), "TO": (9, 11), "PE": (9, 14),
             "PR": (10,), "RS": (10,), "RJ": (8,), "RN": (9, 10), "RO": (14,), "SP": (12,)}
UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())


def _soma(d, pesos) -> int:
    return sum(a * b for a, b in zip(d, pesos))


def _m11(s: int) -> int:
    r = s % 11
    return 0 if r in (0, 1) else 11 - r


def _resto_10_11(s: int) -> int:
    """11 - (soma mod 11); 10 ou 11 perde 10."""
    v = 11 - s % 11
    return v - 10 if v > 9 else v


def _confere(uf: str, d: list[int]) -> bool:
    n = len(d)
    dois = d[0] * 10 + d[1]
    if uf in ("AC", "DF"):
        if uf == "AC" and dois != 1:
            return False
        return d[11] == _m11(_soma(d[:11], _P13)) and d[12] == _m11(_soma(d[:12], (5,) + _P13))
    if uf == "AL":
        return dois == 24 and d[2] in (0, 3, 5, 7, 8) and d[8] == (_soma(d[:8], _P92) * 10 % 11) % 10
    if uf == "AP":
        if dois != 3:
            return False
        base = int("".join(map(str, d[:8])))
        p, dd = (5, 0) if 3_000_001 <= base <= 3_017_000 else (9, 1) if 3_017_001 <= base <= 3_019_022 else (0, 0)
        v = 11 - (p + _soma(d[:8], _P92)) % 11
        return d[8] == (0 if v == 10 else dd if v == 11 else v)
    if uf == "AM":
        s = _soma(d[:8], _P92)
        return d[8] == (11 - s if s < 11 else _m11(s))
    if uf == "BA":
        corpo = n - 2
        m = 11 if (d[0] if n == 8 else d[1]) in (6, 7, 9) else 10

        def calc(s):
            r = s % m
            return 0 if r == 0 or (m == 11 and r == 1) else m - r

        v2 = calc(_soma(d[:corpo], range(corpo + 1, 1, -1)))
        v1 = calc(_soma(d[:corpo] + [v2], range(corpo + 2, 1, -1)))
        return d[corpo] == v1 and d[corpo + 1] == v2
    if uf == "GO":
        if dois not in (10, 11) and not 20 <= dois <= 29:
            return False
        base = int("".join(map(str, d[:8])))
        s = _soma(d[:8], _P92)
        if s % 11 == 1 and base == 11_094_402:
            return d[8] <= 1
        if s % 11 == 1 and 10_103_105 <= base <= 10_119_997:
            return d[8] == 1
        return d[8] == _m11(s)
    if uf in ("MA", "MS", "PA"):
        ok = {"MA": dois == 12, "MS": dois in (28, 50), "PA": dois == 15 or 75 <= dois <= 79}[uf]
        return ok and d[8] == _m11(_soma(d[:8], _P92))
    if uf == "RR":
        return dois == 24 and d[8] == _soma(d[:8], range(1, 9)) % 9
    if uf in ("CE", "ES", "PB", "PI", "SC", "SE"):
        return d[8] == _m11(_soma(d[:8], _P92))
    if uf == "MG":
        w = d[:3] + [0] + d[3:11]
        s = sum(sum(divmod(x * (1 if i % 2 == 0 else 2), 10)) for i, x in enumerate(w))
        return d[11] == (10 - s % 10) % 10 and d[12] == _m11(_soma(d[:12], (3, 2, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2)))
    if uf == "MT":
        return d[10] == _m11(_soma(d[:10], (3, 2, 9, 8, 7, 6, 5, 4, 3, 2)))
    if uf == "PR":
        return (d[8] == _m11(_soma(d[:8], (3, 2, 7, 6, 5, 4, 3, 2)))
                and d[9] == _m11(_soma(d[:9], (4, 3, 2, 7, 6, 5, 4, 3, 2))))
    if uf == "PE":
        if n == 9:
            return d[7] == _m11(_soma(d[:7], (8, 7, 6, 5, 4, 3, 2))) and d[8] == _m11(_soma(d[:8], _P92))
        return d[13] == _resto_10_11(_soma(d[:13], (5, 4, 3, 2, 1, 9, 8, 7, 6, 5, 4, 3, 2)))
    if uf == "RJ":
        return d[7] == _m11(_soma(d[:7], (2, 7, 6, 5, 4, 3, 2)))
    if uf == "RN":
        return dois == 20 and d[n - 1] == (_soma(d[:n - 1], range(n, 1, -1)) * 10 % 11) % 10
    if uf == "RS":
        return d[9] == _m11(_soma(d[:9], (2, 9, 8, 7, 6, 5, 4, 3, 2)))
    if uf == "RO":
        return d[13] == _resto_10_11(_soma(d[:13], (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)))
    if uf == "SP":
        return (d[8] == _soma(d[:8], (1, 3, 4, 5, 6, 7, 8, 10)) % 11 % 10
                and d[11] == _soma(d[:11], (3, 2, 10, 9, 8, 7, 6, 5, 4, 3, 2)) % 11 % 10)
    if uf == "TO":
        if n == 9:
            return d[8] == _m11(_soma(d[:8], _P92))
        return d[2] * 10 + d[3] in (1, 2, 3, 99) and d[10] == _m11(_soma(d[:2] + d[4:10], _P92))
    return False


def ie_valida(ie: str, uf: str) -> bool:
    """A IE vale para a UF? Aceita ISENTO (se cabe na operação é outra regra)."""
    uf = (uf or "").strip().upper()
    if uf not in UFS:
        return False
    limpa = re.sub(r"[\s./-]", "", ie or "").upper()
    if limpa == "ISENTO":
        return True
    if uf == "SP" and limpa.startswith("P"):              # produtor rural
        resto = limpa[1:]
        if not re.fullmatch(r"[0-9]{12}", resto):
            return False
        d = [int(c) for c in resto]
        return d[8] == _soma(d[:8], (1, 3, 4, 5, 6, 7, 8, 10)) % 11 % 10
    if not re.fullmatch(r"[0-9]+", limpa):
        return False
    if uf == "SP" and len(limpa) == 12 and limpa.startswith("0"):   # produtor rural digitado sem o P (como vai no XML)
        return ie_valida("P" + limpa, uf)
    significativa = limpa.lstrip("0")
    if not significativa:
        return False
    # O tamanho se completa com zeros à esquerda: vale se algum tamanho da UF confere.
    return any(len(significativa) <= t and _confere(uf, [int(c) for c in significativa.zfill(t)])
               for t in _TAMANHOS.get(uf, (9,)))
