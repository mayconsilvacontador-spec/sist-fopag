"""
Reajuste em massa e SIMULAÇÃO DE IMPACTO (o prefeito pede: "quanto custa dar X% aos aposentados professores?").

Público (os mesmos filtros nos dois):
- `publico`: APOSENTADORIA, PENSAO e/ou ATIVOS;
- `planos`: FINANCEIRO, PREVIDENCIARIO, COMPRA_VIDAS (benefícios = massa da folha) — ativos: FINANCEIRO,
  PREVIDENCIARIO (efetivos, pela massa do vínculo), COMISSIONADOS, ESTAGIARIOS;
- `paridade`: "com" | "sem" | "" (todos) — só benefícios;
- `cargo` e `classe`: texto contido no cargo / classe-nível (ex.: "PROFESSOR", "CLASSE B").

Benefício: o valor mensal (`Benefit.amount`) × (1 + %). Ativos: a parte REAJUSTÁVEL do último contracheque
calculado (vencimento, adicional por tempo e lançamentos em % do vencimento — os "reflexos" do salário base);
valores fixos não mudam. Aposentado/pensionista que passa do teto do RGPS contribui sobre o excedente: a simulação
mostra o custo bruto e o líquido (descontada essa contribuição); para ativos, soma a contribuição patronal.

A SIMULAÇÃO não grava nada. O REAJUSTE grava: primeiro "simulado" (lista com valor anterior e novo), depois
"aplicado" com senha — benefício recebe o evento REAJUSTE e o novo valor (a partir da vigência); a tabela de
vencimentos recebe nova vigência (`pessoal.services.new_scale`) e os adicionais em % acompanham sozinhos.
"""
from collections import OrderedDict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

ZERO, CENT = Decimal("0"), Decimal("0.01")
BEN_PLANS = {"FINANCEIRO": "Plano Financeiro", "PREVIDENCIARIO": "Plano Previdenciário",
             "COMPRA_VIDAS": "Plano Previdenciário — Compra de Vidas"}
ACT_PLANS = {"FINANCEIRO": "Plano Financeiro", "PREVIDENCIARIO": "Plano Previdenciário", "COMISSIONADOS": "Comissionados",
             "ESTAGIARIOS": "Estagiários"}
KIND_LABEL = {"APOSENTADORIA": "Aposentadorias", "PENSAO": "Pensões", "ATIVOS": "Ativos"}
REAJUSTAVEL = {"VENCIMENTO", "ADICIONAL_TEMPO"}


