"""Ajuda didática de cada dado da remessa do TCE-RJ (Deliberação 260 / FATIMA): O QUE é o dado, POR QUE o FATIMA pede
e ONDE achá-lo com segurança (qual documento é a fonte oficial e o que conferir). Mostrada ao passar o mouse no
checklist e no quadro da busca. Texto geral (vale para qualquer ente): nada de regra fixa de um RPPS."""

# chave do CHECKLIST -> (o que é, por que o FATIMA pede, onde achar com segurança)
AJUDA = {
    "servidor.nome": (
        "Nome completo do servidor.",
        "Identifica o servidor no FATIMA (passo 1) e no arquivo do ato; o TCE confere se é o mesmo em todos os documentos.",
        "Documento de identidade (fonte oficial). Se o nome mudou (casamento, divórcio), vale a certidão mais recente — "
        "a portaria deve trazer o nome atual."),
    "servidor.cpf": (
        "CPF do servidor (11 dígitos).",
        "É a chave do servidor no TCE; o FATIMA confere o dígito verificador.",
        "Documento de identidade / CPF (fonte oficial). O contracheque serve só para conferir."),
    "servidor.nascimento": (
        "Data de nascimento.",
        "A idade é requisito da regra de aposentadoria: entra na Análise da concessão (passo 8 do FATIMA).",
        "Identidade ou certidão de nascimento. Evite a ficha financeira como fonte: pode ter erro de digitação."),
    "servidor.sexo": (
        "Sexo do servidor.",
        "Muda os requisitos de idade e de tempo das regras (as exigências da mulher são menores).",
        "Certidão de nascimento ou de casamento. O RG quase nunca traz o sexo."),
    "vinculo.matricula": (
        "Matrícula do servidor no órgão.",
        "O FATIMA localiza o servidor pela matrícula. Os arquivos importados (SalContr.txt e outros) só entram se a matrícula "
        "for IGUAL à do passo 1 já cadastrado.",
        "Contracheque e portaria. Atenção ao dígito: use a matrícula exatamente como está cadastrada no e-TCERJ."),
    "vinculo.cargo": (
        "Cargo em que o servidor se aposenta.",
        "Define os requisitos de tempo no cargo e de magistério, e a base dos proventos.",
        "Portaria (fonte oficial). O contracheque do último mês em atividade confirma."),
    "processo.tipo": (
        "Tipo do processo: aposentadoria, pensão ou revisão.",
        "Cada tipo tem campos e arquivos diferentes no FATIMA.",
        "Escolha pelo assunto do processo (capa e portaria)."),
    "pensao.processo_tce": (
        "Número do processo no TCE-RJ da aposentadoria do instituidor.",
        "O TCE liga a pensão ao processo da aposentadoria já julgado. Se o servidor faleceu em atividade, informe isso.",
        "Ofício, recibo ou decisão do TCE da aposentadoria do instituidor."),
    "vinculo.cargo_inicial": (
        "Cargo em que o servidor ingressou (posse).",
        "O FATIMA pede o cargo de ingresso: com ele se apura o tempo na carreira e se houve transformação de cargo.",
        "Termo de posse ou ato de nomeação (fonte oficial). Histórico funcional e CTC confirmam."),
    "vinculo.carreira": (
        "NOME da carreira (ex.: Magistério, Saúde, Administrativa).",
        "As regras com \"tempo na carreira\" (ex.: EC 41 art. 6º, EC 47 art. 3º) usam esse dado na Análise da concessão.",
        "Histórico funcional, termo de posse ou plano de cargos. Atenção: o \"tempo de carreira\" que aparece na memória de "
        "cálculo é outra informação — aqui vai o nome da carreira."),
    "vinculo.admissao": (
        "Data de ingresso no cargo (posse / início do exercício).",
        "Separa o tempo do INSS (antes do início do RPPS) do tempo do RPPS, sugere a forma de admissão e decide os requisitos "
        "de ingresso das regras de transição (ex.: ingresso até 31/12/2003 para integralidade e paridade).",
        "Termo de posse (fonte oficial). Ficha financeira, CTC e histórico funcional confirmam."),
    "vinculo.forma_admissao": (
        "Como o servidor entrou: concurso, nomeação direta, contrato.",
        "O FATIMA exige. Quem ingressou antes do regime estatutário do ente entrou sem concurso para o cargo "
        "(\"Nomeação direta sem Concurso Público\"); o marco fica na Configuração do RPPS.",
        "Ato de nomeação e histórico funcional. O sistema sugere pela data de ingresso — confira no ato."),
    "vinculo.previdencia_complementar": (
        "Se o servidor é filiado à previdência complementar.",
        "Quem é filiado tem os proventos limitados ao teto do RGPS.",
        "Histórico funcional ou termo de adesão. Só se aplica a quem ingressou depois da lei da previdência complementar."),
    "processo.numero": (
        "Número do processo administrativo da aposentadoria no RPPS.",
        "O FATIMA identifica a remessa por esse número; os arquivos importados exigem o MESMO número do passo 1.",
        "Capa do processo (autuação). Use o número exatamente como cadastrado no e-TCERJ."),
    "ato.numero": (
        "Número do ato de concessão (portaria, decreto...).",
        "Identifica o ato no TCE (arquivo do ato e passo 1).",
        "Portaria de aposentadoria (cabeçalho)."),
    "ato.data": (
        "Data em que o ato foi assinado.",
        "O TCE confere a sequência: requerimento → ato → publicação.",
        "Portaria (data junto da assinatura, no fim do ato)."),
    "ato.publicacao": (
        "Data em que o ato foi publicado.",
        "O ato só vale depois de publicado; em geral é a data de validade da aposentadoria.",
        "Página do diário/boletim oficial onde saiu o ato — não a data escrita na portaria."),
    "ato.fundamentacao": (
        "Fundamento legal da aposentadoria, com artigo e inciso.",
        "Define a regra que o TCE analisa e a forma de cálculo dos proventos (média ou integralidade).",
        "Portaria (trecho \"com fundamento em...\"). A memória de cálculo deve citar a mesma regra."),
    "ato.vigencia": (
        "Data de início dos efeitos da aposentadoria (validade).",
        "É a data em que os requisitos são conferidos na Análise da concessão e a data de início dos proventos.",
        "Portaria (\"com efeitos a partir de...\"). Se o ato não diz, vale a data da publicação."),
    "ato.fundamentacao_fatima": (
        "A fundamentação escolhida na lista fechada do FATIMA.",
        "O FATIMA só aceita as opções da lista; dela sai a forma de cálculo da Planilha de proventos.",
        "Escolha a opção que corresponde à fundamentação escrita na portaria."),
    "requerimento.data": (
        "Data do pedido de aposentadoria.",
        "Na aposentadoria voluntária, prova que o servidor pediu; pode ser a data-base do cálculo.",
        "Requerimento protocolado (carimbo/data do protocolo) ou capa do processo."),
    "ato.meio_publicacao": (
        "Onde o ato foi publicado (nome do jornal/boletim e edição).",
        "O TCE confere a publicação oficial do ato.",
        "Página da publicação (cabeçalho do diário/boletim)."),
    "ato.natureza": (
        "Tipo do ato: portaria, decreto, resolução.",
        "Campo do arquivo do ato no FATIMA.",
        "Cabeçalho do ato."),
    "ato.legislacao_local": (
        "Lei do ente que adota ou complementa a regra (\"c/c Lei ...\").",
        "O FATIMA pede a norma local junto da fundamentação constitucional.",
        "Portaria (trecho \"c/c\"). A sugestão vem da Configuração do RPPS."),
    "ato.classificacao_validade": (
        "De onde vem a data de validade (publicação, requerimento, laudo...).",
        "Diz ao TCE qual critério da lei local foi usado para a data de início.",
        "Lei local (dispositivo da data de validade) e a própria portaria."),
    "ato.decisao_judicial": (
        "Se a aposentadoria decorre de decisão judicial.",
        "O TCE trata de forma diferente o ato que cumpre decisão judicial.",
        "Portaria (menciona o processo judicial); anexe a decisão e a certidão de trânsito em julgado."),
    "tempo.certidoes": (
        "Períodos de outros regimes (CTC) e averbações.",
        "Vão para os arquivos de tempo (TempServAntes/Apos): contam para os requisitos e mostram o direito a COMPREV.",
        "Certidão de Tempo de Contribuição: número, órgão emissor, períodos e tempo LÍQUIDO em dias."),
    "ultima.competencia": (
        "Mês da última remuneração em atividade.",
        "Referência do arquivo UltRemun: base da integralidade e limite dos proventos.",
        "Contracheque do mês anterior à inativação (último pago em atividade)."),
    "ultima.rubricas": (
        "Cada parcela da última remuneração (vencimento, triênio, gratificações...).",
        "Vão para o UltRemun com valor e fundamento legal; na integralidade viram as parcelas dos proventos.",
        "Contracheque do mês anterior à inativação. Parcela sem fundamento nos documentos costuma ser a que NÃO vai para a "
        "aposentadoria: leve à análise jurídica."),
    "salarios": (
        "Salário de contribuição de cada mês desde julho de 1994.",
        "Vão para o SalContr.txt com 100% dos meses (não só os 80% maiores); servem para conferir a média.",
        "Ficha financeira: a linha da BASE de contribuição, ou o DESCONTO previdenciário (dividido pela alíquota da época). "
        "Valores da época, sem atualização."),
    "calculo.media": (
        "Valor da média dos salários de contribuição.",
        "Vai no campo Média do passo 4 do FATIMA — o valor da média, NÃO a soma dos meses.",
        "Memória de cálculo dos proventos."),
    "proventos.valor": (
        "Valor total dos proventos fixado no ato.",
        "O TCE confere o valor com a memória de cálculo e com o primeiro contracheque de aposentado.",
        "Portaria (fonte oficial). Memória de cálculo e primeiro contracheque após a aposentadoria confirmam."),
    "proventos.rubricas": (
        "Parcelas dos proventos.",
        "Vão para o Provento.txt. Pela MÉDIA = uma única \"Parcela Única (MÉDIA)\"; por INTEGRALIDADE = cada parcela da "
        "última remuneração que integra os proventos.",
        "Portaria e memória de cálculo; o primeiro contracheque após a aposentadoria confirma."),
    "proventos.refixacao": (
        "Se os proventos foram refixados depois da data de validade.",
        "O TCE precisa saber de ato posterior que mudou o valor.",
        "Portaria de refixação e a sua publicação."),
    "acumulacao": (
        "Se o servidor acumula outro cargo, emprego ou proventos.",
        "O TCE confere se a acumulação é permitida (CF, art. 37, XVI).",
        "Declaração de acumulação assinada pelo servidor."),
    "acumulacao.vinculos": (
        "Os dados do outro vínculo que o servidor acumula: órgão (ou entidade), matrícula, município e cargo.",
        "Vão para o Acumula.txt do FATIMA (passo 6), para o TCE conferir se a acumulação é permitida.",
        "Declaração de acumulação do servidor; se faltar algum dado, ficha funcional ou certidão do outro órgão."),
}

