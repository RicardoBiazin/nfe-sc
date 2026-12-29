"""Regressões da revisão de 23/12/2026 (versão 0.4.2). Sem rede."""
import dataclasses
import io
import re
import sqlite3
import threading
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from lxml import etree

from nfe_sc import banco as mod_banco, cofre, importar, mensagens, recebidas, regras, validacao, xml_nfe
from nfe_sc.banco import Banco
from nfe_sc.chave import chave_valida, montar_chave
from nfe_sc.config import NS_NFE
from nfe_sc.modelos import Pagamento, Transporte, dados_de_json, dados_para_json
from nfe_sc.servico import Emissor, ErroValidacao

from .conftest import CNPJ, SENHA
from .helpers import (SefazFalsa, camiseta, chave_do_envio, destinatario_pf, envelope, prot_nfe, resposta, ret_envi,
                      venda_pf_pr)

N = {"n": NS_NFE}
HOM = "homologacao"
CNPJ_CLIENTE = "11444777000161"          # fictício, com dígitos válidos


def emissor(banco, empresa, certificado, sefaz):
    return Emissor(banco, empresa, certificado, sessao=sefaz, esperar=lambda _s: None)


def autorizar(s, c_stat="100", motivo="Autorizado o uso da NF-e"):
    s.rota("NFeAutorizacao4", lambda i: envelope("NFeAutorizacao4", ret_envi(
        "104", "Lote processado", prot_nfe(chave_do_envio(i), c_stat, motivo))))


def ret_evento(c_stat, motivo="motivo", tipo="110110"):
    return envelope("NFeRecepcaoEvento4", (
        f'<retEnvEvento versao="1.00" xmlns="{NS_NFE}"><idLote>1</idLote><tpAmb>2</tpAmb><verAplic>x</verAplic>'
        f'<cOrgao>42</cOrgao><cStat>128</cStat><xMotivo>Lote processado</xMotivo><retEvento versao="1.00"><infEvento>'
        f'<tpAmb>2</tpAmb><verAplic>x</verAplic><cOrgao>42</cOrgao><cStat>{c_stat}</cStat><xMotivo>{motivo}</xMotivo>'
        f'<tpEvento>{tipo}</tpEvento><nProt>342260000000009</nProt></infEvento></retEvento></retEnvEvento>'))


class SefazComEventos(SefazFalsa):
    """Guarda os eventos como a SEFAZ e pode perder a resposta da primeira vez."""

    def __init__(self, perder_primeira=True):
        super().__init__()
        self.eventos, self.enviados, self.perder = {}, [], perder_primeira
        autorizar(self)
        self.rota("recepcaoevento4", self._evento)
        self.rota("NfeConsulta4", self._consulta)

    def _evento(self, i):
        ev = i.find(".//n:evento", N)
        tipo, seq = ev.findtext(".//n:tpEvento", namespaces=N), int(ev.findtext(".//n:nSeqEvento", namespaces=N))
        self.enviados.append((tipo, seq))
        if (tipo, seq) in self.eventos:
            return ret_evento("573", "Rejeicao: Duplicidade de evento", tipo)
        self.eventos[tipo, seq] = etree.tostring(ev).decode()
        if self.perder:
            self.perder = False
            return resposta("caiu", 504)
        return ret_evento("135", "Evento registrado", tipo)

    def _consulta(self, i):
        cancelada = any(t == "110111" for t, _ in self.eventos)
        c, m = ("101", "Cancelamento de NF-e homologado") if cancelada else ("100", "Autorizado o uso da NF-e")
        chave = i.findtext("n:chNFe", namespaces=N)
        procs = "".join(
            f'<procEventoNFe versao="1.00">{ev}<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><verAplic>x</verAplic>'
            f'<cOrgao>42</cOrgao><cStat>135</cStat><xMotivo>ok</xMotivo><nProt>34226000000007{s}</nProt></infEvento>'
            f'</retEvento></procEventoNFe>' for (_, s), ev in self.eventos.items())
        return envelope("NFeConsultaProtocolo4", (
            f'<retConsSitNFe versao="4.00" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>{c}</cStat>'
            f'<xMotivo>{m}</xMotivo><cUF>42</cUF><chNFe>{chave}</chNFe>{prot_nfe(chave)}{procs}</retConsSitNFe>'))


