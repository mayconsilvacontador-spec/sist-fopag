"""Pagamento da folha dos ativos: relação de crédito, conta do ÓRGÃO (sem plano do RPPS), lote → CNAB 240 → folha PAGA.
Dados FICTÍCIOS."""
from datetime import date
from decimal import Decimal

from apps.cadastros.models import Bank, Ente, Organ, Position
from apps.employment.models import EmploymentLink
from apps.people.models import BankAccount, Person
from apps.pessoal.models import ActiveRun

from .test_fase7 import base  # noqa: F401 (CNPJ da instituição, IRRF, teto, financeiro)

URL = "/api/v1/ativos"


def _cenario(inst, bank):
    organ = Organ.objects.create(institution=inst, ente=Ente.objects.create(institution=inst, name="Município"),
                                 name="Prefeitura Fictícia", cnpj="11444777000161")
    pos = Position.objects.create(institution=inst, name="CARGO FICTÍCIO")
    for i, (cpf, name, conta) in enumerate([("52998224725", "Servidora Com Conta", "1111"),
                                            ("11144477735", "Servidor Sem Conta", None)]):
        p = Person.objects.create(institution=inst, cpf=cpf, name=name, birth_date=date(1980, 1, 1), sex=2)
        if conta:
            BankAccount.objects.create(institution=inst, person=p, bank=bank, branch="1234", branch_digit="5",
                                       account=conta, account_digit="6", valid_from=date(2020, 1, 1))
        EmploymentLink.objects.create(institution=inst, person=p, organ=organ, position=pos, registration=f"80{i}",
                                      public_service_start=date(2024, 1, 1), ente_start=date(2024, 1, 1),
                                      position_start=date(2024, 1, 1), base_salary=Decimal("3000.00"))
    return organ


def test_pagamento_da_folha_dos_ativos(institution, master, client_for, base):  # noqa: F811
    c = client_for(master)
    organ = _cenario(institution, base["bb"])
    run = c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": 2025, "mes": 10}, format="json").json()
    for step in ("calcular", "conferir", "fechar"):
        assert c.post(f"{URL}/folhas/{run['id']}/{step}/").status_code == 200
    cred = c.get(f"{URL}/folhas/{run['id']}/credito/").json()
    assert [r["banco"] for r in cred] == ["001", ""]  # sem conta: fica no fim da relação

    # conta da folha dos ativos = do órgão, sem plano; conta de plano do RPPS não paga ativos
    contas = "/api/v1/financeiro/contas/"
    body = {"bank": str(base["bb"].pk), "branch": "1234", "account": "70001", "account_digit": "1",
            "agreement": "999", "purpose": "FOLHA_ATIVOS"}
    assert c.post(contas, body, format="json").status_code == 400  # falta o órgão
    acc_org = c.post(contas, {**body, "organ": str(organ.pk), "plan": str(base["prev"].plan.pk)}, format="json").json()
    assert acc_org["plan"] is None and acc_org["organ_name"] == "Prefeitura Fictícia"
    acc_prev = c.post(contas, {**body, "purpose": "PAGAMENTO", "plan": str(base["prev"].plan.pk), "account": "70002"},
                      format="json").json()
    lotes = "/api/v1/financeiro/lotes/"
    bad = c.post(lotes, {"active_run": run["id"], "account": acc_prev["id"], "payment_date": "2025-10-30"}, format="json")
    assert bad.status_code == 409 and "conta do próprio órgão" in bad.json()["detail"]

    b = c.post(lotes, {"active_run": run["id"], "account": acc_org["id"], "payment_date": "2025-10-30"}, format="json")
    assert b.status_code == 201, b.json()
    b = b.json()
    assert b["items_count"] == 1 and b["total"] == cred[0]["liquido"] and "Servidor Sem Conta" in b["notes"]
    assert "Folha de ativos 10/2025" in b["run_label"]
    # reabrir com lote em andamento não pode
    assert c.post(f"{URL}/folhas/{run['id']}/reabrir/", {"justification": "Correção de lançamento"},
                  format="json").status_code == 409
    c.post(f"{lotes}{b['id']}/approve/")
    f = c.post(f"{lotes}{b['id']}/remittance/")
    assert f.status_code == 201, f.json()
    from apps.financeiro.models import BankFile

    assert "11444777000161" in BankFile.objects.get(batch_id=b["id"]).content.splitlines()[0]  # quem paga é o órgão
    r = c.post(f"{lotes}{b['id']}/confirm/", {"justification": "Banco confirmou os créditos (fictício)"}, format="json")
    assert r.status_code == 200, r.json()
    # o servidor sem conta ainda não recebeu: a folha continua FECHADA até o último líquido ser pago
    assert ActiveRun.objects.get(pk=run["id"]).status == "FECHADA"
    p = Person.objects.get(cpf="11144477735")
    BankAccount.objects.create(institution=institution, person=p, bank=base["bb"], branch="1", account="2222",
                               valid_from=date(2020, 1, 1))
    from apps.pessoal.models import ActivePayslip

    s = ActivePayslip.objects.get(run_id=run["id"], person=p)
    s.bank = {"banco": "001", "agencia": "1", "conta": "2222"}
    s.save()
    b2 = c.post(lotes, {"active_run": run["id"], "account": acc_org["id"], "payment_date": "2025-11-03"},
                format="json").json()
    assert b2["items_count"] == 1
    c.post(f"{lotes}{b2['id']}/approve/")
    c.post(f"{lotes}{b2['id']}/remittance/")
    c.post(f"{lotes}{b2['id']}/confirm/", {"justification": "Banco confirmou os créditos (fictício)"}, format="json")
    run = ActiveRun.objects.get(pk=run["id"])
    assert run.status == "PAGA" and run.payment_date == date(2025, 11, 3)
    assert c.post(f"{URL}/folhas/{run.pk}/reabrir/", {"justification": "Correção de lançamento"},
                  format="json").status_code == 409
