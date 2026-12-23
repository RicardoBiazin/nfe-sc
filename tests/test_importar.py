"""Trazer notas emitidas em outro lugar: importar XML/ZIP/pasta e consultar chave."""
import datetime as dt
import zipfile
from decimal import Decimal

import pytest
from lxml import etree

from nfe_sc import assinatura, importar, mensagens, xml_nfe
from nfe_sc.banco import Banco, Empresa
from nfe_sc.config import NS_NFE
from nfe_sc.modelos import dados_de_json
from nfe_sc.servico import Emissor

from .conftest import CNPJ
from .helpers import SefazFalsa, envelope, prot_nfe, venda_pf_pr

AGORA = dt.datetime(2026, 12, 14, 10, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))


def nfe_proc(empresa, certificado, n_nf=25, tp_amb="2", c_stat="100", dados=None):
    nfe, chave, _ = xml_nfe.montar_nfe(empresa, dados or venda_pf_pr(), n_nf, tp_amb, agora=AGORA)
    assinatura.assinar(nfe, "infNFe", certificado)
    prot = etree.fromstring(prot_nfe(chave, c_stat, "Autorizado o uso da NF-e" if c_stat == "100" else "Motivo"))
    return xml_nfe.nfe_proc(nfe, prot), chave


def evento_cancelamento(empresa, certificado, chave, c_stat="135"):
    env = mensagens.cancelamento("2", empresa.cnpj, chave, "342260000000001", "Cancelamento de teste de importacao")
    ev = env.find(f"{{{NS_NFE}}}evento")
    assinatura.assinar(ev, "infEvento", certificado)
    ret = etree.fromstring(
        f'<retEvento versao="1.00" xmlns="{NS_NFE}"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic>'
        f'<cOrgao>42</cOrgao><cStat>{c_stat}</cStat><xMotivo>Evento registrado e vinculado a NF-e</xMotivo>'
        f'<chNFe>{chave}</chNFe><tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento>'
        f'<dhRegEvento>2026-12-14T11:00:00-03:00</dhRegEvento><nProt>342260000000009</nProt></infEvento></retEvento>')
    return mensagens.proc_evento(ev, ret)


def test_importa_nfe_proc_com_dados_para_duplicar(banco, empresa, certificado):
    xml, chave = nfe_proc(empresa, certificado, 25)
    r = importar.Resumo()
    assert importar.importar_xml(banco, empresa, xml, r) == "importada"
    n = banco.nota_por_chave(chave, empresa.id)
    assert (n["situacao"], n["n_nf"], n["serie"], n["ambiente"], n["v_nf"]) == ("autorizada", 25, "1", "homologacao", "119.80")
    assert (n["protocolo"], n["c_stat"], n["dest_uf"]) == ("342260000000001", "100", "PR")
    assert n["proc_xml"] and n["nfe_xml"] and r.ambiente == "homologacao"
    d = dados_de_json(n["dados_json"])                     # 'Duplicar nota' funciona em nota importada
    assert d.destinatario.documento == "12345678909" and d.destinatario.uf == "PR"
    assert (d.itens[0].ncm, d.itens[0].cfop, d.itens[0].csosn, d.itens[0].quantidade) == ("61091000", "6108", "102", Decimal("2.0000"))
    assert d.pagamentos[0].tipo == "17" and d.pagamentos[0].valor == Decimal("119.80")
    assert importar.importar_xml(banco, empresa, xml, r) == "ja_existia"
    assert banco.proximo_numero(empresa.id, "homologacao", "1") == 1          # importar não mexe na numeração
    # o DANFE sai do XML importado
    assert Emissor(banco, empresa, certificado).danfe(n["id"]).startswith(b"%PDF")


def test_recusa_outro_emitente_sem_protocolo_e_rejeicao(banco, empresa, certificado):
    xml, _ = nfe_proc(empresa, certificado)
    outra = Empresa(**{**empresa.__dict__, "cnpj": "99888777000100", "id": 2})
    with pytest.raises(ValueError, match="outro emitente"):
        importar.importar_xml(banco, outra, xml)
    nfe, *_ = xml_nfe.montar_nfe(empresa, venda_pf_pr(), 26, "2", agora=AGORA)
    with pytest.raises(ValueError, match="sem protocolo"):
        importar.importar_xml(banco, empresa, etree.tostring(nfe))
    rejeitada, _ = nfe_proc(empresa, certificado, 27, c_stat="225")
    with pytest.raises(ValueError, match="rejeição"):
        importar.importar_xml(banco, empresa, rejeitada)
    with pytest.raises(ValueError, match="não é um XML"):
        importar.importar_xml(banco, empresa, b"lixo")


