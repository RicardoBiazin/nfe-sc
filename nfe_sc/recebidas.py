"""Notas RECEBIDAS (compras): Distribuição DF-e do Ambiente Nacional e ciência da operação.

Como funciona (regras da SEFAZ):
- A SEFAZ entrega as NF-e em que o CNPJ é destinatário por NSU, começando por um **resumo** (resNFe);
- o **XML completo** só vem depois que o destinatário dá a **ciência da operação** (evento 210210);
- depois de uma consulta sem novidades (137) ou que já alcançou o último NSU, só é permitido
  consultar de novo **1 hora** depois (senão: 656 "consumo indevido" e bloqueio).

A ciência não é aceite nem recusa da compra: só registra que o destinatário tomou conhecimento da nota.
"""
from __future__ import annotations

import base64
import datetime as dt
import gzip
from dataclasses import dataclass, field

from lxml import etree

from . import assinatura, importar, mensagens, validacao
from .banco import Banco, Empresa
from .config import NS_NFE
from .sefaz import ErroSefaz, filho, texto
from .tabelas import UF_POR_CODIGO

ESPERA = dt.timedelta(hours=1)
SITUACAO_RESUMO = {"1": ("autorizada", "100"), "2": ("denegada", "110"), "3": ("cancelada", "101")}
MAX_LOTES = 30


class ErroEspera(ErroSefaz):
    """A SEFAZ só deixa consultar de novo depois do prazo: nada é enviado."""


@dataclass
class ResumoSync:
    resumos: int = 0
    completas: int = 0
    eventos: int = 0
    ultimo_nsu: int = 0
    problemas: list[str] = field(default_factory=list)

    def texto(self) -> str:
        if not (self.resumos or self.completas or self.eventos):
            return "Nenhuma nota recebida nova."
        partes = []
        if self.resumos:
            partes.append(f"{self.resumos} nota(s) em resumo (para ver o XML, dê a ciência da operação)")
        if self.completas:
            partes.append(f"{self.completas} nota(s) com XML completo")
        if self.eventos:
            partes.append(f"{self.eventos} evento(s) (cancelamento etc.)")
        return ", ".join(partes) + "."


def _q(n: str) -> str:
    return f"{{{NS_NFE}}}{n}"


def _agora() -> dt.datetime:
    return dt.datetime.now().astimezone()


def _tp_amb(empresa: Empresa) -> str:
    return "1" if empresa.ambiente == "producao" else "2"


# ---------------------------------------------------------------- tratamento dos documentos

def _resumo_nfe(banco: Banco, empresa: Empresa, res: etree._Element, r: ResumoSync):
    chave = importar._t(res, "chNFe")
    situacao, c_stat = SITUACAO_RESUMO.get(importar._t(res, "cSitNFe"), ("autorizada", "100"))
    existente = banco.nota_por_chave(chave, empresa.id)
    if existente:
        # nunca rebaixa uma nota que já tem XML; só atualiza a situação (ex.: virou cancelada)
        if existente["situacao"] != situacao and situacao == "cancelada":
            banco.atualizar_nota(existente["id"], situacao="cancelada", c_stat=c_stat)
        return
    banco.inserir_nota(
        empresa_id=empresa.id, ambiente=empresa.ambiente, origem="recebida", serie=str(int(chave[22:25])),
        n_nf=int(chave[25:34]), chave=chave, situacao=situacao,
        dest_doc=importar._t(res, "CNPJ") or importar._t(res, "CPF"), dest_nome=importar._t(res, "xNome"),
        dest_uf=UF_POR_CODIGO.get(chave[:2], ""), v_nf=importar._t(res, "vNF") or "0",
        dh_emissao=importar._t(res, "dhEmi") or None, c_stat=c_stat, protocolo=importar._t(res, "nProt"),
        mensagem="Resumo recebido da SEFAZ. Dê a ciência da operação para baixar o XML e ver o DANFE.")
    r.resumos += 1


def _res_evento(banco: Banco, empresa: Empresa, res: etree._Element, r: ResumoSync):
    chave, tipo = importar._t(res, "chNFe"), importar._t(res, "tpEvento")
    nota = banco.nota_por_chave(chave, empresa.id)
    if not nota:
        return
    n_seq = int(importar._t(res, "nSeqEvento") or 1)
    descr = importar._t(res, "xEvento")
    banco.inserir_evento(chave, tipo, n_seq, "135", importar._t(res, "nProt"), descr, None)
    if tipo == "110111":
        banco.atualizar_nota(nota["id"], situacao="cancelada", c_stat="135", mensagem="Cancelada pelo emitente")
    r.eventos += 1


def processar_documento(banco: Banco, empresa: Empresa, esquema: str, xml: bytes, r: ResumoSync):
    raiz = etree.fromstring(xml)
    if esquema.startswith("resNFe"):
        _resumo_nfe(banco, empresa, raiz, r)
    elif esquema.startswith("procNFe"):
        resultado = importar.importar_xml(banco, empresa, xml)
        if resultado in ("importada", "atualizada"):
            r.completas += 1
    elif esquema.startswith("resEvento"):
        _res_evento(banco, empresa, raiz, r)
    elif esquema.startswith("procEventoNFe"):
        try:
            importar.importar_xml(banco, empresa, xml)
            r.eventos += 1
        except ValueError as erro:
            r.problemas.append(str(erro))


