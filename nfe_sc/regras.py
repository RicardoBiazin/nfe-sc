"""Conferências locais antes de enviar à SEFAZ (o resto, a SEFAZ devolve com o código da rejeição)."""
from __future__ import annotations

from decimal import Decimal

from .banco import Empresa
from .chave import chave_valida, cnpj_valido, cpf_valido, limpar_doc, so_digitos
import copy
import re

from .ie import ie_valida
from .modelos import (ATIVIDADES_SN, CSOSN, MEIOS_PAGAMENTO, MODALIDADES_FRETE, PRESENCAS, DadosNota, Destinatario,
                      Pagamento, Transporte, q2)
from .tabelas import UF_POR_CODIGO

UFS = set(UF_POR_CODIGO.values())


def _mesmo_contribuinte(a: str, b: str) -> bool:
    """Mesmo CPF, ou CNPJs com a mesma base (8 primeiros dígitos), como a SEFAZ confere."""
    a, b = limpar_doc(a), limpar_doc(b)
    if len(a) == 14 and len(b) == 14:
        return a[:8] == b[:8]
    return len(a) == 11 and a == b


def destino(empresa: Empresa, dest: Destinatario) -> str:
    """idDest: 1 operação interna, 2 interestadual, 3 exterior."""
    if dest.uf == "EX":
        return "3"
    return "1" if dest.uf == empresa.uf else "2"


def cfop_sugerido(tipo: str, id_dest: str, ind_ie_dest: str) -> str:
    """CFOP de venda: revenda (5102/6102/6108) ou produção própria (5101/6101/6107).

    Fora do estado, para consumidor final não contribuinte (indIEDest 9) o CFOP é 6108 (revenda)
    ou 6107 (produção própria); para contribuinte, 6102 ou 6101.
    """
    producao = tipo == "producao"
    if id_dest == "1":
        return "5101" if producao else "5102"
    if id_dest == "3":
        return "7101" if producao else "7102"
    if ind_ie_dest == "9":
        return "6107" if producao else "6108"
    return "6101" if producao else "6102"


# Primeiro dígito do CFOP por operação (idDest 1, 2, 3): saída 5/6/7, entrada 1/2/3.
_DIGITO_CFOP = {"1": {"1": "5", "2": "6", "3": "7"}, "0": {"1": "1", "2": "2", "3": "3"}}

# Devolução de venda (entrada): a mesma operação da venda, no grupo de entrada. Venda de produção própria
# (x101, x107) volta como x201; de revenda (x102, x108), como x202. 6107/6108 (não contribuinte de fora do estado)
# não têm par próprio: voltam como 2201/2202.
_DEVOLUCAO_CFOP = {"101": "201", "107": "201", "102": "202", "108": "202"}


def cfop_devolucao(cfop_venda: str) -> str:
    """CFOP de entrada para a devolução de uma venda (5102 -> 1202, 6108 -> 2202...). Vazio se não souber."""
    if len(cfop_venda) != 4 or cfop_venda[0] not in "567" or cfop_venda[1:] not in _DEVOLUCAO_CFOP:
        return ""
    return {"5": "1", "6": "2", "7": "3"}[cfop_venda[0]] + _DEVOLUCAO_CFOP[cfop_venda[1:]]


def dados_devolucao(venda: DadosNota, chave_venda: str, numero_venda: int | None = None) -> DadosNota:
    """Nota de devolução (entrada, finNFe 4) de uma venda a consumidor: os mesmos itens, valores e destinatário, o
    CFOP de entrada, a chave da venda referenciada e 'sem pagamento' (tPag 90, exigido em devolução).
    O CSOSN fica o da venda: confira com o contador antes de emitir."""
    d = copy.deepcopy(venda)
    for i in d.itens:
        i.cfop = cfop_devolucao(i.cfop) or i.cfop
    d.finalidade = "4"
    d.tipo_nf = "0"
    d.referencias = [limpar_doc(chave_venda)]
    d.natureza = "Devolucao de venda"
    d.pagamentos = [Pagamento(tipo="90", valor=Decimal(0))]
    d.transporte = Transporte()
    d.ind_intermed = "0"
    d.intermediador_cnpj = ""
    d.intermediador_id = ""
    d.info_fisco = ""
    ref = f"NF-e n. {numero_venda}, " if numero_venda else "NF-e "
    d.info_complementar = f"Devolucao referente a {ref}chave {limpar_doc(chave_venda)}."
    d.data_emissao = None
    return d


