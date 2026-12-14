"""Item da NF-e: produto (do cadastro ou digitado), CFOP, CSOSN e valores."""
from __future__ import annotations

import zlib
from decimal import Decimal

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
                               QMessageBox, QVBoxLayout)

from ..banco import Banco, Produto
from ..chave import so_digitos
from ..modelos import CSOSN, Item
from ..regras import cfop_sugerido
from .comum import para_decimal

ORIGENS = [("0", "0 - Nacional"), ("1", "1 - Estrangeira, importação direta"),
           ("2", "2 - Estrangeira, adquirida no mercado interno"),
           ("3", "3 - Nacional, importação entre 40% e 70%"), ("4", "4 - Nacional, processos básicos"),
           ("5", "5 - Nacional, importação até 40%"), ("6", "6 - Estrangeira, sem similar nacional"),
           ("7", "7 - Estrangeira, sem similar (mercado interno)"), ("8", "8 - Nacional, importação acima de 70%")]
TIPOS = [("revenda", "Revenda (comprei pronto)"), ("producao", "Produção própria")]


def _combo(opcoes, atual) -> QComboBox:
    c = QComboBox()
    for v, r in opcoes:
        c.addItem(r, v)
    c.setCurrentIndex(max(c.findData(atual), 0))
    return c


class DialogoItem(QDialog):
    """`id_dest` e `ind_ie_dest` (da nota) servem para sugerir o CFOP certo."""

    def __init__(self, banco: Banco, id_dest: str = "2", ind_ie_dest: str = "9",
                 item: Item | None = None, pai=None):
        super().__init__(pai)
        self.banco = banco
        self.id_dest, self.ind_ie_dest = id_dest, ind_ie_dest
        self.item: Item | None = None
        self.setWindowTitle("Item da NF-e")
        self.resize(520, 520)
        i = item
        f = QFormLayout()
        self.produto = QComboBox(); self.produto.addItem("(digitar um produto novo)", "")
        for p in banco.produtos():
            self.produto.addItem(f"{p.codigo} - {p.descricao}", p.codigo)
        self.produto.currentIndexChanged.connect(self._escolher_produto)
        self.codigo = QLineEdit(i.codigo if i else "")
        self.descricao = QLineEdit(i.descricao if i else "")
        self.ncm = QLineEdit(i.ncm if i else ""); self.ncm.setPlaceholderText("8 dígitos, ex.: 61091000")
        self.tipo = _combo(TIPOS, "revenda")
        self.tipo.currentIndexChanged.connect(self._sugerir_cfop)
        self.cfop = QLineEdit(i.cfop if i else cfop_sugerido("revenda", id_dest, ind_ie_dest))
        self.unidade = QLineEdit(i.unidade if i else "UN")
        self.quantidade = QLineEdit(f"{i.quantidade}".replace(".", ",") if i else "1")
        self.valor = QLineEdit(f"{i.valor_unit}".replace(".", ",") if i else "")
        self.desconto = QLineEdit(f"{i.desconto}".replace(".", ",") if i and i.desconto else "")
        self.origem = _combo(ORIGENS, i.origem if i else "0")
        self.csosn = _combo([(k, f"{k} - {v}") for k, v in CSOSN.items()], i.csosn if i else "102")
        self.csosn.currentIndexChanged.connect(self._csosn_mudou)
        self.p_cred = QLineEdit(f"{i.p_cred_sn}".replace(".", ",") if i and i.p_cred_sn else "")
        self.p_cred.setPlaceholderText("% de crédito do Simples (só CSOSN 101)")
        self.cest = QLineEdit(i.cest if i else ""); self.cest.setPlaceholderText("7 dígitos, se houver")
        self.ean = QLineEdit(i.ean if i and i.ean != "SEM GTIN" else "")
        self.ean.setPlaceholderText("código de barras, ou vazio = SEM GTIN")
        self.salvar_produto = QCheckBox("Guardar no cadastro de produtos")
        for rot, w in (("Produto cadastrado", self.produto), ("Código", self.codigo),
                       ("Descrição", self.descricao), ("NCM", self.ncm), ("Origem do produto", self.tipo),
                       ("CFOP", self.cfop), ("Unidade", self.unidade), ("Quantidade", self.quantidade),
                       ("Valor unitário (R$)", self.valor), ("Desconto (R$)", self.desconto),
                       ("Origem da mercadoria", self.origem), ("CSOSN", self.csosn),
                       ("Crédito Simples (%)", self.p_cred), ("CEST", self.cest), ("GTIN", self.ean)):
            f.addRow(rot, w)
        f.addRow(self.salvar_produto)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.accepted.connect(self._ok); botoes.rejected.connect(self.reject)
        lay = QVBoxLayout(self); lay.addLayout(f); lay.addWidget(botoes)
        self._csosn_mudou()

    def _sugerir_cfop(self):
        self.cfop.setText(cfop_sugerido(self.tipo.currentData(), self.id_dest, self.ind_ie_dest))

    def _csosn_mudou(self):
        self.p_cred.setEnabled(self.csosn.currentData() == "101")

    def _escolher_produto(self):
        p = self.banco.produto(self.produto.currentData() or "")
        if not p:
            return
        self.codigo.setText(p.codigo); self.descricao.setText(p.descricao); self.ncm.setText(p.ncm)
        self.unidade.setText(p.unidade); self.valor.setText(p.valor_unit.replace(".", ","))
        self.origem.setCurrentIndex(max(self.origem.findData(p.origem), 0))
        self.csosn.setCurrentIndex(max(self.csosn.findData(p.csosn), 0))
        self.tipo.setCurrentIndex(max(self.tipo.findData(p.tipo), 0))
        self.cest.setText(p.cest); self.ean.setText("" if p.ean == "SEM GTIN" else p.ean)
        self._sugerir_cfop()

    def _ok(self):
        try:
            item = Item(
                codigo=self.codigo.text().strip(), descricao=self.descricao.text().strip(),
                ncm=so_digitos(self.ncm.text()), cfop=so_digitos(self.cfop.text()),
                quantidade=para_decimal(self.quantidade.text()), valor_unit=para_decimal(self.valor.text()),
                unidade=self.unidade.text().strip().upper() or "UN", origem=self.origem.currentData(),
                csosn=self.csosn.currentData(), cest=so_digitos(self.cest.text()),
                ean=so_digitos(self.ean.text()) or "SEM GTIN",
                desconto=para_decimal(self.desconto.text()),
                p_cred_sn=para_decimal(self.p_cred.text()) if self.csosn.currentData() == "101" else Decimal(0))
        except ValueError as erro:
            QMessageBox.warning(self, "Item", str(erro))
            return
        if not item.codigo:
            item.codigo = str(zlib.crc32(item.descricao.encode()) % 10**6)
        if not item.descricao or len(item.ncm) != 8 or item.quantidade <= 0 or item.valor_unit <= 0:
            QMessageBox.warning(self, "Item", "Informe descrição, NCM (8 dígitos), quantidade e valor "
                                "unitário maiores que zero.")
            return
        if self.salvar_produto.isChecked():
            self.banco.salvar_produto(Produto(
                codigo=item.codigo, descricao=item.descricao, ncm=item.ncm, cest=item.cest,
                unidade=item.unidade, valor_unit=str(item.valor_unit), origem=item.origem,
                csosn=item.csosn, tipo=self.tipo.currentData(), ean=item.ean))
        self.item = item
        self.accept()
