"""Emissão, consulta, cancelamento, carta de correção e inutilização da NF-e (modelo 55)."""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from typing import Callable

import requests
from lxml import etree

from . import assinatura, mensagens, regras, validacao, xml_nfe
from .banco import Banco, Empresa
from .certificado import Certificado
from .chave import limpar_doc
from .config import ambiente as obter_ambiente
from .modelos import DadosNota, dados_para_json
from .sefaz import ClienteSefaz, ErroSefaz, filho, sessao_mtls, texto

# Códigos de autorização / denegação / duplicidade (Manual de Orientação do Contribuinte)
AUTORIZADA = ("100", "150")
DENEGADA = ("110", "301", "302", "303")
DUPLICIDADE = ("204",)
# 539: o número já é de OUTRA NF-e (chave diferente): rejeita e NÃO devolve o número (está ocupado).
NUMERO_OCUPADO = "539"
# 206: o número foi inutilizado. Também não volta: devolvido, a próxima emissão pegaria o mesmo e seria rejeitada igual.
NUMERO_INUTILIZADO = "206"
# 573: esse evento (tipo e sequência) já está na SEFAZ, em geral porque a resposta anterior se perdeu.
EVENTO_DUPLICADO = "573"
MAX_CARTAS = 20                 # a SEFAZ aceita até 20 cartas de correção por NF-e
CANCELAMENTO_OK = ("135", "155")
CCE_OK = ("135", "136")

DICAS = {
    "203": "A empresa não está habilitada a emitir NF-e: credencie o CNPJ/IE na SEFAZ-SC.",
    "213": "O CNPJ do certificado digital não é o da empresa emitente.",
    "280": "Certificado digital inválido para a SEFAZ (precisa ser A1 ICP-Brasil).",
    "281": "Certificado digital vencido.",
    "848": "Transporte 'próprio' (3 ou 4) exige que o transportador seja o próprio remetente/destinatário. Para "
           "transportadora use frete por conta do remetente (CIF) ou do destinatário (FOB).",
    "206": "Esse número foi inutilizado. O programa já passou para o próximo: emita de novo.",
    "209": "A inscrição estadual (IE) da empresa não confere com o cadastro da SEFAZ.",
    "539": "O número já foi usado por outra NF-e (chave diferente), por exemplo emitida em outro sistema. "
           "Ajuste o próximo número em Configurar empresa e emita de novo.",
}


class ErroValidacao(Exception):
    def __init__(self, erros: list[str]):
        self.erros = erros
        super().__init__("\n".join(erros))


@dataclass
class Resultado:
    nota_id: int
    situacao: str
    chave: str = ""
    n_nf: int = 0
    protocolo: str = ""
    c_stat: str = ""
    mensagem: str = ""


def _protocolo_cobre(prot, nfe) -> bool:
    """O protocolo é DESTA NF-e? O chNFe é a chave dela e o digVal é o mesmo DigestValue da assinatura. O que um dos
    lados não traz não tem como comparar."""
    chave = texto(prot, "chNFe")
    if chave and chave != (nfe.find("{*}infNFe").get("Id") or "")[3:]:
        return False
    da_sefaz, da_nota = texto(prot, "digVal"), texto(nfe, "DigestValue")
    return not da_sefaz or not da_nota or da_sefaz == da_nota


def _msg(c_stat: str, motivo: str) -> str:
    dica = DICAS.get(c_stat, "")
    return f"{c_stat} - {motivo}" + (f" ({dica})" if dica else "")


