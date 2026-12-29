"""Fumaça da interface em modo offscreen (sem rede e sem diálogos modais)."""
import os
from decimal import Decimal

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

import keyring  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402
from PySide6.QtCore import QThreadPool  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from nfe_sc import cofre  # noqa: E402
from nfe_sc.banco import Banco, Empresa  # noqa: E402
from nfe_sc.servico import Emissor  # noqa: E402

from .conftest import CNPJ, CPF, SENHA  # noqa: E402
from .helpers import SefazFalsa, envelope, prot_nfe, ret_envi, chave_do_envio  # noqa: E402


class CofreMemoria(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.d = {}

    def set_password(self, s, u, p): self.d[(s, u)] = p
    def get_password(self, s, u): return self.d.get((s, u))
    def delete_password(self, s, u): self.d.pop((s, u), None)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def janela(app, tmp_path, pfx_bytes, monkeypatch):
    anterior = keyring.get_keyring()
    keyring.set_keyring(CofreMemoria())
    avisos = []
    for nome in ("information", "warning", "about"):
        monkeypatch.setattr(QMessageBox, nome, lambda *a, _n=nome, **k: avisos.append((_n, a[2] if len(a) > 2 else "")))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: avisos.append(("erro", self.text())) or 0)
    pfx = tmp_path / "c.pfx"; pfx.write_bytes(pfx_bytes)
    banco = Banco(tmp_path / "ui.db")
    e = banco.salvar_empresa(Empresa(
        cnpj=CNPJ, razao="EMPRESA DE TESTE LTDA", ie="255000006", logradouro="RUA DOS EXEMPLOS", numero="100",
        bairro="CENTRO", c_mun="4205407", municipio="Florianopolis", cep="88010000", fone="4833334444",
        email="teste@exemplo.com"))
    cofre.adicionar_a_empresa(banco, e, pfx, SENHA, principal=True)
    from nfe_sc.interface.janela import Janela
    j = Janela(banco)
    j.avisos = avisos
    yield j
    j.close()
    banco.fechar()
    keyring.set_keyring(anterior)


def esperar():
    QThreadPool.globalInstance().waitForDone(10000)
    QApplication.processEvents()


def test_janela_abre_em_homologacao(janela):
    assert janela.empresas.count() == 1
    assert "HOMOLOGAÇÃO" in janela.selo.text()
    assert janela.aba_emitir.natureza.text() == "Venda de mercadoria"
    assert [janela.abas.tabText(i) for i in range(janela.abas.count())] == ["Emitir NF-e", "Notas", "Cadastros"]


def preencher_venda(a):
    from nfe_sc.modelos import Item
    a.doc.setText(CPF); a.nome.setText("Fulano de Tal"); a.cep.setText("80010000")
    a._cep_consultado = "80010000"
    a.logradouro.setText("Avenida de Teste"); a.numero.setText("200"); a.bairro.setText("Centro")
    a.uf.setCurrentText("PR"); a._carregar_municipios("PR", "4106902")
    a.itens = [Item(codigo="CAM-1", descricao="Camiseta", ncm="61091000", cfop="6108",
                    quantidade=Decimal("2"), valor_unit=Decimal("59.90"))]
    a._listar_itens()
    a.frete.setText("10,00")


