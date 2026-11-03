"""Prioridade 2 da folha: ato ligado a processo do Protocolo e abono aniversário (dados FICTÍCIOS)."""
from datetime import date
from decimal import Decimal

from django.utils import timezone

from apps.concessao.models import Benefit
from apps.folha.models import Entry, PayrollEntry

from .conftest import PASSWORD  # noqa: F401
from .test_fase5 import folha, person  # noqa: F401


def proc(inst, n, person=None, subject="Requerimento (fictício)"):
    from apps.protocolo.models import Process, ProcessType, Sector

    sector = Sector.objects.get_or_create(institution=inst, code="BEN", defaults={"name": "Benefícios"})[0]
    ptype = ProcessType.objects.get_or_create(institution=inst, name="Requerimento")[0]
    return Process.objects.create(institution=inst, number=n, year=2026, process_type=ptype, subject=subject,
                                  interested=person, interested_name=person.name if person else "Interessado",
                                  current_sector=sector, opened_at=timezone.now(), opened_date=date(2026, 1, 5),
                                  deadline_days=30, due_date=date(2026, 2, 5))


def _benefit(inst, group, n=1, birth=date(1955, 3, 20)):
    p = person(inst, 440000000 + n, f"Aposentada Fictícia {n}", birth, sex=1)
    return Benefit.objects.create(institution=inst, kind="APOSENTADORIA", modality=1, beneficiary=p, payroll_group=group,
                                  start_date=date(2020, 1, 1), amount=Decimal("4000.00"), registration=f"A{n}")


