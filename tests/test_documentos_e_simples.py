"""0.6.0: CNPJ alfanumérico, conferência da IE, digVal do protocolo e campos do Simples Nacional (NT 2026.005).

Alguns casos de chave e de IE vêm dos testes do rustnf (https://github.com/Admnwk/rustnf, MPL-2.0); os de IE são os
exemplos dos roteiros do SINTEGRA. Tudo fictício.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from lxml import etree

from nfe_sc import assinatura, importar, mensagens, validacao, xml_nfe
from nfe_sc.chave import chave_valida, cnpj_valido, cpf_valido, dv_modulo11, limpar_doc, montar_chave
from nfe_sc.ie import ie_valida
from nfe_sc.regras import validar_empresa, validar_nota

from .helpers import SefazFalsa, camiseta, destinatario_pf, venda_pf_pr
from .test_servico import N, autoriza, emissor

CNPJ_ALFA = "12ABC34501DE35"             # exemplo público da Receita para o CNPJ alfanumérico


@pytest.mark.parametrize("chave", [
    "35261011222333000181550010000000421387654326",
    "35261012ABC34501DE35550020000001001635472810",
    "53261111222333000181550019999999991192837461",
])
def test_chaves_validas(chave):
    assert chave_valida(chave)
    assert chave_valida(chave.lower())                    # colada em minúsculas
    assert not chave_valida(chave[:-1] + str((int(chave[-1]) + 1) % 10))


def test_documentos_alfanumericos():
    assert cnpj_valido(CNPJ_ALFA) and cnpj_valido("12.abc.345/01de-35")
    assert not cnpj_valido("12ABC34501DE36") and not cnpj_valido("12ABC34501DEAB")
    assert limpar_doc(" 12.abc.345/01de-35 ") == CNPJ_ALFA
    assert not cpf_valido("123456789AB")
    chave = montar_chave("42", "2612", CNPJ_ALFA, "55", 1, 7, "1", "11223344")
    assert len(chave) == 44 and chave[6:20] == CNPJ_ALFA and int(chave[43]) == dv_modulo11(chave[:43])
    with pytest.raises(ValueError):
        montar_chave("42", "2612", "12ABC34501DEAA", "55", 1, 7, "1", "11223344")


def test_emite_para_cnpj_alfanumerico(banco, empresa, certificado):
    dest = destinatario_pf(documento=CNPJ_ALFA.lower(), nome="LOJA ALFA LTDA")
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza())
    em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr(destinatario=dest))
    assert r.situacao == "autorizada"
    nota = banco.nota(r.nota_id)
    assert nota["dest_doc"] == CNPJ_ALFA
    assert f"<CNPJ>{CNPJ_ALFA}</CNPJ>".encode() in bytes(nota["proc_xml"])


def test_eventos_de_nota_com_chave_alfanumerica_passam_no_xsd(certificado):
    """O XSD oficial dos eventos ainda é só de dígitos; o XML enviado fica com as letras."""
    chave = montar_chave("42", "2612", CNPJ_ALFA, "55", 1, 7, "1", "11223344")
    for env, tipo in ((mensagens.cancelamento("2", CNPJ_ALFA, chave, "342260000000001", "erro na digitacao do pedido"), "110111"),
                      (mensagens.carta_correcao("2", CNPJ_ALFA, chave, "corrige o bairro do destinatario"), "110110"),
                      (mensagens.ciencia_da_operacao("2", CNPJ_ALFA, chave), "210210")):
        assinatura.assinar(env.find("{*}evento"), "infEvento", certificado)
        validacao.validar(env, tipo)
        assert chave in etree.tostring(env).decode()
    inut = mensagens.inutilizacao("2", CNPJ_ALFA, 1, 5, 6, "numeros pulados por falha no sistema", ano=2027)
    assinatura.assinar(inut, "infInut", certificado)
    validacao.validar(inut)


@pytest.mark.parametrize("uf,ie", [
    ("AC", "01.004.823/001-12"), ("AL", "240000048"), ("AP", "030123459"), ("AM", "04.123.456-1"), ("BA", "123456-63"),
    ("BA", "612345-57"), ("BA", "1000003-06"), ("CE", "06000001-5"), ("DF", "07300001001-09"), ("ES", "999999990"),
    ("GO", "10.987.654-7"), ("MA", "120000385"), ("MT", "0013000001-9"), ("MG", "062.307.904/0081"),
    ("PA", "15999999-5"), ("PA", "75000002-3"), ("PB", "06000001-5"), ("PR", "123.45678-50"), ("PE", "0321418-40"),
    ("PE", "18.1.001.0000004-9"), ("PI", "012345679"), ("RJ", "99.999.99-3"), ("RN", "20.040.040-1"),
    ("RN", "20.0.040.040-0"), ("RS", "224/3658792"), ("RO", "0000000062521-3"), ("RR", "24006628-1"),
    ("RR", "24001755-6"), ("RR", "24003429-0"), ("RR", "24001360-3"), ("RR", "24008266-8"), ("RR", "24006153-6"),
    ("RR", "24007356-2"), ("RR", "24005467-4"), ("RR", "24004145-5"), ("RR", "24001340-7"), ("SC", "251.040.852"),
    ("SP", "110.042.490.114"), ("SP", "P-01100424.3/002"), ("SE", "27123456-3"), ("TO", "29 01 022783 6"),
])
def test_ie_dos_roteiros(uf, ie):
    assert ie_valida(ie, uf)
    if not ie.startswith("P"):                 # o fim "/002" do produtor de SP não é verificador
        i = max(k for k, c in enumerate(ie) if c.isdigit())
        assert not ie_valida(ie[:i] + str((int(ie[i]) + 1) % 10) + ie[i + 1:], uf)


def test_ie_casos_especiais():
    assert ie_valida("625213", "RO") and ie_valida("00000000000625213", "RO")     # zeros à esquerda
    assert ie_valida(" isento ", "SP") and ie_valida("011004243002", "SP")        # produtor rural sem o P
    assert not ie_valida("000", "SP") and not ie_valida("", "SC") and not ie_valida("251040852", "XX")


def test_ie_errada_e_recusada_antes_de_enviar(empresa):
    dest = destinatario_pf(documento="11444777000161", ind_ie_dest="1", ie="123456789")
    assert any("rejeição 210" in e for e in validar_nota(empresa, venda_pf_pr(destinatario=dest)))
    errada = type(empresa)(**{**empresa.__dict__, "ie": "255000000"})
    assert any("rejeição 209" in e for e in validar_empresa(errada))


# ------------------------------------------------------------ Simples Nacional (NT 2026.005)

def _empresa(empresa, **kw):
    return type(empresa)(**{**empresa.__dict__, **kw})


def _montar(empresa, dados, quando="2027-03-10T10:00:00-03:00"):
    nfe, *_ = xml_nfe.montar_nfe(empresa, dados, 7, "1", c_nf="12345678", agora=dt.datetime.fromisoformat(quando))
    return nfe


def test_atividade_do_simples_vai_no_item_e_pode_ser_desligada(empresa):
    inf = _montar(empresa, venda_pf_pr()).find("n:infNFe", N)
    assert inf.findtext("n:det/n:prod/n:cAtivSN", namespaces=N) == "01"
    assert inf.find("n:det/n:imposto/n:IBSCBS", N) is None        # sem alíquota, sem o grupo
    for outra in (_empresa(empresa, c_ativ_sn=""), _empresa(empresa, crt="4")):      # MEI não informa
        assert _montar(outra, venda_pf_pr()).find(".//n:cAtivSN", N) is None


def test_ibs_cbs_do_simples_a_partir_de_2027(empresa, certificado):
    e = _empresa(empresa, p_ibs_sn="0,5", p_cbs_sn="1.2")
    dados = venda_pf_pr(itens=[camiseta(), camiseta(codigo="C2", quantidade=Decimal(1), valor_unit=Decimal("33.33"))])
    dados.pagamentos[0].valor = Decimal("153.13")
    nfe = _montar(e, dados)
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    inf = nfe.find("n:infNFe", N)
    trib = "n:det/n:imposto/n:IBSCBS/n:gTribSN/"
    assert inf.findtext(trib + "n:gIBSSN/n:pIBSSN", namespaces=N) == "0.5000"
    assert inf.findtext(trib + "n:gIBSSN/n:vIBSSN", namespaces=N) == "0.60"
    assert inf.findtext(trib + "n:gCBSSN/n:vCBSSN", namespaces=N) == "1.44"
    assert inf.findtext("n:det/n:vItem", namespaces=N) == "119.80"
    assert inf.findtext("n:total/n:IBSCBSTot/n:gTribSN/n:vIBSSN", namespaces=N) == "0.77"      # 0,60 + 0,17
    assert inf.findtext("n:total/n:IBSCBSTot/n:gTribSN/n:vCBSSN", namespaces=N) == "1.84"      # 1,44 + 0,40
    assert inf.findtext("n:total/n:vNFTot", namespaces=N) == "153.13"
    assert _montar(e, dados, "2026-12-31T23:59:00-03:00").find(".//n:IBSCBS", N) is None


def test_aliquotas_do_simples_tem_de_vir_as_duas(empresa):
    assert validar_empresa(_empresa(empresa, p_ibs_sn="0.5", p_cbs_sn="1.2")) == []
    for par in (("0.5", ""), ("abc", "1"), ("0.5", "101"), ("NaN", "1"), ("0.00001", "1")):
        assert any("Simples" in e for e in validar_empresa(_empresa(empresa, p_ibs_sn=par[0], p_cbs_sn=par[1])))


# ------------------------------------------------------------ digVal do protocolo

def test_protocolo_de_outro_conteudo_nao_vira_nota(banco, empresa, certificado):
    """A SEFAZ autorizou a chave, mas o resumo não é o do XML guardado: não monta o nfeProc."""
    s = SefazFalsa(); s.rota("NFeAutorizacao4", autoriza(dig_val="b3V0cm8gY29udGV1ZG8="))
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    nota = banco.nota(r.nota_id)
    assert r.situacao == "indefinida" and "digVal" in r.mensagem
    assert nota["situacao"] == "indefinida" and nota["proc_xml"] is None
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 2


def test_registrar_chave_alfanumerica_colada(banco, empresa, certificado):
    e = banco.salvar_empresa(_empresa(empresa, cnpj=CNPJ_ALFA, id=None))
    resumo = importar.registrar_chaves(banco, e, None, "ISENTO\n123")
    assert any("chave inválida" in p for p in resumo.problemas)