def q(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _plain(v: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", v or "").encode("ascii", "ignore").decode().upper()


def _match(text: str, needle: str) -> bool:
    return not needle or _plain(needle) in _plain(text)


def _percent(v) -> Decimal:
    try:
        p = Decimal(str(v).replace(",", "."))
    except Exception:
        raise BusinessRuleError(f"Percentual inválido: {v}")
    if p <= -100 or p > 1000:
        raise BusinessRuleError("Percentual fora do razoável.")
    return p


def _benefit_link(b):
    if b.concession_id and b.concession.link_id:
        return b.concession.link
    from apps.employment.models import EmploymentLink

    return (EmploymentLink.objects.filter(person=b.instituidor or b.beneficiary).select_related("position")
            .order_by("-position_start").first())


def benefits(inst, f: dict) -> list[dict]:
    """Benefícios ativos do público: [{benefit, kind, plano, cargo, classe, base}]."""
    from apps.concessao.models import Benefit

    kinds = [k for k in f.get("publico") or [] if k in ("APOSENTADORIA", "PENSAO")]
    if not kinds:
        return []
    qs = (Benefit.objects.filter(institution=inst, status="ATIVO", kind__in=kinds)
          .select_related("payroll_group", "beneficiary", "instituidor", "concession__link__position"))
    planos = [p for p in f.get("planos") or [] if p in BEN_PLANS]
    if planos:
        qs = qs.filter(payroll_group__segment__in=planos)
    if f.get("paridade") == "com":
        qs = qs.filter(paridade=True)
    elif f.get("paridade") == "sem":
        qs = qs.filter(paridade=False)
    out = []
    for b in qs:
        link = _benefit_link(b)
        cargo = link.position.name if link else ""
        classe = link.class_level if link else ""
        if not _match(cargo, f.get("cargo", "")) or not _match(classe, f.get("classe", "")):
            continue
        out.append({"benefit": b, "kind": b.kind, "plano": b.payroll_group.segment, "cargo": cargo or "(sem cargo)",
                    "classe": classe, "nome": b.beneficiary.name, "base": b.amount})
    return out


def actives(inst, f: dict) -> list[dict]:
    """Servidores ativos do público, pelo último contracheque calculado de cada vínculo."""
    if "ATIVOS" not in (f.get("publico") or []):
        return []
    from apps.pessoal.models import ActivePayslip

    qs = (ActivePayslip.objects.filter(run__institution=inst, run__kind="MENSAL", link__status="ATIVO")
          .exclude(run__status="ABERTA")
          .select_related("link__position", "person", "run").prefetch_related("items__rubric", "items__source_entry")
          .order_by("link_id", "-run__year", "-run__month"))
    planos = [p for p in f.get("planos") or [] if p in ACT_PLANS]
    seen, out = set(), []
    for s in qs:
        if s.link_id in seen:
            continue
        seen.add(s.link_id)
        lk = s.link
        plano = ("ESTAGIARIOS" if lk.link_type == 6 else "COMISSIONADOS" if lk.link_type == 5 else s.segment)
        if planos and plano not in planos:
            continue
        if not _match(lk.position.name, f.get("cargo", "")) or not _match(lk.class_level, f.get("classe", "")):
            continue
        reaj = sum((i.amount for i in s.items.all() if i.kind == "PROVENTO" and i.rubric and (
            i.rubric.calc in REAJUSTAVEL or (i.rubric.calc == "LANCAMENTO" and i.rubric.percent_base == "VENCIMENTO"
                                             and i.source_entry_id and i.source_entry.percent))), ZERO)
        out.append({"link": lk, "kind": "ATIVOS", "plano": plano, "cargo": lk.position.name, "classe": lk.class_level,
                    "nome": s.person.name, "base": s.gross, "reajustavel": reaj or s.gross, "rpps": lk.link_type <= 4,
                    "competencia": f"{s.run.month:02d}/{s.run.year}"})
    return out


def simulate(inst, f: dict) -> dict:
    """Impacto de um ou mais percentuais (cenários) sobre o público — nada é gravado."""
    from apps.concessao.services import rgps_ceiling
    from apps.institutions.services import get_parameter

    from .tax import rate_on

    raw = f.get("percentuais") or [f.get("percentual")]
    pcts = [_percent(p) for p in raw if str(p or "").strip()]
    if not pcts:
        raise BusinessRuleError("Informe ao menos um percentual (ex.: 5 ou 3; 5; 8).")
    today = timezone.localdate()
    try:
        rate = rate_on(inst, today)
    except BusinessRuleError:
        rate = ZERO
    ceiling, _ = rgps_ceiling(inst, today)
    patronal = Decimal(str(get_parameter(inst, "arrecadacao.aliquota_patronal", today) or 0))
    if patronal > 1:
        patronal /= 100
    thirteen = Decimal("13") if f.get("anual_13", True) else Decimal("12")
    people = benefits(inst, f) + actives(inst, f)

    scenarios = []
    for p in pcts:
        fac = p / 100
        groups: "OrderedDict[tuple, dict]" = OrderedDict()
        by_cargo: dict = {}
        for x in sorted(people, key=lambda z: (list(KIND_LABEL).index(z["kind"]), z["plano"])):
            base = x["base"]
            inc = q((x.get("reajustavel", base)) * fac)
            new = base + inc
            if x["kind"] == "ATIVOS":
                # servidor efetivo: o órgão paga a patronal sobre o aumento; o servidor contribui (não é custo)
                extra = q(inc * patronal) if x["rpps"] else ZERO
                offset = q(inc * rate) if x["rpps"] else ZERO
            else:  # aposentado/pensionista: contribui só sobre o que passa do teto do RGPS
                extra = ZERO
                offset = q(max(ZERO, new - ceiling) * rate) - q(max(ZERO, base - ceiling) * rate) if ceiling else ZERO
            plano = (ACT_PLANS if x["kind"] == "ATIVOS" else BEN_PLANS).get(x["plano"], x["plano"])
            key = (KIND_LABEL[x["kind"]], plano)
            g = groups.setdefault(key, {"grupo": key[0], "plano": key[1], "pessoas": 0, "atual": ZERO, "simulado": ZERO,
                                        "aumento": ZERO, "patronal": ZERO, "contribuicao": ZERO})
            g["pessoas"] += 1
            g["atual"] += base
            g["simulado"] += new
            g["aumento"] += inc
            g["patronal"] += extra
            g["contribuicao"] += offset
            c = by_cargo.setdefault((key[0], x["cargo"]), {"grupo": key[0], "cargo": x["cargo"], "pessoas": 0,
                                                          "atual": ZERO, "aumento": ZERO})
            c["pessoas"] += 1
            c["atual"] += base
            c["aumento"] += inc
        rows = []
        for g in groups.values():
            g["custo_mensal"] = g["aumento"] + g["patronal"] - g["contribuicao"]
            g["custo_anual"] = q(g["custo_mensal"] * thirteen)
            g["percentual_folha"] = str(q(100 * g["aumento"] / g["atual"])) if g["atual"] else "0"
            rows.append({k: (str(v) if isinstance(v, Decimal) else v) for k, v in g.items()})
        tot = {k: sum((Decimal(r[k]) for r in rows), ZERO) for k in ("atual", "simulado", "aumento", "patronal",
                                                                    "contribuicao", "custo_mensal", "custo_anual")}
        tot["pessoas"] = sum(r["pessoas"] for r in rows)
        cargos = sorted(by_cargo.values(), key=lambda c: c["aumento"], reverse=True)[:25]
        scenarios.append({"percentual": str(p), "grupos": rows,
                          "total": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in tot.items()},
                          "por_cargo": [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in c.items()} for c in cargos]})
    return {"cenarios": scenarios, "pessoas": len(people), "teto_rgps": str(ceiling or ""), "aliquota_segurado": str(rate),
            "aliquota_patronal": str(patronal), "meses": int(thirteen),
            "avisos": (["Ativos: a base é o último contracheque calculado da Folha de Ativos; quem nunca teve folha "
                        "calculada não entra."] if "ATIVOS" in (f.get("publico") or []) else [])}


