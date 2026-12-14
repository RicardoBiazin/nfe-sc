# Histórico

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
- Testado contra o ambiente de homologação da SVRS: status do serviço, transporte SOAP/mTLS e a
  cadeia ICP-Brasil do servidor. A emissão chega até a validação de cadastro (IE x CNPJ).