def test_lancamento_ligado_ao_processo(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    b = _benefit(institution, folha)
    p = proc(institution, 7, b.beneficiary)
    r = c.post("/api/v1/folha/diferencas/", {"benefit": str(b.pk), "rubric_code": "0050", "amount": "150.00",
                                             "start": "2026-01-01", "end": "2026-01-01", "process": str(p.pk)}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["process_code"] == "000007/2026"
    # processo de outra instituição é recusado
    from apps.institutions.models import Institution

    outra = Institution.objects.create(name="Outro RPPS fictício", short_name="OUTRO")
    p2 = proc(outra, 8)
    r = c.post("/api/v1/folha/diferencas/", {"benefit": str(b.pk), "rubric_code": "0050", "amount": "1.00",
                                             "start": "2026-01-01", "process": str(p2.pk)}, format="json")
    assert r.status_code == 400
    # reajuste em massa ligado ao processo (o evento do benefício também)
    r = c.post("/api/v1/folha/reajustes/", {"alvo": "BENEFICIOS", "titulo": "Reajuste (fictício)", "ato": "Lei fictícia 9/2026",
                                            "vigencia": "2026-03", "percentual": "2", "paridade": "todos",
                                            "processo": "7/2026"}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["processo_codigo"] == "000007/2026"
    assert c.post(f"/api/v1/folha/reajustes/{r.json()['id']}/aplicar/", {"password": PASSWORD}, format="json").status_code == 200
    assert b.events.get(kind="REAJUSTE").process_id == p.pk


def test_abono_aniversario(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    b = _benefit(institution, folha)  # aniversário em março
    url = "/api/v1/folha/abono-aniversario/"
    p = proc(institution, 11, b.beneficiary, "Abono aniversário (fictício)")
    assert c.post(f"{url}conceder/", {"beneficio": str(b.pk), "processo": str(p.pk), "ano": 2026},
                  format="json").status_code == 409  # sem configuração
    cfg = c.post(f"{url}configurar/", {"valor": "300,00", "lei": "Lei fictícia nº 100/2020", "vigencia": "2020-01"},
                 format="json")
    assert cfg.status_code == 200, cfg.json()
    assert cfg.json() == {"valor": "300.00", "rubrica": "0060", "publico": ["APOSENTADORIA", "PENSAO"],
                          "lei": "Lei fictícia nº 100/2020"}
    assert c.post(f"{url}conceder/", {"beneficio": str(b.pk), "ano": 2026}, format="json").status_code == 409  # sem processo
    r = c.post(f"{url}conceder/", {"beneficio": str(b.pk), "processo": "11/2026", "ano": 2026}, format="json")
    assert r.status_code == 201, r.json()
    assert r.json()["competencia"] == "03/2026" and not r.json()["em_atraso"]
    assert c.post(f"{url}conceder/", {"beneficio": str(b.pk), "processo": "11/2026", "ano": 2026},
                  format="json").status_code == 409  # um por ano
    lista = c.get(url, {"ano": 2026, "mes": 3}).json()
    assert lista["linhas"][0]["concedido"] and lista["linhas"][0]["processo"] == "000011/2026"
    assert c.get(url, {"ano": 2026, "mes": 4}).json()["linhas"] == []

    # paga só em março, uma vez
    def run(month):
        rid = c.post("/api/v1/folha/folhas/", {"year": 2026, "month": month, "payroll_group": str(folha.pk)},
                     format="json").json()["id"]
        for step in ("calculate", "check", "close"):
            assert c.post(f"/api/v1/folha/folhas/{rid}/{step}/").status_code == 200
        return {i.code: i.amount for i in PayrollEntry.objects.get(run_id=rid, benefit=b).items.all()}

    assert "0060" not in run(1) and "0060" not in run(2)
    assert run(3)["0060"] == Decimal("300.00")
    assert "0060" not in run(4)
    # aniversário cujo mês já fechou: vai para a próxima competência aberta
    b2 = _benefit(institution, folha, n=2, birth=date(1950, 2, 10))
    r = c.post(f"{url}conceder/", {"beneficio": str(b2.pk), "processo": str(proc(institution, 12, b2.beneficiary).pk),
                                   "ano": 2026}, format="json").json()
    assert r["competencia"] == "05/2026" and r["em_atraso"]
    assert Entry.objects.get(benefit=b2).process.code == "000012/2026"


def _run(c, group, month, year=2026):
    rid = c.post("/api/v1/folha/folhas/", {"year": year, "month": month, "payroll_group": str(group.pk)},
                 format="json").json()["id"]
    for step in ("calculate", "check", "close"):
        r = c.post(f"/api/v1/folha/folhas/{rid}/{step}/")
        assert r.status_code == 200, r.json()
    return rid


def test_diferencas_de_decisao_judicial_em_beneficio_importado(institution, master, client_for, folha):  # noqa: F811
    """Benefício importado (sem concessão no SIST): o sistema anterior pagou até 12/2025; o SIST pagou 01 a 03/2026.
    Decisão judicial: R$ 4.400,00 desde 11/2025."""
    from apps.folha.models import Difference

    c = client_for(master)
    b = _benefit(institution, folha)
    for m in (1, 2, 3):
        _run(c, folha, m)
    url = "/api/v1/folha/diferencas-beneficio/"
    body = {"beneficio": str(b.pk), "valor_novo": "4.400,00", "inicio": "2025-11", "valor_anterior": "4000"}
    sim = c.post(f"{url}simular/", body, format="json")
    assert sim.status_code == 200, sim.json()
    s = sim.json()
    # 11 e 12/2025 (sistema anterior) + 13º/2025 (2/12 de 400) + 01 a 03/2026 (SIST)
    assert [x["competencia"] for x in s["meses"]] == ["2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2025-13"]
    assert s["total"] == "2066.67" and s["incluir_em"] == "04/2026"
    assert not Difference.objects.exists()  # simular não grava
    p = proc(institution, 21, b.beneficiary, "Cumprimento de decisão judicial (fictício)")
    assert c.post(url, {**body, "origem": "JUDICIAL", "motivo": "curto"}, format="json").status_code == 409
    r = c.post(url, {**body, "origem": "JUDICIAL", "motivo": "Sentença fictícia nº 123 — revisão do provento",
                     "processo": str(p.pk)}, format="json")
    assert r.status_code == 201, r.json()
    # o valor do benefício muda pela revisão; aqui só as diferenças
    b.amount = Decimal("4400.00")
    b.save()
    rid = c.post("/api/v1/folha/folhas/", {"year": 2026, "month": 4, "payroll_group": str(folha.pk)}, format="json").json()["id"]
    c.post(f"/api/v1/folha/folhas/{rid}/calculate/")
    e = PayrollEntry.objects.get(run_id=rid, benefit=b)
    items = {(i.code, i.name): i.amount for i in e.items.all()}
    cur = [v for (code, name), v in items.items() if "Diferenças" in name and "anteriores" not in name]
    prev = [v for (code, name), v in items.items() if "anos anteriores" in name]
    assert cur == [Decimal("1200.00")] and prev == [Decimal("866.67")]
    assert any(i.rubric.calc == "IRRF_RRA" for i in e.items.all()) or e.memory.get("rra")
    for step in ("check", "close"):
        c.post(f"/api/v1/folha/folhas/{rid}/{step}/")
    d = Difference.objects.get()
    assert d.status == "PAGA" and str(d.paid_run_id) == rid
    # reabrir abril devolve a diferença para "a pagar"; fechar de novo marca paga
    r = c.post(f"/api/v1/folha/folhas/{rid}/reopen/", {"justification": "Conferência de teste fictício"}, format="json")
    assert r.status_code == 200, r.json()
    d.refresh_from_db()
    assert d.status == "PENDENTE"
    c.post(f"/api/v1/folha/folhas/{rid}/close/")
    d.refresh_from_db()
    assert d.status == "PAGA"
    # maio: não paga de novo
    rid5 = _run(c, folha, 5)
    assert not any("Diferenças" in i.name for i in PayrollEntry.objects.get(run_id=rid5, benefit=b).items.all())


def test_reducao_vira_reposicao_e_revisao_gera_diferencas(institution, master, client_for, folha):  # noqa: F811
    from apps.concessao.models import Concession
    from apps.folha.diferencas import from_revision

    c = client_for(master)
    b = _benefit(institution, folha)
    for m in (1, 2):
        _run(c, folha, m)
    # determinação do TCE: valor menor desde 01/2026 → reposição de 2 × 400
    p = proc(institution, 31, b.beneficiary, "Determinação do TCE (fictício)")
    r = c.post("/api/v1/folha/diferencas-beneficio/", {"beneficio": str(b.pk), "valor_novo": "3600", "inicio": "2026-01",
                                                       "origem": "TCE", "motivo": "Acórdão fictício — redução do provento",
                                                       "processo": str(p.pk)}, format="json")
    assert r.status_code == 201 and r.json()["total"] == "-800.00", r.json()
    b.amount = Decimal("3600.00")
    b.save()
    rid = _run(c, folha, 3)
    rep = [i for i in PayrollEntry.objects.get(run_id=rid, benefit=b).items.all() if i.code == "0401"]
    assert rep and rep[0].amount == Decimal("800.00") and rep[0].kind == "DESCONTO"

    # revisão implantada com efeito em 02/2026 (folhas até 03 fechadas): diferenças criadas sozinhas
    b2 = _benefit(institution, folha, n=3)
    rid4 = c.post("/api/v1/folha/folhas/", {"year": 2026, "month": 4, "payroll_group": str(folha.pk)}, format="json").json()["id"]
    assert rid4  # abril aberta
    pr = proc(institution, 41, b2.beneficiary, "Revisão (fictício)")
    rev = Concession.objects.create(institution=institution, process=pr, kind="REVISAO", person=b2.beneficiary,
                                    revised_benefit=b2, stage="PUBLICADO", total=Decimal("4100.00"),
                                    validity_date=date(2026, 2, 1), revision_reason="Correção do cálculo (fictício)",
                                    calculation={"origem": "REVISAO"})
    d = from_revision(rev, Decimal("4000.00"))
    # b2 não estava nas folhas do SIST (criado depois): 02 e 03/2026 pelo valor anterior informado → 2 × 100
    d.refresh_from_db()
    assert d.total == Decimal("200.00") and d.pay_from == date(2026, 4, 1) and d.concession_id == rev.pk


def test_conferencia_com_o_sistema_anterior(institution, master, consulta, client_for, folha):  # noqa: F811
    import io

    import openpyxl

    from apps.pessoal.models import FinancialLine

    c = client_for(master)
    b1, b2 = _benefit(institution, folha, n=1), _benefit(institution, folha, n=2)
    esquecido = person(institution, 449999999, "Beneficiário Esquecido Fictício", date(1950, 1, 1))
    rid = c.post("/api/v1/folha/folhas/", {"year": 2026, "month": 3, "payroll_group": str(folha.pk)}, format="json").json()["id"]
    c.post(f"/api/v1/folha/folhas/{rid}/calculate/")
    e1 = PayrollEntry.objects.get(run_id=rid, benefit=b1)
    irrf = sum((i.amount for i in e1.items.all() if i.rubric.calc == "IRRF"), Decimal(0))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["CPF", "MATRICULA", "COMPETENCIA", "TIPO_FOLHA", "CODIGO", "RUBRICA", "NATUREZA", "CLASSIFICACAO", "VALOR"])
    for p, reg, net in ((b1.beneficiary, "A1", "4000,00"), (b2.beneficiary, "A2", "3990,00"), (esquecido, "X9", "1500,00")):
        ws.append([p.cpf, reg, "03/2026", "MENSAL", "1", "PROVENTOS", "P", "", net])
    ws.append([b1.beneficiary.cpf, "A1", "03/2026", "MENSAL", "50", "IMPOSTO DE RENDA", "D", "IRRF", str(irrf).replace(".", ",")])
    ws.append([b2.beneficiary.cpf, "A2", "03/2026", "MENSAL", "50", "IMPOSTO DE RENDA", "D", "", str(irrf).replace(".", ",")])
    buf = io.BytesIO()
    wb.save(buf)

    def up(confirmar):
        f = io.BytesIO(buf.getvalue())
        f.name = "anterior.xlsx"
        return c.post("/api/v1/folha/folhas/importar-anterior/", {"file": f, **({"confirmar": "1"} if confirmar else {})})

    assert client_for(consulta).get(f"/api/v1/folha/folhas/{rid}/conferencia-anterior/").status_code in (200, 403)
    r = up(False).json()
    assert r["total_erros"] == 0 and not r["gravado"], r
    r = up(True).json()
    assert r["gravado"] and r["incluidas"] == 5
    assert not FinancialLine.objects.exists()  # não mistura com a ficha financeira dos ativos
    conf = c.get(f"/api/v1/folha/folhas/{rid}/conferencia-anterior/").json()
    by = {x["beneficiario"]: x for x in conf["linhas"]}
    assert by[b1.beneficiary.name]["situacao"] == "OK"
    assert by[b2.beneficiary.name]["situacao"] == "DIVERGE" and by[b2.beneficiary.name]["diferencas"]["proventos"] == "10.00"
    assert conf["iguais"] == 1 and conf["com_diferenca"] == 1
    assert [x["beneficiario"] for x in conf["so_no_anterior"]] == ["Beneficiário Esquecido Fictício"]
    assert up(True).json()["atualizadas"] == 5  # repetir não duplica
