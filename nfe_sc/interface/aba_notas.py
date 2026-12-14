"""Aba "Notas": lista, DANFE, XML, reconsulta, cancelamento, carta de correção e duplicar."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..banco import Banco, Empresa
from ..config import AMBIENTES, pasta_dados
from ..modelos import DadosNota, dados_de_json
from ..servico import Emissor
from .comum import data_br, em_segundo_plano, moeda, mostrar_erro

SITUACOES = ["autorizada", "cancelada", "rejeitada", "denegada", "indefinida", "pendente"]
CORES = {"autorizada": "#2e9b4d", "cancelada": "#8a8f98", "rejeitada": "#d9483b", "denegada": "#d9483b",
         "indefinida": "#d08a1a", "pendente": "#d08a1a"}
COLUNAS = [("Situação", "situacao"), ("Nº", "n_nf"), ("Série", "serie"), ("Emissão", "dh_emissao"),
           ("Destinatário", "dest_nome"), ("UF", "dest_uf"), ("Valor", "v_nf"), ("Protocolo", "protocolo"),
           ("Mensagem", "mensagem")]


class AbaNotas(QWidget):
    duplicar = Signal(object)

    def __init__(self, banco: Banco, obter_emissor: Callable[..., Emissor | None],
                 obter_empresa: Callable[[], Empresa | None]):
        super().__init__()
        self.banco = banco
        self.obter_emissor = obter_emissor
        self.obter_empresa = obter_empresa
        self.linhas: list = []

        self.ambiente = QComboBox()
        for a in AMBIENTES.values():
            self.ambiente.addItem(a.rotulo, a.nome)
        self.situacao = QComboBox(); self.situacao.addItem("Todas", "")
        for s in SITUACOES:
            self.situacao.addItem(s.capitalize(), s)
        self.busca = QLineEdit(); self.busca.setPlaceholderText("buscar nome, CPF/CNPJ, número ou chave")
        self.busca.returnPressed.connect(self.recarregar)
        for w in (self.ambiente, self.situacao):
            w.currentIndexChanged.connect(self.recarregar)
        topo = QHBoxLayout()
        topo.addWidget(QLabel("Ambiente")); topo.addWidget(self.ambiente)
        topo.addWidget(QLabel("Situação")); topo.addWidget(self.situacao)
        topo.addWidget(self.busca, 1)
        bt = QPushButton("Buscar"); bt.clicked.connect(self.recarregar); topo.addWidget(bt)

        self.tabela = QTableWidget(0, len(COLUNAS))
        self.tabela.setHorizontalHeaderLabels([c[0] for c in COLUNAS])
        self.tabela.horizontalHeader().setStretchLastSection(True)
        self.tabela.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabela.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tabela.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.botoes: dict[str, QPushButton] = {}
        linha = QHBoxLayout()
        for rot, fn in (("DANFE (PDF)", self._danfe), ("Salvar XML", self._salvar_xml),
                        ("Reconsultar", self._reconsultar), ("Duplicar nota", self._duplicar),
                        ("Cancelar NF-e", self._cancelar), ("Carta de correção", self._carta)):
            b = QPushButton(rot); b.clicked.connect(fn); linha.addWidget(b); self.botoes[rot] = b
        linha.addStretch(1)
        self.status = QLabel()
        raiz = QVBoxLayout(self)
        raiz.addLayout(topo); raiz.addWidget(self.tabela, 1); raiz.addLayout(linha); raiz.addWidget(self.status)

    # ------------------------------------------------------------ lista
    def mostrar_ambiente(self, nome: str):
        self.ambiente.blockSignals(True)
        self.ambiente.setCurrentIndex(max(self.ambiente.findData(nome), 0))
        self.ambiente.blockSignals(False)
        self.recarregar()

    def recarregar(self, *_):
        emp = self.obter_empresa()
        self.linhas = self.banco.notas(emp.id, self.ambiente.currentData(), self.situacao.currentData(),
                                       self.busca.text().strip()) if emp else []
        self.tabela.setRowCount(len(self.linhas))
        for r, n in enumerate(self.linhas):
            for c, (_, campo) in enumerate(COLUNAS):
                v = n[campo]
                if campo == "v_nf":
                    txt = moeda(v)
                elif campo == "dh_emissao":
                    txt = data_br(v)
                else:
                    txt = "" if v is None else str(v)
                it = QTableWidgetItem(txt)
                if campo == "situacao":
                    it.setForeground(QColor(CORES.get(n["situacao"], "#888")))
                if campo in ("n_nf", "v_nf"):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if campo == "mensagem":
                    it.setToolTip(txt)
                self.tabela.setItem(r, c, it)
        autorizadas = sum(float(n["v_nf"]) for n in self.linhas if n["situacao"] == "autorizada")
        self.status.setText(f"{len(self.linhas)} nota(s). Autorizadas: R$ {moeda(autorizadas)}")

    def _selecionada(self):
        i = self.tabela.currentRow()
        if i < 0 or i >= len(self.linhas):
            QMessageBox.information(self, "Notas", "Selecione uma nota na lista.")
            return None
        return self.banco.nota(self.linhas[i]["id"])

    # ------------------------------------------------------------ ações
    def _danfe(self):
        n = self._selecionada()
        if not n:
            return
        if not n["proc_xml"]:
            QMessageBox.information(self, "DANFE", "Só há DANFE depois que a NF-e é autorizada.")
            return
        em = self.obter_emissor(silencioso=True)
        pasta = pasta_dados() / "danfe"
        pasta.mkdir(exist_ok=True)
        destino = pasta / f"DANFE_{n['serie']}_{n['n_nf']}.pdf"

        def gerar():
            from ..danfe import gerar_danfe
            pdf = gerar_danfe(bytes(n["proc_xml"]), cancelada=n["situacao"] == "cancelada")
            destino.write_bytes(pdf)
            return destino
        em_segundo_plano(gerar, lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))),
                         lambda e: mostrar_erro(self, e, "DANFE"))

    def _salvar_xml(self):
        n = self._selecionada()
        if not n:
            return
        xml = n["proc_xml"] or n["nfe_xml"]
        if not xml:
            return
        sufixo = "" if n["proc_xml"] else "_sem_protocolo"
        arq, _ = QFileDialog.getSaveFileName(self, "Salvar XML", f"NFe_{n['chave'] or n['n_nf']}{sufixo}.xml",
                                             "XML (*.xml)")
        if arq:
            dados = bytes(xml)
            if not dados.startswith(b"<?xml"):
                dados = b'<?xml version="1.0" encoding="UTF-8"?>' + dados
            with open(arq, "wb") as f:
                f.write(dados)

    def _com_emissor(self, funcao, titulo: str, ok):
        em = self.obter_emissor()
        if not em:
            return
        for b in self.botoes.values():
            b.setEnabled(False)

        def volta(r):
            for b in self.botoes.values():
                b.setEnabled(True)
            self.recarregar()
            ok(r)

        def falhou(e):
            for b in self.botoes.values():
                b.setEnabled(True)
            mostrar_erro(self, e, titulo)
        em_segundo_plano(lambda: funcao(em), volta, falhou)

    def _reconsultar(self):
        n = self._selecionada()
        if not n:
            return
        self._com_emissor(lambda em: em.reconsultar(n["id"]), "Reconsultar",
                          lambda r: QMessageBox.information(
                              self, "Reconsulta", f"Situação: {r.situacao}\n{r.mensagem or ''}".strip()))

    def _cancelar(self):
        n = self._selecionada()
        if not n:
            return
        if n["situacao"] != "autorizada":
            QMessageBox.information(self, "Cancelar", "Só dá para cancelar nota autorizada.")
            return
        texto, ok = QInputDialog.getMultiLineText(
            self, "Cancelar NF-e", f"Justificativa do cancelamento da NF-e nº {n['n_nf']} "
            "(de 15 a 255 caracteres). O prazo costuma ser de 24 horas após a autorização:")
        if not ok:
            return
        self._com_emissor(lambda em: em.cancelar(n["id"], texto), "Cancelar NF-e",
                          lambda r: QMessageBox.information(
                              self, "Cancelamento", f"{r.situacao.capitalize()}.\n{r.mensagem or ''}".strip()))

    def _carta(self):
        n = self._selecionada()
        if not n:
            return
        if n["situacao"] != "autorizada":
            QMessageBox.information(self, "Carta de correção", "Só dá para corrigir nota autorizada.")
            return
        texto, ok = QInputDialog.getMultiLineText(
            self, "Carta de correção", "O que está errado e qual é o correto (de 15 a 1000 caracteres).\n"
            "Não corrige valores, quantidades, destinatário nem datas:")
        if not ok:
            return
        self._com_emissor(lambda em: em.carta_correcao(n["id"], texto), "Carta de correção",
                          lambda r: QMessageBox.information(self, "Carta de correção", r.mensagem or r.c_stat))

    def _duplicar(self):
        n = self._selecionada()
        if not n:
            return
        if not n["dados_json"]:
            QMessageBox.information(self, "Duplicar", "Essa nota não guardou os dados originais.")
            return
        d: DadosNota = dados_de_json(n["dados_json"])
        self.duplicar.emit(d)
