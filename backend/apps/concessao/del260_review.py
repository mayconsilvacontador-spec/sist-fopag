"""
Deliberação TCE-RJ 260 — conferência do processo de APOSENTADORIA passo a passo, com as críticas do FATIMA.

Regras tiradas do "Módulo Deliberação 260/13 — FATIMA — Manual de Utilização, Parte II – Aposentadoria" (versão 2023,
revisão 27/11/2023). Como no FATIMA (Passo "Verificar pendências"):
- ERRO  = campo obrigatório não preenchido ou valor que contraria regra de validação (o TCE não aceita a remessa);
- ALERTA = campo opcional vazio ou situação excepcional (não impede, mas o TCE pode diligenciar).
Cada crítica traz a referência ao manual (página "II-n") para a equipe conferir.

A tela segue os passos do FATIMA reorganizados em 10: 1 Informações iniciais, 2 Tempo de contribuição, 3 Última
remuneração, 4 Salários de contribuição, 5 Proventos, 6 Atos, 7 Acumulação, 8 Magistério, 9 Documentos, 10 Análise da
concessão (requisitos da regra × dados, como o passo 8 do FATIMA), 11 Pendências.
Nada aqui grava dados: `review(c)` só lê; a gravação fica em `save_step`.
"""
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from apps.core.exceptions import BusinessRuleError
from apps.core.validators import is_valid_cpf, only_digits

from . import del260
from .models import Modality

EC20 = date(1998, 12, 16)
STEPS = ["Informações iniciais", "Tempo de contribuição", "Última remuneração", "Salários de contribuição", "Proventos",
         "Atos", "Acumulação", "Magistério", "Documentos", "Análise da concessão", "Pendências"]
VOLUNTARY = {"01", "02", "03", "08", "09"}
INVALIDITY = {"06", "07"}


# tipo de documento da leitura que cada item do Anexo II espera (para a equipe "marcar a página" do que faltou)
DOC_MARK = {"II.01": ("ATO", ""), "II.02": ("PUBLICACAO", ""), "II.03": ("REQUERIMENTO", ""), "II.3": ("CTC", ""),
            "II.04.1": ("CTC", ""), "II.05": ("LAUDO_MEDICO", ""), "II.06": ("RG_CPF", ""),
            "II.07": ("DECLARACAO_ACUMULACAO", ""), "II.08": ("CONTRACHEQUE", "atividade"), "II.09": ("CONTRACHEQUE", ""),
            "II.10": ("HISTORICO_CONTRIBUICOES", ""), "II.11": ("MEMORIA_CALCULO", ""), "II.14": ("HISTORICO_FUNCIONAL", ""),
            "II.15": ("DECLARACAO_REGENCIA", "")}


def _years(a: date, b: date) -> int:
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def _extra(c) -> dict:
    return c.del260_extra or {}


def _media(c):
    v = c.calculation.get("media80") or c.calculation.get("media100") or _extra(c).get("media")
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except InvalidOperation:
        return None


def _payroll_average(c) -> bool:
    """Proventos pela MÉDIA (sem integralidade/paridade): habilita o Passo 4 e exige o demonstrativo da média."""
    return not (c.integralidade and c.paridade)


def _reading_docs(c) -> tuple[list[dict], set[str]]:
    """Arquivos e documentos reconhecidos pela Leitura inteligente nos processos desta pessoa."""
    from apps.leitura.models import FileStatus, JobStatus, ReadingJob

    files, types, seen = [], set(), set()
    jobs = ReadingJob.objects.filter(institution=c.institution, person=c.person).exclude(status=JobStatus.DESCARTADO)
    for job in jobs.order_by("-created_at"):
        for rf in job.files.filter(status=FileStatus.LIDO).order_by("order"):
            if rf.sha256 in seen:  # o mesmo PDF lido de novo em outra leitura aparece uma vez só (a mais recente)
                continue
            seen.add(rf.sha256)
            docs = [{"tipo": d["tipo"], "titulo": d.get("tipo_display", d["tipo"]), "pagina_inicial": d.get("pagina_inicial"),
                     "pagina_final": d.get("pagina_final"), "uso": d.get("uso", "")}
                    for d in rf.result.get("documentos", [])]
            types |= {d["tipo"] + ("_ATIVIDADE" if d["uso"] == "atividade" else "") for d in docs}
            files.append({"leitura": str(job.pk), "arquivo": str(rf.pk), "nome": rf.file_name, "paginas": rf.pages_total,
                          "documentos": docs})
    return files, types


def _reading_job(c) -> str:
    """Leitura do processo (Passo 0): a que implantou esta concessão, senão a mais recente da pessoa."""
    from apps.leitura.models import JobStatus, ReadingJob

    job = ReadingJob.objects.filter(concession=c).order_by("-created_at").first() or ReadingJob.objects.filter(
        institution=c.institution, person=c.person).exclude(status=JobStatus.DESCARTADO).order_by("-created_at").first()
    return str(job.pk) if job else ""


def _accumulation_hint(c) -> dict:
    from apps.leitura.models import ReadingJob
    from apps.leitura.services import accumulation_hint

    jid = _reading_job(c)
    if not jid:
        return {}
    return accumulation_hint(ReadingJob.objects.get(pk=jid), c.link.registration if c.link_id else "")


