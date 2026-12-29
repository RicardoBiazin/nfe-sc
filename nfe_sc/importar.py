"""Trazer para o programa NF-e emitidas em outro lugar (portal, outro sistema, contador).

A SEFAZ não entrega o XML de uma NF-e ao emitente depois de emitida (a Distribuição DF-e responde
"641 - NF-e indisponível para o emitente"), então só há dois caminhos:

- **importar o XML** (nfeProc, avulso, em .zip ou numa pasta): traz tudo, inclusive DANFE;
- **consultar a chave de acesso** na SEFAZ: confirma a situação (autorizada/cancelada) e lista a nota,
  mas sem XML (para ter o DANFE, importe o XML depois).
"""
from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from lxml import etree

from . import mensagens
from .banco import Banco, Empresa
from .chave import chave_valida, limpar_doc
from .config import NS_NFE
from .modelos import (DadosNota, Destinatario, Item, Pagamento, Transporte, dados_para_json)
from .sefaz import ErroSefaz, filho, texto

AUTORIZADA = ("100", "150")
DENEGADA = ("110", "301", "302", "303")
CANCELADA = ("101", "151", "155")
EVENTO_OK = ("135", "136", "155")
AMBIENTE_POR_TPAMB = {"1": "producao", "2": "homologacao"}


@dataclass
class Resumo:
    importadas: int = 0
    atualizadas: int = 0
    ja_existiam: int = 0
    eventos: int = 0
    ambiente: str = ""                         # ambiente da primeira nota importada (para a tela)
    problemas: list[str] = field(default_factory=list)

    def texto(self) -> str:
        partes = [f"{self.importadas} importada(s)"]
        if self.atualizadas:
            partes.append(f"{self.atualizadas} atualizada(s) com o XML")
        if self.ja_existiam:
            partes.append(f"{self.ja_existiam} já estavam no programa")
        if self.eventos:
            partes.append(f"{self.eventos} evento(s) (cancelamento/correção)")
        if self.problemas:
            partes.append(f"{len(self.problemas)} com problema")
        return ", ".join(partes) + "."


def _q(nome: str) -> str:
    return f"{{{NS_NFE}}}{nome}"


def _t(el, caminho: str) -> str:
    """Texto do elemento em `caminho` (nomes separados por /), ou '' se não existir."""
    if el is None:
        return ""
    x = el.find("/".join(f"{{{NS_NFE}}}{p}" for p in caminho.split("/")))
    return (x.text or "").strip() if x is not None else ""


def _decimal(v: str, padrao: str = "0") -> Decimal:
    return Decimal(v or padrao)


# ---------------------------------------------------------------- NF-e -> dados da tela

def dados_de_nfe(nfe: etree._Element) -> DadosNota:
    """Reconstrói o que foi digitado, para 'Duplicar nota' funcionar em nota importada."""
    inf = nfe.find(_q("infNFe"))
    dest = inf.find(_q("dest"))
    end = dest.find(_q("enderDest")) if dest is not None else None
    destinatario = Destinatario(
        documento=_t(dest, "CNPJ") or _t(dest, "CPF"), nome=_t(dest, "xNome"),
        ind_ie_dest=_t(dest, "indIEDest") or "9", ie=_t(dest, "IE"),
        logradouro=_t(end, "xLgr") if end is not None else "", numero=_t(end, "nro") if end is not None else "",
        complemento=_t(end, "xCpl") if end is not None else "", bairro=_t(end, "xBairro") if end is not None else "",
        c_mun=_t(end, "cMun") if end is not None else "", municipio=_t(end, "xMun") if end is not None else "",
        uf=_t(end, "UF") if end is not None else "", cep=_t(end, "CEP") if end is not None else "",
        fone=_t(end, "fone") if end is not None else "", email=_t(dest, "email"))
    itens = []
    for det in inf.findall(_q("det")):
        prod = det.find(_q("prod"))
        icms = det.find(f"{_q('imposto')}/{_q('ICMS')}")
        grupo = icms[0] if icms is not None and len(icms) else None
        itens.append(Item(
            codigo=_t(prod, "cProd"), descricao=_t(prod, "xProd"), ncm=_t(prod, "NCM"), cfop=_t(prod, "CFOP"),
            quantidade=_decimal(_t(prod, "qCom")), valor_unit=_decimal(_t(prod, "vUnCom")),
            unidade=_t(prod, "uCom") or "UN", origem=_t(grupo, "orig") or "0" if grupo is not None else "0",
            csosn=_t(grupo, "CSOSN") or "102" if grupo is not None else "102", cest=_t(prod, "CEST"),
            ean=_t(prod, "cEAN") or "SEM GTIN", desconto=_decimal(_t(prod, "vDesc")),
            frete=_decimal(_t(prod, "vFrete")), seguro=_decimal(_t(prod, "vSeg")),
            outras=_decimal(_t(prod, "vOutro")),
            p_cred_sn=_decimal(_t(grupo, "pCredSN")) if grupo is not None else Decimal(0)))
    pagamentos = [Pagamento(tipo=_t(p, "tPag") or "99", valor=_decimal(_t(p, "vPag")), descricao=_t(p, "xPag"),
                            tp_integra=_t(p, "card/tpIntegra") or "2")
                  for p in inf.findall(f"{_q('pag')}/{_q('detPag')}")]
    transp = inf.find(_q("transp"))
    transporte = Transporte(modalidade=_t(transp, "modFrete") or "9", nome=_t(transp, "transporta/xNome"),
                            documento=_t(transp, "transporta/CNPJ") or _t(transp, "transporta/CPF"))
    ide = inf.find(_q("ide"))
    return DadosNota(
        destinatario=destinatario, itens=itens, pagamentos=pagamentos, natureza=_t(ide, "natOp"),
        ind_pres=_t(ide, "indPres") or "2", ind_intermed="1" if _t(ide, "indIntermed") == "1" else "0",
        intermediador_cnpj=_t(inf, "infIntermed/CNPJ"), intermediador_id=_t(inf, "infIntermed/idCadIntTran"),
        transporte=transporte, ind_final=_t(ide, "indFinal") or "1")


