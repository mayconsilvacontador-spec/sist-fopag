# Prompt para o TI — SIFAB: processo administrativo da folha e folha suplementar

Você vai evoluir o SIFAB em produção. Antes de alterar qualquer coisa, leia o código dos módulos de cadastro, folha,
processos, financeiro, relatórios e eSocial e me devolva um **mapa do que já existe** e um **plano por etapas**. Não comece
pela interface. Aponte qualquer item abaixo que conflite com o que o SIFAB já faz, em vez de decidir sozinho.

## 1. Regras que não podem ser quebradas

- A folha **não é importada**. Importações que já existem podem continuar para conferência ou histórico, mas nunca como
  fonte de cálculo.
- **Reutilize o motor de folha atual.** Não crie um segundo motor nem duplique bases cadastrais.
- Não remova recursos existentes. As folhas já processadas e o fluxo sem processo vinculado continuam funcionando.
- A falta de sistema contábil integrado não pode impedir o cálculo da folha nem a abertura e a instrução do processo.
  O SIFAB orienta a instrução documental; não substitui a contabilidade.
- Dinheiro em tipo decimal, nunca ponto flutuante. Toda ação relevante fica na auditoria (quem, quando, o quê, justificativa).
- Testes usam apenas dados fictícios. Nunca simule sucesso de banco, eSocial ou outra integração externa.

## 2. Abertura do processo de folha

**O processo de folha é um tipo de processo do módulo de Processos (Protocolo), não um menu novo.** "Folha de Pagamento" aparece na
lista de tipos ao clicar em Abrir processo. Ao escolhê-lo, o formulário troca o assunto e o interessado pelos campos da folha. O
processo fica na caixa do setor, com a mesma numeração, os mesmos prazos e a mesma tramitação dos demais, e as abas da seção 5 aparecem
na própria tela do processo. Concluir ou arquivar pelos botões comuns não pode pular a verificação de encerramento da seção 6.

Ao abrir um processo do tipo FOLHA DE PAGAMENTO, ofereça:

- **Opção A, gerar nova folha:** o usuário informa competência, modalidade, categoria, unidade gestora e fundo/fonte. O motor
  usa os cadastros, as rubricas permanentes, os lançamentos, as férias, os afastamentos, os dependentes e os parâmetros.
  O usuário confere, corrige o dado **na origem** e recalcula antes de fechar.
- **Opção B, vincular folha já gerada:** a folha entra como está. A vinculação **não recalcula** nada, e os demonstrativos e
  totais da versão vinculada vão para o processo.

Modalidades: mensal normal, suplementar, 13º, adiantamento de 13º, diferenças retroativas e outras previamente autorizadas.
Categorias: servidores ativos, aposentados e pensionistas. Cada folha é identificada por competência, modalidade, categoria,
unidade gestora e fundo/fonte.

**Atenção à separação entre aposentados e pensionistas.** No SIST, protótipo em que esta solução foi testada, eles são
calculados juntos em cada massa e os totais são separados depois, porque a mesma pessoa pode receber os dois benefícios.
Se o SIFAB separar as folhas, garanta que o **IRRF seja consolidado por CPF no mês** e que o **teto da contribuição da pensão
seja aplicado sobre o total das cotas do mesmo instituidor**. Sem isso, o imposto sai errado. Traga essa decisão para mim.

## 3. Folha suplementar

Crie a opção ABRIR FOLHA SUPLEMENTAR no mesmo Abrir processo, e também a partir do processo da folha principal, com processo próprio ligado ao processo da folha principal, para que empenho, liquidação,
autorização e pagamento fiquem individualizados.

**Campos obrigatórios:** competência de pagamento, competências de referência, categoria, motivo, fundamentação administrativa
ou legal, documento que fundamenta o pagamento, beneficiários, rubricas, valores e responsável pelo lançamento. A folha
principal é informada quando existir.

**Motivos:** diferenças remuneratórias, valores não pagos, revisão de benefício, correção de lançamentos, retroativos, decisão
administrativa ou judicial, e outros justificados.

**Regras de cálculo, que são o ponto mais sensível desta entrega:**

1. Entram **somente** os beneficiários e valores selecionados. As rubricas permanentes da folha principal não se repetem.
2. Lançamento feito para a suplementar não pode entrar em nenhuma folha mensal, nem na mesma competência nem nas seguintes.
3. **IRRF incremental:** some o que a pessoa já recebeu no mês de pagamento (folha mensal e outras suplementares), calcule o
   imposto do total e desconte o que já foi retido. Nunca aplique a tabela de novo só sobre o valor da suplementar.
4. Por causa do item 3, a **folha mensal da competência precisa estar fechada** antes de calcular a suplementar. Suplementares
   da mesma competência fecham em ordem. A folha mensal não reabre enquanto houver suplementar calculada ou fechada ligada a ela.
5. **Contribuição incremental, pela competência de referência:** calcule sobre o que já foi pago naquele mês mais o valor novo
   e subtraia o já calculado, usando a alíquota e o teto daquele mês.
6. Referência de **ano anterior** segue a tributação de rendimentos acumulados (RRA), em separado.
7. **Duplicidade:** a mesma rubrica para o mesmo beneficiário e a mesma competência de referência, em outra suplementar, só
   passa com justificativa. Rubrica já paga na referência gera aviso para conferir se o lançamento é só a diferença. Diferença
   apurada só pode estar em uma folha.
8. Permita várias suplementares na mesma competência, com número próprio. Alterar os lançamentos de uma suplementar já
   calculada apaga o cálculo e exige novo cálculo e nova conferência.
9. Pensão alimentícia ativa gera aviso para conferir na decisão se incide sobre o valor.

## 4. Situações, versões e atestos