def periods(c) -> list[dict]:
    """Períodos de tempo de serviço/contribuição (o que vai para TempServAntes/TempServApos)."""
    from apps.previdencia.tempo import PersonTime

    if c.link_id is None:
        return []
    on = (c.validity_date - timedelta(days=1)) if c.validity_date else date.today()
    out = []
    for per in sorted(PersonTime(c.person, reference_link=c.link).periods, key=lambda x: x.start):
        out.append({"inicio": per.start.isoformat(), "fim": per.end_on(on).isoformat(), "natureza": per.nature,
                    "descricao": per.label, "dias_brutos": per.gross_days(on), "deducoes": per.deducted_days(on),
                    "dias": per.net_days(on), "origem": per.source_id == str(c.link_id), "magisterio": bool(per.magisterio),
                    "especial": bool(per.special)})
    return out


# ---------------------------------------------------------------- Análise da concessão (passo 8 do FATIMA)
# Linhas que o FATIMA mostra na "Análise de Concessão" (requisito legal × dado da remessa; "Atendido" ou "N/A").
ANALYSIS_ROWS = [("idade", "Idade"), ("contribuicao", "Tempo de contribuição"), ("cargo", "Tempo no cargo"),
                 ("carreira", "Tempo na carreira"), ("servico_publico", "Tempo de serviço público"),
                 ("ingresso", "Data de ingresso no serviço público como estatutário"),
                 ("pedagio", "Pedágio sobre o tempo de contribuição"), ("pontos", "Pontuação (idade + tempo)"),
                 ("especial", "Requisito especial (magistério / atividade especial)"),
                 ("validade", "Data de validade da aposentadoria")]
_STOP = {"DA", "DE", "DO", "DOS", "DAS", "ART", "ARTS", "CF", "CRFB", "EC", "REDACAO", "COM", "E", "N", "NO", "O", "C",
         "EMENDA", "CONSTITUCIONAL", "CONSTITUICAO", "FEDERAL", "PARAGRAFO", "INCISO", "ALINEA", "LEI", "NA", "PELA", "DADA"}


def _tokens(s: str) -> set[str]:
    t = re.findall(r"[A-Z0-9]+", del260._plain((s or "").replace("º", "").replace("°", "").replace("ª", "")))
    return {x for x in t if x not in _STOP}


def rule_for_analysis(c):
    """(regra, origem): a escolhida para a análise > a da concessão > a que mais combina com a fundamentação do ato."""
    from apps.previdencia.models import RetirementRule

    qs = RetirementRule.objects.filter(institution=c.institution)
    code = _extra(c).get("regra_analise")
    if code:
        r = qs.filter(code=code).order_by("-active").first()
        if r:
            return r, "escolhida"
    if c.rule_id:
        return c.rule, "da concessão"
    base = _tokens(c.legal_basis or "")
    if not base:
        return None, ""
    best, score = None, 0.0
    for r in qs.filter(active=True):
        t = _tokens(r.legal_basis or "")
        if not t:
            continue
        s = len(base & t) / len(t)
        if s > score or (s == score and best is not None and len(t) > len(_tokens(best.legal_basis))):
            best, score = r, s
    return (best, "pela fundamentação do ato") if best is not None and score >= 0.75 else (None, "")