def _documentos(ret: etree._Element):
    for dz in ret.iter(_q("docZip")):
        yield int(dz.get("NSU") or 0), dz.get("schema") or "", gzip.decompress(base64.b64decode(dz.text or ""))


# ---------------------------------------------------------------- sincronização

def sincronizar(banco: Banco, empresa: Empresa, sefaz, agora: dt.datetime | None = None) -> ResumoSync:
    """Baixa as NF-e em que a empresa é destinatária, a partir do último NSU."""
    agora = agora or _agora()
    ult, proxima = banco.estado_nsu(empresa.id, empresa.ambiente)
    if proxima and agora < dt.datetime.fromisoformat(proxima):
        quando = dt.datetime.fromisoformat(proxima).strftime("%H:%M")
        raise ErroEspera(f"A SEFAZ só permite consultar de novo a partir das {quando} (1 hora depois da "
                         "última consulta sem novidades). Isso evita o bloqueio por consumo indevido.")
    r = ResumoSync(ultimo_nsu=ult)
    cnpj, tp = empresa.cnpj, _tp_amb(empresa)
    liberar = None
    for _ in range(MAX_LOTES):
        ret = sefaz.distribuicao(mensagens.distribuicao_nsu(tp, cnpj, ult))
        c = texto(ret, "cStat")
        if c == "656":                                          # consumo indevido: bloqueio de 1 hora
            banco.gravar_nsu(empresa.id, empresa.ambiente, ult, (agora + ESPERA).isoformat(timespec="seconds"))
            raise ErroEspera("A SEFAZ bloqueou novas consultas por 1 hora (consumo indevido). Tente depois.")
        if c == "137":
            liberar = agora + ESPERA
            break
        if c != "138":
            raise ErroSefaz(f"Distribuição DF-e: {c} - {texto(ret, 'xMotivo')}")
        for nsu, esquema, xml in _documentos(ret):
            try:
                processar_documento(banco, empresa, esquema, xml, r)
            except (ValueError, etree.XMLSyntaxError) as erro:
                r.problemas.append(f"NSU {nsu}: {erro}")
        novo, maximo = int(texto(ret, "ultNSU") or ult), int(texto(ret, "maxNSU") or 0)
        ult = max(ult, novo)
        banco.gravar_nsu(empresa.id, empresa.ambiente, ult, None)
        if ult >= maximo:
            liberar = agora + ESPERA
            break
    banco.gravar_nsu(empresa.id, empresa.ambiente, ult, liberar.isoformat(timespec="seconds") if liberar else None)
    r.ultimo_nsu = ult
    return r


# ---------------------------------------------------------------- ciência da operação e XML

def dar_ciencia_e_baixar(banco: Banco, empresa: Empresa, certificado, sefaz, nota_id: int) -> str:
    """Registra a ciência (210210) da NF-e recebida e tenta baixar o XML completo. Devolve a mensagem."""
    nota = banco.nota(nota_id)
    if not nota or nota["origem"] != "recebida":
        raise ValueError("A ciência da operação vale só para nota recebida.")
    if nota["proc_xml"]:
        return "Essa nota já tem o XML completo."
    chave, tp = nota["chave"], _tp_amb(empresa)
    if any(e["tipo"] == "210210" for e in banco.eventos(chave)):     # já registrada: só falta o XML
        return baixar_xml(banco, empresa, sefaz, nota_id)
    env = mensagens.ciencia_da_operacao(tp, empresa.cnpj, chave)
    ev = env.find(_q("evento"))
    assinatura.assinar(ev, "infEvento", certificado)
    try:
        validacao.validar(env, "210210")
    except validacao.ErroSchema as erro:
        raise ValueError("Evento inválido: " + "; ".join(erro.erros)) from None
    ret = sefaz.evento_nacional(env)
    inf = filho(filho(ret, "retEvento"), "infEvento")
    c, motivo = texto(inf, "cStat"), texto(inf, "xMotivo")
    if c in ("135", "136", "573"):                              # 573: a ciência já tinha sido registrada
        banco.inserir_evento(chave, "210210", 1, c, texto(inf, "nProt"), "Ciência da operação",
                             mensagens.proc_evento(ev, filho(ret, "retEvento")) if c != "573" else None)
    else:
        raise ErroSefaz(f"A SEFAZ não registrou a ciência: {c or texto(ret, 'cStat')} - "
                        f"{motivo or texto(ret, 'xMotivo')}")
    return baixar_xml(banco, empresa, sefaz, nota_id)


def baixar_xml(banco: Banco, empresa: Empresa, sefaz, nota_id: int) -> str:
    """Pede à Distribuição DF-e o XML completo de uma nota recebida (depois da ciência)."""
    nota = banco.nota(nota_id)
    ret = sefaz.distribuicao(mensagens.distribuicao_chave(_tp_amb(empresa), empresa.cnpj, nota["chave"]))
    c = texto(ret, "cStat")
    if c != "138":
        return (f"Ciência registrada, mas o XML ainda não está disponível ({c} - {texto(ret, 'xMotivo')}). "
                "Use 'Ciência e baixar XML' de novo em alguns minutos.")
    r = ResumoSync()
    for _, esquema, xml in _documentos(ret):
        processar_documento(banco, empresa, esquema, xml, r)
    return "XML completo baixado: já dá para ver o DANFE." if r.completas else \
        "A SEFAZ respondeu, mas sem o XML completo ainda. Tente de novo em alguns minutos."