Exiba estas situações: em elaboração, calculada, em conferência, conferida, aprovada, fechada para pagamento, em instrução
financeira, pagamento em processamento, pagamento comprovado e concluída.

**Recomendação:** derive a situação do processo a partir do estado da folha, dos atestos, dos registros e dos pagamentos, em
vez de criar um segundo campo de status que possa divergir do estado real da folha.

- Cada cálculo gera uma **versão** com número, autor, data, totais, resumo por beneficiário e hash SHA-256 dos valores.
- Recalcular **invalida, sem apagar,** os atestos anteriores, limpa o checklist e exige nova conferência.
- Conferir exige checklist completo e nenhuma inconsistência em aberto, mesmo quando feito pela tela da folha.
- Aprovar pede a senha do usuário e grava o hash aprovado. Fechar confere se o hash ainda é o mesmo.
- Folha fechada ou com pagamento não muda em silêncio. Processo concluído só se corrige por folha suplementar.
- Registre quem calculou, conferiu, aprovou, fechou e autorizou. A segregação de funções deve ser um parâmetro por instituição.

## 5. Abas do processo

1. **Dados gerais:** identificação, situação, responsáveis, folha principal e suplementares relacionadas.
2. **Demonstrativos:** totais, por rubrica, movimentações e histórico de versões.
3. **Conferência:** checklist, avisos do cálculo, inconsistências, pareceres e atestos.
4. **Execução orçamentária:** registro e documento dos empenhos feitos externamente.
5. **Liquidação:** documentos comprobatórios, atestos e registros externos.
6. **Autorização e pagamento:** ordens, remessas, comprovantes, retornos e conciliação.
7. **Encargos e consignações:** contribuições, IRRF, retenções e repasses, apurado na folha × registrado.
8. **Tramitação:** a tramitação normal do processo (despachos, movimentações, responsáveis e anexos), sem duplicar tela.
9. **Encerramento:** verificação de documentos obrigatórios, pendências e relatório final.

**Demonstrativos em PDF, gerados da versão calculada e anexados automaticamente ao fechar, com hash:** folha sintética, folha
analítica, previdenciário, IRRF, consignações, movimentações e relação bancária. Registro externo exige documento anexado.
Cancelar um registro significa inativá-lo com motivo; nada é apagado.

## 6. Pagamento e encerramento

- **Remessa ao banco não comprova pagamento.** Só valem o retorno do banco ou o comprovante anexado.
- Pagamento feito fora do sistema só é aceito se os comprovantes somarem exatamente o líquido da folha.
- Crédito rejeitado fica visível como pendência até ser pago.
- Encerrar exige folha fechada, pagamento comprovado, nenhum crédito rejeitado em aberto, nenhuma inconsistência em aberto e os
  documentos obrigatórios, com a lista configurável por instituição. Diferença em recolhimentos deve ser mostrada como aviso.
- O encerramento pede senha e despacho final, gera o relatório final e conclui o processo.

## 7. Pontos que costumam passar despercebidos

Procure no código **todo lugar que trata "não é mensal" como 13º** ou que filtra apenas a folha mensal. No SIST foi preciso
rever os seguintes itens; confira os equivalentes no SIFAB:

- **Ficha financeira e controle de contribuições:** o valor da suplementar soma no mês, não vira 13º.
- **DIPR e relatórios previdenciários:** devem incluir a contribuição da suplementar.
- **Informe de rendimentos:** deve somar a suplementar.
- **Listas de lançamentos:** não podem mostrar nem permitir editar lançamento de suplementar pelas telas comuns.
- **Exclusão de folha:** deve impedir a exclusão enquanto houver suplementar ligada e respeitar a ordem de apagar contracheques
  e lançamentos.
- **eSocial:** o S-1207 é único por CPF e período de apuração. A suplementar exige **retificar o evento da competência juntando
  os demonstrativos**, nunca enviar um segundo. No SIST essa etapa continua pendente e a geração é recusada com aviso. Traga uma
  proposta para o SIFAB, conferida no Manual de Orientação do eSocial e no leiaute vigente.

## 8. Critérios de aceite (testes automatizados com dados fictícios)

1. Gerar a mesma folha mensal duas vezes é recusado.
2. Vincular folha já calculada não altera a data nem os valores do cálculo.
3. Recalcular invalida atestos, derruba a aprovação e guarda as duas versões.
4. Conferir sem checklist e fechar sem aprovar são recusados, inclusive pela tela da folha.
5. Fechar anexa todos os demonstrativos em PDF, com hash.
6. Suplementar não repete rubricas permanentes e paga só os selecionados.
7. Pessoa com folha mensal e suplementar no mesmo mês tem o IRRF total igual ao de uma tabela única sobre a soma dos rendimentos.
8. Contribuição da suplementar respeita a alíquota e o teto da competência de referência.
9. Lançamento e diferença da suplementar não voltam a ser pagos na folha mensal seguinte.
10. Uma diferença não entra em duas suplementares.
11. Remessa sem retorno nem comprovante não vira "pagamento comprovado". Comprovante com soma diferente do líquido é recusado.
12. Crédito rejeitado impede o encerramento. Processo concluído impede a reabertura da folha.
13. Testes antigos de folha, relatórios e pagamento continuam passando.

## 9. Forma de entrega

Entregue por etapas, nesta ordem: (a) versões e atestos, (b) processo com opções A e B e abas, (c) suplementar, (d) pagamento e
encerramento, (e) relatórios e eSocial. Faça cada etapa com migração reversível, testes e nota de atualização. Antes de ir para
produção, teste em homologação com uma cópia da base. As regras tributárias e previdenciárias (IRRF, RRA, teto, alíquotas locais)
devem ser validadas pelo responsável contábil antes da liberação.