def analysis(c) -> dict:
    """Análise da concessão como no passo 8 do FATIMA: cada requisito legal da regra (fundamentação) comparado com o
    dado da remessa na DATA DE VALIDADE — nas regras anteriores à reforma, no último dia em que a regra vigorou (direito
    adquirido: o cômputo do tempo para nesse dia). Só lê; usa o mesmo motor de regras da concessão."""
    from apps.previdencia.models import RetirementRule
    from apps.previdencia.rules import RuleEvaluator, _d
    from apps.previdencia.tempo import PersonTime

    out = {"regra": None, "origem_regra": "", "data_apuracao": None, "linhas": [], "atendida": None, "avisos": [],
           "regras": [{"codigo": r.code, "nome": r.name, "fundamento": r.legal_basis}
                      for r in RetirementRule.objects.filter(institution=c.institution, active=True).order_by("group", "code")],
           "nota": "A análise prévia não impede o TCE-RJ de decidir de forma diversa ao examinar a legalidade da concessão."}
    if c.kind != "APOSENTADORIA":
        out["avisos"].append("A análise de requisitos é da aposentadoria.")
        return out
    mod = c.tce_modality or del260.suggested_modality(c)
    if mod in INVALIDITY or c.modality == Modality.INCAPACIDADE:
        out["avisos"].append("Invalidez: o requisito é a incapacidade atestada no laudo médico pericial (passo 1) — "
                             "idade e tempo não se aplicam (N/A).")
        out["linhas"] = [{"chave": k, "requisito": label, "exigido": "", "remessa": "", "situacao": "N/A"} for k, label in ANALYSIS_ROWS]
        return out
    if not c.validity_date or c.link_id is None:
        out["avisos"].append("Informe a data de validade e o vínculo para analisar os requisitos.")
        return out
    rule, origin = rule_for_analysis(c)
    if rule is None:
        out["avisos"].append("A fundamentação do ato não corresponde a nenhuma regra cadastrada: escolha a regra para a análise.")
        return out
    on = c.validity_date
    if rule.valid_to and on > rule.valid_to:
        on = rule.valid_to
        out["avisos"].append(f"Regra vigente até {rule.valid_to:%d/%m/%Y}: requisitos e tempo apurados nesse dia "
                             "(direito adquirido — o tempo posterior não é computado).")
    pt = PersonTime(c.person, reference_link=c.link)
    ev = RuleEvaluator(c.person, pt, today=on)
    met, reqs = ev.check(rule, on)
    p, by = rule.params, {r.key: r for r in reqs}
    rows = []

    def row(key, label, exigido, remessa, ok):
        rows.append({"chave": key, "requisito": label, "exigido": exigido, "remessa": remessa,
                     "situacao": "N/A" if ok is None else "Atendido" if ok else "Não atendido"})

    for key, label in ANALYSIS_ROWS:
        if key in ("idade", "cargo", "carreira", "servico_publico", "pontos") and key in by:
            r = by[key]
            row(key, r.label, r.required, r.achieved, r.met)
        elif key == "contribuicao" and key in by and p.get("contribuicao_tipo", "total") == "total":
            r = by[key]
            row(key, r.label, r.required, r.achieved, r.met)
        elif key == "especial" and "contribuicao" in by and p.get("contribuicao_tipo", "total") != "total":
            r = by["contribuicao"]
            row(key, r.label, r.required, r.achieved, r.met)
        elif key == "pedagio" and p.get("pedagio"):
            ped = p["pedagio"]
            r = by.get("contribuicao")
            row(key, label, f"{ped['percentual']}% do tempo que faltava em {_d(ped['referencia']):%d/%m/%Y} "
                f"(total exigido: {r.required if r else '—'})", r.achieved if r else "", r.met if r else None)
        elif key == "ingresso" and (p.get("ingresso_servico_publico_ate") or p.get("ingresso_ente_antes_de")):
            if p.get("ingresso_servico_publico_ate"):
                lim, start = _d(p["ingresso_servico_publico_ate"]), pt.public_service_start
                ok = start is not None and start <= lim
                exig = f"até {lim:%d/%m/%Y}"
            else:
                lim, start = _d(p["ingresso_ente_antes_de"]), pt.municipal_effective_start
                ok = start is not None and start < lim
                exig = f"antes de {lim:%d/%m/%Y}"
            row(key, label, exig, f"{start:%d/%m/%Y}" if start else "não informada", ok)
        elif key == "validade":
            if rule.valid_to:
                exig = f"requisitos cumpridos até {rule.valid_to:%d/%m/%Y}"
            elif rule.valid_from:
                exig = f"a partir de {rule.valid_from:%d/%m/%Y}"
            else:
                exig = "—"
            ok = rule.valid_from is None or c.validity_date >= rule.valid_from
            row(key, label, exig, f"{c.validity_date:%d/%m/%Y}", ok)
        else:
            row(key, label, "", "", None)
    out.update(regra={"codigo": rule.code, "nome": rule.name, "fundamento": rule.legal_basis}, origem_regra=origin,
               data_apuracao=on.isoformat(), linhas=rows,
               atendida=all(r["situacao"] != "Não atendido" for r in rows))
    if not out["atendida"]:
        out["avisos"].append("Há requisito não atendido com os dados cadastrados: confira o tempo (CTCs, averbações, "
                             "afastamentos) e as datas antes de enviar — ou se a fundamentação escolhida é a certa.")
    return out



