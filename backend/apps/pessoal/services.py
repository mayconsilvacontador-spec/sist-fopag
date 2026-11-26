"""
Cálculo da folha de ativos (por órgão e competência).

Para cada vínculo ativo do órgão no mês:
  1. dias trabalhados (mês comercial de 30 dias): admissão/desligamento no mês e licença SEM vencimento
     (histórico funcional) reduzem os dias;
  2. VENCIMENTO = tabela de vencimentos do cargo/nível vigente (ou "vencimento base" do vínculo), proporcional aos dias;
  3. ADICIONAL POR TEMPO = % do vencimento a cada N anos no ente (com limite) — regra cadastrada na rubrica;
  4. LANÇAMENTOS do vínculo (valor fixo ou % do vencimento), com parcelas;
  5. FALTAS do histórico funcional (iniciadas no mês) = dias × vencimento ÷ 30;
  6. CONTRIBUIÇÃO PREVIDENCIÁRIA conforme o TIPO DE VÍNCULO (`social_security`):
     - efetivo/estável estatutário → RPPS = alíquota do segurado × proventos que incidem (com previdência
       complementar: até o teto do RGPS); a PATRONAL (arrecadacao.aliquota_patronal) é informada, não descontada;
     - comissionado (só cargo em comissão) ou celetista → INSS (RGPS), tabela progressiva `inss.tabela` sobre os
       mesmos proventos (marcados "incide contribuição"), até o teto; a patronal do INSS é do ente, fora do RPPS;
     - estagiário (Lei 11.788/2008) → sem contribuição;
  7. IRRF pela tabela vigente (deduções: contribuição, dependentes para IR) — mesma rotina da folha de benefícios.

13º, FÉRIAS E RESCISÃO (base = REMUNERAÇÃO INTEGRAL do mês: rubricas marcadas "entra na base do 13º e das férias",
sem proporção de dias — `integral_remuneration`):
  - 1/3 DE FÉRIAS na folha mensal, pelas FÉRIAS do histórico funcional que começam no mês (ou no mês seguinte, se o
    parâmetro ativos.ferias_pagamento = MES_ANTERIOR): remuneração ÷ 3 × dias ÷ 30. Por padrão não incide RPPS
    (STF, Tema 163) e incide IRRF — ajustável na rubrica;
  - folha de ADIANTAMENTO DO 13º (`RunKind.ADIANTAMENTO_13`): % da remuneração × avos previstos no ano ÷ 12, sem
    descontos;
  - folha do 13º SALÁRIO (`RunKind.DECIMO`): remuneração × avos ÷ 12 (mês com 15 dias ou mais de exercício, sem contar
    licença sem vencimento), menos o adiantamento pago (folhas FECHADAS do ano); contribuição e IRRF sobre o 13º inteiro,
    em separado (tributação exclusiva, sem desconto simplificado). Estagiário não tem 13º nem 1/3 (Lei 11.788/2008);
  - RESCISÃO (vínculo com fim no mês: exoneração, demissão, aposentadoria, falecimento) na folha mensal: dias
    trabalhados + 13º proporcional (− adiantamento) + FÉRIAS NÃO GOZADAS indenizadas (+1/3): períodos aquisitivos
    completos menos os dias de férias do histórico (no máximo 2 períodos vencidos) e 1/12 por mês do período em curso.
    Indenização: sem RPPS e sem IRRF (Súmula 386 do STJ). Sempre gera aviso para conferir o saldo de férias.
"""
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.folha.engine import month_bounds, paid_days, prorate
from apps.folha.tax import INSS_PARAM, ZERO, IrTable, compute_ir, inss_contribution, q, rate_on

from .models import (
    EDITABLE, ActiveEntry, ActivePayslip, ActivePayslipItem, ActiveRubric, ActiveRun, PercentBase, Rounding, RubricCalc,
    RubricKind, RunKind, RunStatus, SalaryScale,
)

MODULE = "ativos.folha"
DEFAULT_RUBRICS = [  # sugestão inicial — cada órgão ajusta ao seu estatuto
    ("1001", "VENCIMENTO", "PROVENTO", "VENCIMENTO", True, True, {}),
    ("1002", "ADICIONAL POR TEMPO DE SERVIÇO", "PROVENTO", "ADICIONAL_TEMPO", True, True,
     {"percent": "5", "period_years": 3, "max_percent": "60",
      "legal_basis": "Sugestão: triênio de 5% (conferir o estatuto do órgão)"}),
    ("1010", "GRATIFICAÇÃO", "PROVENTO", "LANCAMENTO", True, True, {}),
    ("1011", "FUNÇÃO GRATIFICADA", "PROVENTO", "LANCAMENTO", False, True, {}),
    ("1012", "HORAS EXTRAS", "PROVENTO", "LANCAMENTO", False, True, {}),
    ("1013", "INSALUBRIDADE", "PROVENTO", "LANCAMENTO", True, True, {}),
    ("1014", "AUXÍLIO-ALIMENTAÇÃO (indenizatório)", "PROVENTO", "LANCAMENTO", False, False, {}),
    ("2001", "CONTRIBUIÇÃO AO RPPS", "DESCONTO", "CONTRIB_RPPS", False, False, {}),
    ("2002", "IRRF", "DESCONTO", "IRRF", False, False, {}),
    ("2004", "CONTRIBUIÇÃO AO INSS (RGPS)", "DESCONTO", "CONTRIB_INSS", False, False, {}),
    ("1020", "13º SALÁRIO", "PROVENTO", "DECIMO_TERCEIRO", False, False, {}),
    ("1021", "1/3 DE FÉRIAS", "PROVENTO", "TERCO_FERIAS", False, True, {}),
    ("1022", "FÉRIAS INDENIZADAS + 1/3", "PROVENTO", "FERIAS_INDENIZADAS", False, False, {}),
    ("2005", "CONTRIBUIÇÃO PREVIDENCIÁRIA S/ 13º", "DESCONTO", "CONTRIB_13", False, False, {}),
    ("2006", "IRRF S/ 13º", "DESCONTO", "IRRF_13", False, False, {}),
    ("2007", "ADIANTAMENTO DO 13º", "DESCONTO", "ADIANTAMENTO_13", False, False, {}),
    ("2003", "FALTAS", "DESCONTO", "FALTAS", True, True, {}),
    ("2010", "CONSIGNAÇÃO", "DESCONTO", "LANCAMENTO", False, False, {}),
    ("2011", "PENSÃO ALIMENTÍCIA", "DESCONTO", "LANCAMENTO", False, False, {}),
    ("2012", "DESCONTOS DIVERSOS", "DESCONTO", "LANCAMENTO", False, False, {}),
]


def _justify(text: str):
    if not text or len(text.strip()) < 10:
        raise BusinessRuleError("Informe uma justificativa com pelo menos 10 caracteres.")


def ensure_default_rubrics(institution) -> int:
    if ActiveRubric.objects.filter(institution=institution).exists():
        return 0
    for code, name, kind, calc, rpps, ir, extra in DEFAULT_RUBRICS:
        ActiveRubric.objects.create(institution=institution, code=code, name=name, kind=kind, calc=calc,
                                    inc_rpps=rpps if kind == "PROVENTO" or calc == "FALTAS" else False, inc_ir=ir,
                                    inc_13=kind == "PROVENTO" and rpps, **extra)
    return len(DEFAULT_RUBRICS)


