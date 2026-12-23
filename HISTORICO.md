# Histórico

## 0.4.1 — 23/12/2026

- **Texto colado do Word ou do celular não derruba mais a nota**: travessão, aspas curvas, reticências, marcadores e
  emoji não existem no leiaute (só U+0020 a U+00FF) e a SEFAZ recusava. Agora viram o sinal comum ou saem, em todos os
  campos de texto da nota e nas justificativas de cancelamento, carta de correção e inutilização. Texto que já cabia no
  leiaute não muda. Campo opcional que fica vazio depois da limpeza não vai no XML; o corte no limite não deixa espaço
  no fim.
- **Consulta, cancelamento e carta de correção só no ambiente da nota**: consultar uma nota de produção com a empresa em
  homologação dizia "não consta" e podia devolver um número já autorizado. Agora o programa explica e não envia nada.
- **Consulta sem resposta não rebaixa a nota**: nota autorizada ou cancelada continua como está quando a SEFAZ não
  responde; só a pendente segue indefinida.
- Golden novo `venda_texto_fora_do_leiaute_producao` (mesmo resultado no HubB2C).

## 0.4.0 — 17/12/2026

- **Nota de devolução** (aba Notas → *Nota de devolução*, só em nota autorizada): abre a emissão já preenchida com a
  nota de ENTRADA que o próprio vendedor emite quando o consumidor devolve a mercadoria (ou a venda é desfeita depois
  do prazo de cancelamento): `tpNF` 0, finalidade 4 (`finNFe`), `NFref/refNFe` com a chave da venda (no XSD vem depois
  de `verProc`), CFOP de entrada (x101/x107 → x201, x102/x108 → x202; 6107/6108 → 2201/2202), "Sem pagamento"
  (`tPag` 90, exigido em devolução), os mesmos itens, valores e destinatário. O CSOSN fica o da venda: confirme com o
  contador. A tela mostra o aviso da devolução; "Limpar" volta à venda normal.
- Regras novas: numa entrada o CFOP começa com 1/2/3; finalidade 4 exige chave referenciada válida e só "Sem
  pagamento".
- Golden novo `devolucao_pf_pr_entrada` (copiado para o HubB2C, que ganhou o mesmo recurso na v0.68.0).
- Ainda não emitida na SEFAZ (conferida no XSD oficial e nos goldens).

## 0.3.2 — 14/12/2026

- **Chave de acesso à vista**: coluna *Chave de acesso* na lista de notas, botão **Copiar chave** (44 dígitos, sem
  espaços, para colar em consultas e no contador) e a mensagem de autorização mostra a chave em grupos de 4.
  A chave é gerada sozinha na emissão (UF, AAMM, CNPJ, modelo, série, número, cNF e dígito verificador).

## 0.3.1 — 14/12/2026

- **Frete "próprio" com transportadora (rejeição 848)**: na primeira nota em produção, o frete foi marcado como
  "Próprio, por conta do destinatário" (4) com a Jatlog de transportadora, e a SEFAZ recusou. Nos fretes 3 e 4 o
  transportador tem de ser o próprio remetente/destinatário (CNPJ base ou CPF iguais). Agora o programa recusa
  **antes de enviar**, explicando que para transportadora se usa 0 (CIF, você paga) ou 1 (FOB, o cliente paga); os
  rótulos das modalidades de frete explicam cada uma; a 848 ganhou dica. Espelhado no HubB2C 0.32.3.

## 0.3.0 — 14/12/2026

- **Notas recebidas (compras)**: a aba Notas ganhou a coluna *Origem*, o filtro *Emitidas e recebidas / Emitidas /
  Recebidas* e dois botões:
  - **Sincronizar recebidas**: Distribuição DF-e do Ambiente Nacional por NSU (resumos, XML completo, cancelamentos),
    respeitando a regra da SEFAZ de **1 hora** entre consultas sem novidade (656 "consumo indevido" bloqueia 1 hora;
    o programa explica e não envia antes do prazo).
  - **Ciência e baixar XML**: registra a ciência da operação (evento 210210, não é aceite nem recusa) e baixa o XML
    completo, que libera o DANFE da compra.
- **Importar XML/ZIP/pasta** aceita também XML de compra (o CNPJ da empresa como destinatário); cancelamentos de
  fornecedores entram.
