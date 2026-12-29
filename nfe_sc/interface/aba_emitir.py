"""Aba "Emitir NF-e": destinatário, itens, operação, frete e pagamento."""
from __future__ import annotations

import dataclasses
from decimal import Decimal
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QFileDialog)

from .. import consultas
from ..banco import Banco, Cliente, Empresa
from ..chave import cnpj_valido, cpf_valido, limpar_doc, so_digitos
from ..modelos import (IND_IE_DEST, MEIOS_PAGAMENTO, MODALIDADES_FRETE, PRESENCAS, DadosNota, Destinatario,
                       Item, Pagamento, Transporte, q2)
from ..regras import destino
from ..servico import Emissor, ErroValidacao
from ..tabelas import UF_POR_CODIGO, municipios_da_uf
from .comum import em_segundo_plano, moeda, mostrar_erro, para_decimal
from .dialogo_item import DialogoItem

UFS = sorted(UF_POR_CODIGO.values())


def _combo(opcoes, atual=None) -> QComboBox:
    c = QComboBox()
    for v, r in opcoes:
        c.addItem(r, v)
    if atual is not None:
        c.setCurrentIndex(max(c.findData(atual), 0))
    return c


def ratear(valor: Decimal, itens: list[Item], campo: str) -> list[Item]:
    """Distribui `valor` (ex.: frete) entre os itens, proporcional ao valor de cada um."""
    total = sum((i.valor_produto for i in itens), Decimal(0))
    if not valor or total <= 0:
        return itens
    saida, restante = [], q2(valor)
    for n, i in enumerate(itens):
        # min: arredondar para cima em muitos itens não pode deixar frete negativo no último
        parte = restante if n == len(itens) - 1 else min(q2(valor * i.valor_produto / total), restante)
        saida.append(dataclasses.replace(i, **{campo: parte}))
        restante -= parte
    return saida