def ensure_calc_rubric(institution, calc) -> ActiveRubric | None:
    """Órgãos criados antes de uma rubrica calculada nova (INSS, 13º, férias): cria a sugestão (código padrão ou o
    próximo livre). Rubrica existente mas inativada pelo órgão = None (o cálculo correspondente não é feito)."""
    r = ActiveRubric.objects.filter(institution=institution, calc=calc).order_by("-active").first()
    if r:
        return r if r.active else None
    code, name, kind, _, rpps, ir, _ = next(x for x in DEFAULT_RUBRICS if x[3] == calc)
    n = int(code)
    while ActiveRubric.objects.filter(institution=institution, code=str(n)).exists():
        n += 1
    r = ActiveRubric.objects.create(institution=institution, code=str(n), name=name, kind=kind, calc=calc,
                                    inc_rpps=rpps if kind == "PROVENTO" else False, inc_ir=ir)
    log_event("CREATE", module="ativos.rubricas", obj=r, object_repr=f"Rubrica {r.code} — {r.name} (automática)")
    return r


def ensure_inss_rubric(institution) -> ActiveRubric | None:
    return ensure_calc_rubric(institution, RubricCalc.CONTRIB_INSS)


NEW_CALCS = (RubricCalc.CONTRIB_INSS, RubricCalc.DECIMO_TERCEIRO, RubricCalc.ADIANTAMENTO_13, RubricCalc.CONTRIB_13,
             RubricCalc.IRRF_13, RubricCalc.TERCO_FERIAS, RubricCalc.FERIAS_INDENIZADAS)


def ensure_calc_rubrics(institution):
    """Rubricas calculadas acrescentadas depois da carga inicial (INSS, 13º, férias) para órgãos já existentes."""
    have = set(ActiveRubric.objects.filter(institution=institution, calc__in=NEW_CALCS).values_list("calc", flat=True))
    for calc in NEW_CALCS:
        if calc not in have:
            ensure_calc_rubric(institution, calc)


def social_security(link) -> str:
    """Regime de previdência do vínculo na Folha de Ativos: RPPS | INSS | NENHUM (estagiário)."""
    from apps.employment.models import LinkType, Regime

    if link.link_type == LinkType.ESTAGIARIO:
        return "NENHUM"
    if link.link_type == LinkType.COMISSIONADO or link.regime == Regime.CELETISTA:
        return "INSS"
    return "RPPS"


DISCOUNT_CALCS = {RubricCalc.CONTRIB_RPPS, RubricCalc.CONTRIB_INSS, RubricCalc.IRRF, RubricCalc.FALTAS,
                  RubricCalc.ADIANTAMENTO_13, RubricCalc.CONTRIB_13, RubricCalc.IRRF_13}
EARNING_CALCS = {RubricCalc.VENCIMENTO, RubricCalc.ADICIONAL_TEMPO, RubricCalc.DECIMO_TERCEIRO,
                 RubricCalc.TERCO_FERIAS, RubricCalc.FERIAS_INDENIZADAS}
SEPARATE_CALCS = {RubricCalc.DECIMO_TERCEIRO, RubricCalc.ADIANTAMENTO_13, RubricCalc.CONTRIB_13, RubricCalc.IRRF_13}


def validate_rubric(r: ActiveRubric):
    if r.calc in DISCOUNT_CALCS and r.kind != RubricKind.DESCONTO:
        raise BusinessRuleError("Contribuição, IRRF, faltas e o desconto do adiantamento do 13º são rubricas de desconto.")
    if r.calc in EARNING_CALCS and r.kind != RubricKind.PROVENTO:
        raise BusinessRuleError("Vencimento, adicional por tempo, 13º e férias são rubricas de provento.")
    if r.calc in SEPARATE_CALCS:  # 13º: tributado em separado, fora das bases do mês
        r.inc_rpps = r.inc_ir = r.inc_13 = False
    if r.calc in (RubricCalc.TERCO_FERIAS, RubricCalc.FERIAS_INDENIZADAS):
        r.inc_13 = False
    if r.calc == RubricCalc.ADICIONAL_TEMPO and not (r.percent and r.period_years):
        raise BusinessRuleError("Adicional por tempo exige o percentual e o período (anos).")
    if r.calc != RubricCalc.LANCAMENTO and r.active:
        dup = ActiveRubric.objects.filter(institution=r.institution, calc=r.calc, active=True).exclude(pk=r.pk)
        if r.calc != RubricCalc.ADICIONAL_TEMPO and dup.exists():
            raise BusinessRuleError(f"Já existe rubrica ativa com o cálculo '{r.get_calc_display()}' ({dup.first().code}).")


def validate_entry(e: ActiveEntry):
    if e.rubric.calc != RubricCalc.LANCAMENTO:
        raise BusinessRuleError(f"A rubrica {e.rubric.code} é calculada automaticamente e não aceita lançamentos.")
    if (e.amount is None) == (e.percent is None):
        raise BusinessRuleError("Informe o valor OU o percentual do vencimento.")
    if (e.amount is not None and e.amount <= 0) or (e.percent is not None and not 0 < e.percent <= 300):
        raise BusinessRuleError("Valor ou percentual inválido.")
    e.start = e.start.replace(day=1)
    if e.end:
        e.end = e.end.replace(day=1)
        if e.end < e.start:
            raise BusinessRuleError("A competência final não pode ser anterior à inicial.")


# ================================================================== cálculo
def scale_for(link, on: date) -> tuple[Decimal | None, str]:
    qs = (SalaryScale.objects.filter(institution=link.institution, position=link.position, valid_from__lte=on)
          .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=on)))
    level = (link.class_level or "").strip()
    row = (qs.filter(level__iexact=level).order_by("-valid_from").first() if level else None) or \
        qs.filter(level="").order_by("-valid_from").first()
    if row:
        return row.amount, f"tabela {row.position.name}{' ' + row.level if row.level else ''} desde {row.valid_from:%m/%Y}"
    if link.base_salary:
        return link.base_salary, "vencimento base do vínculo"
    return None, ""


def _overlap(a0, a1, b0, b1) -> int:
    lo, hi = max(a0, b0), min(a1 or b1, b1)
    return max(0, (hi - lo).days + 1)


def _round(rubric, value) -> Decimal:
    """Centavos como no sistema de origem: arredondar (padrão) ou truncar (muitos sistemas truncam os descontos)."""
    if rubric is not None and rubric.rounding == Rounding.TRUNCAR:
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return q(value)


class _Slip:
    def __init__(self, link):
        self.link, self.items, self.warnings, self.memory = link, [], [], {}

    def add(self, rubric, amount, reference="", entry=None):
        amount = _round(rubric, amount)
        if amount > 0:
            self.items.append((rubric, amount, reference, entry))

    def total(self, kind, attr=None):
        return sum((a for r, a, _, _ in self.items if r.kind == kind and (attr is None or getattr(r, attr))), ZERO)


def _links(run):
    from apps.employment.models import EmploymentLink

    m0, m1 = month_bounds(run.year, run.month)
    return (EmploymentLink.objects.filter(institution=run.institution, organ=run.organ, position_start__lte=m1)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=m0)).filter(Q(status="ATIVO") | Q(end_date__gte=m0))
            .select_related("person", "position").order_by("person__name"))


