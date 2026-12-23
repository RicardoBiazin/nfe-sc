"""Guarda dos certificados: .pfx na pasta de dados com ACL restrita, senha no cofre do Windows.

Uma empresa pode ter vários certificados (renovação). Um é o principal; se ele vencer,
o app usa o válido com maior validade. A senha vai para o keyring (Cofre de Credenciais),
nunca para o banco.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
from pathlib import Path

import keyring
from keyring.errors import PasswordDeleteError

from .certificado import Certificado
from .config import pasta_dados

SERVICO_KEYRING = "NFe_SC"


def _restringir_acl(caminho: Path):
    """Só o usuário atual lê o arquivo (no Windows a herança da pasta é larga)."""
    if os.name != "nt":
        os.chmod(caminho, 0o600)
        return
    usuario = os.environ.get("USERNAME", "")
    if not usuario:
        return
    subprocess.run(["icacls", str(caminho), "/inheritance:r", "/grant:r", f"{usuario}:(R,W,D)"],
                   check=False, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def chave_cofre(cert: Certificado) -> str:
    """Usuário do keyring: documento + número de série (um registro por certificado)."""
    return f"{cert.documento[1]}:{cert.cert.serial_number:x}"


def guardar_senha(chave: str, senha: str):
    keyring.set_password(SERVICO_KEYRING, chave, senha)


def senha_guardada(chave: str) -> str | None:
    return keyring.get_password(SERVICO_KEYRING, chave)


def esquecer_senha(chave: str):
    try:
        keyring.delete_password(SERVICO_KEYRING, chave)
    except PasswordDeleteError:
        pass


def importar_certificado(origem: str | os.PathLike, senha: str) -> tuple[Certificado, Path]:
    """Valida o .pfx, copia para a pasta de dados e guarda a senha no cofre."""
    cert = Certificado.de_arquivo(origem, senha)
    doc = cert.documento[1]
    if not doc:
        raise ValueError("Não encontrei CNPJ/CPF no certificado (não parece ICP-Brasil).")
    destino_dir = pasta_dados() / "certificados"
    destino_dir.mkdir(exist_ok=True)
    destino = destino_dir / f"{doc}_{cert.cert.serial_number:x}.pfx"
    if Path(origem).resolve() != destino.resolve():
        shutil.copyfile(origem, destino)
    _restringir_acl(destino)
    guardar_senha(chave_cofre(cert), senha)
    return cert, destino


def abrir_certificado(caminho: str, chave: str, senha: str | None = None) -> Certificado:
    senha = senha if senha is not None else senha_guardada(chave)
    if senha is None:
        raise ValueError("Senha do certificado não encontrada no cofre. Reimporte o certificado.")
    return Certificado.de_arquivo(caminho, senha)


def _raiz(doc: str) -> str:
    return doc[:8] if len(doc) == 14 else doc


def adicionar_a_empresa(banco, empresa, origem: str | os.PathLike, senha: str,
                        principal: bool = False) -> tuple[Certificado, int]:
    """Importa um certificado para a empresa. Aceita o mesmo CNPJ ou o mesmo CNPJ raiz."""
    cert = Certificado.de_arquivo(origem, senha)
    doc = cert.documento[1]
    if empresa.cnpj and _raiz(doc) != _raiz(empresa.cnpj):
        raise ValueError(f"O certificado é do documento {doc}, que não pertence à empresa "
                         f"{empresa.cnpj} (precisa ser o mesmo CNPJ ou o mesmo CNPJ raiz).")
    cert, destino = importar_certificado(origem, senha)
    id_ = banco.adicionar_certificado(
        empresa.id, str(destino), chave_cofre(cert), doc, cert.titular,
        f"{cert.cert.serial_number:x}", cert.validade.isoformat())
    if principal:
        banco.definir_certificado_principal(empresa.id, id_)
    return cert, id_


def remover_da_empresa(banco, empresa, cert_id: int):
    linha = next((r for r in banco.certificados(empresa.id) if r["id"] == cert_id), None)
    if not linha:
        return
    banco.remover_certificado(empresa.id, cert_id)
    # Matriz e filial podem usar o mesmo A1: a senha e o arquivo só saem quando ninguém mais usa.
    restantes = [r for e in banco.empresas() for r in banco.certificados(e.id)]
    if not any(r["chave_cofre"] == linha["chave_cofre"] for r in restantes):
        esquecer_senha(linha["chave_cofre"])
    if not any(r["arquivo"] == linha["arquivo"] for r in restantes):
        try:
            os.remove(linha["arquivo"])
        except OSError:
            pass


def _vencido(validade_iso: str) -> bool:
    try:
        return dt.datetime.fromisoformat(validade_iso) < dt.datetime.now(dt.timezone.utc)
    except ValueError:
        return False


def certificado_ativo(banco, empresa) -> Certificado:
    """O principal; se estiver vencido, o válido com maior validade."""
    linhas = banco.certificados(empresa.id)
    if not linhas:
        raise ValueError("A empresa não tem certificado. Importe um em 'Configurar empresa'.")
    validos = [r for r in linhas if not _vencido(r["validade"])]
    if not validos:
        raise ValueError("Todos os certificados da empresa estão vencidos. Importe um novo.")
    principal = next((r for r in validos if r["principal"]), None)
    escolhido = principal or max(validos, key=lambda r: r["validade"])
    return abrir_certificado(escolhido["arquivo"], escolhido["chave_cofre"])
