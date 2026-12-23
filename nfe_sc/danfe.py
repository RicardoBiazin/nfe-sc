"""DANFE (PDF) a partir do XML autorizado (<nfeProc>), pela biblioteca BrazilFiscalReport (LGPL).

O layout é escolhido pela data de emissão: a partir de 01/12/2026 vale o da NT 2026.010.
Nota cancelada sai com a marca CANCELADA atravessada na página.
"""
from __future__ import annotations

import warnings


def gerar_danfe(proc_xml: bytes, cancelada: bool = False) -> bytes:
    from brazilfiscalreport.danfe import Danfe, DanfeConfig
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        danfe = Danfe(xml=proc_xml.decode("utf-8"), config=DanfeConfig(watermark_cancelled=cancelada))
    pdf = bytes(danfe.output())
    return pdf
