"""Trazer as NF-e emitidas por um site de vendas próprio, da mesma empresa.

A SEFAZ não devolve ao emitente o XML do que ele emitiu (Distribuição DF-e: 641), então quem tem a nota é o
sistema que a emitiu. Contrato esperado dele, só leitura:

    GET <endereço>/api/nfe/exportar?ambiente=producao|homologacao&apos=<cursor>
    Authorization: Bearer <código de acesso>

    {"notas": [{"serie": "3", "numero": 1, "chave": "…", "situacao": "autorizada" | "cancelada",
                "xml": "<nfeProc…>", "eventos": ["<procEventoNFe…>"]}],
     "proximo": <cursor do próximo lote, ou null>}

O endereço fica em `site.json` na pasta de dados; o código de acesso, no cofre do Windows.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

import keyring
import requests
from lxml import etree

from . import importar
from .banco import Banco, Empresa
from .cofre import SERVICO_KEYRING
from .config import NS_NFE, pasta_dados

CAMINHO = "/api/nfe/exportar"
TEMPO = 60
MAX_LOTES = 500


class ErroSite(Exception):
    """Mensagem pronta para a tela."""


def _arquivo():
    return pasta_dados() / "site.json"


def _enderecos() -> dict:
    try:
        dados = json.loads(_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def normalizar_endereco(endereco: str) -> str:
    """Só o começo do endereço (https://dominio). O código de acesso nunca vai sem criptografia."""
    texto = endereco.strip()
    if texto and "://" not in texto:
        texto = "https://" + texto
    partes = urlsplit(texto)
    if partes.scheme != "https" or not partes.netloc or "@" in partes.netloc:
        raise ValueError("Informe o endereço do site começando por https://")
    return f"https://{partes.netloc}"


def endereco(empresa: Empresa) -> str:
    return _enderecos().get(empresa.cnpj, "")


def configuracao(empresa: Empresa) -> tuple[str, str] | None:
    url = endereco(empresa)
    codigo = keyring.get_password(SERVICO_KEYRING, f"site:{empresa.cnpj}") if url else None
    return (url, codigo) if url and codigo else None


def salvar_configuracao(empresa: Empresa, url: str, codigo: str):
    """`codigo` vazio mantém o que já está guardado."""
    url = normalizar_endereco(url)
    codigo = codigo.strip()
    if codigo:
        keyring.set_password(SERVICO_KEYRING, f"site:{empresa.cnpj}", codigo)
    elif not keyring.get_password(SERVICO_KEYRING, f"site:{empresa.cnpj}"):
        raise ValueError("Informe o código de acesso.")
    dados = _enderecos()
    dados[empresa.cnpj] = url
    _arquivo().write_text(json.dumps(dados, indent=2), encoding="utf-8")


def _lote(sessao, url: str, codigo: str, ambiente: str, apos: int) -> dict:
    try:
        # Sem seguir redirecionamento: o código de acesso só vai para o endereço digitado.
        r = sessao.get(url + CAMINHO, params={"ambiente": ambiente, "apos": apos},
                       headers={"Authorization": f"Bearer {codigo}"}, timeout=TEMPO, allow_redirects=False)
    except requests.RequestException as erro:
        raise ErroSite(f"Não foi possível falar com o site:\n\n{erro}") from None
    if r.status_code == 401:
        raise ErroSite("O site recusou o código de acesso.")
    if r.status_code != 200:
        raise ErroSite(f"O site respondeu {r.status_code} nesse endereço. Confira o endereço.")
    try:
        dados = r.json()
        dados["notas"]
    except (ValueError, KeyError, TypeError):
        raise ErroSite("Esse endereço não tem a exportação de NF-e. Confira o endereço.") from None
    return dados


def _evento_guardado(banco: Banco, xml: bytes) -> bool:
    try:
        raiz = etree.fromstring(xml)
    except etree.XMLSyntaxError:
        return False
    inf = raiz.find(f"{{{NS_NFE}}}evento/{{{NS_NFE}}}infEvento")
    if inf is None:
        return False
    chave, tipo = inf.findtext(f"{{{NS_NFE}}}chNFe"), inf.findtext(f"{{{NS_NFE}}}tpEvento")
    n_seq = int(inf.findtext(f"{{{NS_NFE}}}nSeqEvento") or 1)
    return any(e["tipo"] == tipo and e["n_seq"] == n_seq for e in banco.eventos(chave))


def _guardar(banco: Banco, empresa: Empresa, nota: dict, resumo: importar.Resumo):
    rotulo = f"série {nota.get('serie')} nº {nota.get('numero')}"
    if not nota.get("xml"):
        resumo.problemas.append(f"{rotulo}: o site não tem o XML")
        return
    try:
        importar.importar_xml(banco, empresa, nota["xml"].encode(), resumo)
        for texto in nota.get("eventos") or []:
            xml = texto.encode()
            if not _evento_guardado(banco, xml):
                importar.importar_xml(banco, empresa, xml, resumo)
    except ValueError as erro:
        resumo.problemas.append(f"{rotulo}: {erro}")
        return
    if nota.get("situacao") == "cancelada":
        local = banco.nota_por_chave(str(nota.get("chave")), empresa.id)
        if local and local["situacao"] != "cancelada":
            banco.atualizar_nota(local["id"], situacao="cancelada", mensagem="Cancelada no site")
            resumo.atualizadas += 1


def sincronizar(banco: Banco, empresa: Empresa, url: str, codigo: str, ambiente: str,
                sessao=None) -> importar.Resumo:
    """Lê todas as notas do site (são poucas) e grava o que faltar; reler não duplica nada."""
    resumo = importar.Resumo()
    sessao = sessao or requests.Session()
    apos = 0
    for _ in range(MAX_LOTES):
        dados = _lote(sessao, url, codigo, ambiente, apos)
        for nota in dados["notas"]:
            _guardar(banco, empresa, nota, resumo)
        proximo = dados.get("proximo")
        if not isinstance(proximo, int) or proximo <= apos:
            break
        apos = proximo
    return resumo
