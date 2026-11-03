"""Migração da folha de ativos de outro sistema + folha paralela (prova real centavo por centavo).
Caso fictício com as regras de um sistema de origem real: admissão no dia 16 (15 dias), ADI 15% do vencimento,
abono fixo cheio sem incidência previdenciária, plano de saúde 9,1% da base truncado e previdência 11% truncada."""
import io
from datetime import date
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.cadastros.models import Ente, Organ
from apps.employment.models import EmploymentLink
from apps.folha.defaults import seed_payroll
from apps.financeiro.aliquotas import add_version
from apps.institutions.services import set_parameter
from apps.pessoal import services
from apps.previdencia.management.commands.seed_rules import seed_rgps_ceiling
from apps.pessoal.migracao import parallel
from apps.pessoal.models import ActiveEntry, ActiveRubric, FinancialLine, SalaryScale

from .test_fase5 import cpf

URL = "/api/v1/ativos/migracao"
CPF_ = cpf(600000031)


def _book():
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    data = {
        "RUBRICAS": [["CODIGO", "NOME", "TIPO", "CALCULO", "BASE_PERCENTUAL", "PROPORCIONAL_DIAS", "CENTAVOS", "INCIDE_RPPS", "INCIDE_IRRF"],
                     ["1", "VENCIMENTO", "P", "VENCIMENTO", "", "", "", "S", "S"],
                     ["1426", "ADI ESPECIAL", "P", "LANCAMENTO", "VENCIMENTO", "", "ARREDONDAR", "S", "S"],
                     ["400", "ABONO ESPECIAL", "P", "LANCAMENTO", "", "N", "", "N", "S"],
                     ["3", "DESCONTO PREVIDENCIA", "D", "CONTRIB_RPPS", "", "", "TRUNCAR", "", ""],
                     ["32", "PLANO DE SAUDE", "D", "LANCAMENTO", "BASE_RPPS", "", "TRUNCAR", "N", "N"]],
        "TABELA_VENCIMENTOS": [["CARGO", "NIVEL", "VALOR", "INICIO_VIGENCIA", "LEI"],
                               ["AGENTE FICTICIO", "", "545,00", "01/08/2011", "Lei fictícia 1/2011"],
                               ["AGENTE FICTICIO", "", "812,92", "08/2017", "Lei fictícia 2/2017"]],
        "SERVIDORES": [["CPF", "NOME", "DATA_NASCIMENTO", "SEXO", "ORGAO", "CARGO", "MATRICULA", "DATA_NOMEACAO", "DATA_POSSE"],
                       [CPF_, "SERVIDOR MIGRADO FICTICIO", "17/09/1986", "M", "Prefeitura Ficticia", "AGENTE FICTICIO",
                        "9001", "16/08/2011", "16/08/2011"]],
        "LANCAMENTOS": [["MATRICULA", "CODIGO_RUBRICA", "VALOR", "PERCENTUAL", "INICIO", "FIM"],
                        ["9001", "1426", "", "15", "08/2011", ""], ["9001", "400", "50,00", "", "08/2011", ""],
                        ["9001", "32", "", "9,1", "08/2011", ""]],
    }
    for name, rows in data.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("migracao.xlsx", buf.getvalue())


def _ficha(c, rows):
    head = "CPF;MATRICULA;COMPETENCIA;TIPO_FOLHA;CODIGO;RUBRICA;NATUREZA;CLASSIFICACAO;VALOR\n"
    body = head + "".join(f"{CPF_};9001;{r}\n" for r in rows)
    f = SimpleUploadedFile("ficha.csv", body.encode(), content_type="text/csv")
    assert c.post("/api/v1/ativos/ficha-financeira/importar/", {"file": f, "confirmar": "1"}, format="multipart").json()["gravado"]