def responsavel_tecnico(e: Empresa) -> dict[str, str]:
    """infRespTec: quem fez o software. Sem cadastro próprio, a empresa responde por ele."""
    return {"cnpj": limpar_doc(e.resp_cnpj) or limpar_doc(e.cnpj),
            "contato": (e.resp_contato or e.razao).strip(),
            "email": (e.resp_email or e.email).strip(),
            "fone": so_digitos(e.resp_fone) or so_digitos(e.fone)}


def _aliquota(texto: str) -> Decimal | None:
    """Percentual de 0 a 100 com até 4 casas, as do leiaute (o mesmo formato que o HubB2C aceita)."""
    limpo = texto.strip()
    if not re.fullmatch(r"[0-9]{1,3}([.,][0-9]{1,4})?", limpo):
        return None
    v = Decimal(limpo.replace(",", "."))
    return v if v <= 100 else None


def validar_simples(e: Empresa) -> list[str]:
    """NT 2026.005: atividade e alíquotas de IBS/CBS do Simples."""
    erros = []
    if e.c_ativ_sn not in ATIVIDADES_SN:
        erros.append("Atividade no Simples (cAtivSN) desconhecida.")
    ibs, cbs = e.p_ibs_sn.strip(), e.p_cbs_sn.strip()
    if ibs or cbs:
        if not (ibs and cbs):
            erros.append("Informe as duas alíquotas do Simples (IBS e CBS) ou deixe as duas em branco.")
        elif _aliquota(ibs) is None or _aliquota(cbs) is None:
            erros.append("Alíquotas do Simples (IBS e CBS): use um percentual de 0 a 100.")
    return erros


def validar_empresa(e: Empresa) -> list[str]:
    erros = []
    r = responsavel_tecnico(e)
    if not cnpj_valido(r["cnpj"]):
        erros.append("CNPJ do responsável técnico inválido.")
    if len(r["contato"]) < 2 or "@" not in r["email"] or not 6 <= len(r["fone"]) <= 14:
        erros.append("A SEFAZ exige responsável técnico: informe e-mail e telefone da empresa "
                     "(ou os do responsável técnico) em 'Configurar empresa'.")
    if not cnpj_valido(e.cnpj):
        erros.append("CNPJ da empresa inválido.")
    if not e.razao.strip():
        erros.append("Informe a razão social da empresa.")
    if not so_digitos(e.ie):
        erros.append("Informe a inscrição estadual (IE) da empresa: a NF-e é do ICMS e exige IE.")
    elif not ie_valida(e.ie, "SC"):
        erros.append("Inscrição estadual da empresa não confere com a regra de SC (rejeição 209 da SEFAZ).")
    erros += validar_simples(e)
    if e.crt == "2":
        erros.append("Simples com excesso de sublimite (CRT 2) paga o ICMS pelo regime normal e exige CST: esta versão só "
                     "emite com CSOSN, que a SEFAZ rejeita (591). Fale com o contador.")
    elif e.crt not in ("1", "4"):
        erros.append("Esta versão emite só para Simples Nacional / MEI (CRT 1 ou 4).")
    for campo, rotulo in (("logradouro", "logradouro"), ("numero", "número"), ("bairro", "bairro")):
        if not getattr(e, campo).strip():
            erros.append(f"Informe o {rotulo} do endereço da empresa.")
    if len(e.c_mun) != 7 or not e.c_mun.isdigit() or not e.c_mun.startswith("42"):
        erros.append("Município da empresa: código IBGE de 7 dígitos de Santa Catarina (42xxxxx).")
    if len(so_digitos(e.cep)) != 8:
        erros.append("CEP da empresa precisa ter 8 dígitos.")
    if not e.serie.isdigit() or not 0 <= int(e.serie) <= 999:
        erros.append("Série deve ser um número de 0 a 999.")
    return erros