# ---------------------------------------------------------------- numeração

def inutilizacao_ok(s, c_stat="102"):
    s.rota("nfeinutilizacao4", lambda i: envelope("NFeInutilizacao4", (
        f'<retInutNFe versao="4.00" xmlns="{NS_NFE}"><infInut><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>{c_stat}</cStat>'
        f'<xMotivo>Inutilizacao</xMotivo><cUF>42</cUF><nProt>1</nProt></infInut></retInutNFe>')))


def test_numero_inutilizado_e_pulado(banco, empresa, certificado):
    s = SefazFalsa(); autorizar(s); inutilizacao_ok(s)
    em = emissor(banco, empresa, certificado, s)
    assert em.inutilizar(2, 4, "numeracao pulada por engano") == ("102", "Inutilizacao")
    em.inutilizar(5, 5, "numeracao pulada por engano")
    assert em.emitir(venda_pf_pr()).n_nf == 1               # antes da faixa: não muda
    assert banco.proximo_numero(empresa.id, HOM, "1") == 6
    assert em.emitir(venda_pf_pr()).n_nf == 6


def test_inutilizacao_recusada_nao_pula(banco, empresa, certificado):
    s = SefazFalsa(); autorizar(s); inutilizacao_ok(s, "241")
    em = emissor(banco, empresa, certificado, s)
    em.inutilizar(1, 3, "numeracao pulada por engano")
    assert em.emitir(venda_pf_pr()).n_nf == 1


def test_206_inutilizado_em_outro_sistema_nao_repete_o_numero(banco, empresa, certificado):
    s = SefazFalsa(); autorizar(s, "206", "Rejeicao: NF-e ja esta inutilizada")
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr())
    assert r.situacao == "rejeitada" and "emita de novo" in r.mensagem
    assert banco.proximo_numero(empresa.id, HOM, "1") == 2


@pytest.mark.parametrize("c_stat,situacao,proximo", [
    ("204", "indefinida", 2), ("539", "rejeitada", 2), ("", "indefinida", 2), ("108", "rejeitada", 1)])
def test_resposta_no_lote_segue_a_mesma_regra_do_protocolo(banco, empresa, certificado, c_stat, situacao, proximo):
    s = SefazFalsa(); s.rota("NFeAutorizacao4", lambda i: envelope("NFeAutorizacao4", ret_envi(c_stat, "motivo")))
    assert emissor(banco, empresa, certificado, s).emitir(venda_pf_pr()).situacao == situacao
    assert banco.proximo_numero(empresa.id, HOM, "1") == proximo


def test_falha_antes_do_envio_devolve_o_numero(banco, empresa, certificado, monkeypatch):
    em = emissor(banco, empresa, certificado, SefazFalsa())
    monkeypatch.setattr(banco, "inserir_nota", lambda **k: (_ for _ in ()).throw(sqlite3.OperationalError("disco cheio")))
    with pytest.raises(sqlite3.OperationalError):
        em.emitir(venda_pf_pr())
    assert banco.proximo_numero(empresa.id, HOM, "1") == 1


# ---------------------------------------------------------------- eventos

def test_carta_de_correcao_com_resposta_perdida(banco, empresa, certificado):
    s = SefazComEventos(); em = emissor(banco, empresa, certificado, s)
    nota = em.emitir(venda_pf_pr())
    texto = "O endereco correto e rua tal numero 10"
    with pytest.raises(Exception, match="504"):
        em.carta_correcao(nota.nota_id, texto)
    r = em.carta_correcao(nota.nota_id, texto)              # a mesma carta: já está lá
    assert r.c_stat == "573" and "já tinha registrado" in r.mensagem
    (ev,) = banco.eventos(nota.chave)
    assert ev["n_seq"] == 1 and texto in ev["descricao"] and b"<procEventoNFe" in bytes(ev["xml"])
    outra = em.carta_correcao(nota.nota_id, "O bairro correto e o bairro Centro")
    assert outra.c_stat == "135" and s.enviados[-1] == ("110110", 2)


