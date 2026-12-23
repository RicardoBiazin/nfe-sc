"""Notas recebidas: Distribuição DF-e por NSU, regra de 1 hora, ciência da operação e XML."""
import base64
import datetime as dt
import gzip
from decimal import Decimal

import pytest
from lxml import etree

from nfe_sc import assinatura, importar, recebidas, validacao, xml_nfe
from nfe_sc.banco import Empresa
from nfe_sc.config import NS_NFE
from nfe_sc.modelos import DadosNota, Destinatario, Item, Pagamento
from nfe_sc.servico import Emissor

from .conftest import CNPJ
from .helpers import SefazFalsa, envelope, prot_nfe

AGORA = dt.datetime(2026, 12, 14, 10, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
FORNECEDOR = Empresa(cnpj="99888777000100", razao="FORNECEDOR EXEMPLO LTDA", ie="255111222", crt="1",
                     logradouro="RUA DO FORNECEDOR", numero="10", bairro="CENTRO", c_mun="4205407",
                     municipio="Florianopolis", uf="SC", cep="88010000", fone="4833334444",
                     email="f@exemplo.com", serie="1", id=99)


def nota_do_fornecedor(certificado, empresa, n_nf):
    """NF-e que o FORNECEDOR emitiu para a nossa empresa (que é a destinatária)."""
    dest = Destinatario(documento=empresa.cnpj, nome=empresa.razao, ind_ie_dest="1", ie=empresa.ie,
                        logradouro=empresa.logradouro, numero=empresa.numero, bairro=empresa.bairro,
                        c_mun=empresa.c_mun, municipio=empresa.municipio, uf="SC", cep=empresa.cep)
    dados = DadosNota(destinatario=dest, pagamentos=[Pagamento("15", Decimal("500.00"))],
                      itens=[Item(codigo="P1", descricao="Tecido", ncm="52081100", cfop="5102",
                                  quantidade=Decimal("10"), valor_unit=Decimal("50"))])
    nfe, chave, _ = xml_nfe.montar_nfe(FORNECEDOR, dados, n_nf, "1", agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    prot = etree.fromstring(prot_nfe(chave))
    return chave, nfe, xml_nfe.nfe_proc(nfe, prot)


def res_nfe(chave, emitente="99888777000100", situacao="1", valor="500.00"):
    return (f'<resNFe versao="1.01" xmlns="{NS_NFE}"><chNFe>{chave}</chNFe><CNPJ>{emitente}</CNPJ>'
            f'<xNome>FORNECEDOR EXEMPLO LTDA</xNome><IE>255111222</IE><dhEmi>2026-12-14T10:30:00-03:00</dhEmi>'
            f'<tpNF>1</tpNF><vNF>{valor}</vNF><digVal>ZGlnZXN0b2RldGVzdGU=</digVal>'
            f'<dhRecbto>2026-12-14T10:30:05-03:00</dhRecbto><nProt>342260000000001</nProt>'
            f'<cSitNFe>{situacao}</cSitNFe></resNFe>').encode()


def res_evento(chave, tipo="110111"):
    return (f'<resEvento versao="1.01" xmlns="{NS_NFE}"><cOrgao>42</cOrgao><CNPJ>99888777000100</CNPJ>'
            f'<chNFe>{chave}</chNFe><dhEvento>2026-12-14T11:00:00-03:00</dhEvento><tpEvento>{tipo}</tpEvento>'
            f'<nSeqEvento>1</nSeqEvento><xEvento>Cancelamento registrado</xEvento>'
            f'<dhRecbto>2026-12-14T11:00:05-03:00</dhRecbto><nProt>342260000000009</nProt></resEvento>').encode()


def doc_zip(nsu, esquema, xml):
    return (f'<docZip NSU="{nsu:015d}" schema="{esquema}">'
            f'{base64.b64encode(gzip.compress(xml)).decode()}</docZip>')


def ret_dist(c_stat, motivo, ult, maximo, docs=()):
    lote = f"<loteDistDFeInt>{''.join(docs)}</loteDistDFeInt>" if docs else ""
    return envelope("NFeDistribuicaoDFe", (
        f'<retDistDFeInt versao="1.01" xmlns="{NS_NFE}"><tpAmb>1</tpAmb><verAplic>x</verAplic><cStat>{c_stat}</cStat>'
        f'<xMotivo>{motivo}</xMotivo><dhResp>2026-12-14T10:00:00-03:00</dhResp><ultNSU>{ult:015d}</ultNSU>'
        f'<maxNSU>{maximo:015d}</maxNSU>{lote}</retDistDFeInt>'))


@pytest.fixture
def emp_prod(banco, empresa):
    return banco.salvar_empresa(Empresa(**{**empresa.__dict__, "ambiente": "producao"}))


def test_schemas_dos_documentos_de_teste_sao_validos(certificado, empresa):
    chave, *_ = nota_do_fornecedor(certificado, empresa, 1)
    validacao.validar(etree.fromstring(res_nfe(chave)))


def test_sincroniza_resumos_completas_e_cancelamento(banco, emp_prod, certificado):
    c1, _, _ = nota_do_fornecedor(certificado, emp_prod, 1)
    c2, _, proc2 = nota_do_fornecedor(certificado, emp_prod, 2)
    s = SefazFalsa()
    s.rota("NFeDistribuicaoDFe", lambda i: ret_dist("138", "Documento localizado", 4, 4, [
        doc_zip(1, "resNFe_v1.01", res_nfe(c1)), doc_zip(2, "procNFe_v4.00", proc2),
        doc_zip(3, "resEvento_v1.01", res_evento(c1)), doc_zip(4, "resNFe_v1.01", b"<lixo/>")]))
    em = Emissor(banco, emp_prod, certificado, sessao=s)
    r = recebidas.sincronizar(banco, emp_prod, em.sefaz, agora=AGORA)
    assert (r.resumos, r.completas, r.eventos, r.ultimo_nsu) == (1, 1, 1, 4)
    assert len(r.problemas) == 1 and "NSU 4" in r.problemas[0]
    n1, n2 = banco.nota_por_chave(c1, emp_prod.id), banco.nota_por_chave(c2, emp_prod.id)
    assert (n1["origem"], n1["situacao"], n1["dest_nome"], n1["dest_uf"], n1["v_nf"]) == (
        "recebida", "cancelada", "FORNECEDOR EXEMPLO LTDA", "SC", "500.00")
    assert not n1["proc_xml"] and n2["proc_xml"] and n2["origem"] == "recebida" and n2["dest_doc"] == "99888777000100"
    assert banco.estado_nsu(emp_prod.id, "producao")[0] == 4
    # a SEFAZ só deixa consultar de novo 1 hora depois: nada é enviado antes
    chamadas = len(s.chamadas)
    with pytest.raises(recebidas.ErroEspera, match="a partir das"):
        recebidas.sincronizar(banco, emp_prod, em.sefaz, agora=AGORA + dt.timedelta(minutes=30))
    assert len(s.chamadas) == chamadas
    s.rotas.clear()
    s.rota("NFeDistribuicaoDFe", lambda i: ret_dist("137", "Nenhum documento localizado", 4, 4))
    r2 = recebidas.sincronizar(banco, emp_prod, em.sefaz, agora=AGORA + dt.timedelta(hours=2))
    assert r2.texto() == "Nenhuma nota recebida nova."
    # o pedido sai com o último NSU e o CNPJ da empresa, no formato do XSD
    env = etree.fromstring(s.chamadas[-1][1].split(b"<nfeDadosMsg>")[1].split(b"</nfeDadosMsg>")[0])
    validacao.validar(env)
    assert env.findtext(f".//{{{NS_NFE}}}ultNSU") == "000000000000004"
    assert env.findtext(f"{{{NS_NFE}}}CNPJ") == emp_prod.cnpj and env.findtext(f"{{{NS_NFE}}}tpAmb") == "1"


def test_consumo_indevido_bloqueia_por_uma_hora(banco, emp_prod, certificado):
    s = SefazFalsa()
    s.rota("NFeDistribuicaoDFe", lambda i: ret_dist("656", "Consumo Indevido", 0, 0))
    em = Emissor(banco, emp_prod, certificado, sessao=s)
    with pytest.raises(recebidas.ErroEspera, match="1 hora"):
        recebidas.sincronizar(banco, emp_prod, em.sefaz, agora=AGORA)
    assert banco.estado_nsu(emp_prod.id, "producao")[1] is not None
    n = len(s.chamadas)
    with pytest.raises(recebidas.ErroEspera):
        recebidas.sincronizar(banco, emp_prod, em.sefaz, agora=AGORA + dt.timedelta(minutes=5))
    assert len(s.chamadas) == n


def test_ciencia_da_operacao_baixa_o_xml_e_o_danfe(banco, emp_prod, certificado):
    chave, _, proc = nota_do_fornecedor(certificado, emp_prod, 7)
    eventos = []
    s = SefazFalsa()
    s.rota("NFeDistribuicaoDFe", lambda i: ret_dist("138", "Documento localizado", 1, 1, [doc_zip(1, "procNFe_v4.00", proc)])
           if i.find(f"{{{NS_NFE}}}consChNFe") is not None else ret_dist("137", "x", 0, 0))

    def evento(interno):
        eventos.append(interno)
        return envelope("NFeRecepcaoEvento4", (
            f'<retEnvEvento versao="1.00" xmlns="{NS_NFE}"><idLote>1</idLote><tpAmb>1</tpAmb><verAplic>x</verAplic>'
            f'<cOrgao>91</cOrgao><cStat>128</cStat><xMotivo>Lote de Evento Processado</xMotivo><retEvento versao="1.00">'
            f'<infEvento><tpAmb>1</tpAmb><verAplic>x</verAplic><cOrgao>91</cOrgao><cStat>135</cStat>'
            f'<xMotivo>Evento registrado e vinculado a NF-e</xMotivo><chNFe>{chave}</chNFe><tpEvento>210210</tpEvento>'
            f'<nSeqEvento>1</nSeqEvento><dhRegEvento>2026-12-14T11:00:00-03:00</dhRegEvento><nProt>891260000000001</nProt>'
            f'</infEvento></retEvento></retEnvEvento>'))
    s.rota("NFeRecepcaoEvento4", evento)
    em = Emissor(banco, emp_prod, certificado, sessao=s)
    nota_id = banco.inserir_nota(empresa_id=emp_prod.id, ambiente="producao", origem="recebida", serie="1", n_nf=7,
                                 chave=chave, situacao="autorizada", dest_nome="FORNECEDOR EXEMPLO LTDA", v_nf="500.00")
    msg = recebidas.dar_ciencia_e_baixar(banco, emp_prod, certificado, em.sefaz, nota_id)
    assert "XML completo baixado" in msg
    ev = eventos[0]
    assert ev.findtext(f".//{{{NS_NFE}}}cOrgao") == "91" and ev.findtext(f".//{{{NS_NFE}}}tpEvento") == "210210"
    assert ev.findtext(f".//{{{NS_NFE}}}CNPJ") == emp_prod.cnpj            # o destinatário (nós) é quem manifesta
    assinatura.verificar(ev.find(f"{{{NS_NFE}}}evento"))
    assert s.chamadas[0][0] == "https://www1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx"
    n = banco.nota(nota_id)
    assert n["proc_xml"] and n["origem"] == "recebida" and [e["tipo"] for e in banco.eventos(chave)] == ["210210"]
    assert em.danfe(nota_id).startswith(b"%PDF")
    assert recebidas.dar_ciencia_e_baixar(banco, emp_prod, certificado, em.sefaz, nota_id) == "Essa nota já tem o XML completo."
    with pytest.raises(ValueError, match="só para nota recebida"):
        recebidas.dar_ciencia_e_baixar(banco, emp_prod, certificado, em.sefaz,
                                       banco.inserir_nota(empresa_id=emp_prod.id, ambiente="producao", serie="1",
                                                          n_nf=8, chave="1" * 44))


def test_xml_de_compra_importado_vira_recebida(banco, empresa, certificado):
    chave, _, proc = nota_do_fornecedor(certificado, empresa, 11)
    r = importar.Resumo()
    assert importar.importar_xml(banco, empresa, proc, r) == "importada"
    n = banco.nota_por_chave(chave, empresa.id)
    assert (n["origem"], n["dest_nome"], n["dest_doc"], n["dados_json"]) == ("recebida", "FORNECEDOR EXEMPLO LTDA",
                                                                           "99888777000100", None)
    assert banco.notas(empresa.id, origem="recebida")[0]["tem_xml"] == 1
    assert banco.notas(empresa.id, origem="emitida") == []
    # nota de terceiros para terceiros continua recusada
    outra = Empresa(**{**empresa.__dict__, "cnpj": "12345678000195", "id": 3})
    with pytest.raises(ValueError, match="outro emitente"):
        importar.importar_xml(banco, outra, proc)