# ------------------------------------------------------------------ reajuste (grava)
def _first_day(v) -> date:
    try:
        d = date.fromisoformat(str(v)[:7] + "-01")
    except ValueError:
        raise BusinessRuleError("Informe a vigência (mês/ano).")
    return d


@transaction.atomic
def create(inst, user, data: dict):
    from apps.audit.services import log_event
    from apps.pessoal.models import SalaryScale

    from .models import Readjustment, ReadjustmentItem

    target = data.get("alvo")
    if target not in ("BENEFICIOS", "ATIVOS"):
        raise BusinessRuleError("Escolha o público do reajuste: benefícios ou ativos.")
    title, act = str(data.get("titulo") or "").strip(), str(data.get("ato") or "").strip()
    if not title or not act:
        raise BusinessRuleError("Informe a descrição e a lei/decreto do reajuste.")
    pct = _percent(data.get("percentual"))
    if pct == 0:
        raise BusinessRuleError("Percentual zero não reajusta nada.")
    eff = _first_day(data.get("vigencia"))
    f = {k: data.get(k) for k in ("planos", "paridade", "cargo", "classe")}
    fac = 1 + pct / 100
    from apps.protocolo.services import process_for

    r = Readjustment.objects.create(institution=inst, title=title[:150], act=act[:150], effective=eff, target=target,
                                    filters=f, percent=pct, extend_parity=bool(data.get("estender_paridade")),
                                    process=process_for(inst, data.get("processo")))
    items = []
    if target == "BENEFICIOS":
        f["publico"] = [k for k in (data.get("publico") or ["APOSENTADORIA", "PENSAO"]) if k in ("APOSENTADORIA", "PENSAO")]
        r.filters = f
        for x in benefits(inst, f):
            b = x["benefit"]
            items.append(ReadjustmentItem(institution=inst, readjustment=r, benefit=b, group=KIND_LABEL[b.kind],
                                          label=f"{x['nome']} — {x['cargo']}"[:255], old_amount=b.amount,
                                          new_amount=q(b.amount * fac)))
    else:
        scales = SalaryScale.objects.filter(institution=inst, valid_from__lte=eff).exclude(valid_to__lt=eff) \
            .select_related("position")
        for s in scales:
            if _match(s.position.name, f.get("cargo", "")) and _match(s.level, f.get("classe", "")):
                items.append(ReadjustmentItem(institution=inst, readjustment=r, scale=s, group="Tabela de vencimentos",
                                              label=f"{s.position.name} {s.level}".strip()[:255], old_amount=s.amount,
                                              new_amount=q(s.amount * fac)))
        if r.extend_parity:  # aposentados e pensionistas com paridade do mesmo cargo acompanham o reajuste dos ativos
            pf = {**f, "publico": ["APOSENTADORIA", "PENSAO"], "paridade": "com", "planos": []}
            for x in benefits(inst, pf):
                b = x["benefit"]
                items.append(ReadjustmentItem(institution=inst, readjustment=r, benefit=b, group="Paridade — " + KIND_LABEL[b.kind],
                                              label=f"{x['nome']} — {x['cargo']}"[:255], old_amount=b.amount,
                                              new_amount=q(b.amount * fac)))
    if not items:
        raise BusinessRuleError("Nenhum benefício ou tabela de vencimentos atende aos filtros.")
    ReadjustmentItem.objects.bulk_create(items)
    r.totals = {"itens": len(items), "anterior": str(sum((i.old_amount for i in items), ZERO)),
                "novo": str(sum((i.new_amount for i in items), ZERO))}
    r.save(update_fields=["filters", "totals", "updated_at"])
    log_event("CREATE", module="folha.reajuste", obj=r, object_repr=f"Reajuste {pct}% — {title}", extra=r.totals)
    return r


