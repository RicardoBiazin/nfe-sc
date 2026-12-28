"""Janela principal."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from .. import VERSAO, cofre
from ..banco import Banco
from ..config import pasta_base
from ..servico import Emissor
from . import temas
from .aba_cadastros import AbaCadastros
from .aba_emitir import AbaEmitir
from .aba_notas import AbaNotas
from .comum import em_segundo_plano, mostrar_erro
from .dialogo_empresa import DialogoEmpresa

AUTOR = "Ricardo Biazin"
SITE_AUTOR = "https://biazin.com.br/"
URL_PROJETO = "https://github.com/RicardoBiazin/nfe-sc"


def icone() -> QIcon:
    return QIcon(str(pasta_base() / "recursos" / "icone.png"))


class Janela(QMainWindow):
    def __init__(self, banco: Banco | None = None):
        super().__init__()
        self.banco = banco or Banco()
        self._emissor: Emissor | None = None
        self.setWindowTitle(f"NFe SC {VERSAO}")
        self.setWindowIcon(icone())
        self.resize(1200, 780)

        self.empresas = QComboBox(); self.empresas.setMinimumWidth(380)
        self.empresas.currentIndexChanged.connect(self._trocar_empresa)
        self.selo = QLabel(); self.selo.setMargin(4)
        bt_nova = QPushButton("Nova empresa"); bt_nova.clicked.connect(self._nova)
        bt_editar = QPushButton("Configurar empresa"); bt_editar.clicked.connect(self._editar)
        topo = QHBoxLayout()
        topo.addWidget(QLabel("Empresa:")); topo.addWidget(self.empresas)
        topo.addWidget(bt_editar); topo.addWidget(bt_nova); topo.addStretch(1); topo.addWidget(self.selo)

        self.abas = QTabWidget()
        self.aba_emitir = AbaEmitir(self.banco, self.emissor)
        self.aba_notas = AbaNotas(self.banco, self.emissor, self._empresa_atual)
        self.aba_cadastros = AbaCadastros(self.banco)
        self.aba_emitir.obter_empresa = self._empresa_atual
        self.aba_emitir.emitida.connect(
            lambda: self.aba_notas.mostrar_ambiente(self._empresa_atual().ambiente) or self.abas.setCurrentIndex(1))
        self.aba_notas.duplicar.connect(self._duplicar)
        self.abas.addTab(self.aba_emitir, "Emitir NF-e")
        self.abas.addTab(self.aba_notas, "Notas")
        self.abas.addTab(self.aba_cadastros, "Cadastros")
        self.abas.currentChanged.connect(self._aba_mudou)

        central = QWidget(); lay = QVBoxLayout(central)
        lay.addLayout(topo); lay.addWidget(self.abas)
        self.setCentralWidget(central)

        menu_tema = self.menuBar().addMenu("Tema")
        grupo = QActionGroup(self)
        atual = temas.tema_salvo()
        self.acoes_tema = {}
        for nome, (rotulo, _cores) in temas.TEMAS.items():
            a = QAction(rotulo, self, checkable=True, checked=nome == atual)
            a.triggered.connect(lambda _c=False, n=nome: temas.aplicar(n, salvar=True))
            grupo.addAction(a); menu_tema.addAction(a)
            self.acoes_tema[nome] = a
        menu_srv = self.menuBar().addMenu("SEFAZ")
        menu_srv.addAction("Status do serviço", self._status)
        menu_srv.addAction("Inutilizar numeração…", self._inutilizar)
        site_acao = QAction("Site de vendas…", self); site_acao.triggered.connect(lambda: self.aba_notas.configurar_site())
        self.menuBar().addAction(site_acao)
        sobre = QAction("Sobre", self); sobre.triggered.connect(self._sobre)
        self.menuBar().addAction(sobre)
        self._carregar_empresas()

    # ------------------------------------------------------------ empresas
    def _carregar_empresas(self, selecionar_id: int | None = None):
        self.empresas.blockSignals(True)
        self.empresas.clear()
        for e in self.banco.empresas():
            self.empresas.addItem(f"{e.razao or '(sem nome)'} — {e.cnpj}", e.id)
        self.empresas.blockSignals(False)
        if selecionar_id is not None:
            self.empresas.setCurrentIndex(max(self.empresas.findData(selecionar_id), 0))
        self._trocar_empresa()

    def _empresa_atual(self):
        id_ = self.empresas.currentData()
        return self.banco.empresa(id_) if id_ is not None else None

    def _trocar_empresa(self, *_):
        self._emissor = None
        e = self._empresa_atual()
        if not e:
            self.selo.setText("Cadastre uma empresa"); self.selo.setStyleSheet("")
        elif e.ambiente == "producao":
            self.selo.setText("  PRODUÇÃO  ")
            self.selo.setStyleSheet("background:#b3261e; color:white; font-weight:bold; border-radius:4px")
        else:
            self.selo.setText("  HOMOLOGAÇÃO (testes)  ")
            self.selo.setStyleSheet("background:#f2b705; color:black; font-weight:bold; border-radius:4px")
        self.aba_emitir.preencher_padroes(e)
        self.aba_notas.mostrar_ambiente(e.ambiente if e else "homologacao")

    def _nova(self):
        d = DialogoEmpresa(self.banco, None, self)
        d.exec()
        if d.e.id:                       # a empresa pode ter sido gravada ao importar o certificado
            self._carregar_empresas(d.e.id)

    def _editar(self):
        e = self._empresa_atual()
        if not e:
            self._nova(); return
        d = DialogoEmpresa(self.banco, e, self)
        if d.exec():
            self._carregar_empresas(d.e.id)
        else:
            self._emissor = None         # o certificado pode ter mudado antes do Cancelar

    def emissor(self, silencioso: bool = False) -> Emissor | None:
        if self._emissor and self._emissor.empresa.id == self.empresas.currentData():
            return self._emissor
        e = self._empresa_atual()
        if not e:
            if not silencioso:
                QMessageBox.information(self, "NFe SC", "Cadastre uma empresa primeiro (botão 'Nova empresa').")
            return None
        try:
            self._emissor = Emissor(self.banco, e, cofre.certificado_ativo(self.banco, e))
        except ValueError as erro:
            if not silencioso:
                QMessageBox.warning(self, "Certificado", str(erro))
            return None
        return self._emissor

    def _aba_mudou(self, i: int):
        if i == 1:
            self.aba_notas.recarregar()
        elif i == 2:
            self.aba_cadastros.recarregar()

    def _duplicar(self, dados):
        self.aba_emitir.carregar(dados)
        self.abas.setCurrentIndex(0)

    # ------------------------------------------------------------ SEFAZ
    def _status(self):
        em = self.emissor()
        if not em:
            return
        em_segundo_plano(em.status, lambda r: QMessageBox.information(
            self, "Status do serviço", f"{r[0]} - {r[1]}\n\nAmbiente: {em.amb.rotulo}"),
            lambda e: mostrar_erro(self, e, "Status do serviço"))

    def _inutilizar(self):
        em = self.emissor()
        if not em:
            return
        ini, ok = QInputDialog.getInt(self, "Inutilizar numeração", "Primeiro número da faixa:", 1, 1, 999999999)
        if not ok:
            return
        fim, ok = QInputDialog.getInt(self, "Inutilizar numeração", "Último número da faixa:", ini, ini, 999999999)
        if not ok:
            return
        just, ok = QInputDialog.getText(self, "Inutilizar numeração", "Justificativa (15 a 255 caracteres):")
        if not ok:
            return
        em_segundo_plano(lambda: em.inutilizar(ini, fim, just), lambda r: QMessageBox.information(
            self, "Inutilização", f"{r[0]} - {r[1]}"), lambda e: mostrar_erro(self, e, "Inutilização"))

    def _sobre(self):
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Sobre")
        caixa.setIconPixmap(icone().pixmap(72, 72))
        caixa.setTextFormat(Qt.TextFormat.RichText)
        caixa.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        caixa.setText(
            f"<b>NFe SC {VERSAO}</b><br><br>Emissão de NF-e (modelo 55, leiaute 4.00) para Santa "
            "Catarina, direto na SEFAZ (SVRS), para Simples Nacional e MEI.<br><br>"
            f"Criado por <b>{AUTOR}</b> · <a href=\"{SITE_AUTOR}\">biazin.com.br</a><br>"
            f"Projeto: <a href=\"{URL_PROJETO}\">{URL_PROJETO}</a><br>"
            "Código aberto, licença AGPL-3.0. DANFE: BrazilFiscalReport (LGPL).")
        caixa.exec()


def registrar_falhas(pasta=None):
    """O .exe não tem console: erro sem tratamento e queda do processo vão para falhas.log."""
    import datetime as dt
    import faulthandler
    import threading
    import traceback
    from ..config import pasta_dados
    caminho = (pasta or pasta_dados()) / "falhas.log"
    try:
        grande = caminho.exists() and caminho.stat().st_size > 512_000
        log = open(caminho, "w" if grande else "a", encoding="utf-8")
    except OSError:
        return None
    log.write(f"\n=== {dt.datetime.now():%Y-%m-%d %H:%M:%S} aberto NFe SC {VERSAO}\n")
    log.flush()
    faulthandler.enable(log, all_threads=True)

    def gancho(tipo, valor, tb):
        log.write(f"--- {dt.datetime.now():%Y-%m-%d %H:%M:%S} erro sem tratamento\n")
        traceback.print_exception(tipo, valor, tb, file=log)
        log.flush()
    sys.excepthook = gancho
    threading.excepthook = lambda a: gancho(a.exc_type, a.exc_value, a.exc_traceback)
    return caminho


def executar() -> int:
    registrar_falhas()
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Biazin.NFeSC")
        except (AttributeError, OSError):
            pass
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("NFe SC")
    app.setStyle("Fusion")
    temas.aplicar(temas.tema_salvo(), app)
    app.setWindowIcon(icone())
    j = Janela()
    j.show()
    return app.exec()
