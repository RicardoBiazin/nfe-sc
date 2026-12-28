"""Aba "Notas": lista, DANFE, XML, reconsulta, cancelamento, carta de correção e duplicar."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import importar, recebidas, site
from ..banco import Banco, Empresa
from ..config import AMBIENTES, pasta_dados
from ..modelos import DadosNota, dados_de_json
from ..regras import dados_devolucao
from ..servico import Emissor
from .comum import data_br, em_segundo_plano, moeda, mostrar_erro

SITUACOES = ["autorizada", "cancelada", "rejeitada", "denegada", "indefinida", "pendente"]
CORES = {"autorizada": "#2e9b4d", "cancelada": "#8a8f98", "rejeitada": "#d9483b", "denegada": "#d9483b",
         "indefinida": "#d08a1a", "pendente": "#d08a1a"}
COLUNAS = [("Situação", "situacao"), ("Origem", "origem"), ("Nº", "n_nf"), ("Série", "serie"),
           ("Emissão", "dh_emissao"), ("Cliente / fornecedor", "dest_nome"), ("UF", "dest_uf"),
           ("Valor", "v_nf"), ("Protocolo", "protocolo"), ("Chave de acesso", "chave"), ("Mensagem", "mensagem")]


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
        self.origem = QComboBox()
        for v, r in (("", "Emitidas e recebidas"), ("emitida", "Emitidas"), ("recebida", "Recebidas")):
            self.origem.addItem(r, v)
        self.busca = QLineEdit(); self.busca.setPlaceholderText("buscar nome, CPF/CNPJ, número ou chave")
        self.busca.returnPressed.connect(self.recarregar)
        for w in (self.ambiente, self.situacao, self.origem):
            w.currentIndexChanged.connect(self.recarregar)
        topo = QHBoxLayout()
        topo.addWidget(QLabel("Ambiente")); topo.addWidget(self.ambiente)
        topo.addWidget(QLabel("Notas")); topo.addWidget(self.origem)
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
                        ("Nota de devolução", self._devolver),
                        ("Copiar chave", self._copiar_chave),
                        ("Cancelar NF-e", self._cancelar), ("Carta de correção", self._carta)):
            b = QPushButton(rot); b.clicked.connect(fn); linha.addWidget(b); self.botoes[rot] = b
        linha.addStretch(1)
        # Notas de fora: recebidas (SEFAZ) e emitidas em outro lugar (site de vendas, portal, outro sistema, contador)
        linha_trazer = QHBoxLayout()
        linha_trazer.addWidget(QLabel("Trazer notas:"))
        for rot, fn, dica in (
                ("Sincronizar emitidas", self._sincronizar_emitidas,
                 "Traz as NF-e emitidas pelo seu site de vendas, com XML, DANFE e cancelamentos. Na primeira vez "
                 "pede o endereço do site e o código de acesso"),
                ("Sincronizar recebidas", self._sincronizar_recebidas,
                 "Baixa da SEFAZ as NF-e em que a empresa é destinatária (compras). Vem o resumo; "
                 "para o XML e o DANFE dê a ciência da operação"),
                ("Ciência e baixar XML", self._ciencia,
                 "Na nota recebida selecionada: registra a ciência da operação e baixa o XML completo"),
                ("Importar XML/ZIP…", self._importar, "NF-e autorizadas (arquivos -procNFe.xml ou .zip), emitidas "
                 "ou recebidas; traz o DANFE junto"),
                ("Importar pasta…", self._importar_pasta, "Todos os XML e ZIP de uma pasta, inclusive subpastas"),
                ("Consultar chave…", self._consultar_chaves, "Confirma na SEFAZ a situação de notas EMITIDAS pela "
                 "chave de acesso (sem o XML não há DANFE)")):
            b = QPushButton(rot); b.setToolTip(dica); b.clicked.connect(fn)
            linha_trazer.addWidget(b); self.botoes[rot] = b
        linha_trazer.addStretch(1)
        self.status = QLabel()
        raiz = QVBoxLayout(self)
        raiz.addLayout(topo); raiz.addWidget(self.tabela, 1); raiz.addLayout(linha)
        raiz.addLayout(linha_trazer); raiz.addWidget(self.status)

    # ------------------------------------------------------------ lista
    def mostrar_ambiente(self, nome: str):
        self.ambiente.blockSignals(True)
        self.ambiente.setCurrentIndex(max(self.ambiente.findData(nome), 0))
        self.ambiente.blockSignals(False)
        self.recarregar()

    def recarregar(self, *_):
        emp = self.obter_empresa()
        self.linhas = self.banco.notas(emp.id, self.ambiente.currentData(), self.situacao.currentData(),
                                       self.busca.text().strip(), origem=self.origem.currentData()) if emp else []
        self.tabela.setRowCount(len(self.linhas))
        for r, n in enumerate(self.linhas):
            for c, (_, campo) in enumerate(COLUNAS):
                v = n[campo]
                if campo == "v_nf":
                    txt = moeda(v)
                elif campo == "dh_emissao":
                    txt = data_br(v)
                elif campo == "origem":
                    txt = "Emitida" if v == "emitida" else ("Recebida" if n["tem_xml"] else "Recebida (resumo)")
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
        def soma(origem):
            return sum(float(n["v_nf"]) for n in self.linhas
                       if n["situacao"] == "autorizada" and n["origem"] == origem)
        self.status.setText(f"{len(self.linhas)} nota(s). Emitidas autorizadas: R$ {moeda(soma('emitida'))}"
                            f" · Recebidas: R$ {moeda(soma('recebida'))}")
        if not self.linhas and emp:
            self.status.setText(
                "Nenhuma nota neste ambiente. As notas que o programa emite aparecem aqui sozinhas. Para trazer as "
                "recebidas (compras): 'Sincronizar recebidas'. Para trazer as emitidas em outro lugar: "
                "'Sincronizar emitidas' (site de vendas), 'Importar XML/ZIP…' (com o DANFE) ou 'Consultar chave…'.")

    def _copiar_chave(self):
        """Copia a chave de acesso (44 dígitos, sem espaços) para a área de transferência."""
        n = self._selecionada()
        if not n:
            return
        if not n["chave"]:
            QMessageBox.information(self, "Chave de acesso", "Essa nota ainda não tem chave de acesso.")
            return
        QApplication.clipboard().setText(n["chave"])
        self.status.setText(f"Chave da NF-e nº {n['n_nf']} copiada: {n['chave']}")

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
        if not self._emitida(n, "Cancelar"):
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
        if not self._emitida(n, "Carta de correção"):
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

    # ------------------------------------------------------------ notas de fora
    def _importar(self):
        arqs, _ = QFileDialog.getOpenFileNames(self, "Importar NF-e", "", "NF-e (*.xml *.zip)")
        if arqs:
            self._rodar_importacao(arqs)

    def _importar_pasta(self):
        pasta = QFileDialog.getExistingDirectory(self, "Pasta com os XML das NF-e")
        if pasta:
            self._rodar_importacao([pasta])

    def _rodar_importacao(self, caminhos):
        emp = self.obter_empresa()
        if not emp:
            return
        em_segundo_plano(lambda: importar.importar_arquivos(self.banco, emp, caminhos), self._importou,
                         lambda e: mostrar_erro(self, e, "Importar NF-e"))

    def _consultar_chaves(self):
        em = self.obter_emissor()
        if not em:
            return
        texto, ok = QInputDialog.getMultiLineText(
            self, "Consultar chave", "Chave(s) de acesso (44 dígitos), uma por linha.\n"
            f"A consulta usa o ambiente da empresa ({em.amb.rotulo}):")
        if not ok or not texto.strip():
            return
        em_segundo_plano(lambda: importar.registrar_chaves(self.banco, em.empresa, em.sefaz, texto),
                         self._importou, lambda e: mostrar_erro(self, e, "Consultar chave"))

    def _importou(self, resumo):
        if resumo.ambiente:
            self.mostrar_ambiente(resumo.ambiente)
        else:
            self.recarregar()
        msg = resumo.texto()
        if resumo.problemas:
            msg += "\n\n" + "\n".join(resumo.problemas[:15])
            if len(resumo.problemas) > 15:
                msg += f"\n… e mais {len(resumo.problemas) - 15}."
        (QMessageBox.warning if resumo.problemas else QMessageBox.information)(self, "Notas trazidas", msg)

    def _emitida(self, n, titulo: str) -> bool:
        if n["origem"] != "emitida":
            QMessageBox.information(self, titulo, "Isso vale só para nota emitida por você; esta é uma nota recebida.")
            return False
        return True

    def configurar_site(self) -> bool:
        """Endereço e código do site de vendas que exporta as NF-e emitidas. True se salvou."""
        emp = self.obter_empresa()
        if not emp:
            QMessageBox.information(self, "Site de vendas", "Cadastre a empresa antes.")
            return False
        dialogo = DialogoSite(self, emp)
        while dialogo.exec() == QDialog.DialogCode.Accepted:
            try:
                site.salvar_configuracao(emp, dialogo.endereco.text(), dialogo.codigo.text())
                return True
            except ValueError as e:
                QMessageBox.warning(self, "Site de vendas", str(e))
        return False

    def _sincronizar_emitidas(self):
        emp = self.obter_empresa()
        if not emp or not (site.configuracao(emp) or self.configurar_site()):
            return
        url, codigo = site.configuracao(emp)
        ambiente = self.ambiente.currentData()
        for b in self.botoes.values():
            b.setEnabled(False)

        def volta(r):
            for b in self.botoes.values():
                b.setEnabled(True)
            self._importou(r)

        def falhou(e):
            for b in self.botoes.values():
                b.setEnabled(True)
            self.recarregar()
            if isinstance(e, site.ErroSite):
                QMessageBox.warning(self, "Notas do site",
                                    f"{e}\n\nPara corrigir: menu 'Site de vendas…'.")
            else:
                mostrar_erro(self, e, "Notas do site")
        em_segundo_plano(lambda: site.sincronizar(self.banco, emp, url, codigo, ambiente), volta, falhou)

    def _sincronizar_recebidas(self):
        em = self.obter_emissor()
        if not em:
            return
        for b in self.botoes.values():
            b.setEnabled(False)

        def volta(r):
            for b in self.botoes.values():
                b.setEnabled(True)
            self.mostrar_ambiente(em.empresa.ambiente)
            msg = r.texto() + ("\n\n" + "\n".join(r.problemas[:10]) if r.problemas else "")
            (QMessageBox.warning if r.problemas else QMessageBox.information)(self, "Notas recebidas", msg)

        def falhou(e):
            for b in self.botoes.values():
                b.setEnabled(True)
            if isinstance(e, recebidas.ErroEspera):
                QMessageBox.information(self, "Notas recebidas", str(e))
            else:
                mostrar_erro(self, e, "Notas recebidas")
        em_segundo_plano(lambda: recebidas.sincronizar(self.banco, em.empresa, em.sefaz), volta, falhou)

    def _ciencia(self):
        n = self._selecionada()
        if not n:
            return
        if n["origem"] != "recebida":
            QMessageBox.information(self, "Ciência da operação", "Selecione uma nota RECEBIDA (compra).")
            return
        if n["proc_xml"]:
            QMessageBox.information(self, "Ciência da operação", "Essa nota já tem o XML completo.")
            return
        if QMessageBox.question(
                self, "Ciência da operação",
                f"Registrar na SEFAZ a ciência da operação da NF-e nº {n['n_nf']} de {n['dest_nome']}?\n\n"
                "É só o registro de que você tomou conhecimento da nota (não é aceite nem recusa da compra) "
                "e libera o XML completo.") != QMessageBox.StandardButton.Yes:
            return
        self._com_emissor(
            lambda em: recebidas.dar_ciencia_e_baixar(self.banco, em.empresa, em.cert, em.sefaz, n["id"]),
            "Ciência da operação", lambda msg: QMessageBox.information(self, "Ciência da operação", msg))

    def _duplicar(self):
        n = self._selecionada()
        if not n:
            return
        if not self._emitida(n, "Duplicar"):
            return
        if not n["dados_json"]:
            QMessageBox.information(self, "Duplicar", "Essa nota não guardou os dados originais.")
            return
        d: DadosNota = dados_de_json(n["dados_json"])
        self.duplicar.emit(d)

    def _devolver(self):
        """Devolução de venda: abre a emissão com a nota de entrada (finNFe 4) que referencia esta."""
        n = self._selecionada()
        if not n or not self._emitida(n, "Nota de devolução"):
            return
        if n["situacao"] != "autorizada":
            QMessageBox.information(self, "Nota de devolução", "Só dá para devolver nota autorizada.")
            return
        if not n["dados_json"]:
            QMessageBox.information(self, "Nota de devolução", "Essa nota não guardou os dados originais.")
            return
        venda = dados_de_json(n["dados_json"])
        if venda.finalidade == "4":
            QMessageBox.information(self, "Nota de devolução", "Esta já é uma nota de devolução.")
            return
        self.duplicar.emit(dados_devolucao(venda, n["chave"], n["n_nf"]))


class DialogoSite(QDialog):
    def __init__(self, pai: QWidget, empresa: Empresa):
        super().__init__(pai)
        self.setWindowTitle("Site de vendas")
        self.endereco = QLineEdit(site.endereco(empresa))
        self.endereco.setPlaceholderText("https://meusite.exemplo.com.br")
        self.codigo = QLineEdit(); self.codigo.setEchoMode(QLineEdit.EchoMode.Password)
        if site.configuracao(empresa):
            self.codigo.setPlaceholderText("em branco mantém o atual")
        explica = QLabel("Endereço do sistema que emite as NF-e do seu site e o código de acesso dele. "
                         "O código fica no cofre do Windows.")
        explica.setWordWrap(True)
        form = QFormLayout(self)
        form.addRow(explica)
        form.addRow("Endereço", self.endereco)
        form.addRow("Código de acesso", self.codigo)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.accepted.connect(self.accept); botoes.rejected.connect(self.reject)
        form.addRow(botoes)
        self.setMinimumWidth(460)