def review(c) -> dict:
    """{passos: [{numero, titulo, status, criticas}], erros, alertas, ...dados para a tela}."""
    from apps.people.models import Document
    from apps.previdencia.models import Averbacao, ContributionSalary

    p, link, x = c.person, c.link, _extra(c)
    crit: dict[int, list[dict]] = {i: [] for i in range(1, 12)}

    def E(step, field, msg, page=""):
        crit[step].append({"nivel": "erro", "campo": field, "mensagem": msg, "manual": page})

    def A(step, field, msg, page=""):
        crit[step].append({"nivel": "alerta", "campo": field, "mensagem": msg, "manual": page})

    mod = c.tce_modality or del260.suggested_modality(c)
    _, missing = del260._context(c)
    for m in missing:  # chave dos arquivos (unidade gestora, órgão, matrícula, processo)
        E(1, "Identificação no SIGFIS", m.rstrip("."), "II-4")

    # ---------------------------------------------------------------- Passo 1 — Informações iniciais (II-4 a II-8)
    if not is_valid_cpf(only_digits(p.cpf)):
        E(1, "CPF", "CPF do servidor inválido.", "II-4")
    if not p.name:
        E(1, "Nome", "Nome do servidor não informado.", "II-4")
    elif len(p.name) > 100:
        E(1, "Nome", "Nome com mais de 100 caracteres: abrevie (só quando for mais longo).", "II-4")
    if not p.sex:
        E(1, "Sexo", "Sexo não informado.", "II-4")
    if not p.birth_date:
        E(1, "Data de nascimento", "Data de nascimento não informada.", "II-4")
    if link is not None:
        start = link.position_start or link.ente_start
        if not link.position_id:
            E(1, "Cargo inicial", "Cargo inicial (de referência para a aposentadoria) não informado.", "II-4")
        elif len(link.position.name) > 50:
            A(1, "Cargo inicial", f"Cargo com {len(link.position.name)} caracteres: o FATIMA aceita 50 (abrevie).", "II-4")
        if not link.class_level:
            A(1, "Carreira", "Carreira (ou classe/nível) não informada.", "II-4")
        if not start:
            E(1, "Data de ingresso", "Data de ingresso no cargo não informada.", "II-4")
        elif p.birth_date and start <= p.birth_date:
            E(1, "Data de ingresso", "A data de ingresso deve ser posterior à data de nascimento.", "II-4")
        elif p.birth_date and _years(p.birth_date, start) < 18:
            E(1, "Data de nascimento", "O servidor deve ter ao menos 18 anos (na data de ingresso).", "II-4")
        if not link.admission_form:
            E(1, "Forma de admissão", "Forma de admissão não informada.", "II-5")
        if x.get("cargo_alterado"):
            if not x.get("ultimo_cargo"):
                E(1, "Último cargo", "Cargo alterado por nomenclatura/transformação/reenquadramento: informe o último cargo.", "II-5")
            if not x.get("ultimo_cargo_ingresso"):
                E(1, "Último cargo", "Informe a data de ingresso no último cargo.", "II-5")
            elif start and str(x["ultimo_cargo_ingresso"]) <= start.isoformat():
                E(1, "Último cargo", "A data de ingresso no último cargo deve ser posterior à do cargo inicial.", "II-5")
            if not x.get("enquadramento_fundamento"):
                E(1, "Último cargo", "Informe o fundamento jurídico do enquadramento.", "II-5")
    if not (c.process.external_number or c.process.code):
        E(1, "Nº do processo", "Número do processo administrativo de origem não informado.", "II-5")
    if not c.legal_basis:
        E(1, "Fundamentação constitucional", "Fundamentação da concessão (modalidade e regra) não informada.", "II-5")
    if not mod:
        E(1, "Modalidade", "Modalidade do TCE-RJ não identificada: escolha em Dados da aposentadoria.", "II-6")
    if mod in VOLUNTARY and not c.request_date:
        E(1, "Data do requerimento", "Obrigatória na aposentadoria voluntária.", "II-6")
    if not c.local_legal_basis:
        A(1, "Legislação local", "Dispositivo da lei do ente que complementa a fundamentação constitucional não informado.", "II-7")
    if not c.validity_date:
        E(1, "Data de validade", "Data de validade da aposentadoria não informada.", "II-7")
    if not c.validity_class:
        E(1, "Classificação da data de validade", "Classificação da data de validade não informada.", "II-7")
    else:
        same = {1: c.publication_date, 2: c.medical_report_date, 3: c.request_date}.get(c.validity_class)
        if c.validity_date and same and same != c.validity_date:
            A(1, "Data de validade", f"A data de validade foi classificada como "
              f"'{c.get_validity_class_display()}', mas difere dessa data ({same:%d/%m/%Y}).", "II-7")
        if c.validity_class == 6 and not c.calculation.get("validade_outros"):
            E(1, "Data de validade", "Classificação 'Outra': descreva a data de validade.", "II-7")
    if not c.validity_legal_basis:
        E(1, "Fundamentação da data de validade", "Fundamentação legal da data de validade não informada.", "II-7")
    if c.judicial and not c.judicial_process:
        E(1, "Decisão judicial", "Aposentadoria por decisão judicial: informe o nº do processo judicial.", "II-7")
    if mod in INVALIDITY or c.modality == Modality.INCAPACIDADE:
        if not c.invalidity_cause:
            E(1, "Causa da invalidez", "Causa da invalidez/incapacidade permanente não informada.", "II-7")
        if not c.cid:
            E(1, "CID", "CID da doença incapacitante não informado.", "II-7")
        if not c.medical_report_date:
            E(1, "Laudo médico", "Data do laudo médico pericial não informada.", "II-8")
    if c.validity_date and p.birth_date and _years(p.birth_date, c.validity_date) >= 75 and mod not in ("04", "05"):
        A(1, "Data de validade", "Servidor com 75 anos ou mais na data de validade (idade da compulsória).", "II-9")

    # ---------------------------------------------------------------- Passo 2 — Tempo de contribuição (II-8 a II-12)
    pers = periods(c)
    if link is None or not any(r["origem"] for r in pers):
        E(2, "Tempo de serviço", "É exigido ao menos um período com natureza 'RPPS Órgão de Origem' (o vínculo).", "II-8")
    ordered = sorted(pers, key=lambda r: r["inicio"])
    for a, b in zip(ordered, ordered[1:]):
        if b["inicio"] <= a["fim"]:
            E(2, "Tempo de serviço", f"Períodos concomitantes: {a['descricao'] or 'período'} ({_br(a['inicio'])} a "
              f"{_br(a['fim'])}) e {b['descricao'] or 'período'} ({_br(b['inicio'])} a {_br(b['fim'])}). O FATIMA não aceita "
              "tempos superpostos (salvo as exceções do manual).", "II-9")
    if c.validity_date:
        for r in pers:
            if r["fim"] > c.validity_date.isoformat():
                A(2, "Tempo de serviço", f"Período que termina depois da data de validade ({_br(r['fim'])}): não é "
                  "computado na análise do TCE.", "II-9")
    for f in c.ficto_ferias:
        d = del260._parse_date(f.get("competencia"))
        if d and d >= EC20:
            A(2, "Tempo ficto de férias", f"Aquisição em {d:%d/%m/%Y}, depois de 16/12/1998: os dias serão "
              "desconsiderados (EC 20/1998).", "II-11")
    for f in c.ficto_licencas:
        d = del260._parse_date(f.get("fim"))
        if d and d >= EC20:
            A(2, "Tempo ficto de licença", f"Período aquisitivo terminado em {d:%d/%m/%Y}, depois de 16/12/1998: "
              "desconsiderado (EC 20/1998).", "II-12")
    averb = Averbacao.objects.filter(person=p).count()

    # ---------------------------------------------------------------- Passo 3 — Última remuneração (II-12 a II-14)
    remu = list(c.parcels.filter(kind="REMUNERACAO").order_by("created_at", "id"))
    if not x.get("ultima_remuneracao_competencia"):
        E(3, "Mês e ano", "Informe o mês/ano da última remuneração antes da inativação.", "II-13")
    if not remu:
        E(3, "Parcelas", "Discrimine as parcelas da última remuneração em atividade.", "II-13")
    for r in remu:
        if not r.legal_basis and not r.in_reference:
            A(3, r.name, "Parcela que NÃO vai para a aposentadoria e sem fundamentação nos documentos: precisa de análise "
              "jurídica (por que não integra a remuneração de referência) antes de preencher o FATIMA.", "II-13")
        elif not r.legal_basis:
            E(3, r.name, "Fundamentação legal da parcela não informada (obrigatória).", "II-13")
        if not r.correlation:
            E(3, r.name, "Verba de correlação não informada (obrigatória).", "II-13")
        if len(r.name) > 20:
            A(3, r.name, "Nome da parcela com mais de 20 caracteres: será cortado no arquivo.", "II-13")
    if remu and not any(r.in_reference for r in remu):
        A(3, "Parcelas", "Nenhuma parcela marcada como integrante da remuneração de referência.", "II-13")

    # ---------------------------------------------------------------- Passo 4 — Salários de contribuição (II-14/15)
    sal_count = ContributionSalary.objects.filter(person=p, competence__gte=date(1994, 7, 1)).count()
    if _payroll_average(c):
        if _media(c) is None:
            E(4, "Média", "Média dos salários de contribuição não informada (obrigatória quando os proventos são "
              "calculados pela média).", "II-14")
        if not sal_count:
            A(4, "Salários de contribuição", "Salários mês a mês não informados (facultativos no FATIMA, mas o "
              "SalContr.txt e a conferência da média dependem deles).", "II-14")
        elif c.validity_date:
            after = ContributionSalary.objects.filter(person=p, competence__gte=c.validity_date.replace(day=1)).count()
            if after:
                A(4, "Salários de contribuição", f"{after} competência(s) a partir da data de validade.", "II-14")

    # ---------------------------------------------------------------- Passo 5 — Proventos (II-15 a II-17)
    prov = list(c.parcels.filter(kind="PROVENTO").order_by("created_at", "id"))
    if not prov:
        E(5, "Parcelas", "Discrimine as parcelas do ato de fixação dos proventos.", "II-15")
    for r in prov:
        if not r.legal_basis:
            E(5, r.name, "Fundamentação legal da parcela não informada (obrigatória).", "II-16")
        if not r.correlation:
            E(5, r.name, "Verba de correlação não informada (obrigatória).", "II-16")
    total = sum((r.amount for r in prov), Decimal("0"))
    if c.integralidade and len(prov) == 1 and del260.SINGLE_PARCEL.search(del260._plain(prov[0].name)):
        E(5, "Parcelas", "Proventos por INTEGRALIDADE: discrimine as parcelas (as da última remuneração que integram a "
          "remuneração de referência) — a Parcela Única (MÉDIA) é só para proventos pela média.", "II-16")
    if prov and _payroll_average(c) and not any("MEDIA" in del260._plain(r.name) for r in prov):
        A(5, "Parcelas", "Proventos pela média: o manual pede a parcela única com o nome 'Parcela Única (MÉDIA)'.", "II-16")
    if prov and c.total and total != c.total:
        A(5, "Valor total", f"Soma das parcelas (R$ {total:.2f}) diferente do valor do benefício (R$ {c.total:.2f}).", "II-16")
    media = _media(c)
    if prov and media and _payroll_average(c) and total > media:
        A(5, "Valor total", f"Proventos (R$ {total:.2f}) acima da média (R$ {media:.2f}): justifique (ex.: piso do "
          "salário mínimo).", "II-16")

    # ---------------------------------------------------------------- Passo 6 — Atos (II-6/II-7)
    if not c.act_number:
        E(6, "Nº do ato", "Número do ato concessório não informado.", "II-6")
    if not c.act_date:
        E(6, "Data de emissão", "Data de emissão do ato não informada.", "II-7")
    if not c.publication_date:
        E(6, "Data de publicação", "Data de publicação do ato não informada.", "II-7")
    if not c.publication_media:
        E(6, "Meio de publicação", "Nome e edição do jornal/meio eletrônico da publicação não informados.", "II-7")
    if not c.act_nature:
        E(6, "Natureza do ato", "Natureza do ato (Portaria, Decreto, Resolução ou Outros) não informada.", "II-7")
    if c.act_date and c.publication_date and c.publication_date < c.act_date:
        E(6, "Data de publicação", "A publicação é anterior à emissão do ato.", "II-7")
    if c.request_date and c.act_date and c.act_date < c.request_date:
        A(6, "Data de emissão", "O ato foi emitido antes do requerimento.", "II-6")

    # ---------------------------------------------------------------- Passo 7 — Acumulação (II-17/18)
    hint = _accumulation_hint(c)
    pg = f" (p. {hint['pagina']} do processo)" if hint.get("pagina") else ""
    if hint.get("acumula") and not c.acumulacoes:
        E(7, "Acumulação", ("Marcado 'não há acumulação', mas a declaração do servidor" if x.get("sem_acumulacao")
                            else "A declaração do servidor") + f"{pg} informa que ele ACUMULA cargo/emprego/proventos: "
          "cadastre a acumulação (órgão, matrícula, ente e cargo).", "II-17")
    elif not c.acumulacoes and not x.get("sem_acumulacao"):
        E(7, "Acumulação", "Informe as acumulações ou marque 'Não há acumulação a ser cadastrada'.", "II-17")
    elif c.acumulacoes and hint.get("pagina") and not hint.get("acumula"):
        A(7, "Acumulação", f"Há acumulação cadastrada, mas a declaração do servidor{pg} diz que ele não acumula: confira.", "II-17")
    for a in c.acumulacoes:
        for k, label, n in (("orgao", "Órgão", 50), ("matricula", "Matrícula", 10), ("municipio", "Ente federativo", 30),
                            ("cargo", "Cargo", 50)):
            v = str(a.get(k) or "")
            if not v:
                E(7, label, f"Acumulação sem {label.lower()} (obrigatório).", "II-17")
            elif len(v) > n:
                A(7, label, f"{label} com mais de {n} caracteres: abrevie.", "II-17")

    # ---------------------------------------------------------------- Passo 8 — Magistério (II-10 e II-20)
    professor = c.modality == Modality.PROFESSOR or mod == "02" and "MAGIST" in del260._plain(c.legal_basis)
    if professor and not any(r["magisterio"] for r in pers):
        E(8, "Funções de magistério", "Aposentadoria de professor sem períodos de magistério discriminados.", "II-10")

    # ---------------------------------------------------------------- Passo 9 — Documentos digitalizados (II-18 a II-21)
    files, rtypes = _reading_docs(c)
    ptypes = set(Document.objects.filter(person=p).values_list("doc_type", flat=True))
    docs = []

    def doc(code, title, need, have, page, cond=True):
        if not cond:
            return
        mark = DOC_MARK.get(code, ("OUTRO", ""))
        docs.append({"codigo": code, "titulo": title, "situacao": "ok" if have else ("faltando" if need else "opcional"),
                     "tipo": mark[0], "uso": mark[1]})
        if not have and need:
            E(9, f"{code} — {title}", "Documento não localizado nos processos lidos nem na pasta do servidor.", page)

    doc("II.01", "Ato de concessão e de fixação dos proventos", True, "ATO" in rtypes or "ATO" in ptypes, "II-19")
    doc("II.02", "Publicação do(s) ato(s)", True, "PUBLICACAO" in rtypes, "II-19")
    doc("II.03", "Requerimento de inativação", True, "REQUERIMENTO" in rtypes, "II-19", cond=mod in VOLUNTARY)
    doc("II.3", "Certidão de tempo de serviço/contribuição do RPPS de origem", True, "CTC" in rtypes or "CTC" in ptypes, "II-19")
    doc("II.04.1", "Certidões das averbações (INSS / outros RPPS)", True, "CTC" in rtypes or "CTC" in ptypes, "II-19",
        cond=averb > 0)
    doc("II.05", "Laudo médico", True, "LAUDO_MEDICO" in rtypes or "LAUDO" in ptypes, "II-19",
        cond=mod in INVALIDITY or c.modality == Modality.INCAPACIDADE)
    doc("II.06", "Identidade e CPF", True, "RG_CPF" in rtypes or {"IDENTIDADE", "CPF"} & ptypes, "II-19")
    doc("II.07", "Declaração de acumulação (ou não)", True, "DECLARACAO_ACUMULACAO" in rtypes or "DECL_ACUMUL" in ptypes, "II-20")
    doc("II.08", "Contracheque do mês anterior à inativação", True, "CONTRACHEQUE_ATIVIDADE" in rtypes, "II-20")
    doc("II.09", "Primeiro contracheque após a aposentadoria (proventos)", True, "CONTRACHEQUE" in rtypes, "II-20")
    doc("II.10", "Demonstrativo do cálculo da média", True,
        bool(rtypes & {"HISTORICO_CONTRIBUICOES", "FICHA_FINANCEIRA", "MEMORIA_CALCULO"}), "II-20", cond=_payroll_average(c))
    doc("II.11", "Memória de cálculo dos proventos", True, "MEMORIA_CALCULO" in rtypes, "II-20")
    doc("II.14", "Histórico da vida funcional", True, "HISTORICO_FUNCIONAL" in rtypes or "FICHA_FUNC" in ptypes, "II-20")
    doc("II.15", "Declaração de efetivo exercício de magistério", True, "DECLARACAO_REGENCIA" in rtypes, "II-20",
        cond=professor)
    if c.judicial:
        doc("II", "Decisão judicial da aposentadoria", True, False, "II-18")
    extra_parcels = [r for r in prov if not re.search(r"VENCIMENTO|MEDIA|UNICA|SALARIO|PROVENTO", del260._plain(r.name))]
    if extra_parcels:
        A(9, "II.12 / II.13", "Há vantagens pessoais nos proventos: anexe o demonstrativo de cálculo e o ato de "
          "concessão de cada uma (" + ", ".join(r.name for r in extra_parcels[:4]) + ").", "II-20")

    # ---------------------------------------------------------------- Passo 10 — Análise da concessão (FATIMA, passo 8)
    an = analysis(c)
    if c.kind == "APOSENTADORIA" and an["regra"] is None and not an["linhas"]:
        A(10, "Regra", an["avisos"][0] if an["avisos"] else "Regra da análise não identificada.", "II-21")
    for ln in an["linhas"]:
        if ln["situacao"] == "Não atendido":
            A(10, ln["requisito"], f"Não atendido na data de apuração: exigido {ln['exigido']}, remessa {ln['remessa']}.", "II-21")

    # ---------------------------------------------------------------- resultado
    passos = []
    for i, title in enumerate(STEPS, start=1):
        cs = crit[i] if i < 11 else []
        status = "erro" if any(k["nivel"] == "erro" for k in cs) else "alerta" if cs else "ok"
        passos.append({"numero": i, "titulo": title, "status": status, "criticas": cs})
    allc = [dict(k, passo=i) for i in range(1, 11) for k in crit[i]]
    passos[-1]["criticas"] = allc
    passos[-1]["status"] = "erro" if any(k["nivel"] == "erro" for k in allc) else "alerta" if allc else "ok"
    return {
        "passos": passos, "erros": sum(1 for k in allc if k["nivel"] == "erro"),
        "alertas": sum(1 for k in allc if k["nivel"] == "alerta"),
        "modalidade": mod, "modalidade_nome": del260.MODALITIES.get(mod, ""), "media_pela_media": _payroll_average(c),
        "periodos": pers, "averbacoes": averb, "salarios": sal_count, "documentos": docs, "arquivos_processo": files,
        "editavel": c.analysis.get("origem") == "PROCESSO_DIGITALIZADO",
        "leitura": _reading_job(c), "acumulacao_lida": _accumulation_hint(c),
        "dados": _data(c), "analise": an,
    }