def test_emitir_pela_interface_e_ver_na_aba_notas(janela):
    s = SefazFalsa()

    def autoriza(interno):
        return envelope("NFeAutorizacao4", ret_envi("104", "Lote processado", prot_nfe(chave_do_envio(interno))))
    s.rota("NFeAutorizacao4", autoriza)
    janela.emissor()
    janela._emissor = Emissor(janela.banco, janela._empresa_atual(),
                              cofre.certificado_ativo(janela.banco, janela._empresa_atual()),
                              sessao=s, esperar=lambda _s: None)
    a = janela.aba_emitir
    preencher_venda(a)
    dados = a.coletar()
    assert dados.totais()["vNF"] == Decimal("129.80")                  # 119,80 + frete 10,00 rateado
    assert dados.pagamentos[0].valor == Decimal("129.80")              # vazio = total
    assert dados.destinatario.c_mun == "4106902" and dados.itens[0].frete == Decimal("10.00")
    # resumo na tela: produtos + frete = total; pago diferente vira troco (ou falta)
    assert "Total da nota R$ 129,80" in a.total.text() and "frete R$ 10,00" in a.total.text()
    assert a.troco.text() == "Valor pago igual ao total da nota"
    a.pagto_valor.setText("150,00")
    assert a.troco.text().startswith("Troco: R$ 20,20")
    a.pagto_valor.setText("100")
    assert a.troco.text().startswith("Falta R$ 29,80")
    a.pagto_valor.clear()
    assert a.pagto_valor.placeholderText() == "vazio = R$ 129,80 (total da nota)"
    a._emitir()
    esperar()
    assert any(n == "information" and "autorizada" in t for n, t in janela.avisos), janela.avisos
    janela.aba_notas.recarregar()
    assert janela.aba_notas.tabela.rowCount() == 1
    assert janela.aba_notas.tabela.item(0, 0).text() == "autorizada"
    assert janela.aba_notas.tabela.item(0, 5).text() == "Fulano de Tal"
    assert janela.banco.cliente(CPF).nome == "Fulano de Tal"           # guardou o cliente
    # duplicar traz tudo de volta para a tela
    a.limpar()
    assert a.itens == []
    janela.aba_notas.tabela.selectRow(0)
    janela.aba_notas._duplicar()
    assert [i.codigo for i in a.itens] == ["CAM-1"] and a.doc.text() == CPF
    assert janela.abas.currentIndex() == 0
    assert a.coletar().finalidade == "1" and a.aviso_devolucao.isHidden()
    # nota de devolução: entrada, finalidade 4, a chave da venda, CFOP de entrada e "sem pagamento"
    a.limpar()
    janela.aba_notas.tabela.selectRow(0)
    janela.aba_notas._devolver()
    dev = a.coletar()
    venda = janela.banco.nota(janela.aba_notas.linhas[0]["id"])
    assert (dev.finalidade, dev.tipo_nf, dev.referencias) == ("4", "0", [venda["chave"]])
    assert dev.itens[0].cfop[0] == "2" and dev.pagamentos[0].tipo == "90" and not a.aviso_devolucao.isHidden()
    assert dev.totais()["vNF"] == Decimal("129.80")
    a.limpar()
    assert a.coletar().finalidade == "1" and a.aviso_devolucao.isHidden()


def test_validacao_aparece_para_o_usuario(janela):
    a = janela.aba_emitir
    janela._emissor = Emissor(janela.banco, janela._empresa_atual(),
                              cofre.certificado_ativo(janela.banco, janela._empresa_atual()),
                              sessao=SefazFalsa())
    a._emitir()
    esperar()
    assert any(n == "erro" and "Corrija antes de enviar" in t for n, t in janela.avisos), janela.avisos
    assert janela.banco.proximo_numero(janela._empresa_atual().id, "homologacao", "1") == 1


def test_producao_pede_confirmacao(janela, monkeypatch):
    e = janela._empresa_atual()
    janela.banco.salvar_empresa(Empresa(**{**e.__dict__, "ambiente": "producao"}))
    janela._carregar_empresas(e.id)
    assert "PRODUÇÃO" in janela.selo.text()
    perguntas = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: perguntas.append(a[1]) or QMessageBox.StandardButton.No)
    a = janela.aba_emitir
    preencher_venda(a)
    a._emitir()
    assert perguntas == ["Emitir em PRODUÇÃO"]
    assert janela.banco.proximo_numero(e.id, "producao", "1") == 1     # recusou: nada foi enviado


def test_temas_e_sobre(janela, monkeypatch):
    from PySide6.QtGui import QPalette
    from nfe_sc.interface import temas
    for nome, (_r, cores) in temas.TEMAS.items():
        janela.acoes_tema[nome].trigger()
        assert QApplication.instance().palette().color(QPalette.ColorRole.Window).name() == cores["janela"]
        assert temas.tema_salvo() == nome
    temas.aplicar("claro", salvar=True)
    visto = {}
    monkeypatch.setattr(QMessageBox, "exec", lambda self: visto.update(texto=self.text()) or 0)
    janela._sobre()
    assert "Criado por <b>Ricardo Biazin</b>" in visto["texto"]
    assert "github.com/RicardoBiazin/nfe-sc" in visto["texto"]


