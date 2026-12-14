"""Validação dos XMLs contra os XSD oficiais do leiaute 4.00 (pacote de schemas da NF-e)."""
from __future__ import annotations

from functools import lru_cache

from lxml import etree

from .config import NS_NFE, pasta_schemas

# raiz da mensagem -> (pasta, arquivo XSD)
SCHEMAS = {
    "NFe": ("nfe", "nfe_v4.00.xsd"),
    "nfeProc": ("nfe", "procNFe_v4.00.xsd"),
    "enviNFe": ("nfe", "enviNFe_v4.00.xsd"),
    "consStatServ": ("nfe", "consStatServ_v4.00.xsd"),
    "consSitNFe": ("nfe", "consSitNFe_v4.00.xsd"),
    "consReciNFe": ("nfe", "consReciNFe_v4.00.xsd"),
    "inutNFe": ("nfe", "inutNFe_v4.00.xsd"),
    "evento_110111": ("evento_cancel", "envEventoCancNFe_v1.00.xsd"),
    "evento_110110": ("evento_cce", "envCCe_v1.00.xsd"),
    "evento_210210": ("evento_mde", "envConfRecebto_v1.00.xsd"),
    "distDFeInt": ("dist_dfe", "distDFeInt_v1.01.xsd"),
    "resNFe": ("dist_dfe", "resNFe_v1.01.xsd"),
    "retDistDFeInt": ("dist_dfe", "retDistDFeInt_v1.01.xsd"),
}


class ErroSchema(ValueError):
    def __init__(self, erros: list[str]):
        self.erros = erros
        super().__init__("\n".join(erros))


@lru_cache(maxsize=None)
def _schema(pasta: str, arquivo: str) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(pasta_schemas() / pasta / arquivo)))


def _validar(raiz: etree._Element, pasta: str, arquivo: str):
    s = _schema(pasta, arquivo)
    if not s.validate(raiz):
        raise ErroSchema([f"linha {e.line}: {e.message}" for e in s.error_log][:12])


def validar(raiz: etree._Element, chave: str | None = None):
    """Valida pela raiz. Para <envEvento>, `chave` é o tipo do evento (110111 ou 110110)."""
    nome = etree.QName(raiz).localname
    if raiz.tag != f"{{{NS_NFE}}}{nome}":
        raise ErroSchema([f"Elemento {nome} fora do namespace da NF-e."])
    if nome == "envEvento":
        tipo = chave or raiz.findtext(f".//{{{NS_NFE}}}tpEvento")
        _validar(raiz, *SCHEMAS[f"evento_{tipo}"])
        return
    if nome not in SCHEMAS:
        raise ErroSchema([f"Sem schema para {nome}."])
    _validar(raiz, *SCHEMAS[nome])