# documentos do passo 7 (rótulo de busca.DOCS) -> (por que anexar, o que o documento deve mostrar)
AJUDA_DOCS = {
    "Ato de aposentadoria (portaria)": ("Prova a concessão: é o documento que o TCE julga.",
                                        "Número, data, nome, matrícula, cargo, fundamentação, parcelas, valor e assinatura."),
    "Publicação do ato": ("O ato só produz efeito depois de publicado.", "Nome e edição do veículo, data e o texto do ato."),
    "Documento de identificação": ("Comprova nome, CPF, nascimento e sexo.",
                                   "Identidade e CPF; certidão quando o RG não traz o sexo ou o nome mudou."),
    "Memória de cálculo dos proventos": ("Mostra como o valor foi calculado.",
                                         "Regra, todos os meses, média (não a soma), fator e cada parcela."),
    "Contracheque do mês anterior à inativação": ("Base da última remuneração (UltRemun).",
                                                  "Competência, todas as rubricas com valor e a base de contribuição."),
    "Primeiro contracheque após a aposentadoria": ("Comprova o pagamento dos proventos fixados no ato.",
                                                   "Primeiro mês pago como aposentado, com as parcelas e o total iguais aos do ato."),
    "Ficha financeira": ("Prova os salários de contribuição do SalContr.txt.",
                         "Todos os meses desde 07/1994, com a base e o desconto previdenciário."),
    "Certidão de tempo de contribuição / averbação": ("Prova o tempo de outros regimes.",
                                                       "Número, emissor, períodos e tempo líquido em dias."),
    "Declaração de acumulação de cargos": ("Prova que não há acumulação ilícita.",
                                           "Se acumula ou não; data e assinatura do servidor."),
}


def help_for(key: str, prefer: list[str]) -> dict | None:
    from .reader import DOC_TYPES

    t = AJUDA.get(key)
    if not t:
        return None
    return {"o_que": t[0], "por_que": t[1], "onde": t[2], "documentos": [DOC_TYPES.get(k, k) for k in prefer]}


def help_for_doc(label: str) -> dict | None:
    t = AJUDA_DOCS.get(label)
    return {"o_que": label, "por_que": t[0], "onde": t[1], "documentos": []} if t else None
