"""Fluxos do Emissor contra uma SEFAZ simulada (sem rede)."""
import pytest
from lxml import etree

from nfe_sc import assinatura, validacao
from nfe_sc.config import NS_NFE
from nfe_sc.modelos import Pagamento
from nfe_sc.sefaz import ErroSefaz
from nfe_sc.servico import Emissor, ErroValidacao

from .helpers import (SefazFalsa, camiseta, chave_do_envio, envelope, prot_nfe, resposta, ret_envi,
                      venda_pf_pr)

N = {"n": NS_NFE}


def emissor(banco, empresa, certificado, sefaz):
    return Emissor(banco, empresa, certificado, sessao=sefaz, esperar=lambda _s: None)


def autoriza(c_stat="100", motivo="Autorizado o uso da NF-e", lote="104", loteMotivo="Lote processado", dig_val=""):
    def f(interno):
        chave = chave_do_envio(interno)
        return envelope("NFeAutorizacao4", ret_envi(lote, loteMotivo, prot_nfe(chave, c_stat, motivo, dig_val=dig_val)))
    return f


def test_emitir_autorizada_sincrona(banco, empresa, certificado):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza())
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    assert (r.situacao, r.c_stat, r.n_nf) == ("autorizada", "100", 1)
    nota = banco.nota(r.nota_id)
    assert nota["protocolo"] == "342260000000001" and nota["chave"] == r.chave
    proc = etree.fromstring(bytes(nota["proc_xml"]))
    validacao.validar(proc)                                    # nfeProc contra o XSD
    assinatura.verificar(proc.find("n:NFe", N))                # a assinatura segue íntegra
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 2
    # o que foi enviado é um enviNFe síncrono com a NFe assinada, em SOAP 1.2 para a SVRS
    url, corpo = s.chamadas[0]
    assert url == "https://nfe-homologacao.svrs.rs.gov.br/ws/NfeAutorizacao/NFeAutorizacao4.asmx"
    env = next(e for e in etree.fromstring(corpo).iter() if etree.QName(e).localname == "enviNFe")
    assert env.findtext("n:indSinc", namespaces=N) == "1"
    validacao.validar(env)
    assert em.danfe(r.nota_id).startswith(b"%PDF")


def test_rejeicao_nao_consome_numero(banco, empresa, certificado):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza("204", "Rejeicao: Duplicidade de NF-e"))
    s2 = SefazFalsa(); s2.rota("NFeAutorizacao4", autoriza("225", "Rejeicao: Falha no Schema XML"))
    em = emissor(banco, empresa, certificado, s2)
    r = em.emitir(venda_pf_pr())
    assert r.situacao == "rejeitada" and "225" in r.mensagem
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 1     # número devolvido
    # duplicidade (204) NÃO devolve: a SEFAZ pode já ter essa nota
    em = emissor(banco, empresa, certificado, s)
    r2 = em.emitir(venda_pf_pr())
    assert r2.situacao == "indefinida"
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 2


def test_numero_ocupado_539_rejeita_sem_devolver(banco, empresa, certificado):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza("539", "Rejeicao: Duplicidade de NF-e, com diferenca na Chave de Acesso"))
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    assert r.situacao == "rejeitada" and "próximo número" in r.mensagem
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 2     # número ocupado: não volta


def test_rejeicao_do_lote(banco, empresa, certificado):
    s = SefazFalsa()
    s.rota("NFeAutorizacao4", lambda i: envelope("NFeAutorizacao4", ret_envi("203", "Rejeicao: Emissor nao habilitado")))
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    assert r.situacao == "rejeitada" and "credencie" in r.mensagem


def test_denegada(banco, empresa, certificado):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza("302", "Uso Denegado: irregularidade fiscal do destinatario"))
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    assert r.situacao == "denegada"


def test_lote_assincrono_consulta_recibo(banco, empresa, certificado):
    s = SefazFalsa()
    s.rota("NFeAutorizacao4", lambda i: envelope("NFeAutorizacao4", ret_envi("103", "Lote recebido com sucesso", recibo="422000001234567")))
    estado = {"n": 0}

    def recibo(interno):
        estado["n"] += 1
        if estado["n"] == 1:
            return envelope("NFeRetAutorizacao4", f'<retConsReciNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><nRec>422000001234567</nRec><cStat>105</cStat><xMotivo>Lote em processamento</xMotivo><cUF>42</cUF></retConsReciNFe>')
        chave = banco.con.execute("SELECT chave FROM notas").fetchone()[0]
        return envelope("NFeRetAutorizacao4", f'<retConsReciNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><nRec>422000001234567</nRec><cStat>104</cStat><xMotivo>Lote processado</xMotivo><cUF>42</cUF>{prot_nfe(chave)}</retConsReciNFe>')
    s.rota("NFeRetAutorizacao4", recibo)
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    assert r.situacao == "autorizada" and estado["n"] == 2
    assert banco.nota(r.nota_id)["recibo"] == "422000001234567"