# ---------------------------------------------------------------- leitura de arquivos

def _eh(raiz, nome: str) -> bool:
    return raiz.tag == _q(nome)


def importar_xml(banco: Banco, empresa: Empresa, xml: bytes, resumo: Resumo | None = None) -> str:
    """Importa um XML (nfeProc ou evento). Devolve 'importada', 'atualizada', 'ja_existia' ou 'evento'.

    ValueError com mensagem para a tela se o arquivo não serve (outro emitente, outro modelo, sem protocolo…).
    """
    resumo = resumo if resumo is not None else Resumo()
    try:
        raiz = etree.fromstring(xml)
    except etree.XMLSyntaxError:
        raise ValueError("não é um XML válido") from None
    if _eh(raiz, "nfeProc"):
        return _importar_nfe_proc(banco, empresa, raiz, resumo)
    if _eh(raiz, "procEventoNFe"):
        return _importar_evento(banco, empresa, raiz.find(_q("evento")), raiz.find(_q("retEvento")),
                                xml, resumo)
    if _eh(raiz, "NFe"):
        raise ValueError("NF-e sem protocolo de autorização (use o arquivo 'nfeProc' / '-procNFe.xml')")
    raise ValueError(f"tipo de documento não reconhecido: {etree.QName(raiz).localname}")


