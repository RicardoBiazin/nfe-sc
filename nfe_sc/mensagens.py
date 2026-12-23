"""Mensagens de serviço da NF-e (consulta, lote, eventos, inutilização) sem a parte SOAP."""
from __future__ import annotations

import datetime as dt

from lxml import etree

from .chave import so_digitos
from .config import COD_UF, NS_NFE, VERSAO_LEIAUTE
from .xml_nfe import limpar_texto

COND_USO_CCE = (
    "A Carta de Correcao e disciplinada pelo paragrafo 1o-A do art. 7o do Convenio S/N, de 15 de "
    "dezembro de 1970 e pode ser utilizada para regularizacao de erro ocorrido na emissao de "
    "documento fiscal, desde que o erro nao esteja relacionado com: I - as variaveis que determinam "
    "o valor do imposto tais como: base de calculo, aliquota, diferenca de preco, quantidade, valor "
    "da operacao ou da prestacao; II - a correcao de dados cadastrais que implique mudanca do "
    "remetente ou do destinatario; III - a data de emissao ou de saida.")


def _q(nome: str) -> str:
    return f"{{{NS_NFE}}}{nome}"


def _el(pai, nome, texto=None, **attrs):
    el = etree.SubElement(pai, _q(nome))
    if texto is not None:
        el.text = str(texto)
    for k, v in attrs.items():
        el.set(k, v)
    return el


def _raiz(nome: str, versao: str = VERSAO_LEIAUTE):
    return etree.Element(_q(nome), nsmap={None: NS_NFE}, versao=versao)


def status_servico(tp_amb: str) -> etree._Element:
    r = _raiz("consStatServ")
    _el(r, "tpAmb", tp_amb); _el(r, "cUF", COD_UF); _el(r, "xServ", "STATUS")
    return r


def envio_lote(nfe: etree._Element, id_lote: int, sincrono: bool = True) -> etree._Element:
    r = _raiz("enviNFe")
    _el(r, "idLote", str(id_lote))
    _el(r, "indSinc", "1" if sincrono else "0")
    r.append(etree.fromstring(etree.tostring(nfe)))
    return r


def consulta_recibo(tp_amb: str, recibo: str) -> etree._Element:
    r = _raiz("consReciNFe")
    _el(r, "tpAmb", tp_amb); _el(r, "nRec", recibo)
    return r


def consulta_chave(tp_amb: str, chave: str) -> etree._Element:
    r = _raiz("consSitNFe")
    _el(r, "tpAmb", tp_amb); _el(r, "xServ", "CONSULTAR"); _el(r, "chNFe", chave)
    return r


def _dh_evento(agora: dt.datetime | None = None) -> str:
    return (agora or dt.datetime.now().astimezone()).isoformat(timespec="seconds")


def evento(tp_amb: str, cnpj: str, chave: str, tipo: str, n_seq: int, descricao: str,
           det: dict[str, str], id_lote: int = 1, agora: dt.datetime | None = None,
           c_orgao: str = COD_UF) -> etree._Element:
    """<envEvento> com um <evento> sem assinatura (assinar 'infEvento' depois)."""
    env = _raiz("envEvento", "1.00")
    _el(env, "idLote", str(id_lote))
    ev = _el(env, "evento", versao="1.00")
    inf = _el(ev, "infEvento", Id=f"ID{tipo}{chave}{n_seq:02d}")
    _el(inf, "cOrgao", c_orgao)
    _el(inf, "tpAmb", tp_amb)
    _el(inf, "CNPJ", so_digitos(cnpj))
    _el(inf, "chNFe", chave)
    _el(inf, "dhEvento", _dh_evento(agora))
    _el(inf, "tpEvento", tipo)
    _el(inf, "nSeqEvento", str(n_seq))
    _el(inf, "verEvento", "1.00")
    d = _el(inf, "detEvento", versao="1.00")
    _el(d, "descEvento", descricao)
    for k, v in det.items():
        _el(d, k, v)
    return env


def cancelamento(tp_amb, cnpj, chave, protocolo, justificativa, n_seq=1, agora=None):
    return evento(tp_amb, cnpj, chave, "110111", n_seq, "Cancelamento",
                  {"nProt": protocolo, "xJust": limpar_texto(justificativa)}, agora=agora)


def carta_correcao(tp_amb, cnpj, chave, correcao, n_seq=1, agora=None):
    return evento(tp_amb, cnpj, chave, "110110", n_seq, "Carta de Correcao",
                  {"xCorrecao": limpar_texto(correcao), "xCondUso": COND_USO_CCE},
                  agora=agora)


def ciencia_da_operacao(tp_amb: str, cnpj_destinatario: str, chave: str, n_seq: int = 1, agora=None):
    """Manifestação do destinatário 210210: dá ciência da NF-e (libera o XML completo para o destinatário)."""
    return evento(tp_amb, cnpj_destinatario, chave, "210210", n_seq, "Ciencia da Operacao", {},
                  agora=agora, c_orgao="91")


def distribuicao_nsu(tp_amb: str, cnpj: str, ult_nsu: int) -> etree._Element:
    r = _raiz("distDFeInt", "1.01")
    _el(r, "tpAmb", tp_amb); _el(r, "cUFAutor", COD_UF); _el(r, "CNPJ", so_digitos(cnpj))
    _el(_el(r, "distNSU"), "ultNSU", f"{ult_nsu:015d}")
    return r


def distribuicao_chave(tp_amb: str, cnpj: str, chave: str) -> etree._Element:
    r = _raiz("distDFeInt", "1.01")
    _el(r, "tpAmb", tp_amb); _el(r, "cUFAutor", COD_UF); _el(r, "CNPJ", so_digitos(cnpj))
    _el(_el(r, "consChNFe"), "chNFe", chave)
    return r


def inutilizacao(tp_amb: str, cnpj: str, serie: int, n_ini: int, n_fin: int, justificativa: str,
                 ano: int | None = None) -> etree._Element:
    ano2 = f"{(ano or dt.date.today().year) % 100:02d}"
    cnpj = so_digitos(cnpj)
    r = _raiz("inutNFe")
    inf = _el(r, "infInut", Id=f"ID{COD_UF}{ano2}{cnpj}55{serie:03d}{n_ini:09d}{n_fin:09d}")
    _el(inf, "tpAmb", tp_amb); _el(inf, "xServ", "INUTILIZAR"); _el(inf, "cUF", COD_UF)
    _el(inf, "ano", ano2); _el(inf, "CNPJ", cnpj); _el(inf, "mod", "55")
    _el(inf, "serie", str(serie)); _el(inf, "nNFIni", str(n_ini)); _el(inf, "nNFFin", str(n_fin))
    _el(inf, "xJust", limpar_texto(justificativa))
    return r


def xml_do_evento(proc: etree._Element) -> bytes:
    """<procEventoNFe> que veio dentro de outra resposta, como arquivo próprio."""
    return etree.tostring(etree.fromstring(etree.tostring(proc, with_tail=False)), xml_declaration=True, encoding="UTF-8")


def proc_evento(evento_el: etree._Element, ret_evento: etree._Element) -> bytes:
    """<procEventoNFe>: evento assinado + retorno da SEFAZ (o que vale como comprovante)."""
    proc = _raiz("procEventoNFe", "1.00")
    proc.append(etree.fromstring(etree.tostring(evento_el)))
    proc.append(etree.fromstring(etree.tostring(ret_evento)))
    return etree.tostring(proc, xml_declaration=True, encoding="UTF-8")
