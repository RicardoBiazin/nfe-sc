"""Aba "Cadastros": produtos (para preencher itens rápido) e clientes já usados."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLineEdit,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ..banco import Banco, Produto
from ..chave import so_digitos
from ..modelos import CSOSN
from .comum import moeda, para_decimal
from .dialogo_item import ORIGENS, TIPOS


def _combo(opcoes, atual) -> QComboBox:
    c = QComboBox()
    for v, r in opcoes:
        c.addItem(r, v)
    c.setCurrentIndex(max(c.findData(atual), 0))
    return c


class DialogoProduto(QDialog):
    def __init__(self, p: Produto | None = None, pai=None):
        super().__init__(pai)
        self.setWindowTitle("Produto")
        self.produto: Produto | None = None
        p = p or Produto(codigo="")
        self.codigo = QLineEdit(p.codigo); self.codigo.setReadOnly(bool(p.id))
        self.descricao = QLineEdit(p.descricao); self.ncm = QLineEdit(p.ncm)
        self.unidade = QLineEdit(p.unidade); self.valor = QLineEdit(p.valor_unit.replace(".", ","))
        self.origem = _combo(ORIGENS, p.origem)
        self.csosn = _combo([(k, f"{k} - {v}") for k, v in CSOSN.items()], p.csosn)
        self.tipo = _combo(TIPOS, p.tipo)
        self.cest = QLineEdit(p.cest); self.ean = QLineEdit("" if p.ean == "SEM GTIN" else p.ean)
        f = QFormLayout()
        for rot, w in (("Código", self.codigo), ("Descrição", self.descricao), ("NCM", self.ncm),
                       ("Unidade", self.unidade), ("Valor unitário (R$)", self.valor),
                       ("Origem do produto", self.tipo), ("Origem da mercadoria", self.origem),
                       ("CSOSN", self.csosn), ("CEST", self.cest), ("GTIN", self.ean)):
            f.addRow(rot, w)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self); lay.addLayout(f); lay.addWidget(bb)
        self._id = p.id

    def _ok(self):
        try:
            valor = para_decimal(self.valor.text())
        except ValueError as erro:
            QMessageBox.warning(self, "Produto", str(erro)); return
        ncm = so_digitos(self.ncm.text())
        if not self.codigo.text().strip() or not self.descricao.text().strip() or len(ncm) != 8:
            QMessageBox.warning(self, "Produto", "Informe código, descrição e NCM com 8 dígitos.")
            return
        self.produto = Produto(
            codigo=self.codigo.text().strip(), descricao=self.descricao.text().strip(), ncm=ncm,
            cest=so_digitos(self.cest.text()), unidade=self.unidade.text().strip().upper() or "UN",
            valor_unit=str(valor), origem=self.origem.currentData(), csosn=self.csosn.currentData(),
            tipo=self.tipo.currentData(), ean=so_digitos(self.ean.text()) or "SEM GTIN", id=self._id)
        self.accept()


class AbaCadastros(QWidget):
    def __init__(self, banco: Banco):
        super().__init__()
        self.banco = banco
        abas = QTabWidget()

        self.t_prod = QTableWidget(0, 6)
        self.t_prod.setHorizontalHeaderLabels(["Código", "Descrição", "NCM", "Un.", "Valor", "CSOSN"])
        self.t_prod.horizontalHeader().setStretchLastSection(True)
        self.t_prod.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.t_prod.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.t_prod.doubleClicked.connect(self._editar_produto)
        w = QWidget(); v = QVBoxLayout(w); v.addWidget(self.t_prod)
        l = QHBoxLayout()
        for rot, fn in (("Novo produto", self._novo_produto), ("Editar", self._editar_produto),
                        ("Excluir", self._excluir_produto)):
            b = QPushButton(rot); b.clicked.connect(fn); l.addWidget(b)
        l.addStretch(1); v.addLayout(l)
        abas.addTab(w, "Produtos")

        self.t_cli = QTableWidget(0, 5)
        self.t_cli.setHorizontalHeaderLabels(["CPF/CNPJ", "Nome", "UF", "Município", "E-mail"])
        self.t_cli.horizontalHeader().setStretchLastSection(True)
        self.t_cli.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.t_cli.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        w = QWidget(); v = QVBoxLayout(w); v.addWidget(self.t_cli)
        l = QHBoxLayout(); b = QPushButton("Excluir cliente"); b.clicked.connect(self._excluir_cliente)
        l.addWidget(b); l.addStretch(1); v.addLayout(l)
        abas.addTab(w, "Clientes")
        lay = QVBoxLayout(self); lay.addWidget(abas)
        self.recarregar()

    def recarregar(self):
        self.produtos = self.banco.produtos()
        self.t_prod.setRowCount(len(self.produtos))
        for r, p in enumerate(self.produtos):
            for c, txt in enumerate((p.codigo, p.descricao, p.ncm, p.unidade, moeda(p.valor_unit), p.csosn)):
                self.t_prod.setItem(r, c, QTableWidgetItem(txt))
        self.clientes = self.banco.clientes()
        self.t_cli.setRowCount(len(self.clientes))
        for r, c in enumerate(self.clientes):
            for j, txt in enumerate((c.documento, c.nome, c.uf, c.municipio, c.email)):
                self.t_cli.setItem(r, j, QTableWidgetItem(txt))

    def _novo_produto(self):
        d = DialogoProduto(pai=self)
        if d.exec() and d.produto:
            self.banco.salvar_produto(d.produto); self.recarregar()

    def _editar_produto(self, *_):
        i = self.t_prod.currentRow()
        if i < 0:
            return
        d = DialogoProduto(self.produtos[i], pai=self)
        if d.exec() and d.produto:
            self.banco.salvar_produto(d.produto); self.recarregar()

    def _excluir_produto(self):
        i = self.t_prod.currentRow()
        if i >= 0 and QMessageBox.question(self, "Produto", "Excluir este produto?") == QMessageBox.StandardButton.Yes:
            self.banco.excluir_produto(self.produtos[i].codigo); self.recarregar()

    def _excluir_cliente(self):
        i = self.t_cli.currentRow()
        if i >= 0 and QMessageBox.question(self, "Cliente", "Excluir este cliente do cadastro?") == QMessageBox.StandardButton.Yes:
            self.banco.excluir_cliente(self.clientes[i].documento); self.recarregar()
