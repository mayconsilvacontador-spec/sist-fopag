"""
DIFERENÇAS DE BENEFÍCIO com efeito retroativo (revisão administrativa, decisão judicial, determinação do TCE).

`compute` compara, mês a mês, o que foi PAGO (contracheques das folhas fechadas/pagas do SIST; antes da primeira folha
do SIST, o `old_amount` informado = o que o sistema anterior pagava) com o DEVIDO (novo valor, proporcional aos dias do
mês), e o 13º dos anos já pagos (diferença × avos do período ÷ 12). A contribuição de cada mês é recalculada com o teto
e a alíquota DAQUELE mês (aposentado/pensionista contribui sobre o que excede o teto do RGPS).
A folha (engine `_differences`) inclui o total na competência `pay_from` (a primeira ainda aberta): ano corrente
tributado no mês; anos anteriores como RRA (art. 12-A da Lei 7.713/1988); total negativo = reposição ao erário (0401,
sem efeito tributário — parcelar pelo lançamento se a lei mandar). Vale para benefício concedido no SIST ou importado.
Revisão implantada com data de efeito passada gera as diferenças sozinha (`from_revision`).
"""
from datetime import date
from decimal import Decimal

from django.db import transaction

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .engine import month_bounds, months_between, paid_days, prorate
from .models import Difference, DifferenceStatus, PayrollEntry, PayrollRun, RunStatus
from .tax import ZERO, contribution, q

MODULE = "folha.retroativos"
DONE = [RunStatus.FECHADA, RunStatus.PAGA]


def _month(d) -> date:
    if isinstance(d, str):
        d = date.fromisoformat(d[:7] + "-01")
    return d.replace(day=1)


def _contrib(inst, value: Decimal, on: date, warnings: list) -> Decimal:
    from apps.concessao.services import rgps_ceiling

    from .tax import rate_on

    try:
        rate = rate_on(inst, on)
    except BusinessRuleError:
        msg = f"Sem alíquota de contribuição em {on:%m/%Y}: contribuição sobre a diferença não calculada."
        if msg not in warnings:
            warnings.append(msg)
        return ZERO
    ceiling, _ = rgps_ceiling(inst, on)
    return contribution(value, ceiling, rate)


