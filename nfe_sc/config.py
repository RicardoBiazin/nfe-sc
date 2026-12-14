"""Ambientes, serviços da SEFAZ e caminhos.

Santa Catarina autoriza a NF-e (modelo 55) pela SEFAZ Virtual do Rio Grande do Sul (SVRS):
os endereços abaixo são os da SVRS. Todos os serviços usam SOAP 1.2 com certificado de cliente.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

VERSAO_LEIAUTE = "4.00"
NS_NFE = "http://www.portalfiscal.inf.br/nfe"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"
NS_WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/"
NS_SOAP = "http://www.w3.org/2003/05/soap-envelope"

UF_EMISSAO = "SC"
COD_UF = "42"


@dataclass(frozen=True)
class Ambiente:
    nome: str
    tp_amb: str          # 1 = Produção, 2 = Homologação
    base: str
    rotulo: str
    an_dist: str = ""        # Distribuição DF-e (Ambiente Nacional): notas recebidas
    an_evento: str = ""      # Recepção de evento do Ambiente Nacional: manifestação do destinatário


HOMOLOGACAO = Ambiente("homologacao", "2", "https://nfe-homologacao.svrs.rs.gov.br/ws",
                       "Homologação (testes, sem valor fiscal)",
                       "https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
                       "https://hom1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx")
PRODUCAO = Ambiente("producao", "1", "https://nfe.svrs.rs.gov.br/ws", "Produção",
                    "https://www1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
                    "https://www1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx")
AMBIENTES = {a.nome: a for a in (HOMOLOGACAO, PRODUCAO)}

# serviço -> (caminho no servidor, nome do serviço no WSDL, operação)
SERVICOS = {
    "status": ("NfeStatusServico/NfeStatusServico4.asmx", "NFeStatusServico4", "nfeStatusServicoNF"),
    "autorizacao": ("NfeAutorizacao/NFeAutorizacao4.asmx", "NFeAutorizacao4", "nfeAutorizacaoLote"),
    "retautorizacao": ("NfeRetAutorizacao/NFeRetAutorizacao4.asmx", "NFeRetAutorizacao4",
                       "nfeRetAutorizacaoLote"),
    "consulta": ("NfeConsulta/NfeConsulta4.asmx", "NFeConsultaProtocolo4", "nfeConsultaNF"),
    "inutilizacao": ("nfeinutilizacao/nfeinutilizacao4.asmx", "NFeInutilizacao4", "nfeInutilizacaoNF"),
    "evento": ("recepcaoevento/recepcaoevento4.asmx", "NFeRecepcaoEvento4", "nfeRecepcaoEvento"),
}


def ambiente(nome: str) -> Ambiente:
    try:
        return AMBIENTES[nome]
    except KeyError:
        raise ValueError(f"Ambiente desconhecido: {nome!r}") from None


def pasta_base() -> Path:
    """Raiz do projeto (ou do bundle do PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def pasta_schemas() -> Path:
    return pasta_base() / "schemas"


def pasta_dados() -> Path:
    """Banco, certificados e XMLs do usuário. NFE_SC_DADOS sobrepõe (testes)."""
    alvo = os.environ.get("NFE_SC_DADOS")
    if alvo:
        p = Path(alvo)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        p = Path(base) / "NFe_SC"
    p.mkdir(parents=True, exist_ok=True)
    return p
