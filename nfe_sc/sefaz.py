"""Cliente SOAP 1.2 dos web services da NF-e (SVRS, que atende Santa Catarina) com certificado A1."""
from __future__ import annotations

import requests
from lxml import etree
from requests.adapters import HTTPAdapter

from . import VERSAO
from .certificado import Certificado
from .config import NS_NFE, NS_SOAP, NS_WSDL, SERVICOS, Ambiente, pasta_base

TIMEOUT = (15, 60)   # conexão, leitura


class ErroSefaz(Exception):
    """Falha de comunicação ou resposta inesperada (não é rejeição de negócio: essa vem em cStat)."""

    def __init__(self, mensagem: str, status: int = 0, corpo: str = ""):
        self.status = status
        self.corpo = corpo
        super().__init__(mensagem)


class _AdaptadorMTLS(HTTPAdapter):
    def __init__(self, contexto, **kw):
        self._contexto = contexto
        super().__init__(**kw)

    def init_poolmanager(self, *args, **kw):
        kw["ssl_context"] = self._contexto
        return super().init_poolmanager(*args, **kw)

    def proxy_manager_for(self, *args, **kw):
        kw["ssl_context"] = self._contexto
        return super().proxy_manager_for(*args, **kw)


def contexto_sefaz(cert: Certificado):
    """Contexto TLS com o A1 do cliente e a cadeia ICP-Brasil que assina o servidor da SVRS.

    O servidor da SVRS usa certificado da AC SERPRO SSLv1 (raiz ICP-Brasil v10), que não vem no
    repositório de confiança do Windows/Python: a cadeia vai junto, em recursos/.
    """
    ctx = cert.contexto_ssl()
    ctx.load_verify_locations(cafile=str(pasta_base() / "recursos" / "cadeia_icp_brasil.pem"))
    return ctx


def sessao_mtls(cert: Certificado) -> requests.Session:
    s = requests.Session()
    s.mount("https://", _AdaptadorMTLS(contexto_sefaz(cert)))
    s.headers.update({"User-Agent": f"NFe_SC/{VERSAO}"})
    return s


def texto(el: etree._Element | None, nome: str, padrao: str = "") -> str:
    """Texto do primeiro descendente (ou o próprio) com esse nome local."""
    if el is None:
        return padrao
    for e in el.iter():
        if isinstance(e.tag, str) and etree.QName(e).localname == nome:
            return (e.text or "").strip()
    return padrao


def filho(el: etree._Element | None, nome: str) -> etree._Element | None:
    if el is None:
        return None
    for e in el.iter():
        if isinstance(e.tag, str) and etree.QName(e).localname == nome:
            return e
    return None


class ClienteSefaz:
    def __init__(self, sessao: requests.Session, ambiente: Ambiente):
        self.s = sessao
        self.amb = ambiente

    def url(self, servico: str) -> str:
        return f"{self.amb.base}/{SERVICOS[servico][0]}"

    def _chamar(self, servico: str, corpo: etree._Element, url: str | None = None) -> etree._Element:
        _, wsdl, operacao = SERVICOS[servico]
        envelope = (
            f'<soap12:Envelope xmlns:soap12="{NS_SOAP}"><soap12:Body>'
            f'<nfeDadosMsg xmlns="{NS_WSDL}{wsdl}">'
            f'{etree.tostring(corpo, encoding="unicode")}</nfeDadosMsg></soap12:Body></soap12:Envelope>')
        return self._enviar(url or self.url(servico), envelope, f"{NS_WSDL}{wsdl}/{operacao}")

    def _enviar(self, url: str, envelope: str, acao: str) -> etree._Element:
        try:
            r = self.s.post(url, data=envelope.encode("utf-8"), timeout=TIMEOUT,
                            headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{acao}"'})
        except requests.exceptions.SSLError as erro:
            raise ErroSefaz("A SEFAZ recusou o certificado (precisa ser A1 ICP-Brasil válido): "
                            f"{str(erro)[:200]}") from None
        except requests.RequestException as erro:
            raise ErroSefaz(f"Sem comunicação com a SEFAZ: {erro}") from None
        if r.status_code != 200:
            raise ErroSefaz(f"A SEFAZ respondeu HTTP {r.status_code}.", r.status_code, r.text[:500])
        try:
            raiz = etree.fromstring(r.content)
        except etree.XMLSyntaxError:
            raise ErroSefaz("Resposta da SEFAZ não é XML.", r.status_code, r.text[:500]) from None
        for e in raiz.iter():
            if isinstance(e.tag, str) and etree.QName(e).namespace == NS_NFE:
                return e
        raise ErroSefaz("Resposta da SEFAZ sem retorno do serviço.", r.status_code, r.text[:500])

    def status(self, corpo: etree._Element) -> etree._Element:
        return self._chamar("status", corpo)

    def autorizar(self, envio: etree._Element) -> etree._Element:
        return self._chamar("autorizacao", envio)

    def consultar_recibo(self, corpo: etree._Element) -> etree._Element:
        return self._chamar("retautorizacao", corpo)

    def consultar_chave(self, corpo: etree._Element) -> etree._Element:
        return self._chamar("consulta", corpo)

    def evento(self, corpo: etree._Element) -> etree._Element:
        return self._chamar("evento", corpo)

    def inutilizar(self, corpo: etree._Element) -> etree._Element:
        return self._chamar("inutilizacao", corpo)

    # ---- Ambiente Nacional (notas recebidas e manifestação do destinatário)
    def distribuicao(self, corpo: etree._Element) -> etree._Element:
        """Distribuição DF-e: o envelope usa <nfeDistDFeInteresse> em volta do <nfeDadosMsg>."""
        wsdl = "NFeDistribuicaoDFe"
        envelope = (
            f'<soap12:Envelope xmlns:soap12="{NS_SOAP}"><soap12:Body>'
            f'<nfeDistDFeInteresse xmlns="{NS_WSDL}{wsdl}"><nfeDadosMsg>'
            f'{etree.tostring(corpo, encoding="unicode")}</nfeDadosMsg></nfeDistDFeInteresse>'
            f'</soap12:Body></soap12:Envelope>')
        return self._enviar(self.amb.an_dist, envelope, f"{NS_WSDL}{wsdl}/nfeDistDFeInteresse")

    def evento_nacional(self, corpo: etree._Element) -> etree._Element:
        """Evento que vai ao Ambiente Nacional (cOrgao 91), como a ciência da operação."""
        return self._chamar("evento", corpo, url=self.amb.an_evento)
