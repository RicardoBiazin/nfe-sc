"""Peças compartilhadas da interface: execução em segundo plano, mensagens e formatação."""
from __future__ import annotations

import re
import traceback
from decimal import Decimal, InvalidOperation

import requests
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from ..sefaz import ErroSefaz
from ..servico import ErroValidacao


class _Sinais(QObject):
    ok = Signal(object)
    erro = Signal(object)


class _Tarefa(QRunnable):
    def __init__(self, funcao):
        super().__init__()
        self.funcao = funcao
        self.sinais = _Sinais()

    def run(self):
        try:
            self.sinais.ok.emit(self.funcao())
        except Exception as erro:          # noqa: BLE001 - tudo vai para a tela
            erro.__traceback_texto__ = traceback.format_exc()
            self.sinais.erro.emit(erro)


_tarefas_vivas: set = set()


def em_segundo_plano(funcao, ao_terminar=None, ao_falhar=None):
    """Roda `funcao` fora da thread da interface."""
    t = _Tarefa(funcao)
    _tarefas_vivas.add(t)

    def fim(_=None):
        _tarefas_vivas.discard(t)
    if ao_terminar:
        t.sinais.ok.connect(ao_terminar)
    if ao_falhar:
        t.sinais.erro.connect(ao_falhar)
    t.sinais.ok.connect(fim)
    t.sinais.erro.connect(fim)
    t.setAutoDelete(False)
    QThreadPool.globalInstance().start(t)
    return t


def texto_erro(erro: Exception) -> str:
    if isinstance(erro, ErroValidacao):
        return "Corrija antes de enviar:\n\n• " + "\n• ".join(erro.erros)
    if isinstance(erro, ErroSefaz):
        return str(erro)
    if isinstance(erro, requests.exceptions.SSLError):
        return ("Falha na conexão segura. O servidor recusou o certificado: use um A1 ICP-Brasil "
                "válido do CNPJ da empresa.\n\n" + str(erro)[:300])
    if isinstance(erro, requests.RequestException):
        return f"Falha de comunicação:\n\n{erro}"
    return str(erro) or erro.__class__.__name__


def mostrar_erro(pai: QWidget, erro: Exception, titulo: str = "Erro"):
    caixa = QMessageBox(QMessageBox.Icon.Warning, titulo, texto_erro(erro), parent=pai)
    detalhe = getattr(erro, "__traceback_texto__", "")
    corpo = getattr(erro, "corpo", "")
    if detalhe or corpo:
        caixa.setDetailedText((corpo[:4000] + "\n\n" if corpo else "") + detalhe)
    caixa.exec()


def para_decimal(texto: str, padrao: Decimal | None = Decimal(0)) -> Decimal | None:
    """Número como se digita aqui: "1.500,00", "1500", "1.500" (mil e quinhentos) ou "10.50" (dez e cinquenta)."""
    t = (texto or "").strip().replace("R$", "").replace(" ", "")
    if not t:
        return padrao
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?[1-9]\d{0,2}(\.\d{3})+", t):      # só pontos de milhar, sem centavos
        t = t.replace(".", "")
    try:
        d = Decimal(t)
    except InvalidOperation:
        d = None
    if d is None or not d.is_finite():
        raise ValueError(f"Valor inválido: {texto!r}")
    return d


def moeda(valor) -> str:
    if valor in (None, ""):
        return ""
    d = Decimal(str(valor)).quantize(Decimal("0.01"))
    s = f"{d:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(iso: str | None) -> str:
    """'2026-12-14T10:30:00-03:00' -> '14/12/2026 10:30'."""
    if not iso:
        return ""
    try:
        d, _, h = iso.partition("T")
        a, m, dia = d.split("-")
        return f"{dia}/{m}/{a}" + (f" {h[:5]}" if h else "")
    except ValueError:
        return iso
