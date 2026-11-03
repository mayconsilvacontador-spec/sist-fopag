"""
ABONO ANIVERSÁRIO dos aposentados e pensionistas (tela Folha de Pagamento › Abono aniversário).

Regra de cada ente (lei local) no parâmetro versionado `folha.abono_aniversario`:
  {"valor": "300.00", "rubrica": "0060", "publico": ["APOSENTADORIA", "PENSAO"], "lei": "Lei nº ..."}
A pedido: o beneficiário requer → processo no Protocolo → `grant` cria UM lançamento (rubrica de lançamento MANUAL)
só na competência do mês do aniversário (se a folha desse mês já fechou, na próxima competência aberta, com aviso).
Um abono por benefício e por ano. A rubrica sugerida (0060) é provento que incide IRRF e não incide contribuição nem
13º — conferir com a lei do ente em Rubricas dos benefícios.
"""
from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

PARAM = "folha.abono_aniversario"
RUBRIC = ("0060", "Abono aniversário")
MODULE = "folha.diferencas"


def settings(institution, on: date | None = None) -> dict | None:
    from apps.institutions.services import get_parameter

    return get_parameter(institution, PARAM, on or timezone.localdate())


def ensure_rubric(institution, code: str):
    from .models import Rubric

    r = Rubric.objects.filter(institution=institution, code=code).order_by("-version").first()
    if r is None:
        r = Rubric.objects.create(institution=institution, code=code, version=1, name=RUBRIC[1], kind="PROVENTO",
                                  calc="MANUAL", inc_ir=True, inc_rpps=False, inc_13=False, inc_margem=False,
                                  ir_deduction=False, valid_from=date(2020, 1, 1))
        log_event("CREATE", module="folha.rubricas", obj=r, object_repr=f"Rubrica {code} — {RUBRIC[1]} (abono aniversário)")
    elif r.calc != "MANUAL" or r.kind != "PROVENTO":
        raise BusinessRuleError(f"A rubrica {code} precisa ser de lançamento (provento).")
    return r


@transaction.atomic
def configure(institution, data: dict) -> dict:
    from decimal import Decimal, InvalidOperation

    from apps.institutions.models import Parameter
    from apps.institutions.services import set_parameter

    try:
        value = Decimal(str(data.get("valor") or "").replace(".", "").replace(",", ".")
                        if "," in str(data.get("valor") or "") else str(data.get("valor") or ""))
    except InvalidOperation:
        value = None
    if value is None or value <= 0:
        raise BusinessRuleError("Informe o valor do abono (ex.: 300,00).")
    law = str(data.get("lei") or "").strip()
    if len(law) < 5:
        raise BusinessRuleError("Informe a lei que institui o abono.")
    code = str(data.get("rubrica") or RUBRIC[0]).strip()
    publico = [k for k in (data.get("publico") or ["APOSENTADORIA", "PENSAO"]) if k in ("APOSENTADORIA", "PENSAO")]
    if not publico:
        raise BusinessRuleError("Escolha quem tem direito: aposentados e/ou pensionistas.")
    try:
        since = date.fromisoformat(str(data.get("vigencia") or "")[:7] + "-01")
    except ValueError:
        since = date(timezone.localdate().year, 1, 1)
    ensure_rubric(institution, code)
    value_json = {"valor": f"{value:.2f}", "rubrica": code, "publico": publico, "lei": law[:200]}
    exists = Parameter.objects.filter(institution=institution, key=PARAM).exists()
    set_parameter(institution, PARAM, value_json, since, description="Abono aniversário (lei do ente)",
                  change_reason=f"Atualização — {law}"[:200] if exists else "")
    return value_json


def _bday(person, year: int) -> date | None:
    if not person.birth_date:
        return None
    return date(year, person.birth_date.month, 1)


def _granted(benefit, code: str, year: int):
    from .models import Entry

    return (Entry.objects.filter(benefit=benefit, rubric_code=code, description=f"Aniversário {year}", active=True)
            .select_related("process").first())


