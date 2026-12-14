import datetime as dt
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CNPJ = "11222333000181"          # fictício, com dígitos válidos
SENHA = "teste123"
CPF = "12345678909"              # fictício, com dígitos válidos


def _pfx(cnpj: str = CNPJ, senha: str = SENHA, dias: int = 365) -> bytes:
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"EMPRESA TESTE LTDA:{cnpj}")])
    valor = b"\x04" + bytes([len(cnpj)]) + cnpj.encode()
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(nome).issuer_name(nome)
            .public_key(chave.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=dias))
            .add_extension(x509.SubjectAlternativeName([
                x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.3"), valor)]), critical=False)
            .sign(chave, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(
        b"teste", chave, cert, None, serialization.BestAvailableEncryption(senha.encode()))


@pytest.fixture(scope="session")
def pfx_bytes():
    return _pfx()


@pytest.fixture(scope="session")
def certificado(pfx_bytes):
    from nfe_sc.certificado import Certificado
    return Certificado.de_bytes(pfx_bytes, SENHA)


@pytest.fixture(autouse=True)
def pasta_dados_temporaria(tmp_path, monkeypatch):
    monkeypatch.setenv("NFE_SC_DADOS", str(tmp_path / "dados"))


@pytest.fixture
def banco(tmp_path):
    from nfe_sc.banco import Banco
    b = Banco(tmp_path / "t.db")
    yield b
    b.fechar()


@pytest.fixture
def empresa(banco):
    from nfe_sc.banco import Empresa
    return banco.salvar_empresa(Empresa(
        cnpj=CNPJ, razao="EMPRESA DE TESTE LTDA", fantasia="TESTE", ie="255000000", crt="1",
        logradouro="RUA DOS EXEMPLOS", numero="100", bairro="CENTRO", c_mun="4205407",
        municipio="Florianopolis", uf="SC", cep="88010000", fone="4833334444",
        email="teste@exemplo.com", serie="1", ambiente="homologacao"))


@pytest.fixture(autouse=True)
def sem_rede_nas_consultas(monkeypatch):
    """CNPJ/CEP nunca vão à internet nos testes; quem precisa troca consultas._get."""
    import requests

    from nfe_sc import consultas

    def bloqueado(url, sessao=None):
        raise requests.ConnectionError(f"rede bloqueada nos testes: {url}")
    monkeypatch.setattr(consultas, "_get", bloqueado)