def next_open_competence(benefit) -> date:
    """Primeira competência mensal ainda não fechada da folha do benefício."""
    last = (PayrollRun.objects.filter(payroll_group=benefit.payroll_group, kind="MENSAL", status__in=DONE)
            .order_by("-competence__year", "-competence__month").select_related("competence").first())
    if last is None:
        from django.utils import timezone

        return timezone.localdate().replace(day=1)
    y, m = last.competence.year, last.competence.month
    return date(y + m // 12, m % 12 + 1, 1)


def compute(benefit, *, new_amount, start, end=None, old_amount=None) -> dict:
    inst, warnings, months = benefit.institution, [], []
    if new_amount in (None, "") or not start:
        raise BusinessRuleError("Informe o novo valor e a competência inicial (data de efeito).")
    new_amount = q(Decimal(str(new_amount)))
    old = q(Decimal(str(old_amount))) if old_amount not in (None, "") else None
    start = max(_month(start), benefit.start_date.replace(day=1))
    pay_from = next_open_competence(benefit)
    last = date(pay_from.year - (pay_from.month == 1), (pay_from.month - 2) % 12 + 1, 1)  # mês anterior
    end = min(_month(end), last) if end else last
    if new_amount <= 0:
        raise BusinessRuleError("O novo valor deve ser maior que zero.")
    if start > end:
        raise BusinessRuleError("Não há meses já pagos no período: o novo valor vale direto na próxima folha.")
    if PayrollEntry.objects.filter(benefit=benefit, run__kind="SUPLEMENTAR", run__status__in=DONE).exists():
        warnings.append("Este benefício já recebeu folha suplementar: confira se parte destas diferenças já foi paga nela.")
    paid = {}
    for e in (PayrollEntry.objects.filter(benefit=benefit, run__kind="MENSAL", run__status__in=DONE)
              .select_related("run__competence").prefetch_related("items__rubric")):
        paid[(e.run.competence.year, e.run.competence.month)] = e
    full_paid_by_year: dict[int, Decimal] = {}
    for m in months_between(start, date(end.year + end.month // 12, end.month % 12 + 1, 1)):
        m0, m1 = month_bounds(m.year, m.month)
        e = paid.get((m.year, m.month))
        if e is not None:
            v = sum((i.amount for i in e.items.all() if i.rubric and i.rubric.calc in ("APOSENTADORIA", "PENSAO")), ZERO)
            days = int((e.memory or {}).get("dias") or 30)
            fonte = "SIST"
            if days == 30:
                full_paid_by_year[m.year] = v
        elif old is not None:
            days = paid_days(benefit.start_date, benefit.end_date, m0, m1)
            v, fonte = prorate(old, days), "sistema anterior"
            if days == 30:
                full_paid_by_year[m.year] = old
        else:
            warnings.append(f"{m:%m/%Y}: sem folha no SIST — informe o valor pago pelo sistema anterior para incluir.")
            continue
        due = prorate(new_amount, days)
        diff = due - v
        c = _contrib(inst, due, m0, warnings) - _contrib(inst, v, m0, warnings)
        months.append({"competencia": f"{m:%Y-%m}", "tipo": "MENSAL", "fonte": fonte, "dias": days, "pago": str(v),
                       "devido": str(due), "diferenca": str(q(diff)), "contribuicao": str(q(c))})
    # 13º dos anos do período já pagos
    for year in range(start.year, end.year + 1):
        e13 = (PayrollEntry.objects.filter(benefit=benefit, run__kind="DECIMO", run__status__in=DONE,
                                           run__competence__year=year).prefetch_related("items__rubric").first())
        if year not in full_paid_by_year:
            continue
        if e13 is not None:
            p13, fonte = sum((i.amount for i in e13.items.all() if i.rubric and i.rubric.calc == "DECIMO"), ZERO), "SIST"
        elif old is not None and date(year, 12, 1) <= end:  # 13º pago pelo sistema anterior
            from .engine import avos as year_avos

            p13, fonte = q(old * year_avos(benefit, year) / 12), "sistema anterior"
        else:
            continue
        avos = 0
        for mm in range(1, 13):
            a, b = month_bounds(year, mm)
            if a < start or a > end:
                continue
            if paid_days(benefit.start_date, benefit.end_date, a, b) >= 15:
                avos += 1
        diff13 = q((new_amount - full_paid_by_year[year]) * avos / 12)
        if diff13:
            c = _contrib(inst, p13 + diff13, date(year, 12, 1), warnings) - _contrib(inst, p13, date(year, 12, 1), warnings)
            months.append({"competencia": f"{year}-13", "tipo": "DECIMO", "fonte": fonte, "dias": avos,
                           "pago": str(p13), "devido": str(p13 + diff13), "diferenca": str(diff13),
                           "contribuicao": str(q(c)), "avos": avos})
    total = sum((Decimal(x["diferenca"]) for x in months), ZERO)
    ctotal = sum((Decimal(x["contribuicao"]) for x in months), ZERO)
    return {"inicio": f"{start:%Y-%m}", "fim": f"{end:%Y-%m}", "meses": months, "total": str(q(total)),
            "contribuicao": str(q(ctotal)), "incluir_em": f"{pay_from:%m/%Y}", "avisos": warnings,
            "valor_novo": str(new_amount), "valor_anterior": str(old) if old is not None else None}


@transaction.atomic
def create(benefit, *, new_amount, start, end=None, old_amount=None, origin="REVISAO", reason="", process=None,
           concession=None) -> Difference:
    from apps.protocolo.services import process_for

    if len((reason or "").strip()) < 10:
        raise BusinessRuleError("Informe o motivo / fundamento (mínimo de 10 caracteres).")
    if origin not in ("REVISAO", "JUDICIAL", "TCE", "OUTRA"):
        raise BusinessRuleError("Origem inválida.")
    process = process_for(benefit.institution, process)
    if process is None and concession is None:
        raise BusinessRuleError("Informe o processo do Protocolo (decisão, determinação ou revisão).")
    r = compute(benefit, new_amount=new_amount, start=start, end=end, old_amount=old_amount)
    if not r["meses"] or Decimal(r["total"]) == 0:
        raise BusinessRuleError("Não há diferença a pagar ou descontar no período.")
    d = Difference.objects.create(
        institution=benefit.institution, benefit=benefit, origin=origin, process=process, concession=concession,
        reason=reason.strip(), start=_month(r["inicio"]), end=_month(r["fim"]),
        old_amount=r["valor_anterior"], new_amount=r["valor_novo"], months=r["meses"], total=r["total"],
        contribution_total=r["contribuicao"], pay_from=_month(date(int(r["incluir_em"][3:]), int(r["incluir_em"][:2]), 1)))
    log_event("CREATE", module=MODULE, obj=d,
              object_repr=f"Diferenças ({d.get_origin_display()}) — {benefit.beneficiary.name} — R$ {d.total}",
              extra={"meses": len(r["meses"]), "processo": process.code if process else "", "incluir_em": r["incluir_em"]})
    return d


def from_revision(c, old_amount) -> Difference | None:
    """Revisão implantada com data de efeito anterior à próxima folha: diferenças dos meses já pagos."""
    b = c.revised_benefit
    if c.validity_date.replace(day=1) >= next_open_competence(b):
        return None
    origin = (c.calculation or {}).get("origem") or "REVISAO"
    try:
        return create(b, new_amount=c.total, start=c.validity_date, old_amount=old_amount, origin=origin,
                      reason=f"Revisão {c.process.code if c.process_id else ''}: {c.revision_reason}", concession=c,
                      process=c.process)
    except BusinessRuleError:
        return None  # sem meses pagos no período (ou sem diferença)


@transaction.atomic
def cancel(d: Difference, justification: str) -> Difference:
    if d.status != DifferenceStatus.PENDENTE:
        raise BusinessRuleError("Só diferenças ainda não pagas podem ser canceladas.")
    if d.paid_run_id and d.paid_run.status not in ("ABERTA", "CALCULADA", "CONFERIDA"):
        raise BusinessRuleError("A diferença está numa folha fechada.")
    if len((justification or "").strip()) < 10:
        raise BusinessRuleError("Informe a justificativa (mínimo de 10 caracteres).")
    d.status, d.cancel_reason, d.paid_run = DifferenceStatus.CANCELADA, justification.strip(), None
    d.save(update_fields=["status", "cancel_reason", "paid_run", "updated_at"])
    log_event("CANCEL", module=MODULE, obj=d, object_repr=f"Diferenças canceladas — {d.benefit.beneficiary.name}",
              justification=justification.strip())
    return d