def test_carta_de_correcao_feita_em_outro_lugar_usa_a_proxima_sequencia(banco, empresa, certificado):
    s = SefazComEventos(perder_primeira=False); em = emissor(banco, empresa, certificado, s)
    nota = em.emitir(venda_pf_pr())
    em.carta_correcao(nota.nota_id, "Carta registrada por outro sistema")
    banco.con.execute("DELETE FROM eventos")
    r = em.carta_correcao(nota.nota_id, "Carta nova, feita neste programa")
    assert r.c_stat == "135" and s.enviados[-2:] == [("110110", 1), ("110110", 2)]
    assert [e["n_seq"] for e in banco.eventos(nota.chave)] == [1, 2]


def test_cancelamento_com_resposta_perdida(banco, empresa, certificado):
    s = SefazComEventos(); em = emissor(banco, empresa, certificado, s)
    nota = em.emitir(venda_pf_pr())
    with pytest.raises(Exception, match="504"):
        em.cancelar(nota.nota_id, "cliente desistiu da compra")
    assert em.cancelar(nota.nota_id, "cliente desistiu da compra").situacao == "cancelada"
    assert [e["tipo"] for e in banco.eventos(nota.chave)] == ["110111"]


def test_ciencia_ja_registrada_so_baixa_o_xml(banco, empresa, certificado):
    chave = montar_chave("42", "2612", CNPJ_CLIENTE, "55", 1, 10, "1", "12345678")
    nid = banco.inserir_nota(empresa_id=empresa.id, ambiente=HOM, origem="recebida", serie="1", n_nf=10, chave=chave,
                             situacao="autorizada")
    s = SefazFalsa(); enviados = []
    s.rota("RecepcaoEvento4", lambda i: enviados.append(1) or ret_evento("135", tipo="210210"))
    s.rota("NFeDistribuicaoDFe", lambda i: envelope("NFeDistribuicaoDFe", (
        f'<retDistDFeInt versao="1.01" xmlns="{NS_NFE}"><tpAmb>2</tpAmb><verAplic>x</verAplic><cStat>137</cStat>'
        f'<xMotivo>Nenhum documento localizado</xMotivo></retDistDFeInt>')))
    em = emissor(banco, empresa, certificado, s)
    for _ in range(3):
        assert "Ciência e baixar XML" in recebidas.dar_ciencia_e_baixar(banco, empresa, certificado, em.sefaz, nid)
    assert len(enviados) == 1


# ---------------------------------------------------------------- regras fiscais

def revenda(**kw):
    return venda_pf_pr(**{**dict(destinatario=destinatario_pf(documento=CNPJ_CLIENTE, ind_ie_dest="1", ie="1234567850"),
                                 itens=[camiseta(cfop="6102")], ind_final="0"), **kw})


def test_venda_para_revenda_nao_e_consumidor_final(empresa, certificado, banco):
    d = revenda()
    assert regras.validar_nota(empresa, d) == []
    nfe, _ = emissor(banco, empresa, certificado, SefazFalsa()).preparar(d, 1)      # valida no XSD
    assert nfe.findtext(".//n:indFinal", namespaces=N) == "0"
    assert dados_de_json(dados_para_json(d)).ind_final == "0"
    assert importar.dados_de_nfe(nfe).ind_final == "0"
    antigo = re.sub(r', "ind_final": "0"', "", dados_para_json(d))                  # nota gravada antes da 0.4.2
    assert "ind_final" not in antigo and dados_de_json(antigo).ind_final == "1"


def test_nao_contribuinte_e_sempre_consumidor_final(empresa):
    assert any("696" in e for e in regras.validar_nota(empresa, venda_pf_pr(ind_final="0")))


def test_crt_2_nao_e_emitido(empresa):
    e2 = dataclasses.replace(empresa, crt="2")
    assert any("591" in e for e in regras.validar_nota(e2, venda_pf_pr()))
    with pytest.raises(ValueError):
        xml_nfe.montar_nfe(e2, venda_pf_pr(), 1, "2")
    assert regras.validar_nota(dataclasses.replace(empresa, crt="4"), venda_pf_pr()) == []


