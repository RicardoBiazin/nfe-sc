"""Gera as referências (XML da NF-e sem assinatura + digest e SignedInfo canônicos) dos casos de casos.json.

Uso: python -m tests.golden.gerar          (reescreve os arquivos)
O HubB2C (TypeScript) confere que produz os MESMOS bytes: mudou algo aqui, regenere e copie a pasta para lá.
Dados fictícios: não há chave privada na pasta (o digest e o SignedInfo não dependem dela).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from lxml import etree

from nfe_sc import assinatura, xml_nfe
from nfe_sc.banco import Empresa
from nfe_sc.config import NS_DS
from nfe_sc.modelos import DadosNota, Destinatario, Item, Pagamento, Transporte

PASTA = Path(__file__).resolve().parent
_ITEM_DEC = ("quantidade", "valor_unit", "desconto", "frete", "seguro", "outras", "p_cred_sn")


def carregar() -> dict:
    return json.loads((PASTA / "casos.json").read_text(encoding="utf-8"))


def dados_do_caso(d: dict) -> DadosNota:
    itens = [Item(**{**i, **{k: Decimal(i[k]) for k in _ITEM_DEC if k in i}}) for i in d["itens"]]
    pagamentos = [Pagamento(**{**p, "valor": Decimal(p["valor"])}) for p in d["pagamentos"]]
    t = d.get("transporte") or {}
    transporte = Transporte(**{**t, **{k: Decimal(t[k]) for k in ("peso_liquido", "peso_bruto") if k in t}})
    resto = {k: v for k, v in d.items() if k not in ("destinatario", "itens", "pagamentos", "transporte")}
    return DadosNota(destinatario=Destinatario(**d["destinatario"]), itens=itens, pagamentos=pagamentos,
                     transporte=transporte, **resto)


def _certificado_falso():
    """Só para montar a <Signature>: a chave não influencia o digest nem o SignedInfo canônico."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    from nfe_sc.certificado import Certificado
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TESTE")])
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(1).not_valid_before(agora).not_valid_after(agora + dt.timedelta(days=1))
            .sign(chave, hashes.SHA256()))
    return Certificado(chave, cert)


def gerar_caso(empresa: Empresa, caso: dict, cert) -> dict[str, bytes]:
    agora = dt.datetime.fromisoformat(caso["agora"])
    nfe, chave, _ = xml_nfe.montar_nfe(empresa, dados_do_caso(caso["dados"]), caso["n_nf"], caso["tp_amb"],
                                       c_nf=caso["c_nf"], agora=agora)
    nfe.find(".//{*}verProc").text = "GOLDEN"      # a versão do programa muda; o resto tem de ficar igual
    xml = etree.tostring(nfe, encoding="unicode").encode("utf-8")      # texto real, não referência numérica
    assinatura.assinar(nfe, "infNFe", cert)
    sig = nfe.find(f"{{{NS_DS}}}Signature")
    si = sig.find(f"{{{NS_DS}}}SignedInfo")
    referencia = {
        "chave": chave,
        "digest": sig.findtext(f".//{{{NS_DS}}}DigestValue"),
        "signedinfo_c14n": assinatura._c14n(si).decode("utf-8"),
        "infnfe_c14n_sha1": base64.b64encode(hashlib.sha1(
            assinatura._c14n(nfe.find("{*}infNFe"))).digest()).decode(),
    }
    return {f"{caso['nome']}.xml": xml,
            f"{caso['nome']}.assinatura.json": (json.dumps(referencia, indent=2, ensure_ascii=False) + "\n").encode()}


def gerar_tudo() -> dict[str, bytes]:
    base = carregar()
    cert = _certificado_falso()
    saida: dict[str, bytes] = {}
    for caso in base["casos"]:
        empresa = Empresa(**{**base["empresa"], **caso.get("empresa", {})})     # um caso pode mudar o cadastro
        saida.update(gerar_caso(empresa, caso, cert))
    return saida


if __name__ == "__main__":
    for nome, conteudo in gerar_tudo().items():
        (PASTA / nome).write_bytes(conteudo)
        print("escrito", nome, len(conteudo), "bytes")
