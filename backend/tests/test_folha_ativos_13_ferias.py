"""Folha de Ativos: 1/3 de férias, adiantamento e 13º salário, rescisão (13º proporcional e férias indenizadas).
Dados FICTÍCIOS."""
from datetime import date
from decimal import Decimal

from apps.cadastros.models import Ente, Organ, Position
from apps.employment.models import EmploymentLink, FunctionalEvent
from apps.folha.tax import IrTable, compute_ir
from apps.institutions.services import set_parameter
from apps.pessoal.models import ActiveEntry, ActivePayslip, ActiveRubric
from apps.pessoal.services import ensure_default_rubrics

from .test_fase5 import folha, person  # noqa: F401

URL = "/api/v1/ativos"


def _cenario(inst):
    set_parameter(inst, "arrecadacao.aliquota_patronal", "0.24", date(2025, 9, 1))
    organ = Organ.objects.create(institution=inst, ente=Ente.objects.create(institution=inst, name="Município"),
                                 name="Prefeitura (fictícia)")
    pos = Position.objects.create(institution=inst, name="AGENTE FICTÍCIO")
    ensure_default_rubrics(inst)
    rub = {r.code: r for r in ActiveRubric.objects.filter(institution=inst)}

    def link(n, reg, salary, tipo=1, end=None):
        return EmploymentLink.objects.create(
            institution=inst, person=person(inst, 430000001 + n, f"Pessoa Fictícia {reg}", date(1985, 1, 1)), organ=organ,
            position=pos, registration=reg, link_type=tipo, regime="ESTATUTARIO" if tipo < 5 else "CELETISTA",
            public_service_start=date(2025, 3, 1), ente_start=date(2025, 3, 1), position_start=date(2025, 3, 1),
            base_salary=Decimal(salary), segment="PREVIDENCIARIO", end_date=end)

    a = link(0, "7001", "3000.00")
    # gratificação permanente (entra na base do 13º/férias) e horas extras do mês (não entram)
    ActiveEntry.objects.create(institution=inst, link=a, rubric=rub["1010"], amount=Decimal("300.00"), start=date(2026, 1, 1))
    ActiveEntry.objects.create(institution=inst, link=a, rubric=rub["1012"], amount=Decimal("200.00"),
                               start=date(2026, 1, 1), end=date(2026, 1, 1))
    estag = link(1, "7002", "1000.00", tipo=6)
    return organ, a, estag


def _slip(run_id, reg):
    s = ActivePayslip.objects.get(run_id=run_id, registration=reg)
    return s, {i.rubric.calc: i.amount for i in s.items.select_related("rubric")}


def _run(c, organ, ano, mes, **extra):
    r = c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": ano, "mes": mes, **extra}, format="json")
    assert r.status_code == 201, r.json()
    run = r.json()
    calc = c.post(f"{URL}/folhas/{run['id']}/calcular/")
    assert calc.status_code == 200, calc.json()
    return calc.json()