class Emissor:
    def __init__(self, banco: Banco, empresa: Empresa, certificado: Certificado,
                 sessao: requests.Session | None = None, esperar: Callable[[float], None] = time.sleep):
        self.banco = banco
        self.empresa = empresa
        self.cert = certificado
        self.amb = obter_ambiente(empresa.ambiente)
        self._sessao = sessao
        self._esperar = esperar

    @property
    def sefaz(self) -> ClienteSefaz:
        if self._sessao is None:
            self._sessao = sessao_mtls(self.cert)
        return ClienteSefaz(self._sessao, self.amb)

    # ------------------------------------------------------------ montagem
    def preparar(self, dados: DadosNota, n_nf: int, c_nf: str | None = None):
        """Monta, assina e valida no XSD. Devolve (<NFe> assinada, chave)."""
        nfe, chave, _ = xml_nfe.montar_nfe(self.empresa, dados, n_nf, self.amb.tp_amb, c_nf)
        assinatura.assinar(nfe, "infNFe", self.cert)
        try:
            validacao.validar(nfe)
        except validacao.ErroSchema as erro:
            raise ErroValidacao(erro.erros) from None
        return nfe, chave

    def _conferir(self, dados: DadosNota):
        erros = regras.validar_nota(self.empresa, dados)
        if erros:
            raise ErroValidacao(erros)
        cnpj_cert = self.cert.cnpj
        if cnpj_cert and cnpj_cert[:8] != limpar_doc(self.empresa.cnpj)[:8]:
            raise ErroValidacao([f"O certificado é do CNPJ {cnpj_cert}, que não é da empresa "
                                 f"{self.empresa.cnpj}."])

    def simular(self, dados: DadosNota) -> bytes:
        """XML assinado e validado, sem reservar número e sem enviar."""
        self._conferir(dados)
        n = self.banco.proximo_numero(self.empresa.id, self.empresa.ambiente, self.empresa.serie)
        nfe, _ = self.preparar(dados, n)
        return etree.tostring(nfe, xml_declaration=True, encoding="UTF-8")

    # ------------------------------------------------------------ serviço
    def status(self) -> tuple[str, str]:
        ret = self.sefaz.status(mensagens.status_servico(self.amb.tp_amb))
        return texto(ret, "cStat"), texto(ret, "xMotivo")

    # ------------------------------------------------------------ emissão
    def emitir(self, dados: DadosNota) -> Resultado:
        e = self.empresa
        self._conferir(dados)
        self.preparar(dados, 1)         # valida sem queimar número em erro de digitação
        n = self.banco.reservar_numero(e.id, e.ambiente, e.serie)
        d = dados.destinatario
        try:
            nfe, chave = self.preparar(dados, n)
            nota_id = self.banco.inserir_nota(
                empresa_id=e.id, ambiente=e.ambiente, serie=e.serie, n_nf=n, chave=chave,
                situacao="pendente", dest_doc=limpar_doc(d.documento), dest_nome=d.nome, dest_uf=d.uf,
                v_nf=str(dados.totais()["vNF"]), dh_emissao=nfe.findtext(".//{*}dhEmi"),
                nfe_xml=etree.tostring(nfe), dados_json=dados_para_json(dados))
        except Exception:           # nada foi enviado: o número volta
            self.banco.devolver_numero(e.id, e.ambiente, e.serie, n)
            raise
        return self._enviar(nota_id, nfe)

    def _enviar(self, nota_id: int, nfe: etree._Element) -> Resultado:
        nota = self.banco.nota(nota_id)
        try:
            ret = self.sefaz.autorizar(mensagens.envio_lote(nfe, nota["n_nf"], sincrono=True))
        except ErroSefaz as erro:
            return self._indefinida(nota_id, str(erro))
        c = texto(ret, "cStat")
        if c in ("103", "105"):
            self.banco.atualizar_nota(nota_id, recibo=texto(ret, "nRec"))
            return self._aguardar_recibo(nota_id, nfe, texto(ret, "nRec"))
        if c == "104":
            return self._tratar_protocolo(nota_id, nfe, filho(ret, "protNFe"))
        return self._recusada(nota_id, c, texto(ret, "xMotivo"))

    def _aguardar_recibo(self, nota_id: int, nfe, recibo: str, tentativas: int = 8) -> Resultado:
        for _ in range(tentativas):
            self._esperar(3)
            try:
                ret = self.sefaz.consultar_recibo(mensagens.consulta_recibo(self.amb.tp_amb, recibo))
            except ErroSefaz as erro:
                return self._indefinida(nota_id, str(erro))
            c = texto(ret, "cStat")
            if c == "104":
                return self._tratar_protocolo(nota_id, nfe, filho(ret, "protNFe"))
            if c not in ("105",):
                return self._recusada(nota_id, c, texto(ret, "xMotivo"))
        return self._indefinida(nota_id, "A SEFAZ ainda está processando o lote. Use 'Reconsultar'.")

    def _tratar_protocolo(self, nota_id: int, nfe, prot) -> Resultado:
        if prot is None:
            return self._indefinida(nota_id, "A SEFAZ respondeu sem protocolo. Use 'Reconsultar'.")
        c, motivo = texto(prot, "cStat"), texto(prot, "xMotivo")
        if c in AUTORIZADA:
            if not _protocolo_cobre(prot, nfe):
                return self._outro_conteudo(nota_id, c)
            proc = xml_nfe.nfe_proc(nfe, prot)
            nota = self.banco.nota(nota_id)
            self.banco.atualizar_nota(
                nota_id, situacao="autorizada", c_stat=c, protocolo=texto(prot, "nProt"),
                mensagem=motivo, proc_xml=proc)
            return Resultado(nota_id, "autorizada", nota["chave"], nota["n_nf"],
                             texto(prot, "nProt"), c, motivo)
        if c in DENEGADA:
            self.banco.atualizar_nota(nota_id, situacao="denegada", c_stat=c, mensagem=_msg(c, motivo),
                                      protocolo=texto(prot, "nProt"))
            nota = self.banco.nota(nota_id)
            return Resultado(nota_id, "denegada", nota["chave"], nota["n_nf"], c_stat=c,
                             mensagem=_msg(c, motivo))
        return self._recusada(nota_id, c, motivo)

    def _outro_conteudo(self, nota_id: int, c_stat: str) -> Resultado:
        """A SEFAZ autorizou esta chave, mas não o XML guardado aqui: ele não vale como nota."""
        msg = ("A SEFAZ tem esta chave autorizada com conteúdo diferente do que está neste programa (o digVal do "
               "protocolo não confere). O XML daqui não vale como nota: pegue o XML autorizado no sistema que a emitiu "
               "e importe.")
        nota = self.banco.nota(nota_id)
        if nota["situacao"] in ("pendente", "indefinida"):
            self.banco.atualizar_nota(nota_id, situacao="indefinida", mensagem=msg)
        return Resultado(nota_id, "indefinida", nota["chave"], nota["n_nf"], c_stat=c_stat, mensagem=msg)

    def _recusada(self, nota_id: int, c: str, motivo: str) -> Resultado:
        """Resposta que não autoriza, no lote ou no protocolo: decide se a nota é rejeitada e se o número volta."""
        if not c:
            return self._indefinida(nota_id, "A SEFAZ respondeu sem código de situação. Use 'Reconsultar'.")
        if c in DUPLICIDADE:
            return self._indefinida(nota_id, _msg(c, motivo) + " Use 'Reconsultar' para conferir.")
        return self._rejeitada(nota_id, c, motivo, devolver=c not in (NUMERO_OCUPADO, NUMERO_INUTILIZADO))

    def _rejeitada(self, nota_id: int, c_stat: str, motivo: str, devolver: bool = True) -> Resultado:
        """Rejeição não consome o número: se ele foi o último reservado, volta o contador (exceto 539 e 206)."""
        nota = self.banco.nota(nota_id)
        msg = _msg(c_stat, motivo)
        self.banco.atualizar_nota(nota_id, situacao="rejeitada", c_stat=c_stat, mensagem=msg)
        if devolver:
            self.banco.devolver_numero(nota["empresa_id"], nota["ambiente"], nota["serie"], nota["n_nf"])
        return Resultado(nota_id, "rejeitada", nota["chave"], nota["n_nf"], c_stat=c_stat, mensagem=msg)

    def _indefinida(self, nota_id: int, motivo: str) -> Resultado:
        self.banco.atualizar_nota(nota_id, situacao="indefinida", mensagem=motivo)
        nota = self.banco.nota(nota_id)
        return Resultado(nota_id, "indefinida", nota["chave"], nota["n_nf"], mensagem=motivo)

    # ------------------------------------------------------------ consulta
    def _conferir_ambiente(self, nota):
        """A nota só existe na SEFAZ do ambiente em que foi emitida: no outro, a consulta diria 'não consta' (217), a
        nota seria reenviada e rejeitada, e o número voltaria com a NF-e talvez autorizada."""
        if nota["ambiente"] != self.empresa.ambiente:
            nomes = {"producao": "produção", "homologacao": "homologação (testes)"}
            da_nota = nomes.get(nota["ambiente"], nota["ambiente"])
            raise ValueError(f"Esta nota é de {da_nota} e a empresa está em "
                             f"{nomes.get(self.empresa.ambiente, self.empresa.ambiente)}. Nada foi enviado. Mude o "
                             f"ambiente para {da_nota} em 'Configurar empresa' e tente de novo.")

    def reconsultar(self, nota_id: int) -> Resultado:
        """Resolve nota pendente/indefinida (ou confere qualquer uma) pela chave de acesso."""
        nota = self.banco.nota(nota_id)
        if not nota or not nota["chave"]:
            raise ValueError("Nota sem chave de acesso.")
        self._conferir_ambiente(nota)
        try:
            ret = self.sefaz.consultar_chave(mensagens.consulta_chave(self.amb.tp_amb, nota["chave"]))
        except ErroSefaz as erro:
            if nota["situacao"] in ("pendente", "indefinida"):
                return self._indefinida(nota_id, str(erro))
            # Nota já resolvida (autorizada, cancelada...): a falha da consulta não muda o que se sabe dela.
            raise ErroSefaz(f"A consulta falhou e a nota continua {nota['situacao']}. Tente de novo mais tarde. {erro}",
                            erro.status, erro.corpo) from None
        c, motivo = texto(ret, "cStat"), texto(ret, "xMotivo")
        self._guardar_eventos(ret, nota["chave"])
        prot = filho(ret, "protNFe")
        if c in AUTORIZADA and prot is not None and nota["nfe_xml"]:
            return self._tratar_protocolo(nota_id, etree.fromstring(bytes(nota["nfe_xml"])), prot)
        if c in ("101", "151", "155"):
            self.banco.atualizar_nota(nota_id, situacao="cancelada", c_stat=c, mensagem=_msg(c, motivo))
            return Resultado(nota_id, "cancelada", nota["chave"], nota["n_nf"], c_stat=c,
                             mensagem=_msg(c, motivo))
        if c in DENEGADA:
            self.banco.atualizar_nota(nota_id, situacao="denegada", c_stat=c, mensagem=_msg(c, motivo))
            return Resultado(nota_id, "denegada", nota["chave"], nota["n_nf"], c_stat=c,
                             mensagem=_msg(c, motivo))
        if c == "217" and nota["situacao"] in ("pendente", "indefinida") and nota["nfe_xml"]:
            # A SEFAZ nunca recebeu: reenvia a MESMA NF-e (mesma chave, mesmo número).
            return self._enviar(nota_id, etree.fromstring(bytes(nota["nfe_xml"])))
        return Resultado(nota_id, nota["situacao"], nota["chave"], nota["n_nf"], c_stat=c,
                         mensagem=_msg(c, motivo))

    # ------------------------------------------------------------ eventos
    def _guardar_eventos(self, ret: etree._Element, chave: str) -> dict[tuple[str, int], etree._Element]:
        """Eventos (procEventoNFe) que a SEFAZ devolve junto da consulta da chave: guarda os que faltam aqui."""
        ns = f"{{{xml_nfe.NS_NFE}}}"
        achados = {}
        ja_tenho = {(e["tipo"], e["n_seq"]) for e in self.banco.eventos(chave)}
        for proc in ret.iter(f"{ns}procEventoNFe"):
            inf, reg = filho(proc.find(f"{ns}evento"), "infEvento"), filho(proc.find(f"{ns}retEvento"), "infEvento")
            tipo, n_seq = texto(inf, "tpEvento"), texto(inf, "nSeqEvento")
            if not tipo or not n_seq.isdigit() or texto(inf, "chNFe") != chave:
                continue
            achados[tipo, int(n_seq)] = inf
            if (tipo, int(n_seq)) not in ja_tenho:
                descr = texto(inf, "xCorrecao") or texto(inf, "xJust") or texto(inf, "descEvento")
                rotulo = {"110110": "Carta de correção: ", "110111": "Cancelamento: "}.get(tipo, "")
                self.banco.inserir_evento(chave, tipo, int(n_seq), texto(reg, "cStat"), texto(reg, "nProt"),
                                          rotulo + descr, mensagens.xml_do_evento(proc))
        return achados

    def _enviar_evento(self, env: etree._Element, tipo: str) -> etree._Element:
        ev = env.find(f"{{{xml_nfe.NS_NFE}}}evento")
        assinatura.assinar(ev, "infEvento", self.cert)
        try:
            validacao.validar(env, tipo)
        except validacao.ErroSchema as erro:
            raise ErroValidacao(erro.erros) from None
        ret = self.sefaz.evento(env)
        return ev, ret

    def cancelar(self, nota_id: int, justificativa: str) -> Resultado:
        nota = self.banco.nota(nota_id)
        if not nota or nota["situacao"] != "autorizada" or not nota["protocolo"]:
            raise ValueError("Só dá para cancelar nota autorizada (com protocolo).")
        self._conferir_ambiente(nota)
        justificativa = xml_nfe.limpar_texto(justificativa)
        if not 15 <= len(justificativa) <= 255:
            raise ErroValidacao(["A justificativa do cancelamento precisa ter de 15 a 255 caracteres."])
        n_seq = self.banco.proximo_seq_evento(nota["chave"], "110111")
        env = mensagens.cancelamento(self.amb.tp_amb, self.empresa.cnpj, nota["chave"],
                                     nota["protocolo"], justificativa, n_seq)
        ev, ret = self._enviar_evento(env, "110111")
        inf = filho(filho(ret, "retEvento"), "infEvento")
        c, motivo = texto(inf, "cStat"), texto(inf, "xMotivo")
        if c in CANCELAMENTO_OK:
            proc = mensagens.proc_evento(ev, filho(ret, "retEvento"))
            self.banco.inserir_evento(nota["chave"], "110111", n_seq, c, texto(inf, "nProt"),
                                      "Cancelamento: " + justificativa, proc)
            self.banco.atualizar_nota(nota_id, situacao="cancelada", c_stat=c,
                                      mensagem="Cancelada: " + justificativa)
            return Resultado(nota_id, "cancelada", nota["chave"], nota["n_nf"], texto(inf, "nProt"), c,
                             motivo)
        if c == EVENTO_DUPLICADO:       # já cancelada lá (a resposta anterior se perdeu): traz a situação de lá
            return self.reconsultar(nota_id)
        return Resultado(nota_id, nota["situacao"], nota["chave"], nota["n_nf"], c_stat=c,
                         mensagem=_msg(c or texto(ret, "cStat"), motivo or texto(ret, "xMotivo")))

    def carta_correcao(self, nota_id: int, correcao: str) -> Resultado:
        nota = self.banco.nota(nota_id)
        if not nota or nota["situacao"] != "autorizada":
            raise ValueError("Só dá para corrigir nota autorizada.")
        self._conferir_ambiente(nota)
        correcao = xml_nfe.limpar_texto(correcao)
        if not 15 <= len(correcao) <= 1000:
            raise ErroValidacao(["O texto da correção precisa ter de 15 a 1000 caracteres."])
        n_seq = self.banco.proximo_seq_evento(nota["chave"], "110110")
        while True:
            if n_seq > MAX_CARTAS:
                raise ErroValidacao([f"Esta nota já tem {MAX_CARTAS} cartas de correção, o máximo que a SEFAZ aceita."])
            env = mensagens.carta_correcao(self.amb.tp_amb, self.empresa.cnpj, nota["chave"], correcao, n_seq)
            ev, ret = self._enviar_evento(env, "110110")
            inf = filho(filho(ret, "retEvento"), "infEvento")
            c, motivo = texto(inf, "cStat"), texto(inf, "xMotivo")
            if c != EVENTO_DUPLICADO:
                break
            # Essa sequência já está na SEFAZ: ou é esta mesma carta (a resposta se perdeu) ou outra, feita noutro lugar.
            la = self._guardar_eventos(self.sefaz.consultar_chave(
                mensagens.consulta_chave(self.amb.tp_amb, nota["chave"])), nota["chave"])
            mesma = la.get(("110110", n_seq))
            if mesma is not None and texto(mesma, "xCorrecao") == correcao:
                return Resultado(nota_id, nota["situacao"], nota["chave"], nota["n_nf"], c_stat=c,
                                 mensagem="A SEFAZ já tinha registrado esta carta de correção na tentativa anterior.")
            n_seq = max(n_seq + 1, self.banco.proximo_seq_evento(nota["chave"], "110110"))
        if c in CCE_OK:
            proc = mensagens.proc_evento(ev, filho(ret, "retEvento"))
            self.banco.inserir_evento(nota["chave"], "110110", n_seq, c, texto(inf, "nProt"),
                                      "Carta de correção: " + correcao, proc)
        return Resultado(nota_id, nota["situacao"], nota["chave"], nota["n_nf"], texto(inf, "nProt"), c,
                         _msg(c or texto(ret, "cStat"), motivo or texto(ret, "xMotivo")))

    def inutilizar(self, n_ini: int, n_fin: int, justificativa: str) -> tuple[str, str]:
        """Inutiliza uma faixa de números da série da empresa. Devolve (cStat, motivo)."""
        e = self.empresa
        justificativa = xml_nfe.limpar_texto(justificativa)
        if not 15 <= len(justificativa) <= 255:
            raise ErroValidacao(["A justificativa da inutilização precisa ter de 15 a 255 caracteres."])
        if not 1 <= n_ini <= n_fin <= 999_999_999:
            raise ErroValidacao(["Faixa de números inválida."])
        inut = mensagens.inutilizacao(self.amb.tp_amb, e.cnpj, int(e.serie), n_ini, n_fin, justificativa)
        assinatura.assinar(inut, "infInut", self.cert)
        try:
            validacao.validar(inut)
        except validacao.ErroSchema as erro:
            raise ErroValidacao(erro.erros) from None
        ret = self.sefaz.inutilizar(inut)
        inf = filho(ret, "infInut")
        c, motivo = texto(inf, "cStat"), texto(inf, "xMotivo")
        self.banco.registrar_inutilizacao(e.id, e.ambiente, e.serie, n_ini, n_fin, justificativa, c,
                                          texto(inf, "nProt"), etree.tostring(ret))
        return c, motivo

    # ------------------------------------------------------------ DANFE
    def danfe(self, nota_id: int) -> bytes:
        from .danfe import gerar_danfe
        nota = self.banco.nota(nota_id)
        if not nota or not nota["proc_xml"]:
            raise ValueError("A nota ainda não tem XML autorizado.")
        return gerar_danfe(bytes(nota["proc_xml"]), cancelada=nota["situacao"] == "cancelada")