def _importar_nfe_proc(banco: Banco, empresa: Empresa, proc, resumo: Resumo) -> str:
    nfe, prot = proc.find(_q("NFe")), proc.find(_q("protNFe"))
    if nfe is None or prot is None:
        raise ValueError("nfeProc sem NFe ou sem protocolo")
    inf = nfe.find(_q("infNFe"))
    ide = inf.find(_q("ide")) if inf is not None else None
    if ide is None:
        raise ValueError("NF-e incompleta (sem infNFe ou ide)")
    if _t(ide, "mod") != "55":
        raise ValueError(f"modelo {_t(ide, 'mod')} (só NF-e modelo 55)")
    meu = limpar_doc(empresa.cnpj)
    cnpj_emit, cnpj_dest = _t(inf, "emit/CNPJ"), _t(inf, "dest/CNPJ")
    if cnpj_emit == meu:
        origem = "emitida"
    elif cnpj_dest == meu:
        origem = "recebida"
    else:
        raise ValueError(f"NF-e de outro emitente ({cnpj_emit}) e outro destinatário ({cnpj_dest or 'PF'}): "
                         f"não é de {empresa.cnpj}")
    if origem == "emitida":
        contra = (_t(inf, "dest/CNPJ") or _t(inf, "dest/CPF"), _t(inf, "dest/xNome"), _t(inf, "dest/enderDest/UF"))
        dados = dados_para_json(dados_de_nfe(nfe))
    else:                                      # recebida: a contraparte é o emitente (fornecedor)
        contra = (cnpj_emit, _t(inf, "emit/xNome"), _t(inf, "emit/enderEmit/UF"))
        dados = None
    c_stat = _t(prot, "infProt/cStat")
    if c_stat in AUTORIZADA:
        situacao = "autorizada"
    elif c_stat in DENEGADA:
        situacao = "denegada"
    else:
        raise ValueError(f"o protocolo é de rejeição ({c_stat} - {_t(prot, 'infProt/xMotivo')})")
    chave = _t(prot, "infProt/chNFe") or inf.get("Id", "")[3:]
    proc_xml = etree.tostring(proc, xml_declaration=True, encoding="UTF-8")
    nfe_xml = etree.tostring(nfe)
    ambiente = AMBIENTE_POR_TPAMB.get(_t(ide, "tpAmb"), empresa.ambiente)
    resumo.ambiente = resumo.ambiente or ambiente

    existente = banco.nota_por_chave(chave, empresa.id)
    if existente:
        if existente["proc_xml"]:
            resumo.ja_existiam += 1
            return "ja_existia"
        # nota que só tinha a chave consultada: agora tem o XML completo
        banco.atualizar_nota(existente["id"], nfe_xml=nfe_xml, proc_xml=proc_xml, dados_json=dados,
                             dest_doc=contra[0], dest_nome=contra[1], dest_uf=contra[2], origem=origem,
                             mensagem=_t(prot, "infProt/xMotivo"),
                             situacao=existente["situacao"] if existente["situacao"] == "cancelada" else situacao)
        resumo.atualizadas += 1
        return "atualizada"
    banco.inserir_nota(
        empresa_id=empresa.id, ambiente=ambiente, serie=str(int(_t(ide, "serie") or 0)), n_nf=int(_t(ide, "nNF")),
        chave=chave, situacao=situacao, origem=origem, dest_doc=contra[0], dest_nome=contra[1], dest_uf=contra[2],
        v_nf=_t(inf, "total/ICMSTot/vNF") or "0", dh_emissao=_t(ide, "dhEmi"), c_stat=c_stat,
        protocolo=_t(prot, "infProt/nProt"), mensagem=_t(prot, "infProt/xMotivo"),
        nfe_xml=nfe_xml, proc_xml=proc_xml, dados_json=dados)
    resumo.importadas += 1
    return "importada"


def _importar_evento(banco: Banco, empresa: Empresa, evento, ret, xml: bytes, resumo: Resumo) -> str:
    if evento is None or ret is None:
        raise ValueError("evento sem o retorno da SEFAZ (use o arquivo 'procEventoNFe')")
    inf = evento.find(_q("infEvento"))
    chave, tipo = _t(inf, "chNFe"), _t(inf, "tpEvento")
    c_stat = _t(ret, "infEvento/cStat")
    if c_stat not in EVENTO_OK:
        raise ValueError(f"evento não registrado pela SEFAZ ({c_stat})")
    nota = banco.nota_por_chave(chave, empresa.id)
    if not nota:
        raise ValueError("evento de uma NF-e que ainda não está no programa (importe a NF-e antes)")
    if nota["origem"] == "emitida" and _t(inf, "CNPJ") != limpar_doc(empresa.cnpj):
        raise ValueError("evento de outro CNPJ")
    n_seq = int(_t(inf, "nSeqEvento") or 1)
    descr = _t(inf, "detEvento/xJust") or _t(inf, "detEvento/xCorrecao") or _t(inf, "detEvento/descEvento")
    banco.inserir_evento(chave, tipo, n_seq, c_stat, _t(ret, "infEvento/nProt"), descr, xml)
    if tipo == "110111":
        banco.atualizar_nota(nota["id"], situacao="cancelada", c_stat=c_stat, mensagem="Cancelada: " + descr)
    resumo.eventos += 1
    return "evento"


# O que o zipfile levanta com arquivo estragado, com senha ou de compressão desconhecida.
ERROS_ZIP = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError)


def _documentos(caminhos, problemas: list[str]) -> list[tuple[str, bytes]]:
    """(nome, bytes) de cada .xml: arquivos soltos, pastas (recursivo) e .zip. O que não abre vai para `problemas`."""
    saida: list[tuple[str, bytes]] = []
    for c in map(Path, caminhos):
        if not c.exists():
            continue
        if c.is_dir():
            saida += _documentos(sorted(p for p in c.rglob("*") if p.is_file()), problemas)
        elif c.suffix.lower() in (".zip", ".xml"):
            try:
                dados = c.read_bytes()
            except OSError as erro:
                problemas.append(f"{c.name}: não consegui ler ({erro.strerror})")
                continue
            saida += [(c.name, dados)] if c.suffix.lower() == ".xml" else _documentos_zip(c.name, dados, problemas)
    return saida


