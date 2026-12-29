"""Dados de uma NF-e de venda, como a tela/CLI preenche (o resto vem do cadastro da empresa)."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CENT = Decimal("0.01")

# tPag: meio de pagamento (tabela da NT 2020.006)
MEIOS_PAGAMENTO = {
    "01": "Dinheiro", "02": "Cheque", "03": "Cartão de crédito", "04": "Cartão de débito",
    "05": "Crédito da loja", "15": "Boleto bancário", "16": "Depósito bancário",
    "17": "Pix", "18": "Transferência bancária / carteira digital", "90": "Sem pagamento",
    "99": "Outros",
}
# modFrete
MODALIDADES_FRETE = {
    "0": "0 - Frete por conta do remetente (CIF): você contrata/paga a transportadora",
    "1": "1 - Frete por conta do destinatário (FOB): o cliente contrata/paga a transportadora",
    "2": "2 - Frete por conta de terceiros",
    "3": "3 - Transporte próprio do remetente (com veículo seu)",
    "4": "4 - Transporte próprio do destinatário (o cliente busca com veículo dele)",
    "9": "9 - Sem transporte / sem frete",
}
# indPres (o 4, entrega a domicílio, é só da NFC-e: na NF-e a SEFAZ rejeita com 794)
PRESENCAS = {
    "1": "Presencial", "2": "Pela internet", "3": "Teleatendimento",
    "5": "Presencial, fora do estabelecimento",
    "9": "Outros (não presencial)",
}
IND_IE_DEST = {"1": "Contribuinte do ICMS", "2": "Contribuinte isento de IE", "9": "Não contribuinte"}
CSOSN = {
    "101": "Tributada com permissão de crédito", "102": "Tributada sem permissão de crédito",
    "103": "Isenção do ICMS (faixa de receita bruta)", "300": "Imune",
    "400": "Não tributada pelo Simples Nacional",
    "500": "ICMS cobrado antes por substituição tributária",
}


# cAtivSN (NT 2026.005): atividade do Simples Nacional de cada item.
ATIVIDADES_SN = {
    "01": "01 - Revenda ou venda de mercadoria própria (Anexo I)",
    "02": "02 - Outros bens materiais, sem ICMS (Anexo I)",
    "03": "03 - Indústria incentivada na Zona Franca de Manaus (Anexo II)",
    "04": "04 - Idem, sem ICMS (Anexo II)",
    "90": "90 - Operação não tributável",
    "": "Não enviar",
}


def q2(v: Decimal) -> Decimal:
    return v.quantize(CENT, ROUND_HALF_UP)


@dataclass
class Destinatario:
    documento: str                         # CPF (11) ou CNPJ (14)
    nome: str
    ind_ie_dest: str = "9"
    ie: str = ""
    logradouro: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    c_mun: str = ""
    municipio: str = ""
    uf: str = ""
    cep: str = ""
    fone: str = ""
    email: str = ""


@dataclass
class Item:
    codigo: str
    descricao: str
    ncm: str
    cfop: str
    quantidade: Decimal
    valor_unit: Decimal
    unidade: str = "UN"
    origem: str = "0"
    csosn: str = "102"
    cest: str = ""
    ean: str = "SEM GTIN"
    desconto: Decimal = ZERO
    frete: Decimal = ZERO
    seguro: Decimal = ZERO
    outras: Decimal = ZERO
    p_cred_sn: Decimal = ZERO              # só CSOSN 101

    @property
    def valor_produto(self) -> Decimal:
        return q2(self.quantidade * self.valor_unit)

    @property
    def valor_total(self) -> Decimal:
        """O que o item soma na nota: produto, menos desconto, mais frete, seguro e outras despesas."""
        return q2(self.valor_produto - self.desconto + self.frete + self.seguro + self.outras)

    @property
    def valor_credito_sn(self) -> Decimal:
        return q2(self.valor_total * self.p_cred_sn / 100)


@dataclass
class Pagamento:
    tipo: str = "17"
    valor: Decimal = ZERO
    descricao: str = ""                    # xPag, obrigatório no tipo 99
    tp_integra: str = "2"                  # 1 integrado ao TEF, 2 não integrado (cartões)


@dataclass
class Transporte:
    modalidade: str = "9"
    nome: str = ""
    documento: str = ""
    ie: str = ""
    endereco: str = ""
    municipio: str = ""
    uf: str = ""
    volumes: int = 0
    especie: str = ""
    peso_liquido: Decimal = ZERO
    peso_bruto: Decimal = ZERO


@dataclass
class DadosNota:
    destinatario: Destinatario
    itens: list[Item]
    pagamentos: list[Pagamento] = field(default_factory=list)
    natureza: str = "Venda de mercadoria"
    ind_pres: str = "2"
    ind_intermed: str = "0"                # 1 = marketplace/intermediador
    intermediador_cnpj: str = ""
    intermediador_id: str = ""             # idCadIntTran (cadastro na plataforma)
    transporte: Transporte = field(default_factory=Transporte)
    info_complementar: str = ""
    info_fisco: str = ""
    data_emissao: dt.datetime | None = None
    # Finalidade (finNFe): 1 normal, 4 devolução. Tipo (tpNF): 1 saída, 0 entrada (a devolução de venda de consumidor
    # é uma nota de ENTRADA emitida pelo próprio vendedor). Referências (NFref/refNFe): chaves das notas devolvidas.
    finalidade: str = "1"
    tipo_nf: str = "1"
    referencias: list[str] = field(default_factory=list)
    # indFinal: 1 consumidor final (uso próprio), 0 revenda ou industrialização (só destinatário contribuinte).
    ind_final: str = "1"

    def total_produtos(self) -> Decimal:
        return sum((i.valor_produto for i in self.itens), ZERO)

    def totais(self) -> dict[str, Decimal]:
        t = {k: sum((getattr(i, a) for i in self.itens), ZERO)
             for k, a in (("vDesc", "desconto"), ("vFrete", "frete"), ("vSeg", "seguro"),
                          ("vOutro", "outras"))}
        t["vProd"] = self.total_produtos()
        t["vNF"] = q2(t["vProd"] - t["vDesc"] + t["vFrete"] + t["vSeg"] + t["vOutro"])
        t["vCredSN"] = sum((i.valor_credito_sn for i in self.itens), ZERO)
        return t


_DECIMAIS_ITEM = ("quantidade", "valor_unit", "desconto", "frete", "seguro", "outras", "p_cred_sn")


def dados_para_json(d: DadosNota) -> str:
    """Guarda os dados digitados junto da nota, para duplicar sem perder nada."""
    x = asdict(d)
    x["data_emissao"] = None
    return json.dumps(x, default=str, ensure_ascii=False)


def dados_de_json(texto: str) -> DadosNota:
    x = json.loads(texto)
    itens = [Item(**{**i, **{k: Decimal(str(i[k])) for k in _DECIMAIS_ITEM}}) for i in x.pop("itens")]
    pagamentos = [Pagamento(**{**p, "valor": Decimal(str(p["valor"]))}) for p in x.pop("pagamentos")]
    t = x.pop("transporte")
    transporte = Transporte(**{**t, "peso_liquido": Decimal(str(t["peso_liquido"])),
                               "peso_bruto": Decimal(str(t["peso_bruto"]))})
    destinatario = Destinatario(**x.pop("destinatario"))
    x.pop("data_emissao", None)
    return DadosNota(destinatario=destinatario, itens=itens, pagamentos=pagamentos,
                     transporte=transporte, **x)