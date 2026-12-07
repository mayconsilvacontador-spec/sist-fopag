# Prompt para o TI — SIFAB: marcar o dado na página do processo digitalizado e ajuda didática do checklist

Você vai evoluir o SIFAB em produção. Antes de alterar qualquer coisa, leia o código do **leitor de processos da
Deliberação 260** (envio do PDF, leitura/OCR, checklist do FATIMA, visualizador de páginas) e me devolva um **mapa do que já
existe** e um **plano por etapas**. Aponte o que conflitar com o que o SIFAB já faz, em vez de decidir sozinho.

## 1. O problema

Hoje o leitor acha sozinho o dado (nome, data do ato, valor dos proventos etc.) e mostra a página com um **retângulo
vermelho** em volta. Em processo digitalizado, o OCR erra ou não encontra o dado, e a pessoa fica sem saída: ou aceita o
errado, ou digita tudo sem dizer de onde tirou.

**O que queremos:** a própria pessoa **arrasta um retângulo sobre a página** onde está o dado. O sistema lê **só o que está
dentro do retângulo**, sugere o valor, a pessoa confere e grava — e o dado fica guardado **com a origem** (arquivo, página e
posição), igual ao que o leitor acha sozinho. Assim o TCE e a auditoria sabem exatamente de onde saiu cada informação.

## 2. Regras que não podem ser quebradas

- **Nada é gravado sem a pessoa conferir.** A leitura da área só SUGERE; o valor gravado é o que ela confirmou.
- O valor passa pela **mesma validação do tipo do item** usada quando a pessoa digita (data, competência, dinheiro, CPF,
  sim/não, opção de lista). Valor inválido é recusado com mensagem clara.
- Toda gravação vai para a **auditoria** (quem, quando, qual item, arquivo e página).
- O dado selecionado fica marcado como **"selecionado na página"**, diferente de "lido pelo sistema" e de "digitado".
- Só grava em leitura **em aberto** (não concluída/descartada). Só quem tem permissão de **editar** a leitura grava; quem só
  **visualiza** pode testar a leitura da área.
- Testes só com PDFs fictícios gerados no próprio teste. Nunca usar processo real.

## 3. Como funciona na tela

No visualizador da página (o mesmo que hoje mostra o retângulo vermelho):

1. Botão **"Selecionar na página"**. Ao clicar, a página aparece **inteira** (não só o recorte em volta do dado) e o cursor
   vira uma cruz.
2. A pessoa **arrasta o mouse** sobre o dado. Enquanto arrasta, aparece um retângulo tracejado.
3. Ao soltar, a tela envia ao servidor a posição do retângulo em **frações da imagem** (0 a 1: esquerda, topo, direita,
   baixo) — assim não importa o zoom nem o tamanho da tela.
4. Aparece um quadro com:
   - **"Texto lido"** (o que está dentro da área) e **como foi lido** ("texto do PDF" ou "leitura da imagem (OCR)");
   - um campo com o **valor sugerido** já preenchido — caixa de texto, ou lista quando o item é de opções;
   - botões **Usar** e **Cancelar**.
5. Ao clicar em **Usar**, o valor é validado e gravado; o checklist atualiza e a página passa a mostrar o retângulo
   vermelho **na área que a pessoa escolheu**.
6. Se nenhum item do checklist estiver escolhido, o botão pede para escolher o item antes.
7. Ao passar o mouse no item do checklist, a origem aparece como "arquivo · pág. N **(área selecionada na página)**".

## 4. O que o servidor faz

### 4.1 Ler a área — `POST .../leituras/{id}/regiao/`

Entrada: `item` (chave do checklist), `arquivo` (id do PDF), `pagina` (1, 2, ...), `fracao` = `[x0, y0, x1, y1]` (0–1).

1. Abrir a página do PDF. **Se a página foi endireitada na leitura** (digitalização deitada/de cabeça para baixo), aplicar a
   mesma rotação, porque a pessoa selecionou sobre a imagem em pé.
2. Converter as frações para coordenadas da página mostrada (fração × largura/altura). Área menor que ~3 pontos = recusar
   ("Selecione uma área maior").