def validar_nota(e: Empresa, d: DadosNota) -> list[str]:
    erros = validar_empresa(e)
    dest = d.destinatario
    doc = limpar_doc(dest.documento)
    if len(doc) == 11:
        if not cpf_valido(doc):
            erros.append("CPF do destinatário inválido.")
    elif len(doc) == 14:
        if not cnpj_valido(doc):
            erros.append("CNPJ do destinatário inválido.")
    else:
        erros.append("Informe o CPF (11 dígitos) ou CNPJ (14) do destinatário.")
    if not dest.nome.strip():
        erros.append("Informe o nome do destinatário.")
    if dest.uf not in UFS and dest.uf != "EX":
        erros.append("UF do destinatário inválida.")
    if len(dest.c_mun) != 7 or not dest.c_mun.isdigit():
        erros.append("Município do destinatário: código IBGE de 7 dígitos.")
    elif dest.uf in UFS and UF_POR_CODIGO.get(dest.c_mun[:2]) != dest.uf:
        erros.append("O município do destinatário não é da UF informada.")
    if len(so_digitos(dest.cep)) != 8:
        erros.append("CEP do destinatário precisa ter 8 dígitos.")
    for campo, rotulo in (("logradouro", "logradouro"), ("numero", "número"), ("bairro", "bairro")):
        if not getattr(dest, campo).strip():
            erros.append(f"Informe o {rotulo} do destinatário.")
    if dest.ind_ie_dest == "1" and not so_digitos(dest.ie):
        erros.append("Destinatário contribuinte do ICMS precisa da inscrição estadual.")
    elif dest.ind_ie_dest == "1" and dest.uf in UFS and not ie_valida(dest.ie, dest.uf):
        erros.append(f"Inscrição estadual do destinatário não confere com a regra de {dest.uf} (rejeição 210 da SEFAZ).")
    if dest.ind_ie_dest == "9" and so_digitos(dest.ie):
        erros.append("Destinatário não contribuinte não informa inscrição estadual.")
    if len(doc) == 11 and dest.ind_ie_dest != "9":
        erros.append("Pessoa física é sempre não contribuinte (indicador de IE 9).")
    if d.ind_final not in ("0", "1"):
        erros.append("Consumidor final: 1 (sim) ou 0 (não).")
    elif d.ind_final == "0" and dest.ind_ie_dest == "9":
        erros.append("Não contribuinte do ICMS é sempre consumidor final (rejeição 696 da SEFAZ).")

    if not d.itens:
        erros.append("Inclua ao menos um item.")
    id_dest = destino(e, dest)
    for n, i in enumerate(d.itens, 1):
        p = f"Item {n}: "
        if not i.descricao.strip():
            erros.append(p + "informe a descrição.")
        if len(so_digitos(i.ncm)) != 8:
            erros.append(p + "NCM precisa ter 8 dígitos.")
        if i.quantidade <= 0:
            erros.append(p + "quantidade deve ser maior que zero.")
        if i.valor_unit <= 0:
            erros.append(p + "valor unitário deve ser maior que zero.")
        if not i.unidade.strip():
            erros.append(p + "informe a unidade.")
        if len(i.cfop) != 4 or not i.cfop.isdigit():
            erros.append(p + "CFOP precisa ter 4 dígitos.")
        elif d.tipo_nf in _DIGITO_CFOP and i.cfop[0] != _DIGITO_CFOP[d.tipo_nf][id_dest]:
            g = _DIGITO_CFOP[d.tipo_nf][id_dest]
            lugar = {"1": "dentro do estado", "2": "interestadual", "3": "exterior"}[id_dest]
            erros.append(p + f"CFOP {i.cfop} não combina com a operação ({'entrada' if d.tipo_nf == '0' else 'saída'} "
                         f"{lugar}: {g}xxx).")
        if i.csosn not in CSOSN:
            erros.append(p + f"CSOSN {i.csosn} não suportado nesta versão ({', '.join(CSOSN)}).")
        if i.csosn == "101" and not 0 < i.p_cred_sn <= 100:
            erros.append(p + "CSOSN 101 exige o percentual de crédito do Simples (pCredSN).")
        if i.origem not in "012345678" or len(i.origem) != 1:
            erros.append(p + "origem da mercadoria deve ser de 0 a 8.")
        if i.cest and len(so_digitos(i.cest)) != 7:
            erros.append(p + "CEST precisa ter 7 dígitos.")
        if i.ean not in ("", "SEM GTIN") and len(so_digitos(i.ean)) not in (8, 12, 13, 14):
            erros.append(p + "código de barras deve ter 8, 12, 13 ou 14 dígitos (ou SEM GTIN).")
        if i.desconto < 0 or i.desconto > i.valor_produto:
            erros.append(p + "desconto inválido.")

    if d.finalidade not in ("1", "4"):
        erros.append("Finalidade da nota: 1 (normal) ou 4 (devolução).")
    if d.tipo_nf not in ("0", "1"):
        erros.append("Tipo da nota: 0 (entrada) ou 1 (saída).")
    for ref in d.referencias:
        if not chave_valida(ref):
            erros.append(f"Chave referenciada inválida: {ref} (44 dígitos, com o dígito verificador certo).")
    if d.finalidade == "4":
        if not d.referencias:
            erros.append("Nota de devolução precisa da chave da nota devolvida.")
        if not d.pagamentos or any(p.tipo != "90" for p in d.pagamentos):
            erros.append("Nota de devolução vai com pagamento 'Sem pagamento' (90).")

    total = d.totais()["vNF"]
    if d.itens and total <= 0:
        erros.append("O valor total da nota precisa ser maior que zero.")
    if d.ind_pres not in PRESENCAS:
        erros.append("Indicador de presença inválido para NF-e: use 1, 2, 3, 5 ou 9 (o 4 é só da NFC-e; rejeição 794).")
    if d.ind_intermed == "1":
        if not cnpj_valido(d.intermediador_cnpj):
            erros.append("Intermediador: informe o CNPJ da plataforma (marketplace).")
    pagos = sum((p.valor for p in d.pagamentos), Decimal(0))
    if not d.pagamentos:
        erros.append("Informe a forma de pagamento (use 'Sem pagamento' se não houver).")
    for p in d.pagamentos:
        if p.tipo not in MEIOS_PAGAMENTO:
            erros.append(f"Forma de pagamento {p.tipo} desconhecida.")
        if p.tipo == "99" and len(p.descricao.strip()) < 2:
            erros.append("Pagamento 'Outros' exige a descrição.")
        if p.tipo == "90" and p.valor != 0:
            erros.append("'Sem pagamento' deve ter valor zero.")
    if d.pagamentos and not any(p.tipo == "90" for p in d.pagamentos) and q2(pagos) < total:
        erros.append(f"O total dos pagamentos (R$ {pagos}) é menor que o da nota (R$ {total}).")
    t = d.transporte
    if t.modalidade == "9" and (t.nome.strip() or limpar_doc(t.documento) or t.volumes):
        erros.append("Há transportadora ou volumes preenchidos, mas o frete está em '9 - Sem transporte' e eles não iriam "
                     "na nota. Escolha quem paga o frete (0 ou 1) ou apague a transportadora.")
    if t.modalidade in ("3", "4") and limpar_doc(t.documento):
        alvo, quem = (e.cnpj, "da própria empresa") if t.modalidade == "3" else (dest.documento, "do destinatário")
        if not _mesmo_contribuinte(t.documento, alvo):
            erros.append(
                f"Frete '{MODALIDADES_FRETE[t.modalidade]}' só vale quando o transportador é {quem} (CNPJ base ou "
                "CPF iguais; rejeição 848 da SEFAZ). Para entrega por transportadora (Correios, Jatlog…) use "
                "'0 - frete por conta do remetente (CIF)' se você paga o frete, ou '1 - por conta do destinatário "
                "(FOB)' se o cliente paga.")
    if len(d.info_complementar) > 4500:
        erros.append("Informações complementares muito longas.")
    return erros