def _documentos_zip(nome: str, dados: bytes, problemas: list[str], interno: bool = False) -> list[tuple[str, bytes]]:
    """XMLs de um .zip e dos .zip que estiverem dentro dele (um nível)."""
    saida: list[tuple[str, bytes]] = []
    try:
        z = zipfile.ZipFile(io.BytesIO(dados))
    except ERROS_ZIP:
        problemas.append(f"{nome}: não é um .zip válido")
        return saida
    with z:
        for n in z.namelist():
            try:
                if n.lower().endswith(".xml"):
                    saida.append((f"{nome}/{n}", z.read(n)))
                elif n.lower().endswith(".zip") and not interno:
                    saida += _documentos_zip(f"{nome}/{n}", z.read(n), problemas, interno=True)
            except ERROS_ZIP:
                problemas.append(f"{nome}/{n}: não consegui extrair (arquivo estragado ou com senha)")
    return saida


def importar_arquivos(banco: Banco, empresa: Empresa, caminhos) -> Resumo:
    """Importa XMLs, pastas e .zip. As notas entram primeiro; cancelamentos e cartas depois."""
    resumo = Resumo()
    docs = _documentos(caminhos, resumo.problemas)
    if not docs and not resumo.problemas:
        resumo.problemas.append("nenhum arquivo .xml encontrado")
    eventos = []
    for nome, dados in docs:
        if b"procEventoNFe" in dados[:600]:
            eventos.append((nome, dados))
            continue
        try:
            importar_xml(banco, empresa, dados, resumo)
        except (ValueError, ArithmeticError) as erro:
            resumo.problemas.append(f"{nome}: {erro}")
    for nome, dados in eventos:
        try:
            importar_xml(banco, empresa, dados, resumo)
        except ValueError as erro:
            resumo.problemas.append(f"{nome}: {erro}")
    return resumo


# ---------------------------------------------------------------- consulta por chave

def registrar_chaves(banco: Banco, empresa: Empresa, sefaz, texto_chaves: str) -> Resumo:
    """Consulta cada chave na SEFAZ e lista a nota (sem XML) com a situação que ela tem lá."""
    resumo = Resumo()
    tp_amb = "1" if empresa.ambiente == "producao" else "2"
    chaves = []
    for pedaco in texto_chaves.replace(",", "\n").replace(";", "\n").splitlines():
        c = limpar_doc(pedaco)
        if len(c) > 44 and c.startswith("NFE"):          # colado com o prefixo do Id do XML
            c = c[3:]
        if any(ch.isdigit() for ch in c) and c not in chaves:
            chaves.append(c)
    for chave in chaves:
        if not chave_valida(chave):
            resumo.problemas.append(f"{chave}: chave inválida (confira as 44 posições)")
            continue
        if chave[6:20] != limpar_doc(empresa.cnpj) or chave[20:22] != "55":
            resumo.problemas.append(f"{chave}: não é NF-e modelo 55 desta empresa")
            continue
        if banco.nota_por_chave(chave, empresa.id):
            resumo.ja_existiam += 1
            continue
        try:
            ret = sefaz.consultar_chave(mensagens.consulta_chave(tp_amb, chave))
        except ErroSefaz as erro:
            resumo.problemas.append(f"{chave}: {erro}")
            continue
        c, motivo = texto(ret, "cStat"), texto(ret, "xMotivo")
        if c in AUTORIZADA:
            situacao = "autorizada"
        elif c in CANCELADA:
            situacao = "cancelada"
        elif c in DENEGADA:
            situacao = "denegada"
        else:
            resumo.problemas.append(f"{chave}: {c} - {motivo}")
            continue
        prot = filho(ret, "protNFe")
        banco.inserir_nota(
            empresa_id=empresa.id, ambiente=empresa.ambiente, serie=str(int(chave[22:25])),
            n_nf=int(chave[25:34]), chave=chave, situacao=situacao, dest_nome="(sem XML: importe para ver)",
            dh_emissao=texto(prot, "dhRecbto") or None, c_stat=c, protocolo=texto(prot, "nProt"),
            mensagem="Consultada na SEFAZ pela chave. Importe o XML para ter o DANFE.")
        resumo.importadas += 1
        resumo.ambiente = resumo.ambiente or empresa.ambiente
    return resumo