def test_cadastro_de_empresa_e_produto(janela, monkeypatch):
    from nfe_sc.banco import Produto
    from nfe_sc.interface.dialogo_empresa import DialogoEmpresa
    d = DialogoEmpresa(janela.banco, janela._empresa_atual(), janela)
    d.ie.setText("255.111.223"); d.fantasia.setText("TESTE")
    d._salvar()
    e = janela.banco.empresa_por_cnpj(CNPJ)
    assert (e.ie, e.fantasia, e.c_mun, e.uf) == ("255111223", "TESTE", "4205407", "SC")
    assert len(janela.banco.certificados(e.id)) == 1
    janela.banco.salvar_produto(Produto(codigo="CAM-1", descricao="Camiseta", ncm="61091000", valor_unit="59.90"))
    janela.aba_cadastros.recarregar()
    assert janela.aba_cadastros.t_prod.rowCount() == 1
    # trocar de ambiente sem mexer no número não herda o contador do outro
    janela.banco.definir_proximo_numero(e.id, "homologacao", "1", 40)
    d = DialogoEmpresa(janela.banco, janela.banco.empresa(e.id), janela)
    d.ambiente.setCurrentIndex(d.ambiente.findData("producao"))
    d._salvar()
    assert janela.banco.proximo_numero(e.id, "producao", "1") == 1
    assert janela.banco.proximo_numero(e.id, "homologacao", "1") == 40


def test_falhas_vao_para_o_log(tmp_path, monkeypatch):
    import faulthandler
    import sys
    import threading
    from nfe_sc.interface.janela import registrar_falhas
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    caminho = registrar_falhas(tmp_path)
    try:
        try:
            raise RuntimeError("quebrou no slot")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
    finally:
        faulthandler.disable()
    texto = caminho.read_text(encoding="utf-8")
    assert "aberto NFe SC" in texto and "quebrou no slot" in texto


def test_aba_notas_importa_xml_e_mostra_na_lista(janela, tmp_path):
    from nfe_sc import assinatura, xml_nfe
    from nfe_sc.interface import aba_notas
    from lxml import etree
    from .helpers import prot_nfe, venda_pf_pr
    e = janela._empresa_atual()
    cert = cofre.certificado_ativo(janela.banco, e)
    nfe, chave, _ = xml_nfe.montar_nfe(e, venda_pf_pr(), 77, "2")
    assinatura.assinar(nfe, "infNFe", cert)
    arq = tmp_path / "nfe-procNFe.xml"
    arq.write_bytes(xml_nfe.nfe_proc(nfe, etree.fromstring(prot_nfe(chave))))
    n = janela.aba_notas
    assert "Importar XML" in " ".join(n.botoes) and "Nenhuma nota neste ambiente" in n.status.text()
    n._rodar_importacao([str(arq)])
    esperar()
    assert any(t == "information" and "1 importada" in x for t, x in janela.avisos), janela.avisos
    assert n.tabela.rowCount() == 1 and n.tabela.item(0, 2).text() == "77"
    assert n.tabela.item(0, 0).text() == "autorizada"


def test_aba_notas_sincroniza_recebidas_e_filtra_por_origem(janela):
    from lxml import etree
    from nfe_sc import xml_nfe
    from .test_recebidas import AGORA, doc_zip, nota_do_fornecedor, res_nfe, ret_dist
    e = janela._empresa_atual()
    janela.banco.salvar_empresa(Empresa(**{**e.__dict__, "ambiente": "producao"}))
    janela._carregar_empresas(e.id)
    cert = cofre.certificado_ativo(janela.banco, janela._empresa_atual())
    chave, _, _ = nota_do_fornecedor(cert, janela._empresa_atual(), 5)
    s = SefazFalsa()
    s.rota("NFeDistribuicaoDFe", lambda i: ret_dist("138", "ok", 1, 1, [doc_zip(1, "resNFe_v1.01", res_nfe(chave))]))
    janela._emissor = Emissor(janela.banco, janela._empresa_atual(), cert, sessao=s)
    n = janela.aba_notas
    n._sincronizar_recebidas()
    esperar()
    assert any(t == "information" and "em resumo" in x for t, x in janela.avisos), janela.avisos
    assert n.tabela.rowCount() == 1 and n.tabela.item(0, 1).text() == "Recebida (resumo)"
    assert n.tabela.item(0, 5).text() == "FORNECEDOR EXEMPLO LTDA"
    n.origem.setCurrentIndex(n.origem.findData("emitida"))
    assert n.tabela.rowCount() == 0
    n.origem.setCurrentIndex(n.origem.findData("recebida"))
    n.tabela.selectRow(0)
    n._cancelar()                                   # cancelar/duplicar/CC-e valem só para emitidas
    assert any(t == "information" and "nota recebida" in x for t, x in janela.avisos), janela.avisos
    # segunda sincronização no mesmo minuto: a regra de 1 hora impede e a tela explica
    n._sincronizar_recebidas()
    esperar()
    assert any(t == "information" and "a partir das" in x for t, x in janela.avisos), janela.avisos