def calculate_link(run, link, rubrics: dict, ctx: dict) -> _Slip:
    from apps.employment.models import EventType
    from apps.people.models import Dependency

    m0, m1 = ctx["m0"], ctx["m1"]
    s = _Slip(link)
    start = max(link.position_start, link.ente_start)
    days = paid_days(start, link.end_date, m0, m1)
    unpaid = 0
    for ev in link.events.filter(event_type__in=[EventType.LICENCA, EventType.AFASTAMENTO, EventType.SUSPENSAO],
                                 with_pay=False, start_date__lte=m1).filter(Q(end_date__isnull=True) | Q(end_date__gte=m0)):
        unpaid += _overlap(ev.start_date, ev.end_date, m0, m1)
    days = max(0, days - min(unpaid, 30))
    s.memory["dias"] = {"trabalhados": days, "licenca_sem_vencimento": unpaid}
    base, origin = scale_for(link, m0)
    if base is None:
        s.warnings.append("Cargo/nível sem valor na tabela de vencimentos e sem vencimento base no vínculo.")
        base = ZERO
    venc = prorate(base, days)
    s.memory["vencimento"] = {"integral": str(base), "origem": origin, "proporcional": str(venc)}
    if (r := rubrics.get(RubricCalc.VENCIMENTO)):
        s.add(r, venc, f"{days} dias")
    # adicional(is) por tempo de serviço no ente
    for r in rubrics.get("ADICIONAIS", []):
        years, pct = _tempo_pct(r, link, m1)
        if pct > 0:
            s.add(r, venc * pct / 100, f"{pct:g}%")
            s.memory.setdefault("adicional_tempo", []).append({"anos": years, "percentual": str(pct)})
    # lançamentos do vínculo: 1º os fixos e os % do vencimento; depois os % da base do RPPS / dos proventos
    entries = [e for e in ActiveEntry.objects.filter(link=link, active=True, start__lte=m0, supplement_run__isnull=True)
               .filter(Q(end__isnull=True) | Q(end__gte=m0)).select_related("rubric")
               if e.rubric.active and not (e.installments and e.paid_installments >= e.installments)]

    def post(e):
        if e.amount is not None:
            value = prorate(e.amount, days) if e.rubric.prorate else e.amount
            ref = f"{days} dias" if e.rubric.prorate and days < 30 else ""
        else:
            over = {PercentBase.BASE_RPPS: base_rpps0, PercentBase.PROVENTOS: proventos0}.get(e.rubric.percent_base, venc)
            value, ref = over * e.percent / 100, f"{e.percent:g}%"
        if e.installments:
            ref = f"{e.paid_installments + 1}/{e.installments}"
        s.add(e.rubric, value, ref, e)

    base_rpps0 = proventos0 = ZERO
    first = [e for e in entries if e.amount is not None or e.rubric.percent_base == PercentBase.VENCIMENTO]
    for e in first:
        post(e)
    # faltas não abonadas (histórico funcional) iniciadas no mês
    if (r := rubrics.get(RubricCalc.FALTAS)):
        faltas = sum(ev.days or 0 for ev in link.events.filter(event_type=EventType.FALTAS, start_date__gte=m0,
                                                                start_date__lte=m1))
        if faltas:
            s.add(r, base / 30 * faltas, f"{faltas} dia(s)")
    # lançamentos em % da base do RPPS ou do total de proventos (ex.: plano de saúde descontado em folha)
    base_rpps0 = max(ZERO, s.total(RubricKind.PROVENTO, "inc_rpps") - s.total(RubricKind.DESCONTO, "inc_rpps"))
    proventos0 = s.total(RubricKind.PROVENTO)
    for e in entries:
        if e not in first:
            post(e)
    # 1/3 de férias e verbas da rescisão (estagiário não tem: Lei 11.788/2008)
    rescisao = link.end_date is not None and m0 <= link.end_date <= m1
    if social_security(link) != "NENHUM":
        _vacation_third(s, link, rubrics, ctx)
        if rescisao:
            _termination(s, link, rubrics, ctx)
    # contribuição previdenciária pelo tipo de vínculo (descontos que incidem, como faltas, reduzem a base)
    base_prev = max(ZERO, s.total(RubricKind.PROVENTO, "inc_rpps") - s.total(RubricKind.DESCONTO, "inc_rpps"))
    regime = social_security(link)
    s.memory["previdencia"] = regime
    s.rpps_base = s.employer = s.inss_base = contrib = ZERO
    if regime == "RPPS":
        base_rpps, teto = base_prev, None
        if link.complementary_pension:
            teto = ctx["teto"]
            base_rpps = min(base_rpps, teto)
        contrib = _round(rubrics.get(RubricCalc.CONTRIB_RPPS), base_rpps * ctx["rate"])
        if (r := rubrics.get(RubricCalc.CONTRIB_RPPS)) and contrib > 0:
            s.add(r, contrib, f"{ctx['rate'] * 100:g}%")
        s.memory["rpps"] = {"base": str(base_rpps), "aliquota": str(ctx["rate"]), "contribuicao": str(contrib),
                            "limitada_ao_teto": str(teto) if teto else None,
                            "patronal": str(q(base_rpps * ctx["patronal"]))}
        s.rpps_base, s.employer = base_rpps, q(base_rpps * ctx["patronal"])
    elif regime == "INSS":
        r = rubrics.get(RubricCalc.CONTRIB_INSS)
        if r is None or not ctx.get("inss"):
            raise BusinessRuleError("Há comissionado/celetista na folha: ative a rubrica 'Contribuição ao INSS' e cadastre "
                                    "a tabela do INSS (parâmetro inss.tabela).")
        contrib, s.inss_base = inss_contribution(ctx["inss"], base_prev)
        contrib = _round(r, contrib)
        if contrib > 0:
            s.add(r, contrib, "tabela INSS")
        s.memory["inss"] = {"base": str(s.inss_base), "contribuicao": str(contrib), "tabela": ctx["inss"].get("fonte", ""),
                            "patronal": "devida pelo ente ao INSS (fora do RPPS)"}
    else:
        s.memory["sem_contribuicao"] = "Estagiário (Lei 11.788/2008): sem contribuição previdenciária."
    # IRRF
    taxable = max(ZERO, s.total(RubricKind.PROVENTO, "inc_ir") - s.total(RubricKind.DESCONTO, "inc_ir"))
    alimony = sum((a for r, a, _, _ in s.items if r.kind == "DESCONTO" and "ALIMENT" in r.name.upper()), ZERO)
    deps = (Dependency.objects.filter(holder=link.person, tax_dependent=True, start_date__lte=m1)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=m0)).count())
    ir = compute_ir(ctx["ir"], taxable=taxable, pension_income=ZERO, contribution=contrib, dependents=deps,
                    alimony=alimony, over_65=False, molestia=False)
    if (r := rubrics.get(RubricCalc.IRRF)) and ir.tax > 0:
        s.add(r, ir.tax, f"{ir.rate * 100:g}%")
    s.memory["irrf"] = {**ir.as_dict(), "rendimento_tributavel": str(taxable), "dependentes": deps}
    s.ir_base = ir.base
    if "decimo" in s.memory:  # 13º proporcional da rescisão: contribuição e IRRF em separado
        _tax_13(s, link, rubrics, ctx, Decimal(s.memory["decimo"]["valor"]), deps)
    gross, disc = s.total(RubricKind.PROVENTO), s.total(RubricKind.DESCONTO)
    if gross - disc < 0:
        s.warnings.append("Líquido negativo — revise os descontos.")
    return s