class AbaEmitir(QWidget):
    emitida = Signal()

    def __init__(self, banco: Banco, obter_emissor: Callable[..., Emissor | None]):
        super().__init__()
        self.banco = banco
        self.obter_emissor = obter_emissor
        self.obter_empresa: Callable[[], Empresa | None] = lambda: None
        self.itens: list[Item] = []
        self._cep_consultado = ""
        self._doc_dos_dados = ""         # CPF/CNPJ de quem são o nome e o endereço que estão na tela
        self.ultimo_resultado = None

        # ---------------- destinatário
        self.busca = QComboBox(); self.busca.setEditable(True)
        self.busca.lineEdit().setPlaceholderText("Buscar cliente já usado: digite nome ou CPF/CNPJ")
        self.busca.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.busca.activated.connect(self._escolher_cliente)
        self.doc = QLineEdit(); self.doc.setPlaceholderText("CPF (11) ou CNPJ (14)")
        self.doc.editingFinished.connect(self._doc_alterado)
        self.bt_cnpj = QPushButton("Consultar CNPJ"); self.bt_cnpj.clicked.connect(lambda: self._consultar_cnpj(True))
        self.nome = QLineEdit()
        self.ind_ie = _combo(list(IND_IE_DEST.items()), "9"); self.ind_ie.setCurrentIndex(self.ind_ie.findData("9"))
        self.ind_ie.currentIndexChanged.connect(self._atualizar_tipo)
        self.ie = QLineEdit()
        self.consumidor_final = QCheckBox("Consumidor final (desmarque se o cliente compra para revender)")
        self.consumidor_final.setChecked(True)
        self.cep = QLineEdit(); self.cep.setPlaceholderText("digite o CEP: o endereço vem sozinho")
        self.cep.editingFinished.connect(self._consultar_cep)
        self.logradouro = QLineEdit(); self.numero = QLineEdit(); self.complemento = QLineEdit()
        self.bairro = QLineEdit()
        self.uf = QComboBox(); self.uf.addItems(UFS); self.uf.setCurrentText("SC")
        self.municipio = QComboBox()
        self.uf.currentTextChanged.connect(self._carregar_municipios)
        self.fone = QLineEdit(); self.email = QLineEdit()
        self.guardar_cliente = QCheckBox("Guardar no cadastro de clientes"); self.guardar_cliente.setChecked(True)
        self.aviso_consulta = QLabel(); self.aviso_consulta.setStyleSheet("color: #8a8f98;")
        g = QGroupBox("Destinatário"); f = QFormLayout(g)
        f.addRow("Buscar", self.busca)
        l = QHBoxLayout(); l.addWidget(self.doc); l.addWidget(self.bt_cnpj)
        f.addRow("CPF/CNPJ", l); f.addRow("", self.aviso_consulta)
        f.addRow("Nome / razão social", self.nome)
        f.addRow("Contribuinte de ICMS", self.ind_ie); f.addRow("Inscrição estadual", self.ie)
        f.addRow("", self.consumidor_final)
        f.addRow("CEP", self.cep); f.addRow("Logradouro", self.logradouro)
        f.addRow("Número", self.numero); f.addRow("Complemento", self.complemento)
        f.addRow("Bairro", self.bairro)
        l = QHBoxLayout(); l.addWidget(self.uf); l.addWidget(self.municipio, 1)
        f.addRow("UF / Município", l)
        f.addRow("Telefone", self.fone); f.addRow("E-mail", self.email)
        f.addRow(self.guardar_cliente)
        self.g_dest = g

        # ---------------- itens
        self.tab = QTableWidget(0, 8)
        self.tab.setHorizontalHeaderLabels(["Código", "Descrição", "NCM", "CFOP", "CSOSN", "Qtd", "Unitário", "Total"])
        self.tab.horizontalHeader().setStretchLastSection(True)
        self.tab.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tab.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tab.setMinimumHeight(140)
        self.tab.doubleClicked.connect(self._editar_item)
        bts = QHBoxLayout()
        for rot, fn in (("Adicionar item", self._novo_item), ("Editar", self._editar_item),
                        ("Remover", self._remover_item)):
            b = QPushButton(rot); b.clicked.connect(fn); bts.addWidget(b)
        bts.addStretch(1)
        self.total = QLabel("Total: R$ 0,00"); self.total.setTextFormat(Qt.TextFormat.RichText)
        bts.addWidget(self.total)
        g2 = QGroupBox("Itens"); v = QVBoxLayout(g2); v.addWidget(self.tab); v.addLayout(bts)

        # ---------------- operação, frete e pagamento
        self.natureza = QLineEdit("Venda de mercadoria")
        self.presenca = _combo(list(PRESENCAS.items()), "2")
        self.marketplace = QCheckBox("Venda por marketplace / intermediador")
        self.interm_cnpj = QLineEdit(); self.interm_cnpj.setPlaceholderText("CNPJ da plataforma")
        self.interm_id = QLineEdit(); self.interm_id.setPlaceholderText("seu cadastro na plataforma (opcional)")
        self.marketplace.toggled.connect(lambda on: [w.setEnabled(on) for w in (self.interm_cnpj, self.interm_id)])
        self.interm_cnpj.setEnabled(False); self.interm_id.setEnabled(False)
        self.modalidade = _combo(list(MODALIDADES_FRETE.items()), "9")
        self.frete = QLineEdit(); self.frete.setPlaceholderText("0,00")
        self.transp_nome = QLineEdit(); self.transp_nome.setPlaceholderText("transportadora (opcional)")
        self.transp_doc = QLineEdit(); self.transp_doc.setPlaceholderText("CNPJ da transportadora")
        self.pagto = _combo(list(MEIOS_PAGAMENTO.items()), "17")
        self.pagto_valor = QLineEdit(); self.pagto_valor.setPlaceholderText("vazio = valor total da nota")
        self.troco = QLabel()
        for w in (self.frete, self.pagto_valor):
            w.textChanged.connect(self._atualizar_resumo)
        self.pagto.currentIndexChanged.connect(self._atualizar_resumo)
        self.pagto_desc = QLineEdit(); self.pagto_desc.setPlaceholderText("descrição (só para 'Outros')")
        self.info = QPlainTextEdit(); self.info.setPlaceholderText("Informações complementares (opcional)")
        self.info.setFixedHeight(60)
        # Devolução (finNFe 4, entrada, chave referenciada): só vem de "Nota de devolução" na aba Notas.
        self._devolucao: tuple[str, str, list[str]] = ("1", "1", [])
        self.aviso_devolucao = QLabel(); self.aviso_devolucao.setWordWrap(True); self.aviso_devolucao.hide()
        g3 = QGroupBox("Operação, frete e pagamento"); f = QFormLayout(g3)
        f.addRow(self.aviso_devolucao)
        f.addRow("Natureza da operação", self.natureza); f.addRow("Presença do comprador", self.presenca)
        f.addRow(self.marketplace); f.addRow("CNPJ do intermediador", self.interm_cnpj)
        f.addRow("ID na plataforma", self.interm_id)
        f.addRow("Frete", self.modalidade); f.addRow("Valor do frete (R$)", self.frete)
        l = QHBoxLayout(); l.addWidget(self.transp_nome); l.addWidget(self.transp_doc)
        f.addRow("Transportadora", l)
        f.addRow("Forma de pagamento", self.pagto); f.addRow("Valor pago (R$)", self.pagto_valor)
        f.addRow("", self.troco)
        f.addRow("Descrição do pagamento", self.pagto_desc); f.addRow("Informações", self.info)

        # ---------------- botões
        self.bt_limpar = QPushButton("Limpar"); self.bt_limpar.clicked.connect(self.limpar)
        self.bt_xml = QPushButton("Validar e salvar XML (não envia)"); self.bt_xml.clicked.connect(self._simular)
        self.bt_emitir = QPushButton("Emitir NF-e"); self.bt_emitir.setDefault(True)
        fonte = self.bt_emitir.font(); fonte.setBold(True); self.bt_emitir.setFont(fonte)
        self.bt_emitir.setMinimumSize(150, 32)
        self.bt_emitir.clicked.connect(self._emitir)
        botoes = QHBoxLayout(); botoes.addWidget(self.bt_limpar); botoes.addStretch(1)
        botoes.addWidget(self.bt_xml); botoes.addWidget(self.bt_emitir)

        corpo = QWidget(); lay = QVBoxLayout(corpo)
        lay.addWidget(g); lay.addWidget(g2); lay.addWidget(g3)
        rolagem = QScrollArea(); rolagem.setWidgetResizable(True); rolagem.setWidget(corpo)
        raiz = QVBoxLayout(self); raiz.addWidget(rolagem); raiz.addLayout(botoes)
        self._carregar_municipios("SC")
        self._atualizar_tipo()
        self.atualizar_clientes()

    # ------------------------------------------------------------ destinatário
    def atualizar_clientes(self):
        self.busca.clear()
        for c in self.banco.clientes():
            self.busca.addItem(f"{c.nome} — {c.documento}", c.documento)
        self.busca.setCurrentIndex(-1)
        comp = QCompleter([self.busca.itemText(i) for i in range(self.busca.count())], self.busca)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.busca.setCompleter(comp)

    def _carregar_municipios(self, uf: str, selecionar: str = ""):
        self.municipio.clear()
        for cod, nome in municipios_da_uf(uf):
            self.municipio.addItem(nome, cod)
        self.municipio.setCurrentIndex(max(self.municipio.findData(selecionar), 0))

    def _escolher_cliente(self, _i=None):
        c = self.banco.cliente(self.busca.currentData() or "")
        if c:
            self._preencher_cliente(c)

    def _preencher_cliente(self, c: Cliente):
        self.doc.setText(c.documento); self.nome.setText(c.nome); self._doc_dos_dados = limpar_doc(c.documento)
        self.ind_ie.setCurrentIndex(max(self.ind_ie.findData(c.ind_ie_dest), 0)); self.ie.setText(c.ie)
        self.cep.setText(c.cep); self._cep_consultado = so_digitos(c.cep)
        self.logradouro.setText(c.logradouro); self.numero.setText(c.numero)
        self.complemento.setText(c.complemento); self.bairro.setText(c.bairro)
        self.uf.setCurrentText(c.uf or "SC"); self._carregar_municipios(c.uf or "SC", c.c_mun)
        self.fone.setText(c.fone); self.email.setText(c.email)
        self._atualizar_tipo()

    def _atualizar_tipo(self):
        self.ie.setEnabled(self.ind_ie.currentData() == "1")
        if not self.ie.isEnabled():
            self.ie.clear()
        contribuinte = self.ind_ie.currentData() != "9"
        self.consumidor_final.setEnabled(contribuinte)
        if not contribuinte:                 # não contribuinte é sempre consumidor final
            self.consumidor_final.setChecked(True)

    def _limpar_pessoa(self):
        for w in (self.nome, self.ie, self.cep, self.logradouro, self.numero, self.complemento, self.bairro, self.fone,
                  self.email):
            w.clear()
        self._cep_consultado = ""
        self.ind_ie.setCurrentIndex(self.ind_ie.findData("9"))

    def _doc_alterado(self):
        doc = limpar_doc(self.doc.text())
        if cpf_valido(doc) or cnpj_valido(doc):
            # Outra pessoa: o nome e o endereço da anterior não podem ficar (a SEFAZ não confere CPF com nome).
            if self._doc_dos_dados and doc != self._doc_dos_dados:
                self._limpar_pessoa()
                self.aviso_consulta.setText("CPF/CNPJ trocado: os dados do cliente anterior foram apagados.")
            self._doc_dos_dados = doc
        c = self.banco.cliente(doc)
        if c and not self.nome.text().strip():
            self._preencher_cliente(c)
        elif len(doc) == 11:
            self.ind_ie.setCurrentIndex(self.ind_ie.findData("9"))
        elif len(doc) == 14 and not c and not self.nome.text().strip():
            self._consultar_cnpj(False)

    def _consultar_cnpj(self, forcar: bool):
        doc = limpar_doc(self.doc.text())
        if len(doc) != 14:
            if forcar:
                self.aviso_consulta.setText("Digite um CNPJ (14 dígitos). CPF não tem consulta pública.")
            return
        self.aviso_consulta.setText("Consultando a Receita…")
        em_segundo_plano(lambda: consultas.consultar_cnpj(doc), self._preencher_cnpj,
                         lambda e: self.aviso_consulta.setText(str(e).splitlines()[0] if forcar else ""))

    def _preencher_cnpj(self, c):
        if c.documento != limpar_doc(self.doc.text()):       # trocaram o CNPJ enquanto a consulta ia e voltava
            return
        self._doc_dos_dados = c.documento
        self.nome.setText(c.nome); self.fone.setText(self.fone.text() or c.fone)
        self.email.setText(self.email.text() or c.email)
        e = c.endereco
        if e:
            self.cep.setText(e.cep); self._cep_consultado = e.cep
            self.logradouro.setText(e.logradouro); self.numero.setText(c.numero)
            self.complemento.setText(e.complemento); self.bairro.setText(e.bairro)
            if e.c_mun:
                uf = UF_POR_CODIGO.get(e.c_mun[:2], "SC")
                self.uf.setCurrentText(uf); self._carregar_municipios(uf, e.c_mun)
        self.aviso_consulta.setText(f"Situação na Receita: {c.situacao}" if c.situacao != "ATIVA"
                                    else "Dados da Receita Federal. Confira a inscrição estadual.")

    def _consultar_cep(self):
        cep = so_digitos(self.cep.text())
        if len(cep) != 8 or cep == self._cep_consultado:
            return
        self._cep_consultado = cep
        em_segundo_plano(lambda: consultas.consultar_cep(cep), self._preencher_cep,
                         lambda e: self.aviso_consulta.setText(str(e).splitlines()[0]))

    def _preencher_cep(self, e):
        if e.logradouro:
            self.logradouro.setText(e.logradouro)
        if e.bairro:
            self.bairro.setText(e.bairro)
        if e.c_mun:
            uf = UF_POR_CODIGO.get(e.c_mun[:2], self.uf.currentText())
            self.uf.setCurrentText(uf); self._carregar_municipios(uf, e.c_mun)
        (self.numero if e.logradouro else self.logradouro).setFocus()

    # ------------------------------------------------------------ itens
    def _contexto_cfop(self) -> tuple[str, str]:
        emp = self.obter_empresa()
        dest = self._destinatario()
        return (destino(emp, dest) if emp else "2"), self.ind_ie.currentData()

    def _novo_item(self):
        id_dest, ind = self._contexto_cfop()
        d = DialogoItem(self.banco, id_dest, ind, pai=self)
        if d.exec() and d.item:
            self.itens.append(d.item); self._listar_itens()

    def _editar_item(self, *_):
        i = self.tab.currentRow()
        if i < 0:
            return
        id_dest, ind = self._contexto_cfop()
        d = DialogoItem(self.banco, id_dest, ind, self.itens[i], pai=self)
        if d.exec() and d.item:
            self.itens[i] = d.item; self._listar_itens()

    def _remover_item(self):
        i = self.tab.currentRow()
        if i >= 0:
            del self.itens[i]; self._listar_itens()

    def _listar_itens(self):
        self.tab.setRowCount(len(self.itens))
        for r, i in enumerate(self.itens):
            for c, txt in enumerate((i.codigo, i.descricao, i.ncm, i.cfop, i.csosn, str(i.quantidade),
                                     moeda(i.valor_unit), moeda(i.valor_produto))):
                it = QTableWidgetItem(txt)
                if c >= 5:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tab.setItem(r, c, it)
        self._atualizar_resumo()

    def _atualizar_resumo(self, *_):
        """Total da nota (produtos + frete) e, na forma de pagamento, o que falta ou o troco."""
        try:
            itens = ratear(para_decimal(self.frete.text()), list(self.itens), "frete")
            pago_digitado = para_decimal(self.pagto_valor.text(), None)
        except ValueError:
            self.total.setText("Valor inválido no frete ou no valor pago.")
            self.troco.setText("")
            return
        t = DadosNota(destinatario=None, itens=itens).totais()
        produtos = t["vProd"] - t["vDesc"]
        self.total.setText(f"Produtos R$ {moeda(produtos)} + frete R$ {moeda(t['vFrete'])} = "
                           f"<b>Total da nota R$ {moeda(t['vNF'])}</b>")
        self.pagto_valor.setPlaceholderText(f"vazio = R$ {moeda(t['vNF'])} (total da nota)")
        if self.pagto.currentData() == "90" or not self.itens:
            self.troco.setText("")
            return
        pago = pago_digitado if pago_digitado is not None else t["vNF"]
        if pago > t["vNF"]:
            self.troco.setText(f"Troco: R$ {moeda(pago - t['vNF'])} (vai na nota como vTroco)")
        elif pago < t["vNF"]:
            self.troco.setText(f"Falta R$ {moeda(t['vNF'] - pago)}: o pagamento precisa cobrir o total da nota")
        else:
            self.troco.setText("Valor pago igual ao total da nota")

    # ------------------------------------------------------------ coleta
    def _destinatario(self) -> Destinatario:
        return Destinatario(
            documento=limpar_doc(self.doc.text()), nome=self.nome.text().strip(),
            ind_ie_dest=self.ind_ie.currentData(), ie=so_digitos(self.ie.text()),
            logradouro=self.logradouro.text().strip(), numero=self.numero.text().strip(),
            complemento=self.complemento.text().strip(), bairro=self.bairro.text().strip(),
            c_mun=self.municipio.currentData() or "", municipio=self.municipio.currentText(),
            uf=self.uf.currentText(), cep=so_digitos(self.cep.text()), fone=so_digitos(self.fone.text()),
            email=self.email.text().strip())

    def coletar(self) -> DadosNota:
        itens = ratear(para_decimal(self.frete.text()), list(self.itens), "frete")
        dados = DadosNota(
            destinatario=self._destinatario(), itens=itens, natureza=self.natureza.text().strip(),
            ind_pres=self.presenca.currentData(),
            ind_intermed="1" if self.marketplace.isChecked() else "0",
            intermediador_cnpj=limpar_doc(self.interm_cnpj.text()), intermediador_id=self.interm_id.text().strip(),
            transporte=Transporte(modalidade=self.modalidade.currentData(), nome=self.transp_nome.text().strip(),
                                  documento=limpar_doc(self.transp_doc.text())),
            info_complementar=self.info.toPlainText().strip(),
            ind_final="1" if self.consumidor_final.isChecked() else "0")
        total = dados.totais()["vNF"]
        tipo = self.pagto.currentData()
        pago = para_decimal(self.pagto_valor.text(), None)
        valor = Decimal(0) if tipo == "90" else (total if pago is None else pago)
        dados.pagamentos = [Pagamento(tipo=tipo, valor=valor, descricao=self.pagto_desc.text().strip())]
        dados.finalidade, dados.tipo_nf, refs = self._devolucao
        dados.referencias = list(refs)
        return dados

    def _modo_devolucao(self, d: DadosNota):
        self._devolucao = (d.finalidade, d.tipo_nf, list(d.referencias))
        if d.finalidade == "4":
            self.aviso_devolucao.setText(
                "<b>Nota de devolução</b> (entrada, finalidade 4) da chave " + ", ".join(d.referencias)
                + ". CFOP de entrada e 'Sem pagamento' já vêm preenchidos; confira o CSOSN com o contador.")
            self.aviso_devolucao.show()
        else:
            self.aviso_devolucao.hide()

    def carregar(self, d: DadosNota):
        """Preenche a tela com uma nota anterior (duplicar)."""
        x = d.destinatario
        self._preencher_cliente(Cliente(
            documento=x.documento, nome=x.nome, ie=x.ie, ind_ie_dest=x.ind_ie_dest, logradouro=x.logradouro,
            numero=x.numero, complemento=x.complemento, bairro=x.bairro, c_mun=x.c_mun, municipio=x.municipio,
            uf=x.uf, cep=x.cep, fone=x.fone, email=x.email))
        self.consumidor_final.setChecked(d.ind_final != "0")
        self.itens = [dataclasses.replace(i, frete=Decimal(0)) for i in d.itens]
        self._listar_itens()
        self.natureza.setText(d.natureza)
        self.presenca.setCurrentIndex(max(self.presenca.findData(d.ind_pres), 0))
        self.marketplace.setChecked(d.ind_intermed == "1")
        self.interm_cnpj.setText(d.intermediador_cnpj); self.interm_id.setText(d.intermediador_id)
        self.modalidade.setCurrentIndex(max(self.modalidade.findData(d.transporte.modalidade), 0))
        self.transp_nome.setText(d.transporte.nome); self.transp_doc.setText(d.transporte.documento)
        frete = sum((i.frete for i in d.itens), Decimal(0))
        self.frete.setText(f"{frete}".replace(".", ",") if frete else "")
        if d.pagamentos:
            self.pagto.setCurrentIndex(max(self.pagto.findData(d.pagamentos[0].tipo), 0))
            self.pagto_desc.setText(d.pagamentos[0].descricao)
        self.pagto_valor.clear()
        self.info.setPlainText(d.info_complementar)
        self._modo_devolucao(d)

    def preencher_padroes(self, empresa: Empresa | None):
        if empresa and self._devolucao[0] != "4":            # a devolução tem a natureza dela
            self.natureza.setText(empresa.natureza_padrao)

    def limpar(self):
        for w in (self.busca.lineEdit(), self.doc, self.nome, self.ie, self.cep, self.logradouro, self.numero,
                  self.complemento, self.bairro, self.fone, self.email, self.frete, self.pagto_valor,
                  self.pagto_desc, self.interm_cnpj, self.interm_id, self.transp_nome, self.transp_doc):
            w.clear()
        self._modo_devolucao(DadosNota(destinatario=None, itens=[]))
        self.info.clear(); self.itens = []; self._listar_itens(); self._cep_consultado = ""; self._doc_dos_dados = ""
        self.pagto.setCurrentIndex(self.pagto.findData("17"))
        self.ind_ie.setCurrentIndex(self.ind_ie.findData("9")); self.uf.setCurrentText("SC")
        self._carregar_municipios("SC"); self.marketplace.setChecked(False)
        self.modalidade.setCurrentIndex(self.modalidade.findData("9"))
        self.presenca.setCurrentIndex(self.presenca.findData("2"))
        self.aviso_consulta.clear(); self.preencher_padroes(self.obter_empresa())

    # ------------------------------------------------------------ ações
    def _guardar_cliente(self, d: Destinatario):
        if self.guardar_cliente.isChecked() and limpar_doc(d.documento):
            self.banco.salvar_cliente(Cliente(**dataclasses.asdict(d)))
            self.atualizar_clientes()

    def _simular(self):
        em = self.obter_emissor()
        if not em:
            return
        try:
            xml = em.simular(self.coletar())
        except (ErroValidacao, ValueError) as erro:
            mostrar_erro(self, erro, "Validar NF-e")
            return
        nome, _ = QFileDialog.getSaveFileName(self, "Salvar XML assinado", "NFe_simulada.xml", "XML (*.xml)")
        if nome:
            with open(nome, "wb") as f:
                f.write(xml)
            QMessageBox.information(self, "XML salvo", "A NF-e passou na validação do XSD oficial e foi "
                                    f"assinada, mas NÃO foi enviada.\n\n{nome}")

    def _emitir(self):
        em = self.obter_emissor()
        if not em:
            return
        try:
            dados = self.coletar()
        except ValueError as erro:
            QMessageBox.warning(self, "Emitir NF-e", str(erro))
            return
        total = moeda(dados.totais()["vNF"])
        if em.amb.tp_amb == "1":
            if QMessageBox.question(
                    self, "Emitir em PRODUÇÃO",
                    f"Emitir NF-e de R$ {total} para {dados.destinatario.nome} em PRODUÇÃO?\n\n"
                    "A nota terá valor fiscal e vai para a SEFAZ de verdade.") != QMessageBox.StandardButton.Yes:
                return
        self.bt_emitir.setEnabled(False)
        self.bt_emitir.setText("Enviando…")
        em_segundo_plano(lambda: em.emitir(dados), lambda r: self._terminou(r, dados),
                         self._falhou)

    def _falhou(self, erro):
        self.bt_emitir.setEnabled(True); self.bt_emitir.setText("Emitir NF-e")
        mostrar_erro(self, erro, "Emitir NF-e")

    def _terminou(self, r, dados: DadosNota):
        self.bt_emitir.setEnabled(True); self.bt_emitir.setText("Emitir NF-e")
        self.ultimo_resultado = r
        if r.situacao == "autorizada":
            self._guardar_cliente(dados.destinatario)
            self.limpar()                        # a próxima nota começa vazia (para repetir há "Duplicar nota")
            QMessageBox.information(self, "NF-e autorizada",
                                    f"NF-e nº {r.n_nf} autorizada.\n\nProtocolo: {r.protocolo}\n"
                                    f"Chave de acesso: {' '.join(r.chave[i:i + 4] for i in range(0, 44, 4))}\n\n"
                                    "Na aba Notas: 'Copiar chave', DANFE e XML.")
            self.emitida.emit()
        elif r.situacao == "indefinida":
            QMessageBox.warning(self, "Situação indefinida",
                                f"{r.mensagem}\n\nA nota ficou salva. Na aba Notas, use 'Reconsultar' "
                                "para saber se a SEFAZ a recebeu.")
            self.emitida.emit()
        else:
            QMessageBox.warning(self, f"NF-e {r.situacao}", r.mensagem)
            self.emitida.emit()