def test_copiar_chave_da_nota(janela):
    from nfe_sc.banco import Banco
    e = janela._empresa_atual()
    chave = "42261211222333000181550010000000011876543216"
    janela.banco.inserir_nota(empresa_id=e.id, ambiente="homologacao", serie="1", n_nf=1, chave=chave,
                              situacao="autorizada", dest_nome="CLIENTE", v_nf="10.00")
    n = janela.aba_notas
    n.recarregar()
    assert n.tabela.item(0, 9).text() == chave                      # coluna "Chave de acesso"
    n.tabela.selectRow(0)
    n._copiar_chave()
    assert QApplication.clipboard().text() == chave
    assert "copiada" in n.status.text()


# ---------------------------------------------------------------- 0.4.2

OUTRO_CPF = "52998224725"         # fictício, com dígitos válidos


@pytest.mark.parametrize("texto,valor", [("1.500", "1500"), ("1.234.567", "1234567"), ("1.500,00", "1500.00"),
                                         ("1500", "1500"), ("10.50", "10.50"), ("0.500", "0.500"), ("R$ 2.000", "2000")])
def test_ponto_de_milhar(texto, valor):
    from nfe_sc.interface.comum import para_decimal
    assert para_decimal(texto) == Decimal(valor)


@pytest.mark.parametrize("texto", ["abc", "nan", "infinity", "1.2.3"])
def test_valor_invalido(texto):
    from nfe_sc.interface.comum import para_decimal
    with pytest.raises(ValueError):
        para_decimal(texto)


def test_rateio_de_frete_nunca_fica_negativo():
    from nfe_sc.interface.aba_emitir import ratear
    from .helpers import camiseta
    partes = [i.frete for i in ratear(Decimal("0.02"), [camiseta() for _ in range(4)], "frete")]
    assert min(partes) >= 0 and sum(partes) == Decimal("0.02")
    partes = [i.frete for i in ratear(Decimal("10"), [camiseta() for _ in range(3)], "frete")]
    assert partes == [Decimal("3.33"), Decimal("3.33"), Decimal("3.34")]


def test_trocar_o_documento_apaga_os_dados_do_cliente_anterior(janela):
    a = janela.aba_emitir
    preencher_venda(a)
    a._doc_alterado(); assert a.nome.text()                      # digitar o CPF depois do nome não apaga nada
    a.doc.setText("123"); a._doc_alterado(); assert a.nome.text()    # documento incompleto (corrigindo) também não
    a.doc.setText(OUTRO_CPF); a._doc_alterado()
    d = a.coletar().destinatario
    assert (d.documento, d.nome, d.logradouro, d.numero, d.cep, d.email) == (OUTRO_CPF, "", "", "", "", "")
    assert "trocado" in a.aviso_consulta.text()


def test_consumidor_final_so_desmarca_para_contribuinte(janela):
    a = janela.aba_emitir
    preencher_venda(a)
    assert not a.consumidor_final.isEnabled() and a.coletar().ind_final == "1"
    a.ind_ie.setCurrentIndex(a.ind_ie.findData("1")); a.consumidor_final.setChecked(False)
    dados = a.coletar(); assert dados.ind_final == "0"
    a.limpar(); assert a.consumidor_final.isChecked()
    a.carregar(dados); assert a.coletar().ind_final == "0"
    a.ind_ie.setCurrentIndex(a.ind_ie.findData("9")); assert a.coletar().ind_final == "1"


def test_tela_limpa_depois_de_autorizar_e_valor_pago_zero(janela):
    a = janela.aba_emitir
    s = SefazFalsa(); s.rota("NFeAutorizacao4", lambda i: envelope("NFeAutorizacao4", ret_envi(
        "104", "Lote processado", prot_nfe(chave_do_envio(i)))))
    janela.emissor()._sessao = s
    preencher_venda(a)
    a.pagto_valor.setText("0"); assert a.coletar().pagamentos[0].valor == 0      # zero digitado não vira o total
    a.pagto_valor.clear(); a._emitir(); esperar()
    assert a.ultimo_resultado.situacao == "autorizada", janela.avisos
    assert a.itens == [] and a.nome.text() == "" and a.doc.text() == ""


def test_limpar_depois_da_devolucao_volta_a_venda_normal(janela):
    from nfe_sc.regras import dados_devolucao
    from .helpers import venda_pf_pr
    a = janela.aba_emitir
    chave = "42261211222333000181550010000000251876543218"
    a.carregar(dados_devolucao(venda_pf_pr(), chave, 25))
    janela._trocar_empresa()                                     # reabrir a empresa não troca a natureza da devolução
    assert a.natureza.text() == "Devolucao de venda" and a.pagto.currentData() == "90"
    a.limpar()
    assert a.natureza.text() == "Venda de mercadoria" and a.pagto.currentData() == "17"
    assert a._devolucao == ("1", "1", [])


