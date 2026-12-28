"""Trazer as NF-e emitidas por um site de vendas (rota /api/nfe/exportar, simulada)."""
import json

import pytest
import requests

from nfe_sc import importar, site

from .helpers import resposta
from .test_importar import evento_cancelamento, nfe_proc

URL = "https://loja.exemplo.com.br"


class SiteFalso:
    def __init__(self, *lotes, status=200, corpo=None):
        self.lotes, self.status, self.corpo, self.chamadas = lotes, status, corpo, []

    def get(self, url, **kw):
        self.chamadas.append((url, kw))
        if self.corpo is not None or self.status != 200:
            return resposta(self.corpo or "", self.status)
        return resposta(json.dumps(self.lotes[len(self.chamadas) - 1]))


def _nota(xml, chave, numero, situacao="autorizada", eventos=()):
    return {"serie": "1", "numero": numero, "chave": chave, "situacao": situacao,
            "xml": xml.decode() if xml else None, "eventos": [e.decode() for e in eventos]}


def _sincronizar(banco, empresa, sessao):
    return site.sincronizar(banco, empresa, URL, "codigo-de-teste", "homologacao", sessao=sessao)


def test_traz_as_notas_dos_lotes_e_reler_nao_duplica(banco, empresa, certificado):
    x1, c1 = nfe_proc(empresa, certificado, 1)
    x2, c2 = nfe_proc(empresa, certificado, 2)
    lotes = ({"notas": [_nota(x1, c1, 1)], "proximo": 5}, {"notas": [_nota(x2, c2, 2)], "proximo": None})
    s = SiteFalso(*lotes)
    r = _sincronizar(banco, empresa, s)
    assert (r.importadas, r.ja_existiam, r.problemas) == (2, 0, [])
    url, kw = s.chamadas[0]
    assert url == URL + "/api/nfe/exportar"
    assert kw["headers"] == {"Authorization": "Bearer codigo-de-teste"} and kw["allow_redirects"] is False
    assert [c[1]["params"] for c in s.chamadas] == [{"ambiente": "homologacao", "apos": 0},
                                                    {"ambiente": "homologacao", "apos": 5}]
    n = banco.nota_por_chave(c2, empresa.id)
    assert (n["origem"], n["situacao"], n["n_nf"]) == ("emitida", "autorizada", 2) and n["proc_xml"]
    r = _sincronizar(banco, empresa, SiteFalso(*lotes))
    assert (r.importadas, r.ja_existiam) == (0, 2) and len(banco.notas(empresa.id, "homologacao")) == 2


def test_cancelamento_entra_uma_vez_e_situacao_do_site_vale_sem_o_evento(banco, empresa, certificado):
    x1, c1 = nfe_proc(empresa, certificado, 1)
    x2, c2 = nfe_proc(empresa, certificado, 2)
    ev = evento_cancelamento(empresa, certificado, c1)
    lote = {"notas": [_nota(x1, c1, 1, "cancelada", [ev]), _nota(x2, c2, 2, "cancelada")], "proximo": None}
    r = _sincronizar(banco, empresa, SiteFalso(lote))
    assert (r.importadas, r.eventos, r.atualizadas, r.problemas) == (2, 1, 1, [])
    assert [banco.nota_por_chave(c, empresa.id)["situacao"] for c in (c1, c2)] == ["cancelada", "cancelada"]
    r = _sincronizar(banco, empresa, SiteFalso(lote))
    assert (r.eventos, r.atualizadas, r.ja_existiam) == (0, 0, 2)
    assert len(banco.eventos(c1)) == 1


def test_nota_com_problema_nao_para_as_outras(banco, empresa, certificado):
    x1, c1 = nfe_proc(empresa, certificado, 1)
    lote = {"notas": [_nota(None, "0" * 44, 7), _nota(b"<lixo", "0" * 44, 8), _nota(x1, c1, 1)], "proximo": None}
    r = _sincronizar(banco, empresa, SiteFalso(lote))
    assert r.importadas == 1 and len(r.problemas) == 2
    assert "nº 7" in r.problemas[0] and "nº 8" in r.problemas[1]


@pytest.mark.parametrize("sessao, trecho", [
    (SiteFalso(status=401), "recusou o código"),
    (SiteFalso(status=307), "respondeu 307"),
    (SiteFalso(corpo="<html>login</html>"), "não tem a exportação"),
])
def test_erros_do_site_viram_mensagem(banco, empresa, sessao, trecho):
    with pytest.raises(site.ErroSite, match=trecho):
        _sincronizar(banco, empresa, sessao)


def test_sem_rede(banco, empresa):
    class Caiu:
        def get(self, *_a, **_k):
            raise requests.ConnectionError("fora do ar")
    with pytest.raises(site.ErroSite, match="Não foi possível falar"):
        _sincronizar(banco, empresa, Caiu())


def test_endereco_so_https_e_codigo_no_cofre(empresa, monkeypatch):
    cofre = {}
    monkeypatch.setattr(site.keyring, "set_password", lambda s, k, v: cofre.__setitem__(k, v))
    monkeypatch.setattr(site.keyring, "get_password", lambda s, k: cofre.get(k))
    assert site.configuracao(empresa) is None
    for ruim in ("", "http://loja.exemplo.com.br", "https://usuario@outro.exemplo.com.br"):
        with pytest.raises(ValueError):
            site.salvar_configuracao(empresa, ruim, "abc")
    with pytest.raises(ValueError, match="código"):
        site.salvar_configuracao(empresa, URL, " ")
    site.salvar_configuracao(empresa, "loja.exemplo.com.br/qualquer/coisa", "abc")
    assert site.configuracao(empresa) == (URL, "abc")
    assert "abc" not in (site.pasta_dados() / "site.json").read_text(encoding="utf-8")
    site.salvar_configuracao(empresa, URL, "")                 # em branco mantém o código
    assert site.configuracao(empresa) == (URL, "abc")