@transaction.atomic
def apply(r, user):
    from apps.audit.services import log_event
    from apps.concessao.models import BenefitEvent
    from apps.pessoal.services import new_scale

    from .models import PayrollRun, Readjustment

    r = Readjustment.objects.select_for_update().get(pk=r.pk)
    if r.status != "SIMULADO":
        raise BusinessRuleError("Este reajuste já foi aplicado ou cancelado.")
    items = list(r.items.select_related("benefit__payroll_group", "scale__position"))
    groups = {i.benefit.payroll_group_id for i in items if i.benefit_id}
    closed = PayrollRun.objects.filter(payroll_group_id__in=groups, kind="MENSAL", status__in=["FECHADA", "PAGA"],
                                       competence__year__gt=r.effective.year - 1).select_related("competence")
    late = [x for x in closed if (x.competence.year, x.competence.month) >= (r.effective.year, r.effective.month)]
    if late:
        raise BusinessRuleError(f"Reajuste retroativo: a folha de {late[0].competence.month:02d}/{late[0].competence.year} "
                                "já está fechada. Use uma vigência posterior e lance as diferenças em Diferenças e descontos avulsos.")
    changed = 0
    for i in items:
        if i.benefit_id:
            b = i.benefit
            if b.status != "ATIVO":
                continue
            new = q(b.amount * (1 + r.percent / 100))  # sobre o valor de hoje (pode ter mudado desde a simulação)
            BenefitEvent.objects.create(institution=r.institution, benefit=b, kind="REAJUSTE", date=r.effective,
                                        justification=r.title, act=r.act, old_values={"amount": str(b.amount)},
                                        new_values={"amount": str(new), "percentual": str(r.percent)},
                                        process=r.process)
            i.old_amount, i.new_amount = b.amount, new
            b.amount = new
            b.save(update_fields=["amount", "updated_at"])
        else:
            s = i.scale
            new_scale(r.institution, position=s.position, level=s.level, amount=i.new_amount, valid_from=r.effective,
                      legal_basis=r.act[:200])
        i.save(update_fields=["old_amount", "new_amount", "updated_at"])
        changed += 1
    r.status, r.applied_at, r.applied_by = "APLICADO", timezone.now(), user
    r.totals = {**r.totals, "aplicados": changed}
    r.save(update_fields=["status", "applied_at", "applied_by", "totals", "updated_at"])
    log_event("APPROVE", module="folha.reajuste", obj=r, object_repr=f"Reajuste {r.percent}% aplicado — {r.title}",
              extra={"aplicados": changed, "vigencia": r.effective.isoformat(), "ato": r.act})
    return r