def _br(iso: str) -> str:
    y, m, d = iso[:10].split("-")
    return f"{d}/{m}/{y}"


def _iso(d):
    return d.isoformat() if d else ""


def _data(c) -> dict:
    p, link, x = c.person, c.link, _extra(c)
    return {
        "nome": p.name, "cpf": p.cpf, "sexo": p.get_sex_display() if p.sex else "", "nascimento": _iso(p.birth_date),
        "orgao": link.organ.name if link else "", "matricula": link.registration if link else "",
        "cargo": link.position.name if link else "", "carreira": link.class_level if link else "",
        "ingresso": _iso(link.position_start) if link else "", "forma_admissao": link.admission_form if link else None,
        "processo": c.process.external_number or c.process.code,
        "fundamentacao": c.legal_basis, "legislacao_local": c.local_legal_basis, "modalidade_tce": c.tce_modality,
        "requerimento": _iso(c.request_date), "validade": _iso(c.validity_date), "validade_classe": c.validity_class,
        "validade_fundamento": c.validity_legal_basis, "validade_outros": c.calculation.get("validade_outros", ""),
        "judicial": c.judicial, "processo_judicial": c.judicial_process, "causa_invalidez": c.invalidity_cause,
        "cid": c.cid, "laudo": _iso(c.medical_report_date), "integralidade": c.integralidade, "paridade": c.paridade,
        "ato_numero": c.act_number, "ato_data": _iso(c.act_date), "ato_natureza": c.act_nature,
        "publicacao": _iso(c.publication_date), "publicacao_meio": c.publication_media,
        "media": str(_media(c) or ""), "total": str(c.total or ""),
        "ultima_remuneracao_competencia": x.get("ultima_remuneracao_competencia", ""),
        "sem_acumulacao": bool(x.get("sem_acumulacao")), "cargo_alterado": bool(x.get("cargo_alterado")),
        "ultimo_cargo": x.get("ultimo_cargo", ""), "ultimo_cargo_ingresso": x.get("ultimo_cargo_ingresso", ""),
        "enquadramento_fundamento": x.get("enquadramento_fundamento", ""),
        "mesma_escolaridade": x.get("mesma_escolaridade", True),
        "proventos": [{"nome": r.name, "valor": str(r.amount), "fundamentacao": r.legal_basis, "correlacao": r.correlation,
                       "percentual": str(r.percent or ""), "fator": str(r.proportionality or "")}
                      for r in c.parcels.filter(kind="PROVENTO").order_by("created_at", "id")],
        "remuneracao": [{"nome": r.name, "valor": str(r.amount), "fundamentacao": r.legal_basis, "correlacao": r.correlation}
                        for r in c.parcels.filter(kind="REMUNERACAO").order_by("created_at", "id")],
        "acumulacoes": c.acumulacoes,
    }


