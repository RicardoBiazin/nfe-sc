"""Chave de acesso, montagem do XML, assinatura, XSD e DANFE."""
import datetime as dt
from decimal import Decimal

import pytest
from lxml import etree

from nfe_sc import assinatura, chave, validacao, xml_nfe
from nfe_sc.config import NS_NFE
from nfe_sc.modelos import Pagamento
from nfe_sc.regras import cfop_devolucao, cfop_sugerido, dados_devolucao, validar_nota

from .conftest import CNPJ, CPF
from .helpers import camiseta, destinatario_pf, prot_nfe, venda_pf_pr

N = {"n": NS_NFE}
AGORA = dt.datetime(2026, 12, 14, 10, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))


def test_chave_de_acesso_e_digito_verificador():
    c = chave.montar_chave("42", "2612", CNPJ, "55", 1, 25, "1", "12345678")
    assert len(c) == 44 and c.startswith("422612" + CNPJ + "55001000000025" + "1" + "12345678")
    assert chave.chave_valida(c)
    assert not chave.chave_valida(c[:-1] + str((int(c[-1]) + 1) % 10))
    # exemplo do manual: DV módulo 11 com pesos 2 a 9 da direita para a esquerda
    assert chave.dv_modulo11("4135080600000000000155550010000000015000000015"[:43]) in range(10)
    assert chave.novo_c_nf(5) != "00000005" and len(chave.novo_c_nf(5)) == 8


def test_documentos():
    assert chave.cnpj_valido(CNPJ) and not chave.cnpj_valido("11222333000182")
    assert chave.cpf_valido(CPF) and not chave.cpf_valido("12345678900")
    assert not chave.cpf_valido("11111111111")


def test_monta_nfe_valida_no_xsd_e_assina(empresa, certificado):
    nfe, c, c_nf = xml_nfe.montar_nfe(empresa, venda_pf_pr(), 25, "2", c_nf="87654321", agora=AGORA)
    assert chave.chave_valida(c) and c.endswith(c[-1]) and c[25:34] == "000000025"
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)                       # XSD oficial 4.00
    assert assinatura.verificar(nfe).serial_number == certificado.cert.serial_number
    inf = nfe.find("n:infNFe", N)
    ide = inf.find("n:ide", N)
    assert ide.findtext("n:idDest", namespaces=N) == "2"      # interestadual
    assert ide.findtext("n:indFinal", namespaces=N) == "1"
    assert ide.findtext("n:indPres", namespaces=N) == "2"      # pela internet
    assert ide.findtext("n:indIntermed", namespaces=N) == "0"  # sem marketplace
    assert ide.findtext("n:tpAmb", namespaces=N) == "2"
    assert inf.findtext("n:dest/n:indIEDest", namespaces=N) == "9"
    assert inf.findtext("n:dest/n:CPF", namespaces=N) == CPF
    # homologação: textos obrigatórios do ambiente de testes
    assert inf.findtext("n:dest/n:xNome", namespaces=N).startswith("NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO")
    assert inf.find("n:det[@nItem='1']/n:prod/n:xProd", N).text.startswith("NOTA FISCAL EMITIDA EM AMBIENTE")
    assert inf.findtext("n:det/n:imposto/n:ICMS/n:ICMSSN102/n:CSOSN", namespaces=N) == "102"
    assert inf.findtext("n:total/n:ICMSTot/n:vNF", namespaces=N) == "119.80"
    assert inf.findtext("n:pag/n:detPag/n:tPag", namespaces=N) == "17"
    assert "SIMPLES NACIONAL" in inf.findtext("n:infAdic/n:infCpl", namespaces=N)


def test_producao_usa_nome_real(empresa, certificado):
    nfe, *_ = xml_nfe.montar_nfe(empresa, venda_pf_pr(), 1, "1", agora=AGORA)
    inf = nfe.find("n:infNFe", N)
    assert inf.findtext("n:dest/n:xNome", namespaces=N) == "FULANO DE TAL (FICTICIO)"
    assert inf.findtext("n:det/n:prod/n:xProd", namespaces=N) == "Camiseta de malha de algodao"