def _closed(benefit, comp: date) -> bool:
    from .models import PayrollRun, RunStatus

    return PayrollRun.objects.filter(payroll_group=benefit.payroll_group, competence__year=comp.year,
                                     competence__month=comp.month, kind="MENSAL",
                                     status__in=[RunStatus.FECHADA, RunStatus.PAGA]).exists()


def candidates(institution, year: int, month: int | None = None) -> dict:
    from apps.concessao.models import Benefit

    cfg = settings(institution, date(year, 12, 31)) or settings(institution)
    publico = (cfg or {}).get("publico") or ["APOSENTADORIA", "PENSAO"]
    qs = (Benefit.objects.filter(institution=institution, status="ATIVO", kind__in=publico)
          .select_related("beneficiary", "payroll_group").order_by("beneficiary__name"))
    if month:
        qs = qs.filter(beneficiary__birth_date__month=month)
    rows = []
    code = (cfg or {}).get("rubrica", RUBRIC[0])
    for b in qs[:2000]:
        e = _granted(b, code, year)
        comp = _bday(b.beneficiary, year)
        rows.append({"beneficio": str(b.pk), "nome": b.beneficiary.name, "tipo": b.get_kind_display(),
                     "folha": b.payroll_group.code, "matricula": b.registration,
                     "aniversario": b.beneficiary.birth_date.strftime("%d/%m") if b.beneficiary.birth_date else "",
                     "competencia": f"{comp:%m/%Y}" if comp else "",
                     "concedido": bool(e), "competencia_paga": f"{e.start:%m/%Y}" if e else "",
                     "processo": e.process.code if e and e.process_id else "", "valor": str(e.amount) if e else ""})
    return {"configuracao": cfg, "ano": year, "mes": month, "linhas": rows}


@transaction.atomic
def grant(institution, benefit, process, year: int) -> dict:
    from apps.protocolo.services import process_for

    from .models import Entry

    if benefit.institution_id != institution.pk:
        raise BusinessRuleError("Benefício de outra instituição.")
    process = process_for(institution, process)
    if process is None:
        raise BusinessRuleError("Informe o processo do Protocolo com o requerimento do abono.")
    comp = _bday(benefit.beneficiary, year)
    if comp is None:
        raise BusinessRuleError("Beneficiário sem data de nascimento no cadastro.")
    cfg = settings(institution, comp)
    if not cfg:
        raise BusinessRuleError("Configure o abono aniversário (valor e lei) antes de conceder.")
    if benefit.kind not in cfg.get("publico", []):
        raise BusinessRuleError(f"A lei do abono não alcança {benefit.get_kind_display().lower()}.")
    if benefit.status != "ATIVO":
        raise BusinessRuleError("O benefício não está ativo.")
    code = cfg["rubrica"]
    ensure_rubric(institution, code)
    if _granted(benefit, code, year):
        raise BusinessRuleError(f"O abono aniversário de {year} já foi concedido para este benefício.")
    pay, late = comp, False
    while _closed(benefit, pay):  # folha do mês do aniversário já fechada: paga na próxima aberta
        pay, late = date(pay.year + pay.month // 12, pay.month % 12 + 1, 1), True
    e = Entry.objects.create(institution=institution, benefit=benefit, rubric_code=code, amount=cfg["valor"],
                             start=pay, end=pay, process=process, contract=process.code,
                             description=f"Aniversário {year}",
                             notes=f"Abono aniversário {year} — {cfg.get('lei', '')}. Processo {process.code}.")
    log_event("CREATE", module=MODULE, obj=e,
              object_repr=f"Abono aniversário {year} — {benefit.beneficiary.name} — processo {process.code}",
              extra={"valor": cfg["valor"], "competencia": f"{pay:%m/%Y}", "em_atraso": late})
    return {"lancamento": str(e.pk), "competencia": f"{pay:%m/%Y}", "valor": cfg["valor"], "em_atraso": late}