# ------------------------------------------------------------------ gravação por passo
# campos da CONCESSÃO só mudam por aqui quando ela veio de processo digitalizado (as concedidas pelo SIST tiveram os
# dados fixados na assinatura). Os dados próprios da Deliberação (extra, modalidade, acumulação) mudam sempre.
CONCESSION_FIELDS = {
    "fundamentacao": ("legal_basis", "text", 255), "legislacao_local": ("local_legal_basis", "text", 255),
    "requerimento": ("request_date", "date", 0), "validade": ("validity_date", "date", 0),
    "validade_classe": ("validity_class", "int", 0), "validade_fundamento": ("validity_legal_basis", "text", 255),
    "judicial": ("judicial", "bool", 0), "processo_judicial": ("judicial_process", "text", 40),
    "causa_invalidez": ("invalidity_cause", "int", 0), "cid": ("cid", "text", 10), "laudo": ("medical_report_date", "date", 0),
    "ato_numero": ("act_number", "text", 30), "ato_data": ("act_date", "date", 0), "ato_natureza": ("act_nature", "text", 10),
    "publicacao": ("publication_date", "date", 0), "publicacao_meio": ("publication_media", "text", 150),
    "integralidade": ("integralidade", "bool", 0), "paridade": ("paridade", "bool", 0),
}
LINK_FIELDS = {"carreira": ("class_level", "text", 50), "ingresso": ("position_start", "date", 0),
               "forma_admissao": ("admission_form", "int", 0)}