# ================================================================== 13º, férias e rescisão
def _tempo_pct(r, link, on: date) -> tuple[int, Decimal]:
    years = (on - link.ente_start).days // 365
    return years, min(r.percent * (years // r.period_years), r.max_percent or Decimal("999"))


def integral_remuneration(link, rubrics: dict, on: date) -> tuple[Decimal, list]:
    """Remuneração INTEGRAL do mês (30 dias) com as rubricas que entram na base do 13º e das férias."""
    parts = []
    base, _ = scale_for(link, on)
    base = base or ZERO
    if (r := rubrics.get(RubricCalc.VENCIMENTO)) and r.inc_13:
        parts.append((r.code, base))
    for r in rubrics.get("ADICIONAIS", []):
        if r.inc_13 and (pct := _tempo_pct(r, link, on)[1]) > 0:
            parts.append((r.code, q(base * pct / 100)))
    m0 = on.replace(day=1)
    for e in (ActiveEntry.objects.filter(link=link, active=True, start__lte=m0, rubric__active=True, rubric__inc_13=True,
                                         supplement_run__isnull=True,
                                         rubric__kind=RubricKind.PROVENTO)
              .filter(Q(end__isnull=True) | Q(end__gte=m0)).select_related("rubric")):
        if e.installments and e.paid_installments >= e.installments:
            continue
        if e.amount is not None:
            parts.append((e.rubric.code, e.amount))
        elif e.rubric.percent_base == PercentBase.VENCIMENTO:
            parts.append((e.rubric.code, q(base * e.percent / 100)))
    return sum((v for _, v in parts), ZERO), [{"rubrica": c, "valor": str(v)} for c, v in parts]


def _link_start(link) -> date:
    return max(link.position_start, link.ente_start)


def avos(link, year: int, until: date | None = None) -> int:
    """Meses do ano com 15 dias ou mais de exercício (licença sem vencimento não conta), até `until` (inclusive)."""
    from apps.employment.models import EventType
    from apps.folha.engine import month_bounds as mb

    unpaid = list(link.events.filter(event_type__in=[EventType.LICENCA, EventType.AFASTAMENTO, EventType.SUSPENSAO],
                                     with_pay=False, start_date__lte=date(year, 12, 31))
                  .filter(Q(end_date__isnull=True) | Q(end_date__gte=date(year, 1, 1))).values_list("start_date", "end_date"))
    end = min(d for d in (link.end_date, until) if d) if (link.end_date or until) else None
    n = 0
    for m in range(1, 13):
        a, b = mb(year, m)
        lo, hi = max(_link_start(link), a), min(end, b) if end else b
        if lo > hi:
            continue
        days = (hi - lo).days + 1 - sum(_overlap(s0, s1, lo, hi) for s0, s1 in unpaid)
        if days >= 15:
            n += 1
    return n


def _advance_paid(link, year: int) -> Decimal:
    return sum(ActivePayslipItem.objects.filter(
        payslip__link=link, payslip__run__year=year, payslip__run__kind=RunKind.ADIANTAMENTO_13,
        payslip__run__status__in=[RunStatus.FECHADA, RunStatus.PAGA], rubric__calc=RubricCalc.DECIMO_TERCEIRO).values_list("amount", flat=True), ZERO)


def _tax_13(s, link, rubrics, ctx, value: Decimal, deps: int):
    """Contribuição e IRRF sobre o 13º inteiro, em separado (o adiantamento não reduz a base)."""
    regime, contrib, base = social_security(link), ZERO, ZERO
    r = rubrics.get(RubricCalc.CONTRIB_13)
    if regime == "RPPS":
        base = min(value, ctx["teto"]) if link.complementary_pension else value
        contrib = _round(r, base * ctx["rate"])
        s.memory["decimo"]["patronal"] = str(q(base * ctx["patronal"]))
    elif regime == "INSS" and ctx.get("inss"):
        contrib, base = inss_contribution(ctx["inss"], value)
        contrib = _round(r, contrib)
    if r and contrib > 0:
        s.add(r, contrib, f"{ctx['rate'] * 100:g}%" if regime == "RPPS" else "tabela INSS")
    ir = compute_ir(ctx["ir"], taxable=value, pension_income=ZERO, contribution=contrib, dependents=deps,
                    alimony=ZERO, over_65=False, molestia=False, decimo=True)
    if (r := rubrics.get(RubricCalc.IRRF_13)) and ir.tax > 0:
        s.add(r, ir.tax, f"{ir.rate * 100:g}%")
    s.memory["decimo"].update({"base_previdencia": str(base), "contribuicao": str(contrib), "irrf": ir.as_dict()})
    return base, contrib


def _vacation_third(s, link, rubrics, ctx):
    from apps.employment.models import EventType

    r = rubrics.get(RubricCalc.TERCO_FERIAS)
    if r is None:
        return
    a, b = ctx["ferias_de"], ctx["ferias_ate"]
    evs = list(link.events.filter(event_type=EventType.FERIAS, start_date__gte=a, start_date__lte=b).order_by("start_date"))
    if not evs:
        return
    rem, parts = integral_remuneration(link, rubrics, ctx["m0"])
    out = []
    for ev in evs:
        days = min(30, ev.days or (((ev.end_date - ev.start_date).days + 1) if ev.end_date else 30))
        value = rem / 3 * days / 30
        s.add(r, value, f"{days} dias")
        out.append({"inicio": ev.start_date.isoformat(), "dias": days, "valor": str(q(value))})
    s.memory["ferias"] = {"remuneracao": str(rem), "composicao": parts, "periodos": out}


def vacation_balance(link, on: date) -> dict:
    """Saldo de férias na data: períodos aquisitivos de 12 meses desde o início do exercício, menos os dias de FÉRIAS
    lançados no histórico. Vencidas limitadas a 2 períodos (o histórico antigo raramente traz todas as férias)."""
    from apps.employment.models import EventType

    start = _link_start(link)
    months = (on.year - start.year) * 12 + on.month - start.month + (1 if on.day - start.day + 1 >= 15 else 0)
    months = max(0, months)
    complete, current = divmod(months, 12)
    enjoyed = sum(min(30, ev.days or (((ev.end_date - ev.start_date).days + 1) if ev.end_date else 30))
                  for ev in link.events.filter(event_type=EventType.FERIAS, start_date__lte=on))
    due_complete = max(0, complete * 30 - enjoyed)
    capped = min(due_complete, 60)
    left = max(0, enjoyed - complete * 30)  # férias antecipadas do período em curso
    proportional = max(Decimal(0), Decimal(current) * Decimal("2.5") - left)
    return {"periodos_completos": complete, "dias_gozados": enjoyed, "vencidas": capped,
            "vencidas_sem_limite": due_complete, "meses_periodo_atual": current, "proporcionais": proportional}


def _termination(s, link, rubrics, ctx):
    end = link.end_date
    rem, parts = integral_remuneration(link, rubrics, ctx["m0"])
    info = {"data": end.isoformat(), "motivo": link.end_reason or link.get_status_display(), "remuneracao": str(rem),
            "composicao": parts}
    # 13º proporcional − adiantamento já pago
    if (r := rubrics.get(RubricCalc.DECIMO_TERCEIRO)):
        n = avos(link, end.year)
        value = q(rem * n / 12)
        if value > 0:
            s.add(r, value, f"{n}/12 (rescisão)")
            s.memory["decimo"] = {"avos": n, "valor": str(value)}
            paid = _advance_paid(link, end.year)
            if paid and (ra := rubrics.get(RubricCalc.ADIANTAMENTO_13)):
                s.add(ra, min(paid, value), "adiantamento pago")
                s.memory["decimo"]["adiantamento"] = str(paid)
    # férias não gozadas (vencidas + proporcionais) + 1/3, indenizadas
    if (r := rubrics.get(RubricCalc.FERIAS_INDENIZADAS)):
        bal = vacation_balance(link, end)
        days = Decimal(bal["vencidas"]) + bal["proporcionais"]
        if days > 0:
            s.add(r, rem / 30 * days * 4 / 3, f"{days:g} dias + 1/3")
        info["ferias"] = {k: str(v) for k, v in bal.items()}
        if bal["vencidas_sem_limite"] > bal["vencidas"]:
            s.warnings.append(f"Rescisão: o histórico indica {bal['vencidas_sem_limite']} dias de férias vencidas; o cálculo "
                              "usou no máximo 2 períodos (60 dias). Lance as férias gozadas no histórico funcional.")
    s.memory["rescisao"] = info
    s.warnings.append(f"Rescisão em {end:%d/%m/%Y}: confira o 13º proporcional e o saldo de férias antes de fechar.")


def calculate_decimo(run, link, rubrics: dict, ctx: dict):
    """Folha do 13º (ou do adiantamento): um contracheque só com o 13º."""
    from apps.people.models import Dependency

    s = _Slip(link)
    s.rpps_base = s.employer = s.inss_base = s.ir_base = ZERO
    s.memory["previdencia"] = social_security(link)
    s.memory["dias"] = {"trabalhados": 0, "licenca_sem_vencimento": 0}
    r = rubrics.get(RubricCalc.DECIMO_TERCEIRO)
    rem, parts = integral_remuneration(link, rubrics, ctx["m0"])
    year = run.year
    if run.kind == RunKind.ADIANTAMENTO_13:
        n = avos(link, year, date(year, 12, 31))  # previstos no ano inteiro
        pct = run.percent or Decimal("50")
        value = q(rem * pct / 100 * n / 12)
        s.add(r, value, f"{pct:g}% · {n}/12")
        s.memory["decimo"] = {"adiantamento": True, "remuneracao": str(rem), "composicao": parts, "avos": n,
                              "percentual": str(pct), "valor": str(value)}
        return s
    n = avos(link, year, ctx["m1"] if run.month == 12 else date(year, 12, 31))
    value = q(rem * n / 12)
    s.add(r, value, f"{n}/12")
    s.memory["decimo"] = {"remuneracao": str(rem), "composicao": parts, "avos": n, "valor": str(value)}
    paid = _advance_paid(link, year)
    if paid and (ra := rubrics.get(RubricCalc.ADIANTAMENTO_13)):
        s.add(ra, min(paid, value), "adiantamento pago")
        s.memory["decimo"]["adiantamento"] = str(paid)
    deps = (Dependency.objects.filter(holder=link.person, tax_dependent=True, start_date__lte=ctx["m1"])
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=ctx["m0"])).count())
    base, contrib = _tax_13(s, link, rubrics, ctx, value, deps)
    if s.memory["previdencia"] == "RPPS":
        s.rpps_base, s.employer = base, q(base * ctx["patronal"])
    elif s.memory["previdencia"] == "INSS":
        s.inss_base = base
    s.ir_base = Decimal(s.memory["decimo"]["irrf"]["base"])
    if not rem:
        s.warnings.append("Sem remuneração na base do 13º (marque as rubricas que entram na base do 13º e das férias).")
    return s