def test_terco_de_ferias_na_folha_mensal(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    organ, a, estag = _cenario(institution)
    for lk in (a, estag):
        FunctionalEvent.objects.create(institution=institution, link=lk, event_type="FERIAS", start_date=date(2026, 1, 10),
                                       end_date=date(2026, 2, 8), days=30, description="Férias (fictício)")
    run = _run(c, organ, 2026, 1)
    s, it = _slip(run["id"], "7001")
    assert it["TERCO_FERIAS"] == Decimal("1100.00")  # (3.000 + 300) ÷ 3 — horas extras fora da base
    assert s.memory["ferias"]["remuneracao"] == "3300.00"
    assert s.rpps_base == Decimal("3300.00") and it["CONTRIB_RPPS"] == Decimal("462.00")  # 1/3 sem RPPS (Tema 163)
    assert "TERCO_FERIAS" not in _slip(run["id"], "7002")[1]  # estagiário: recesso, sem 1/3
    # fevereiro: as férias começaram em janeiro — não paga de novo
    c.post(f"{URL}/folhas/{run['id']}/conferir/")
    c.post(f"{URL}/folhas/{run['id']}/fechar/")
    fev = _run(c, organ, 2026, 2)
    assert "TERCO_FERIAS" not in _slip(fev["id"], "7001")[1]


def test_adiantamento_e_decimo_terceiro(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    organ, a, estag = _cenario(institution)
    adi = _run(c, organ, 2026, 6, tipo="ADIANTAMENTO_13", percentual="50")
    assert adi["kind"] == "ADIANTAMENTO_13" and adi["totals"]["servidores"] == 1  # estagiário não tem 13º
    s, it = _slip(adi["id"], "7001")
    assert it == {"DECIMO_TERCEIRO": Decimal("1650.00")} and s.net == Decimal("1650.00")  # sem descontos
    assert c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": 2026, "mes": 7, "tipo": "ADIANTAMENTO_13"},
                  format="json").status_code == 409  # um adiantamento por ano
    c.post(f"{URL}/folhas/{adi['id']}/conferir/")
    c.post(f"{URL}/folhas/{adi['id']}/fechar/")

    dec = _run(c, organ, 2026, 12, tipo="DECIMO")
    s, it = _slip(dec["id"], "7001")
    assert it["DECIMO_TERCEIRO"] == Decimal("3300.00") and it["ADIANTAMENTO_13"] == Decimal("1650.00")
    assert it["CONTRIB_13"] == Decimal("462.00")  # 14% sobre o 13º inteiro
    ir = compute_ir(IrTable.load(institution, date(2026, 12, 1)), taxable=Decimal("3300.00"), pension_income=Decimal(0),
                    contribution=Decimal("462.00"), dependents=0, alimony=Decimal(0), over_65=False, molestia=False,
                    decimo=True)
    assert it.get("IRRF_13", Decimal(0)) == ir.tax
    assert s.net == Decimal("3300.00") - Decimal("1650.00") - Decimal("462.00") - ir.tax
    assert s.rpps_base == Decimal("3300.00") and s.employer_contribution == Decimal("792.00")
    assert Decimal(dec["totals"]["contribuicao_servidor"]) == Decimal("462.00")
    # a folha mensal de dezembro convive com a do 13º
    assert c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": 2026, "mes": 12}, format="json").status_code == 201


def test_rescisao_com_13_proporcional_e_ferias_indenizadas(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    organ, a, estag = _cenario(institution)
    a.end_date, a.end_reason, a.status = date(2026, 4, 15), "Exoneração a pedido (fictício)", "EXONERADO"
    a.save()
    ActiveEntry.objects.filter(link=a).delete()
    run = _run(c, organ, 2026, 4)
    s, it = _slip(run["id"], "7001")
    assert it["VENCIMENTO"] == Decimal("1500.00")  # 15 dias
    assert it["DECIMO_TERCEIRO"] == Decimal("1000.00")  # 4/12 de 3.000 (abril com 15 dias conta)
    # 1 período completo (30 dias) + 2 meses do período em curso (5 dias) = 35 dias × 100 × 4/3
    assert it["FERIAS_INDENIZADAS"] == Decimal("4666.67")
    assert s.memory["rescisao"]["ferias"]["vencidas"] == "30"
    assert it["CONTRIB_RPPS"] == Decimal("210.00")  # mês: 14% de 1.500 (indenização fora da base)
    assert it["CONTRIB_13"] == Decimal("140.00")  # 14% do 13º proporcional
    assert s.rpps_base == Decimal("1500.00") and any("Rescisão" in w for w in s.warnings)
    # quem saiu no ano não entra na folha do 13º de dezembro
    dec = _run(c, organ, 2026, 12, tipo="DECIMO")
    assert dec["totals"]["servidores"] == 0


def test_ferias_pela_planilha_de_variaveis(institution, master, client_for, folha):  # noqa: F811
    import io

    import openpyxl

    c = client_for(master)
    organ, a, estag = _cenario(institution)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "VARIAVEIS"
    ws.append(["MATRICULA", "CODIGO_RUBRICA", "DIAS", "DATA_INICIO", "PROCESSO"])
    ws.append(["7001", "1021", "15", "05/03/2026", "55/2026"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "ferias.xlsx"
    r = c.post(f"{URL}/lancamentos/importar-variaveis/", {"file": buf, "ano": 2026, "mes": 3, "confirmar": "1"}).json()
    assert r["gravado"] and r["ferias"] == 1, r
    ev = FunctionalEvent.objects.get(link=a, event_type="FERIAS")
    assert (ev.start_date, ev.end_date, ev.days) == (date(2026, 3, 5), date(2026, 3, 19), 15)
    run = _run(c, organ, 2026, 3)
    assert _slip(run["id"], "7001")[1]["TERCO_FERIAS"] == Decimal("550.00")  # 3.300 ÷ 3 × 15/30
