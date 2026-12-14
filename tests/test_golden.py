"""Casos de referência compartilhados com o HubB2C: o XML sai idêntico, válido no XSD, e o digest confere."""
import pytest
from lxml import etree

from nfe_sc import assinatura, validacao

from .golden import gerar

ESPERADO = gerar.gerar_tudo()


def test_arquivos_de_referencia_estao_em_dia():
    """Se falhar: rode `python -m tests.golden.gerar` e copie tests/golden/ para o HubB2C (src/lib/nfe/golden/)."""
    for nome, conteudo in ESPERADO.items():
        assert (gerar.PASTA / nome).read_bytes() == conteudo, nome


@pytest.mark.parametrize("nome", [c["nome"] for c in gerar.carregar()["casos"]])
def test_caso_valida_no_xsd(nome, certificado):
    nfe = etree.fromstring((gerar.PASTA / f"{nome}.xml").read_bytes())
    assinatura.assinar(nfe, "infNFe", certificado)       # o XSD exige a <Signature>
    validacao.validar(nfe)
