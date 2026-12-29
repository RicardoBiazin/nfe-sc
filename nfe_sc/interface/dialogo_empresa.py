"""Cadastro da empresa emitente: dados fiscais, endereço, numeração e certificado A1."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import cofre, consultas, regras
from ..banco import Banco, Empresa
from ..certificado import SenhaCertificadoIncorreta
from ..chave import cnpj_valido, limpar_doc, so_digitos
from ..config import AMBIENTES
from ..modelos import ATIVIDADES_SN
from ..tabelas import municipios_da_uf, nome_municipio
from .comum import em_segundo_plano, mostrar_erro

CRTS = [("1", "1 - Simples Nacional"), ("4", "4 - MEI (Simples Nacional)"),
        ("2", "2 - Simples Nacional, excesso de sublimite (não emite nesta versão)")]


def combo(opcoes, atual) -> QComboBox:
    c = QComboBox()
    for valor, rotulo in opcoes:
        c.addItem(rotulo, valor)
    i = c.findData(atual)
    c.setCurrentIndex(max(i, 0))
    return c


class DialogoEmpresa(QDialog):
    def __init__(self, banco: Banco, empresa: Empresa | None = None, pai=None):
        super().__init__(pai)
        self.banco = banco
        self.e = empresa or Empresa(cnpj="")
        self.setWindowTitle("Empresa emissora")
        self.resize(640, 560)
        abas = QTabWidget()

        # ---- identificação
        w = QWidget(); f = QFormLayout(w)
        self.cnpj = QLineEdit(self.e.cnpj); self.cnpj.setPlaceholderText("14 posições, sem pontos")
        self.cnpj.setReadOnly(bool(self.e.id))
        bt_cnpj = QPushButton("Buscar dados do CNPJ")
        bt_cnpj.setToolTip("Preenche razão social, endereço e contato na base pública da Receita")
        bt_cnpj.clicked.connect(self._buscar_cnpj)
        linha = QHBoxLayout(); linha.addWidget(self.cnpj); linha.addWidget(bt_cnpj)
        self.razao = QLineEdit(self.e.razao)
        self.fantasia = QLineEdit(self.e.fantasia)
        self.ie = QLineEdit(self.e.ie); self.ie.setPlaceholderText("inscrição estadual de SC (só números)")
        self.im = QLineEdit(self.e.im)
        self.crt = combo(CRTS, self.e.crt)
        self.serie = QSpinBox(); self.serie.setRange(0, 999); self.serie.setValue(int(self.e.serie or 1))
        self.proximo = QSpinBox(); self.proximo.setRange(1, 999_999_999)
        self.ambiente = combo([(a.nome, a.rotulo) for a in AMBIENTES.values()], self.e.ambiente)
        self.natureza = QLineEdit(self.e.natureza_padrao)
        self.fone = QLineEdit(self.e.fone)
        self.email = QLineEdit(self.e.email)
        self._mostrar_proximo()
        self.ambiente.currentIndexChanged.connect(self._mostrar_proximo)
        self.serie.valueChanged.connect(self._mostrar_proximo)
        f.addRow("CNPJ", linha)
        f.addRow("Razão social", self.razao)
        f.addRow("Nome fantasia", self.fantasia)
        f.addRow("Inscrição estadual (IE)", self.ie)
        f.addRow("Inscrição municipal", self.im)
        f.addRow("Regime (CRT)", self.crt)
        f.addRow("Série", self.serie)
        f.addRow("Próximo nº da NF-e", self.proximo)
        f.addRow("Ambiente", self.ambiente)
        f.addRow("Natureza da operação padrão", self.natureza)
        f.addRow("Telefone", self.fone)
        f.addRow("E-mail", self.email)
        aviso = QLabel("Homologação é o ambiente de testes da SEFAZ (sem valor fiscal). Só mude para "
                       "Produção depois de emitir e conferir notas em homologação.")
        aviso.setWordWrap(True)
        f.addRow(aviso)
        abas.addTab(w, "Identificação")

        # ---- endereço
        w = QWidget(); f = QFormLayout(w)
        self.cep = QLineEdit(self.e.cep); self.cep.editingFinished.connect(self._buscar_cep)
        self.logradouro = QLineEdit(self.e.logradouro)
        self.numero = QLineEdit(self.e.numero)
        self.complemento = QLineEdit(self.e.complemento)
        self.bairro = QLineEdit(self.e.bairro)
        self.municipio = QComboBox(); self.municipio.setEditable(False)
        self.municipio.setMaxVisibleItems(20)
        for codigo, nome in municipios_da_uf("SC"):
            self.municipio.addItem(f"{nome} ({codigo})", codigo)
        self.municipio.setCurrentIndex(max(self.municipio.findData(self.e.c_mun or "4205407"), 0))
        f.addRow("CEP", self.cep)
        f.addRow("Logradouro", self.logradouro)
        f.addRow("Número", self.numero)
        f.addRow("Complemento", self.complemento)
        f.addRow("Bairro", self.bairro)
        f.addRow("Município (SC)", self.municipio)
        abas.addTab(w, "Endereço")

        # ---- Simples Nacional na reforma (NT 2026.005)
        w = QWidget(); f = QFormLayout(w)
        self.ativ_sn = combo(list(ATIVIDADES_SN.items()), self.e.c_ativ_sn)
        self.p_ibs = QLineEdit(self.e.p_ibs_sn); self.p_ibs.setPlaceholderText("em branco até o contador informar")
        self.p_cbs = QLineEdit(self.e.p_cbs_sn); self.p_cbs.setPlaceholderText("em branco até o contador informar")
        f.addRow("Atividade no Simples (cAtivSN)", self.ativ_sn)
        f.addRow("Alíquota efetiva do IBS (%)", self.p_ibs)
        f.addRow("Alíquota efetiva da CBS (%)", self.p_cbs)
        aviso = QLabel("Vale só para o Simples Nacional (CRT 1). A atividade vai em cada item da nota. Com as duas "
                       "alíquotas preenchidas, as notas emitidas a partir de 01/01/2027 levam também o IBS e a CBS do "
                       "Simples (CST 000, classificação 000001). Os percentuais dependem da faixa da empresa: "
                       "pergunte ao contador.")
        aviso.setWordWrap(True)
        f.addRow(aviso)
        abas.addTab(w, "IBS e CBS")

        # ---- certificado
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(QLabel("Certificado digital A1 (.pfx) do CNPJ da empresa. A senha fica no Cofre de "
                           "Credenciais do Windows, nunca no banco."))
        self.tab_cert = QTableWidget(0, 4)
        self.tab_cert.setHorizontalHeaderLabels(["Principal", "Titular", "Válido até", "Situação"])
        self.tab_cert.horizontalHeader().setStretchLastSection(True)
        self.tab_cert.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tab_cert.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        v.addWidget(self.tab_cert)
        linha = QHBoxLayout()
        for rot, fn in (("Importar certificado…", self._importar_cert),
                        ("Tornar principal", self._principal), ("Remover", self._remover_cert)):
            b = QPushButton(rot); b.clicked.connect(fn); linha.addWidget(b)
        linha.addStretch(1)
        v.addLayout(linha)
        abas.addTab(w, "Certificado")
        self.abas = abas
        self._listar_certs()

        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        botoes.accepted.connect(self._salvar); botoes.rejected.connect(self.reject)
        lay = QVBoxLayout(self); lay.addWidget(abas); lay.addWidget(botoes)

    def _mostrar_proximo(self, *_):
        """A numeração é por (ambiente, série): trocar um dos dois mostra o contador daquele par."""
        if self.e.id:
            self.proximo.setValue(self.banco.proximo_numero(self.e.id, self.ambiente.currentData(), str(self.serie.value())))

    # ------------------------------------------------------------ consultas
    def _buscar_cnpj(self):
        cnpj = limpar_doc(self.cnpj.text())
        if not cnpj_valido(cnpj):
            QMessageBox.warning(self, "CNPJ", "Digite um CNPJ válido (14 dígitos).")
            return
        em_segundo_plano(lambda: consultas.consultar_cnpj(cnpj), self._preencher_cnpj,
                         lambda e: mostrar_erro(self, e, "Consulta de CNPJ"))

    def _preencher_cnpj(self, c):
        self.razao.setText(self.razao.text() or c.nome)
        self.fantasia.setText(self.fantasia.text() or c.fantasia)
        self.fone.setText(self.fone.text() or c.fone)
        self.email.setText(self.email.text() or c.email)
        end = c.endereco
        if end:
            self.cep.setText(end.cep); self.logradouro.setText(end.logradouro)
            self.numero.setText(c.numero); self.complemento.setText(end.complemento)
            self.bairro.setText(end.bairro)
            i = self.municipio.findData(end.c_mun)
            if i >= 0:
                self.municipio.setCurrentIndex(i)
        if c.situacao and c.situacao != "ATIVA":
            QMessageBox.warning(self, "CNPJ", f"Situação na Receita: {c.situacao}")

    def _buscar_cep(self):
        cep = so_digitos(self.cep.text())
        if len(cep) != 8 or self.logradouro.text().strip():
            return
        em_segundo_plano(lambda: consultas.consultar_cep(cep), self._preencher_cep, lambda _e: None)

    def _preencher_cep(self, end):
        self.logradouro.setText(self.logradouro.text() or end.logradouro)
        self.bairro.setText(self.bairro.text() or end.bairro)
        i = self.municipio.findData(end.c_mun)
        if i >= 0:
            self.municipio.setCurrentIndex(i)

    # ------------------------------------------------------------ certificados
    def _listar_certs(self):
        linhas = self.banco.certificados(self.e.id) if self.e.id else []
        self.tab_cert.setRowCount(len(linhas))
        import datetime as dt
        agora = dt.datetime.now(dt.timezone.utc)
        for i, r in enumerate(linhas):
            validade = dt.datetime.fromisoformat(r["validade"])
            dias = (validade - agora).days
            situacao = "VENCIDO" if dias < 0 else (f"vence em {dias} dias" if dias < 30 else "válido")
            for j, txt in enumerate(("★" if r["principal"] else "", r["titular"],
                                     validade.strftime("%d/%m/%Y"), situacao)):
                it = QTableWidgetItem(txt)
                if j == 0:
                    it.setData(256, r["id"])
                self.tab_cert.setItem(i, j, it)

    def _cert_selecionado(self) -> int | None:
        i = self.tab_cert.currentRow()
        return self.tab_cert.item(i, 0).data(256) if i >= 0 else None

    def _salvar_basico(self) -> bool:
        """Importar certificado exige a empresa já gravada (o certificado fica ligado a ela)."""
        if self.e.id:
            return True
        cnpj = limpar_doc(self.cnpj.text())
        if not cnpj_valido(cnpj):
            QMessageBox.warning(self, "Empresa", "Informe um CNPJ válido antes de importar o certificado.")
            return False
        existente = self.banco.empresa_por_cnpj(cnpj)
        self.e = existente or self.banco.salvar_empresa(Empresa(cnpj=cnpj, razao=self.razao.text().strip()))
        self.cnpj.setReadOnly(True)
        return True

    def _importar_cert(self):
        if not self._salvar_basico():
            return
        arq, _ = QFileDialog.getOpenFileName(self, "Certificado A1", "", "Certificado (*.pfx *.p12)")
        if not arq:
            return
        senha, ok = QInputDialog.getText(self, "Certificado", "Senha do certificado:",
                                         QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            cert, _ = cofre.adicionar_a_empresa(self.banco, self.e, arq, senha, principal=True)
        except SenhaCertificadoIncorreta:
            QMessageBox.warning(self, "Certificado", "Senha do certificado incorreta.")
            return
        except ValueError as erro:
            QMessageBox.warning(self, "Certificado", str(erro))
            return
        if not self.razao.text().strip():
            self.razao.setText(cert.titular.split(":")[0].strip())
        self._listar_certs()

    def _principal(self):
        i = self._cert_selecionado()
        if i is not None:
            self.banco.definir_certificado_principal(self.e.id, i)
            self._listar_certs()

    def _remover_cert(self):
        i = self._cert_selecionado()
        if i is not None and QMessageBox.question(
                self, "Certificado", "Remover este certificado?") == QMessageBox.StandardButton.Yes:
            cofre.remover_da_empresa(self.banco, self.e, i)
            self._listar_certs()

    # ------------------------------------------------------------ salvar
    def _coletar(self) -> Empresa:
        e = Empresa(**{**self.e.__dict__})
        e.cnpj = limpar_doc(self.cnpj.text())
        e.razao = self.razao.text().strip(); e.fantasia = self.fantasia.text().strip()
        e.ie = so_digitos(self.ie.text()); e.im = self.im.text().strip()
        e.crt = self.crt.currentData(); e.serie = str(self.serie.value())
        e.ambiente = self.ambiente.currentData()
        e.natureza_padrao = self.natureza.text().strip() or "Venda de mercadoria"
        e.fone = so_digitos(self.fone.text()); e.email = self.email.text().strip()
        e.cep = so_digitos(self.cep.text()); e.logradouro = self.logradouro.text().strip()
        e.numero = self.numero.text().strip(); e.complemento = self.complemento.text().strip()
        e.bairro = self.bairro.text().strip()
        e.c_mun = self.municipio.currentData(); e.municipio = nome_municipio(e.c_mun); e.uf = "SC"
        e.c_ativ_sn = self.ativ_sn.currentData()
        e.p_ibs_sn = self.p_ibs.text().strip(); e.p_cbs_sn = self.p_cbs.text().strip()
        return e

    def _salvar(self):
        e = self._coletar()
        if not cnpj_valido(e.cnpj):
            QMessageBox.warning(self, "Empresa", "CNPJ inválido.")
            return
        erros = regras.validar_simples(e)
        if erros:
            QMessageBox.warning(self, "IBS e CBS", "\n".join(erros))
            return
        if e.ambiente == "producao" and (not self.e.id or self.e.ambiente != "producao"):
            if QMessageBox.question(
                    self, "Produção",
                    "Em PRODUÇÃO as notas têm valor fiscal e vão para a SEFAZ de verdade.\n\n"
                    "Você já emitiu e conferiu notas em homologação? Mudar para Produção?"
            ) != QMessageBox.StandardButton.Yes:
                return
        problemas = regras.validar_empresa(e)
        if problemas and e.ambiente == "producao":
            QMessageBox.warning(self, "Empresa", "Corrija antes de usar em produção:\n\n• " + "\n• ".join(problemas))
            return
        # Pergunta tudo antes de gravar: recusar não pode deixar a empresa salva pela metade. A empresa pode já existir
        # mesmo em "Nova empresa" (CNPJ repetido): a numeração dela também não volta sem perguntar.
        existente = self.banco.empresa_por_cnpj(e.cnpj)
        atual = self.banco.proximo_numero(existente.id, e.ambiente, e.serie) if existente else 1
        novo = self.proximo.value()
        if novo < atual and QMessageBox.question(
                self, "Numeração", f"Voltar a numeração de {atual} para {novo}? "
                "Só faça isso se esses números NÃO foram usados em nenhuma NF-e."
        ) != QMessageBox.StandardButton.Yes:
            return
        self.e = self.banco.salvar_empresa(e)
        if novo != atual:
            self.banco.definir_proximo_numero(self.e.id, self.e.ambiente, self.e.serie, novo)
        self.accept()
