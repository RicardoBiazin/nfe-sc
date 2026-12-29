"""Montagem do XML da NF-e (modelo 55, leiaute 4.00) para o Simples Nacional.

Só o que a venda de mercadoria no Simples precisa: ICMS por CSOSN (101, 102, 103, 300, 400, 500),
PIS/COFINS "outras operações" (CST 49) zerados e sem IPI. Regime normal (CRT 3) não é emitido aqui.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal

from lxml import etree

from . import VERSAO
from .banco import Empresa
from .chave import limpar_doc, montar_chave, novo_c_nf, so_digitos
from .config import COD_UF, NS_NFE, VERSAO_LEIAUTE
from .modelos import ZERO, DadosNota, Item, Pagamento, q2
from .regras import destino, responsavel_tecnico

AVISO_HOMOLOG_DEST = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
AVISO_HOMOLOG_ITEM = "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
TEXTO_SIMPLES = ("DOCUMENTO EMITIDO POR ME OU EPP OPTANTE PELO SIMPLES NACIONAL. "
                 "NAO GERA DIREITO A CREDITO FISCAL DE IPI.")


def _q(nome: str) -> str:
    return f"{{{NS_NFE}}}{nome}"


def E(pai, nome: str, texto=None, **attrs):
    el = etree.SubElement(pai, _q(nome))
    if texto is not None:
        el.text = str(texto)
    for k, v in attrs.items():
        el.set(k, v)
    return el


def d2(v: Decimal) -> str:
    return f"{q2(Decimal(v))}"


def d4(v: Decimal) -> str:
    return f"{Decimal(v).quantize(Decimal('0.0001'))}"


def unitario(v: Decimal) -> str:
    """vUnCom: de 2 a 10 casas decimais, sem zeros sobrando."""
    inteiro, _, frac = f"{Decimal(v):f}".partition(".")
    frac = frac.rstrip("0").ljust(2, "0")[:10]
    return f"{inteiro}.{frac}"


# Sinais comuns em texto colado (Word, celular) que não existem no Latin-1 -> o equivalente aceito.
_TROCAS = ((re.compile("[\u2010-\u2015\u2022\u2212]"), "-"), (re.compile("[\u201c-\u201f]|\u2032\u2032"), '"'),
           (re.compile("[\u2018-\u201b\u2032]"), "'"), (re.compile("\u2044"), "/"), (re.compile("\ufeff"), ""))


def limpar_texto(s: str) -> str:
    """Deixa só o que o leiaute aceita (TString: U+0020 a U+00FF, sem espaço nas pontas) e sem espaço duplicado.

    Travessão, aspas curvas e reticências viram os sinais comuns, a letra com acento de fora do Latin-1 perde o
    acento (\u0151 -> o) e o resto (emoji) sai. Texto que já cabe no leiaute não muda.
    """
    t = unicodedata.normalize("NFC", s or "")
    t = re.sub("[^\x00-\xff]", lambda m: unicodedata.normalize("NFKD", m.group()), t)
    for padrao, troca in _TROCAS:
        t = padrao.sub(troca, t)
    t = re.sub("[^\x20-\xff]", "", " ".join(t.split()))
    return " ".join(t.split())


def _texto(s: str, limite: int) -> str:
    """Texto limpo e cortado no limite (sem o espaço que o corte pode deixar no fim: a SEFAZ rejeita)."""
    return limpar_texto(s)[:limite].strip()


def _opcional(pai, nome: str, s: str, limite: int):
    """Campo opcional: só entra se sobrar texto depois da limpeza (vazio é erro de schema)."""
    t = _texto(s, limite)
    if t:
        E(pai, nome, t)


def _endereco(pai, nome: str, logradouro, numero, complemento, bairro, c_mun, municipio, uf, cep, fone):
    e = E(pai, nome)
    E(e, "xLgr", _texto(logradouro, 60))
    E(e, "nro", _texto(numero, 60))
    _opcional(e, "xCpl", complemento, 60)
    E(e, "xBairro", _texto(bairro, 60))
    E(e, "cMun", c_mun)
    E(e, "xMun", _texto(municipio, 60))
    E(e, "UF", uf)
    E(e, "CEP", so_digitos(cep))
    E(e, "cPais", "1058")
    E(e, "xPais", "BRASIL")
    f = so_digitos(fone)
    if 6 <= len(f) <= 14:
        E(e, "fone", f)
    return e


def _icms(imposto, item: Item):
    icms = E(imposto, "ICMS")
    c = item.csosn
    if c == "101":
        g = E(icms, "ICMSSN101")
        E(g, "orig", item.origem); E(g, "CSOSN", c)
        E(g, "pCredSN", f"{item.p_cred_sn.quantize(Decimal('0.0001'))}")
        E(g, "vCredICMSSN", d2(item.valor_credito_sn))
    elif c in ("102", "103", "300", "400"):
        g = E(icms, "ICMSSN102")
        E(g, "orig", item.origem); E(g, "CSOSN", c)
    elif c == "500":
        g = E(icms, "ICMSSN500")
        E(g, "orig", item.origem); E(g, "CSOSN", c)
    else:
        raise ValueError(f"CSOSN {c} não suportado.")


# NT 2025.002/2026.005: no Simples sem regime regular o item leva CST, classificação e só o grupo gTribSN.
CST_IBSCBS, CLASS_TRIB = "000", "000001"              # tributação integral
INICIO_TRIB_SN = dt.date(2027, 1, 1)                   # LC 214/2025: o Simples entra no IBS e na CBS em 2027


def aliquotas_sn(empresa: Empresa, dados: DadosNota, emissao: dt.datetime) -> tuple[Decimal, Decimal] | None:
    """(pIBSSN, pCBSSN) quando a nota deve levar o grupo do IBS/CBS do Simples; senão None."""
    if empresa.crt != "1" or not empresa.p_ibs_sn.strip() or not empresa.p_cbs_sn.strip():
        return None
    if emissao.date() < INICIO_TRIB_SN:
        return None
    # Devolução de venda anterior a 2027: a nota de origem não tinha o grupo (NT 2026.005, seção 2.4: espelho).
    if dados.finalidade == "4" and any(limpar_doc(r)[2:6] < "2701" for r in dados.referencias):
        return None
    return Decimal(empresa.p_ibs_sn.replace(",", ".")), Decimal(empresa.p_cbs_sn.replace(",", "."))


def _item(inf, n: int, item: Item, homologacao: bool, c_ativ_sn: str, sn: tuple[Decimal, Decimal] | None):
    det = E(inf, "det", nItem=str(n))
    prod = E(det, "prod")
    E(prod, "cProd", _texto(item.codigo, 60))
    gtin = item.ean if item.ean and item.ean != "SEM GTIN" else "SEM GTIN"
    E(prod, "cEAN", gtin)
    E(prod, "xProd", AVISO_HOMOLOG_ITEM if homologacao and n == 1 else _texto(item.descricao, 120))
    E(prod, "NCM", so_digitos(item.ncm))
    if item.cest:
        E(prod, "CEST", so_digitos(item.cest))
        E(prod, "indEscala", "S")
    E(prod, "CFOP", item.cfop)
    E(prod, "uCom", _texto(item.unidade, 6))
    E(prod, "qCom", d4(item.quantidade))
    E(prod, "vUnCom", unitario(item.valor_unit))
    E(prod, "vProd", d2(item.valor_produto))
    E(prod, "cEANTrib", gtin)
    E(prod, "uTrib", _texto(item.unidade, 6))
    E(prod, "qTrib", d4(item.quantidade))
    E(prod, "vUnTrib", unitario(item.valor_unit))
    for tag, valor in (("vFrete", item.frete), ("vSeg", item.seguro), ("vDesc", item.desconto),
                       ("vOutro", item.outras)):
        if valor:
            E(prod, tag, d2(valor))
    E(prod, "indTot", "1")
    if c_ativ_sn:
        E(prod, "cAtivSN", c_ativ_sn)
    imposto = E(det, "imposto")
    _icms(imposto, item)
    pis = E(E(imposto, "PIS"), "PISOutr")
    E(pis, "CST", "49"); E(pis, "vBC", "0.00"); E(pis, "pPIS", "0.0000"); E(pis, "vPIS", "0.00")
    cof = E(E(imposto, "COFINS"), "COFINSOutr")
    E(cof, "CST", "49"); E(cof, "vBC", "0.00"); E(cof, "pCOFINS", "0.0000"); E(cof, "vCOFINS", "0.00")
    if sn:
        ib = E(imposto, "IBSCBS")
        E(ib, "CST", CST_IBSCBS); E(ib, "cClassTrib", CLASS_TRIB)
        trib = E(ib, "gTribSN")
        for grupo, aliquota in (("IBSSN", sn[0]), ("CBSSN", sn[1])):
            g = E(trib, f"g{grupo}")
            E(g, f"p{grupo}", d4(aliquota))
            E(g, f"v{grupo}", d2(item.valor_total * aliquota / 100))
        E(det, "vItem", d2(item.valor_total))


def _pagamentos(inf, dados: DadosNota, v_nf: Decimal):
    pag = E(inf, "pag")
    pago = ZERO
    for p in dados.pagamentos:
        det = E(pag, "detPag")
        if p.tipo != "90":
            E(det, "indPag", "0")
        E(det, "tPag", p.tipo)
        if p.tipo == "99":
            E(det, "xPag", _texto(p.descricao, 60))
        E(det, "vPag", d2(p.valor))
        if p.tipo in ("03", "04"):
            card = E(det, "card")
            E(card, "tpIntegra", p.tp_integra)
        pago += p.valor
    if q2(pago) > v_nf:
        E(pag, "vTroco", d2(pago - v_nf))


def _transporte(inf, dados: DadosNota):
    t = dados.transporte
    transp = E(inf, "transp")
    E(transp, "modFrete", t.modalidade)
    if t.modalidade != "9" and _texto(t.nome, 60):
        tr = E(transp, "transporta")
        doc = limpar_doc(t.documento)
        if len(doc) == 14:
            E(tr, "CNPJ", doc)
        elif len(doc) == 11:
            E(tr, "CPF", doc)
        E(tr, "xNome", _texto(t.nome, 60))
        if so_digitos(t.ie):
            E(tr, "IE", so_digitos(t.ie))
        _opcional(tr, "xEnder", t.endereco, 60)
        _opcional(tr, "xMun", t.municipio, 60)
        if t.uf:
            E(tr, "UF", t.uf)
    if t.modalidade != "9" and t.volumes:
        vol = E(transp, "vol")
        E(vol, "qVol", str(t.volumes))
        _opcional(vol, "esp", t.especie, 60)
        if t.peso_liquido:
            E(vol, "pesoL", f"{t.peso_liquido.quantize(Decimal('0.001'))}")
        if t.peso_bruto:
            E(vol, "pesoB", f"{t.peso_bruto.quantize(Decimal('0.001'))}")


def montar_nfe(empresa: Empresa, dados: DadosNota, n_nf: int, tp_amb: str,
               c_nf: str | None = None, agora: dt.datetime | None = None):
    """Devolve (elemento <NFe> sem assinatura, chave de acesso, cNF)."""
    if empresa.crt not in ("1", "4"):
        raise ValueError("Esta versão emite só para Simples Nacional / MEI (CRT 1 ou 4).")
    homologacao = tp_amb == "2"
    agora = dados.data_emissao or agora or dt.datetime.now().astimezone()
    if agora.tzinfo is None:
        agora = agora.astimezone()
    c_nf = c_nf or novo_c_nf(n_nf)
    serie = int(empresa.serie)
    chave = montar_chave(COD_UF, agora.strftime("%y%m"), limpar_doc(empresa.cnpj), "55", serie, n_nf,
                         "1", c_nf)
    dest = dados.destinatario
    id_dest = destino(empresa, dest)
    totais = dados.totais()

    nfe = etree.Element(_q("NFe"), nsmap={None: NS_NFE})
    inf = E(nfe, "infNFe", versao=VERSAO_LEIAUTE, Id=f"NFe{chave}")

    ide = E(inf, "ide")
    E(ide, "cUF", COD_UF)
    E(ide, "cNF", c_nf)
    E(ide, "natOp", _texto(dados.natureza or empresa.natureza_padrao, 60))
    E(ide, "mod", "55")
    E(ide, "serie", str(serie))
    E(ide, "nNF", str(n_nf))
    E(ide, "dhEmi", agora.isoformat(timespec="seconds"))
    E(ide, "tpNF", dados.tipo_nf)
    E(ide, "idDest", id_dest)
    E(ide, "cMunFG", empresa.c_mun)
    E(ide, "tpImp", "1")
    E(ide, "tpEmis", "1")
    E(ide, "cDV", chave[-1])
    E(ide, "tpAmb", tp_amb)
    E(ide, "finNFe", dados.finalidade)
    E(ide, "indFinal", dados.ind_final)
    E(ide, "indPres", dados.ind_pres)
    if dados.ind_pres in ("2", "3", "4", "9"):
        E(ide, "indIntermed", "1" if dados.ind_intermed == "1" else "0")
    E(ide, "procEmi", "0")
    E(ide, "verProc", f"NFe_SC {VERSAO}")
    for ref in dados.referencias:          # no XSD, NFref vem depois de verProc (e de dhCont/xJust)
        E(E(ide, "NFref"), "refNFe", limpar_doc(ref))

    emit = E(inf, "emit")
    E(emit, "CNPJ", limpar_doc(empresa.cnpj))
    E(emit, "xNome", _texto(empresa.razao, 60))
    _opcional(emit, "xFant", empresa.fantasia, 60)
    _endereco(emit, "enderEmit", empresa.logradouro, empresa.numero, empresa.complemento,
              empresa.bairro, empresa.c_mun, empresa.municipio, empresa.uf, empresa.cep, empresa.fone)
    E(emit, "IE", so_digitos(empresa.ie))
    _opcional(emit, "IM", empresa.im, 15)
    E(emit, "CRT", empresa.crt)

    d = E(inf, "dest")
    doc = limpar_doc(dest.documento)
    E(d, "CNPJ" if len(doc) == 14 else "CPF", doc)
    E(d, "xNome", AVISO_HOMOLOG_DEST if homologacao else _texto(dest.nome, 60))
    _endereco(d, "enderDest", dest.logradouro, dest.numero, dest.complemento, dest.bairro,
              dest.c_mun, dest.municipio, dest.uf, dest.cep, dest.fone)
    E(d, "indIEDest", dest.ind_ie_dest)
    if dest.ind_ie_dest == "1" and so_digitos(dest.ie):
        E(d, "IE", so_digitos(dest.ie))
    _opcional(d, "email", dest.email, 60)

    c_ativ_sn = empresa.c_ativ_sn if empresa.crt == "1" else ""     # o MEI (CRT 4) não informa
    sn = aliquotas_sn(empresa, dados, agora)
    for n, item in enumerate(dados.itens, 1):
        _item(inf, n, item, homologacao, c_ativ_sn, sn)

    bloco_total = E(inf, "total")
    total = E(bloco_total, "ICMSTot")
    for tag in ("vBC", "vICMS", "vICMSDeson", "vFCP", "vBCST", "vST", "vFCPST", "vFCPSTRet"):
        E(total, tag, "0.00")
    E(total, "vProd", d2(totais["vProd"]))
    E(total, "vFrete", d2(totais["vFrete"]))
    E(total, "vSeg", d2(totais["vSeg"]))
    E(total, "vDesc", d2(totais["vDesc"]))
    for tag in ("vII", "vIPI", "vIPIDevol", "vPIS", "vCOFINS"):
        E(total, tag, "0.00")
    E(total, "vOutro", d2(totais["vOutro"]))
    E(total, "vNF", d2(totais["vNF"]))
    if sn:
        ibs_cbs = E(bloco_total, "IBSCBSTot")
        E(ibs_cbs, "vBCIBSCBS", "0.00")                # sem gIBSCBS nos itens: a base é zero
        trib = E(ibs_cbs, "gTribSN")
        for tag, aliquota in (("vIBSSN", sn[0]), ("vCBSSN", sn[1])):
            E(trib, tag, d2(sum((q2(i.valor_total * aliquota / 100) for i in dados.itens), ZERO)))
        E(bloco_total, "vNFTot", d2(totais["vNF"]))    # no Simples o IBS e a CBS vão por dentro do preço

    _transporte(inf, dados)
    _pagamentos(inf, dados, totais["vNF"])

    if dados.ind_pres in ("2", "3", "4", "9") and dados.ind_intermed == "1":
        im = E(inf, "infIntermed")
        E(im, "CNPJ", limpar_doc(dados.intermediador_cnpj))
        E(im, "idCadIntTran", _texto(dados.intermediador_id, 60) or "NAO INFORMADO")

    texto = [TEXTO_SIMPLES]
    if any(i.csosn == "101" for i in dados.itens):
        texto = ["DOCUMENTO EMITIDO POR ME OU EPP OPTANTE PELO SIMPLES NACIONAL. NAO GERA DIREITO A "
                 f"CREDITO FISCAL DE IPI. PERMITE O APROVEITAMENTO DO CREDITO DE ICMS NO VALOR DE "
                 f"R$ {d2(totais['vCredSN'])}, NOS TERMOS DO ART. 23 DA LC 123."]
    if dados.info_complementar.strip():
        texto.append(dados.info_complementar.strip())
    adic = E(inf, "infAdic")
    _opcional(adic, "infAdFisco", dados.info_fisco, 2000)
    E(adic, "infCpl", _texto(" ".join(texto), 5000))

    r = responsavel_tecnico(empresa)         # a SEFAZ rejeita (972) NF-e sem responsável técnico
    rt = E(inf, "infRespTec")
    E(rt, "CNPJ", r["cnpj"])
    E(rt, "xContato", _texto(r["contato"], 60))
    E(rt, "email", _texto(r["email"], 60))
    E(rt, "fone", r["fone"])
    return nfe, chave, c_nf


def nfe_proc(nfe: etree._Element, prot_nfe: etree._Element) -> bytes:
    """<nfeProc>: a NF-e assinada + o protocolo de autorização (o XML que vale como nota)."""
    proc = etree.Element(_q("nfeProc"), nsmap={None: NS_NFE}, versao=VERSAO_LEIAUTE)
    proc.append(etree.fromstring(etree.tostring(nfe)))
    proc.append(etree.fromstring(etree.tostring(prot_nfe)))
    return etree.tostring(proc, xml_declaration=True, encoding="UTF-8")