@transaction.atomic
def open_run(institution, *, organ, year: int, month: int, kind: str = RunKind.MENSAL, percent=None) -> ActiveRun:
    if organ.institution_id != institution.pk:
        raise BusinessRuleError("Órgão inválido.")
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        raise BusinessRuleError("Competência inválida.")
    if kind not in RunKind.values:
        raise BusinessRuleError("Tipo de folha inválido.")
    if kind == RunKind.SUPLEMENTAR:
        raise BusinessRuleError("A folha suplementar é aberta em Folha de Pagamento › Processos de folha, com motivo e fundamento.")
    label = RunKind(kind).label
    if kind == RunKind.MENSAL:
        percent = None
    else:
        if ActiveRun.objects.filter(institution=institution, organ=organ, year=year, kind=kind).exists():
            raise BusinessRuleError(f"Já existe folha de {label} de {year} para {organ.name}.")
        if kind == RunKind.ADIANTAMENTO_13:
            percent = Decimal(str(percent or "50").replace(",", "."))
            if not 0 < percent <= 100:
                raise BusinessRuleError("Percentual do adiantamento inválido (1 a 100).")
    if ActiveRun.objects.filter(institution=institution, organ=organ, year=year, month=month, kind=kind).exists():
        raise BusinessRuleError(f"A folha de {month:02d}/{year} ({label}) de {organ.name} já existe.")
    pending = ActiveRun.objects.filter(institution=institution, organ=organ, kind=kind, status__in=EDITABLE).first()
    if pending:
        raise BusinessRuleError(f"Feche antes a folha {pending.month:02d}/{pending.year} ({label}) deste órgão.")
    ensure_default_rubrics(institution)
    run = ActiveRun.objects.create(institution=institution, organ=organ, year=year, month=month, kind=kind, percent=percent)
    log_event("CREATE", module=MODULE, obj=run, object_repr=str(run))
    return run


@transaction.atomic
def open_supplementary(institution, *, organ, year: int, month: int, data: dict) -> ActiveRun:
    """Suplementar dos ativos: várias na mesma competência, cada uma com número e justificativa."""
    if organ.institution_id != institution.pk:
        raise BusinessRuleError("Órgão inválido.")
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        raise BusinessRuleError("Competência inválida.")
    ensure_default_rubrics(institution)
    last = (ActiveRun.objects.filter(institution=institution, organ=organ, year=year, month=month, kind=RunKind.SUPLEMENTAR)
            .order_by("-sequence").first())
    main = ActiveRun.objects.filter(institution=institution, organ=organ, year=year, month=month, kind=RunKind.MENSAL).first()
    run = ActiveRun.objects.create(institution=institution, organ=organ, year=year, month=month, kind=RunKind.SUPLEMENTAR,
                                   sequence=(last.sequence + 1) if last else 1, main_run=data.pop("main_run", None) or main,
                                   supplement=data)
    log_event("CREATE", module=MODULE, obj=run, object_repr=f"{run} nº {run.sequence}", justification=data.get("motivo", ""))
    return run