EXTRA_FIELDS = {"ultima_remuneracao_competencia": 7, "sem_acumulacao": 0, "cargo_alterado": 0, "ultimo_cargo": 50,
                "ultimo_cargo_ingresso": 10, "enquadramento_fundamento": 255, "mesma_escolaridade": 0, "media": 20,
                "regra_analise": 40}


def _conv(kind, v, n):
    if kind == "bool":
        return bool(v) and v not in ("false", "0", "nao")
    if v in (None, ""):
        return None if kind in ("date", "int") else ""
    if kind == "date":
        try:
            return date.fromisoformat(str(v)[:10])
        except ValueError:
            raise BusinessRuleError(f"Data inválida: {v}")
    if kind == "int":
        return int(v)
    return str(v).strip()[:n]


def save_step(c, user, data: dict) -> list[str]:
    from apps.audit.services import log_event

    changed, old, new = [], {}, {}
    editable = c.analysis.get("origem") == "PROCESSO_DIGITALIZADO"
    for key, (attr, kind, n) in CONCESSION_FIELDS.items():
        if key in data:
            if not editable:
                raise BusinessRuleError("Esta concessão foi feita no SIST: os dados do ato foram fixados na assinatura "
                                        "e não mudam por aqui.")
            v = _conv(kind, data[key], n)
            if getattr(c, attr) != v:
                old[key], new[key] = str(getattr(c, attr) or ""), str(v or "")
                setattr(c, attr, v)
                changed.append(attr)
    if "validade_outros" in data:
        c.calculation = {**c.calculation, "validade_outros": str(data["validade_outros"] or "")[:100]}
        changed.append("calculation")
    if "modalidade_tce" in data:
        m = str(data["modalidade_tce"] or "")
        if m and m not in del260.MODALITIES:
            raise BusinessRuleError("Modalidade inválida (01 a 09).")
        if m != c.tce_modality:
            old["modalidade_tce"], new["modalidade_tce"] = c.tce_modality, m
            c.tce_modality = m
            changed.append("tce_modality")
    extra = dict(_extra(c))
    for key, n in EXTRA_FIELDS.items():
        if key in data:
            v = bool(data[key]) if n == 0 else str(data[key] or "").strip()[:n]
            if key == "media" and v:
                try:
                    v = str(Decimal(v.replace(".", "").replace(",", ".") if "," in v else v).quantize(Decimal("0.01")))
                except InvalidOperation:
                    raise BusinessRuleError("Média inválida.")
            if extra.get(key) != v:
                old[key], new[key] = str(extra.get(key, "")), str(v)
                extra[key] = v
    if extra != _extra(c):
        c.del260_extra = extra
        changed.append("del260_extra")
    if "acumulacoes" in data:
        rows = [{k: str(r.get(k) or "").strip()[:60] for k in ("orgao", "matricula", "municipio", "cargo")}
                for r in data["acumulacoes"] or [] if isinstance(r, dict) and any(r.values())][:50]
        if rows != c.acumulacoes:
            old["acumulacoes"], new["acumulacoes"] = c.acumulacoes, rows
            c.acumulacoes = rows
            changed.append("acumulacoes")
    if changed:
        c.save(update_fields=sorted(set(changed)) + ["updated_at"])
    if c.link_id and any(k in data for k in LINK_FIELDS):
        link = c.link
        lchanged = []
        for key, (attr, kind, n) in LINK_FIELDS.items():
            if key in data:
                v = _conv(kind, data[key], n)
                if v is not None and getattr(link, attr) != v:
                    old[key], new[key] = str(getattr(link, attr) or ""), str(v)
                    setattr(link, attr, v)
                    lchanged.append(attr)
        if lchanged:
            link.save(update_fields=lchanged + ["updated_at"])
            changed += lchanged
    if "proventos" in data:
        set_parcels(c, user, data["proventos"], "PROVENTO")
        changed.append("proventos")
    if old or new:
        log_event("UPDATE", module="concessao.tce", obj=c, object_repr=f"Deliberação 260 — {c.process.code}",
                  old=old, new=new)
    return changed


