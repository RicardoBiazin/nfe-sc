"""Dados de exemplo e uma SEFAZ de mentira (sem rede) para os testes."""
from __future__ import annotations

import re
from decimal import Decimal

import requests
from lxml import etree

from nfe_sc.config import NS_NFE, NS_SOAP, NS_WSDL
from nfe_sc.modelos import DadosNota, Destinatario, Item, Pagamento

from .conftest import CPF


def destinatario_pf(**kw) -> Destinatario:
    base = dict(documento=CPF, nome="FULANO DE TAL (FICTICIO)", ind_ie_dest="9",
                logradouro="AVENIDA DE TESTE", numero="200", bairro="CENTRO", c_mun="4106902",
                municipio="Curitiba", uf="PR", cep="80010000", email="fulano@exemplo.com")
    base.update(kw)
    return Destinatario(**base)


def camiseta(**kw) -> Item:
    base = dict(codigo="CAM-001", descricao="Camiseta de malha de algodao", ncm="61091000",
                cfop="6108", quantidade=Decimal("2"), valor_unit=Decimal("59.90"), unidade="UN",
                csosn="102")
    base.update(kw)
    return Item(**base)


def venda_pf_pr(**kw) -> DadosNota:
    """Venda online de 2 camisetas para pessoa física no Paraná (interestadual, não contribuinte)."""
    base = dict(destinatario=destinatario_pf(), itens=[camiseta()],
                pagamentos=[Pagamento(tipo="17", valor=Decimal("119.80"))])
    base.update(kw)
    return DadosNota(**base)


def resposta(corpo: str, status: int = 200) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = corpo.encode("utf-8")
    return r


def envelope(servico: str, interno: str) -> str:
    return (f'<soap:Envelope xmlns:soap="{NS_SOAP}"><soap:Body>'
            f'<nfeResultMsg xmlns="{NS_WSDL}{servico}">{interno}</nfeResultMsg></soap:Body></soap:Envelope>')


def prot_nfe(chave: str, c_stat: str = "100", motivo: str = "Autorizado o uso da NF-e",
             protocolo: str = "342260000000001", dig_val: str = "") -> str:
    dig = f"<digVal>{dig_val}</digVal>" if dig_val else ""      # o digVal é o da NF-e enviada; só quem testa isso informa
    return (f'<protNFe versao="4.00" xmlns="{NS_NFE}"><infProt><tpAmb>2</tpAmb>'
            f'<verAplic>SVRS202401251654</verAplic><chNFe>{chave}</chNFe>'
            f'<dhRecbto>2026-12-14T10:30:05-03:00</dhRecbto><nProt>{protocolo}</nProt>'
            f'{dig}<cStat>{c_stat}</cStat><xMotivo>{motivo}</xMotivo>'
            f'</infProt></protNFe>')


def ret_envi(c_stat: str, motivo: str, prot: str = "", recibo: str = "") -> str:
    extra = f"<infRec><nRec>{recibo}</nRec><tMed>1</tMed></infRec>" if recibo else ""
    return (f'<retEnviNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>SVRS</verAplic>'
            f'<cStat>{c_stat}</cStat><xMotivo>{motivo}</xMotivo><cUF>42</cUF>'
            f'<dhRecbto>2026-12-14T10:30:05-03:00</dhRecbto>{extra}{prot}</retEnviNFe>')


class SefazFalsa:
    """Responde por trecho do URL; grava as chamadas (url, corpo do SOAP)."""

    def __init__(self):
        self.rotas: list[tuple[re.Pattern, callable]] = []
        self.chamadas: list[tuple[str, bytes]] = []

    def rota(self, padrao: str, funcao):
        self.rotas.append((re.compile(padrao), funcao))

    def post(self, url, data=None, headers=None, timeout=None, **_):
        self.chamadas.append((url, data))
        # como o servidor: a mensagem interna é lida como documento próprio (sem o envelope SOAP)
        m = re.search(rb"<nfeDadosMsg[^>]*>(.*)</nfeDadosMsg>", data, re.S)
        interno = etree.fromstring(m.group(1))
        for padrao, funcao in self.rotas:
            if padrao.search(url):
                resultado = funcao(interno)
                if isinstance(resultado, requests.Response):
                    return resultado
                return resposta(resultado)
        return resposta("erro", 404)


def chave_do_envio(interno: etree._Element) -> str:
    return interno.find(f".//{{{NS_NFE}}}infNFe").get("Id")[3:]