def test_numeracao_segue_o_ambiente_escolhido(janela, monkeypatch):
    from nfe_sc.interface.dialogo_empresa import DialogoEmpresa
    e = janela._empresa_atual()
    janela.banco.definir_proximo_numero(e.id, "homologacao", "1", 8)
    janela.banco.definir_proximo_numero(e.id, "producao", "1", 4)
    d = DialogoEmpresa(janela.banco, e, janela)
    assert d.proximo.value() == 8
    d.ambiente.setCurrentIndex(d.ambiente.findData("producao")); assert d.proximo.value() == 4
    d.serie.setValue(2); assert d.proximo.value() == 1
    d.serie.setValue(1); d.proximo.setValue(3)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: (
        QMessageBox.StandardButton.No if "numeração" in a[2] else QMessageBox.StandardButton.Yes))
    d._salvar()                                                  # recusou voltar a numeração: nada é gravado
    assert janela._empresa_atual().ambiente == "homologacao"
    assert janela.banco.proximo_numero(e.id, "producao", "1") == 4
    d.proximo.setValue(4); d._salvar()
    assert janela._empresa_atual().ambiente == "producao"
    assert janela.banco.proximo_numero(e.id, "producao", "1") == 4
    assert janela.banco.proximo_numero(e.id, "homologacao", "1") == 8


def test_nova_empresa_com_cnpj_repetido_nao_zera_a_numeracao(janela, monkeypatch):
    from nfe_sc.interface.dialogo_empresa import DialogoEmpresa
    e = janela._empresa_atual()
    janela.banco.definir_proximo_numero(e.id, "homologacao", "1", 8)
    d = DialogoEmpresa(janela.banco, None, janela)
    d.cnpj.setText(CNPJ); d.razao.setText("EMPRESA DE TESTE LTDA")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    d._salvar()
    assert janela.banco.proximo_numero(e.id, "homologacao", "1") == 8


def test_aba_notas_sincroniza_emitidas_do_site(janela, monkeypatch):
    from nfe_sc import importar, site
    aba = janela.aba_notas
    pedidos = []

    def falso(banco, empresa, url, codigo, ambiente, sessao=None):
        pedidos.append((url, codigo, ambiente))
        return importar.Resumo(importadas=1, ambiente=ambiente)
    monkeypatch.setattr(site, "sincronizar", falso)
    monkeypatch.setattr(site, "configuracao", lambda _e: ("https://loja.exemplo.com.br", "cod"))
    aba.botoes["Sincronizar emitidas"].click()
    esperar()
    assert pedidos == [("https://loja.exemplo.com.br", "cod", aba.ambiente.currentData())]
    assert aba.botoes["Sincronizar emitidas"].isEnabled()


def test_aba_notas_pede_o_endereco_do_site_na_primeira_vez(janela, monkeypatch):
    from PySide6.QtWidgets import QDialog
    from nfe_sc import importar, site
    from nfe_sc.interface import aba_notas
    pedidos = []

    def preencher(dialogo):
        dialogo.endereco.setText("loja.exemplo.com.br")
        dialogo.codigo.setText("codigo-de-teste")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(aba_notas.DialogoSite, "exec", preencher)
    monkeypatch.setattr(site, "sincronizar",
                        lambda b, e, url, cod, amb, sessao=None: pedidos.append((url, cod)) or importar.Resumo())
    janela.aba_notas._sincronizar_emitidas()
    esperar()
    assert pedidos == [("https://loja.exemplo.com.br", "codigo-de-teste")]
    assert site.configuracao(janela._empresa_atual()) == pedidos[0]


def test_cadastro_guarda_os_dados_do_simples(janela):
    from nfe_sc.interface.dialogo_empresa import DialogoEmpresa
    e = janela._empresa_atual()
    d = DialogoEmpresa(janela.banco, e, janela)
    assert d.ativ_sn.currentData() == "01"                      # padrão: revenda/venda de mercadoria
    d.ativ_sn.setCurrentIndex(d.ativ_sn.findData("")); d.p_ibs.setText(" 0,5 "); d.p_cbs.setText("1,2")
    d._salvar()
    g = janela.banco.empresa(e.id)
    assert (g.c_ativ_sn, g.p_ibs_sn, g.p_cbs_sn) == ("", "0,5", "1,2")
