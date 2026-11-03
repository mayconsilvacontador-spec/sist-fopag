"""Relatório da folha processada (por grupo e plano), simulação de impacto e reajuste em massa (dados FICTÍCIOS)."""
from datetime import date
from decimal import Decimal

from apps.concessao.models import Benefit, BenefitEvent
from apps.folha.models import Readjustment

from .conftest import PASSWORD
from .test_fase5 import folha, person  # noqa: F401


def _cenario(inst, group):
    a = person(inst, 200000001, "Aposentada Fictícia", date(1958, 1, 10), sex=1)
    p = person(inst, 200000002, "Pensionista Fictício", date(1960, 1, 1))
    i = person(inst, 200000003, "Instituidor Fictício", date(1950, 1, 1), account=False)
    b1 = Benefit.objects.create(institution=inst, kind="APOSENTADORIA", modality=1, beneficiary=a, payroll_group=group,
                                start_date=date(2020, 1, 1), amount=Decimal("9000.00"), paridade=True, registration="A1")
    b2 = Benefit.objects.create(institution=inst, kind="PENSAO", beneficiary=p, instituidor=i, payroll_group=group,
                                start_date=date(2021, 1, 1), amount=Decimal("3000.00"), registration="P1")
    return b1, b2


def test_relatorio_da_folha_por_grupo_e_plano(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    _cenario(institution, folha)
    run = c.post("/api/v1/folha/folhas/", {"year": 2025, "month": 10, "payroll_group": str(folha.pk)}, format="json").json()
    assert c.post(f"/api/v1/folha/folhas/{run['id']}/calculate/").status_code == 200
    r = c.get("/api/v1/folha/relatorio-folha/", {"ano": 2025, "mes": 10, "grupo": "APOSENTADORIA", "plano": "FINANCEIRO"})
    assert r.status_code == 200, r.json()
    d = r.json()
    assert d["demonstrativo"]["pessoas"] == 1 and d["tipos"][0]["titulo"] == "BENEFÍCIOS COM PARIDADE"
    assert c.get("/api/v1/folha/relatorio-folha/", {"ano": 2025, "mes": 10, "grupo": "PENSAO", "plano": "PREVIDENCIARIO"}
                 ).json()["demonstrativo"]["pessoas"] == 0  # a pensão é do Plano Financeiro
    pdf = c.get("/api/v1/folha/relatorio-folha/", {"ano": 2025, "mes": 10, "grupo": "PENSAO", "formato": "pdf"})
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf" and pdf.content[:4] == b"%PDF"
    assert c.get("/api/v1/folha/relatorio-folha/", {"ano": 2025, "mes": 10, "grupo": "X"}).status_code in (400, 409)


def test_simulacao_e_reajuste_em_massa(institution, master, consulta, client_for, folha):  # noqa: F811
    c = client_for(master)
    b1, b2 = _cenario(institution, folha)
    # simulação: dois cenários, só os aposentados; nada é gravado
    r = c.post("/api/v1/folha/simulacao/", {"publico": ["APOSENTADORIA"], "percentuais": ["5", "10"]}, format="json")
    assert r.status_code == 200, r.json()
    s5, s10 = r.json()["cenarios"]
    assert s5["total"]["pessoas"] == 1 and Decimal(s5["total"]["aumento"]) == Decimal("450.00")
    assert Decimal(s10["total"]["aumento"]) == Decimal("900.00")
    # passa do teto do RGPS (8.475,55 em 2026): contribui 14% sobre o que excede — o custo líquido é menor
    assert Decimal(s5["grupos"][0]["contribuicao"]) > 0 and Decimal(s5["total"]["custo_mensal"]) < Decimal("450.00")
    b1.refresh_from_db()
    assert b1.amount == Decimal("9000.00")

    # reajuste: só os SEM paridade (a pensão), simulado e depois aplicado com senha
    body = {"alvo": "BENEFICIOS", "titulo": "Reajuste anual (fictício)", "ato": "Lei fictícia nº 1/2026", "vigencia": "2026-01",
            "percentual": "5,5", "paridade": "sem", "publico": ["APOSENTADORIA", "PENSAO"]}
    assert client_for(consulta).post("/api/v1/folha/reajustes/", body, format="json").status_code == 403
    r = c.post("/api/v1/folha/reajustes/", body, format="json")
    assert r.status_code == 201, r.json()
    rj = r.json()
    assert rj["totais"]["itens"] == 1 and rj["itens"][0]["novo"] == "3165.00"
    assert c.post(f"/api/v1/folha/reajustes/{rj['id']}/aplicar/", {"password": "errada"}, format="json").status_code in (400, 409)
    r = c.post(f"/api/v1/folha/reajustes/{rj['id']}/aplicar/", {"password": PASSWORD}, format="json")
    assert r.status_code == 200, r.json()
    b2.refresh_from_db()
    assert b2.amount == Decimal("3165.00")
    ev = BenefitEvent.objects.get(benefit=b2, kind="REAJUSTE")
    assert ev.old_values["amount"] == "3000.00" and ev.date == date(2026, 1, 1)
    assert Readjustment.objects.get(pk=rj["id"]).status == "APLICADO"
    assert c.post(f"/api/v1/folha/reajustes/{rj['id']}/aplicar/", {"password": PASSWORD}, format="json").status_code == 409


def test_reajuste_dos_ativos_pela_tabela_e_paridade(institution, master, client_for, folha):  # noqa: F811
    """Ativos: nova vigência na tabela de vencimentos (só o cargo filtrado) + aposentado com paridade do mesmo cargo."""
    from apps.cadastros.models import Ente, Organ, Position
    from apps.employment.models import EmploymentLink
    from apps.pessoal.models import SalaryScale

    c = client_for(master)
    prof = Position.objects.create(institution=institution, name="PROFESSOR I")
    outro = Position.objects.create(institution=institution, name="AUXILIAR ADMINISTRATIVO")
    SalaryScale.objects.create(institution=institution, position=prof, level="A", amount=Decimal("3000.00"), valid_from=date(2025, 1, 1))
    SalaryScale.objects.create(institution=institution, position=outro, level="A", amount=Decimal("2000.00"), valid_from=date(2025, 1, 1))
    b1, _ = _cenario(institution, folha)  # a aposentada tem paridade
    organ = Organ.objects.create(institution=institution, ente=Ente.objects.create(institution=institution, name="E"), name="Prefeitura")
    EmploymentLink.objects.create(institution=institution, person=b1.beneficiary, organ=organ, position=prof, registration="900",
                                  public_service_start=date(1990, 1, 1), ente_start=date(1990, 1, 1), position_start=date(1990, 1, 1),
                                  status="APOSENTADO", end_date=date(2019, 12, 31))
    r = c.post("/api/v1/folha/reajustes/", {"alvo": "ATIVOS", "titulo": "Piso do magistério (fictício)", "ato": "Lei fictícia 2/2026",
                                            "vigencia": "2026-02", "percentual": "10", "cargo": "professor",
                                            "estender_paridade": True}, format="json")
    assert r.status_code == 201, r.json()
    grupos = sorted(i["grupo"] for i in r.json()["itens"])
    assert grupos == ["Paridade — Aposentadorias", "Tabela de vencimentos"]  # o auxiliar administrativo fica de fora
    assert c.post(f"/api/v1/folha/reajustes/{r.json()['id']}/aplicar/", {"password": PASSWORD}, format="json").status_code == 200
    nova = SalaryScale.objects.get(position=prof, valid_from=date(2026, 2, 1))
    assert nova.amount == Decimal("3300.00")
    assert SalaryScale.objects.get(position=prof, valid_from=date(2025, 1, 1)).valid_to == date(2026, 1, 31)
    assert not SalaryScale.objects.filter(position=outro, valid_from=date(2026, 2, 1)).exists()
    b1.refresh_from_db()
    assert b1.amount == Decimal("9900.00")