def test_transportadora_sem_frete_e_presenca_de_nfce_sao_recusadas(empresa):
    com = lambda **k: venda_pf_pr(transporte=Transporte(**k))
    assert any("não iriam" in e for e in regras.validar_nota(empresa, com(modalidade="9", nome="TRANSPORTADORA")))
    assert any("não iriam" in e for e in regras.validar_nota(empresa, com(modalidade="9", volumes=2)))
    assert regras.validar_nota(empresa, com(modalidade="0", nome="TRANSPORTADORA")) == []
    assert any("794" in e for e in regras.validar_nota(empresa, venda_pf_pr(ind_pres="4")))


def test_danfe_de_nota_cancelada_tem_a_marca(banco, empresa, certificado):
    pypdf = pytest.importorskip("pypdf")
    s = SefazFalsa(); autorizar(s); em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr())
    texto = lambda: "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(em.danfe(r.nota_id))).pages)
    assert "CANCELADA" not in texto()
    banco.atualizar_nota(r.nota_id, situacao="cancelada")
    assert "CANCELADA" in texto()


# ---------------------------------------------------------------- banco

def test_banco_ocupado_nao_prende_a_trava(tmp_path):
    b = Banco(tmp_path / "x.db"); b.con._con.execute("PRAGMA busy_timeout=100")
    outro = sqlite3.connect(tmp_path / "x.db", isolation_level=None); outro.execute("BEGIN IMMEDIATE")
    erros = []

    def tarefa():
        try:
            b.reservar_numero(1, HOM, "1")
        except sqlite3.OperationalError as erro:
            erros.append(erro)
    t = threading.Thread(target=tarefa); t.start(); t.join()
    outro.execute("ROLLBACK"); outro.close()
    assert erros and b.con.trava.acquire(timeout=1)
    b.con.trava.release(); b.fechar()


def test_migra_chave_unica_por_empresa_sem_perder_nada(tmp_path, empresa):
    caminho = tmp_path / "nfe_sc.db"
    antigo = mod_banco.ESQUEMA.replace("    chave TEXT,\n", "    chave TEXT UNIQUE,\n") \
        .replace("    criado_em TEXT NOT NULL,\n    UNIQUE (empresa_id, chave)\n", "    criado_em TEXT NOT NULL\n")
    con = sqlite3.connect(caminho); con.executescript(antigo)
    con.execute("INSERT INTO empresas (cnpj) VALUES (?)", (CNPJ,))
    con.executemany("INSERT INTO notas (empresa_id, ambiente, serie, n_nf, chave, nfe_xml, proc_xml, dados_json, criado_em)"
                    " VALUES (1, 'producao', '1', ?, ?, ?, ?, '{}', 'x')",
                    [(n, f"{n:044d}", b"<a/>", b"<b/>") for n in range(1, 6)] + [(6, None, None, None)])
    con.commit()
    antes = con.execute("SELECT * FROM notas ORDER BY id").fetchall(); con.close()
    b = Banco(caminho)
    assert [tuple(r) for r in b.con.execute("SELECT * FROM notas ORDER BY id")] == antes
    copia = tmp_path / "nfe_sc_antes_da_0.4.2.db"
    c = sqlite3.connect(copia); assert c.execute("SELECT * FROM notas ORDER BY id").fetchall() == antes; c.close()
    indices = {r["name"] for r in b.con.execute("PRAGMA index_list(notas)")}
    assert {"ix_notas_numero", "ix_notas_empresa"} <= indices
    outra = b.salvar_empresa(dataclasses.replace(empresa, id=None, cnpj=CNPJ_CLIENTE))
    b.inserir_nota(empresa_id=outra.id, ambiente="producao", serie="1", n_nf=1, chave=f"{1:044d}")
    with pytest.raises(sqlite3.IntegrityError):
        b.inserir_nota(empresa_id=outra.id, ambiente="producao", serie="1", n_nf=1, chave=f"{1:044d}")
    b.fechar(); copia.unlink()
    Banco(caminho).fechar(); assert not copia.exists()       # não migra de novo


