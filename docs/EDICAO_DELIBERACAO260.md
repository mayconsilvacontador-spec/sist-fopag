# SIST — Edição Deliberação 260 (TCE-RJ)

Ferramenta separada para **qualquer RPPS** montar a remessa da Deliberação TCE-RJ 260 (arquivos do FATIMA):
leitura das fichas financeiras, salários de contribuição, checklist do FATIMA, planilha de proventos e ZIP dos arquivos.

## Como funciona

É o **mesmo código** do SIST, ligado num modo próprio. Não é uma cópia: correções e melhorias da Deliberação 260
valem para as duas edições ao mesmo tempo.

| | SIST completo | SIST Deliberação 260 |
|---|---|---|
| Variável no `backend/.env` | `SIST_EDICAO=COMPLETO` (padrão) | `SIST_EDICAO=DELIBERACAO260` |
| Menu | todos os módulos | Deliberação 260, Alíquotas, Auditoria, Administração |
| Tela inicial | Painel Geral | lista de remessas (`/deliberacao260`) |
| Banco de dados | próprio | **próprio** (instalação separada) |

Os módulos que ficam ligados estão em `backend/apps/accounts/catalog.py` (`DEL260_MODULES`). Os outros são retirados
das permissões no servidor (não só escondidos na tela).

## Instalar uma edição separada

1. Copiar o projeto para outro servidor (ou outra pasta com outro banco).
2. Em `backend/.env`: `SIST_EDICAO=DELIBERACAO260`, banco próprio, `DJANGO_SECRET_KEY` e `SIST_SECRETS_KEY` novos.
3. `python manage.py migrate` e `python manage.py sync_permissions`.
4. Criar o administrador geral: `python manage.py createsuperuser` (ou `createmaster` dentro de um RPPS).
5. Entrar no sistema: **Deliberação 260 › Configuração do RPPS › Novo RPPS cliente** (só o administrador geral vê)
   cadastra cada RPPS cliente já com o teto do RGPS e o salário mínimo desde 07/1994.
6. Em Administração › Usuários, criar os usuários de cada RPPS (cada RPPS só vê as próprias remessas).

## Configuração de cada RPPS (tela `/deliberacao260/configuracao`)

| Parte | Obrigatória | Para que serve | Onde fica |
|---|---|---|---|
| Dados do RPPS | sim | razão social, sigla, cidade/UF e **código SIGFIS** (início de cada linha dos arquivos) | `Institution` |
| Alíquotas do servidor | sim | DESCONTO da ficha ÷ alíquota do mês = BASE; cadastrar desde 07/1994 | `folha.aliquota_segurado` |
| Datas do regime | sim | início do RPPS (antes = INSS órgão de origem) e reforma local (antes = 80% maiores) | `previdencia.inicio_rpps`, `previdencia.vigencia_reforma_local` |
| Teto do RGPS e salário mínimo | sim | limites mês a mês da média | `rgps.teto`, `salario_minimo` |
| Legislação local | não | texto sugerido no item "Legislação local" de cada remessa | `del260.legislacao_local` |
| Rubricas da ficha | não | nomes próprios das rubricas de BASE/DESCONTO previdenciário do RPPS | `del260.termos_base`, `del260.termos_desconto` |
| Natureza do tempo | não | códigos do FATIMA para o tempo no órgão (padrão 02 antes / 05 depois do RPPS) | `del260.natureza_*_origem` |
| Fatores de correção | não | atualização dos salários na média (sem tabela = valores nominais) | `CorrectionFactor` |

Tudo é gravado como parâmetro com vigência e fica na auditoria (módulo `concessao.rpps_config`).
Enquanto as partes obrigatórias não estiverem prontas, a lista de remessas mostra um aviso com o atalho para a configuração.

Testes: `backend/tests/test_rpps_config_del260.py` (dados fictícios).
