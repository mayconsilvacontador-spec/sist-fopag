# SIST — Sistema Integrado de Gestão de RPPS

Sistema de gestão de Regime Próprio de Previdência Social. Instituição inicial: PREVIBAM (Barra Mansa), mas a
arquitetura é multi-instituição. Responder ao usuário em **português do Brasil**, em linguagem simples
(o usuário é contador, não programador).

Documentação de referência: `README.md` (instalação), `docs/ARQUITETURA.md` (decisões, roadmap por fases),
`docs/MODELO_DADOS.md` (modelo relacional). Ler antes de criar módulos novos.

## Estrutura

- `backend/` — Django 5.2 + DRF, apps por domínio em `backend/apps/` (core, accounts, institutions, audit, alerts,
  dashboard, search, actuarial, cadastros, people, employment, protocolo, previdencia, concessao, folha, esocial,
  financeiro, portal). Settings em `backend/config/settings.py`,
  lidos de `backend/.env`.
  - `cadastros`: entes, órgãos (código SIGFIS), cargos, lotações, bancos, agências.
  - `people`: Cadastro Único (pessoa por CPF), endereços/contas com vigência, dependências, documentos versionados.
    Importação (`importers/sprev.py`, tela Cadastros › Importação): leiaute SPREV + arquivos COMPLEMENTARES do SIST
    no mesmo lote (`importers/complementar.py`, reconhecidos pelo cabeçalho: PESSOAS_COMPLEMENTO, ENDERECOS,
    CONTAS_BANCARIAS, AVERBACOES_CTC, HISTORICO_FUNCIONAL; nada sobrescrito, vigência, sem duplicar).
    Base fictícia completa (fora do repositório): `Downloads\base_ficticia_v3` (Serra Azul do Sul, 7 órgãos,
    300 ativos/90 aposentados/38 pensões, CTCs, histórico; ver LEIA-ME.txt; validada com 0 erros).
    Base fictícia só de APOSENTADOS: `Downloads\base_ficticia_aposentados` (130 aposentados, matrículas 70001+, 11
    cenários, dependentes, complementares e arquivo com erros; gerador `gera_base_aposentados.py` no scratchpad;
    validada: 0 erros, 130 implantados — 86 PREV / 44 FIN).
  - `employment`: vínculos e histórico funcional; `actuarial_sources.py` alimenta a base atuarial.
  - **Vida do servidor** (`people/lifecycle.py`): ADMISSÃO (`people/admissao/`, tela Cadastros › Admissão — pessoa
    pelo CPF (reaproveita o Cadastro Único), vínculo com vencimento base, eventos NOMEACAO + POSSE, endereço e conta,
    tudo atômico) e FICHA (`people/<id>/ficha/` = situação/vínculo/vencimento; `people/<id>/cronologia/` = linha do
    tempo do nascimento ao óbito/pensões). Foto em `people/<id>/foto/` (PNG/JPG/WEBP conferidos pelo conteúdo, 5 MB).
    Documentos em pastas PESSOAIS/FUNCIONAIS/OUTROS (`people.models.doc_folder`, espelhado em `DOC_FOLDERS` no
    frontend). Ficha com abas Cronologia, Dados pessoais (+endereços/contas/dependentes), Vida funcional, Pasta de
    documentos, Previdência, Processos. Menu sem Dependentes/Vínculos/Instituidores/Tabelas/Histórico funcional/
    Elegibilidade/Certidões/Processos previdenciários (ficam na ficha ou não implementados).
    Tela **Servidores** (`/cadastros/servidores`: lista de vínculos + card de importação + "Nova admissão") →
    **Pasta do Servidor** (`/cadastros/pessoas/[id]`: cabeçalho com foto; abas Ficha de Admissão (imprimível),
    Vida Funcional, Remuneração, Férias e Afastamentos, Benefícios, Dependentes, Processos, Documentos; coluna direita
    Linha do Tempo Funcional + Óbito/Pensão; dados extras em `people/<id>/pasta/` = `lifecycle.folder_extras`).
    `EmploymentLink.weekly_hours` (carga horária). **Tabela padrão de servidores** (`complementar.SERVIDORES_COLUMNS`,
    modelo Excel em `imports/modelo-servidores/`; tipo `admissoes` = uma admissão completa por linha via
    `lifecycle.admit`, matrícula repetida é ignorada). Layout de referência: imagem enviada pelo usuário (o site
    sifab.sistsolucoes.com.br estava com certificado inválido).
    Importação SPREV grava `base_salary` = VL_BASE_CALCULO (senão VL_REMUNERACAO), a conferir com a tabela de
    vencimentos (que tem prioridade na folha); `manage.py fill_base_salary --institution <sigla>` preenche vínculos
    antigos a partir dos arquivos guardados nos lotes.
  - `protocolo`: setores, tipos, feriados, processos, tramitação; prazos em `deadlines.py` (dias úteis/corridos).
    Todos os perfis (exceto Consulta/Auditor) abrem processos para qualquer setor ativo (`sectors/destinos`); quem
    não é do setor de destino abre com "aguardando recebimento". `ALWAYS_SYNC` (catalog) inclui as permissões do
    Protocolo também nos perfis de sistema já existentes a cada `sync_permissions`.
  - `previdencia` (Fase 3): averbações, salários de contribuição, fatores de correção, regras de aposentadoria
    versionadas (`rules.py`: motor + `default_rules`), apuração de tempo (`tempo.py`), estimativa de proventos
    (`calculo.py`), CTC (snapshot imutável), `SalContr.txt` da Deliberação 260 (`services.salcontr_txt`). Salários:
    importação individual (`import_salaries`) e em lote por CPF (`import_salaries_batch`, endpoint
    `previdencia/salarios/import-lote/`, gravação em blocos). Bases fictícias de teste (fora do repositório):
    `Downloads\base_ficticia_sprev` (1ª) e `Downloads\base_ficticia_v2` (segurados por cenário, salários em lote,
    fatores fictícios; ver LEIA-ME.txt).
    **Legislação de cada RPPS** (`previdencia/legislacao.py`, tela Gestão Previdenciária › Legislação do RPPS):
    `LegalNorm` (norma do ente com PDF, assuntos, vigência; `citation`), `RetirementRule.norm`/`package`; PACOTES-modelo
    em `rules.PACKAGES`/`package_rules` (EC103 = adota a União com corte na data da reforma; SEM_REFORMA = CF 40/EC 41/
    EC 47 sem data de corte; REFORMA_PROPRIA = EC 103 como modelo a ajustar) — sem citação fixa de ente (`_LOCAL` remove
    a do modelo de Barra Mansa; norma escolhida vira "c/c <norma>"). `apply_package` (endpoint
    `previdencia/pacotes-regras/`, justificativa): mesmo código = atualiza (auditoria), fora do pacote = inativa, grava
    `previdencia.vigencia_reforma_local`. Concessão: `local_legal_basis` = norma da regra ou `main_norm` (sem texto fixo);
    documentos usam `{cidade}` (Institution.city); compulsória sem data de reforma = regra antiga. Próximas etapas:
    escolhas de cálculo configuráveis (média, pensão, compulsória), fluxo da concessão configurável, casos de conferência.
    Regras carregadas por `manage.py seed_rules --institution PREVIBAM --reforma 2025-06-15` (também cria o
    parâmetro `rgps.teto` 2023–2025 e as séries históricas `rgps.teto` 1994–2022 e `salario_minimo` 1994–2026 —
    a conferir com a norma oficial; anos seguintes devem ser cadastrados em Parâmetros).
    Média (`calculo.Averages`, Lei 3.965/2011 art. 62): piso do salário mínimo e teto do RGPS por competência,
    fatores obrigatórios, lacunas no vínculo RPPS; `pendencias` BLOQUEIAM a concessão (na simulação viram avisos).
    Proventos (`estimate`): limite à remuneração antes da fração (art. 63 § 1º), piso do salário mínimo, compulsória
    antes/depois da reforma, redutor EC 41 3,5%/5%. Auditoria de out/2026: `tests/test_auditoria_concessao.py`.
  - `concessao` (Fase 4): `Concession` (APOSENTADORIA, PENSAO, REVISAO; fluxo do mapeamento PREVIBAM em `workflow.py`:
    instrução (Benefícios) → ANALISE_JURIDICA → CONTROLE_INTERNO (revisão pula) → PRESIDENCIA (assina; valores fixados
    com hash) → ATO_EMITIDO → PUBLICADO → IMPLANTADO (Folha; confere o hash) → TCE-RJ (julgamento; ILEGAL → ANULADO).
    Cada decisão tem módulo próprio (concessao.juridico/controle_interno/presidencia/implantacao/tce), exige senha
    (assinatura eletrônica) e respeita a segregação de funções (`concessao.segregacao_funcoes`, padrão ativo).
    Trilha imutável em `ConcessionStep`; minuta/portaria/ofício/anulação em Word por `documents.py` (modelos editáveis
    `DocumentTemplate`), anexados ao Protocolo e avisados na Central de Alertas (check CONCESSAO_PENDENTE).
    Revisão de valor só por processo (evento REVISAO direto é recusado); eventos de benefício pedem senha.
    Data-base da média e do tempo = ABERTURA DO PROCESSO (critério da PREVIBAM; outra data só com justificativa).
    Enquadramento compara todas as regras (`compare_rules`, endpoint `comparativo`): regra menos vantajosa exige
    justificativa + termo de opção do servidor (ELOM 28, art. 5º § 2º). Envio ao Jurídico exige ciência dos avisos.
    Antes da assinatura da portaria (`PAUSABLE_STAGES`): SOBRESTADO (pausa com motivo, previsão de retomada e senha;
    processo do Protocolo fica sobrestado e o prazo é estendido na retomada) e DESISTENCIA (pedido do requerente
    juntado + senha; arquiva o processo sem conceder e gera o Termo de desistência) — `workflow.suspend/resume/withdraw`.
    Processo digital (`checklist.py`): `ChecklistTemplate` (por tipo × setor × modalidade, editável em
    /concessao/checklist; sugestão inicial dos manuais MM-*, criada na 1ª consulta) e `ChecklistItem` por processo
    (ANEXO = arquivo no Protocolo com SHA-256; SISTEMA = relatório de instrução/parecer/conformidade/portaria gerados
    no ato). Cada ato de setor (envio ao Jurídico e publicação também pedem senha) exige o checklist do setor completo
    (`require_complete`) e o assina (`seal`: SHA-256 na trilha e no andamento do Protocolo). Só o setor que está com o
    processo altera o seu checklist (`SECTOR_BY_STAGE`).
    ARQUIVOS DA DELIBERAÇÃO 260 (`concessao/del260.py`, leiaute oficial "Arquivos de Importação — versão 2014,
    servidores civis"; endpoints `concessoes/<id>/deliberacao260/` (conferência), `.../zip/`, `.../dados/`; quadro
    `Del260Card` na concessão): AtoApos (1138 posições), TempServAntes/Apos (PersonTime), Afastam (eventos que não
    contam, por período EC20/EC41), FictoFer/FictoLic e Acumula (`Concession.ficto_ferias/ficto_licencas/
    acumulacoes`), UltRemun/Provento (`Parcel`), SalContr (`salcontr_txt`), DemMagis (professor); Latin-1, CR+LF,
    ZIP com LEIA-ME. `Institution.sigfis_code` = unidade gestora; `Concession.tce_modality` (01–09, senão
    `suggested_modality`). Reproduz byte a byte o exemplo fictício 000001/2026 (`tests/test_deliberacao260_arquivos.py`).
    Pensão (AtoPensao/Benefic) ainda não.
    CONFERÊNCIA PASSO A PASSO (`concessao/del260_review.py`, tela `/deliberacao260/[id]`, lista `/deliberacao260`, módulo
    `concessao.tce`): 11 passos (Informações iniciais, Tempo, Última remuneração, Salários, Proventos, Atos, Acumulação,
    Magistério, Documentos, ANÁLISE DA CONCESSÃO — `del260_review.analysis`: requisitos da regra × dados na data de validade, como o
    passo 8 do FATIMA (regra: `del260_extra.regra_analise` > `Concession.rule` > a que combina com a fundamentação do ato; regra antiga
    apurada no último dia de vigência — direito adquirido; não atendido = ALERTA) —, Pendências) com as CRÍTICAS do manual FATIMA Parte II (versão 2023): ERRO = obrigatório vazio
    ou regra violada; ALERTA = opcional/excepcional; cada uma com a página do manual ("II-n"). `review(c)` só lê;
    `save_step` (endpoint `deliberacao260/passo/`) grava — dados do ato só em concessão de PROCESSO_DIGITALIZADO;
    `Concession.del260_extra` (competência da última remuneração, sem acumulação, último cargo, média). Documentos do
    Anexo II conferidos nos processos lidos (Leitor) e na pasta do servidor. Última remuneração pelo contracheque da
    atividade (`del260.active_payslips`/`set_last_remuneration`); salários por planilha (`previdencia/salarios/modelo/`).
    O ZIP sai mesmo com erros (confirmação na tela) — gerar não é enviar.
    `/deliberacao260` é a PÁGINA PRINCIPAL (enviar PDF + lista de leituras e concessões); a leitura é o PASSO 0
    (`/deliberacao260/leitura/[id]` antes de implantar; dentro do passo a passo depois — `review().leitura`, `JobView`).
    PREENCHIMENTO AUTOMÁTICO (`del260.prefill_from_reading`, chamado ao implantar e pelo botão "Preencher com a leitura",
    endpoint `deliberacao260/preencher/`): só o que está VAZIO — última remuneração (contracheque da atividade), média/fator
    (`calculo.media`/`calculo.fator` da memória), salários (`documento.salarios` da tabela do histórico, só PDF digital),
    Parcela Única (MÉDIA), acumulação (declaração), classificação/fundamentação da validade (`ato.vigencia`) e legislação local.
    Processo FICTÍCIO de teste (fora do repositório): `Downloads\processo_ficticio_del260` (PDF digital de 16 págs com os
    12 documentos que o leitor reconhece, planilha de salários no modelo, LEIA-ME e o gerador `gera_processo_ficticio.py`).
    Sempre ligado a um processo do Protocolo), `Parcel`, `PensionQuota`, `Benefit` (um por
    beneficiário/cota, ligado a uma `PayrollGroup` — é o que a folha lê), `BenefitEvent`
    (revisão/suspensão/restabelecimento/cessação/reversão). Pensão em `services._calc_pension` (EC 103 art. 23
    após a reforma local; art. 40 §7º antes). Ficha FATIMA em `fatima.py`. Benefícios importados da base SPREV
    (`people.LegacyBenefit`) são implantados por `services.implant_legacy`.
  - `folha` (Fase 5): `Rubric` versionada (cada `PayrollItem` guarda a versão usada; `calc` automáticos são
    únicos), `Entry` (lançamentos por benefício: MANUAL/diferenças, CONSIGNACAO, PENSAO_ALIMENTICIA, com parcelas),
    `Consignee`, `IrExemption` (moléstia grave), `PayrollRun` (competência × folha × MENSAL/DECIMO; ABERTA→
    CALCULADA→CONFERIDA→FECHADA→PAGA; reabertura só de FECHADA, com justificativa; mensal não pula competência;
    exclusão `services.delete_run` (permissão `folha.folha_mensal:excluir`, senha + justificativa, só a última da
    massa/tipo, sem lote de pagamento/contribuição/eSocial, PAGA só sem beneficiário; desfaz parcelas; auditada)),
    `PayrollEntry` (contracheque, com `memory` = memória de cálculo usada pelo informe de rendimentos).
    Motor em `engine.py` (dias comerciais, retroativo só de benefício com `concession`, RRA de anos anteriores,
    contribuição sobre o excedente ao teto — na pensão, teto sobre o total das cotas e rateio —, IRRF por
    beneficiário, pensão alimentícia iterativa, margem consignável, 13º por avos); IR/contribuição em `tax.py`.
    SÉRIES HISTÓRICAS em `folha/historico.py` (`IRRF_HISTORY` 01/1991–01/2024, conferida pela conta da progressiva;
    `RGPS_CEILING_PRE_1994` 01/1991–06/1994 em Cr$/CR$/URV — fontes secundárias, CONFERIR), gravadas por
    `institutions.services.seed_history` (só vigências anteriores à primeira; linha pode ter descrição própria).
    Carga: `manage.py seed_payroll --institution PREVIBAM` (18 rubricas, `irrf.tabela` 2024/2025/2026,
    `folha.aliquota_segurado` 14% desde 09/2025, `folha.margem_consignavel` 35%). O painel usa
    sempre `RealPayrollProvider` (beneficiários = benefícios ativos; valores = última folha calculada; sem DEMO). Arquivo CNAB fica para a Fase 7 (hoje: relação de crédito).
  - ATO COM PROCESSO (prioridade 2): `folha.Entry.process`, `pessoal.ActiveEntry.process` e `Readjustment.process`
    (FK Protocolo; `protocolo.services.process_for` aceita id ou "N/AAAA"; tela: `components/shared/process-picker.tsx`;
    reajuste leva o processo ao `BenefitEvent`; planilha de variáveis liga PROCESSO no formato N/AAAA).
    ABONO ANIVERSÁRIO (`folha/abono.py`, tela Folha › Abono aniversário, endpoint `folha/abono-aniversario/`, módulo
    folha.diferencas): regra da lei no parâmetro `folha.abono_aniversario` {valor, rubrica (0060 criada: provento c/
    IRRF, sem RPPS/13º), publico, lei}; `grant` = lançamento MANUAL só no mês do aniversário (folha fechada → próxima
    aberta), exige processo, um por benefício/ano (descrição "Aniversário AAAA").
    DIFERENÇAS (`folha/diferencas.py`, `Difference`, tela Folha › Diferenças, endpoint `folha/diferencas-beneficio/`,
    módulo folha.retroativos): pago (contracheques fechados; antes do SIST = `old_amount`) × devido mês a mês + 13º,
    contribuição pelo teto/alíquota de cada mês; engine `_differences` paga em `pay_from` (ano corrente no mês, anos
    anteriores RRA, negativo = 0401 reposição); fechar marca PAGA (close_effects), reabrir volta. Revisão implantada com
    efeito passado gera sozinha (`from_revision`); `set_revision` tem origem REVISAO/JUDICIAL/TCE e prazo de
    cumprimento (vira o vencimento do processo). Vale para benefício importado.
    CONFERÊNCIA COM O SISTEMA ANTERIOR (`folha/conferencia.py`, aba da folha mensal): `LegacyPayrollLine` (separada da
    ficha financeira dos ativos), leiaute da ficha; `compare` por beneficiário (proventos, descontos, contribuição,
    IRRF, líquido) + "só no sistema anterior" (beneficiário não implantado).
  - PROCESSO DE FOLHA (`apps/processofolha`, módulo `ativos.processos_folha`, para todos os tipos de órgão): é um TIPO DE PROCESSO DO PROTOCOLO, SEM MENU PRÓPRIO
    (pedido do usuário): `ProcessType.is_payroll` (criado por `payroll_process_type` ao listar os tipos; pode ser renomeado); Protocolo › Abrir processo mostra `PayrollOpenForm` (`components/folha/processos.tsx`) e `/protocolo/processos/[id]` mostra as 9 abas
    (`components/folha/processo-detalhe.tsx`; a aba Tramitação é o conteúdo normal do processo). Abrir esse tipo pelo POST comum é recusado; Concluir/Arquivar do Protocolo são recusados (`guard_protocol_close`), vale a aba Encerramento. Liga um processo
    do Protocolo a UMA folha (`PayrollRun` ou `ActiveRun`), sem calcular nada — calcular/conferir/fechar seguem nos endpoints de sempre, que avisam por
    `hooks.py` (sem processo ligado, o fluxo antigo não muda; só guarda a versão). `generate` = opção A; `link_existing` = opção B (não recalcula).
    `CalcVersion` (todo cálculo, com hash SHA-256 dos valores); `Attestation` (recalcular invalida, não apaga; limpa o checklist); conferir exige checklist e nenhuma
    inconsistência; `approve` com senha grava o hash e fechar confere; ao fechar, `attach_statements` anexa ao Protocolo os 7 PDFs (`demonstrativos.py`). `ProcessRecord` =
    atos externos (empenho, liquidação, ordem, comprovante, recolhimentos) com documento obrigatório; cancelar = inativar. A situação (10 estados) é DERIVADA (`services.situation`), sem campo próprio.
    Remessa não comprova pagamento: vale retorno do banco ou comprovante; `external_payment` exige comprovantes = líquido. `conclude` (senha) exige `closing_check` (documentos no parâmetro `folha.processo_documentos`; `folha.segregacao_processo` liga a segregação).
    Aposentados e pensionistas seguem na mesma folha por massa (IRRF por CPF e teto da pensão por instituidor).
    FOLHA SUPLEMENTAR (`kind` SUPLEMENTAR, `sequence`, `main_run`, `supplement` JSON; só aberta pelo processo, com motivo/fundamento/documento): lançamentos com `supplement_run` e `reference_competence`, que a mensal ignora; `Difference.paid_run` = suplementar.
    Motores `engine.calculate_supplementary` e `pessoal.services.calculate_supplementary_link`: só os contemplados, contribuição = o que falta na competência de referência, IRRF = mês inteiro − já retido (exige mensal FECHADA), ano anterior = RRA. eSocial recusa suplementar (falta retificar o S-1207: pendência).
    Prompt para o SIFAB oficial: `docs/PROMPT_TI_SIFAB_PROCESSOS_FOLHA.md`. Testes: `tests/test_processo_folha.py`.
  - GESTÃO DA FOLHA (menu Folha de Pagamento › Gestão da folha + menu próprio Simulação de Impacto):
    RELATÓRIO DA FOLHA PROCESSADA (`folha/relatorio_folha.py`, endpoint `folha/relatorio-folha/?ano&mes&grupo&plano&formato=pdf`,
    tela `/folha/relatorio-processada`): modelo da "Folha Analítica (Processada)" da prefeitura — por beneficiário/servidor as
    rubricas (proventos antes dos descontos), resumo por rubrica, por tipo de benefício/paridade (ativos: por órgão) e
    demonstrativo (inativos/pensionistas; ativos: efetivo × comissionado, bases RPPS/RGPS, contribuições e patronal).
    Grupos/planos: Aposentadorias e Pensões × FINANCEIRO/PREVIDENCIARIO/COMPRA_VIDAS (`PayrollGroup.segment`); Ativos ×
    FINANCEIRO/PREVIDENCIARIO (efetivos, massa do vínculo)/COMISSIONADOS (`LinkType` 5)/ESTAGIARIOS (6) — tipos 5 e 6 ficam
    fora da base SPREV. PDF desenhado com PyMuPDF em colunas fixas (sem travessão: fonte base14).
    REAJUSTE EM MASSA (`folha/reajuste.py`, `Readjustment`/`ReadjustmentItem`, módulo `folha.reajuste`, tela `/folha/reajuste`):
    simulado (lista anterior/novo) → aplicado com senha; benefícios: `BenefitEvent` REAJUSTE + novo `amount` (bloqueado se a
    folha da vigência já fechou); ativos: `new_scale` na tabela (adicionais em % acompanham) + opção de estender aos com
    paridade do mesmo cargo. SIMULAÇÃO DE IMPACTO (`reajuste.simulate`, `folha/simulacao/`, módulo `folha.simulacao`,
    tela `/simulacao-impacto`): vários % de uma vez, por grupo/plano e por cargo; custo líquido (− contribuição sobre o
    excedente do teto; + patronal dos ativos), anual ×13. Nada é gravado.
  - `pessoal` (**Folha de ATIVOS**, menu "Folha de Ativos", módulos `ativos.*`, para todos os tipos de órgão —
    separada da folha de benefícios): `SalaryScale` (tabela de vencimentos cargo × nível com vigência; reajuste =
    `new_scale` encerra a anterior), `ActiveRubric` (sugestão `DEFAULT_RUBRICS` no 1º acesso; cálculos VENCIMENTO,
    ADICIONAL_TEMPO % a cada N anos com limite, LANCAMENTO, FALTAS, CONTRIB_RPPS, IRRF), `ActiveEntry` (lançamentos
    por vínculo, valor ou % do vencimento, parcelas), `ActiveRun` (uma por ÓRGÃO × competência; ABERTA→CALCULADA→
    CONFERIDA→FECHADA; reabrir/excluir com justificativa), `ActivePayslip`/`Item` (snapshot). Motor
    `services.calculate_link`: dias comerciais (licença sem vencimento reduz), vencimento pela tabela ou
    `link.base_salary`, faltas do histórico funcional, RPPS = `folha.aliquota_segurado` (teto do RGPS se previdência
    complementar), patronal informativa (`arrecadacao.aliquota_patronal`), IRRF via `folha.tax.compute_ir`.
    CONTRIBUIÇÃO PELO TIPO DE VÍNCULO (`services.social_security`): efetivo/estável estatutário = RPPS; comissionado
    (`LinkType` 5) ou CELETISTA = INSS progressivo (`folha.tax.inss_contribution`, parâmetro `inss.tabela` — 2026 a
    CONFERIR —, rubrica CONTRIB_INSS criada sozinha se faltar), fora das massas/DIPR/patronal do RPPS; estagiário (6) =
    sem contribuição. Tabela padrão de servidores tem TIPO_VINCULO (EFETIVO/COMISSIONADO/ESTAGIARIO ou 1–6) e
    PREVIDENCIA_COMPLEMENTAR. VARIÁVEIS DO MÊS (`pessoal/variaveis.py`, Lançamentos dos ativos › "Planilha de
    variáveis do mês", endpoints `ativos/lancamentos/modelo-variaveis/` e `importar-variaveis/`): uma linha por
    servidor × rubrica (LANCAMENTO → `ActiveEntry` da competência, ATE/PARCELAS; FALTAS → evento FALTAS), PROCESSO na
    referência; conferir → gravar, tudo ou nada; linha igual já lançada é ignorada; folha FECHADA recusa.
    13º, FÉRIAS E RESCISÃO: `ActiveRun.kind` MENSAL | ADIANTAMENTO_13 (`percent`, sem descontos) | DECIMO (uma por
    órgão × ano; avos = meses com ≥ 15 dias sem licença sem vencimento; − adiantamento das folhas FECHADAS; CONTRIB_13/
    IRRF_13 em separado, tributação exclusiva). Base = `integral_remuneration` (rubricas `inc_13`, 30 dias). Mensal:
    1/3 pelas FÉRIAS (EventType FERIAS) que começam no mês (`ativos.ferias_pagamento` = MES_ANTERIOR antecipa), sem
    RPPS por padrão; RESCISÃO (vínculo com fim no mês) = 13º proporcional + férias não gozadas + 1/3 indenizadas
    (`vacation_balance`, vencidas limitadas a 60 dias, sem RPPS/IRRF) com aviso para conferir. Estagiário sem 13º/1/3.
    Rubricas calculadas novas criadas sozinhas (`ensure_calc_rubric`). Relatório/DIPR/reajuste filtram por `run.kind`.
    PAGAMENTO DOS ATIVOS: relação de crédito (`services.credit_list`, `ativos/folhas/<id>/credito/`, ativos.folha:exportar)
    e lote em Gestão Financeira › Pagamentos (`financeiro.PaymentBatch.active_run`, itens `active_payslip`): paga pela
    conta do PRÓPRIO órgão (`TreasuryAccount.purpose` FOLHA_ATIVOS + `organ`, SEM plano — constraint; não recebe receitas);
    CNAB com o CNPJ do órgão; todos os líquidos pagos → `ActiveRun` PAGA (`payment_date`; não reabre); reabrir exige
    cancelar o lote.
    FICHA FINANCEIRA (`pessoal/ficha.py`, módulo `ativos.ficha_financeira`, endpoints `ativos/ficha-financeira/…`):
    importação do sistema anterior (`FinancialImport`/`FinancialLine`, leiaute `COLUMNS`, modelo Excel, ou PDF da
    FICHA FINANCEIRA ANUAL com texto digital lido por `pessoal/ficha_pdf.py` — uma página por ano, valor na coluna
    cujo título termina mais perto, conferido com Total/TOTAL PROVENTOS/DESCONTOS/LÍQUIDOS → `avisos`; conferir →
    gravar; repetir atualiza; `CLASSIFICACAO` CONTRIB_RPPS/BASE_RPPS/PATRONAL/IRRF, sugerida pelo nome e corrigível em
    `classificar/`), ficha anual rubrica × mês juntando contracheques da Folha de Ativos (prevalecem) e linhas importadas
    (Excel), CONTROLE DA CONTRIBUIÇÃO por competência (base, descontado, devido = base × `folha.aliquota_segurado`,
    diferença, patronal, repasse do órgão = `financeiro.Contribution` SERVIDOR + receitas) e `to_history` (bases →
    salários de contribuição, sem alterar os existentes). BASE: linha de base (BASE_RPPS) > soma dos proventos `INCIDE_RPPS`
    > desconto ÷ alíquota (cálculo inverso, "estimada"); diferença > R$ 1 entre base e base pelo desconto vira aviso.
    `infer_incidence` (endpoint `<pessoa>/descobrir-base/`) acha a combinação única de proventos = desconto ÷ alíquota
    em cada competência e sugere as rubricas presentes em ≥ 80% (só sugere; POST classifica). RELATÓRIOS DO DIPR em
    `reports/dipr.py` (`dipr-analitico` com subtotal por órgão — linha `_subtotal` em negrito na tela e no Excel —
    e `dipr-resumo` órgão × plano × categoria): ativos da Folha de Ativos ou da ficha importada, inativos da folha de
    benefícios (órgão = vínculo da concessão), dependentes vigentes na competência (uma vez por pessoa). Telas: Pasta › Remuneração e Folha de Ativos › Ficha financeira.
    `add_manual` (endpoint `<pessoa>/lancar/`): lança competência sem arquivo (base, alíquota, descontado; opcional no
    histórico). O controle também mostra os meses do histórico contributivo sem ficha (fonte HISTORICO: desconto DESCONHECIDO —
    `descontado` null, fora da Diferença, contados em `competencias_sem_desconto_informado`). Alíquotas de Barra Mansa
    desde 10/1997: 5% (Lei 2.949/1997) → 11% (Lei 3.545/2005, 09/2005) → 14% (01/2022); patronal só desde 09/2005. ALÍQUOTAS: `financeiro/aliquotas.py`, tela Arrecadação › Alíquotas (`arrecadacao/aliquotas/`, módulo
    `arrecadacao.aliquotas`): servidor e patronal com vigência sobre os parâmetros; aceita vigência nova ou HISTÓRICA
    (antes da primeira) — `set_parameter` sozinho só aceita posteriores.
    MIGRAÇÃO de outro sistema (`pessoal/migracao.py`, tela Folha de Ativos › Migração de servidores, módulo
    `ativos.migracao`): Excel com abas RUBRICAS (MESMO código do sistema de origem; VENCIMENTO/CONTRIB_RPPS/IRRF/FALTAS
    renomeiam a rubrica única), TABELA_VENCIMENTOS (cargo × nível com VIGÊNCIA — sem ela os meses antigos usam o
    `base_salary` atual), SERVIDORES (reaproveita o importador da tabela padrão) e LANCAMENTOS; tudo ou nada.
    Regras por rubrica (`ActiveRubric`): `percent_base` (VENCIMENTO | BASE_RPPS | PROVENTOS — % da base calculado
    depois dos proventos), `prorate` (valor fixo proporcional aos dias) e `rounding` (ARREDONDAR | TRUNCAR — o sistema de
    Barra Mansa trunca os descontos e arredonda os proventos). FOLHA PARALELA (`migracao.parallel`, endpoint
    `ativos/folhas/<id>/conferencia-anterior/`): contracheque do SIST × ficha financeira importada, rubrica por rubrica
    pelo CÓDIGO; caso real 08/2011 conferido ao centavo (`tests/test_migracao_folha_ativos.py`, dados fictícios).
    Próximas etapas: eSocial S-1200/S-1210 de ativos, integração
    com a Arrecadação (contribuições servidor/patronal da folha).
  - `esocial` (Fase 6): `EsocialEvent` (XML não assinado + pendências; PENDENTE→VALIDADO→EXPORTADO→ACEITO|
    REJEITADO; correção/retificação gera NOVO evento com `replaces`, nada é excluído) e `EsocialLog`. XMLs em
    `builders.py` (S-2400, S-2410, S-2420, S-1010, S-1207, S-1210, S-1299; leiaute no parâmetro `esocial.versao`,
    padrão S_01_03_00). **Nunca simula retorno.** Dois caminhos: (a) exporta ZIP para transmissor externo e
    importa o XML de retorno (`import_returns` → `apply_returns`: cdResposta 201/202 = aceito) ou recibo manual;
    (b) **transmissão direta** (`transmission.py`, tela /esocial/transmissao, módulo `esocial.transmissao`):
    certificado A1 `.pfx` em `EsocialCertificate` CRIPTOGRAFADO com Fernet (chave `ESOCIAL_CERT_KEY` no
    `backend/.env`, nunca no banco; trocar a chave obriga reenviar o certificado), assinatura XMLDSig própria
    (`sign_event`: sem prefixo ds:, URI="", C14N, RSA-SHA256 — o modo sem prefixo do signxml gera assinatura
    inválida, por isso não é usado), `EsocialBatch` (até 50 eventos do mesmo grupo; 201 = recebido com protocolo →
    eventos EXPORTADO; consulta 101 = processando, 201 = aplica retornos, outro = lote com erro e eventos voltam a
    VALIDADO), TLS mútuo via `requests` com PEM temporário 0600. Instalar certificado e transmitir pedem a senha do
    usuário. URLs/namespaces em `transmission.URLS`/`NS_*` (conferir com o Manual do Desenvolvedor a cada versão);
    ambiente = parâmetro `esocial.ambiente` (2 = produção restrita). Testes simulam o webservice só no pytest. XSD oficial é opcional: copiar .xsd para `backend/apps/esocial/xsd/`
    (validação com lxml). Códigos de tabelas (25, 26, natureza Tabela 03, codIncIRRF/codIncCPRP) vêm do cadastro
    — `seed_esocial --institution PREVIBAM` só SUGERE incidências (a conferir). Campos novos: `Person.race`,
    `Address.city_ibge`, `Benefit.esocial_nr/esocial_tp_beneficio/esocial_mtv_termino`, `Rubric.esocial_inc_*`.
  - `financeiro` (Fase 7, cobre Financeiro e Arrecadação): `TreasuryAccount` (conta da instituição por plano, com
    convênio CNAB), `PaymentBatch`/`PaymentItem` (lote da folha FECHADA → aprovação → remessa → retorno; conta
    pagadora tem de ser do MESMO plano da folha; quando todos os líquidos são pagos, a folha vira PAGA),
    `BankFile` (remessa/retorno/extrato com SHA-256), `cnab.py` (CNAB 240 FEBRABAN genérico, segmentos A/B, lote
    crédito mesmo banco + lote TED; **precisa ser homologado com o banco**), `Contribution` (servidor/patronal
    estimadas pelo vencimento base dos vínculos, base editável; APOSENTADOS = retenção da folha), `Aporte`,
    `InstallmentAgreement`/`Installment` (cronograma nominal), `Revenue` (receita realizada; baixa só em conta do
    mesmo plano; estorno = inativar com justificativa), `StatementLine` (extrato OFX, conciliação automática por
    valor/data ±3 dias), `AccountingMapping`/`AccountingExport` (de-para rubrica/receita → contas, CSV).
    Parâmetros: `seed_financeiro --institution PREVIBAM` (`arrecadacao.aliquota_patronal` 24% desde 09/2025,
    `arrecadacao.vencimento_dia` 20 — conferir lei municipal).
  - `portal` (Fase 8): Portal do Segurado. `PortalAccess` (usuário `User.is_portal` ligado a uma pessoa; senha
    provisória gerada pela equipe em `/portal`, troca obrigatória) e `PortalRequest` (solicitações respondidas pela
    equipe). Segurança: `ModulePermission` recusa usuário `is_portal` em qualquer view sem `portal_allowed = True`;
    o login interno (`auth/token/`) recusa usuário do portal e o do portal (`portal/auth/token/`, por CPF) só
    aceita usuário do portal; consultas filtradas pela pessoa do acesso; contracheques só de folha FECHADA/PAGA.
    Frontend do segurado em `/segurado` (fora do AppShell); a tela interna de gestão é `/portal`.
- `comprev` (só CONTROLE — o requerimento/pagamento acontece no sistema COMPREV do governo): `ComprevProcess` nos dois
  sentidos (RECEBER = somos regime instituidor, ligado a `Benefit`/`Averbacao`, plano = o da folha do benefício;
  PAGAR = somos regime de origem, ligado à `Ctc`), situação com trilha `ProcessEvent` (CADASTRADO→ENVIADO→EXIGENCIA→
  DEFERIDO→CESSADO; INDEFERIDO/CANCELADO; transições em `models.TRANSITIONS`), valor mensal com vigência
  (`MonthlyValue`, reajuste = nova vigência), `Movement` (fluxo mensal/atrasados/ajuste/glosa; estorno = inativar;
  um MENSAL por competência), lote do mês (`register_batch`), recebimentos → UMA `financeiro.Revenue` tipo COMPREV
  (`to_revenue`, mesmo plano), fluxo previsto × realizado, indicadores, `potential` (benefício com averbação
  `comprev=True` sem requerimento). Pro rata só como sugestão (RMI × tempo origem ÷ total). Alerta COMPREV.
  Relatórios com `also=("relatorios.comprev",)`: o registro aceita outros módulos (`Report.also`, `?modulo=`).
- `leitura` — DOIS MOTORES (`AiSettings.engine`, guardado em `ReadingJob.engine`): **LOCAL (padrão, gratuito, sem
  internet)** = `ocr.py`: Tesseract 5 + `por` instalados no `backend/Dockerfile`, PyMuPDF; página digital lida direto,
  digitalizada vira imagem 300 dpi P&B e é lida em PARALELO (limiar 170 psm 6, Otsu psm 6, 170 psm 11 "esparso" —
  o psm 6 falha com faixa cinza na página; fica a leitura com mais palavras confiáveis);
  linhas/blocos com caixa (coordenadas do PDF); classificação pelo nome do arquivo (palavra inteira, peso 40) e
  palavras-chave; campos por rótulo (mesma linha ou linha logo abaixo na mesma coluna; `LABEL_WORDS` descarta rótulo
  como valor); CPF/PIS validados pelo dígito com correção O→0, l→1, /→7; tabela da CTC por coluna do cabeçalho
  (dedução inferida bruto−líquido ≤ 60, "tempo líquido apurado" como total; ano com bruto > 366, líquido com dígito
  trocado ou não lido é ajustado e marcado `suspeito` → aviso + linha amarela com "confirmar"); rubricas entre
  cabeçalho e "Total". "Ler de novo" vale para qualquer arquivo em conferência.
  `read_next` faz 2 páginas por chamada (`pages_done`); `review_row` corrige célula da CTC; endpoint
  `arquivo/<id>/pagina/<n>/?caixa=` devolve PNG com retângulo vermelho. Calibrado com processo real (Mangaratiba):
  OCR erra números pequenos — as contas (CTC, contracheque, líquido) apontam a linha a corrigir. **ANTHROPIC** (pago):
- `leitura` (Leitura inteligente de processos, tela /concessao/leitura, módulo `concessao.leitura`): PDFs do processo
  (quase sempre digitalizados, sem texto) lidos pela API da Anthropic (`reader.py`: SDK `anthropic` 1.x,
  `beta.messages.stream`, PDF inteiro como bloco `document`, saída estruturada `SCHEMA` com tipos `DOC_TYPES` e
  chaves `FIELDS`, `fallbacks: "default"`, effort `medium`; modelo Opus 5.5 ou Sonnet 5.5 por instituição).
  `AiSettings` (chave de API criptografada com `core/secrets.py` — `SIST_SECRETS_KEY` no .env; ativar exige ciência
  LGPD; configurar exige `admin.configuracoes:editar`). `ReadingJob`/`ReadingFile` (fila: a tela chama `ler/` um
  arquivo por vez). Conferência: cada campo com página/trecho/confiança, confirmar/corrigir/ignorar; `run_checks`
  (CPF/nascimento/nome/admissão entre documentos, contas da CTC ano a ano e total, rubricas × totais, documentos
  esperados, comparação com o Cadastro Único). `apply` só com tudo conferido e sem erro: pessoa (só completa campos
  vazios; diferenças listadas), vínculo (órgão escolhido), CTC → averbação ou faltas do vínculo, PDFs nos documentos
  da pessoa. Testes trocam `reader.read_pdf` por leitura fictícia. `X-Frame-Options: SAMEORIGIN` (PDF ao lado).
  **Processo DIGITALIZADO** (`leitura/implantacao.py`, cards `OrganizeCard`/`ImplantCard` em
  `components/leitura/processo.tsx`): etapa 1 = juntar leituras do mesmo processo (`juntar/`, arquivos mudam de
  leitura sem reler; as outras ficam DESCARTADO "juntada em"), acrescentar PDFs (`arquivos/`), escolher a pessoa quando
  não há CPF (`pessoa/`; `apply` usa `job.person`); todo PDF vai à pasta certa (`DOC_MAP`). Etapa 2 = implantar
  APOSENTADORIA JÁ CONCEDIDA (`implantacao/` = sugestões; `implantar/` exige `concessao.implantacao:aprovar` + senha):
  processo no Protocolo CONCLUÍDO com nº original, `Concession` stage IMPLANTADO (analysis.origem
  PROCESSO_DIGITALIZADO, passo IMPLANTACAO, dados do TCE), `Parcel`, `Benefit` com **`paid_until`** (o motor da folha só
  gera retroativo depois desse mês), vínculo → APOSENTADO. Valor sugerido = contracheque de INATIVO mais recente.
  Pensão (instituidor/cotas) e modo em lote ficam para as etapas 3 e 4. `_money` aceita 1.234,56.
  **PROCESSO INTEIRO num PDF** (> 3 páginas; calibrado com processo real de Mangaratiba, 45 págs, 45/45 certas):
  `ocr.classify_pages` = título no ALTO da página (`TITLES`, no começo da linha/célula, sem números antes; `ANYWHERE`
  para títulos que o OCR embaralha; linhas "fls. NN: ..." ignoradas), página sem título CONTINUA o documento anterior
  (`CONTINUES`; `_continues` = assinatura, ex.: lançamentos datados do histórico funcional), página sem texto legível
  (`_readable`, foto/manuscrito) vira documento à parte. Tipos novos: CAPA_PROCESSO, DESPACHO, PARECER,
  HISTORICO_CONTRIBUICOES, DECLARACAO_OUTRA, PORTARIA_OUTRA (portaria sem aposentadoria/pensão), DECISAO_TCE.
  `_process_fields`: ato (nº/data/valor), publicação (data por extenso com ruído — `_loose_date`), memória ("parcela
  única"), contracheque de inativo, TCE (acórdão, sessão, envio, resultado LEGAL/RESSALVA/ILEGAL, nº do ato do recibo);
  `_process_numbers` = nº do processo e do TCE mais repetidos → `prefill` preenche o TCE da implantação. Ao aplicar,
  cada tipo vira um PDF com as suas folhas (`_parts_by_type`/`_split_pdf`) + cópia integral (DocumentType PROCESSO).
  FINALIDADE da implantação (`implant`, campo `finalidade`): TCE_FOLHA (concessão IMPLANTADO + `Benefit` na folha) ou
  TCE (só Deliberação 260: concessão na etapa REGISTRADO, sem `Benefit`; FATIMA/SalContr/TCE iguais — `FINAL_STAGES`).
  `Institution.uses_benefit_payroll` (Administração › Instituição; False = só TCE). A finalidade é escolhida já na LEITURA
  (`ReadingJob.purpose`, endpoint `leituras/<id>/finalidade/`, barra no cabeçalho) e vira o padrão do `prefill`. `include_in_payroll` (endpoint
  `concessoes/<id>/incluir-folha/`, implantação:aprovar + senha) leva a REGISTRADO para a folha depois;
  `tce_readiness` (`concessoes/<id>/pendencias-tce/`) lista o que falta para a Ficha FATIMA/SalContr.txt.
  Terceira finalidade FOLHA ("Só folha": benefício na folha, sem TCE nem alerta "enviar ao TCE"). CONFERÊNCIAS sem
  falsos positivos (`run_checks`): identidade só nos documentos do servidor (`OTHER_PEOPLE_DOCS` fora), CPF consolidado
  ("confirmado em N documentos", mascarado), variações de nome agrupadas (`_merge_name_variants`), contas de CTC/
  contracheque lidas por OCR (`_by_ocr`) = "aviso — conferir" (erro só em leitura digital); total da CTC = tempo
  líquido apurado (não o "total para aposentadoria"). `deliberacao260_coverage` = painel "Preparação para a
  Deliberação 260" (conferido / a conferir / não localizado, por grupo).
  OCR: Tesseract com `OMP_THREAD_LIMIT=1` e 6 páginas em paralelo por chamada. VELOCIDADE (nov/2026): posição da página conferida
  numa imagem de 150 dpi (`QUICK_DPI`); página legível em pé (pontos/palavra ≥ `UPRIGHT_RATIO`) nem testa giro; ilegível (< 35)
  testa 90°/270° direto; detecção do Tesseract (OSD, ~6 s) só no meio-termo. Leitura final = limiar fixo + Otsu em paralelo (psm 6);
  psm 11 só se a página sair quase vazia (`SPARSE_WORDS`). Ficha real de 36 págs deitadas: ~5 min, 300 meses.
  `busca._files` guarda os arquivos na própria requisição (o JSON das páginas é grande); `progress` não carrega as páginas.
  LIMITES: 100 MB (pasta do servidor, Protocolo, checklist, leitura LOCAL; leitura por IA continua 30 MB — limite da
  API); o middleware do Next não passa por /api (limitava o corpo a 10 MB).
  SEPARAÇÃO AUTOMÁTICA (`services.scope_fields`, ao terminar a leitura/juntar): em processo de BENEFÍCIO (tem ato,
  publicação, memória, TCE ou óbito) o contracheque que não é de inativo (competência < ato ou sem "inativo") vira
  `uso=atividade` (só documento, campos ignorados com `motivo`); nome/CPF/matrícula de terceiros em documentos de outro
  assunto também; vale até para confirmado, exceto o que a equipe restaurou (`restaurado`). CTC: líquido = bruto −
  deduções (`ocr.normalize_ctc_rows`; corrigir célula recalcula). Dado/documento não localizado: `manual/` (página + valor
  ou páginas do documento; entra conferido).
  REMESSA DO TCE PELA BUSCA (pedido do usuário: "nada digitado", a pessoa busca nos documentos e escolhe): `leitura/busca.py` +
  `components/leitura/remessa.tsx`: É A TELA de `/deliberacao260/leitura/[id]` (pedido do usuário: sem as 10 etapas no topo e sem a aba
  "Leitura automática"; enquanto lê, `ReadingProgress`; resumo com barra de progresso e um botão por passo; "Gerar os arquivos para o
  FATIMA" = `arquivos-tce/` → ZIP com SalContr/UltRemun/Provento/TempServAntes no leiaute 2014 (`tce_files`, helpers de `del260`) +
  Passo1_Informacoes_iniciais.txt (o FATIMA não importa o passo 1) + LEIA-ME). `CHECKLIST` = o que o FATIMA pede por passo (chave, tipo, busca pronta, documentos preferidos); AJUDA DIDÁTICA (`leitura/ajuda.py`,
  pedido do usuário): cada item (e documento do passo 7) tem "o que é / por que o FATIMA pede / onde achar com segurança" (`item.ajuda`),
  mostrada ao passar o mouse no checklist (`HelpPop`, com a origem do dado escolhido) e fixa no quadro da busca (`HelpBox`);
  SELECIONAR NA PÁGINA (`leitura/regiao.py`, endpoints `regiao/` e `regiao/usar/`, botão no visualizador): a pessoa arrasta um
  retângulo (frações da imagem da página inteira) → texto do PDF ou OCR só do recorte a 400 dpi → valor sugerido pelo tipo →
  conferido (`_typed`) e gravado com arquivo/página/caixa e `selecionado: true` (testes `tests/test_regiao_selecionada.py`);
  PROCESSO INTEIRO no visualizador (`ProcessNav`; `checklist` devolve `arquivos` = `busca.files_index`: páginas e documentos
  reconhecidos com intervalo): anterior/seguinte, ir para a página, "Ir para o documento…" e "Você está em: ..."; a busca
  (`buscar/?q&item`) percorre `ReadingFile.pages` (linhas com posição, guardadas na leitura LOCAL — arquivos lidos antes precisam de
  "Ler de novo") e traz os valores do tipo do item; `selecionar/` grava em `ReadingJob.selections` com a ORIGEM (arquivo, página, caixa).
  Salários: linhas da ficha financeira → `table_row` (ficha ANUAL: colunas Jan..Dez pelo cabeçalho ou pelo alinhamento dos valores,
  ano "ANO DE"; impressão ANTIGA: blocos "ME Mmm/aa"/"CO"/13º com a sequência mensal corrigida — o OCR troca 0 por 8 —, encadeada entre
  páginas e limitada pelo "PERÍODO" impresso; valor = último número depois do termo e antes da próxima rubrica) → grade ano × mês
  (`salary_grid`: repetido, faltando, fora do padrão) → `salcontr/?orgao=<SIGFIS>` (DESCONTO = valor ÷ `folha.aliquota_segurado` da época).
  OCR: página digitalizada deitada é endireitada (`_osd_rotation`, confirmada pela leitura melhor das duas posições; `rotacao` na página,
  usada pela imagem com a caixa), bordas de tabela (palavras altas) descartadas e inclinação da folha compensada (`_skew`). Testes
  `tests/test_remessa_busca.py` (fictícios). DIGITAR (pedido do usuário: páginas ruins): `digitar/` (`type_value`, conferido pelo tipo,
  `digitado: true`, origem = página aberta) e `salarios/mes/` (`set_salary`, substitui o mês; DESCONTO ÷ alíquota; vazio apaga).
  ZOOM: imagem da página com `largura` e recorte em volta da caixa (também em página endireitada; `inteira=1`), tela com +/− e "Ampliar".
  SÓ SALÁRIOS: card na `/deliberacao260` → `/deliberacao260/salarios/[id]` (`SalaryOnly`): lê as fichas e chama `salarios/automatico/`
  (`auto_salaries`: por página, linhas de BASE ou senão de DESCONTO previdenciário; ficha anual = uma linha; impressão antiga = todas as
  linhas dos blocos, mensal + complementar SOMAM no mês — `cell_value`; ano impossível corrigido por `_file_years`); matrícula/processo
  informados na tela (`salcontr/?matricula&processo`). Orientação da página: a que o Tesseract LÊ melhor (pontos por palavra), não só a
  detecção (que erra). Ficha real de 36 págs: 284 meses de 1998 a 2025. Próximas etapas: arquivos Tempo/Última remuneração/Proventos/Acumulação a partir das
  escolhas e levar as escolhas à concessão (`prefill`).
  PLANILHA DE PROVENTOS (`leitura/planilha.py`, pedido do usuário com o PDF "Planilha de Proventos"): `FUNDAMENTACOES` = lista do FATIMA →
  forma de cálculo (MEDIA80 antes da reforma, EC103_60 = 60% + 2%/ano > 20, INTEGRAL = última remuneração, EC103_ART4/ART20 = integral se
  ingresso ≤ 2003, PROP_REM, DEF_*, COMPULSORIA pela data da reforma); média por `previdencia.calculo.Averages(monthly_rpps=grade)` (mesma
  regra da concessão: fatores, piso, 80% com decimais desprezados); tempo = CTC + vínculo de origem DIVIDIDO na data de início do RPPS
  (parâmetro `previdencia.inicio_rpps`, PREVIBAM 26/04/1991: antes = INSS Órgão de Origem); endpoints `planilha-proventos/` (`formato=pdf`) e
  `.../aplicar/` (média, proventos e PARCELA ÚNICA quando é por média). SalContr.txt SEMPRE com 100% dos meses (conferido na importação real do FATIMA, dez/2026; a média dos 80% vai só no campo Média do passo 4); a importação exige matrícula/órgão/processo IGUAIS aos do passo 1 já cadastrado no FATIMA (senão "matrícula não localizada"). MEMORIAL DESCRITIVO (tests/test_memorial_del260.py): fator de proporcionalidade do FATIMA = proventos ÷ base × 100 com 3 casas (`busca.fatima_factor`, `del260.fatima_pct`; `Parcel.proportionality` = FRAÇÃO com 6 casas, integral = vazio); forma de admissão sugerida pela data de ingresso (`rpps.forma_admissao_sugerida`: marco = data do REGIME ESTATUTÁRIO do ente — parâmetro `del260.marco_concurso` (Configuração do RPPS › Datas) > `previdencia.inicio_rpps` > 05/10/1988; Barra Mansa = Lei 2.379, de 26/04/1991, celetistas transformados em cargos sem concurso; ingresso entre a CF/88 e o marco gera aviso para conferir o ato — `aviso_forma_admissao`); data de validade sugerida = publicação; item `proventos.refixacao`; DECISÕES DO USUÁRIO (dez/2026): proventos pela MÉDIA = uma "Parcela Única (MÉDIA)"; por INTEGRALIDADE = parcelas discriminadas (as da última remuneração que integram — `del260.discriminate_integral`, Provento.txt da busca idem; parcela única em integralidade = ERRO); rubrica da última remuneração sem fundamentação nos documentos = a que NÃO vai para a aposentadoria → ALERTA de análise jurídica (não erro); comprovante II.09 = PRIMEIRO contracheque após a aposentadoria. `del260.from_selections` leva a REMESSA (escolhas da busca) para a concessão — ato, validade, forma de admissão, salários 100%, média, última remuneração, fator, acumulação — só o vazio, chamado no início de `prefill_from_reading`;
  TempServApos com o tempo do órgão de origem (02 INSS / 05 RPPS — códigos a conferir no FATIMA). Itens novos do passo 1 (tipo de processo,
  pensão → nº do processo TCE da inatividade, cargo inicial, carreira, forma de admissão, previdência complementar, fundamentação da lista,
  requerimento, meio/natureza do ato, legislação local, classificação da validade, decisão judicial); tipo `opcao` = só valores da lista (`_options`).
  CONFERÊNCIA POR TÓPICO (`components/leitura/pages.tsx`, `SPEC`): cada dado UMA linha, tirado do documento definido pela
  equipe (nome/cargo/matrícula/lotação/nº do processo/atos/proventos = Portaria; CPF/RG/nascimento = identidade/certidão;
  admissão/PIS = contracheque; última remuneração = contracheque da atividade mais recente; CTC = uma linha por certidão);
  confirmar a linha confirma as cópias iguais e ignora as diferentes (mostradas como "diferente em ... usar este");
  dado da tabela não achado = linha "não localizado". "Validar tudo" (`confirmar-tudo/`) confirma todos os pendentes.
  "Limpar leituras" (`leituras/limpar/`, editar): em aberto → DESCARTADO e todas `archived=True` (fora da lista;
  `?arquivadas=1` = "Mostrar antigas"); nada é apagado.
- EDIÇÃO "SIST Deliberação 260" (pedido do usuário: ferramenta separada para outros RPPS; guia `docs/EDICAO_DELIBERACAO260.md`): MESMO código, `SIST_EDICAO=DELIBERACAO260` no `backend/.env` (padrão COMPLETO) → `catalog.module_available` só libera `DEL260_MODULES` (remessa, leitura, alíquotas, configuração do RPPS, auditoria, administração); `auth/me` devolve `edicao` (menu "TCE 260", tela inicial = /deliberacao260). CONFIGURAÇÃO DO RPPS (`leitura/rpps.py`, tela `/deliberacao260/configuracao`, módulo `concessao.rpps_config`, endpoints `deliberacao260/rpps/` (+ `fatores/`, `novo/` só superusuário)): dados/SIGFIS, alíquotas (`components/arrecadacao/aliquotas-editor.tsx`), início do RPPS e reforma local (ou "sem reforma" = valor vazio), legislação local (sugestão no checklist), termos próprios das rubricas de BASE/DESCONTO da ficha (`del260.termos_*`, usados em `auto_salaries`), natureza do tempo (`del260.natureza_*_origem`), fatores e séries federais; parâmetro sem vigência própria = versão de hoje (mesmo dia atualiza). Aviso `RppsReadyBanner` na lista enquanto faltar parte obrigatória. Testes `tests/test_rpps_config_del260.py`.
- DUAS FORMAS DE TRABALHO na remessa (pedido do Bruno/usuário, dez/2026; `leitura/digitacao.py`): `ReadingJob.mode` LEITOR (PDF lido,
  busca) | DIGITACAO (sem PDF: `POST leituras/ {forma: DIGITACAO, titulo}` → tela `/deliberacao260/digitacao/[id]`,
  `components/del260/digitacao.tsx`: 8 passos na ordem do FATIMA, campo a campo pelo `digitar/` com a ajuda ao lado, rubricas =
  descrição + valor, CTC = origem/início/fim/dias, passo 8 "Conferir e gerar"). Os dois gravam em `selections` e geram os mesmos
  arquivos. Configuração do RPPS › Forma de trabalho (`del260.forma_trabalho` AMBOS|DIGITACAO|LEITOR; recusa a forma não
  permitida). PLANILHA DE SALÁRIOS da remessa (`salarios/modelo/` Excel com os meses esperados = ingresso ou 07/1994 até o mês
  anterior à validade; `salarios/planilha/` importa COMPETENCIA/VALOR/TIPO BASE|DESCONTO, tudo ou nada). RELATÓRIO DO QUE FALTA
  (`pendencias/`, `?formato=pdf`; botão nas duas telas): cada item Consta/Falta/Conferir/Só se houver + onde achar (`ajuda.py`),
  meses de salário faltando, arquivos do FATIMA prontos ou não e configuração do RPPS incompleta; PDF com tabelas desenhadas
  célula a célula (o HTML do PyMuPDF ignora largura de coluna). PÁGINA PRINCIPAL (`Del260List`, layout aprovado pelo usuário): só "Nova remessa" com dois
  cartões ("Tenho o processo em PDF" → `/deliberacao260/nova/pdf`, que também tem o card "só salários"; "Vou digitar os dados" →
  `/deliberacao260/nova/digitacao`, nome + nº do processo) e "Remessas criadas" (origem Importada (PDF)/Digitada, situação Lendo/Em
  andamento/Arquivos gerados (`ReadingJob.arquivos_gerados_em`, gravado no download do ZIP)/Concluída, % preenchido = `fill_rate`). Testes
  `tests/test_digitacao_del260.py`. ACUMULAÇÃO: item `acumulacao.vinculos` (linhas "órgão | matrícula | município | cargo", aparece e é obrigatório só com
  acumulacao = SIM — `busca.conditional`) → Acumula.txt (179 posições; órgão e matrícula são CHAVE no leiaute). Arquivos da remessa
  conferidos campo a campo com o PDF oficial do leiaute (dez/2026): tamanhos, N/AN/V/D, códigos, chave igual em todos.
- `reports` (relatórios): catálogo em `apps/reports/registry.py` (`@report(codigo, modulo, titulo, descricao, filtros)`
  → colunas/linhas/totais); definições em `definitions.py` (previdenciários, benefícios, folha, financeiros, gerenciais,
  estatísticos, eSocial) e nos apps (ex.: `provadevida/reports.py`). Tela genérica `components/reports/reports-page.tsx`
  (rota `/relatorios/[modulo]`), exportação Excel/CSV exige `exportar` e vai para a auditoria. O sistema é
  multi-órgão: nada de regra fixa da PREVIBAM no código.
- `provadevida`: campanhas por ato do órgão (`LifeProofCampaign`: anual/semestral/extraordinária, prazo = fim da
  campanha ou mês de aniversário, tolerância, público, folha) e `LifeProof` por beneficiário. Suspensão dos atrasados
  só por comando com senha (`suspend_overdue` → `BenefitEvent` SUSPENSAO); prova tardia restabelece (senha). Aviso no
  Portal do Segurado (`portal/me` → `prova_de_vida`). Alerta PROVA_DE_VIDA.
  Prova pelo Portal (`allow_portal`): selfie com documento + foto do documento (imagens conferidas pelo conteúdo)
  → EM_ANALISE → equipe aprova (`register`, canal PORTAL; restabelece se estava suspenso) ou recusa (`portal_reject`).
  Selfie SÓ pela câmera ao vivo (`components/portal/live-selfie.tsx`, getUserMedia; exige HTTPS em produção): 2
  gestos sorteados + medição de movimento; o servidor exige as fotos dos gestos e movimento ≥ 4
  (`check_liveness`) — sem isso recusa. Não é biometria facial (depende de serviço contratado). Sem câmera/permissão
  → "Pedir atendimento" (presencial, visita domiciliar ou procurador) vira solicitação no Portal.
- `recadastramento`: campanhas por ato (`RegistrationCampaign`: público servidores/beneficiários/todos, órgão,
  Portal, comprovante obrigatório) e `Reregistration` por pessoa (PENDENTE→ENVIADO→APROVADO|DEVOLVIDO). Pelo Portal
  ou presencial (equipe preenche e aprova). Nada vai ao Cadastro Único sem conferência: `approve` aplica só o que
  mudou (pessoa auditada, endereço com nova vigência, comprovante/identidade nos documentos). Dependentes e conta
  bancária NÃO mudam por aqui → `staff_followup` (relatório "Pendências para a equipe"). Lembretes 15/7/1 dia.
- Avisos ao segurado (`portal/notifications.py`): `PortalNotification` (sininho, chave única) e `OutboundMessage`
  (celular). Lembretes de prova de vida 30/15/7/1 dia e prazo vencido (`provadevida.services.portal_reminders`,
  chamado pela rotina de alertas). **Sem provedor de SMS/WhatsApp contratado nada é enviado sozinho**: a equipe
  abre o link wa.me com o texto pronto (Portal › Mensagens ao celular) e confirma. Parâmetro `portal.mensagens_celular`.
- Checklist → Cadastro Único: item com `person_doc_type` vira nova versão do documento da pessoa; comprovante de
  residência/identidade permitem conferir e atualizar endereço (nova vigência) e RG (`checklist.update_cadastro`).
- Tipo de órgão (`Institution.kind`: RPPS, PREFEITURA, AUTARQUIA, FUNDACAO, CAMARA, FUNDO): módulos de RPPS (`RPPS_GROUPS` em
  `accounts/catalog.py`) são retirados das permissões efetivas dos demais tipos.
- Identidade visual (`institutions/branding.py`): brasão e imagem de fundo da instituição (PNG/JPG/WEBP conferidos
  pelo conteúdo; SVG recusado), enviados em Administração › Instituição; leitura pública (`branding/`, usada no login)
  pela rota Next `/api/branding` (sem sessão). Fundo aplicado no AppShell com véu (`background_intensity` 5–60%).
  Layout padrão **SIST-SIFAB** (pedido do usuário): menu lateral CLARO com grupos em caixa alta sem ícones (ícones só
  recolhido), grupo "Principal" (Painel, Alertas, Calendário), cor principal vermelho-vinho (tokens em globals.css),
  barra superior com voltar/avançar, busca central arredondada, ano, avisos e usuário; botão de recolher o menu na barra
  das abas; ponto laranja por pendência (`alerts/summary` → `por_grupo`).
  Menu (nov/2026) por ÁREA: Cadastros (estrutura do ente), Departamento Pessoal (servidores, admissão, dependentes,
  ficha financeira, importação/migração), Folha de Pagamento (seções Servidores ativos + Aposentados e pensionistas +
  tabelas), Deliberação 260 (Leitor inteligente + processos concedidos); `MenuGroup.alerts` = prefixos do ponto laranja.
  Barra superior FIXA (wrapper sticky no AppShell) com a faixa das abas logo abaixo.
  Menu (out/2026) enxuto: `MenuLeaf.section` (título de seção no grupo: Rotina do mês, Tabelas...) e
  `MenuLeaf.hidden` (telas repetidas fora do menu, mas na pesquisa global e nos títulos das abas). Uma tela por
  tarefa: Folha mensal faz o ciclo inteiro (Cálculo/Conferência/Fechamento/Reabertura/Painel/Arquivo bancário/
  Relatórios ocultos); eSocial › Eventos gera, filtra (tipo/situação), exporta e importa retorno (S-xxxx/Retornos/
  Rejeições/Pendências ocultos); Concessão › "Suspender, cessar ou reverter" (`/concessao/beneficios`,
  `BenefitsScreen area="concessao"`) substitui Suspensão/Cessação/Reversão; Auditoria = um item (filtros na tela).
  Guia "Como fazer (passo a passo)" em `/guia` (rotinas com links por permissão).
- EXCLUSÃO PELO MASTER (`core/exclusao_master.py`, endpoint `admin/exclusao/`, botão `components/shared/master-delete.tsx`
  em todas as telas `RegistryPage`): só MASTER, senha + motivo; o registro é achado pelo endereço da API da tela
  (`resolve`), sempre da instituição corrente; prévia lista o que sai em cascata; PROTECT = recusa com quem usa;
  nunca auditoria/usuários/perfis/instituição; os dados apagados vão para a auditoria. Outras telas: usar o mesmo botão.
- Frontend: abas de telas abertas (estilo navegador) em `components/layout/page-tabs.tsx` (guardadas no
  localStorage por usuário; o título vem do `PageHeader`; abas VIVAS: cada aba guarda a sua tela montada e escondida com o
  `LayoutRouterContext`/caminho/parâmetros congelados — volta como foi deixada; fechar a aba descarta). Cadastros simples usam `components/shared/registry-page.tsx` (lista + `FormDialog`); códigos das tabelas
  em `frontend/src/lib/options.ts` (espelham o backend).
- `frontend/` — Next.js 15 (App Router) + TypeScript + Tailwind 3 + shadcn/ui. Telas autenticadas em
  `frontend/src/app/(app)/`. O navegador nunca fala com o Django direto: passa pelo BFF em
  `frontend/src/app/api/backend/[...path]` (JWT em cookie httpOnly). Escritas (POST etc.) só com Origin/Referer em
  `ALLOWED_ORIGINS` (`frontend/.env.local`) ou igual ao Host do próprio servidor (`isAllowedOrigin` em `lib/server/bff.ts`).
- `docker-compose.yml` — PostgreSQL 16 (banco/usuário/senha `sist`) e Redis 7, apenas para desenvolvimento.

## Ambiente desta máquina (Windows 11 Home)

- Abrir o sistema: abrir o **Docker Desktop** (instalado em
  `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`), rodar `docker compose up -d` na raiz (containers `sist-postgres`,
  `sist-redis`, `sist-backend`) e depois `preview_start` com `frontend` (porta 3000, `.claude/launch.json`).
- **O backend roda dentro do Docker** (`backend/Dockerfile`, código montado em `/app`, recarrega sozinho).
  Comandos Django: `docker exec sist-backend python manage.py <comando>` (interativo: `docker exec -it ...`).
  Após mudar `requirements*.txt`: `docker compose up -d --build backend`.
- Não há venv local: `backend/.venv` foi apagado (não conectava ao banco no Windows — Smart App Control). Use o Docker.
- O DNS interno do Docker Desktop falha nesta máquina: postgres e redis têm IPs fixos (172.28.0.10 / .11) no
  `docker-compose.yml`; não trocar por nomes de serviço.
- Se o Docker Desktop não abrir com erro em `docker-secrets-engine\engine.sock` (ou "Docker Desktop is unable to
  start"), o usuário deve fechar o Docker (Quit) e apagar esse arquivo em `%LOCALAPPDATA%\docker-secrets-engine`
  (nunca "Reset to factory defaults": apaga o banco). O classificador de permissões bloqueia o Claude de apagá-lo.
  Problema recorrente — se persistir, sugerir atualizar o Docker Desktop.
- O frontend roda em **modo de produção** (`preview_start` `frontend` = `next start`): o modo dev recompilava cada
  tela (3–8 s) e deixava o BFF lento (~2,5 s por chamada). **Após alterar o frontend, rodar o build**
  (`node node_modules\next\dist\bin\next build` na pasta `frontend`, ~5 min, com o servidor parado) e reiniciar o
  `frontend`. Para desenvolver com recarga automática, usar `frontend-dev` (`next dev`). Os dois são iniciados com
  `node node_modules\next\dist\bin\next ...` porque `npm run dev` via preview não sobe.
- Teste no celular (mesma rede Wi-Fi): `preview_start` `celular-https` (script `frontend/scripts/https-local.mjs`,
  certificado autoassinado em `frontend/certs/*.pem`, gerado para o IP 192.168.15.103) → https://192.168.15.103:3443.
  O celular só libera câmera em https. Se o IP do computador mudar, gerar outro certificado e ajustar
  `ALLOWED_ORIGINS` em `frontend/.env.local`. `Permissions-Policy` em `next.config.ts` permite `camera=(self)`.
- Celery (worker/beat) ainda não está rodando; tarefas assíncronas ficam na fila do Redis.

### Armadilhas já resolvidas — não desfazer

- **Smart App Control do Windows está ativo** e bloqueia DLLs sem assinatura: tanto `psycopg[binary]` quanto
  `psycopg2-binary` foram bloqueados no Windows. Por isso o backend roda em Linux no Docker. Nunca sugerir desligar
  o Smart App Control (não pode ser religado sem reinstalar o Windows). O `@next/swc-win32-x64-msvc` também passou a
  ser bloqueado (aviso no `next lint`); se o frontend parar de compilar, considerar rodá-lo também no Docker.
- `frontend/postcss.config.mjs` e `frontend/tailwind.config.ts` (`content.relative: true`) usam caminhos
  relativos ao próprio arquivo, para o Tailwind funcionar quando o Next é iniciado fora de `frontend/`.
- Arquivos `.env` devem ser gravados em UTF-8 **sem BOM** (o django-environ rejeita BOM). No PowerShell 5.1,
  não usar `Set-Content -Encoding utf8` para eles.

## Comandos

Backend (`docker exec sist-backend python manage.py ...`):

- `manage.py migrate` / `manage.py seed_initial` — tabelas e carga inicial (PREVIBAM, planos FIN e PREV).
- `manage.py createmaster --username <u> --full-name "<nome>" --email <e>` — cria usuário MASTER. Pede a senha
  de forma interativa (mínimo 10 caracteres); o usuário deve rodar no próprio terminal.
- `manage.py sync_permissions` — sincroniza o catálogo RBAC (`apps/accounts/catalog.py`) com o banco.
- `manage.py seed_demo [--remove]`, `manage.py run_alert_checks`.
- `docker exec sist-backend pytest` — testes (precisa do Postgres rodando; cria banco temporário).

Frontend (na pasta `frontend`): `npm run typecheck`, `npm run lint`, `npm run build`.

## Regras do projeto

- Dinheiro sempre `Decimal`/`DECIMAL`; a API serializa decimais como texto. Nunca `float`.
- Toda entidade de negócio tem `institution_id`; entidades financeiras têm FK obrigatória para `benefit_plans`
  (FINANCEIRO/PREVIDENCIÁRIO) — não misturar massas.
- Histórico nunca é sobrescrito: usar vigência (`ValidityModel`) ou versionamento (`parameters`).
- Auditoria é imutável (trigger no PostgreSQL + hash SHA-256). Não criar UPDATE/DELETE em `audit_logs`.
- Permissão = módulo + ação, validada no backend em todo endpoint; o frontend só oculta.
- Dados de demonstração sempre marcados como DEMO (`source`/`is_demo`); nunca simular sucesso de integrações
  externas (eSocial, bancos).
- Telas ainda não implementadas mostram "Em desenvolvimento — Fase N" (rota `[...slug]`).
- Segregação em **três folhas**: Financeiro, Previdenciário (massa própria) e Compra de Vidas — esta pertence ao Plano
  Previdenciário (fundo em capitalização). Ver `docs/MODELO_DADOS.md` › "Segregação em três folhas".
- Base atuarial no leiaute oficial SPREV (`backend/apps/actuarial/layouts/sprev_2021.json`, extraído do dicionário
  oficial). Nunca alterar nomes/ordem das variáveis oficiais; dados extras vão em arquivos complementares.
- **Legislação de Barra Mansa (PREVIBAM):** Emenda à Lei Orgânica nº 28/2025 (adota as regras da EC 103 da União;
  transições arts. 4º, 20, 21; permanente art. 10 e 22; direito adquirido art. 5º; abono art. 6º; alíquotas 14% e
  patronal 24% a partir de 01/09/2025) com vigência dada pela **LC 106/2025, publicada em 15/06/2025**. Requisitos
  das regras antigas (CF art. 40, EC 41 arts. 2º e 6º, EC 47 art. 3º) valem só se cumpridos até 14/06/2025.
  Pendências de interpretação: data de referência do pedágio do art. 20 (adotada 15/06/2025) e idade da Guarda
  Municipal (depende de LC futura).
- Fase 6 (eSocial RPPS) concluída: geração, conferência, exportação e retorno dos eventos; pendências: S-2405/
  S-2416 (alterações), S-1000/S-1005 (já enviados pelo ente), informações complementares de IR no S-1210, XSDs.
- Fase 7 (Financeiro e Arrecadação) concluída; pendências: homologar o CNAB 240 com o banco da PREVIBAM,
  confirmar dia de vencimento e alíquota patronal anterior a 09/2025, atualização monetária automática das parcelas.
- Datas "de hoje" no backend: usar sempre `timezone.localdate()` (o container roda em UTC; `date.today()` vira o
  dia seguinte após 21h de Brasília).
- Fase 8 (Portal do Segurado) concluída; tutorial de operação da folha em `docs/TUTORIAL_FOLHA.md`.
- Situação atual: **Fases 1 a 8 concluídas** (roteiro original completo) (Fase 2 = Cadastro Único, vínculos, histórico funcional, cadastros
  básicos, Protocolo com prazos, tipo de órgão; Fase 3 = tempo de contribuição, averbações, histórico contributivo,
  regras versionadas, simulação, abono, CTC, SalContr.txt; Fase 4 = concessão integrada de aposentadoria e pensão,
  implantação na folha, operações sobre benefícios, Ficha FATIMA da Deliberação 260 — só `SalContr.txt` é
  importável no FATIMA; Fase 5 = motor de folha, rubricas versionadas, 13º, consignações, pensão alimentícia,
  retroativos/RRA, conferência, fechamento/reabertura, contracheque, informe de rendimentos, relação de crédito).
  Pendências da Fase 5: conferir a tabela do IRRF 2026 (Lei 15.270/2025) e a alíquota anterior a 09/2025;
  confirmar a margem consignável municipal; CNAB por banco (Fase 7).
- Perfis de sistema só recebem permissões novas na criação; após incluir módulos, avaliar
  `sync_permissions --reset-roles` (sobrescreve personalizações dos perfis de sistema).