def test_zip_pasta_e_cancelamento_no_mesmo_lote(banco, empresa, certificado, tmp_path):
    x1, c1 = nfe_proc(empresa, certificado, 30)
    x2, c2 = nfe_proc(empresa, certificado, 31, tp_amb="1")          # uma de produção
    cancel = evento_cancelamento(empresa, certificado, c1)
    pasta = tmp_path / "xmls"; pasta.mkdir()
    # o cancelamento vem ANTES no zip: o lote aplica as notas primeiro e os eventos depois
    with zipfile.ZipFile(pasta / "lote.zip", "w") as z:
        z.writestr("a-cancelamento.xml", cancel)
        z.writestr("b-nfe.xml", x1)
    (pasta / "sub").mkdir(); (pasta / "sub" / "c.xml").write_bytes(x2)
    (pasta / "leiame.txt").write_text("ignorado")
    r = importar.importar_arquivos(banco, empresa, [pasta])
    assert (r.importadas, r.eventos, r.problemas) == (2, 1, [])
    assert banco.nota_por_chave(c1, empresa.id)["situacao"] == "cancelada"
    assert banco.nota_por_chave(c2, empresa.id)["ambiente"] == "producao"
    assert [e["tipo"] for e in banco.eventos(c1)] == ["110111"]
    vazio = importar.importar_arquivos(banco, empresa, [tmp_path / "nada.xml"])
    assert vazio.problemas == ["nenhum arquivo .xml encontrado"]


def test_evento_de_nota_que_nao_esta_no_programa(banco, empresa, certificado):
    _, chave = nfe_proc(empresa, certificado, 40)
    r = importar.importar_arquivos(banco, empresa, [])      # sem arquivos
    with pytest.raises(ValueError, match="importe a NF-e antes"):
        importar.importar_xml(banco, empresa, evento_cancelamento(empresa, certificado, chave))


def test_consultar_chave_registra_sem_xml_e_o_xml_completa(banco, empresa, certificado):
    xml, chave = nfe_proc(empresa, certificado, 50)
    s = SefazFalsa()
    s.rota("NfeConsulta4", lambda i: envelope("NFeConsultaProtocolo4", (
        f'<retConsSitNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>100</cStat>'
        f'<xMotivo>Autorizado o uso da NF-e</xMotivo><cUF>42</cUF><chNFe>{chave}</chNFe>{prot_nfe(chave)}</retConsSitNFe>')
        if chave in etree.tostring(i).decode() else (
        f'<retConsSitNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>217</cStat>'
        f'<xMotivo>Rejeicao: NF-e nao consta na base de dados da SEFAZ</xMotivo><cUF>42</cUF></retConsSitNFe>')))
    em = Emissor(banco, empresa, certificado, sessao=s)
    from nfe_sc.chave import montar_chave
    inexistente = montar_chave("42", "2612", CNPJ, "55", 1, 9999, "1", "00000001")
    texto = f"{chave}\n{chave}\n123\n{inexistente}\n"
    r = importar.registrar_chaves(banco, empresa, em.sefaz, texto)
    assert r.importadas == 1 and len(r.problemas) == 2      # a chave repetida conta uma vez
    assert any("chave inválida" in p for p in r.problemas) and any("217" in p for p in r.problemas)
    n = banco.nota_por_chave(chave, empresa.id)
    assert (n["situacao"], n["n_nf"], n["protocolo"]) == ("autorizada", 50, "342260000000001")
    assert not n["proc_xml"] and "sem XML" in n["dest_nome"]
    assert importar.registrar_chaves(banco, empresa, em.sefaz, chave).ja_existiam == 1
    # depois, o XML completa a nota já listada
    r2 = importar.importar_arquivos(banco, empresa, [])
    r3 = importar.Resumo()
    assert importar.importar_xml(banco, empresa, xml, r3) == "atualizada"
    n = banco.nota_por_chave(chave, empresa.id)
    assert n["proc_xml"] and n["dest_nome"].startswith("NF-E EMITIDA") and n["dados_json"]
    # chave de outra empresa
    outra = montar_chave("42", "2612", "99888777000100", "55", 1, 50, "1", "00000002")
    assert "não é NF-e modelo 55 desta empresa" in importar.registrar_chaves(banco, empresa, em.sefaz, outra).problemas[0]