def test_sem_comunicacao_fica_indefinida_e_reconsulta_reenvia(banco, empresa, certificado):
    def cai(interno):
        raise ErroSefaz("Sem comunicação com a SEFAZ: timeout")

    class SessaoQueCai(SefazFalsa):
        def post(self, url, data=None, **kw):
            if "NFeAutorizacao4" in url and self.cair:
                import requests
                raise requests.ConnectTimeout("timeout")
            return super().post(url, data=data, **kw)
    s = SessaoQueCai(); s.cair = True
    s.rota("NFeAutorizacao4", autoriza())
    s.rota("NfeConsulta4", lambda i: envelope("NFeConsultaProtocolo4", f'<retConsSitNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>217</cStat><xMotivo>Rejeicao: NF-e nao consta na base de dados da SEFAZ</xMotivo><cUF>42</cUF></retConsSitNFe>'))
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    assert r.situacao == "indefinida"
    chave = r.chave
    s.cair = False
    r2 = em.reconsultar(r.nota_id)                    # 217 -> reenvia a MESMA NF-e
    assert r2.situacao == "autorizada" and r2.chave == chave
    assert banco.nota(r.nota_id)["n_nf"] == 1


def test_reconsulta_encontra_nota_autorizada(banco, empresa, certificado):
    class Cai(SefazFalsa):
        def post(self, url, data=None, **kw):
            if "NFeAutorizacao4" in url:
                import requests
                raise requests.ReadTimeout("demorou")
            return super().post(url, data=data, **kw)
    s = Cai()
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    assert r.situacao == "indefinida"
    s.rota("NfeConsulta4", lambda i: envelope("NFeConsultaProtocolo4", f'<retConsSitNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo><cUF>42</cUF><chNFe>{r.chave}</chNFe>{prot_nfe(r.chave)}</retConsSitNFe>'))
    r2 = em.reconsultar(r.nota_id)
    assert r2.situacao == "autorizada" and banco.nota(r.nota_id)["proc_xml"]


class _SessaoCaiNaConsulta(SefazFalsa):
    """Autoriza normalmente; a consulta por chave não responde."""

    def post(self, url, data=None, **kw):
        if "NfeConsulta4" in url:
            import requests
            raise requests.ReadTimeout("demorou")
        return super().post(url, data=data, **kw)


def test_reconsulta_sem_resposta_nao_rebaixa_nota_autorizada(banco, empresa, certificado):
    s = _SessaoCaiNaConsulta(); s.rota("NFeAutorizacao4", autoriza())
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    with pytest.raises(ErroSefaz, match="continua autorizada"):
        em.reconsultar(r.nota_id)
    nota = banco.nota(r.nota_id)
    assert nota["situacao"] == "autorizada" and nota["protocolo"] == "342260000000001"
    banco.atualizar_nota(r.nota_id, situacao="pendente")         # sem resposta definitiva: segue indefinida
    assert em.reconsultar(r.nota_id).situacao == "indefinida"


def test_nota_de_outro_ambiente_nao_vai_a_sefaz(banco, empresa, certificado):
    """Nota de produção indefinida, empresa de volta à homologação: reconsultar lá devolveria o número."""
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza())
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    banco.atualizar_nota(r.nota_id, ambiente="producao", situacao="indefinida")
    enviadas = len(s.chamadas)
    with pytest.raises(ValueError, match="nota é de produção e a empresa está em homologação"):
        em.reconsultar(r.nota_id)
    assert banco.nota(r.nota_id)["situacao"] == "indefinida"
    banco.atualizar_nota(r.nota_id, situacao="autorizada")
    with pytest.raises(ValueError, match="nota é de produção"):
        em.cancelar(r.nota_id, "Cancelamento de teste: pedido desfeito pelo cliente")
    with pytest.raises(ValueError, match="nota é de produção"):
        em.carta_correcao(r.nota_id, "Corrigir o complemento do endereco para APTO 12")
    assert len(s.chamadas) == enviadas


def _ret_evento(c_stat, motivo, tipo, chave, prot="342260000000099"):
    return envelope("NFeRecepcaoEvento4", f'<retEnvEvento versao="1.00" xmlns="{NS_NFE}"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>91</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo><retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>42</cOrgao><cStat>{c_stat}</cStat><xMotivo>{motivo}</xMotivo><chNFe>{chave}</chNFe><tpEvento>{tipo}</tpEvento><xEvento>Evento</xEvento><nSeqEvento>1</nSeqEvento><dhRegEvento>2026-12-14T11:00:00-03:00</dhRegEvento><nProt>{prot}</nProt></infEvento></retEvento></retEnvEvento>')