def test_migracao_e_folha_paralela(institution, master, consulta, client_for):
    seed_payroll(institution)  # tabelas do IRRF (inclui 2011)
    seed_rgps_ceiling(institution)
    add_version(institution, "SERVIDOR", "11", date(2005, 9, 1), "Lei fictícia", "teste")  # histórica (antes de 2025)
    set_parameter(institution, "arrecadacao.aliquota_patronal", "0.22", date(2005, 9, 1))
    organ = Organ.objects.create(institution=institution, ente=Ente.objects.create(institution=institution, name="M"),
                                 name="Prefeitura Ficticia")
    c = client_for(master)
    assert c.get(f"{URL}/modelo/").status_code == 200
    assert client_for(consulta).post(f"{URL}/importar/", {"file": _book()}, format="multipart").status_code == 403

    # conferência: tudo validado, nada gravado
    r = c.post(f"{URL}/importar/", {"file": _book()}, format="multipart").json()
    assert r["total_erros"] == 0 and not r["gravado"], r
    assert not EmploymentLink.objects.filter(institution=institution, registration="9001").exists()
    r = c.post(f"{URL}/importar/", {"file": _book(), "confirmar": "1"}, format="multipart").json()
    assert r["gravado"] and r["abas"]["LANCAMENTOS"]["gravadas"] == 3, r
    link = EmploymentLink.objects.get(institution=institution, registration="9001")
    assert link.organ == organ and SalaryScale.objects.filter(position=link.position).count() == 2
    assert ActiveRubric.objects.get(institution=institution, calc="CONTRIB_RPPS").code == "3"
    assert ActiveEntry.objects.filter(link=link).count() == 3

    # ficha do sistema de origem (08/2011) e a folha calculada pelo SIST
    _ficha(c, ["08/2011;MENSAL;1;VENCIMENTO;P;;272,50", "08/2011;MENSAL;1426;ADI ESPECIAL;P;;40,88",
               "08/2011;MENSAL;400;ABONO ESPECIAL;P;;50,00", "08/2011;MENSAL;3;DESCONTO PREVIDENCIA;D;;34,47",
               "08/2011;MENSAL;32;PLANO DE SAUDE;D;;28,51"])
    run = services.open_run(institution, organ=organ, year=2011, month=8)
    services.calculate(run)
    slip = run.payslips.get()
    assert {i.code: i.amount for i in slip.items.all()} == {
        "1": Decimal("272.50"), "1426": Decimal("40.88"), "400": Decimal("50.00"), "3": Decimal("34.47"),
        "32": Decimal("28.51")}
    conf = c.get(f"/api/v1/ativos/folhas/{run.pk}/conferencia-anterior/").json()
    assert conf["iguais"] == 1 and conf["com_diferenca"] == 0, conf

    # 1 centavo de diferença no sistema de origem já aparece
    FinancialLine.objects.filter(person=link.person, code="32").update(amount=Decimal("28.52"))
    conf = parallel(run)
    assert conf["com_diferenca"] == 1
    assert conf["servidores"][0]["diferencas"] == [{"codigo": "32", "rubrica": "PLANO DE SAUDE", "sist": "28.51",
                                                    "anterior": "28.52", "diferenca": "-0.01"}]

    # mês cheio com reajuste da tabela (08/2017): truncamento da previdência (1.016,15 × 11% = 111,7765 → 111,77)
    services.close(services.check(services.calculate(run), master), master)
    r_ = services.open_run(institution, organ=organ, year=2017, month=8)
    services.calculate(r_)
    items = {i.code: i.amount for i in r_.payslips.get().items.all()}
    assert items["1"] == Decimal("812.92") and items["1426"] == Decimal("121.94")  # 121,938 arredondado
    assert items["1002"] == Decimal("81.29")  # adicional por tempo: 6 anos → 10% de 812,92
    assert items["3"] == Decimal("111.77")  # (812,92 + 121,94 + 81,29) × 11% = 111,7765 → truncado
    assert items["32"] == Decimal("92.46")  # 1.016,15 × 9,1% = 92,46965 → truncado
