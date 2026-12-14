"""Autoteste do pacote (usado para conferir o .exe): monta, assina, valida e gera o DANFE de uma
NF-e fictícia, sem rede e sem tocar nos dados do usuário.

    NFe_SC.exe --autoteste resultado.txt
"""
from __future__ import annotations

import datetime as dt
import ssl
import traceback
from decimal import Decimal
from pathlib import Path


def rodar() -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    from lxml import etree

    from . import VERSAO, assinatura, validacao, xml_nfe
    from .banco import Empresa
    from .certificado import Certificado
    from .config import pasta_base
    from .danfe import gerar_danfe
    from .modelos import DadosNota, Destinatario, Item, Pagamento

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AUTOTESTE:11222333000181")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=2)).sign(chave, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(b"t", chave, cert, None,
                                                serialization.BestAvailableEncryption(b"x"))
    certificado = Certificado.de_bytes(pfx, "x")
    empresa = Empresa(cnpj="11222333000181", razao="AUTOTESTE LTDA", ie="255000000", logradouro="RUA A",
                      numero="1", bairro="CENTRO", c_mun="4205407", municipio="Florianopolis", cep="88010000",
                      fone="4833334444", email="a@exemplo.com")
    dados = DadosNota(
        destinatario=Destinatario(documento="12345678909", nome="FULANO", logradouro="RUA B", numero="2",
                                  bairro="CENTRO", c_mun="4106902", municipio="Curitiba", uf="PR",
                                  cep="80010000"),
        itens=[Item(codigo="1", descricao="Camiseta", ncm="61091000", cfop="6108", quantidade=Decimal("1"),
                    valor_unit=Decimal("10"))],
        pagamentos=[Pagamento(tipo="17", valor=Decimal("10"))])
    nfe, ch, _ = xml_nfe.montar_nfe(empresa, dados, 1, "2")
    assinatura.assinar(nfe, "infNFe", certificado)
    validacao.validar(nfe)
    prot = etree.fromstring(
        f'<protNFe versao="4.00" xmlns="http://www.portalfiscal.inf.br/nfe"><infProt><tpAmb>2</tpAmb>'
        f'<verAplic>x</verAplic><chNFe>{ch}</chNFe><dhRecbto>2026-12-14T10:30:05-03:00</dhRecbto>'
        f'<nProt>342260000000001</nProt><digVal>YQ==</digVal><cStat>100</cStat>'
        f'<xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>')
    pdf = gerar_danfe(xml_nfe.nfe_proc(nfe, prot))
    from . import mensagens
    validacao.validar(mensagens.distribuicao_nsu("1", "11222333000181", 0))        # notas recebidas
    ev = mensagens.ciencia_da_operacao("1", "11222333000181", ch)
    assinatura.assinar(ev.find("{http://www.portalfiscal.inf.br/nfe}evento"), "infEvento", certificado)
    validacao.validar(ev, "210210")                                                # ciência da operação
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(cafile=str(pasta_base() / "recursos" / "cadeia_icp_brasil.pem"))
    if not pdf.startswith(b"%PDF"):
        raise RuntimeError("DANFE não gerou PDF")
    return f"OK NFe_SC {VERSAO}: XML assinado e válido no XSD, DANFE {len(pdf)} bytes, cadeia ICP-Brasil carregada"


def main(destino: str | None) -> int:
    try:
        texto = rodar()
        codigo = 0
    except Exception:                      # noqa: BLE001
        texto = "FALHA\n" + traceback.format_exc()
        codigo = 1
    if destino:
        Path(destino).write_text(texto, encoding="utf-8")
    else:
        print(texto)
    return codigo