def _require_main_closed(run: ActiveRun):
    main = ActiveRun.objects.filter(institution=run.institution, organ=run.organ, year=run.year, month=run.month,
                                    kind=RunKind.MENSAL).first()
    if main is None or main.status not in (RunStatus.FECHADA, RunStatus.PAGA):
        raise BusinessRuleError(f"Feche antes a folha mensal de {run.month:02d}/{run.year} de {run.organ.name}: a suplementar "
                                "soma ao que já foi pago no mês para calcular o IRRF sem duplicar.")
    earlier = ActiveRun.objects.filter(institution=run.institution, organ=run.organ, year=run.year, month=run.month,
                                       kind=RunKind.SUPLEMENTAR, sequence__lt=run.sequence).exclude(
        status__in=[RunStatus.FECHADA, RunStatus.PAGA]).first()
    if earlier:
        raise BusinessRuleError(f"Feche antes a suplementar nº {earlier.sequence} desta competência.")


def calculate_supplementary_link(run, link, rubrics: dict, ctx: dict) -> _Slip:
    """Só os lançamentos da suplementar. Contribuição = o que FALTA na competência de referência (alíquota, teto e tabela
    daquele mês); IRRF do mês soma o que já foi pago e tira o já retido; ano anterior = RRA, em separado."""
    from apps.folha.tax import inss_contribution as _inss
    from apps.institutions.services import get_parameter
    from apps.people.models import Dependency

    m0, m1 = ctx["m0"], ctx["m1"]
    s = _Slip(link)
    s.memory["dias"] = {"trabalhados": 0}
    regime = social_security(link)
    s.memory["previdencia"] = regime
    s.rpps_base = s.employer = s.inss_base = ZERO
    by_ref: dict = {}
    rra_income, rra_months, taxable = ZERO, set(), ZERO
    for e in (ActiveEntry.objects.filter(link=link, supplement_run=run, active=True).select_related("rubric")
              .order_by("reference_competence", "created_at")):
        ref = e.reference_competence or m0
        r = e.rubric
        value = q(e.amount or ZERO)
        s.add(r, value, f"ref. {ref:%m/%Y}", e)
        if ActivePayslipItem.objects.filter(payslip__link=link, code=r.code, payslip__run__year=ref.year,
                                            payslip__run__month=ref.month,
                                            payslip__run__status__in=[RunStatus.FECHADA, RunStatus.PAGA]).exists():
            s.warnings.append(f"Rubrica {r.code} já foi paga em {ref:%m/%Y}: confira se este lançamento é só a diferença.")
        sign = 1 if r.kind == RubricKind.PROVENTO else -1
        if r.inc_rpps:
            by_ref[ref] = by_ref.get(ref, ZERO) + sign * value
        if r.inc_ir:
            if ref.year == m0.year:
                taxable += sign * value
            else:
                rra_income += sign * value
                rra_months.add(ref)
    contrib = rra_contrib = ZERO
    rub = rubrics.get(RubricCalc.CONTRIB_INSS if regime == "INSS" else RubricCalc.CONTRIB_RPPS)
    for ref, inc in by_ref.items():
        slips = ActivePayslip.objects.filter(link=link, run__year=ref.year, run__month=ref.month,
                                             run__kind__in=[RunKind.MENSAL, RunKind.SUPLEMENTAR],
                                             run__status__in=[RunStatus.FECHADA, RunStatus.PAGA])
        due = ZERO
        if regime == "RPPS":
            before = sum((x.rpps_base for x in slips), ZERO)
            after = max(ZERO, before + inc)
            if link.complementary_pension:
                teto, _ = _ceiling(run.institution, ref)
                before, after = min(before, teto), min(after, teto)
            due = (after - before) * rate_on(run.institution, ref)
            s.rpps_base += after - before
            patronal = Decimal(str(get_parameter(run.institution, "arrecadacao.aliquota_patronal", ref, default="0") or 0))
            s.employer += q((after - before) * patronal)
        elif regime == "INSS":
            table = get_parameter(run.institution, INSS_PARAM, ref)
            if not table:
                raise BusinessRuleError(f"Cadastre a tabela do INSS de {ref:%m/%Y} (parâmetro inss.tabela).")
            before = sum((Decimal((x.memory.get("inss") or {}).get("base") or "0") for x in slips), ZERO)
            prior, _ = _inss(table, before)
            new, base = _inss(table, max(ZERO, before + inc))
            due = new - prior
            s.inss_base += base - before
        if ref.year == m0.year:
            contrib += due
        else:
            rra_contrib += due
    total_contrib = _round(rub, contrib + rra_contrib) if rub else ZERO
    if rub and total_contrib > 0:
        s.add(rub, total_contrib, f"{len(by_ref)} competência(s)")
    # IRRF: o mês inteiro, descontando o que já foi retido
    prior_tax = withheld = prior_contrib = ZERO
    for x in (ActivePayslip.objects.filter(link__person=link.person, run__year=m0.year, run__month=m0.month,
                                           run__kind__in=[RunKind.MENSAL, RunKind.SUPLEMENTAR],
                                           run__status__in=[RunStatus.FECHADA, RunStatus.PAGA]).exclude(run=run)
              .prefetch_related("items__rubric")):
        prior_tax += Decimal((x.memory.get("irrf") or {}).get("rendimento_tributavel") or "0")
        for it in x.items.all():
            calc = it.rubric.calc if it.rubric_id else ""
            if calc in (RubricCalc.CONTRIB_RPPS, RubricCalc.CONTRIB_INSS):
                prior_contrib += it.amount
            elif calc == RubricCalc.IRRF:
                withheld += it.amount
    deps = (Dependency.objects.filter(holder=link.person, tax_dependent=True, start_date__lte=m1)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=m0)).count())
    ir = compute_ir(ctx["ir"], taxable=max(ZERO, prior_tax + taxable), pension_income=ZERO, contribution=prior_contrib + contrib,
                    dependents=deps, alimony=ZERO, over_65=False, molestia=False)
    due_ir = max(ZERO, ir.tax - withheld)
    if (r := rubrics.get(RubricCalc.IRRF)) and due_ir > 0:
        s.add(r, due_ir, f"{ir.rate * 100:g}%")
    s.memory["irrf"] = {**ir.as_dict(), "rendimento_tributavel": str(taxable), "dependentes": deps,
                        "ja_retido_no_mes": str(withheld)}
    s.ir_base = ir.base
    if rra_income > 0:
        base = max(ZERO, rra_income - rra_contrib - ctx["ir"].dependent * deps)
        tax, _ = ctx["ir"].tax(base, months=len(rra_months))
        if (r := rubrics.get(RubricCalc.IRRF)) and tax > 0:
            s.add(r, tax, f"RRA {len(rra_months)} mês(es)")
        s.memory["rra"] = {"rendimento": str(rra_income), "contribuicao": str(rra_contrib), "meses": len(rra_months), "irrf": str(tax)}
    if s.total(RubricKind.PROVENTO) - s.total(RubricKind.DESCONTO) < 0:
        s.warnings.append("Líquido negativo — revise os descontos.")
    return s


def _ceiling(institution, on: date):
    from apps.concessao.services import rgps_ceiling

    return rgps_ceiling(institution, on)