3. Converter para a página **sem rotação** (matriz inversa da rotação) para recortar/ler.
4. **Ler o texto:**
   - página com **texto digital** (PDF gerado pelo computador) → pegar o texto do PDF só dentro do retângulo;
   - página **digitalizada** (imagem) ou texto vazio → **OCR só do recorte em alta resolução (400 dpi)**: imagem em tons de
     cinza e em preto e branco (limiar automático de Otsu), Tesseract em português nos modos "bloco" (psm 6) e "linha única"
     (psm 7); fica a leitura com **mais letras e números**.
5. Limpar espaços/linhas vazias e **sugerir o valor pelo tipo do item**:
   - data → primeira data válida no formato dd/mm/aaaa;
   - competência → mm/aaaa;
   - dinheiro → **o último valor monetário** da área (ex.: "Proventos R$ 4.174,38" → 4.174,38);
   - CPF → o CPF encontrado;
   - sim/não → SIM ou NÃO;
   - texto → o texto lido (até 240 caracteres);
   - opção de lista → sem sugestão (a pessoa escolhe).
6. Devolver: `texto`, `via` (texto do PDF / OCR), `sugestao`, `caixa` (retângulo em coordenadas da página, no **mesmo padrão
   das caixas que o leitor já guarda**, para o visualizador desenhar igual), `arquivo`, `pagina`.

Esta chamada **não grava nada**.

### 4.2 Usar o valor — `POST .../leituras/{id}/regiao/usar/`

Entrada: `item`, `arquivo`, `pagina`, `caixa`, `texto` (o lido), `valor` (o conferido pela pessoa).

1. Travar a leitura para gravação (evitar duas gravações ao mesmo tempo) e conferir que está em aberto.
2. Validar o item (existe no checklist; itens de tabela de salários não usam este caminho).
3. Validar o valor pelo tipo (mesma função usada no "digitar"); opção tem de estar na lista.
4. Gravar no item: valor, texto, e a **origem** = arquivo, nome do arquivo, página, caixa, trecho, `selecionado: true`,
   data/hora e usuário. Itens que aceitam **várias linhas** (ex.: parcelas) acrescentam uma linha em vez de substituir.
5. Registrar na auditoria: "<item> selecionado na página N de <arquivo>".
6. Devolver o checklist atualizado.

## 5. Junto com isso (recomendado): ver o processo inteiro

A seleção só ajuda se a pessoa **achar a página**. Por isso, no mesmo visualizador:

- escolher o arquivo; botões **página anterior / seguinte**; caixa para **ir direto para a página N**;
- lista **"Ir para o documento…"** com os documentos que o leitor reconheceu (portaria, contracheque, CTC, certidão...)
  e o intervalo de páginas de cada um;
- aviso **"Você está em: <documento>"** conforme a página aberta.

O servidor devolve, junto com o checklist, um índice simples: `[{id, nome, paginas, documentos: [{tipo, nome, de, ate}]}]`.

## 6. Ajuda didática em cada item do checklist ("O que é, por que e onde achar")

**O problema:** quem confere a remessa nem sempre sabe o que é cada dado, por que o FATIMA pede e em qual documento ele
está de forma confiável. Por isso cada item do checklist (e cada documento do passo 7 — Anexo II) tem uma ajuda com:

- **O que é** — o dado em linguagem simples (ex.: "Nome completo do servidor.");
- **Por que o FATIMA pede** — para que o TCE usa (ex.: "Identifica o servidor no FATIMA (passo 1)...");
- **Onde achar com segurança** — qual documento é a FONTE OFICIAL e o que conferir (ex.: "Documento de identidade...
  Se o nome mudou, vale a certidão mais recente");
- **A busca procura primeiro em** — a lista dos documentos preferidos do item, na ordem em que a busca os usa.

**Onde aparece:**

1. **Ao passar o mouse** (ou dar foco pelo teclado) no ícone de interrogação ao lado de cada item do checklist: um balão
   (com pequeno atraso, ~300 ms, para não piscar) com os quatro blocos acima e, se o item já tem valor, **"Tirado de:"
   arquivo · pág. N** — com "(área selecionada na página)" quando veio da seleção da seção 3, ou "(digitado)".
2. **Fixo no quadro da busca** do item escolhido: um bloco recolhível "O que é, por que e onde achar", aberto por padrão,
   logo acima do campo de busca (é o da imagem que enviei).

**Como fazer:**

- Os textos ficam no **servidor**, num cadastro/dicionário por chave do item (uma entrada por item do checklist e uma por
  documento do Anexo II). A API do checklist devolve, em cada item, `ajuda = {o_que, por_que, onde, documentos[]}`
  (documentos = nomes legíveis dos tipos preferidos). A tela só mostra — não tem texto fixo no frontend.
- Texto **geral, válido para qualquer RPPS** — sem regra fixa de um ente (o SIFAB atende vários órgãos).
- Teste: todo item do checklist tem ajuda (nenhum fica sem); todo documento do passo 7 tem ajuda.
- Os textos que já usamos estão no **Anexo** no fim deste documento e podem ser copiados como estão (o TI pode revisar a
  redação comigo).

## 7. Testes mínimos (dados fictícios)

1. PDF fictício de 1 página com três linhas (ex.: "PORTARIA N 123/2025", "Publicado em 03/07/2025",
   "Proventos R$ 4.174,38"). Selecionar só a linha da publicação → o texto contém a data e **não** contém "PORTARIA";
   sugestão = 03/07/2025; caixa = fração × tamanho da página.
2. Selecionar a linha dos proventos → sugestão = 4.174,38.
3. Área minúscula → recusada.
4. Gravar pela API → o item fica com o valor, `selecionado: true`, página e caixa iguais às devolvidas na leitura.
5. Gravar data inválida (32/13/2025) → recusado com erro de regra de negócio.
6. Página digitalizada (imagem) → passa pelo OCR do recorte.
7. Página que foi endireitada na leitura → a caixa gravada bate com a posição em que a pessoa selecionou.

## 8. Referência

A solução foi construída e testada no **SIST** (protótipo). Arquivos de referência, se o TI quiser comparar:

- servidor: `backend/apps/leitura/regiao.py` (leitura da área e gravação), endpoints `regiao` e `regiao/usar` em
  `backend/apps/leitura/views.py`, índice do processo em `backend/apps/leitura/busca.py` (`files_index`);
- tela: `frontend/src/components/leitura/remessa.tsx` (visualizador com "Selecionar na página" e navegação do processo);
- ajuda didática: `backend/apps/leitura/ajuda.py` (textos `AJUDA` e `AJUDA_DOCS`), incluída no checklist por `busca.checklist`;
  na tela, `HelpPop` (balão) e `HelpBox` (quadro da busca) em `remessa.tsx`;
- testes: `backend/tests/test_regiao_selecionada.py` e `backend/tests/test_remessa_busca.py`.

Entregue primeiro o mapa e o plano; depois implemente por etapas (1: ler a área; 2: gravar com origem; 3: navegação do
processo; 4: ajuda didática), com os testes de cada etapa.

## Anexo — textos da ajuda (podem ser usados como estão)

### Dados do checklist

**Nome do servidor** (`servidor.nome`)

- O que é: Nome completo do servidor.
- Por que o FATIMA pede: Identifica o servidor no FATIMA (passo 1) e no arquivo do ato; o TCE confere se é o mesmo em todos os documentos.
- Onde achar com segurança: Documento de identidade (fonte oficial). Se o nome mudou (casamento, divórcio), vale a certidão mais recente — a portaria deve trazer o nome atual.
- A busca procura primeiro em: Documento de identidade / CPF · Ato de concessão / portaria · Contracheque / demonstrativo de pagamento

**CPF** (`servidor.cpf`)

- O que é: CPF do servidor (11 dígitos).
- Por que o FATIMA pede: É a chave do servidor no TCE; o FATIMA confere o dígito verificador.
- Onde achar com segurança: Documento de identidade / CPF (fonte oficial). O contracheque serve só para conferir.
- A busca procura primeiro em: Documento de identidade / CPF · Contracheque / demonstrativo de pagamento

**Data de nascimento** (`servidor.nascimento`)

- O que é: Data de nascimento.
- Por que o FATIMA pede: A idade é requisito da regra de aposentadoria: entra na Análise da concessão (passo 8 do FATIMA).
- Onde achar com segurança: Identidade ou certidão de nascimento. Evite a ficha financeira como fonte: pode ter erro de digitação.
- A busca procura primeiro em: Documento de identidade / CPF · Certidão de nascimento · Ficha financeira / histórico de salários

**Sexo** (`servidor.sexo`)

- O que é: Sexo do servidor.
- Por que o FATIMA pede: Muda os requisitos de idade e de tempo das regras (as exigências da mulher são menores).
- Onde achar com segurança: Certidão de nascimento ou de casamento. O RG quase nunca traz o sexo.
- A busca procura primeiro em: Documento de identidade / CPF · Certidão de nascimento

**Matrícula** (`vinculo.matricula`)

- O que é: Matrícula do servidor no órgão.
- Por que o FATIMA pede: O FATIMA localiza o servidor pela matrícula. Os arquivos importados (SalContr.txt e outros) só entram se a matrícula for IGUAL à do passo 1 já cadastrado.
- Onde achar com segurança: Contracheque e portaria. Atenção ao dígito: use a matrícula exatamente como está cadastrada no e-TCERJ.
- A busca procura primeiro em: Contracheque / demonstrativo de pagamento · Ato de concessão / portaria · Ficha financeira / histórico de salários

**Cargo** (`vinculo.cargo`)

- O que é: Cargo em que o servidor se aposenta.
- Por que o FATIMA pede: Define os requisitos de tempo no cargo e de magistério, e a base dos proventos.
- Onde achar com segurança: Portaria (fonte oficial). O contracheque do último mês em atividade confirma.
- A busca procura primeiro em: Ato de concessão / portaria · Contracheque / demonstrativo de pagamento · Ficha financeira / histórico de salários

**Tipo de processo** (`processo.tipo`)

- O que é: Tipo do processo: aposentadoria, pensão ou revisão.
- Por que o FATIMA pede: Cada tipo tem campos e arquivos diferentes no FATIMA.
- Onde achar com segurança: Escolha pelo assunto do processo (capa e portaria).

**Pensão: nº do processo TCE-RJ da inatividade (ou “faleceu em atividade”)** (`pensao.processo_tce`)

- O que é: Número do processo no TCE-RJ da aposentadoria do instituidor.
- Por que o FATIMA pede: O TCE liga a pensão ao processo da aposentadoria já julgado. Se o servidor faleceu em atividade, informe isso.
- Onde achar com segurança: Ofício, recibo ou decisão do TCE da aposentadoria do instituidor.
- A busca procura primeiro em: Tribunal de Contas (envio / decisão) · Ato de concessão / portaria

**Cargo inicial (termo de posse)** (`vinculo.cargo_inicial`)

- O que é: Cargo em que o servidor ingressou (posse).
- Por que o FATIMA pede: O FATIMA pede o cargo de ingresso: com ele se apura o tempo na carreira e se houve transformação de cargo.
- Onde achar com segurança: Termo de posse ou ato de nomeação (fonte oficial). Histórico funcional e CTC confirmam.
- A busca procura primeiro em: TERMO_POSSE · Certidão de Tempo de Contribuição · Ato de concessão / portaria

**Carreira** (`vinculo.carreira`)

- O que é: NOME da carreira (ex.: Magistério, Saúde, Administrativa).
- Por que o FATIMA pede: As regras com "tempo na carreira" (ex.: EC 41 art. 6º, EC 47 art. 3º) usam esse dado na Análise da concessão.
- Onde achar com segurança: Histórico funcional, termo de posse ou plano de cargos. Atenção: o "tempo de carreira" que aparece na memória de cálculo é outra informação — aqui vai o nome da carreira.
- A busca procura primeiro em: TERMO_POSSE · Certidão de Tempo de Contribuição · Ficha financeira / histórico de salários

**Data de ingresso no cargo (posse) — define INSS ou RPPS de origem** (`vinculo.admissao`)

- O que é: Data de ingresso no cargo (posse / início do exercício).
- Por que o FATIMA pede: Separa o tempo do INSS (antes do início do RPPS) do tempo do RPPS, sugere a forma de admissão e decide os requisitos de ingresso das regras de transição (ex.: ingresso até 31/12/2003 para integralidade e paridade).
- Onde achar com segurança: Termo de posse (fonte oficial). Ficha financeira, CTC e histórico funcional confirmam.
- A busca procura primeiro em: TERMO_POSSE · Ficha financeira / histórico de salários · Certidão de Tempo de Contribuição · Contracheque / demonstrativo de pagamento · Histórico / ficha funcional

**Forma de admissão** (`vinculo.forma_admissao`)

- O que é: Como o servidor entrou: concurso, nomeação direta, contrato.
- Por que o FATIMA pede: O FATIMA exige. Quem ingressou antes do regime estatutário do ente entrou sem concurso para o cargo ("Nomeação direta sem Concurso Público"); o marco fica na Configuração do RPPS.
- Onde achar com segurança: Ato de nomeação e histórico funcional. O sistema sugere pela data de ingresso — confira no ato.

**Filiado à previdência complementar** (`vinculo.previdencia_complementar`)

- O que é: Se o servidor é filiado à previdência complementar.
- Por que o FATIMA pede: Quem é filiado tem os proventos limitados ao teto do RGPS.
- Onde achar com segurança: Histórico funcional ou termo de adesão. Só se aplica a quem ingressou depois da lei da previdência complementar.

**Nº do processo na origem** (`processo.numero`)

- O que é: Número do processo administrativo da aposentadoria no RPPS.
- Por que o FATIMA pede: O FATIMA identifica a remessa por esse número; os arquivos importados exigem o MESMO número do passo 1.
- Onde achar com segurança: Capa do processo (autuação). Use o número exatamente como cadastrado no e-TCERJ.
- A busca procura primeiro em: Capa / autuação do processo · Ato de concessão / portaria · Requerimento

**Nº do ato (portaria)** (`ato.numero`)

- O que é: Número do ato de concessão (portaria, decreto...).
- Por que o FATIMA pede: Identifica o ato no TCE (arquivo do ato e passo 1).
- Onde achar com segurança: Portaria de aposentadoria (cabeçalho).
- A busca procura primeiro em: Ato de concessão / portaria

**Data do ato** (`ato.data`)

- O que é: Data em que o ato foi assinado.
- Por que o FATIMA pede: O TCE confere a sequência: requerimento → ato → publicação.
- Onde achar com segurança: Portaria (data junto da assinatura, no fim do ato).
- A busca procura primeiro em: Ato de concessão / portaria

**Data da publicação** (`ato.publicacao`)

- O que é: Data em que o ato foi publicado.
- Por que o FATIMA pede: O ato só vale depois de publicado; em geral é a data de validade da aposentadoria.
- Onde achar com segurança: Página do diário/boletim oficial onde saiu o ato — não a data escrita na portaria.
- A busca procura primeiro em: Publicação do ato · Ato de concessão / portaria

**Fundamentação legal** (`ato.fundamentacao`)

- O que é: Fundamento legal da aposentadoria, com artigo e inciso.
- Por que o FATIMA pede: Define a regra que o TCE analisa e a forma de cálculo dos proventos (média ou integralidade).
- Onde achar com segurança: Portaria (trecho "com fundamento em..."). A memória de cálculo deve citar a mesma regra.
- A busca procura primeiro em: Ato de concessão / portaria · Memória de cálculo / minuta

**Data de validade (início dos efeitos)** (`ato.vigencia`)

- O que é: Data de início dos efeitos da aposentadoria (validade).
- Por que o FATIMA pede: É a data em que os requisitos são conferidos na Análise da concessão e a data de início dos proventos.
- Onde achar com segurança: Portaria ("com efeitos a partir de..."). Se o ato não diz, vale a data da publicação.
- A busca procura primeiro em: Ato de concessão / portaria

**Fundamentação constitucional (lista do FATIMA)** (`ato.fundamentacao_fatima`)

- O que é: A fundamentação escolhida na lista fechada do FATIMA.
- Por que o FATIMA pede: O FATIMA só aceita as opções da lista; dela sai a forma de cálculo da Planilha de proventos.
- Onde achar com segurança: Escolha a opção que corresponde à fundamentação escrita na portaria.

**Data do requerimento** (`requerimento.data`)

- O que é: Data do pedido de aposentadoria.
- Por que o FATIMA pede: Na aposentadoria voluntária, prova que o servidor pediu; pode ser a data-base do cálculo.
- Onde achar com segurança: Requerimento protocolado (carimbo/data do protocolo) ou capa do processo.
- A busca procura primeiro em: Requerimento · Capa / autuação do processo

**Meio de publicação** (`ato.meio_publicacao`)

- O que é: Onde o ato foi publicado (nome do jornal/boletim e edição).
- Por que o FATIMA pede: O TCE confere a publicação oficial do ato.
- Onde achar com segurança: Página da publicação (cabeçalho do diário/boletim).
- A busca procura primeiro em: Publicação do ato · Ato de concessão / portaria

**Natureza do ato** (`ato.natureza`)

- O que é: Tipo do ato: portaria, decreto, resolução.
- Por que o FATIMA pede: Campo do arquivo do ato no FATIMA.
- Onde achar com segurança: Cabeçalho do ato.

**Legislação local que fundamenta a concessão** (`ato.legislacao_local`)

- O que é: Lei do ente que adota ou complementa a regra ("c/c Lei ...").
- Por que o FATIMA pede: O FATIMA pede a norma local junto da fundamentação constitucional.
- Onde achar com segurança: Portaria (trecho "c/c"). A sugestão vem da Configuração do RPPS.
- A busca procura primeiro em: Ato de concessão / portaria · Memória de cálculo / minuta

**Classificação da data de validade** (`ato.classificacao_validade`)

- O que é: De onde vem a data de validade (publicação, requerimento, laudo...).
- Por que o FATIMA pede: Diz ao TCE qual critério da lei local foi usado para a data de início.
- Onde achar com segurança: Lei local (dispositivo da data de validade) e a própria portaria.

**Decorre de decisão judicial** (`ato.decisao_judicial`)

- O que é: Se a aposentadoria decorre de decisão judicial.
- Por que o FATIMA pede: O TCE trata de forma diferente o ato que cumpre decisão judicial.
- Onde achar com segurança: Portaria (menciona o processo judicial); anexe a decisão e a certidão de trânsito em julgado.

**Períodos de CTC e averbação** (`tempo.certidoes`)

- O que é: Períodos de outros regimes (CTC) e averbações.
- Por que o FATIMA pede: Vão para os arquivos de tempo (TempServAntes/Apos): contam para os requisitos e mostram o direito a COMPREV.
- Onde achar com segurança: Certidão de Tempo de Contribuição: número, órgão emissor, períodos e tempo LÍQUIDO em dias.
- A busca procura primeiro em: Certidão de Tempo de Contribuição · AVERBACAO

**Mês da última remuneração na atividade** (`ultima.competencia`)

- O que é: Mês da última remuneração em atividade.
- Por que o FATIMA pede: Referência do arquivo UltRemun: base da integralidade e limite dos proventos.
- Onde achar com segurança: Contracheque do mês anterior à inativação (último pago em atividade).
- A busca procura primeiro em: Contracheque / demonstrativo de pagamento

**Rubricas da última remuneração** (`ultima.rubricas`)

- O que é: Cada parcela da última remuneração (vencimento, triênio, gratificações...).
- Por que o FATIMA pede: Vão para o UltRemun com valor e fundamento legal; na integralidade viram as parcelas dos proventos.
- Onde achar com segurança: Contracheque do mês anterior à inativação. Parcela sem fundamento nos documentos costuma ser a que NÃO vai para a aposentadoria: leve à análise jurídica.
- A busca procura primeiro em: Contracheque / demonstrativo de pagamento

**Salários de contribuição (mês a mês)** (`salarios`)

- O que é: Salário de contribuição de cada mês desde julho de 1994.
- Por que o FATIMA pede: Vão para o SalContr.txt com 100% dos meses (não só os 80% maiores); servem para conferir a média.
- Onde achar com segurança: Ficha financeira: a linha da BASE de contribuição, ou o DESCONTO previdenciário (dividido pela alíquota da época). Valores da época, sem atualização.
- A busca procura primeiro em: Ficha financeira / histórico de salários · Histórico das contribuições previdenciárias (salários)

**Média dos salários de contribuição** (`calculo.media`)

- O que é: Valor da média dos salários de contribuição.
- Por que o FATIMA pede: Vai no campo Média do passo 4 do FATIMA — o valor da média, NÃO a soma dos meses.
- Onde achar com segurança: Memória de cálculo dos proventos.
- A busca procura primeiro em: Memória de cálculo / minuta

**Valor dos proventos** (`proventos.valor`)

- O que é: Valor total dos proventos fixado no ato.
- Por que o FATIMA pede: O TCE confere o valor com a memória de cálculo e com o primeiro contracheque de aposentado.
- Onde achar com segurança: Portaria (fonte oficial). Memória de cálculo e primeiro contracheque após a aposentadoria confirmam.
- A busca procura primeiro em: Ato de concessão / portaria · Memória de cálculo / minuta · Contracheque / demonstrativo de pagamento

**Parcelas dos proventos** (`proventos.rubricas`)

- O que é: Parcelas dos proventos.
- Por que o FATIMA pede: Vão para o Provento.txt. Pela MÉDIA = uma única "Parcela Única (MÉDIA)"; por INTEGRALIDADE = cada parcela da última remuneração que integra os proventos.
- Onde achar com segurança: Portaria e memória de cálculo; o primeiro contracheque após a aposentadoria confirma.
- A busca procura primeiro em: Memória de cálculo / minuta · Contracheque / demonstrativo de pagamento

**Houve refixação dos proventos depois da data de validade** (`proventos.refixacao`)

- O que é: Se os proventos foram refixados depois da data de validade.
- Por que o FATIMA pede: O TCE precisa saber de ato posterior que mudou o valor.
- Onde achar com segurança: Portaria de refixação e a sua publicação.
- A busca procura primeiro em: Ato de concessão / portaria · Portaria de outro assunto (férias, licença...)

**Acumulação de cargos** (`acumulacao`)

- O que é: Se o servidor acumula outro cargo, emprego ou proventos.
- Por que o FATIMA pede: O TCE confere se a acumulação é permitida (CF, art. 37, XVI).
- Onde achar com segurança: Declaração de acumulação assinada pelo servidor.
- A busca procura primeiro em: Declaração de (não) acumulação

### Documentos do passo 7 (Anexo II)

**Ato de aposentadoria (portaria)**

- Por que o FATIMA pede: Prova a concessão: é o documento que o TCE julga.
- Onde achar com segurança: Número, data, nome, matrícula, cargo, fundamentação, parcelas, valor e assinatura.

**Publicação do ato**

- Por que o FATIMA pede: O ato só produz efeito depois de publicado.
- Onde achar com segurança: Nome e edição do veículo, data e o texto do ato.

**Documento de identificação**

- Por que o FATIMA pede: Comprova nome, CPF, nascimento e sexo.
- Onde achar com segurança: Identidade e CPF; certidão quando o RG não traz o sexo ou o nome mudou.

**Memória de cálculo dos proventos**

- Por que o FATIMA pede: Mostra como o valor foi calculado.
- Onde achar com segurança: Regra, todos os meses, média (não a soma), fator e cada parcela.

**Contracheque do mês anterior à inativação**

- Por que o FATIMA pede: Base da última remuneração (UltRemun).
- Onde achar com segurança: Competência, todas as rubricas com valor e a base de contribuição.

**Primeiro contracheque após a aposentadoria**

- Por que o FATIMA pede: Comprova o pagamento dos proventos fixados no ato.
- Onde achar com segurança: Primeiro mês pago como aposentado, com as parcelas e o total iguais aos do ato.

**Ficha financeira**

- Por que o FATIMA pede: Prova os salários de contribuição do SalContr.txt.
- Onde achar com segurança: Todos os meses desde 07/1994, com a base e o desconto previdenciário.

**Certidão de tempo de contribuição / averbação**

- Por que o FATIMA pede: Prova o tempo de outros regimes.
- Onde achar com segurança: Número, emissor, períodos e tempo líquido em dias.

**Declaração de acumulação de cargos**

- Por que o FATIMA pede: Prova que não há acumulação ilícita.
- Onde achar com segurança: Se acumula ou não; data e assinatura do servidor.