- Cancelar, carta de correção e duplicar valem só para nota emitida (aviso claro nas recebidas).
- Conferido nos servidores reais: Distribuição DF-e (produção e homologação) responde; a recepção de evento do
  Ambiente Nacional fica em `www1`/`hom1.nfe.fazenda.gov.br` (o `www.nfe…` é o portal, com outro certificado).

## 0.2.0 — 14/12/2026

- **Trazer notas emitidas em outro lugar** (portal, outro sistema, contador), na aba Notas:
  - **Importar XML/ZIP…** e **Importar pasta…**: lê os `-procNFe.xml` (inclusive dentro de .zip e subpastas),
    lista a nota com o DANFE, e aplica os cancelamentos/cartas (`procEventoNFe`) no fim do lote. Recusa XML de
    outro CNPJ, sem protocolo ou de rejeição; não mexe na numeração. *Duplicar nota* funciona em nota importada.
  - **Consultar chave…**: confirma na SEFAZ a situação (autorizada/cancelada/denegada) de uma ou mais chaves e as
    lista; sem o XML não há DANFE, e importar o XML depois completa a nota.
- A SEFAZ **não entrega** o XML da NF-e ao emitente (Distribuição DF-e: "641 - NF-e indisponível para o
  emitente"; a consulta por chave só devolve o protocolo): por isso não existe "sincronizar" como no NFS-e.
- Lista vazia explica como trazer as notas.

## 0.1.3 — 14/12/2026

- **Rejeição 539 (número já usado por outra NF-e, chave diferente)** agora rejeita a nota e **não devolve o número**
  (ele está ocupado), em vez de deixá-la "indefinida" sem saída. A mensagem manda ajustar o próximo número em
  *Configurar empresa*. Só a 204 (duplicidade com a mesma chave) segue "indefinida" para Reconsultar. Achado ao
  emitir pelo HubB2C em homologação com os mesmos CNPJ/série/número 1 já usados aqui.
- Testes de referência (golden) compartilhados com o porte em TypeScript (ver "Sem versão nova" abaixo).

## Sem versão nova — 14/12/2026

- **Testes de referência (golden)** em `tests/golden/`: 3 casos fictícios (venda PF interestadual em homologação; PJ SC em produção
  com frete, desconto, transporte, troco e acentos; CSOSN 101 com cartão e intermediador). Guardam o XML sem assinatura e o digest e
  a SignedInfo canonizada. Servem de trava para o porte em TypeScript dentro do HubB2C: os dois emissores têm de gerar o mesmo
  XML. Regra de espelho no CLAUDE.md. Nenhuma mudança no programa (sem novo .exe).

## 0.1.2 — 14/12/2026

- **Valor pago e troco**: a tela mostra "Produtos + frete = Total da nota" e, no pagamento, o que sobra
  ou falta. Valor pago vazio = total da nota (produtos + frete); maior que o total vira **troco**
  (`vTroco` na NF-e); menor que o total é recusado antes de enviar.

## 0.1.1 — 14/12/2026

- README avisa do **Próximo nº da NF-e**: quem já emitia por outro sistema deve ajustar o número (e a série)
  em *Configurar empresa*, senão a SEFAZ devolve 539 (duplicidade).
- Ciclo completo conferido em homologação (veja a 0.1.0, abaixo).

## 0.1.0 — 14/12/2026

Primeira versão.

- Emissão de NF-e modelo 55 (leiaute 4.00) para Santa Catarina pela SVRS, Simples Nacional e MEI,
  com certificado A1: ICMS por CSOSN (101, 102, 103, 300, 400, 500), PIS/COFINS zerados, frete,
  pagamentos, presença do comprador, intermediador e responsável técnico (exigido pela SEFAZ).
- XML conferido no XSD oficial; assinatura XMLDSig própria; DANFE (NT 2026.010) pelo BrazilFiscalReport.
- Consulta de status, recibo e chave; reconsulta que reenvia a mesma NF-e se a SEFAZ não a recebeu;
  cancelamento, carta de correção e inutilização.
- Rejeição devolve o número; duplicidade não.
- Interface: Emitir, Notas, Cadastros (produtos e clientes), consulta de CNPJ e CEP, quatro temas, log
  de falhas (`falhas.log`).
- Testado contra o ambiente de homologação da SVRS com uma empresa real do Simples (IE ativa e
  credenciada): status, emissão autorizada (cStat 100), reconsulta, carta de correção, DANFE,
  cancelamento e inutilização.
