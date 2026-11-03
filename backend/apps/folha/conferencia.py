"""
CONFERÊNCIA DA FOLHA DE BENEFÍCIOS COM O SISTEMA ANTERIOR (folha paralela), beneficiário por beneficiário.

1. `import_lines`: contracheques do sistema anterior numa planilha (mesmo leiaute da ficha financeira: CPF, MATRICULA,
   COMPETENCIA, TIPO_FOLHA, CODIGO, RUBRICA, NATUREZA, CLASSIFICACAO, VALOR) → `LegacyPayrollLine` (só para conferir;
   repetir o arquivo atualiza). Conferir → gravar (tudo ou nada).
2. `compare(run)`: para cada contracheque da folha calculada, proventos, descontos, líquido, contribuição e IRRF do
   SIST × sistema anterior (os códigos de rubrica dos dois sistemas são diferentes: a conta é pelos totais e pela
   classificação). Também lista quem está no arquivo antigo e NÃO está na folha do SIST (beneficiário esquecido).
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.core.validators import only_digits

from .models import LegacyPayrollLine, PayrollEntry

ZERO = Decimal("0.00")
TOL = Decimal("0.01")
REQUIRED = {"CPF", "COMPETENCIA", "CODIGO", "RUBRICA", "NATUREZA", "VALOR"}


def template_xlsx() -> bytes:
    import io

    import openpyxl
    from openpyxl.styles import Font

    from apps.pessoal.ficha import COLUMNS

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CONTRACHEQUES"
    ws.append([c for c, _ in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.append(["52998224725", "1234", "03/2026", "MENSAL", "001", "PROVENTOS DE APOSENTADORIA", "P", "", "4000,00"])
    ws.append(["52998224725", "1234", "03/2026", "MENSAL", "501", "IRRF", "D", "IRRF", "180,25"])
    for col in range(1, len(COLUMNS) + 1):
        for r in range(2, 2001):
            ws.cell(row=r, column=col).number_format = "@"
    ajuda = wb.create_sheet("AJUDA")
    for c, h in COLUMNS:
        ajuda.append([c, h])
    ajuda.append([])
    ajuda.append(["", "Uma linha por rubrica de cada contracheque do sistema anterior (apague as 2 linhas de exemplo)."])
    ajuda.column_dimensions["B"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _benefit_for(inst, person, reg: str):
    from apps.concessao.models import Benefit

    qs = Benefit.objects.filter(institution=inst, beneficiary=person)
    if reg:
        b = qs.filter(registration=reg).first()
        if b:
            return b
    return qs.first() if qs.count() == 1 else None


def import_lines(institution, content: bytes, file_name: str, *, apply: bool) -> dict:
    from apps.people.importers.sprev import _dec, _s, read_table
    from apps.people.models import Person
    from apps.pessoal.ficha import _comp, suggest_category

    try:
        rows = read_table(content, file_name)
    except Exception as exc:  # noqa: BLE001
        raise BusinessRuleError("Não foi possível ler o arquivo (Excel .xlsx ou CSV).") from exc
    if not rows:
        raise BusinessRuleError("Arquivo vazio.")
    missing = REQUIRED - set(rows[0].keys())
    if missing:
        raise BusinessRuleError(f"Colunas obrigatórias ausentes: {', '.join(sorted(missing))}. Baixe o modelo.")
    people, created, updated, errors, comps, persons = {}, 0, 0, [], set(), set()
    with transaction.atomic():
        for i, row in enumerate(rows, start=2):
            try:
                cpf = only_digits(_s(row.get("CPF"))).zfill(11)
                if cpf not in people:
                    people[cpf] = Person.objects.filter(institution=institution, cpf=cpf).first()
                p = people[cpf]
                if p is None:
                    raise ValueError("CPF não está no cadastro")
                reg = _s(row.get("MATRICULA"))
                reg = reg[:-2] if reg.endswith(".0") else reg
                kind = (_s(row.get("TIPO_FOLHA")).upper() or "MENSAL")
                kind = {"13": "DECIMO", "13O": "DECIMO", "DECIMO TERCEIRO": "DECIMO"}.get(kind, kind)
                if kind not in ("MENSAL", "DECIMO"):
                    raise ValueError(f"TIPO_FOLHA {kind}: só MENSAL ou DECIMO na folha de benefícios")
                nat = {"P": "PROVENTO", "D": "DESCONTO", "B": "BASE"}.get(_s(row.get("NATUREZA")).upper()[:1])
                if nat is None:
                    raise ValueError("NATUREZA deve ser P, D ou B")
                code, name = _s(row.get("CODIGO"))[:20], _s(row.get("RUBRICA"))[:120]
                if not code or not name:
                    raise ValueError("CODIGO e RUBRICA são obrigatórios")
                amount = _dec(row.get("VALOR"))
                if amount is None:
                    raise ValueError("VALOR não informado")
                cat = _s(row.get("CLASSIFICACAO")).upper() or suggest_category(name, nat)
                cat = cat if cat in ("CONTRIB_RPPS", "IRRF") else ""
                comp = _comp(row.get("COMPETENCIA"))
                _, c = LegacyPayrollLine.objects.update_or_create(
                    person=p, registration=reg, competence=comp, payroll_kind=kind, code=code,
                    defaults={"institution": institution, "benefit": _benefit_for(institution, p, reg), "name": name,
                              "nature": nat, "category": cat, "amount": abs(amount), "file_name": file_name[:255]})
                created += int(c)
                updated += int(not c)
                comps.add(comp)
                persons.add(p.pk)
            except (ValueError, BusinessRuleError) as exc:
                if len(errors) < 300:
                    errors.append({"linha": i, "mensagem": str(exc)})
        out = {"linhas": len(rows), "incluidas": created, "atualizadas": updated, "erros": errors,
               "total_erros": len(rows) - created - updated, "beneficiarios": len(persons),
               "periodo": [min(comps).strftime("%m/%Y"), max(comps).strftime("%m/%Y")] if comps else None}
        out["gravado"] = bool(apply and not out["total_erros"])
        if not out["gravado"]:
            transaction.set_rollback(True)
        else:
            log_event("CREATE", module="folha.conferencia", object_repr=f"Folha do sistema anterior (conferência): {file_name}",
                      extra={k: out[k] for k in ("incluidas", "atualizadas", "beneficiarios")})
    if apply and out["total_erros"]:
        out["mensagem"] = "Há linhas com erro: nada foi gravado. Corrija e envie de novo."
    return out


def compare(run) -> dict:
    comp = date(run.competence.year, run.competence.month, 1)
    kind = "DECIMO" if run.kind == "DECIMO" else "MENSAL"
    legacy = defaultdict(list)
    for ln in (LegacyPayrollLine.objects.filter(institution=run.institution, competence=comp, payroll_kind=kind)
               .select_related("person", "benefit")):
        if ln.benefit_id and ln.benefit.payroll_group_id != run.payroll_group_id:
            continue
        legacy[(ln.person_id, ln.benefit_id)].append(ln)
    rows, ok, diverge, without = [], 0, 0, 0
    used = set()
    entries = (PayrollEntry.objects.filter(run=run).select_related("beneficiary", "benefit")
               .prefetch_related("items__rubric").order_by("beneficiary__name"))
    for e in entries:
        key = (e.beneficiary_id, e.benefit_id)
        lines = legacy.get(key) or legacy.get((e.beneficiary_id, None)) or []
        used.add(key if key in legacy else (e.beneficiary_id, None))
        sist = {"proventos": e.gross, "descontos": e.discounts, "liquido": e.net,
                "contribuicao": sum((i.amount for i in e.items.all() if i.rubric and i.rubric.calc in ("CONTRIB_RPPS", "CONTRIB_13")), ZERO),
                "irrf": sum((i.amount for i in e.items.all() if i.rubric and i.rubric.calc in ("IRRF", "IRRF_13", "IRRF_RRA")), ZERO)}
        base = {"beneficiario": e.beneficiary.name, "matricula": e.benefit.registration,
                "sist": {k: str(v) for k, v in sist.items()}}
        if not lines:
            without += 1
            rows.append({**base, "situacao": "SEM_ANTERIOR", "anterior": None, "diferencas": {}, "rubricas_anterior": []})
            continue
        old = {"proventos": sum((x.amount for x in lines if x.nature == "PROVENTO"), ZERO),
               "descontos": sum((x.amount for x in lines if x.nature == "DESCONTO"), ZERO),
               "contribuicao": sum((x.amount for x in lines if x.nature == "DESCONTO" and x.category == "CONTRIB_RPPS"), ZERO),
               "irrf": sum((x.amount for x in lines if x.nature == "DESCONTO" and x.category == "IRRF"), ZERO)}
        old["liquido"] = old["proventos"] - old["descontos"]
        diffs = {k: str(sist[k] - old[k]) for k in sist if abs(sist[k] - old[k]) >= TOL}
        status = "OK" if not diffs else "DIVERGE"
        ok += status == "OK"
        diverge += status == "DIVERGE"
        rows.append({**base, "situacao": status, "anterior": {k: str(v) for k, v in old.items()}, "diferencas": diffs,
                     "rubricas_anterior": [{"codigo": x.code, "rubrica": x.name, "natureza": x.nature, "valor": str(x.amount)}
                                           for x in sorted(lines, key=lambda x: (x.nature, x.code))]})
    only_old = []
    for key, lines in legacy.items():
        if key in used:
            continue
        p = lines[0].person
        old_net = (sum((x.amount for x in lines if x.nature == "PROVENTO"), ZERO)
                   - sum((x.amount for x in lines if x.nature == "DESCONTO"), ZERO))
        only_old.append({"beneficiario": p.name, "matricula": lines[0].registration, "liquido_anterior": str(old_net)})
    rows.sort(key=lambda r: ({"DIVERGE": 0, "SEM_ANTERIOR": 1, "OK": 2}[r["situacao"]], r["beneficiario"]))
    tot = lambda rs, side: str(sum((Decimal(r[side]["liquido"]) for r in rs if r.get(side)), ZERO))  # noqa: E731
    return {"competencia": f"{comp:%m/%Y}", "folha": run.payroll_group.code, "tipo": kind,
            "conferidos": ok + diverge, "iguais": ok, "com_diferenca": diverge, "sem_anterior": without,
            "so_no_anterior": sorted(only_old, key=lambda r: r["beneficiario"]),
            "liquido_sist": tot(rows, "sist"), "liquido_anterior": tot(rows, "anterior"), "linhas": rows}