def test_cancelar_e_carta_de_correcao(banco, empresa, certificado):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza())
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    enviados = []

    def evento(interno):
        enviados.append(interno)
        tipo = interno.findtext(f".//{{{NS_NFE}}}tpEvento")
        return _ret_evento("135", "Evento registrado e vinculado a NF-e", tipo, r.chave)
    s.rota("recepcaoevento4", evento)

    with pytest.raises(ErroValidacao, match="15 a 255"):
        em.cancelar(r.nota_id, "curto")
    c = em.carta_correcao(r.nota_id, "Corrigir o complemento do endereco do destinatario para APTO 12")
    assert c.c_stat == "135" and banco.nota(r.nota_id)["situacao"] == "autorizada"
    c2 = em.cancelar(r.nota_id, "Cancelamento \u2013 \u201cteste\u201d: pedido desfeito \U0001f642 pelo cliente\u2026")
    assert (c2.situacao, c2.c_stat) == ("cancelada", "135")
    # texto colado do Word ou do celular vai com os sinais que o leiaute aceita
    assert enviados[-1].findtext(f".//{{{NS_NFE}}}xJust") == 'Cancelamento - "teste": pedido desfeito pelo cliente...'
    assert banco.nota(r.nota_id)["situacao"] == "cancelada"
    tipos = [e["tipo"] for e in banco.eventos(r.chave)]
    assert tipos == ["110110", "110111"]
    # eventos enviados: assinados e válidos nos XSD
    for env in enviados:
        assinatura.verificar(env.find("n:evento", N))
    with pytest.raises(ValueError, match="autorizada"):
        em.cancelar(r.nota_id, "Cancelamento repetido sem efeito algum aqui")


def test_inutilizar_faixa(banco, empresa, certificado):
    s = SefazFalsa()
    s.rota("nfeinutilizacao4", lambda i: envelope("NFeInutilizacao4", f'<retInutNFe versao="4.00" xmlns="{NS_NFE}"><infInut><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>102</cStat><xMotivo>Inutilizacao de numero homologado</xMotivo><cUF>42</cUF><ano>26</ano><CNPJ>{empresa.cnpj}</CNPJ><mod>55</mod><serie>1</serie><nNFIni>5</nNFIni><nNFFin>7</nNFFin><dhRecbto>2026-12-14T11:00:00-03:00</dhRecbto><nProt>342260000000100</nProt></infInut></retInutNFe>'))
    em = emissor(banco, empresa, certificado, s)
    assert em.inutilizar(5, 7, "Numeracao pulada por falha no sistema") == ("102", "Inutilizacao de numero homologado")
    assert len(banco.inutilizacoes(empresa.id)) == 1
    with pytest.raises(ErroValidacao):
        em.inutilizar(9, 8, "Numeracao pulada por falha no sistema")


def test_status_do_servico(banco, empresa, certificado):
    s = SefazFalsa()
    s.rota("NfeStatusServico4", lambda i: envelope("NFeStatusServico4", f'<retConsStatServ versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>SVRS</verAplic><cStat>107</cStat><xMotivo>Servico em Operacao</xMotivo><cUF>42</cUF><dhRecbto>2026-12-14T11:00:00-03:00</dhRecbto><tMed>1</tMed></retConsStatServ>'))
    assert emissor(banco, empresa, certificado, s).status() == ("107", "Servico em Operacao")


def test_validacoes_antes_de_enviar(banco, empresa, certificado):
    s = SefazFalsa()
    em = emissor(banco, empresa, certificado, s)
    with pytest.raises(ErroValidacao, match="NCM"):
        em.emitir(venda_pf_pr(itens=[camiseta(ncm="123")]))
    assert s.chamadas == [] and banco.proximo_numero(empresa.id, "homologacao", "1") == 1
    outra = banco.salvar_empresa(type(empresa)(
        cnpj="99888777000100", razao="OUTRA", ie="255000006", logradouro="RUA", numero="1",
        bairro="B", c_mun="4205407", municipio="X", cep="88010000", fone="4833334444",
        email="outra@exemplo.com"))
    with pytest.raises(ErroValidacao, match="certificado é do CNPJ"):
        emissor(banco, outra, certificado, s).emitir(venda_pf_pr())


def test_simular_nao_reserva_numero(banco, empresa, certificado):
    xml = emissor(banco, empresa, certificado, SefazFalsa()).simular(venda_pf_pr())
    assert xml.startswith(b"<?xml") and b"<Signature" in xml
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 1