def set_parcels(c, user, rows: list, kind: str) -> int:
    """Parcelas dos proventos (Passo 5). Só em concessão de processo digitalizado (as do SIST vêm do cálculo)."""
    from .models import Parcel

    if c.analysis.get("origem") != "PROCESSO_DIGITALIZADO" and c.parcels.filter(kind=kind).exists():
        raise BusinessRuleError("Os proventos desta concessão foram fixados no cálculo do SIST.")
    clean = []
    for r in rows or []:
        name = str(r.get("nome") or "").strip()[:60]
        raw = str(r.get("valor") or "").strip()
        try:
            amount = Decimal(raw.replace(".", "").replace(",", ".") if "," in raw else raw).quantize(Decimal("0.01"))
            pct = Decimal(str(r.get("percentual")).replace(",", ".")) if r.get("percentual") not in (None, "") else None
            fator = Decimal(str(r.get("fator")).replace(",", ".")) if r.get("fator") not in (None, "") else None
        except (InvalidOperation, ValueError):
            raise BusinessRuleError(f"Número inválido na parcela {name or '(sem nome)'}.")
        if not name or amount <= 0:
            raise BusinessRuleError("Cada parcela precisa de nome e valor maior que zero.")
        clean.append(dict(name=name, legal_basis=str(r.get("fundamentacao") or "").strip()[:100],
                          correlation=str(r.get("correlacao") or "").strip()[:40], amount=amount, percent=pct,
                          proportionality=fator))
    c.parcels.filter(kind=kind).delete()
    for r in clean:
        Parcel.objects.create(institution=c.institution, concession=c, kind=kind, in_reference=True, **r)
    return len(clean)