def test_adulterar_depois_de_assinar_quebra_a_assinatura(empresa, certificado):
    nfe, *_ = xml_nfe.montar_nfe(empresa, venda_pf_pr(), 1, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    nfe.find(".//n:vNF", N).text = "1.00"
    with pytest.raises(assinatura.AssinaturaInvalida):
        assinatura.verificar(nfe)


def test_marketplace_csosn101_pagamentos_e_frete(empresa, certificado):
    dados = venda_pf_pr(
        itens=[camiseta(csosn="101", p_cred_sn=Decimal("1.25")), camiseta(
            codigo="CAM-002", descricao="Regata", ncm="61091000", valor_unit=Decimal("30.005"),
            quantidade=Decimal("1.5"), desconto=Decimal("1.00"))],
        pagamentos=[Pagamento("03", Decimal("100.00")), Pagamento("17", Decimal("70.00"))],
        ind_intermed="1", intermediador_cnpj="11444777000161", intermediador_id="LOJA-123",
        info_complementar="Pedido 987 do marketplace.")
    nfe, c, _ = xml_nfe.montar_nfe(empresa, dados, 7, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    inf = nfe.find("n:infNFe", N)
    assert inf.findtext("n:ide/n:indIntermed", namespaces=N) == "1"
    assert inf.findtext("n:infIntermed/n:CNPJ", namespaces=N) == "11444777000161"
    assert inf.findtext("n:det[1]/n:imposto/n:ICMS/n:ICMSSN101/n:vCredICMSSN", namespaces=N) == "1.50"
    assert [d.findtext("n:tPag", namespaces=N) for d in inf.findall("n:pag/n:detPag", N)] == ["03", "17"]
    assert inf.findtext("n:pag/n:detPag/n:card/n:tpIntegra", namespaces=N) == "2"
    assert "CREDITO DE ICMS NO VALOR DE R$ 1.50" in inf.findtext("n:infAdic/n:infCpl", namespaces=N)
    assert "Pedido 987" in inf.findtext("n:infAdic/n:infCpl", namespaces=N)
    # 1,5 x 30,005 = 45,0075 -> 45,01; o total fecha com o desconto
    assert inf.findtext("n:det[2]/n:prod/n:vProd", namespaces=N) == "45.01"
    assert inf.findtext("n:total/n:ICMSTot/n:vNF", namespaces=N) == "163.81"
    assert inf.findtext("n:total/n:ICMSTot/n:vDesc", namespaces=N) == "1.00"


def test_destinatario_pj_contribuinte_e_venda_interna(empresa, certificado):
    dest = destinatario_pf(documento="11444777000161", nome="CLIENTE LTDA", ind_ie_dest="1",
                           ie="255111222", c_mun="4205407", municipio="Florianopolis", uf="SC")
    dados = venda_pf_pr(destinatario=dest, itens=[camiseta(cfop="5102")])
    assert validar_nota(empresa, dados) == []
    nfe, *_ = xml_nfe.montar_nfe(empresa, dados, 3, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    inf = nfe.find("n:infNFe", N)
    assert inf.findtext("n:ide/n:idDest", namespaces=N) == "1"
    assert inf.findtext("n:dest/n:CNPJ", namespaces=N) == "11444777000161"
    assert inf.findtext("n:dest/n:IE", namespaces=N) == "255111222"


def test_cfop_sugerido():
    assert cfop_sugerido("revenda", "2", "9") == "6108"
    assert cfop_sugerido("producao", "2", "9") == "6107"
    assert cfop_sugerido("revenda", "2", "1") == "6102"
    assert cfop_sugerido("revenda", "1", "9") == "5102"
    assert cfop_sugerido("producao", "1", "1") == "5101"


def test_regras_apontam_erros(empresa):
    ok = venda_pf_pr()
    assert validar_nota(empresa, ok) == []
    ruim = venda_pf_pr(
        destinatario=destinatario_pf(documento="12345678900", cep="123", c_mun="4205407", ie="123"),
        itens=[camiseta(ncm="610", cfop="5102"), camiseta(codigo="X", quantidade=Decimal("0"))],
        pagamentos=[Pagamento("17", Decimal("10"))])
    texto = "\n".join(validar_nota(empresa, ruim))
    for trecho in ("CPF do destinatário inválido", "CEP do destinatário", "não é da UF informada",
                   "não informa inscrição estadual", "NCM precisa ter 8 dígitos", "não combina com a operação",
                   "quantidade deve ser maior", "pagamentos"):
        assert trecho in texto, trecho
    vazia = type(empresa)(cnpj="123", crt="3")
    assert any("inscrição estadual" in e for e in validar_nota(vazia, ok))
    assert any("Simples Nacional" in e for e in validar_nota(vazia, ok))


def test_nfe_proc_e_danfe(empresa, certificado):
    nfe, c, _ = xml_nfe.montar_nfe(empresa, venda_pf_pr(), 25, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    prot = etree.fromstring(prot_nfe(c))
    proc = xml_nfe.nfe_proc(nfe, prot)
    validacao.validar(etree.fromstring(proc))
    from nfe_sc.danfe import gerar_danfe
    pdf = gerar_danfe(proc)
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000


def test_valor_pago_maior_que_o_total_vira_troco(empresa, certificado):
    # produtos 119,80 + frete 10,00 = 129,80; pago 150,00 -> troco 20,20 (vTroco depois dos detPag)
    dados = venda_pf_pr(pagamentos=[Pagamento("01", Decimal("150.00"))])
    dados.itens[0].frete = Decimal("10.00")
    assert validar_nota(empresa, dados) == []
    nfe, *_ = xml_nfe.montar_nfe(empresa, dados, 8, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    pag = nfe.find("n:infNFe/n:pag", N)
    assert pag.findtext("n:detPag/n:vPag", namespaces=N) == "150.00"
    assert pag.findtext("n:vTroco", namespaces=N) == "20.20"
    assert nfe.findtext("n:infNFe/n:total/n:ICMSTot/n:vNF", namespaces=N) == "129.80"
    # valor pago exato: sem troco; valor menor que o total: erro antes de enviar
    exato = venda_pf_pr(pagamentos=[Pagamento("01", Decimal("129.80"))]); exato.itens[0].frete = Decimal("10.00")
    nfe2, *_ = xml_nfe.montar_nfe(empresa, exato, 9, "2", agora=AGORA)
    assert nfe2.find("n:infNFe/n:pag/n:vTroco", N) is None
    menor = venda_pf_pr(pagamentos=[Pagamento("01", Decimal("100.00"))]); menor.itens[0].frete = Decimal("10.00")
    assert any("menor que o da nota" in e for e in validar_nota(empresa, menor))


def test_frete_proprio_exige_transportador_igual_ao_destinatario_ou_remetente(empresa):
    """Rejeição 848 real: 'próprio do destinatário' (4) com uma transportadora de verdade."""
    from nfe_sc.modelos import Transporte
    transp = dict(nome="Transportadora Exemplo", documento="12345678000195")
    ruim = venda_pf_pr(transporte=Transporte(modalidade="4", **transp))
    erros = validar_nota(empresa, ruim)
    assert len(erros) == 1 and "só vale quando o transportador é do destinatário" in erros[0] and "CIF" in erros[0]
    assert any("própria empresa" in e for e in validar_nota(empresa, venda_pf_pr(transporte=Transporte(modalidade="3", **transp))))
    # transportadora de verdade: frete por conta do remetente (0) ou do destinatário (1)
    for m in ("0", "1", "2"):
        assert validar_nota(empresa, venda_pf_pr(transporte=Transporte(modalidade=m, **transp))) == []
    # o próprio destinatário (mesmo CPF) buscando, ou matriz/filial (mesma base de CNPJ) do remetente
    assert validar_nota(empresa, venda_pf_pr(transporte=Transporte(modalidade="4", nome="Fulano", documento=CPF))) == []
    filial = CNPJ[:8] + "000272"
    assert validar_nota(empresa, venda_pf_pr(transporte=Transporte(modalidade="3", nome="Filial", documento=filial))) == []
    assert validar_nota(empresa, venda_pf_pr(transporte=Transporte(modalidade="4"))) == []      # sem transportador informado


def test_cfop_de_devolucao():
    assert [cfop_devolucao(c) for c in ("5102", "5101", "6108", "6107", "6102", "6101", "7102")] == [
        "1202", "1201", "2202", "2201", "2202", "2201", "3202"]
    assert cfop_devolucao("5949") == "" and cfop_devolucao("12") == ""


def test_devolucao_de_venda_entrada_com_referencia(empresa, certificado):
    """Devolução de venda a consumidor: nota de ENTRADA do próprio vendedor, finNFe 4, NFref com a chave da venda,
    CFOP de entrada e 'sem pagamento'. Vale no XSD e a DANFE sai."""
    venda = venda_pf_pr()
    nfe_venda, chave_venda, _ = xml_nfe.montar_nfe(empresa, venda, 25, "2", agora=AGORA)
    dev = dados_devolucao(venda, chave_venda, 25)
    assert validar_nota(empresa, dev) == []
    assert venda.itens[0].cfop == "6108" and venda.finalidade == "1"          # a venda não muda
    nfe, c, _ = xml_nfe.montar_nfe(empresa, dev, 26, "2", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    ide = nfe.find("n:infNFe/n:ide", N)
    assert ide.findtext("n:tpNF", namespaces=N) == "0"
    assert ide.findtext("n:finNFe", namespaces=N) == "4"
    assert ide.findtext("n:NFref/n:refNFe", namespaces=N) == chave_venda
    inf = nfe.find("n:infNFe", N)
    assert inf.findtext("n:det/n:prod/n:CFOP", namespaces=N) == "2202"
    assert inf.findtext("n:det/n:imposto/n:ICMS/n:ICMSSN102/n:CSOSN", namespaces=N) == "102"
    assert inf.findtext("n:pag/n:detPag/n:tPag", namespaces=N) == "90"
    assert inf.findtext("n:total/n:ICMSTot/n:vNF", namespaces=N) == "119.80"
    assert chave_venda in inf.findtext("n:infAdic/n:infCpl", namespaces=N)
    proc = xml_nfe.nfe_proc(nfe, etree.fromstring(prot_nfe(c)))
    from nfe_sc.danfe import gerar_danfe
    assert gerar_danfe(proc).startswith(b"%PDF")


def test_regras_da_devolucao(empresa):
    venda = venda_pf_pr()
    chave_ok = xml_nfe.montar_nfe(empresa, venda, 25, "2", agora=AGORA)[1]
    dev = dados_devolucao(venda, chave_ok)
    sem_ref = dados_devolucao(venda, chave_ok)
    sem_ref.referencias = []
    assert any("chave da nota devolvida" in e for e in validar_nota(empresa, sem_ref))
    ref_ruim = dados_devolucao(venda, chave_ok[:-1] + str((int(chave_ok[-1]) + 1) % 10))
    assert any("Chave referenciada inválida" in e for e in validar_nota(empresa, ref_ruim))
    pago = dados_devolucao(venda, chave_ok)
    pago.pagamentos = [Pagamento(tipo="17", valor=Decimal("119.80"))]
    assert any("Sem pagamento" in e for e in validar_nota(empresa, pago))
    saida = dados_devolucao(venda, chave_ok)
    saida.itens[0].cfop = "6108"                                               # CFOP de saída numa entrada
    assert any("entrada interestadual: 2xxx" in e for e in validar_nota(empresa, saida))
    assert validar_nota(empresa, dev) == []


def test_limpar_texto_so_mexe_no_que_o_leiaute_nao_aceita():
    latin1 = "".join(chr(c) for c in range(0x21, 0x100) if c not in (0x85, 0xA0))        # sem os espaços
    assert xml_nfe.limpar_texto(latin1) == latin1
    assert xml_nfe.limpar_texto("  Rua\n das   Flores ") == "Rua das Flores"
    assert xml_nfe.limpar_texto("Body \u2013 Algoda\u0303o \u201cM\u201d d\u2019\u00e1gua\u2026") == "Body - Algodão \"M\" d'água..."
    assert xml_nfe.limpar_texto("K\u0151v\u00e1ry \U0001f642 2\u20444") == "Kováry 2/4"
    assert xml_nfe.limpar_texto("\U0001f642") == "" and xml_nfe.limpar_texto(None) == ""
    assert xml_nfe._texto("abc def", 4) == "abc"                                # sem o espaço que o corte deixaria
