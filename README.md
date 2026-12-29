# NFe SC

Emissor de **NF-e (modelo 55, leiaute 4.00) para Santa Catarina**, direto na SEFAZ, para empresas do
**Simples Nacional e MEI**. Programa de desktop (Windows) com certificado digital A1, sem
intermediário e sem mensalidade.

> Feito para a venda de mercadoria (por exemplo, roupa vendida pela internet para pessoa física de
> outro estado). Para nota de **serviço** use o [NFS-e Nacional](https://github.com/RicardoBiazin/nfse-nacional).

| | |
|---|---|
| **Documento** | NF-e modelo 55, leiaute 4.00 (XSD oficial), assinatura XMLDSig RSA-SHA1 |
| **Onde envia** | SVRS (SEFAZ Virtual do RS), que autoriza a NF-e de Santa Catarina; SOAP 1.2 com o A1 |
| **Regime** | Simples Nacional (CRT 1) e MEI (CRT 4). Excesso de sublimite (CRT 2) e regime normal não são emitidos |
| **Impostos** | ICMS por CSOSN (101, 102, 103, 300, 400, 500); PIS/COFINS "outras operações" zerados; atividade do Simples (`cAtivSN`) e, a partir de 2027, IBS e CBS do Simples (`gTribSN`) |
| **Licença** | [AGPL-3.0](LICENSE) |

## O que faz

- **Emitir** NF-e de venda: destinatário pessoa física ou jurídica, itens, frete, pagamento (Pix,
  cartão, boleto…), presença do comprador, intermediador (marketplace) e informações complementares.
- Venda para consumidor final ou, se o cliente é contribuinte do ICMS, para revenda (desmarque *Consumidor final*).
- CFOP sugerido pelo destino e pelo tipo (revenda 5102/6102/6108; produção própria 5101/6101/6107).
- Confere antes de enviar o CPF, o CNPJ (inclusive o alfanumérico) e a inscrição estadual pela regra da UF.
- **Consultar CNPJ** (Receita) e **CEP** para preencher o destinatário; cadastro de clientes e produtos.
- **Notas recebidas (compras)**: *Sincronizar recebidas* baixa da SEFAZ as NF-e em que a sua empresa é
  destinatária (resumo); *Ciência e baixar XML* registra a ciência da operação e traz o XML e o DANFE. A SEFAZ só
  deixa consultar de novo 1 hora depois de uma consulta sem novidades.
- **Trazer notas emitidas em outro lugar**: *Importar XML/ZIP/pasta* (traz tudo, com DANFE) ou *Consultar
  chave* (confirma a situação na SEFAZ). A SEFAZ não devolve o XML ao emitente, então não há como sincronizar por ela.
- **Sincronizar emitidas**: se o seu site de vendas também emite NF-e, o programa as busca nele, com XML, DANFE,
  cancelamentos e cartas. O site precisa oferecer a rota `GET /api/nfe/exportar` (contrato no topo de
  [`nfe_sc/site.py`](nfe_sc/site.py)); na primeira vez o programa pede o endereço e o código de acesso. Use uma
  série diferente em cada emissor, para não repetir número.
- **Notas**: situação, DANFE em PDF (layout da NT 2026.010), XML autorizado, **reconsultar**,
  **cancelar**, **carta de correção**, **duplicar** e **inutilizar** numeração.
- Rejeição não consome número (menos quando a SEFAZ diz que ele já está ocupado ou inutilizado) e a numeração pula as
  faixas inutilizadas; nota sem resposta fica "indefinida" e o *Reconsultar* resolve
  (reenvia a mesma NF-e se a SEFAZ não a recebeu).
- Quatro temas (claro, escuro, sunset, azul claro).
- **Validar e salvar XML** (assina e confere no XSD sem enviar).

## Como usar

1. Baixe `NFe_SC.exe` na [última versão](https://github.com/RicardoBiazin/nfe-sc/releases/latest)
   (não precisa instalar Python).
2. **Nova empresa**: CNPJ (o botão busca os dados na Receita), **inscrição estadual de SC**, regime,
   endereço e o **certificado A1 (.pfx)** da empresa. A senha vai para o Cofre de Credenciais do Windows.
   Na aba **IBS e CBS** ficam a atividade no Simples e as alíquotas efetivas (deixe em branco até o contador informar).
3. Se a empresa já emitia NF-e por outro sistema, ajuste o **Próximo nº da NF-e** (e a série) em *Configurar empresa*: número repetido volta como rejeição 539.
4. Comece em **Homologação** (ambiente de testes da SEFAZ, sem valor fiscal). A NF-e de teste sai com o
   aviso "sem valor fiscal" no nome do destinatário e no primeiro item.
5. **Emitir NF-e**: preencha, confira e clique em *Emitir*. A nota autorizada aparece em **Notas**, com
   DANFE e XML.
6. Só mude para **Produção** depois de emitir e conferir notas em homologação. Em produção o programa
   pede confirmação a cada emissão.

### Antes de emitir (vale para qualquer emissor de NF-e)

- A empresa precisa estar **credenciada para emitir NF-e** na SEFAZ-SC e ter IE ativa.
- O contador confirma NCM, CFOP e CSOSN de cada produto, e o que muda para o seu regime. A venda de
  mercadoria sujeita a substituição tributária usa CSOSN 500.
- A SEFAZ exige **responsável técnico** (quem fez o software): por padrão o programa usa a própria
  empresa (CNPJ, e-mail e telefone cadastrados).
- MEI costuma ser dispensado de NF-e em venda para pessoa física, mas não para empresa.

## Limites desta versão

Sem regime normal nem excesso de sublimite do Simples (CST, DIFAL, FCP, IPI), sem NFC-e (cupom), sem contingência (se a SEFAZ estiver fora,
tente depois), sem complementar/ajuste (a devolução de venda a consumidor existe desde a 0.4.0: "Nota de devolução" na
aba Notas), sem e-mail automático ao cliente, sem grupos
específicos (exportação, combustíveis, medicamentos…). Do IBS e da CBS da reforma tributária o programa envia só o
grupo do Simples Nacional sem regime regular (`gTribSN`, CST 000, classificação 000001), a partir de 01/01/2027 e com as
alíquotas preenchidas; regime regular de IBS/CBS, outras classificações e o Imposto Seletivo não são emitidos.
Confirme com o contador.

## Desenvolvimento

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q        # sem rede; a interface roda offscreen
.\.venv\Scripts\python main.py
.\.venv\Scripts\pyinstaller --noconfirm nfe_sc_unico.spec   # dist\NFe_SC.exe
dist\NFe_SC.exe --autoteste resultado.txt                   # confere o pacote
```

O servidor da SVRS usa certificado da AC SERPRO (raiz ICP-Brasil v10), que não vem no Windows nem no
Python: a cadeia está em `recursos/cadeia_icp_brasil.pem`.

## Créditos

- Esquemas XSD da NF-e: pacote público da SEFAZ, via [nfelib](https://github.com/akretion/nfelib).
- DANFE: [BrazilFiscalReport](https://github.com/Engenere/BrazilFiscalReport) (LGPL-3.0).
- Conferência da inscrição estadual (`nfe_sc/ie.py`) e alguns casos de teste: tradução do
  [rustnf](https://github.com/Admnwk/rustnf) (MPL-2.0).
- Criado por [Ricardo Biazin](https://biazin.com.br/).
