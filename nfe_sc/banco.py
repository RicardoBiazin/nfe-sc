"""SQLite: empresas, certificados, clientes, produtos, numeração, notas e eventos."""
from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .config import pasta_dados

# A chave é única por empresa, não no banco todo: a venda de uma empresa cadastrada é a compra de outra.
COLUNAS_NOTAS = """(
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    ambiente TEXT NOT NULL,
    serie TEXT NOT NULL,
    n_nf INTEGER NOT NULL,
    chave TEXT,
    situacao TEXT NOT NULL DEFAULT 'pendente',
    dest_doc TEXT NOT NULL DEFAULT '',
    dest_nome TEXT NOT NULL DEFAULT '',
    dest_uf TEXT NOT NULL DEFAULT '',
    origem TEXT NOT NULL DEFAULT 'emitida',
    v_nf TEXT NOT NULL DEFAULT '0',
    dh_emissao TEXT,
    c_stat TEXT NOT NULL DEFAULT '',
    protocolo TEXT NOT NULL DEFAULT '',
    recibo TEXT NOT NULL DEFAULT '',
    mensagem TEXT,
    nfe_xml BLOB,
    proc_xml BLOB,
    dados_json TEXT,
    criado_em TEXT NOT NULL,
    UNIQUE (empresa_id, chave)
)"""

