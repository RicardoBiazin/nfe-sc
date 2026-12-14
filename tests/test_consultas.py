"""Consulta de CNPJ e CEP (sempre com respostas simuladas)."""
import pytest
import requests

from nfe_sc import consultas


class Resp:
    def __init__(self, dados, status=200):
        self._d, self.status_code = dados, status

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_cnpj_sem_codigo_ibge_acha_pelo_nome_da_cidade(monkeypatch):
    brasilapi = {"razao_social": "EMPRESA EXEMPLO LTDA", "nome_fantasia": "EXEMPLO", "municipio": "FLORIANÓPOLIS",
                 "uf": "SC", "cep": "88010000", "logradouro": "DOS EXEMPLOS", "descricao_tipo_de_logradouro": "RUA",
                 "numero": "100", "bairro": "CENTRO", "ddd_telefone_1": "4833334444", "email": "A@EXEMPLO.COM",
                 "descricao_situacao_cadastral": "Ativa"}

    def falso(url, sessao=None):
        if "cnpj/v1" in url:
            return Resp(brasilapi)
        raise requests.ConnectionError("sem ViaCEP")
    monkeypatch.setattr(consultas, "_get", falso)
    c = consultas.consultar_cnpj("11222333000181")
    assert c.nome == "EMPRESA EXEMPLO LTDA" and c.situacao == "ATIVA" and c.email == "a@exemplo.com"
    assert c.endereco.c_mun == "4205407" and c.endereco.logradouro == "RUA DOS EXEMPLOS"
    assert c.endereco.municipio == "Florianópolis / SC"


def test_cep_e_erros_amigaveis(monkeypatch):
    monkeypatch.setattr(consultas, "_get", lambda u, s=None: Resp(
        {"logradouro": "Rua dos Exemplos", "bairro": "Centro", "ibge": "4205407"}))
    e = consultas.consultar_cep("88010-000")
    assert (e.logradouro, e.c_mun) == ("Rua dos Exemplos", "4205407")
    with pytest.raises(consultas.ErroConsulta, match="8 dígitos"):
        consultas.consultar_cep("123")
    with pytest.raises(consultas.ErroConsulta, match="inválido"):
        consultas.consultar_cnpj("11222333000182")
