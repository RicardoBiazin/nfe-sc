# NFe_SC

App desktop (PySide6) para emitir NF-e modelo 55 (leiaute 4.00) em Santa Catarina, Simples/MEI, direto na
SVRS. Venv em `.venv` (Python 3.14). Repo PÚBLICO (AGPL): só dados fictícios em testes e exemplos. **Nunca cole chave de
acesso, CNPJ ou XML de nota real** (a chave contém o CNPJ); `test_correcoes_0_4_2.py` falha se achar uma chave de CNPJ que não
esteja na lista dos fictícios.

## Comandos

- Testes: `.\.venv\Scripts\python -m pytest -q` (sem rede; a interface roda offscreen)
- Interface: `.\.venv\Scripts\python main.py`
- Executável: `.\.venv\Scripts\pyinstaller --noconfirm nfe_sc_unico.spec` (arquivo único, `dist\NFe_SC.exe`)
  e `nfe_sc.spec` (pasta). Conferir com `dist\NFe_SC.exe --autoteste resultado.txt` e abrindo a janela.

## Mapa

- `xml_nfe.py` monta a NFe (ordem do XSD); `assinatura.py` XMLDSig próprio; `validacao.py` XSD
- `mensagens.py` consulta/lote/eventos/inutilização; `sefaz.py` SOAP 1.2 + mTLS (cadeia ICP-Brasil em `recursos/`)
- `servico.py` Emissor: emitir, reconsultar, cancelar, CC-e, inutilizar; `regras.py` conferências locais
- `banco.py` SQLite em `%LOCALAPPDATA%\NFe_SC` (env `NFE_SC_DADOS` sobrepõe); `cofre.py` senha do A1 no keyring
- `consultas.py` CNPJ/CEP (testes nunca vão à rede: conftest troca `consultas._get`)
- `importar.py` importa XML/ZIP/pasta e consulta chave (a SEFAZ não entrega XML ao emitente: DistDFe dá 641)
- `site.py` traz as emitidas pelo site de vendas do dono (`GET /api/nfe/exportar` do HubB2C, só leitura, código no
  cofre). O formato está no topo do módulo e em `HubB2C/src/app/api/nfe/exportar/route.ts`: mudou um, mude o outro
- `recebidas.py` Distribuição DF-e (NSU, regra de 1 h, 656) e ciência 210210; hosts do Ambiente Nacional em
  `config.py` (`www1`/`hom1.nfe.fazenda.gov.br`; o `www.nfe…` é só o portal e falha no TLS)
- `danfe.py` BrazilFiscalReport; `schemas/` XSD oficiais (não editar à mão)
- `ie.py` dígito verificador da IE por UF (MPL-2.0, tradução do rustnf: manter o cabeçalho)

## Armadilhas já resolvidas

- O servidor da SVRS usa AC SERPRO SSLv1 (raiz ICP-Brasil v10): sem `recursos/cadeia_icp_brasil.pem` o TLS falha.
- A SEFAZ rejeita (972) NF-e sem `infRespTec`; por padrão a empresa é a responsável técnica.
- Em homologação o `xNome` do destinatário e o `xProd` do item 1 têm texto fixo.
- Rejeição devolve o número (`devolver_numero`), por isso `notas` não tem UNIQUE em (série, nº). Exceções: 539 (ocupado) e
  206 (inutilizado) ficam com o número; `reservar_numero` pula as faixas inutilizadas (102/563). Toda recusa passa por `_recusada`.
- Evento com 573 (duplicado): a resposta anterior se perdeu. Consulte a chave; `_guardar_eventos` grava os `procEventoNFe`.
- `notas` é UNIQUE por (empresa_id, chave) desde a 0.4.2; a migração refaz a tabela e deixa `nfe_sc_antes_da_0.4.2.db`.
- CRT 2 não emite: exige CST (591).
- Testes de assinatura em SOAP: ler `nfeDadosMsg` como documento próprio (a C14N inclui os namespaces do envelope).
- Homologação valida IE x CNPJ (231): só autoriza com IE real do emitente.
- Documento e chave podem ter letras (CNPJ alfanumérico): usar `limpar_doc`, nunca `so_digitos`. Letra vale ASCII - 48
  no dígito verificador. Os XSD de evento e inutilização ainda só aceitam dígitos (`validacao._sem_letras_no_documento`).
- Fixtures usam IE com dígito verificador certo (SC `255000006`): IE inventada é recusada antes de enviar.
- `prot_nfe` dos testes só leva `digVal` se pedido: digVal diferente do XML deixa a nota indefinida.
- Simples (NT 2026.005): `gTribSN` só com as duas alíquotas, CRT 1 e emissão a partir de 2027; MEI não informa
  `cAtivSN` nem `IBSCBS`. Caso dourado pode trocar campos da empresa com a chave `empresa`.

## Espelho com o HubB2C (regra do dono, 14/12/2026)

O HubB2C (`V:\DEV\HubB2C`, repo privado) tem um porte em TypeScript deste emissor (`src/lib/nfe/`). **Mudou algo fiscal
aqui (XML, assinatura, regras, mensagens, SEFAZ)? Refaça no Hub, e vice-versa.** A trava são os goldens em
`tests/golden/` (dados fictícios, nada de produção): `casos.json` gera `<caso>.xml` (NFe sem assinatura, `verProc` = GOLDEN)
e `<caso>.assinatura.json` (chave, digest, SignedInfo canonizada). Fluxo:
- `.\.venv\Scripts\python -m tests.golden.gerar` regenera os arquivos (o `test_golden.py` falha se estiverem velhos);
- copie `tests/golden/` para `V:\DEV\HubB2C\src\lib\nfe\golden\` e rode `npx vitest run src/lib/nfe` no Hub até passar;
- `recursos/cadeia_icp_brasil.pem` e `recursos/municipios_ibge*` alimentam `icp.ts` e `municipios-ibge.ts` do Hub (gerados; refazer a cópia se mudarem).
O Hub não valida XSD em tempo de execução (os XSD ficam só aqui) e usa um DANFE próprio simplificado.