# Inutilização homologada (102) ou que já estava registrada na SEFAZ (563).
INUTILIZADA = ("102", "563")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS empresas (
    id INTEGER PRIMARY KEY,
    cnpj TEXT NOT NULL UNIQUE,
    razao TEXT NOT NULL DEFAULT '',
    fantasia TEXT NOT NULL DEFAULT '',
    ie TEXT NOT NULL DEFAULT '',
    im TEXT NOT NULL DEFAULT '',
    crt TEXT NOT NULL DEFAULT '1',
    logradouro TEXT NOT NULL DEFAULT '',
    numero TEXT NOT NULL DEFAULT '',
    complemento TEXT NOT NULL DEFAULT '',
    bairro TEXT NOT NULL DEFAULT '',
    c_mun TEXT NOT NULL DEFAULT '',
    municipio TEXT NOT NULL DEFAULT '',
    uf TEXT NOT NULL DEFAULT 'SC',
    cep TEXT NOT NULL DEFAULT '',
    fone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    serie TEXT NOT NULL DEFAULT '1',
    ambiente TEXT NOT NULL DEFAULT 'homologacao',
    natureza_padrao TEXT NOT NULL DEFAULT 'Venda de mercadoria',
    p_cred_sn TEXT NOT NULL DEFAULT '0',
    cert_arquivo TEXT NOT NULL DEFAULT '',
    resp_cnpj TEXT NOT NULL DEFAULT '',
    resp_contato TEXT NOT NULL DEFAULT '',
    resp_email TEXT NOT NULL DEFAULT '',
    resp_fone TEXT NOT NULL DEFAULT '',
    c_ativ_sn TEXT NOT NULL DEFAULT '01',
    p_ibs_sn TEXT NOT NULL DEFAULT '',
    p_cbs_sn TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS certificados (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    arquivo TEXT NOT NULL,
    chave_cofre TEXT NOT NULL,
    documento TEXT NOT NULL DEFAULT '',
    titular TEXT NOT NULL DEFAULT '',
    serial TEXT NOT NULL,
    validade TEXT NOT NULL,
    principal INTEGER NOT NULL DEFAULT 0,
    UNIQUE (empresa_id, serial)
);
CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY,
    documento TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL DEFAULT '',
    ie TEXT NOT NULL DEFAULT '',
    ind_ie_dest TEXT NOT NULL DEFAULT '9',
    logradouro TEXT NOT NULL DEFAULT '',
    numero TEXT NOT NULL DEFAULT '',
    complemento TEXT NOT NULL DEFAULT '',
    bairro TEXT NOT NULL DEFAULT '',
    c_mun TEXT NOT NULL DEFAULT '',
    municipio TEXT NOT NULL DEFAULT '',
    uf TEXT NOT NULL DEFAULT '',
    cep TEXT NOT NULL DEFAULT '',
    fone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS produtos (
    id INTEGER PRIMARY KEY,
    codigo TEXT NOT NULL UNIQUE,
    descricao TEXT NOT NULL DEFAULT '',
    ncm TEXT NOT NULL DEFAULT '',
    cest TEXT NOT NULL DEFAULT '',
    unidade TEXT NOT NULL DEFAULT 'UN',
    valor_unit TEXT NOT NULL DEFAULT '0',
    origem TEXT NOT NULL DEFAULT '0',
    csosn TEXT NOT NULL DEFAULT '102',
    tipo TEXT NOT NULL DEFAULT 'revenda',
    ean TEXT NOT NULL DEFAULT 'SEM GTIN'
);
CREATE TABLE IF NOT EXISTS numeracao (
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    ambiente TEXT NOT NULL,
    serie TEXT NOT NULL,
    proximo INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (empresa_id, ambiente, serie)
);
CREATE TABLE IF NOT EXISTS notas """ + COLUNAS_NOTAS + """;
CREATE INDEX IF NOT EXISTS ix_notas_numero ON notas (empresa_id, ambiente, serie, n_nf);
CREATE INDEX IF NOT EXISTS ix_notas_empresa ON notas (empresa_id, ambiente, dh_emissao);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY,
    chave TEXT NOT NULL,
    tipo TEXT NOT NULL,
    n_seq INTEGER NOT NULL DEFAULT 1,
    c_stat TEXT NOT NULL DEFAULT '',
    protocolo TEXT NOT NULL DEFAULT '',
    descricao TEXT NOT NULL DEFAULT '',
    dh TEXT NOT NULL,
    xml BLOB,
    UNIQUE (chave, tipo, n_seq)
);
CREATE TABLE IF NOT EXISTS controle_nsu (
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    ambiente TEXT NOT NULL,
    ultimo_nsu INTEGER NOT NULL DEFAULT 0,
    proxima_consulta TEXT,
    atualizado_em TEXT,
    PRIMARY KEY (empresa_id, ambiente)
);
CREATE TABLE IF NOT EXISTS inutilizacoes (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    ambiente TEXT NOT NULL,
    serie TEXT NOT NULL,
    n_ini INTEGER NOT NULL,
    n_fin INTEGER NOT NULL,
    justificativa TEXT NOT NULL,
    c_stat TEXT NOT NULL DEFAULT '',
    protocolo TEXT NOT NULL DEFAULT '',
    dh TEXT NOT NULL,
    xml BLOB
);
"""


@dataclass
class Empresa:
    cnpj: str
    razao: str = ""
    fantasia: str = ""
    ie: str = ""
    im: str = ""
    crt: str = "1"                 # 1 Simples Nacional, 2 Simples (excesso de sublimite), 3 normal, 4 MEI
    logradouro: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    c_mun: str = ""
    municipio: str = ""
    uf: str = "SC"
    cep: str = ""
    fone: str = ""
    email: str = ""
    serie: str = "1"
    ambiente: str = "homologacao"
    natureza_padrao: str = "Venda de mercadoria"
    p_cred_sn: str = "0"           # % de crédito do Simples (só CSOSN 101)
    cert_arquivo: str = ""
    # Responsável técnico (quem fez o software), exigido pela SEFAZ. Vazio = a própria empresa.
    resp_cnpj: str = ""
    resp_contato: str = ""
    resp_email: str = ""
    resp_fone: str = ""
    # NT 2026.005 (só CRT 1): atividade no Simples (vazio = não enviar) e alíquotas efetivas de IBS e CBS dentro do
    # Simples, que o contador informa (vazias = a nota não leva o grupo do IBS/CBS).
    c_ativ_sn: str = "01"
    p_ibs_sn: str = ""
    p_cbs_sn: str = ""
    id: int | None = None


@dataclass
class Cliente:
    documento: str                 # CPF (11) ou CNPJ (14), só dígitos
    nome: str = ""
    ie: str = ""
    ind_ie_dest: str = "9"         # 1 contribuinte, 2 isento, 9 não contribuinte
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
    id: int | None = None


@dataclass
class Produto:
    codigo: str
    descricao: str = ""
    ncm: str = ""
    cest: str = ""
    unidade: str = "UN"
    valor_unit: str = "0"
    origem: str = "0"
    csosn: str = "102"
    tipo: str = "revenda"          # revenda (CFOP x102/x108) ou producao (x101/x107)
    ean: str = "SEM GTIN"
    id: int | None = None


def _agora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _de_linha(cls, linha):
    nomes = {f.name for f in fields(cls)}
    return cls(**{k: linha[k] for k in linha.keys() if k in nomes})


class _Resultado:
    """Resultado já materializado: pode atravessar threads sem cursor aberto."""

    def __init__(self, cursor: sqlite3.Cursor):
        self.linhas = cursor.fetchall()
        self.lastrowid = cursor.lastrowid

    def fetchone(self):
        return self.linhas[0] if self.linhas else None

    def fetchall(self):
        return self.linhas

    def __iter__(self):
        return iter(self.linhas)


class _ConexaoSegura:
    """sqlite3 compartilhado entre a interface e as tarefas em segundo plano."""

    def __init__(self, caminho):
        self._con = sqlite3.connect(caminho, isolation_level=None, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self.trava = threading.RLock()

    def execute(self, sql, args=()):
        with self.trava:
            return _Resultado(self._con.execute(sql, args))

    def executescript(self, sql):
        with self.trava:
            self._con.executescript(sql)

    def copiar_para(self, destino):
        with self.trava:
            copia = sqlite3.connect(destino)
            try:
                self._con.backup(copia)
            finally:
                copia.close()

    def close(self):
        with self.trava:
            self._con.close()


class Banco:
    def __init__(self, caminho: str | Path | None = None):
        self.caminho = Path(caminho) if caminho else pasta_dados() / "nfe_sc.db"
        self.con = _ConexaoSegura(self.caminho)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(ESQUEMA)
        self._migrar()

    def _migrar(self):
        """Bancos criados em versões anteriores ganham as colunas novas."""
        existentes = {r[1] for r in self.con.execute("PRAGMA table_info(empresas)")}
        for coluna, padrao in (("resp_cnpj", ""), ("resp_contato", ""), ("resp_email", ""), ("resp_fone", ""),
                               ("c_ativ_sn", "01"), ("p_ibs_sn", ""), ("p_cbs_sn", "")):
            if coluna not in existentes:
                self.con.execute(f"ALTER TABLE empresas ADD COLUMN {coluna} TEXT NOT NULL DEFAULT '{padrao}'")
        notas = {r[1] for r in self.con.execute("PRAGMA table_info(notas)")}
        if "dados_json" not in notas:
            self.con.execute("ALTER TABLE notas ADD COLUMN dados_json TEXT")
        if "origem" not in notas:
            self.con.execute("ALTER TABLE notas ADD COLUMN origem TEXT NOT NULL DEFAULT 'emitida'")
        self._migrar_chave_por_empresa()

    def _migrar_chave_por_empresa(self):
        """Até a 0.4.1 a chave era única no banco todo. O SQLite não tira UNIQUE de coluna: refaz a tabela numa
        transação, depois de guardar uma cópia do banco ao lado."""
        def colunas(indice):
            return [r["name"] for r in self.con.execute(f"PRAGMA index_info({indice})")]
        if not any(r["unique"] and colunas(r["name"]) == ["chave"] for r in self.con.execute("PRAGMA index_list(notas)")):
            return
        if self.con.execute("SELECT 1 FROM notas LIMIT 1").fetchone():
            self.con.copiar_para(self.caminho.with_name(self.caminho.stem + "_antes_da_0.4.2.db"))
        with self._transacao():
            nomes = ", ".join(r["name"] for r in self.con.execute("PRAGMA table_info(notas)"))
            self.con.execute("CREATE TABLE notas_nova " + COLUNAS_NOTAS)
            self.con.execute(f"INSERT INTO notas_nova ({nomes}) SELECT {nomes} FROM notas")
            self.con.execute("DROP TABLE notas")
            self.con.execute("ALTER TABLE notas_nova RENAME TO notas")
        self.con.executescript(ESQUEMA)          # recria os índices, que saíram com a tabela antiga

    def fechar(self):
        self.con.close()

    # ------------------------------------------------------------ util
    class _Tx:
        def __init__(self, con):
            self.con = con

        def __enter__(self):
            self.con.trava.acquire()
            try:
                self.con.execute("BEGIN IMMEDIATE")
            except BaseException:            # banco ocupado: sem isto a trava ficaria presa e a tela congelaria
                self.con.trava.release()
                raise

        def __exit__(self, tipo, *_):
            try:
                self.con.execute("ROLLBACK" if tipo else "COMMIT")
            finally:
                self.con.trava.release()

    def _transacao(self):
        return Banco._Tx(self.con)

    def _salvar(self, tabela: str, obj, chave: str):
        dados = asdict(obj)
        dados.pop("id")
        colunas = ", ".join(dados)
        marcas = ", ".join(f":{k}" for k in dados)
        atualiza = ", ".join(f"{k}=excluded.{k}" for k in dados if k != chave)
        self.con.execute(f"INSERT INTO {tabela} ({colunas}) VALUES ({marcas}) "
                         f"ON CONFLICT({chave}) DO UPDATE SET {atualiza}", dados)

    # ------------------------------------------------------------ empresas
    def salvar_empresa(self, e: Empresa) -> Empresa:
        self._salvar("empresas", e, "cnpj")
        return self.empresa_por_cnpj(e.cnpj)

    def empresas(self) -> list[Empresa]:
        return [_de_linha(Empresa, r) for r in
                self.con.execute("SELECT * FROM empresas ORDER BY razao, cnpj")]

    def empresa(self, id_: int) -> Empresa | None:
        r = self.con.execute("SELECT * FROM empresas WHERE id=?", (id_,)).fetchone()
        return _de_linha(Empresa, r) if r else None

    def empresa_por_cnpj(self, cnpj: str) -> Empresa | None:
        r = self.con.execute("SELECT * FROM empresas WHERE cnpj=?", (cnpj,)).fetchone()
        return _de_linha(Empresa, r) if r else None

    def excluir_empresa(self, id_: int):
        for tabela in ("notas", "certificados", "numeracao", "inutilizacoes", "controle_nsu"):
            self.con.execute(f"DELETE FROM {tabela} WHERE empresa_id=?", (id_,))
        self.con.execute("DELETE FROM empresas WHERE id=?", (id_,))

    # ------------------------------------------------------------ certificados
    def certificados(self, empresa_id: int) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM certificados WHERE empresa_id=? ORDER BY principal DESC, validade DESC",
            (empresa_id,)).fetchall()

    def adicionar_certificado(self, empresa_id: int, arquivo: str, chave_cofre: str,
                              documento: str, titular: str, serial: str, validade: str) -> int:
        with self._transacao():
            self.con.execute(
                "INSERT INTO certificados (empresa_id, arquivo, chave_cofre, documento, titular,"
                " serial, validade) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(empresa_id, serial)"
                " DO UPDATE SET arquivo=excluded.arquivo, chave_cofre=excluded.chave_cofre,"
                " titular=excluded.titular, validade=excluded.validade",
                (empresa_id, arquivo, chave_cofre, documento, titular, serial, validade))
            id_ = self.con.execute("SELECT id FROM certificados WHERE empresa_id=? AND serial=?",
                                   (empresa_id, serial)).fetchone()[0]
            if not self.con.execute("SELECT 1 FROM certificados WHERE empresa_id=? AND principal=1",
                                    (empresa_id,)).fetchone():
                self._marcar_principal(empresa_id, id_)
        return id_

    def definir_certificado_principal(self, empresa_id: int, cert_id: int):
        with self._transacao():
            self._marcar_principal(empresa_id, cert_id)

    def _marcar_principal(self, empresa_id: int, cert_id: int):
        self.con.execute("UPDATE certificados SET principal=(id=?) WHERE empresa_id=?",
                         (cert_id, empresa_id))
        arq = self.con.execute("SELECT arquivo FROM certificados WHERE id=?", (cert_id,)).fetchone()
        self.con.execute("UPDATE empresas SET cert_arquivo=? WHERE id=?",
                         (arq[0] if arq else "", empresa_id))

    def remover_certificado(self, empresa_id: int, cert_id: int):
        with self._transacao():
            era = self.con.execute("SELECT principal FROM certificados WHERE id=?", (cert_id,)).fetchone()
            self.con.execute("DELETE FROM certificados WHERE id=? AND empresa_id=?", (cert_id, empresa_id))
            if era and era[0]:
                prox = self.con.execute(
                    "SELECT id FROM certificados WHERE empresa_id=? ORDER BY validade DESC LIMIT 1",
                    (empresa_id,)).fetchone()
                if prox:
                    self._marcar_principal(empresa_id, prox[0])
                else:
                    self.con.execute("UPDATE empresas SET cert_arquivo='' WHERE id=?", (empresa_id,))

    # ------------------------------------------------------------ clientes e produtos
    def salvar_cliente(self, c: Cliente) -> Cliente:
        self._salvar("clientes", c, "documento")
        return self.cliente(c.documento)

    def cliente(self, documento: str) -> Cliente | None:
        r = self.con.execute("SELECT * FROM clientes WHERE documento=?", (documento,)).fetchone()
        return _de_linha(Cliente, r) if r else None

    def clientes(self, filtro: str = "") -> list[Cliente]:
        f = f"%{filtro}%"
        return [_de_linha(Cliente, r) for r in self.con.execute(
            "SELECT * FROM clientes WHERE nome LIKE ? OR documento LIKE ? ORDER BY nome", (f, f))]

    def excluir_cliente(self, documento: str):
        self.con.execute("DELETE FROM clientes WHERE documento=?", (documento,))

    def salvar_produto(self, p: Produto) -> Produto:
        self._salvar("produtos", p, "codigo")
        return self.produto(p.codigo)

    def produto(self, codigo: str) -> Produto | None:
        r = self.con.execute("SELECT * FROM produtos WHERE codigo=?", (codigo,)).fetchone()
        return _de_linha(Produto, r) if r else None

    def produtos(self, filtro: str = "") -> list[Produto]:
        f = f"%{filtro}%"
        return [_de_linha(Produto, r) for r in self.con.execute(
            "SELECT * FROM produtos WHERE descricao LIKE ? OR codigo LIKE ? ORDER BY descricao", (f, f))]

    def excluir_produto(self, codigo: str):
        self.con.execute("DELETE FROM produtos WHERE codigo=?", (codigo,))

    # ------------------------------------------------------------ numeração
    def _pular_inutilizados(self, empresa_id: int, ambiente: str, serie: str, n: int) -> int:
        """`n`, ou o primeiro número depois dele que não esteja numa faixa inutilizada."""
        while True:
            fim = self.con.execute(
                "SELECT MAX(n_fin) FROM inutilizacoes WHERE empresa_id=? AND ambiente=? AND serie=? "
                "AND c_stat IN (?, ?) AND ? BETWEEN n_ini AND n_fin",
                (empresa_id, ambiente, serie, *INUTILIZADA, n)).fetchone()[0]
            if fim is None:
                return n
            n = fim + 1

    def reservar_numero(self, empresa_id: int, ambiente: str, serie: str) -> int:
        """Reserva o próximo nNF de forma atômica."""
        with self._transacao():
            self.con.execute(
                "INSERT OR IGNORE INTO numeracao (empresa_id, ambiente, serie, proximo) "
                "VALUES (?, ?, ?, 1)", (empresa_id, ambiente, serie))
            n = self.con.execute(
                "SELECT proximo FROM numeracao WHERE empresa_id=? AND ambiente=? AND serie=?",
                (empresa_id, ambiente, serie)).fetchone()[0]
            n = self._pular_inutilizados(empresa_id, ambiente, serie, n)
            self.con.execute(
                "UPDATE numeracao SET proximo=? WHERE empresa_id=? AND ambiente=? AND serie=?",
                (n + 1, empresa_id, ambiente, serie))
        return n

    def devolver_numero(self, empresa_id: int, ambiente: str, serie: str, n: int) -> bool:
        """Rejeição não consome número: se `n` é o último reservado, volta o contador."""
        with self._transacao():
            cur = self.con.execute(
                "UPDATE numeracao SET proximo=? WHERE empresa_id=? AND ambiente=? AND serie=? "
                "AND proximo=?", (n, empresa_id, ambiente, serie, n + 1))
            ok = self.con.execute("SELECT changes()").fetchone()[0] > 0
        return ok

    def proximo_numero(self, empresa_id: int, ambiente: str, serie: str) -> int:
        r = self.con.execute(
            "SELECT proximo FROM numeracao WHERE empresa_id=? AND ambiente=? AND serie=?",
            (empresa_id, ambiente, serie)).fetchone()
        return self._pular_inutilizados(empresa_id, ambiente, serie, r[0] if r else 1)

    def definir_proximo_numero(self, empresa_id: int, ambiente: str, serie: str, n: int):
        """Para quem já emitia por outro sistema com a mesma série."""
        if n < 1:
            raise ValueError("Número deve ser >= 1.")
        self.con.execute(
            "INSERT INTO numeracao (empresa_id, ambiente, serie, proximo) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(empresa_id, ambiente, serie) DO UPDATE SET proximo=excluded.proximo",
            (empresa_id, ambiente, serie, n))

    # ------------------------------------------------------------ notas
    def inserir_nota(self, **campos) -> int:
        campos.setdefault("criado_em", _agora())
        colunas = ", ".join(campos)
        marcas = ", ".join("?" for _ in campos)
        return self.con.execute(f"INSERT INTO notas ({colunas}) VALUES ({marcas})",
                                tuple(campos.values())).lastrowid

    def atualizar_nota(self, id_: int, **campos):
        if campos:
            sets = ", ".join(f"{k}=?" for k in campos)
            self.con.execute(f"UPDATE notas SET {sets} WHERE id=?", (*campos.values(), id_))

    def excluir_nota(self, id_: int):
        self.con.execute("DELETE FROM notas WHERE id=?", (id_,))

    def nota(self, id_: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM notas WHERE id=?", (id_,)).fetchone()

    def nota_por_chave(self, chave: str, empresa_id: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM notas WHERE chave=? AND empresa_id=?", (chave, empresa_id)).fetchone()

    def notas(self, empresa_id: int, ambiente: str | None = None, situacao: str = "",
              busca: str = "", inicio: str = "", fim: str = "", origem: str = "") -> list[sqlite3.Row]:
        sql = ["SELECT id, empresa_id, ambiente, serie, n_nf, chave, situacao, origem, dest_doc, dest_nome,"
               " dest_uf, v_nf, dh_emissao, c_stat, protocolo, mensagem, proc_xml IS NOT NULL AS tem_xml"
               " FROM notas WHERE empresa_id=?"]
        args: list = [empresa_id]
        if ambiente:
            sql.append("AND ambiente=?"); args.append(ambiente)
        if origem:
            sql.append("AND origem=?"); args.append(origem)
        if situacao:
            sql.append("AND situacao=?"); args.append(situacao)
        if busca:
            sql.append("AND (dest_nome LIKE ? OR dest_doc LIKE ? OR chave LIKE ? OR CAST(n_nf AS TEXT)=?)")
            args += [f"%{busca}%", f"%{busca}%", f"%{busca}%", busca]
        if inicio:
            sql.append("AND substr(COALESCE(dh_emissao, criado_em),1,10)>=?"); args.append(inicio)
        if fim:
            sql.append("AND substr(COALESCE(dh_emissao, criado_em),1,10)<=?"); args.append(fim)
        sql.append("ORDER BY COALESCE(dh_emissao, criado_em) DESC, id DESC")
        return self.con.execute(" ".join(sql), tuple(args)).fetchall()

    # ------------------------------------------------------------ notas recebidas (Distribuição DF-e)
    def estado_nsu(self, empresa_id: int, ambiente: str) -> tuple[int, str | None]:
        r = self.con.execute("SELECT ultimo_nsu, proxima_consulta FROM controle_nsu "
                             "WHERE empresa_id=? AND ambiente=?", (empresa_id, ambiente)).fetchone()
        return (r[0], r[1]) if r else (0, None)

    def gravar_nsu(self, empresa_id: int, ambiente: str, nsu: int, proxima_consulta: str | None):
        self.con.execute(
            "INSERT INTO controle_nsu (empresa_id, ambiente, ultimo_nsu, proxima_consulta, atualizado_em)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(empresa_id, ambiente) DO UPDATE SET"
            " ultimo_nsu=MAX(ultimo_nsu, excluded.ultimo_nsu), proxima_consulta=excluded.proxima_consulta,"
            " atualizado_em=excluded.atualizado_em",
            (empresa_id, ambiente, nsu, proxima_consulta, _agora()))

    # ------------------------------------------------------------ eventos e inutilização
    def inserir_evento(self, chave: str, tipo: str, n_seq: int, c_stat: str, protocolo: str,
                       descricao: str, xml: bytes | None):
        self.con.execute(
            "INSERT OR REPLACE INTO eventos (chave, tipo, n_seq, c_stat, protocolo, descricao, dh, xml)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (chave, tipo, n_seq, c_stat, protocolo, descricao, _agora(), xml))

    def eventos(self, chave: str) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM eventos WHERE chave=? ORDER BY dh, id", (chave,)).fetchall()

    def proximo_seq_evento(self, chave: str, tipo: str) -> int:
        r = self.con.execute("SELECT COALESCE(MAX(n_seq), 0) FROM eventos WHERE chave=? AND tipo=?",
                             (chave, tipo)).fetchone()
        return r[0] + 1

    def registrar_inutilizacao(self, empresa_id: int, ambiente: str, serie: str, n_ini: int,
                               n_fin: int, justificativa: str, c_stat: str, protocolo: str,
                               xml: bytes | None):
        self.con.execute(
            "INSERT INTO inutilizacoes (empresa_id, ambiente, serie, n_ini, n_fin, justificativa,"
            " c_stat, protocolo, dh, xml) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (empresa_id, ambiente, serie, n_ini, n_fin, justificativa, c_stat, protocolo, _agora(), xml))

    def inutilizacoes(self, empresa_id: int) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM inutilizacoes WHERE empresa_id=? ORDER BY id DESC",
                                (empresa_id,)).fetchall()