@transaction.atomic
def calculate(run: ActiveRun) -> ActiveRun:
    from apps.concessao.services import rgps_ceiling
    from apps.folha.services import _bank_snapshot
    from apps.institutions.services import get_parameter

    run = ActiveRun.objects.select_for_update().get(pk=run.pk)
    if run.status not in EDITABLE:
        raise BusinessRuleError("Folha fechada não pode ser recalculada. Reabra-a (com justificativa).")
    m0, m1 = month_bounds(run.year, run.month)
    ensure_calc_rubrics(run.institution)
    rubs = list(ActiveRubric.objects.filter(institution=run.institution, active=True))
    rubrics = {r.calc: r for r in rubs if r.calc not in (RubricCalc.LANCAMENTO, RubricCalc.ADICIONAL_TEMPO)}
    rubrics["ADICIONAIS"] = [r for r in rubs if r.calc == RubricCalc.ADICIONAL_TEMPO]
    decimo = run.kind in (RunKind.ADIANTAMENTO_13, RunKind.DECIMO)
    suplementar = run.kind == RunKind.SUPLEMENTAR
    if suplementar:
        _require_main_closed(run)
    if decimo and RubricCalc.DECIMO_TERCEIRO not in rubrics:
        raise BusinessRuleError("Ative a rubrica do 13º salário (Folha de Ativos › Rubricas).")
    for needed in (RubricCalc.VENCIMENTO, RubricCalc.CONTRIB_RPPS, RubricCalc.IRRF):
        if needed not in rubrics:
            raise BusinessRuleError(f"Cadastre/ative a rubrica de '{RubricCalc(needed).label}' (Folha de Ativos › Rubricas).")
    teto, warn = rgps_ceiling(run.institution, m0)
    patronal = Decimal(str(get_parameter(run.institution, "arrecadacao.aliquota_patronal", m0, default="0") or 0))
    links = list(_links(run))
    if suplementar:  # só quem tem lançamento nesta suplementar (mesmo que já tenha saído do órgão)
        from apps.employment.models import EmploymentLink

        links = list(EmploymentLink.objects.filter(pk__in=ActiveEntry.objects.filter(supplement_run=run, active=True)
                                                   .values("link_id")).select_related("person", "position")
                     .order_by("person__name"))
    if decimo:  # quem sai no ano recebe o 13º proporcional na rescisão; estagiário não tem 13º
        links = [lk for lk in links if social_security(lk) != "NENHUM" and (lk.end_date is None or lk.end_date > m1)]
    inss = None
    if any(social_security(lk) == "INSS" for lk in links):
        from apps.folha.defaults import ensure_inss_table

        ensure_inss_table(run.institution)
        if (r := ensure_inss_rubric(run.institution)):
            rubrics[RubricCalc.CONTRIB_INSS] = r
        inss = get_parameter(run.institution, INSS_PARAM, m0)
    ctx = {"m0": m0, "m1": m1, "rate": rate_on(run.institution, m0), "ir": IrTable.load(run.institution, m0),
           "teto": teto, "patronal": patronal, "inss": inss}
    ferias_mes = get_parameter(run.institution, "ativos.ferias_pagamento", m0, default="MES_GOZO")
    if ferias_mes == "MES_ANTERIOR":  # 1/3 pago no mês anterior ao gozo
        ctx["ferias_de"], ctx["ferias_ate"] = month_bounds(m1.year + m1.month // 12, m1.month % 12 + 1)
    else:
        ctx["ferias_de"], ctx["ferias_ate"] = m0, m1
    run.payslips.all().delete()
    totals = {"servidores": 0, "proventos": ZERO, "descontos": ZERO, "liquido": ZERO, "contribuicao_servidor": ZERO,
              "contribuicao_patronal": ZERO, "base_rpps": ZERO, "irrf": ZERO, "sem_conta": 0, "por_massa": {},
              "contribuicao_inss": ZERO, "base_inss": ZERO, "por_previdencia": {"RPPS": 0, "INSS": 0, "NENHUM": 0}}
    warnings = list(warn)
    for link in links:
        s = (calculate_supplementary_link(run, link, rubrics, ctx) if suplementar else
             calculate_decimo(run, link, rubrics, ctx) if decimo else calculate_link(run, link, rubrics, ctx))
        bank = _bank_snapshot(link.person, m1)
        if not bank:
            s.warnings.append("Servidor sem conta bancária vigente.")
            totals["sem_conta"] += 1
        gross, disc = s.total(RubricKind.PROVENTO), s.total(RubricKind.DESCONTO)
        slip = ActivePayslip.objects.create(
            institution=run.institution, run=run, link=link, person=link.person, registration=link.registration,
            position_name=link.position.name, segment=link.segment, days=s.memory["dias"]["trabalhados"],
            gross=gross, discounts=disc, net=gross - disc, rpps_base=s.rpps_base, employer_contribution=s.employer,
            ir_base=s.ir_base, bank=bank, memory=s.memory, warnings=s.warnings)
        ActivePayslipItem.objects.bulk_create([
            ActivePayslipItem(institution=run.institution, payslip=slip, rubric=r, source_entry=e, code=r.code,
                              name=r.name[:120], kind=r.kind, reference=ref[:30], amount=a)
            for r, a, ref, e in s.items])
        rpps = s.memory["previdencia"] == "RPPS"
        contrib = sum((a for r, a, _, _ in s.items if r.calc == RubricCalc.CONTRIB_RPPS
                       or (rpps and r.calc == RubricCalc.CONTRIB_13)), ZERO)
        irrf = sum((a for r, a, _, _ in s.items if r.calc in (RubricCalc.IRRF, RubricCalc.IRRF_13)), ZERO)
        totals["servidores"] += 1
        totals["proventos"] += gross
        totals["descontos"] += disc
        totals["liquido"] += gross - disc
        totals["contribuicao_servidor"] += contrib
        totals["contribuicao_patronal"] += s.employer
        totals["base_rpps"] += s.rpps_base
        totals["irrf"] += irrf
        totals["por_previdencia"][s.memory["previdencia"]] += 1
        if s.memory["previdencia"] == "INSS":
            totals["contribuicao_inss"] += sum((a for r, a, _, _ in s.items if r.calc in (
                RubricCalc.CONTRIB_INSS, RubricCalc.CONTRIB_13)), ZERO)
            totals["base_inss"] += s.inss_base
        if s.memory["previdencia"] != "RPPS":
            continue  # comissionado e estagiário não entram nas massas do RPPS
        pm = totals["por_massa"].setdefault(link.segment, {"servidores": 0, "base_rpps": ZERO, "servidor": ZERO,
                                                           "patronal": ZERO})
        pm["servidores"] += 1
        pm["base_rpps"] += s.rpps_base
        pm["servidor"] += contrib
        pm["patronal"] += s.employer
    if not totals["servidores"]:
        warnings.append("Nenhum lançamento nesta suplementar." if suplementar else "Nenhum servidor ativo neste órgão na competência.")
    run.totals = _jsonable(totals)
    run.warnings = warnings
    run.status, run.calculated_at, run.checked_by, run.checked_at = RunStatus.CALCULADA, timezone.now(), None, None
    run.save()
    log_event("UPDATE", module=MODULE, obj=run, object_repr=f"{run} — cálculo",
              extra={"servidores": totals["servidores"], "liquido": str(totals["liquido"])})
    from apps.processofolha import hooks

    hooks.on_calculated(run)
    return run


def _jsonable(v):
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    return str(v) if isinstance(v, Decimal) else v


@transaction.atomic
def check(run: ActiveRun, user) -> ActiveRun:
    if run.status != RunStatus.CALCULADA:
        raise BusinessRuleError("Só é possível conferir uma folha calculada.")
    from apps.processofolha import hooks

    hooks.before_check(run)
    run.status, run.checked_by, run.checked_at = RunStatus.CONFERIDA, user, timezone.now()
    run.save(update_fields=["status", "checked_by", "checked_at", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=run, object_repr=f"{run} — conferência")
    hooks.on_checked(run, user)
    return run


@transaction.atomic
def close(run: ActiveRun, user) -> ActiveRun:
    run = ActiveRun.objects.select_for_update().get(pk=run.pk)
    if run.status != RunStatus.CONFERIDA:
        raise BusinessRuleError("A folha precisa estar conferida para ser fechada.")
    from apps.processofolha import hooks

    hooks.before_close(run)
    effects = []
    for item in ActivePayslipItem.objects.filter(payslip__run=run, source_entry__isnull=False).select_related("source_entry"):
        e = item.source_entry
        if e.installments:
            e.paid_installments += 1
            e.save(update_fields=["paid_installments", "updated_at"])
            effects.append(str(e.pk))
    run.status, run.closed_by, run.closed_at, run.close_effects = RunStatus.FECHADA, user, timezone.now(), {"parcelas": effects}
    run.save(update_fields=["status", "closed_by", "closed_at", "close_effects", "updated_at"])
    log_event("CLOSE", module=MODULE, obj=run, object_repr=str(run))
    hooks.on_closed(run, user)
    return run


@transaction.atomic
def mark_paid(run: ActiveRun, when: date) -> ActiveRun:
    """Todos os líquidos pagos pelo banco (retorno ou confirmação manual do lote): a folha fica PAGA."""
    run.status, run.payment_date = RunStatus.PAGA, when
    run.save(update_fields=["status", "payment_date", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=run, object_repr=f"{run} — paga em {when:%d/%m/%Y}")
    from apps.processofolha import hooks

    hooks.on_paid(run)
    return run


def credit_list(run: ActiveRun) -> list[dict]:
    """Relação de crédito: líquido de cada servidor na conta vigente (sem conta = fica de fora do arquivo do banco)."""
    rows = []
    for s in run.payslips.select_related("person").order_by("person__name"):
        if s.net <= 0:
            continue
        b = s.bank or {}
        rows.append({"banco": b.get("banco", ""), "banco_nome": b.get("banco_nome", ""),
                     "agencia": f"{b.get('agencia', '')}{'-' + b['agencia_dv'] if b.get('agencia_dv') else ''}",
                     "conta": f"{b.get('conta', '')}{'-' + b['conta_dv'] if b.get('conta_dv') else ''}",
                     "tipo": b.get("tipo", ""), "cpf": s.person.cpf, "nome": s.person.name, "matricula": s.registration,
                     "liquido": str(s.net)})
    rows.sort(key=lambda r: (r["banco"] or "999", r["nome"]))
    return rows


@transaction.atomic
def reopen(run: ActiveRun, justification: str) -> ActiveRun:
    run = ActiveRun.objects.select_for_update().get(pk=run.pk)
    if run.status == RunStatus.PAGA:
        raise BusinessRuleError("Folha PAGA não é reaberta: diferenças vão na folha seguinte (lançamento).")
    if run.status != RunStatus.FECHADA:
        raise BusinessRuleError("Só folhas fechadas podem ser reabertas.")
    _justify(justification)
    if run.payment_batches.exclude(status="CANCELADO").exists():
        raise BusinessRuleError("A folha já tem lote de pagamento: cancele o lote em Gestão Financeira › Pagamentos antes.")
    later = ActiveRun.objects.filter(institution=run.institution, organ=run.organ, kind=run.kind).filter(
        Q(year__gt=run.year) | Q(year=run.year, month__gt=run.month)).exclude(status=RunStatus.ABERTA).first()
    if later:
        raise BusinessRuleError(f"Existe folha posterior já calculada ({later.month:02d}/{later.year}). Reabra-a antes.")
    if run.kind != RunKind.SUPLEMENTAR and run.supplements.exclude(status=RunStatus.ABERTA).exists():
        raise BusinessRuleError("Esta folha tem suplementar calculada ou fechada na mesma competência. Reabra ou exclua a suplementar antes.")
    from apps.processofolha import hooks

    hooks.before_reopen(run)
    for pk in (run.close_effects or {}).get("parcelas", []):
        e = ActiveEntry.objects.filter(pk=pk).first()
        if e:
            e.paid_installments = max(0, e.paid_installments - 1)
            e.save(update_fields=["paid_installments", "updated_at"])
    run.status, run.closed_by, run.closed_at, run.close_effects = RunStatus.CONFERIDA, None, None, {}
    run.save(update_fields=["status", "closed_by", "closed_at", "close_effects", "updated_at"])
    log_event("REOPEN", module=MODULE, obj=run, object_repr=str(run), justification=justification)
    hooks.on_reopened(run, justification)
    return run


@transaction.atomic
def delete_run(run: ActiveRun, justification: str) -> None:
    run = ActiveRun.objects.select_for_update().get(pk=run.pk)
    if run.status not in EDITABLE:
        raise BusinessRuleError("Folha fechada não pode ser excluída (reabra-a antes, com justificativa).")
    _justify(justification)
    if run.supplements.exists():
        raise BusinessRuleError("Esta folha tem suplementar ligada a ela. Exclua a suplementar antes.")
    from apps.processofolha import hooks

    hooks.before_delete(run)
    log_event("DELETE", module=MODULE, obj=run, object_repr=f"{run} — exclusão", justification=justification.strip(),
              extra={"totais": run.totals or {}})
    run.payslips.all().delete()  # contracheques antes dos lançamentos da suplementar, que eles referenciam
    run.delete()


@transaction.atomic
def new_scale(institution, *, position, level: str, amount, valid_from: date, legal_basis: str = "") -> SalaryScale:
    """Reajuste: nova vigência; a anterior (mesmo cargo/nível) é encerrada no dia anterior. Nada é apagado."""
    amount = q(amount)
    if amount <= 0:
        raise BusinessRuleError("Valor do vencimento inválido.")
    level = (level or "").strip().upper()
    cur = (SalaryScale.objects.select_for_update().filter(institution=institution, position=position, level=level,
                                                          valid_to__isnull=True).first())
    if cur:
        if valid_from <= cur.valid_from:
            raise BusinessRuleError(f"A nova vigência deve começar depois de {cur.valid_from:%d/%m/%Y} (vigência atual).")
        cur.valid_to = valid_from - timedelta(days=1)
        cur.save(update_fields=["valid_to", "updated_at"])
    s = SalaryScale.objects.create(institution=institution, position=position, level=level, amount=amount,
                                   valid_from=valid_from, legal_basis=legal_basis[:200])
    log_event("CREATE", module="ativos.vencimentos", obj=s,
              object_repr=f"Vencimento {position.name} {level} = {amount} desde {valid_from:%d/%m/%Y}")
    return s