def test_venda_de_uma_empresa_e_compra_da_outra(banco, empresa, certificado):
    comprador = banco.salvar_empresa(dataclasses.replace(empresa, id=None, cnpj=CNPJ_CLIENTE))
    s = SefazFalsa(); autorizar(s)
    r = emissor(banco, empresa, certificado, s).emitir(venda_pf_pr(destinatario=destinatario_pf(documento=CNPJ_CLIENTE)))
    assert importar.importar_xml(banco, comprador, bytes(banco.nota(r.nota_id)["proc_xml"])) == "importada"
    (compra,), (venda,) = banco.notas(comprador.id), banco.notas(empresa.id)
    assert (compra["origem"], venda["origem"]) == ("recebida", "emitida")


# ---------------------------------------------------------------- arquivos e certificado

def test_zip_estragado_nao_derruba_a_importacao(banco, empresa, certificado, tmp_path):
    s = SefazFalsa(); autorizar(s); em = emissor(banco, empresa, certificado, s)
    r = em.emitir(venda_pf_pr()); xml = bytes(banco.nota(r.nota_id)["proc_xml"]); banco.excluir_nota(r.nota_id)
    pasta = tmp_path / "p"; pasta.mkdir()
    (pasta / "a_ruim.zip").write_bytes(b"lixo")
    with zipfile.ZipFile(pasta / "b_bom.zip", "w") as z:
        z.writestr("nota.xml", xml); z.writestr("dentro.zip", b"lixo"); z.writestr("vazia.xml", (
            f'<nfeProc xmlns="{NS_NFE}"><NFe/><protNFe/></nfeProc>'))
    resumo = importar.importar_arquivos(banco, empresa, [pasta])
    assert resumo.importadas == 1 and len(resumo.problemas) == 3
    assert any("a_ruim.zip" in p for p in resumo.problemas)


def test_certificado_de_matriz_e_filial_guarda_a_senha(banco, empresa, tmp_path, pfx_bytes, monkeypatch):
    senhas = {}
    monkeypatch.setattr(cofre.keyring, "set_password", lambda s, k, v: senhas.__setitem__(k, v))
    monkeypatch.setattr(cofre.keyring, "get_password", lambda s, k: senhas.get(k))
    monkeypatch.setattr(cofre.keyring, "delete_password", lambda s, k: senhas.pop(k))
    pfx = tmp_path / "c.pfx"; pfx.write_bytes(pfx_bytes)
    filial = banco.salvar_empresa(dataclasses.replace(empresa, id=None, cnpj="11222333000262"))
    _, da_matriz = cofre.adicionar_a_empresa(banco, empresa, pfx, SENHA)
    _, da_filial = cofre.adicionar_a_empresa(banco, filial, pfx, SENHA)
    cofre.remover_da_empresa(banco, empresa, da_matriz)
    assert cofre.certificado_ativo(banco, filial).cnpj == CNPJ
    cofre.remover_da_empresa(banco, filial, da_filial)
    assert senhas == {}


# ---------------------------------------------------------------- repositório público

# CNPJs fictícios dos testes e o exemplo do Manual de Orientação do Contribuinte.
CNPJS_DE_EXEMPLO = {CNPJ, CNPJ_CLIENTE, "99888777000100", "12ABC34501DE35"}      # o último é o da Receita
RAIZ = Path(__file__).resolve().parent.parent


def test_nao_ha_chave_de_acesso_real_no_repositorio():
    """O repositório é público: chave de acesso (que leva o CNPJ) só com CNPJ fictício."""
    arquivos = [p for pasta in ("nfe_sc", "tests") for p in (RAIZ / pasta).rglob("*")
                if p.suffix in (".py", ".json", ".xml", ".txt")] + list(RAIZ.glob("*.md"))
    reais = [f"{p.relative_to(RAIZ)} (posição {m.start()})" for p in arquivos
             for m in re.finditer(r"(?<![0-9A-Z])[0-9]{6}[0-9A-Z]{12}[0-9]{26}(?![0-9A-Z])", p.read_text(encoding="utf-8"))
             if chave_valida(m.group()) and m.group()[6:20] not in CNPJS_DE_EXEMPLO]
    assert not reais
